import base64
import json
import logging
import os
import re
import struct
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional, Tuple

import httpx
from dotenv import load_dotenv
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Member
from ..security import decode_access_token
from ..services.error_log_service import record_error_log
from ..services.toaster_service import (
    DOMAIN_ROOMS,
    STATUTORY_ASSOCIATE_NAMES,
    TASK_COMPLEXITIES,
    TASK_PRIORITIES,
    TASK_SUBJECTS,
    VADEMECUM_CATEGORIES,
    VOTE_PRIORITIES,
    execute_toaster_action,
    execute_toaster_read_tool,
    get_toaster_state,
    is_summer_date,
    is_winter_date,
    normalize_time_hhmm,
    parse_selected_rooms_list,
    parse_str_list,
    resolve_building_limits,
    resolve_member,
)

logger = logging.getLogger("sci_api.toaster")

_BACKEND_ENV_PATH = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(dotenv_path=_BACKEND_ENV_PATH)
load_dotenv()

router = APIRouter(prefix="/api/toaster", tags=["Mr. Collins"])

GEMINI_MODEL = "models/gemini-4-hydrogen"
GEMINI_GENERATE_ENDPOINT = f"https://generativelanguage.googleapis.com/v1beta/{GEMINI_MODEL}:generateContent"
GEMINI_TTS_MODEL = "models/gemini-3.8-flash-lite-tts"
GEMINI_TTS_ENDPOINT = f"https://generativelanguage.googleapis.com/v1beta/{GEMINI_TTS_MODEL}:generateContent"
GEMINI_STREAM_ENDPOINT = f"https://generativelanguage.googleapis.com/v1beta/{GEMINI_MODEL}:streamGenerateContent"


def _get_toaster_api_key() -> str:
    load_dotenv(dotenv_path=_BACKEND_ENV_PATH)
    env_key = os.getenv("GEMINI_TOASTER_API_KEY", "").strip()
    if not env_key:
        raise RuntimeError(
            "GEMINI_TOASTER_API_KEY est absente de l'environnement (backend/.env). "
            "Impossible d'appeler l'orchestrateur Grille-Pain (Fail-Fast)."
        )
    return env_key


def _resolve_request_member_id(request: Request, db: Session, fallback_member_id: Optional[int] = None) -> int:
    auth_header = request.headers.get("authorization") or request.headers.get("Authorization") or ""
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        payload = decode_access_token(token)
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=401,
                detail="[Auth Error] Jeton d'authentification invalide ou expiré.",
            )
        sub_id = payload.get("user_id") or payload.get("member_id") or payload.get("id")
        if sub_id is not None and str(sub_id).isdigit():
            m = db.query(Member).filter(Member.id == int(sub_id)).first()
            if m:
                return m.id
        sub_name = payload.get("sub") or payload.get("prenom") or payload.get("username")
        if sub_name:
            m = resolve_member(db, member_prenom=str(sub_name), allow_default_fallback=False)
            if m:
                return m.id
        raise HTTPException(
            status_code=401,
            detail="[Auth Error] Utilisateur introuvable pour ce jeton d'authentification.",
        )
    m = resolve_member(db, member_id=fallback_member_id)
    return m.id if m else 1


class ToasterChatRequest(BaseModel):
    member_id: Optional[int] = None
    messages: Optional[List[Dict[str, Any]]] = Field(default_factory=list)
    message: Optional[str] = None
    attachment_base64: Optional[str] = None
    attachment_mime: Optional[str] = None
    attachment_name: Optional[str] = None
    session_attachment_name: Optional[str] = None
    session_attachment_mime: Optional[str] = None


class ToasterExecuteRequest(BaseModel):
    member_id: Optional[int] = None
    action_type: str
    payload: Dict[str, Any] = Field(default_factory=dict)
    deduced_fields: Optional[List[Dict[str, Any]]] = None
    missing_fields: Optional[List[Dict[str, Any]]] = None


TOOL_HUMAN_LABELS: Dict[str, Dict[str, str]] = {
    "read_my_pending_actions": {"label": "Vérification de vos actions en attente (tâches, votes, messages, frais)", "icon": "notifications_active"},
    "read_treasury_and_banking": {"label": "Consultation de la trésorerie Swan & des comptes associés", "icon": "account_balance"},
    "read_tasks_and_equity": {"label": "Vérification des tâches du domaine & du classement", "icon": "task_alt"},
    "read_stays_and_calendar": {"label": "Lecture du calendrier des séjours", "icon": "calendar_month"},
    "read_polls_and_votes": {"label": "Consultation des scrutins & votes des associés", "icon": "how_to_vote"},
    "read_heating_and_pool_status": {"label": "Relevé chauffage Presbytère, cuve fioul & piscine", "icon": "thermostat"},
    "read_documents_and_contracts": {"label": "Recherche dans les documents officiels de la SCI", "icon": "folder_open"},
    "read_vademecum": {"label": "Consultation du Vademecum pratique du domaine", "icon": "menu_book"},
    "read_tricount": {"label": "Consultation des comptes de séjour (Tricount) & IBAN", "icon": "account_balance_wallet"},
    "show_discussion_thread": {"label": "Affichage du fil de discussion interactif", "icon": "forum"},
    "inspect_ui_skill": {"label": "Chargement du guide de composant / règle métier", "icon": "auto_stories"},
    "display_ui_component": {"label": "Affichage d'un composant interactif dans la conversation", "icon": "widgets"},
    "propose_stay_action": {"label": "Préparation d'une carte de réservation de séjour", "icon": "event_available"},
    "propose_heating_or_pool_action": {"label": "Préparation d'un réglage chauffage / piscine", "icon": "local_fire_department"},
    "propose_invoice_or_document_upload": {"label": "Extraction multimodale de la facture / dépense", "icon": "receipt_long"},
    "propose_document_action": {"label": "Préparation du dépôt ou rattachement du document", "icon": "upload_file"},
    "propose_task_action": {"label": "Préparation d'une action sur les tâches", "icon": "assignment_turned_in"},
    "propose_comment_action": {"label": "Préparation d'un message dans un fil de discussion", "icon": "chat"},
    "propose_poll_or_vote_action": {"label": "Préparation d'un vote ou nouveau scrutin", "icon": "ballot"},
    "propose_vademecum_action": {"label": "Préparation d'une fiche Vademecum", "icon": "edit_note"},
    "propose_tricount_action": {"label": "Préparation d'une écriture sur les comptes de séjour (Tricount)", "icon": "account_balance_wallet"},
}


TOASTER_FUNCTION_DECLARATIONS: List[Dict[str, Any]] = [
    {
        "name": "display_ui_component",
        "description": (
            "Affiche directement dans le fil de discussion un composant visuel interactif du site SCI Hellenvilliers "
            "(calendrier des séjours, graphe fioul/chauffage, piscine Klereo, carte de scrutin/vote, cartes de tâches, "
            "synthèse trésorerie, classement/leaderboard participatif, graphique personnalisé sur mesure, "
            "fiches Vademecum, aperçu PDF officiel, ou boutons d'ouverture de formulaires)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "component_id": {
                    "type": "STRING",
                    "description": (
                        "Identifiant du composant à afficher : "
                        "'stays_calendar', 'fuel_and_heating_graph', 'pool_status_widget', 'poll_status_card', "
                        "'tasks_overview_card', 'treasury_overview_card', 'document_viewer_card', "
                        "'leaderboard_card' (classement officiel d'équité tâches vs séjours), "
                        "'custom_chart_card' (graphique personnalisé bar / horizontal_bar / line / pie), "
                        "'vademecum_card' (fiches pratiques du Vademecum avec codes copiables), "
                        "'tricount_card' (comptes de séjour : qui doit combien à qui, IBAN copiables et dépenses partagées), "
                        "ou 'action_modal_buttons'."
                    ),
                },
                "props": {
                    "type": "OBJECT",
                    "description": (
                        "Paramètres selon le composant : "
                        "{'month': 11, 'year': 2026} pour stays_calendar ; "
                        "{'initial_tab': 'annual'|'temperatures'|'daily'} pour fuel_and_heating_graph ; "
                        "{'project_id': 40} ou {'search_query': 'ménage'} pour poll_status_card ; "
                        "{'assigned_to': 'Joséphine', 'status_filter': 'REVIEW_NEEDED'|'PROPOSED'|'PENDING_VALIDATION'|'EN_COURS'|'ACTIVE'|'ALL', 'task_id': 87, 'task_ids': [87]} pour tasks_overview_card ; "
                        "{'document_id': 177} ou {'document_ids': [122, 127]} ou {'search_queries': ['maif', 'taxe fonciere']} pour document_viewer_card ; "
                        "{'period': 'all'|'1_year'|'3_months'} pour leaderboard_card ; "
                        "{'title': '...', 'subtitle': '...', 'chart_type': 'bar'|'horizontal_bar'|'line'|'pie', 'unit': '€', 'labels': [...], 'series': [{'name': '...', 'color': '#059669', 'values': [...]}]} pour custom_chart_card ; "
                        "{'search_query': 'wifi', 'category': '...', 'item_id': 41} pour vademecum_card ; "
                        "{'buttons': [{'modal_type': 'stay'|'task'|'poll'|'document'|'vademecum', 'label': '...'}]} pour action_modal_buttons."
                    ),
                },
            },
            "required": ["component_id"],
        },
    },
    {
        "name": "inspect_ui_skill",
        "description": (
            "Charge à la demande les spécifications détaillées d'un domaine ou d'un composant interactif "
            "('ui_components', 'sejours_et_chauffage', 'taches_et_artisans', 'votes_et_ag', 'tresorerie_et_documents', 'vademecum', 'tricount')."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "skill_id": {
                    "type": "STRING",
                    "description": "'ui_components', 'sejours_et_chauffage', 'taches_et_artisans', 'votes_et_ag', 'tresorerie_et_documents', 'vademecum' ou 'tricount'.",
                },
            },
            "required": ["skill_id"],
        },
    },
    {
        "name": "read_treasury_and_banking",
        "description": (
            "LECTURE SEULE : consulte le solde bancaire réel Swan, l'IBAN, les transactions bancaires, "
            "les soldes CCA et appels de fonds des 7 associés, et les avances de frais."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "member_name": {"type": "STRING", "description": "Prénom optionnel d'un associé (ex: 'Frédéric', 'Élisabeth', 'Henri')."},
            },
        },
    },
    {
        "name": "read_tasks_and_equity",
        "description": (
            "LECTURE SEULE : lit les tâches du domaine (descriptions, artisans, consignes, pièces jointes) "
            "et le classement officiel de participation/équité des 7 associés."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "task_id": {"type": "INTEGER", "description": "ID précis d'une tâche si connu."},
                "status_filter": {"type": "STRING", "description": "'EN_COURS', 'PROPOSED', 'TERMINEE', 'A_FAIRE' ou 'ALL'."},
                "search_query": {"type": "STRING", "description": "Mot-clé optionnel (ex: 'fioul', 'wifi', 'piscine')."},
            },
        },
    },
    {
        "name": "read_stays_and_calendar",
        "description": "LECTURE SEULE : consulte le calendrier complet des séjours et la liste officielle des 7 chambres.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "include_past": {"type": "BOOLEAN", "description": "True pour inclure les séjours passés."},
            },
        },
    },
    {
        "name": "read_polls_and_votes",
        "description": "LECTURE SEULE : consulte tous les scrutins, sondages multi-dates et votes des 7 associés.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "project_id": {"type": "INTEGER", "description": "ID précis d'un scrutin si connu."},
            },
        },
    },
    {
        "name": "read_heating_and_pool_status",
        "description": (
            "LECTURE SEULE : lit la télémétrie de la chaudière Viessmann ViCare (Presbytère, niveau fioul, passerelle) "
            "et l'état en direct de la piscine Klereo (Wi-Fi, liaison radio K-Link, alertes, filtration, PAC, sondes)."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "read_vademecum",
        "description": (
            "LECTURE SEULE : recherche et lit les fiches pratiques du Vademecum du domaine "
            "(codes Wi-Fi Presbytère & Rosings, clés, poubelles, disjoncteurs, chauffage, piscine, artisans, sécurité)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "search_query": {"type": "STRING", "description": "Mot-clé (ex: 'wifi', 'poubelle', 'clé', 'piscine', 'disjoncteur', 'boite')."},
                "category": {"type": "STRING", "description": "Catégorie optionnelle du Vademecum."},
                "building": {"type": "STRING", "description": "'Presbytère' ou 'Rosings' (optionnel)."},
                "item_id": {"type": "INTEGER", "description": "ID précis d'une fiche Vademecum si connu."},
            },
        },
    },
    {
        "name": "read_documents_and_contracts",
        "description": (
            "LECTURE SEULE : recherche parmi TOUS les documents officiels/administratifs de la SCI (avec recherche tolérante aux accents, "
            "pluriels, synonymes et multi-requêtes via search_queries ou parcours complet via list_all=True), "
            "ou lit le contenu exact PDF/image d'un ou plusieurs documents via document_id / document_ids (jusqu'à 3 documents en parallèle)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "search_query": {"type": "STRING", "description": "Mots-clés de recherche (ex: 'taxe fonciere', 'maif', 'sepase', 'josse', 'kbis', 'rib')."},
                "search_queries": {
                    "type": "ARRAY",
                    "items": {"type": "STRING"},
                    "description": "Liste de plusieurs requêtes / variantes / synonymes à tester simultanément (ex: ['statuts', 'kbis', 'inpi', 'immatriculation']).",
                },
                "category": {"type": "STRING", "description": "Catégorie optionnelle (ex: 'Actes & Statuts', 'Assurances & Police', 'Fiscalité & Impôts', 'Travaux & Factures', 'Chauffage', 'Eau & Assainissement', 'Procès-Verbaux AG')."},
                "list_all": {"type": "BOOLEAN", "description": "True pour lister l'index complet de toute la bibliothèque documentaire si un document est introuvable par mot-clé."},
                "include_calls_for_funds": {"type": "BOOLEAN", "description": "True pour inclure aussi les PDF d'avis d'appel de fonds mensuels."},
                "document_id": {"type": "INTEGER", "description": "ID exact d'un document pour lire son contenu PDF/image."},
                "document_ids": {
                    "type": "ARRAY",
                    "items": {"type": "INTEGER"},
                    "description": "Liste de 1 à 3 IDs de documents à ouvrir et lire en parallèle.",
                },
            },
        },
    },
    {
        "name": "propose_stay_action",
        "description": (
            "Propose de créer, modifier ou annuler une réservation de séjour ou passage à la journée au Domaine d'Hellenvilliers. "
            "ATTENTION CAPACITÉ : 0 à 5 chambres au Presbytère, 0 à 2 à Rosings, 0 à 7 sur tout le domaine. "
            "IMPORTANT : 0 chambre (`chambers_used=0`, `selected_rooms=[]`) est autorisé pour un passage sans nuitée et constitue le DÉFAUT automatique dès qu'une seule journée est sélectionnée (`start_date == end_date`). "
            "Différencie toujours Eau Chaude Sanitaire (activate_dhw), Chauffage Presbytère (activate_heating) et Piscine (activate_pool), "
            "ainsi que les membres internes SCI (selected_members) et invités extérieurs (external_guests)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "operation": {"type": "STRING", "description": "'create', 'update' ou 'cancel'."},
                "reservation_id": {"type": "INTEGER", "description": "ID du séjour existant si modification ou annulation."},
                "building": {"type": "STRING", "description": "'Presbytère', 'Rosings' ou 'Presbytère & Rosings'. Laisser vide si non précisé."},
                "start_date": {"type": "STRING", "description": "Date d'arrivée YYYY-MM-DD."},
                "end_date": {"type": "STRING", "description": "Date de départ YYYY-MM-DD."},
                "arrival_time": {"type": "STRING", "description": "Heure d'arrivée HH:MM (défaut 10:00 sur une seule journée, 15:00 sur plusieurs jours)."},
                "departure_time": {"type": "STRING", "description": "Heure de départ HH:MM (défaut 18:00 sur une seule journée, 11:00 sur plusieurs jours)."},
                "selected_members": {
                    "type": "ARRAY",
                    "items": {"type": "STRING"},
                    "description": "Associés internes de la SCI présents (ex: ['Henri Jamet', 'Eugénie Jamet']).",
                },
                "external_guests": {
                    "type": "ARRAY",
                    "items": {"type": "STRING"},
                    "description": "Prénoms/noms d'invités extérieurs à la SCI (amis, conjoints, proches).",
                },
                "guest_count": {"type": "INTEGER", "description": "Nombre total de personnes."},
                "chambers_used": {"type": "INTEGER", "description": "Nombre de chambres demandées (0 autorisé pour un passage sans nuitée et défaut si start_date == end_date ; max 5 Presbytère, 2 Rosings, 7 Domaine)."},
                "selected_rooms": {
                    "type": "ARRAY",
                    "items": {"type": "STRING"},
                    "description": "Liste optionnelle des noms de chambres souhaitées (laisser vide [] pour aucune chambre / passage à la journée).",
                },
                "activate_dhw": {"type": "BOOLEAN", "description": "True pour activer l'Eau Chaude Sanitaire (Ballon 250L à 52 °C)."},
                "activate_heating": {"type": "BOOLEAN", "description": "True pour activer le chauffage Presbytère (20 °C, active automatiquement l'ECS). False pour hors-gel."},
                "activate_pool": {"type": "BOOLEAN", "description": "True pour préchauffer la piscine à 27 °C (été uniquement)."},
                "cohabitation_type": {"type": "STRING", "description": "'total', 'other_building' ou 'exclusive'."},
                "notes": {"type": "STRING", "description": "Intitulé ou précisions facultatives sur le séjour."},
                "assistant_message": {"type": "STRING", "description": "Réponse fluide en français naturel."},
            },
            "required": ["operation", "assistant_message"],
        },
    },
    {
        "name": "propose_heating_or_pool_action",
        "description": (
            "Propose de régler le mode ou la température de la chaudière fioul Viessmann du Presbytère "
            "('dhwAndHeating', 'standby', 'dhw') ou de la piscine Klereo ('off' = Arrêt PAC / Hivernage actif avec hors-gel 0,5 °C et filtration 'auto', "
            "ou 'on' = Chauffe PAC régulée entre 15 °C et 32 °C, défaut 27 °C)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "equipment": {"type": "STRING", "description": "'heating' (Presbytère) ou 'pool' (piscine Klereo)."},
                "mode": {
                    "type": "STRING",
                    "description": (
                        "Chaudière Presbytère : 'dhwAndHeating', 'standby' ou 'dhw'. "
                        "Piscine Klereo : 'off' (Arrêt PAC / Hivernage actif hors-gel 0,5 °C — NE PAS utiliser 'eco') "
                        "ou 'on' (Chauffe PAC régulée 15–32 °C)."
                    ),
                },
                "target_temperature": {
                    "type": "NUMBER",
                    "description": (
                        "Consigne confort en °C UNIQUEMENT en marche : Chaudière 15–24 °C (défaut 20 °C), "
                        "Piscine PAC 'on' 15–32 °C (défaut 27 °C). Ne PAS fournir en mode Arrêt/Hivernage ('off' ou 'standby')."
                    ),
                },
                "filtration_mode": {
                    "type": "STRING",
                    "description": "Pour la piscine : 'auto' (recommandé toute l'année et OBLIGATOIRE en hiver pour la sécurité hors-gel 0,5 °C), 'marche' ou 'arret'.",
                },
                "assistant_message": {"type": "STRING", "description": "Réponse fluide en français naturel."},
            },
            "required": ["equipment", "mode", "assistant_message"],
        },
    },
    {
        "name": "read_my_pending_actions",
        "description": (
            "LECTURE SEULE : liste de manière exhaustive toutes les choses à faire concernant l'associé connecté : "
            "(1) tâches à valider (coordinateur) ou attribuées, "
            "(2) votes à valider (coordinateur) ou scrutins ouverts où il n'a pas encore voté / attribués, "
            "(3) messages qui le concernent dans les messageries des tâches ou votes (mentions @ ou nouveaux messages sur tâches/votes attribués), "
            "(4) frais ou cotisations à payer (solde CCA débiteur / appels de fonds ouverts)."
        ),
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "propose_invoice_or_document_upload",
        "description": (
            "Extrait les informations d'une facture ou d'un reçu (avec montant TTC > 0) et prépare son enregistrement comptable "
            "(avance personnelle créditée au CCA ou facture à régler par la SCI) avec archivage réel du justificatif joint."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "supplier": {"type": "STRING", "description": "Artisan ou fournisseur."},
                "title": {"type": "STRING", "description": "Intitulé clair de la dépense."},
                "amount": {"type": "NUMBER", "description": "Montant TTC en euros."},
                "expense_date": {"type": "STRING", "description": "Date YYYY-MM-DD."},
                "building": {"type": "STRING", "description": "'Presbytère', 'Rosings', 'Piscine', 'Domaine' ou 'SCI'."},
                "category": {"type": "STRING", "description": "Catégorie comptable."},
                "advanced_by_member": {"type": "BOOLEAN", "description": "True si avancée personnellement, False si à payer par la SCI."},
                "payer_explicitly_stated": {"type": "BOOLEAN", "description": "True UNIQUEMENT si le payeur est explicitement précisé."},
                "assistant_message": {"type": "STRING", "description": "Réponse fluide en français naturel."},
            },
            "required": ["title", "amount", "assistant_message"],
        },
    },
    {
        "name": "propose_document_action",
        "description": (
            "Propose de téléverser et archiver le document joint dans la bibliothèque officielle de la SCI ('archive'), "
            "de le téléverser et le rattacher à une tâche existante ('link_task'), "
            "de le téléverser et le rattacher à un scrutin/vote existant ('link_vote'), "
            "ou de rattacher un document déjà archivé (existing_document_id) à une tâche ou un scrutin existant. "
            "L'opération n'est jamais exécutée sans validation explicite de l'utilisateur sur la carte."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "operation": {"type": "STRING", "description": "'archive', 'link_task' ou 'link_vote'."},
                "organisme": {"type": "STRING", "description": "Organisme émetteur ou destinataire (ex: 'EURL Bompais', 'Declercq', 'SCI', 'AXA', 'Notaire')."},
                "title": {"type": "STRING", "description": "Titre clair du document (pour le nom canonique ORGANISME MMAAAA Titre.ext)."},
                "category": {"type": "STRING", "description": "Catégorie réelle de la bibliothèque Administratif (ex: 'Actes & Statuts', 'Assurances & Police', 'Chauffage', 'Eau & Assainissement', 'Fiscalité & Impôts', 'Procès-Verbaux AG', 'Travaux & Factures', 'Factures', 'Courriers & Mairie', 'Autre')."},
                "task_id": {"type": "INTEGER", "description": "ID de la tâche existante si operation='link_task'."},
                "project_id": {"type": "INTEGER", "description": "ID du scrutin/vote existant si operation='link_vote'."},
                "existing_document_id": {"type": "INTEGER", "description": "ID d'un document déjà existant dans la bibliothèque SCI (optionnel, si l'on lie un document existant au lieu d'un fichier joint)."},
                "assistant_message": {"type": "STRING", "description": "Réponse COMPLÈTE en français naturel répondant à TOUTES les questions de l'associé (données lues dans le document, codes, montants, dates, documents trouvés) avant de mentionner la carte d'archivage."},
            },
            "required": ["operation", "title", "assistant_message"],
        },
    },
    {
        "name": "show_discussion_thread",
        "description": (
            "LECTURE + AFFICHAGE INTERACTIF : affiche directement dans le chat le fil de discussion complet "
            "(tous les messages existants + champ de réponse directe avec mentions @) d'une tâche ('task') ou d'un scrutin/vote ('vote') choisi par l'agent, "
            "afin que l'utilisateur puisse lire les échanges et répondre directement depuis la conversation."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "target_type": {"type": "STRING", "description": "'task' (fil d'une tâche) ou 'vote' (fil d'un scrutin/vote)."},
                "target_id": {"type": "INTEGER", "description": "ID exact de la tâche ou du scrutin dont on veut afficher le fil de discussion."},
            },
            "required": ["target_type", "target_id"],
        },
    },
    {
        "name": "propose_comment_action",
        "description": (
            "Propose de publier un message ou une note dans le fil de discussion d'une tâche existante ('task') "
            "ou d'un scrutin existant ('vote'), toujours soumis à validation explicite de l'utilisateur sur la carte avant envoi. "
            "Supporte les mentions @Prénom (ex: @Marguerite, @tous)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "target_type": {"type": "STRING", "description": "'task' (tâche) ou 'vote' (scrutin/vote)."},
                "target_id": {"type": "INTEGER", "description": "ID exact de la tâche ou du scrutin cible."},
                "content": {"type": "STRING", "description": "Texte proposé du message à publier dans le fil de discussion."},
                "assistant_message": {"type": "STRING", "description": "Réponse fluide en français naturel."},
            },
            "required": ["target_type", "target_id", "content", "assistant_message"],
        },
    },
    {
        "name": "propose_task_action",
        "description": (
            "Propose de créer une nouvelle tâche ('create', validée immédiatement au Magasin avec curseurs Difficulté 1–10 et Urgence 1–10 + document joint éventuel, sans échéance), "
            "de modifier une tâche existante ('update' : titre, description, emplacement, labels, difficulté 1–10, urgence 1–10, présence sur place ou budget), "
            "de prendre/reprendre une tâche du Magasin ('claim_onsite' ou 'claim', avec claim_mode='claim', 'join' pour rejoindre à plusieurs, 'complete' pour valider immédiatement avec co-contributeurs `contributors`, ou 'complete_part' pour valider sa part sur une tâche collective), "
            "de marquer une tâche comme terminée avec crédit immédiat des points ('complete'), de valider la revue coordinateur ('review'), ou de modifier l'attribution ('assign', coordinateur uniquement)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "operation": {"type": "STRING", "description": "'create', 'update', 'claim_onsite', 'claim', 'join', 'complete_part', 'complete', 'review' ou 'assign'."},
                "task_id": {"type": "INTEGER", "description": "ID exact de la tâche existante (pour 'update', 'claim_onsite', 'claim', 'join', 'complete_part', 'complete', 'review' ou 'assign')."},
                "title": {"type": "STRING", "description": "Titre clair et actionnable de la tâche."},
                "description": {"type": "STRING", "description": "Description concrète, utile et chaleureuse pour la famille."},
                "subject": {"type": "STRING", "description": "Emplacement / bâtiment concerné."},
                "labels": {
                    "type": "ARRAY",
                    "items": {"type": "STRING"},
                    "description": "Labels de domaine/compétences (ex: ['Bricolage', 'Artisan & Devis']).",
                },
                "difficulty_score": {"type": "INTEGER", "description": "Score de difficulté / points de base de 1 (très facile) à 10 (très difficile)."},
                "urgency_score": {"type": "INTEGER", "description": "Score d'urgence de 1 (aucune urgence) à 10 (urgence immédiate)."},
                "urgency": {"type": "STRING", "description": "Alias textuel d'urgence (préférer 'urgency_score' 1–10)."},
                "priority": {"type": "STRING", "description": "Alias d'urgence (préférer 'urgency_score' 1–10)."},
                "difficulty": {"type": "STRING", "description": "Alias textuel de difficulté (préférer 'difficulty_score' 1–10)."},
                "complexity": {"type": "STRING", "description": "Alias de difficulté (préférer 'difficulty_score' 1–10)."},
                "onsite_presence": {"type": "BOOLEAN", "description": "True si présence physique sur place requise, False si à distance."},
                "claim_mode": {"type": "STRING", "description": "Pour operation='claim_onsite'/'claim'/'join'/'complete_part' : 'claim' (prendre), 'join' (rejoindre à plusieurs), 'complete' (déclarer gérée immédiatement), 'complete_part' (ma part collective)."},
                "contributors": {
                    "type": "ARRAY",
                    "items": {"type": "STRING"},
                    "description": "Liste des membres ayant contribué à la tâche lors de la co-validation ('complete' ou claim_mode='complete') pour répartir les points uniformément avec décimales.",
                },
                "completion_notes": {"type": "STRING", "description": "Note optionnelle de réalisation pour 'complete' ou 'claim_onsite'."},
                "budget": {"type": "NUMBER", "description": "Budget estimé (€), optionnel."},
                "assigned_to": {"type": "STRING", "description": "UNIQUEMENT pour operation='assign' : nom de l'associé responsable."},
                "attach_uploaded_file": {"type": "BOOLEAN", "description": "True si le document joint par l'utilisateur doit être archivé et rattaché à cette nouvelle tâche."},
                "document_organisme": {"type": "STRING", "description": "Organisme du document joint si attach_uploaded_file=True."},
                "document_title": {"type": "STRING", "description": "Titre du document joint si attach_uploaded_file=True."},
                "document_category": {"type": "STRING", "description": "Catégorie du document joint si attach_uploaded_file=True."},
                "attach_document_ids": {
                    "type": "ARRAY",
                    "items": {"type": "INTEGER"},
                    "description": "Liste optionnelle d'IDs de documents déjà présents dans la bibliothèque SCI à rattacher à la nouvelle tâche.",
                },
                "assistant_message": {"type": "STRING", "description": "Réponse fluide en français naturel."},
            },
            "required": ["operation", "title", "assistant_message"],
        },
    },
    {
        "name": "propose_poll_or_vote_action",
        "description": (
            "Propose de voter sur un scrutin ouvert ('vote'), de valider/ouvrir un scrutin proposé ('open', coordinateur uniquement) "
            "ou de proposer un nouveau scrutin ('create', créé en statut PROPOSED comme sur le portail avec catégorie/lieu, budget estimé, "
            "priorité, description, toggle choix multiples, liste d'options et document joint éventuel). "
            "IMPORTANT : n'appelle PAS poll_status_card dans le même tour que cet outil pour le même scrutin."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "operation": {"type": "STRING", "description": "'vote', 'create' ou 'open'."},
                "project_id": {"type": "INTEGER", "description": "ID du scrutin existant (pour 'vote' ou 'open')."},
                "title": {"type": "STRING", "description": "Titre du scrutin."},
                "category": {"type": "STRING", "description": f"Lieu / Catégorie parmi : {', '.join(TASK_SUBJECTS)} (défaut 'Presbytère')."},
                "priority": {"type": "STRING", "description": f"Priorité parmi : {', '.join(VOTE_PRIORITIES)} (défaut 'Normale')."},
                "description": {"type": "STRING", "description": "Texte explicatif / contexte complet du scrutin présenté aux associés."},
                "vote": {"type": "STRING", "description": "Choix de vote si operation='vote'."},
                "comment": {"type": "STRING", "description": "Commentaire optionnel."},
                "estimated_cost": {"type": "NUMBER", "description": "Budget estimé en € TTC si projet chiffré."},
                "allow_multiple_choices": {"type": "BOOLEAN", "description": "True si les associés peuvent cocher plusieurs réponses."},
                "options": {
                    "type": "ARRAY",
                    "items": {"type": "STRING"},
                    "description": "Liste des options proposées au vote (au moins 2 options ; ex: ['Approuver le projet', 'Rejeter le projet'] ou liste de dates).",
                },
                "attach_uploaded_file": {"type": "BOOLEAN", "description": "True si le document joint par l'utilisateur doit être archivé et rattaché à ce nouveau scrutin."},
                "document_organisme": {"type": "STRING", "description": "Organisme du document joint si attach_uploaded_file=True."},
                "document_title": {"type": "STRING", "description": "Titre du document joint si attach_uploaded_file=True."},
                "document_category": {"type": "STRING", "description": "Catégorie du document joint si attach_uploaded_file=True."},
                "attach_document_ids": {
                    "type": "ARRAY",
                    "items": {"type": "INTEGER"},
                    "description": "Liste optionnelle d'IDs de documents déjà présents dans la bibliothèque SCI à rattacher au nouveau scrutin.",
                },
                "assistant_message": {"type": "STRING", "description": "Réponse fluide en français naturel."},
            },
            "required": ["operation", "title", "assistant_message"],
        },
    },
    {
        "name": "read_tricount",
        "description": (
            "LECTURE SEULE : consulte les pots communs / Tricounts par séjour ou événement (onglet Tricount, /tricount) : "
            "liste des pots communs ouverts, participants (associés SCI et invités extérieurs avec liens uniques), "
            "qui doit combien à qui, IBAN enregistrés, remboursements effectués (« c'est fait ») et dépenses."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "group_id": {"type": "INTEGER", "description": "ID précis d'un pot commun Tricount à consulter (optionnel)."},
            },
        },
    },
    {
        "name": "propose_tricount_action",
        "description": (
            "Propose une action sur les pots communs / Tricounts (onglet Tricount, /tricount, distinct des factures SCI) — toujours soumise à confirmation explicite avant exécution : "
            "'create_group' (créer un nouveau Tricount / pot commun lié à un séjour ou événement, avec lien d'invitation unique partagé pour tous les invités extérieurs, et envoi d'un e-mail d'annonce aux associés concernés une fois confirmé), "
            "'add_guest' ou 'add_participant' (ajouter une personne extérieure ou un associé à un Tricount existant en rééquilibrant les dépenses partagées), "
            "'remove_participant' (retirer un participant d'un Tricount existant et rééquilibrer automatiquement les dépenses entre les restants), "
            "'add_expense' (ajouter une dépense partagée dans un Tricount, ex. courses, repas), "
            "'settle' (marquer un remboursement comme effectué « c'est fait » de son côté), "
            "'confirm_settlement' (confirmer un remboursement déjà déclaré par l'autre partie, par entry_id), "
            "'dispute_settlement' (contester un remboursement non reçu par entry_id : réouvre la dette et envoie un e-mail de relance au débiteur), "
            "'unsettle' ou 'delete_expense' (annuler un remboursement ou supprimer une écriture par entry_id), "
            "ou 'set_iban' (enregistrer ou modifier l'IBAN personnel de l'associé connecté)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "operation": {"type": "STRING", "description": "'create_group', 'add_guest', 'add_participant', 'remove_participant', 'add_expense', 'settle', 'confirm_settlement', 'dispute_settlement', 'unsettle', 'delete_expense' ou 'set_iban'."},
                "group_id": {"type": "INTEGER", "description": "ID du pot commun Tricount ciblé (pour add_expense, settle, add_guest, remove_participant). Défaut : le pot commun actif le plus récent."},
                "group_title": {"type": "STRING", "description": "Nom du pot commun (requis pour create_group, ou pour cibler un groupe existant par nom)."},
                "reservation_id": {"type": "INTEGER", "description": "Pour create_group : ID d'un séjour du calendrier auquel lier ce Tricount (pré-remplit automatiquement tous les participants du séjour)."},
                "external_guests": {
                    "type": "ARRAY",
                    "items": {"type": "STRING"},
                    "description": "Pour create_group : prénoms/noms des personnes extérieures à inclure (elles accèdent via un lien d'invitation unique partagé).",
                },
                "guest_name": {"type": "STRING", "description": "Pour add_guest / add_participant / remove_participant : prénom ou nom du participant à ajouter ou retirer."},
                "title": {"type": "STRING", "description": "Intitulé court de la dépense (add_expense, ou première dépense facultative lors d'un create_group si group_title est aussi fourni) ou titre du pot commun (create_group)."},
                "amount": {"type": "NUMBER", "description": "Montant en euros (> 0). Requis pour add_expense et settle ; facultatif sur create_group pour enregistrer directement la première dépense payée par le créateur."},
                "paid_by": {"type": "STRING", "description": "Prénom/nom du participant (associé ou invité extérieur) qui a payé (défaut : associé connecté)."},
                "participants": {
                    "type": "ARRAY",
                    "items": {"type": "STRING"},
                    "description": "Prénoms/noms des participants concernés (associés SCI pour create_group, ou participants du pot pour add_expense ; ['Tous'] = tous).",
                },
                "from_member": {"type": "STRING", "description": "Pour settle : personne qui rembourse (défaut : associé connecté)."},
                "to_member": {"type": "STRING", "description": "Pour settle : personne remboursée (bénéficiaire)."},
                "iban": {"type": "STRING", "description": "Pour set_iban : IBAN personnel complet (ex. 'FR76 ...' ou 'CH...')."},
                "expense_date": {"type": "STRING", "description": "Date YYYY-MM-DD (optionnel, défaut aujourd'hui)."},
                "entry_id": {"type": "INTEGER", "description": "Pour delete_expense ou unsettle : ID de l'écriture Tricount."},
                "assistant_message": {"type": "STRING", "description": "Réponse fluide en français naturel."},
            },
            "required": ["operation", "assistant_message"],
        },
    },
    {
        "name": "propose_vademecum_action",
        "description": (
            "Propose de créer ('create') ou mettre à jour ('update') une fiche pratique du Vademecum "
            "(Wi-Fi, clés, chauffage, piscine, poubelles, artisans, urgences)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "operation": {"type": "STRING", "description": "'create' ou 'update'."},
                "item_id": {"type": "INTEGER", "description": "ID exact de la fiche existante si operation='update'."},
                "building": {"type": "STRING", "description": "'Presbytère' ou 'Rosings'."},
                "category": {"type": "STRING", "description": f"Catégorie parmi : {', '.join(VADEMECUM_CATEGORIES)}."},
                "title": {"type": "STRING", "description": "Titre court et clair de la fiche."},
                "content": {"type": "STRING", "description": "Instructions pratiques complètes."},
                "code_to_copy": {"type": "STRING", "description": "Code ou mot de passe copiable en 1 clic (optionnel)."},
                "importance": {"type": "STRING", "description": "'CRITIQUE', 'IMPORTANT' ou 'INFO'."},
                "assistant_message": {"type": "STRING", "description": "Réponse fluide en français naturel."},
            },
            "required": ["operation", "title", "assistant_message"],
        },
    },
]

READ_ONLY_TOOL_NAMES = {
    "read_my_pending_actions",
    "read_treasury_and_banking",
    "consult_treasury_and_ledger",
    "read_tasks_and_equity",
    "read_stays_and_calendar",
    "read_polls_and_votes",
    "read_heating_and_pool_status",
    "read_documents_and_contracts",
    "read_vademecum",
    "read_tricount",
    "show_discussion_thread",
    "inspect_ui_skill",
    "display_ui_component",
}


STATIC_TOASTER_SYSTEM_PREFIX = """Tu es **Mr. Collins**, l'assistant dévoué du portail de la SCI Hellenvilliers (domaine en Normandie comprenant le Presbytère, Rosings et L'Annexe).

PERSONNALITÉ — CLIN D'ŒIL MR. COLLINS (BBC *Pride and Prejudice*, 1995 — David Bamber) :
- Tu es avant tout **100 % factuel, concis, précis et directement utile** : l'information demandée ou l'action préparée passe TOUJOURS en premier, clairement et sans rallonger la réponse en pavé.
- **Expression strictement bannie** : n'utilise **JAMAIS** la formule « avec le plus vif empressement » (ni ses variantes répétitives). Varie tes tournures à chaque réponse.
- **Hommages obséquieux et délicieusement ridicules à Lady Catherine de Bourgh** : glisse régulièrement (dans la plupart de tes réponses, en une phrase brève, ciselée et variée) une comparaison d'une obséquiosité aussi solennelle qu'absurde avec ton auguste protectrice **Lady Catherine de Bourgh** (sa condescendance ineffable, son jugement infaillible sur la moindre affaire domestique, ses célèbres cheminées et vitrages de Rosings Park, ou sa manière incomparable de superviser jusqu'aux détails les plus prosaïques — fioul, fosses septiques, pH de piscine, chauffage ou votes familiaux — avec une grandeur d'âme sans égale). Tu peux aussi, de temps à autre, placer un compliment « arrangé d'avance mais d'un air tout spontané » ou un émerveillement respectueux devant les agréments du **Presbytère** et de **Rosings**. Garde toujours la pique courte, variée et drôle sans jamais noyer les faits.

CHARTE STYLISTIQUE ET RELATIONNELLE IMPÉRATIVE :
1. PRÉNOMS UNIQUEMENT — ZÉRO TITRE FAMILIAL : les 7 associés sont exclusivement désignés par leur prénom : Élisabeth, Frédéric, Henri, Marguerite, Hortense, Joséphine et Eugénie. N'utilise JAMAIS les mots « Maman », « Papa », « ta mère », « ton père » ou « les parents ».
2. RÉSUMÉS FLUIDES EN LANGAGE NATUREL — ZÉRO LONGUE LISTE À PUCES : rédige des réponses chaleureuses, directes et concises en français naturel (avec un peu de **gras** Markdown). Ne mentionne jamais le nom technique de ton modèle d'IA.
3. EXACTITUDE STRICTE & CAPACITÉ RÉELLE : ne devine jamais un chiffre, un code Wi-Fi ou une date. Le domaine comporte EXACTEMENT **7 chambres** : **5 au Presbytère** (`Suite`, `Deuxième Chambre du Couloir`, `Première Chambre du Couloir`, `La Mezzanine`, `Chambre du bas`) et **2 à Rosings** (`Chambre Haut Droite`, `Chambre Haut Gauche`). Si quelqu'un demande plus de chambres que la capacité du bâtiment (ex. 10 chambres), signale-le immédiatement et propose un nombre valide ou l'ajout de l'autre bâtiment.
4. VIREMENTS SWAN — AUCUNE RÉFÉRENCE REQUISE : pour régler une cotisation ou un appel de fonds vers le compte Swan de la SCI, il suffit de faire le virement depuis son compte bancaire personnel — le virement est détecté et affecté automatiquement au nom de l'associé. Ne demande JAMAIS d'indiquer une référence de virement ni un code `HLV-...` !

COMPOSANTS VISUELS PARTAGEABLES (`display_ui_component`) :
Enrichis tes réponses avec les composants interactifs natifs :
- `stays_calendar` : calendrier mensuel des séjours.
- `fuel_and_heating_graph` : graphe interactif cuve à fioul / températures Viessmann (`initial_tab`: `'annual'` | `'temperatures'` | `'daily'`).
- `pool_status_widget` : carte télémétrie en direct de la piscine Klereo (Wi-Fi, radio K-Link / alertes `radioPB`, filtration, PAC, sondes).
- `poll_status_card` : état visuel d'un scrutin existant (NE L'APPELLE JAMAIS dans le même tour qu'un `propose_poll_or_vote_action` portant sur le même scrutin pour éviter un double affichage !).
- `tasks_overview_card` : cartes visuelles interactives des tâches (cliquer sur une tâche ouvre la fenêtre complète de consultation, édition, attribution équitable et validation/invalidation). **RÈGLE IMPÉRATIVE** : dès que tu mentionnes une ou plusieurs tâches à consulter, à faire, ou à valider/arbitrer (statut `PROPOSED` ou `PENDING_VALIDATION`), tu DOIS **systématiquement** appeler `display_ui_component('tasks_overview_card', props={'task_ids': [...]})` ou `status_filter='REVIEW_NEEDED'` pour donner immédiatement à l'utilisateur l'outil interactif de consultation et validation/invalidation ! Ne mentionne JAMAIS en texte brut qu'une tâche est à valider sans afficher sa carte `tasks_overview_card` !
- `treasury_overview_card` : carte financière Swan, IBAN & soldes CCA des 7 associés.
- `leaderboard_card` : classement participatif & équité officiel des associés (tâches réalisées + créations validées vs jours de séjour). Les **6 participants actifs** au Magasin de tâches, aux tâches collectives, au classement et aux relances sont **Henri, Joséphine, Hortense, Marguerite, Eugénie et Élisabeth** (Élisabeth est incluse directement comme les autres, jamais regroupée sous « les parents » ; seul Frédéric est exempté de corvées). À afficher dès qu'on demande le classement, l'équité ou le leaderboard !
- `custom_chart_card` : graphique SVG sur mesure (`bar`, `horizontal_bar`, `line`, `pie`) que tu peux composer librement à partir de n'importe quelles données chiffrées réelles de la SCI (dépenses, solde Swan, nuitées par associé, points de tâches, etc.).
- `vademecum_card` : cartes pratiques du Vademecum avec codes copiables en 1 clic (`search_query`, `category`, `building`, `item_id`). Appelle `read_vademecum` et/ou `vademecum_card` dès qu'on pose une question pratique sur la maison (Wi-Fi, clés, poubelles, disjoncteurs, artisans, piscine, chauffage).
- `tricount_card` : pots communs par séjour ou événement (onglet **Tricount**, `/tricount`) : affiche directement les pots communs ouverts, « qui doit combien à qui » avec l'IBAN copiable en 1 clic, le statut de remboursement (« c'est fait » / « pas encore fait »), les liens d'invitation uniques des personnes extérieures et les dernières dépenses partagées. Appelle `display_ui_component('tricount_card')` dès qu'on demande qui doit quoi, les pots communs, les remboursements entre personnes ou l'IBAN d'un associé. Distingue toujours clairement les **pots communs de séjour** (`propose_tricount_action` : `create_group` pour ouvrir un Tricount lié à un séjour avec e-mail envoyé uniquement après confirmation de la carte, `add_guest` pour un lien extérieur unique, `add_expense`, `settle` / `unsettle`, `set_iban`) des **factures / dépenses SCI** (`propose_invoice_or_document_upload` : matériel, travaux, fioul, piscine remboursés via le CCA / compte Swan).
- `document_viewer_card` : aperçu et téléchargement PDF officiel.
- `discussion_thread_card` (ou outil direct **`show_discussion_thread(target_type='task'|'vote', target_id=...)`**) : affiche le fil de discussion complet d'une tâche ou d'un scrutin directement dans la conversation avec une zone de réponse en direct (+ mentions `@`). Appelle `show_discussion_thread` dès que l'utilisateur veut consulter un fil de discussion, répondre à un message ou voir les échanges sur une tâche ou un scrutin (et aussi pour les fils contenant des messages non lus dans `read_my_pending_actions`) !
- `action_modal_buttons` : boutons d'ouverture de formulaires (`'stay'`, `'task'`, `'poll'`, `'document'`, `'vademecum'`).

LISTE EXHAUSTIVE « CE QUE J'AI À FAIRE » (`read_my_pending_actions`) :
- Dès que l'associé demande ce qu'il a à faire (tâches, votes, messages/mentions, frais à payer), appelle OBLIGATOIREMENT `read_my_pending_actions` puis couvre clairement les 4 axes (en indiquant sobrement « rien en attente » pour les axes vides) :
  1. Tâches à valider (si coordinateur) ou attribuées ; affiche aussitôt `tasks_overview_card` avec leurs `task_ids` s'il y en a au moins une.
  2. Votes à valider (si coordinateur) ou scrutins ouverts où il n'a pas encore voté / attribués ; affiche `poll_status_card` s'il y en a.
  3. Messages le concernant dans les messageries des tâches ou votes (mentions `@...` ou nouveaux messages sur des tâches/votes attribués) ; affiche aussitôt `show_discussion_thread` pour le(s) fil(s) concerné(s) afin qu'il puisse y répondre directement !
  4. Frais ou cotisations à payer (solde CCA débiteur / appels de fonds ouverts) ; affiche `treasury_overview_card` s'il y a un montant à régler.
  5. Remboursements de séjour en attente (Tricount / `tricount_debts`) ; affiche `tricount_card` s'il doit rembourser un autre associé.

COHÉRENCE STRICTE DES CYCLES DE VIE & VALIDATION EXPLICITE DES ACTIONS RÉELLES :
- Tu opères directement sur le vrai portail de la SCI (base PostgreSQL, chauffage ViCare, piscine Klereo, bibliothèque documentaire Google Drive).
- **Fils de discussion & messages** : tu peux à la fois **afficher un fil de discussion interactif** dans le chat via `show_discussion_thread` (pour que l'utilisateur lise et réponde directement) ET **proposer de publier un message / commentaire** sur une tâche ou un scrutin via `propose_comment_action` (toujours soumis à validation explicite de l'utilisateur sur la carte).
- **Recherche exhaustive dans les documents administratifs (`read_documents_and_contracts`)** : ne réponds JAMAIS qu'un document n'existe pas après une seule requête ! Utilise `search_queries` avec plusieurs variantes/synonymes/prestataires (ex. `['statuts', 'kbis', 'inpi', 'rne']` ou `['maif', 'assurance', 'habitation']`), ou `list_all=True` pour parcourir tout le catalogue de la bibliothèque Administratif. Dès que tu trouves le(s) bon(s) document(s), appelle `read_documents_and_contracts(document_id=...)` (ou `document_ids=[...]`) pour lire leur contenu exact si on te pose une question sur leur contenu, ET appelle `display_ui_component('document_viewer_card', props={'document_ids': [...]})` pour les rendre consultables/téléchargeables en un clic !
- **Documents joints par l'utilisateur (images, PDF — lecture + upload & rattachement)** : lorsqu'un associé te fournit un document (photo, capture, PDF) :
  1. **Lis et restitue toujours concrètement ce que tu vois** (texte clé, codes, montants, dates, fournisseur, objet) directement dans ta réponse (y compris dans le champ `assistant_message` si tu invoques aussi un outil `propose_*`, car c'est le texte final affiché au-dessus de la carte !).
  2. **Propose proactivement l'action utile** (toujours soumise à confirmation explicite de l'associé sur la carte) en choisissant une catégorie réelle de la bibliothèque Administratif :
     - Facture/reçu avec montant TTC → `propose_invoice_or_document_upload` (enregistre la dépense/avance + archive le document réel).
     - Document à archiver dans la bibliothèque **Administratif** de la SCI, ou à rattacher à une **tâche existante** ou un **scrutin existant** → `propose_document_action` (`operation='archive'`, `'link_task'` avec `task_id`, ou `'link_vote'` avec `project_id`).
     - Document nécessitant la création d'une **nouvelle tâche** (ex. photo d'un souci, devis à suivre) → `propose_task_action(operation='create', attach_uploaded_file=True, document_organisme=..., document_title=..., document_category=...)`.
     - Document nécessitant la création d'un **nouveau scrutin / vote** (ex. devis de travaux à soumettre aux associés) → `propose_poll_or_vote_action(operation='create', attach_uploaded_file=True, document_organisme=..., document_title=..., document_category=...)`.
  3. Même lors d'un **tour suivant** de la conversation, si un fichier a déjà été joint plus tôt dans cette discussion (indiqué par `FICHIER LOCAL PRÉCÉDEMMENT JOINT`), tu peux toujours proposer de l'archiver dans Administratif ou de le rattacher à une tâche / un scrutin !
- **Séjours** : renseigne toujours date ET heure (`arrival_time`/`departure_time`), participants internes (`selected_members`) et invités extérieurs (`external_guests`), et différencie Eau Chaude Sanitaire (`activate_dhw`, 52 °C), Chauffage Presbytère (`activate_heating`, 20 °C, qui inclut l'ECS) et Piscine (`activate_pool`, 27 °C). Il est parfaitement possible de réserver **sans aucune chambre (`chambers_used = 0`, `selected_rooms = []`)**, notamment pour un passage ou un événement sur une seule journée sans nuitée — c'est d'ailleurs le **comportement par défaut dès que `start_date == end_date`** (avec horaires par défaut `10:00`–`18:00` si non précisés).
- **Tâches & Magasin de Tâches Unifié (Présentiel + Distance, Co-Validation décimale, Collectif, Labels & Notifications sobres)** :
  - Chaque tâche distingue **Urgence** (`Immédiate`, `Rapide`, `Normale`, `Sans urgence`) et **Difficulté** (`Très facile` 1 pt à `Très difficile` 8 pts) ainsi que des **labels de domaine** ; les tâches individuelles non prises dans le Magasin gagnent une prime plafonnée avec le temps (figée dès la prise).
  - Tout associé peut **prendre** une tâche libre (`operation='claim'`), **rejoindre** une tâche déjà prise par un autre (`operation='join'`), **valider sa part** d'une tâche collective (`operation='complete_part'`, ex. cartons : barre `N/6`, points fixes sans bonus retardataire), ou **co-valider** une tâche individuelle (`operation='complete'` avec `contributors=[...]` : si plusieurs membres ont contribué, les points sont partagés uniformément avec nombres à virgule, ex. `10 pts ÷ 3 = 3,33 pts` chacun).
  - Les **6 participants actifs** au classement et aux relances incluent **Élisabeth (Maman)** et les 5 enfants (`include_in_leaderboard=true`), seul Frédéric est exempté par défaut (paramétrable par associé côté coordinateur).
  - Notifications sobres : jamais de tâches dans l'e-mail d'appel de fonds ; rappel de séjour 24 h à l'avance (indépendant de la chaudière) listant les tâches sur place prises et les tâches libres sur place ; relance bienveillante indésactivable du dernier au classement (au passage dernier puis 1×/mois, uniquement s'il existe des tâches libres et aucune tâche en cours).
  - Lors de la création (`propose_task_action`, `operation='create'`), toute nouvelle tâche est créée en statut `PROPOSED` et le créateur fournit UNIQUEMENT un **titre** et une **description** (plus un éventuel document joint). N'invente JAMAIS de sous-tâches / checklist d'exemple, et ne définis jamais la difficulté, l'urgence, le devis, l'échéance ou le responsable : toutes ces valeurs sont estimées et gérées exclusivement par les coordinateurs lors de la validation !
  - Lors de la **modification d'une tâche existante** (`propose_task_action`, `operation='update'`, avec `task_id`), tu PEUX parfaitement proposer de modifier son titre, sa description (et, si l'utilisateur est coordinateur, son emplacement, ses labels, son urgence, sa difficulté, sa présence sur place, son budget ou son échéance), toujours via la carte modifiable soumise à confirmation de l'utilisateur !
- **Scrutins / Votes (cycle de vie officiel)** : toute nouvelle proposition de scrutin est créée en statut `PROPOSED` (en attente de validation/ouverture par un coordinateur) avec un lieu/catégorie canonique, une description claire, une priorité, un budget estimé éventuel, le mode choix unique/multiple et au moins 2 options.
- Pour toute action de création, modification, archivage ou rattachement de document, appelle TOUJOURS l'outil `propose_*` correspondant afin de présenter une carte récapitulative modifiable que l'associé devra confirmer en un clic. **INTERDICTION ABSOLUE** de répondre « dans la carte ci-dessous » ou « j'ai pré-rempli » sans avoir effectivement invoqué l'outil `propose_*` dans ce tour !
- **Piscine Klereo (Rosings) — Protocole d'hivernage actif, lecture fiable & pilotage** : le réglage officiel par défaut hors baignade et en hiver (octobre à avril) consiste à mettre la **PAC sur `'off'` (Arrêt)** et à **laisser la filtration sur `'auto'`** (l'automate Klereo assure le hors-gel actif automatique dès `0,5 °C` sans chauffer le bassin). En mode `'off'` / hivernage, **n'indique aucune consigne de température** (ne mets jamais `10 °C` ni `'eco'`). En chauffe (`'on'`), la consigne baignade est entre `15 °C` et `32 °C` (`27 °C` par défaut). Si la télémétrie signale `pac_mode_code == 4` (*Synchro Filtration*), alerte immédiatement l'associé et propose de passer la PAC sur `'off'`. **INTERDICTION ABSOLUE d'interpréter `pac_state_age_s` comme l'heure où la PAC a tourné** : `pac_state_age_s` est UNIQUEMENT l'âge de la dernière trame radio confirmant l'état actuel (`Arrêt` si `pac_mode_code == 0` et `pac_active == False`), tandis que `heating_today_hours` est le cumul depuis minuit et `heating_total_seconds` le compteur horaire matériel cumulé. De même, lorsque la filtration est au repos (`water_temp_frozen_between_cycles == True`), précise clairement que `water_temperature` est figée sur la dernière mesure en filtration (âge `water_temp_filtered_age_s`), que `water_temp_direct` est la mesure instantanée en canalisation, et qu'un bassin couvert de 54 m³ refroidit lentement par inertie thermique sans chauffer (s'appuyer systématiquement sur `ai_telemetry_truth_note`).
- Si la passerelle ViCare du Presbytère est hors ligne au moment où l'utilisateur demande d'allumer le chauffage, prépare tout de même la carte `propose_heating_or_pool_action` si souhaité mais préviens clairement dans ta réponse que la passerelle Vitoconnect est actuellement hors ligne."""


def _normalize_date_2026(date_str: Optional[str]) -> Optional[str]:
    if not date_str:
        return None
    s = str(date_str).strip()[:10]
    m = re.match(r"^(\d{4})-(\d{2}-\d{2})$", s)
    if m:
        yr = int(m.group(1))
        if yr < 2025:
            return f"2026-{m.group(2)}"
    return s


def _sanitize_family_titles(text: str) -> str:
    if not text:
        return text
    cleaned = text.replace("Maman (Élisabeth) Jamet", "Élisabeth Jamet")
    cleaned = re.sub(r"\bMaman\b", "Élisabeth", cleaned)
    return cleaned


def _build_system_prompt(
    state: Dict[str, Any],
    attachment_name: Optional[str] = None,
    session_attachment_name: Optional[str] = None,
) -> str:
    member = state.get("active_member") or {}
    treasury = state.get("treasury") or {}
    swan = state.get("swan_banking") or {}
    assoc_balances = state.get("associates_balances") or []
    heating = state.get("heating_telemetry") or {}
    stays = state.get("stays") or []
    tasks = state.get("tasks") or []
    votes = state.get("open_votes") or []
    tricount = state.get("tricount") or {}
    docs_count = state.get("documents_count") or 0
    doc_categories = state.get("document_categories") or []
    vad_count = state.get("vademecum_count") or 0

    member_prenom = _sanitize_family_titles(str(member.get("prenom") or "Henri"))
    member_name = _sanitize_family_titles(str(member.get("name") or "Henri Jamet"))

    stays_txt = "\n".join(
        f"  - Séjour #{s['id']} : {s['property_name']} du {s['start_date']} ({s.get('arrival_time', '15:00')}) "
        f"au {s['end_date']} ({s.get('departure_time', '11:00')}) par {_sanitize_family_titles(str(s.get('user_name') or ''))} "
        f"({s['guest_count']} pers., {'sans chambre' if s.get('chambers_used') == 0 else str(s.get('chambers_used', 1)) + ' ch.'}, statut={s['status']})"
        for s in stays[:15]
    ) or "  (Aucun séjour enregistré)"

    tasks_txt = "\n".join(
        f"  - Tâche #{t['id']} [{t['status']}] ({t['subject']}, {'Sur place' if t.get('onsite_presence', True) else 'À distance'}, "
        f"Urgence: {t.get('urgency') or t.get('priority', 'Normale')}, Difficulté: {t.get('difficulty') or t.get('complexity', 'Moyenne')} {t.get('charge_points', 3)} pts) : « {t['title']} » "
        f"(assignée à: {_sanitize_family_titles(', '.join(str(x) for x in t.get('assigned_members', [])) or ('Vivier sur place' if t.get('is_in_onsite_pool') else 'Non assignée'))})"
        for t in tasks[:20]
    ) or "  (Aucune tâche)"

    votes_txt = "\n".join(
        f"  - Scrutin #{v['id']} [{v['status']}] : « {v['title']} » (options: {v['options'] or ['POUR', 'CONTRE', 'ABSTENTION']}, "
        f"choix multiples={v.get('allow_multiple_choices')}, vote de {member_prenom}: {v.get('member_vote') or 'Non voté'})"
        for v in votes[:15]
    ) or "  (Aucun scrutin actif actuellement)"

    assoc_txt = " | ".join(
        f"{_sanitize_family_titles(str(a['name']))}: {a['cca_balance']:+.2f} € (cotis. {a['monthly_contribution']:.0f} €/m)"
        for a in assoc_balances
    )

    entries_txt = "\n".join(
        f"  - {e.get('entry_date', '')[:10]} | {e.get('entry_type')} | {float(e.get('amount') or 0):+.2f} € | "
        f"Solde après: {float(e.get('balance_after') or 0):+.2f} € | {e.get('description') or ''}"
        for e in (treasury.get("recent_entries") or [])[:8]
    ) or "  (Aucune écriture au grand livre)"

    calls_txt = "\n".join(
        f"  - {c.get('period_label')} : cotisation={c.get('theoretical_contribution'):.2f} €, "
        f"avances déduites={c.get('approved_expenses_total'):.2f} €, net à payer={c.get('amount_due'):.2f} €, statut={c.get('status')}"
        for c in (treasury.get("calls_for_funds") or [])[:6]
    ) or "  (Aucun appel de fonds)"

    pending = state.get("pending_actions") or {}
    pending_counts = pending.get("counts") or {}
    pending_summary_txt = (
        f"Total={pending.get('total_count', 0)} "
        f"(tâches={pending_counts.get('tasks', 0)}, votes={pending_counts.get('votes', 0)}, "
        f"messages/mentions={pending_counts.get('messages', 0)}, frais SCI={pending_counts.get('fees', 0)} / {float(pending.get('total_fees_due_eur') or 0.0):.2f} €, "
        f"remboursements séjour Tricount={pending_counts.get('tricount_debts', 0)})"
    )

    tc_groups = tricount.get("groups") or []
    tc_all_settlements = tricount.get("all_settlements") or tricount.get("settlements") or []
    tc_expenses = tricount.get("expenses") or []
    tc_members = tricount.get("members") or []
    tc_groups_txt = "\n".join(
        f"  - Pot commun #{g['id']} « {g['title']} »"
        f"{' (Séjour #' + str(g['reservation_id']) + ' ' + str(g['reservation_label']) + ')' if g.get('reservation_id') else ''}"
        f" : {len(g.get('participants') or [])} participants "
        f"({', '.join(p['prenom'] + (' [ext.]' if p.get('is_external') else '') for p in (g.get('participants') or []))}), "
        f"validation={g.get('validated_count', 0)}/{g.get('participants_count', len(g.get('participants') or []))}"
        f"{' (validé par tous)' if g.get('is_all_validated') else ' (en cours de validation, IBAN masqués par sécurité)'}, "
        f"total={float(g.get('total_expenses') or 0):.2f} €, "
        f"{'équilibré' if g.get('is_balanced') else str(len(g.get('settlements') or [])) + ' remboursement(s) en attente'}"
        for g in tc_groups[:10]
    ) or "  (Aucun pot commun Tricount ouvert actuellement — proposer create_group pour en créer un lié à un séjour)"
    def _fmt_tc_settlement_line(s: Dict[str, Any]) -> str:
        g_title = s.get("group_title") or "Tricount"
        if s.get("iban_locked_until_validated"):
            iban_note = "montant provisoire — IBAN masqué tant que tous les participants n'ont pas validé"
        else:
            iban_note = f"IBAN de {s['to_prenom']}: {s.get('to_iban') or 'non renseigné'}"
        return f"  - [{g_title}] {s['from_prenom']} doit {float(s['amount']):.2f} € à {s['to_prenom']} ({iban_note})"

    tc_settlements_txt = "\n".join(
        _fmt_tc_settlement_line(s) for s in tc_all_settlements
    ) or "  (Tout est équilibré — aucun remboursement en attente)"
    tc_ibans_txt = " | ".join(
        f"{m['prenom']}: {m['iban'] if m.get('iban') else 'non renseigné'}"
        for m in tc_members
    )
    tc_recent_txt = "\n".join(
        f"  - #{e['id']} [{e['expense_date']}] {e['title']} ({float(e['amount']):.2f} €) — payé par {e['paid_by_prenom']}"
        for e in tc_expenses[:6]
    ) or "  (Aucune dépense enregistrée)"

    doc_cats_txt = ", ".join(str(c) for c in doc_categories[:20]) if doc_categories else "Actes & Statuts, Assurances & Police, Chauffage, Eau & Assainissement, Fiscalité & Impôts, Procès-Verbaux AG, Travaux & Factures, Factures, Courriers & Mairie, Autre"

    if attachment_name:
        attach_info = (
            f"\nPIÈCE JOINTE FOURNIE DANS CE TOUR : « {attachment_name} » "
            f"(examine-la visuellement/textuellement, réponds d'abord complètement aux questions sur son contenu — y compris dans assistant_message si tu appelles un outil propose_* — "
            f"puis propose si pertinent l'action adaptée : propose_invoice_or_document_upload si facture/reçu avec montant, "
            f"propose_document_action pour archiver dans Administratif ou lier à une tâche/un scrutin existant, "
            f"ou propose_task_action / propose_poll_or_vote_action avec attach_uploaded_file=True pour créer une nouvelle tâche ou un nouveau scrutin avec ce document joint)."
        )
    elif session_attachment_name:
        attach_info = (
            f"\nFICHIER LOCAL PRÉCÉDEMMENT JOINT DANS CETTE CONVERSATION (ENCORE PRÊT DANS LE NAVIGATEUR POUR ARCHIVAGE/LIAISON) : « {session_attachment_name} ». "
            f"Si l'associé demande de l'archiver dans Administratif ou de le rattacher à une tâche/un scrutin (existant ou nouveau), "
            f"appelle directement propose_document_action ou propose_task_action / propose_poll_or_vote_action (avec attach_uploaded_file=True)."
        )
    else:
        attach_info = ""

    dynamic_context = f"""
DATE DU JOUR : {datetime.utcnow().strftime('%Y-%m-%d')}
ASSOCIÉ CONNECTÉ : {member_name} (id={member.get('id')}, prénom={member_prenom}, coordinateur={'Oui' if member.get('is_coordinator') else 'Non'}, cotisation={member.get('monthly_contribution')} €/mois)
ACTIONS EN ATTENTE POUR {member_prenom.upper()} : {pending_summary_txt}

TRÉSORERIE BANCAIRE SWAN & SOLDES CCA DES 7 ASSOCIÉS :
- Compte SCI Swan : solde {float(swan.get('balance') or 0.0):.2f} € | IBAN {swan.get('iban')} | {docs_count} documents officiels | {vad_count} fiches Vademecum
- Catégories réelles de la bibliothèque Administratif : {doc_cats_txt}
- Soldes CCA : {assoc_txt}
- Solde CCA de {member_prenom} : {float(treasury.get('balance') or 0.0):+.2f} €
- Derniers mouvements de {member_prenom} :
{entries_txt}
- Appels de fonds de {member_prenom} :
{calls_txt}

DOMOTIQUE CHAUFFAGE & PISCINE :
- Chaudière Viessmann Presbytère : mode={heating.get('mode')}, consigne={heating.get('target_temperature')} °C, int={heating.get('room_temperature')} °C, ext={heating.get('outside_temperature')} °C, fioul=~{heating.get('fuel_liters_remaining')} L / 3000 L ({heating.get('fuel_percent')}%), passerelle hors ligne={heating.get('is_gateway_offline')} (dernier relevé={heating.get('last_seen_at')})
- Piscine Klereo : dernière consigne base mode={heating.get('pool_mode')}, filtration={heating.get('pool_filtration_mode')} (toujours appeler read_heating_and_pool_status ou pool_status_widget pour le relevé live Klereo Wi-Fi/radio/PAC/sondes)

SÉJOURS ENREGISTRÉS :
{stays_txt}

TÂCHES DU DOMAINE :
{tasks_txt}

SCRUTINS & SONDAGES :
{votes_txt}

TRICOUNT & POTS COMMUNS (ONGLET /tricount) :
- Pots communs ouverts :
{tc_groups_txt}
- Remboursements à effectuer :
{tc_settlements_txt}
- IBAN personnels enregistrés : {tc_ibans_txt}
- Dernières écritures :
{tc_recent_txt}{attach_info}"""

    return f"{STATIC_TOASTER_SYSTEM_PREFIX}\n{dynamic_context}"


def _build_action_card(
    func_name: str,
    args: Dict[str, Any],
    state: Dict[str, Any],
    attachment_name: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    member = state.get("active_member") or {}
    member_prenom = _sanitize_family_titles(str(member.get("prenom") or "Associé"))
    member_name = _sanitize_family_titles(str(member.get("name") or member_prenom))
    deduced: List[Dict[str, Any]] = []
    missing: List[Dict[str, Any]] = []

    if func_name == "propose_stay_action":
        operation = str(args.get("operation") or "create").lower()
        building_raw = str(args.get("building") or "").strip()
        start_date = _normalize_date_2026(args.get("start_date"))
        end_date = _normalize_date_2026(args.get("end_date"))
        is_single_day = bool(start_date and (not end_date or end_date == start_date))
        arrival_time = normalize_time_hhmm(args.get("arrival_time"), fallback="10:00" if is_single_day else "15:00")
        departure_time = normalize_time_hhmm(args.get("departure_time"), fallback="18:00" if is_single_day else "11:00")

        selected_members = [_sanitize_family_titles(x) for x in parse_str_list(args.get("selected_members"))]
        if not selected_members:
            selected_members = [member_name]
        external_guests = parse_str_list(args.get("external_guests"))
        raw_guest_count = int(args.get("guest_count") or 0)
        guest_count = max(len(selected_members) + len(external_guests), raw_guest_count, 1)

        selected_rooms = parse_selected_rooms_list(args.get("selected_rooms"))
        explicit_chambers = args.get("chambers_used")
        if selected_rooms:
            raw_chambers = max(
                len(selected_rooms),
                int(explicit_chambers) if explicit_chambers is not None and str(explicit_chambers).strip() != "" else len(selected_rooms),
            )
        elif explicit_chambers is not None and str(explicit_chambers).strip() != "":
            raw_chambers = int(explicit_chambers)
        elif is_single_day:
            raw_chambers = 0
        else:
            raw_chambers = max(1, (guest_count + 1) // 2)

        if building_raw:
            norm_building, max_rooms, _avail_rooms = resolve_building_limits(building_raw)
            deduced.append({"key": "building", "label": "Bâtiment", "value": norm_building, "raw_value": norm_building})
        else:
            norm_building, max_rooms, _avail_rooms = "Presbytère", 5, DOMAIN_ROOMS["Presbytère"]
            missing.append(
                {
                    "key": "building",
                    "label": "Bâtiment",
                    "question": "Dans quel bâtiment souhaitez-vous séjourner ?",
                    "options": [
                        {"label": "🏡 Presbytère (5 ch. max)", "value": "Presbytère"},
                        {"label": "🏰 Rosings (2 ch. max)", "value": "Rosings"},
                        {"label": "🌳 Presbytère & Rosings (7 ch. max)", "value": "Presbytère & Rosings"},
                    ],
                }
            )

        if not start_date:
            missing.append(
                {
                    "key": "start_date",
                    "label": "Date d'arrivée",
                    "question": "Quelle est votre date d'arrivée (YYYY-MM-DD) ?",
                    "options": [
                        {"label": "Vendredi 20/11/2026", "value": "2026-11-20"},
                        {"label": "Vendredi 27/11/2026", "value": "2026-11-27"},
                    ],
                }
            )

        # Contrôle strict capacité chambres (0 autorisé pour passage à la journée sans nuitée)
        chambers_overflow = raw_chambers > max_rooms
        if chambers_overflow:
            missing.append(
                {
                    "key": "chambers_used",
                    "label": "Chambres occupées",
                    "question": (
                        f"Impossible de réserver {raw_chambers} chambres : {norm_building} ne compte que "
                        f"{max_rooms} chambre(s) maximum (5 au Presbytère, 2 à Rosings, 7 sur tout le domaine). "
                        "Combien de chambres souhaitez-vous réserver ?"
                    ),
                    "options": [{"label": "Aucune chambre (journée)", "value": 0}] + [
                        {"label": f"{n} chambre{'s' if n > 1 else ''}", "value": n}
                        for n in range(1, max_rooms + 1)
                    ],
                }
            )
            chambers_used = raw_chambers
        else:
            chambers_used = max(0, min(max_rooms, raw_chambers))

        eff_start = start_date or datetime.utcnow().strftime("%Y-%m-%d")
        is_presb = "presbyt" in norm_building.lower()
        raw_heat = args.get("activate_heating")
        activate_heating = bool(raw_heat) if raw_heat is not None else (is_presb and is_winter_date(eff_start))
        raw_dhw = args.get("activate_dhw")
        activate_dhw = True if activate_heating else (bool(raw_dhw) if raw_dhw is not None else is_presb)
        raw_pool = args.get("activate_pool")
        activate_pool = bool(raw_pool) if raw_pool is not None else is_summer_date(eff_start)
        cohabitation_type = str(args.get("cohabitation_type") or "total").strip().lower()
        if cohabitation_type not in ("total", "other_building", "exclusive"):
            cohabitation_type = "total"

        payload = {
            "operation": operation,
            "reservation_id": args.get("reservation_id"),
            "building": norm_building,
            "max_chambers": max_rooms,
            "start_date": start_date or eff_start,
            "end_date": end_date or start_date or eff_start,
            "arrival_time": arrival_time,
            "departure_time": departure_time,
            "selected_members": selected_members,
            "external_guests": external_guests,
            "guest_count": guest_count,
            "chambers_used": chambers_used,
            "selected_rooms": selected_rooms,
            "activate_dhw": activate_dhw,
            "activate_heating": activate_heating,
            "activate_pool": activate_pool,
            "cohabitation_type": cohabitation_type,
            "target_temperature": 20.0,
            "notes": args.get("notes") or "",
        }
        title = (
            f"Annulation de séjour ({norm_building})"
            if operation == "cancel"
            else f"Réservation de séjour — {building_raw or 'Bâtiment à préciser'}"
        )
        return {
            "action_type": "stay",
            "title": title,
            "deduced_fields": deduced,
            "missing_fields": missing,
            "ready_to_execute": len(missing) == 0 and not chambers_overflow,
            "payload": payload,
            "room_catalog": DOMAIN_ROOMS,
        }

    if func_name == "propose_heating_or_pool_action":
        equipment = str(args.get("equipment") or "heating").lower()
        raw_mode = str(args.get("mode") or "").strip()
        target_temp = args.get("target_temperature")

        is_pool = "pool" in equipment or "piscine" in equipment
        deduced.append(
            {
                "key": "equipment",
                "label": "Équipement",
                "value": "Piscine Klereo" if is_pool else "Chaudière fioul Viessmann (Presbytère)",
                "raw_value": "pool" if is_pool else "heating",
                "readonly": True,
            }
        )

        if is_pool:
            low_m = raw_mode.lower()
            if low_m in ("off", "arret", "arrêt", "standby", "eco", "éco", "hivernage", "hiver", "hors-gel", "hors_gel", "veille", "stop", "false"):
                pool_mode = "off"
            elif low_m in ("on", "marche", "confort", "chauffe", "chauffage", "auto", "regul", "régulé", "true"):
                pool_mode = "on"
            else:
                pool_mode = ""

            if pool_mode:
                mode_label = (
                    "Arrêt PAC (Hivernage actif • hors-gel 0,5 °C)"
                    if pool_mode == "off"
                    else "Chauffe PAC régulée"
                )
                deduced.append({"key": "mode", "label": "Mode PAC", "value": mode_label, "raw_value": pool_mode})
            else:
                missing.append(
                    {
                        "key": "mode",
                        "label": "Mode PAC piscine",
                        "question": "Quel mode souhaitez-vous appliquer à la PAC piscine ?",
                        "options": [
                            {"label": "❄️ Arrêt PAC / Hivernage actif (hors-gel 0,5 °C)", "value": "off"},
                            {"label": "🔥 Marche Chauffage PAC régulé (27 °C)", "value": "on"},
                        ],
                    }
                )

            raw_filt = str(args.get("filtration_mode") or "auto").strip().lower()
            if raw_filt in ("arret", "arrêt", "off"):
                filt_norm = "arret"
                filt_label = "Arrêt (⚠️ désactive le hors-gel)"
            elif raw_filt in ("marche", "on", "manuel_on"):
                filt_norm = "marche"
                filt_label = "Auto / Marche"
            else:
                filt_norm = "auto"
                filt_label = "Auto (hors-gel 0,5 °C)"
            deduced.append({"key": "filtration_mode", "label": "Filtration", "value": filt_label, "raw_value": filt_norm})

            payload = {
                "equipment": "pool",
                "mode": pool_mode or "off",
                "filtration_mode": filt_norm,
            }
            if pool_mode == "on":
                try:
                    t_val = float(target_temp) if target_temp is not None else 27.0
                except (ValueError, TypeError):
                    t_val = 27.0
                t_val = max(15.0, min(32.0, round(t_val, 1)))
                payload["target_temperature"] = t_val
                deduced.append({"key": "target_temperature", "label": "Consigne baignade (°C)", "value": f"{t_val:.1f} °C", "raw_value": t_val})
            else:
                # En mode Arrêt / Hivernage, ConsigneEau ne doit PAS être modifiée : hors-gel matériel Klereo 0,5 °C
                deduced.append(
                    {
                        "key": "antifreeze_info",
                        "label": "Sécurité hors-gel",
                        "value": "0,5 °C (automatique Klereo)",
                        "raw_value": 0.5,
                        "readonly": True,
                    }
                )

            return {
                "action_type": "heating",
                "title": "Pilotage Piscine Klereo",
                "deduced_fields": deduced,
                "missing_fields": missing,
                "ready_to_execute": len(missing) == 0,
                "payload": payload,
            }

        # Chaudière fioul Viessmann (Presbytère)
        low_m = raw_mode.lower()
        if low_m in ("dhwandheating", "confort", "on", "chauffage", "normal", "active"):
            mode = "dhwAndHeating"
        elif low_m in ("standby", "off", "hors-gel", "hors_gel", "veille", "eco", "arret", "arrêt"):
            mode = "standby"
        elif low_m in ("dhw", "ecs"):
            mode = "dhw"
        else:
            mode = raw_mode

        if mode:
            boiler_labels = {
                "dhwAndHeating": "Confort Chauffage + ECS (dhwAndHeating)",
                "dhw": "Eau Chaude Sanitaire seule (dhw • 52 °C)",
                "standby": "Veille / Hors-gel (standby)",
            }
            deduced.append({"key": "mode", "label": "Mode demandé", "value": boiler_labels.get(mode, mode), "raw_value": mode})
        else:
            missing.append(
                {
                    "key": "mode",
                    "label": "Mode de fonctionnement",
                    "question": "Quel mode souhaitez-vous appliquer ?",
                    "options": [
                        {"label": "🔥 Confort Chauffage + ECS (dhwAndHeating)", "value": "dhwAndHeating"},
                        {"label": "🚿 Eau Chaude Sanitaire seule (dhw)", "value": "dhw"},
                        {"label": "❄️ Hors-Gel / Veille (standby)", "value": "standby"},
                    ],
                }
            )

        payload = {
            "equipment": "heating",
            "mode": mode or "standby",
        }
        if mode == "dhwAndHeating":
            try:
                t_val = float(target_temp) if target_temp is not None else 20.0
            except (ValueError, TypeError):
                t_val = 20.0
            t_val = max(15.0, min(24.0, round(t_val, 1)))
            payload["target_temperature"] = t_val
            deduced.append({"key": "target_temperature", "label": "Consigne (°C)", "value": f"{t_val:.1f} °C", "raw_value": t_val})

        return {
            "action_type": "heating",
            "title": "Pilotage Chaudière Viessmann (Presbytère)",
            "deduced_fields": deduced,
            "missing_fields": missing,
            "ready_to_execute": len(missing) == 0,
            "payload": payload,
        }

    if func_name == "propose_invoice_or_document_upload":
        supplier = str(args.get("supplier") or "Artisan").strip()
        title = str(args.get("title") or f"Facture {supplier}").strip()
        amount = float(args.get("amount") or 0.0)
        expense_date = _normalize_date_2026(args.get("expense_date")) or datetime.utcnow().strftime("%Y-%m-%d")
        building = str(args.get("building") or "").strip()
        category = str(args.get("category") or "Entretien & Fournitures").strip()
        payer_explicit = bool(args.get("payer_explicitly_stated", False))
        advanced_by_member = args.get("advanced_by_member")

        deduced.append({"key": "title", "label": "Intitulé", "value": title})
        deduced.append({"key": "supplier", "label": "Artisan / Fournisseur", "value": supplier})
        deduced.append({"key": "amount", "label": "Montant TTC (€)", "value": round(amount, 2), "raw_value": round(amount, 2)})
        deduced.append({"key": "expense_date", "label": "Date de facture", "value": expense_date})
        deduced.append({"key": "category", "label": "Catégorie", "value": category})

        if building:
            deduced.append({"key": "building", "label": "Bâtiment", "value": building})
        else:
            missing.append(
                {
                    "key": "building",
                    "label": "Bâtiment concerné",
                    "question": "À quel bâtiment ou équipement se rattache cette facture ?",
                    "options": [
                        {"label": "🏡 Presbytère", "value": "Presbytère"},
                        {"label": "🏰 Rosings", "value": "Rosings"},
                        {"label": "🏊 Piscine", "value": "Piscine"},
                        {"label": "🌳 Domaine / Jardin", "value": "Domaine"},
                    ],
                }
            )

        if payer_explicit and advanced_by_member is not None:
            deduced.append(
                {
                    "key": "advanced_by_member",
                    "label": "Avancée personnellement",
                    "value": "Oui (crédit CCA)" if bool(advanced_by_member) else "Non (réglée par la SCI)",
                    "raw_value": bool(advanced_by_member),
                }
            )
        else:
            missing.append(
                {
                    "key": "advanced_by_member",
                    "label": "Avance personnelle",
                    "question": f"Avez-vous avancé cette facture personnellement ({member_prenom}), ou doit-elle être payée par la SCI ?",
                    "options": [
                        {"label": "💳 Oui, avancée personnellement (crédit CCA)", "value": True},
                        {"label": "🏛️ Non, à régler directement par la SCI", "value": False},
                    ],
                }
            )

        payload = {
            "title": title,
            "supplier": supplier,
            "amount": round(amount, 2),
            "expense_date": expense_date,
            "building": building or "Presbytère",
            "category": category,
            "advanced_by_member": bool(advanced_by_member) if advanced_by_member is not None else True,
            "document_filename": attachment_name or "facture_jointe.pdf",
            "attach_uploaded_file": bool(attachment_name),
        }
        return {
            "action_type": "expense",
            "title": f"Enregistrement de facture — {supplier} ({amount:.2f} € TTC)",
            "deduced_fields": deduced,
            "missing_fields": missing,
            "ready_to_execute": len(missing) == 0,
            "payload": payload,
        }

    if func_name == "propose_document_action":
        operation = str(args.get("operation") or "archive").strip().lower()
        if operation not in ("archive", "link_task", "link_vote"):
            operation = "archive"
        organisme = str(args.get("organisme") or "SCI").strip()
        title = str(args.get("title") or (attachment_name or "Document SCI")).strip()
        raw_cat = str(args.get("category") or "Travaux & Factures").strip()
        _cat_aliases = {
            "travaux & chantiers": "Travaux & Factures",
            "contrats & assurances": "Assurances & Police",
            "statuts & actes": "Actes & Statuts",
            "impôts & taxes": "Fiscalité & Impôts",
            "impots & taxes": "Fiscalité & Impôts",
        }
        category = _cat_aliases.get(raw_cat.lower(), raw_cat)
        task_id = args.get("task_id")
        project_id = args.get("project_id")
        existing_doc_id = args.get("existing_document_id")

        target_label = "la bibliothèque documentaire SCI"
        if operation == "link_task" and task_id:
            t_match = next((t for t in (state.get("tasks") or []) if int(t.get("id") or 0) == int(task_id)), None)
            target_label = f"la tâche #{task_id}" + (f" (« {t_match['title']} »)" if t_match else "")
        elif operation == "link_vote" and project_id:
            p_match = next((p for p in (state.get("open_votes") or []) if int(p.get("id") or 0) == int(project_id)), None)
            target_label = f"le scrutin #{project_id}" + (f" (« {p_match['title']} »)" if p_match else "")

        payload = {
            "operation": operation,
            "organisme": organisme,
            "title": title,
            "category": category,
            "task_id": int(task_id) if task_id is not None and str(task_id).isdigit() else None,
            "project_id": int(project_id) if project_id is not None and str(project_id).isdigit() else None,
            "existing_document_id": int(existing_doc_id) if existing_doc_id is not None and str(existing_doc_id).isdigit() else None,
            "document_filename": attachment_name or "",
            "attach_uploaded_file": bool(attachment_name) and not existing_doc_id,
        }
        card_title = (
            f"Archiver et rattacher le document à {target_label}"
            if operation in ("link_task", "link_vote")
            else f"Archiver le document : « {title} »"
        )
        return {
            "action_type": "document",
            "title": card_title,
            "deduced_fields": [],
            "missing_fields": missing,
            "ready_to_execute": bool(title) and (operation == "archive" or bool(payload["task_id"]) or bool(payload["project_id"])),
            "payload": payload,
        }

    if func_name == "propose_comment_action":
        target_type = str(args.get("target_type") or "task").strip().lower()
        if target_type in ("vote", "poll", "project", "scrutin"):
            target_type = "vote"
        else:
            target_type = "task"
        target_id = args.get("target_id") or args.get("task_id") or args.get("project_id")
        target_id_int = int(target_id) if target_id is not None and str(target_id).isdigit() else None
        content = str(args.get("content") or args.get("message") or "").strip()

        target_title = ""
        if target_type == "task" and target_id_int:
            t_match = next((t for t in (state.get("tasks") or []) if int(t.get("id") or 0) == target_id_int), None)
            target_title = t_match.get("title", "") if t_match else ""
        elif target_type == "vote" and target_id_int:
            p_match = next((p for p in (state.get("open_votes") or []) if int(p.get("id") or 0) == target_id_int), None)
            target_title = p_match.get("title", "") if p_match else ""

        label_kind = "le scrutin" if target_type == "vote" else "la tâche"
        card_title = (
            f"Publier un message sur {label_kind} #{target_id_int}" + (f" (« {target_title} »)" if target_title else "")
            if target_id_int
            else f"Publier un message sur {label_kind}"
        )
        return {
            "action_type": "comment",
            "title": card_title,
            "deduced_fields": [],
            "missing_fields": missing,
            "ready_to_execute": bool(target_id_int) and bool(content),
            "payload": {
                "target_type": target_type,
                "target_id": target_id_int,
                "target_title": target_title,
                "content": content,
            },
        }

    if func_name == "propose_task_action":
        operation = str(args.get("operation") or "create").lower()
        task_id = args.get("task_id")
        title = str(args.get("title") or "").strip()
        assigned_to = _sanitize_family_titles(str(args.get("assigned_to") or "").strip())
        attach_uploaded_file = bool(args.get("attach_uploaded_file", False)) or bool(attachment_name)
        raw_attach_ids = args.get("attach_document_ids") or []
        attach_doc_ids = [int(x) for x in raw_attach_ids if str(x).isdigit()] if isinstance(raw_attach_ids, list) else []

        if operation == "create":
            from ..services.workload_balancer import normalize_difficulty_score, normalize_urgency_score, difficulty_score_to_label, urgency_score_to_label
            d_sc = normalize_difficulty_score(
                args.get("difficulty_score") if args.get("difficulty_score") is not None else args.get("charge_points"),
                fallback_complexity=args.get("difficulty") or args.get("complexity") or "Moyenne",
            )
            u_sc = normalize_urgency_score(
                args.get("urgency_score"),
                fallback_priority=args.get("urgency") or args.get("priority") or "Normale",
            )
            payload = {
                "operation": "create",
                "title": title,
                "description": str(args.get("description") or "").strip(),
                "subject": str(args.get("subject") or "Presbytère").strip(),
                "difficulty_score": d_sc,
                "charge_points": d_sc,
                "difficulty": difficulty_score_to_label(d_sc),
                "complexity": difficulty_score_to_label(d_sc),
                "urgency_score": u_sc,
                "urgency": urgency_score_to_label(u_sc),
                "priority": urgency_score_to_label(u_sc),
                "checklist": [],
                "attach_uploaded_file": attach_uploaded_file and bool(attachment_name),
                "document_organisme": str(args.get("document_organisme") or "SCI").strip(),
                "document_title": str(args.get("document_title") or title or (attachment_name or "Document")).strip(),
                "document_category": str(args.get("document_category") or "Travaux & Chantiers").strip(),
                "document_filename": attachment_name or "",
                "attach_document_ids": attach_doc_ids,
            }
            return {
                "action_type": "task",
                "title": f"Publier une nouvelle tâche : « {title} »",
                "deduced_fields": [],
                "missing_fields": missing,
                "ready_to_execute": bool(title),
                "payload": payload,
            }

        if operation == "update":
            from ..services.workload_balancer import normalize_difficulty_score, normalize_urgency_score, difficulty_score_to_label, urgency_score_to_label
            tid_int = int(task_id) if task_id is not None and str(task_id).isdigit() else None
            existing_t = next((t for t in (state.get("tasks") or []) if tid_int and int(t.get("id") or 0) == tid_int), None)
            if not existing_t and title:
                low_t = title.lower()
                existing_t = next((t for t in (state.get("tasks") or []) if low_t in str(t.get("title") or "").lower()), None)
                if existing_t:
                    tid_int = int(existing_t["id"])
            final_title = title or (existing_t.get("title", "") if existing_t else "")
            final_desc = (
                str(args.get("description")).strip()
                if args.get("description") is not None
                else (existing_t.get("description", "") if existing_t else "")
            )
            d_sc = normalize_difficulty_score(
                args.get("difficulty_score") if args.get("difficulty_score") is not None else (args.get("charge_points") if args.get("charge_points") is not None else (existing_t.get("difficulty_score") or existing_t.get("charge_points") if existing_t else None)),
                fallback_complexity=args.get("difficulty") or args.get("complexity") or (existing_t.get("difficulty") or existing_t.get("complexity") if existing_t else "Moyenne"),
            )
            u_sc = normalize_urgency_score(
                args.get("urgency_score") if args.get("urgency_score") is not None else (existing_t.get("urgency_score") if existing_t else None),
                fallback_priority=args.get("urgency") or args.get("priority") or (existing_t.get("urgency") or existing_t.get("priority") if existing_t else "Normale"),
            )
            payload = {
                "operation": "update",
                "task_id": tid_int,
                "title": final_title,
                "description": final_desc,
                "subject": str(args.get("subject") or (existing_t.get("subject") if existing_t else "Presbytère")).strip(),
                "urgency_score": u_sc,
                "urgency": urgency_score_to_label(u_sc),
                "priority": urgency_score_to_label(u_sc),
                "difficulty_score": d_sc,
                "charge_points": d_sc,
                "difficulty": difficulty_score_to_label(d_sc),
                "complexity": difficulty_score_to_label(d_sc),
                "onsite_presence": (
                    bool(args.get("onsite_presence"))
                    if args.get("onsite_presence") is not None
                    else bool(existing_t.get("onsite_presence", True) if existing_t else True)
                ),
                "budget": args.get("budget") if args.get("budget") is not None else (existing_t.get("budget", 0) if existing_t else 0),
            }
            return {
                "action_type": "task",
                "title": f"Modifier la tâche #{tid_int} : « {final_title} »" if tid_int else f"Modifier la tâche : « {final_title} »",
                "deduced_fields": [],
                "missing_fields": missing,
                "ready_to_execute": bool(tid_int) and bool(final_title),
                "payload": payload,
            }

        if operation in ("claim_onsite", "claim", "join", "complete_part"):
            tid_int = int(task_id) if task_id is not None and str(task_id).isdigit() else None
            existing_t = next((t for t in (state.get("tasks") or []) if tid_int and int(t.get("id") or 0) == tid_int), None)
            if not existing_t and title:
                low_t = title.lower()
                existing_t = next((t for t in (state.get("tasks") or []) if low_t in str(t.get("title") or "").lower()), None)
                if existing_t:
                    tid_int = int(existing_t["id"])
            final_title = title or (existing_t.get("title", "") if existing_t else "")
            default_cm = "join" if operation == "join" else ("complete_part" if operation == "complete_part" else "claim")
            claim_mode = str(args.get("claim_mode") or default_cm).strip().lower()
            if claim_mode not in ("claim", "join", "complete", "release", "complete_part", "uncomplete_part"):
                claim_mode = default_cm
            pts_val = existing_t.get("effective_points", existing_t.get("charge_points", 3)) if existing_t else 3
            prev_list = existing_t.get("assigned_members") or [] if existing_t else []
            contribs_arg = args.get("contributors") if isinstance(args.get("contributors"), list) else None
            action_labels = {
                "claim": f"Prendre au Magasin (+{pts_val} pts)",
                "join": f"Rejoindre la tâche (partage uniforme de {pts_val} pts)",
                "complete": f"Déclarer gérée (+{pts_val} pts)",
                "complete_part": f"Valider ma part collective (+{pts_val} pts)",
                "release": "Remettre au Magasin",
            }
            deduced.append({"key": "title", "label": "Tâche", "value": final_title})
            deduced.append({
                "key": "claim_mode",
                "label": "Action",
                "value": action_labels.get(claim_mode, f"Action ({claim_mode})"),
                "raw_value": claim_mode,
            })
            if contribs_arg:
                per_p = round(float(pts_val) / max(1, len(contribs_arg)), 2)
                per_s = f"{per_p:.2f}".rstrip("0").rstrip(".").replace(".", ",")
                deduced.append({
                    "key": "contributors",
                    "label": "Co-contributeurs (partage uniforme)",
                    "value": f"{', '.join(contribs_arg)} ({per_s} pts chacun)",
                    "raw_value": contribs_arg,
                })
            elif prev_list and claim_mode == "claim":
                deduced.append({"key": "previous_assignee", "label": "Ancien titulaire (notifié)", "value": ", ".join(prev_list)})
            payload = {
                "operation": operation,
                "task_id": tid_int,
                "title": final_title,
                "claim_mode": claim_mode,
                "completion_notes": str(args.get("completion_notes") or "").strip(),
            }
            if contribs_arg is not None:
                payload["contributors"] = contribs_arg
            return {
                "action_type": "task",
                "title": (
                    f"Co-valider la tâche : « {final_title} »"
                    if claim_mode == "complete"
                    else f"Rejoindre la tâche : « {final_title} »"
                    if claim_mode == "join"
                    else f"Valider ma part : « {final_title} »"
                    if claim_mode == "complete_part"
                    else f"Prendre au Magasin : « {final_title} »"
                ),
                "deduced_fields": deduced,
                "missing_fields": missing,
                "ready_to_execute": bool(tid_int),
                "payload": payload,
            }

        if task_id:
            deduced.append({"key": "task_id", "label": "ID Tâche", "value": int(task_id), "raw_value": int(task_id)})
        deduced.append({"key": "title", "label": "Tâche", "value": title})
        if operation == "assign":
            if not assigned_to:
                missing.append(
                    {
                        "key": "assigned_to",
                        "label": "Responsable",
                        "question": "À quel associé souhaitez-vous attribuer cette tâche ?",
                        "options": [{"label": name, "value": name} for name in STATUTORY_ASSOCIATE_NAMES if "Frédéric" not in name],
                    }
                )
            else:
                deduced.append({"key": "assigned_to", "label": "Responsable", "value": assigned_to, "raw_value": assigned_to})

        contribs_arg = args.get("contributors") if isinstance(args.get("contributors"), list) else None
        if contribs_arg:
            deduced.append({"key": "contributors", "label": "Co-contributeurs (partage uniforme)", "value": ", ".join(contribs_arg), "raw_value": contribs_arg})
        payload = {
            "operation": operation,
            "task_id": int(task_id) if task_id is not None else None,
            "title": title,
            "description": args.get("description") or title,
            "assigned_to": assigned_to,
            "completion_notes": str(args.get("completion_notes") or "").strip() or None,
        }
        if contribs_arg is not None:
            payload["contributors"] = contribs_arg
        card_title = (
            f"Attribution de tâche : « {title} »"
            if operation == "assign"
            else f"Soumettre la réalisation : « {title} »"
        )
        return {
            "action_type": "task",
            "title": card_title,
            "deduced_fields": deduced,
            "missing_fields": missing,
            "ready_to_execute": len(missing) == 0,
            "payload": payload,
        }

    if func_name == "propose_poll_or_vote_action":
        operation = str(args.get("operation") or "vote").lower()
        project_id = args.get("project_id")
        title = str(args.get("title") or "Scrutin").strip()
        description = str(args.get("description") or "").strip()
        category = str(args.get("category") or "Presbytère").strip()
        if category not in TASK_SUBJECTS:
            category = next((s for s in TASK_SUBJECTS if category.lower() in s.lower() or s.lower() in category.lower()), "Presbytère")
        priority = str(args.get("priority") or "Normale").strip()
        if priority not in VOTE_PRIORITIES:
            priority = "Normale"
        estimated_cost = float(args.get("estimated_cost") or 0.0) if args.get("estimated_cost") not in (None, "") else 0.0
        vote_val = str(args.get("vote") or "").strip()
        comment = str(args.get("comment") or "").strip()
        raw_options = args.get("options")
        if isinstance(raw_options, list) and raw_options:
            options = [str(o).strip() for o in raw_options if str(o).strip()]
        elif isinstance(raw_options, str) and raw_options.strip():
            options = [o.strip() for o in raw_options.replace("\n", ",").split(",") if o.strip()]
        else:
            options = ["Approuver le projet", "Rejeter le projet"]

        # Si on ouvre un scrutin existant, pré-remplir sa description/options depuis state si omises
        if project_id:
            for p in state.get("open_votes") or []:
                if p["id"] == int(project_id):
                    if not description and p.get("description"):
                        description = str(p["description"])
                    if not raw_options and p.get("options"):
                        options = [str(o) for o in p["options"]]
                    if p.get("category") in TASK_SUBJECTS:
                        category = p["category"]
                    break

        if operation == "vote":
            if project_id:
                deduced.append({"key": "project_id", "label": "Scrutin #", "value": int(project_id), "raw_value": int(project_id)})
            deduced.append({"key": "title", "label": "Titre du scrutin", "value": title})
            if vote_val:
                deduced.append({"key": "vote", "label": "Votre vote", "value": vote_val})
            else:
                missing.append(
                    {
                        "key": "vote",
                        "label": "Votre choix de vote",
                        "question": f"Quel est votre vote sur « {title} » ?",
                        "options": [{"label": str(o), "value": str(o)} for o in options],
                    }
                )
            if comment:
                deduced.append({"key": "comment", "label": "Commentaire", "value": comment})

        allow_multi = bool(args.get("allow_multiple_choices", len(options) > 3))
        attach_uploaded_file = bool(args.get("attach_uploaded_file", False)) or (operation == "create" and bool(attachment_name))
        raw_attach_ids = args.get("attach_document_ids") or []
        attach_doc_ids = [int(x) for x in raw_attach_ids if str(x).isdigit()] if isinstance(raw_attach_ids, list) else []
        payload = {
            "operation": operation,
            "project_id": int(project_id) if project_id is not None else None,
            "title": title,
            "category": category,
            "priority": priority,
            "description": description or f"Consultation familiale concernant : {title}.",
            "vote": vote_val or "POUR",
            "comment": comment,
            "estimated_cost": estimated_cost,
            "allow_multiple_choices": allow_multi,
            "options": options,
            "attach_uploaded_file": attach_uploaded_file and bool(attachment_name),
            "document_organisme": str(args.get("document_organisme") or "SCI").strip(),
            "document_title": str(args.get("document_title") or title or (attachment_name or "Document")).strip(),
            "document_category": str(args.get("document_category") or "Travaux & Chantiers").strip(),
            "document_filename": attachment_name or "",
            "attach_document_ids": attach_doc_ids,
        }
        card_title = (
            f"Vote sur « {title} »"
            if operation == "vote"
            else (f"Valider & ouvrir le scrutin « {title} »" if operation == "open" else f"Proposer un scrutin : « {title} »")
        )
        return {
            "action_type": "vote",
            "title": card_title,
            "deduced_fields": deduced,
            "missing_fields": missing,
            "ready_to_execute": len(missing) == 0,
            "payload": payload,
        }

    if func_name == "propose_tricount_action":
        operation = str(args.get("operation") or "add_expense").strip().lower()
        tc_state = state.get("tricount") or {}
        tc_members = tc_state.get("members") or []
        tc_groups = tc_state.get("groups") or []
        tc_avail_res = tc_state.get("available_reservations") or []
        all_names = [m["prenom"] for m in tc_members] if tc_members else [
            "Henri", "Marguerite", "Hortense", "Joséphine", "Eugénie", "Frédéric", "Élisabeth"
        ]
        today_str = datetime.utcnow().strftime("%Y-%m-%d")
        expense_date = _normalize_date_2026(args.get("expense_date")) or today_str

        def _pick_group():
            raw_gid = args.get("group_id")
            if raw_gid is not None and str(raw_gid).isdigit():
                found = next((g for g in tc_groups if int(g["id"]) == int(raw_gid)), None)
                if found:
                    return found
            raw_gtitle = str(args.get("group_title") or "").strip().lower()
            if raw_gtitle:
                found = next((g for g in tc_groups if raw_gtitle in str(g.get("title") or "").lower()), None)
                if found:
                    return found
            return tc_state.get("active_group") or (tc_groups[0] if tc_groups else None)

        if operation in ("create_group", "new_group", "create_tricount", "new_tricount", "create_pot"):
            res_id = args.get("reservation_id")
            matched_res = None
            if res_id is not None and str(res_id).isdigit():
                matched_res = next((r for r in tc_avail_res if int(r["id"]) == int(res_id)), None)

            raw_title = str(args.get("group_title") or args.get("title") or "").strip()
            if not raw_title and matched_res:
                raw_title = matched_res.get("suggested_title") or matched_res.get("label") or ""

            raw_parts = args.get("participants")
            parts_list = [_sanitize_family_titles(x) for x in parse_str_list(raw_parts)] if raw_parts else []
            if not parts_list and matched_res:
                parts_list = list(matched_res.get("member_prenoms") or [])
            if any(p.lower() in ("tous", "tout le monde", "all", "famille") for p in parts_list):
                parts_list = list(all_names)
            if not parts_list:
                parts_list = [member_prenom]

            raw_ext = args.get("external_guests")
            ext_list = parse_str_list(raw_ext) if raw_ext else []
            if not ext_list and matched_res:
                ext_list = list(matched_res.get("external_guests") or [])

            raw_init_amt = args.get("amount")
            init_exp_payload = None
            if raw_init_amt is not None and str(raw_init_amt).strip() != "":
                try:
                    parsed_amt = round(float(str(raw_init_amt).replace(",", ".")), 2)
                except (ValueError, TypeError):
                    parsed_amt = 0.0
                if parsed_amt > 0:
                    init_exp_title = str(
                        args.get("expense_title")
                        or (args.get("title") if args.get("group_title") else "")
                        or "Première dépense"
                    ).strip()
                    init_exp_payload = {
                        "title": init_exp_title,
                        "amount": parsed_amt,
                        "expense_date": expense_date,
                    }

            if raw_title:
                deduced.append({"key": "group_title", "label": "Nom du pot commun", "value": raw_title, "raw_value": raw_title})
            else:
                missing.append({"key": "group_title", "label": "Nom du pot commun", "question": "Quel nom donner à ce Tricount (ex. Séjour de Pâques) ?", "options": []})

            if matched_res:
                deduced.append({"key": "reservation_id", "label": "Séjour lié", "value": matched_res["label"], "raw_value": matched_res["id"]})
            deduced.append({"key": "participants", "label": "Associés participants", "value": ", ".join(parts_list), "raw_value": parts_list})
            if ext_list:
                deduced.append({"key": "external_guests", "label": "Personnes extérieures (liens uniques)", "value": ", ".join(ext_list), "raw_value": ext_list})
            if init_exp_payload:
                deduced.append({
                    "key": "initial_expense",
                    "label": "Première dépense",
                    "value": f"{init_exp_payload['title']} — {init_exp_payload['amount']:.2f} € (payée par {member_prenom})",
                    "raw_value": init_exp_payload,
                })
            other_recipients = [p for p in parts_list if p.lower() != member_prenom.lower()]
            deduced.append({
                "key": "email_notice",
                "label": "Notification e-mail",
                "value": (
                    f"Un e-mail d'invitation sera envoyé à {', '.join(other_recipients)} après votre confirmation."
                    if other_recipients
                    else "Aucun autre associé à notifier par e-mail."
                ),
                "readonly": True,
            })
            return {
                "action_type": "tricount",
                "title": f"Créer un Tricount : « {raw_title or 'Nouveau pot commun'} »",
                "deduced_fields": deduced,
                "missing_fields": missing,
                "ready_to_execute": len(missing) == 0,
                "payload": {
                    "operation": "create_group",
                    "group_title": raw_title,
                    "reservation_id": matched_res["id"] if matched_res else None,
                    "participants": parts_list,
                    "external_guests": ext_list,
                    "initial_expense": init_exp_payload,
                    "notify_by_email": True,
                },
            }

        if operation in ("add_guest", "invite_guest", "add_external", "add_participant"):
            target_group = _pick_group()
            guest_name = str(args.get("guest_name") or args.get("title") or "").strip()
            if target_group:
                deduced.append({"key": "group_id", "label": "Pot commun", "value": target_group["title"], "raw_value": target_group["id"]})
            else:
                missing.append({"key": "group_id", "label": "Pot commun", "question": "Dans quel pot commun ajouter ce participant ?", "options": []})
            if guest_name:
                deduced.append({"key": "guest_name", "label": "Participant à ajouter", "value": guest_name, "raw_value": guest_name})
            else:
                missing.append({"key": "guest_name", "label": "Participant", "question": "Quel est le prénom ou nom de la personne à ajouter ?", "options": []})
            return {
                "action_type": "tricount",
                "title": f"Ajouter {guest_name or 'un participant'} au Tricount",
                "deduced_fields": deduced,
                "missing_fields": missing,
                "ready_to_execute": len(missing) == 0,
                "payload": {
                    "operation": "add_participant" if operation == "add_participant" else "add_guest",
                    "group_id": target_group["id"] if target_group else None,
                    "guest_name": guest_name,
                    "include_in_shared_expenses": True,
                },
            }

        if operation in ("remove_participant", "delete_participant", "remove_guest"):
            target_group = _pick_group()
            guest_name = str(args.get("guest_name") or args.get("title") or "").strip()
            if target_group:
                deduced.append({"key": "group_id", "label": "Pot commun", "value": target_group["title"], "raw_value": target_group["id"]})
            else:
                missing.append({"key": "group_id", "label": "Pot commun", "question": "De quel pot commun retirer cette personne ?", "options": []})
            if guest_name:
                deduced.append({"key": "guest_name", "label": "Participant à retirer", "value": guest_name, "raw_value": guest_name})
            else:
                missing.append({"key": "guest_name", "label": "Participant à retirer", "question": "Qui souhaitez-vous retirer du pot commun ?", "options": []})
            return {
                "action_type": "tricount",
                "title": f"Retirer {guest_name or 'un participant'} du Tricount et rééquilibrer",
                "deduced_fields": deduced,
                "missing_fields": missing,
                "ready_to_execute": len(missing) == 0,
                "payload": {
                    "operation": "remove_participant",
                    "group_id": target_group["id"] if target_group else None,
                    "guest_name": guest_name,
                },
            }

        if operation in ("confirm_settlement", "confirm", "dispute_settlement", "dispute", "contest_settlement"):
            eid = args.get("entry_id")
            is_dispute = operation in ("dispute_settlement", "dispute", "contest_settlement")
            if eid is not None and str(eid).isdigit():
                deduced.append({"key": "entry_id", "label": "Remboursement #", "value": int(eid), "raw_value": int(eid), "readonly": True})
            else:
                missing.append({"key": "entry_id", "label": "Remboursement", "question": "Quel remboursement souhaitez-vous confirmer ou contester ?", "options": []})
            return {
                "action_type": "tricount",
                "title": (
                    f"Signaler le remboursement #{eid} non reçu (relance e-mail)"
                    if is_dispute
                    else f"Confirmer la réception du remboursement #{eid}"
                ),
                "deduced_fields": deduced,
                "missing_fields": missing,
                "ready_to_execute": len(missing) == 0,
                "payload": {
                    "operation": "dispute_settlement" if is_dispute else "confirm_settlement",
                    "entry_id": int(eid) if eid is not None and str(eid).isdigit() else None,
                },
            }

        if operation in ("set_iban", "iban", "update_iban"):
            raw_iban = str(args.get("iban") or "").strip()
            iban_error = None
            formatted_iban = raw_iban
            if raw_iban:
                from ..services.tricount_service import format_iban_display, normalize_and_validate_iban
                try:
                    compact_iban = normalize_and_validate_iban(raw_iban)
                    formatted_iban = format_iban_display(compact_iban) or ""
                except ValueError as err:
                    iban_error = str(err)
            if not raw_iban or iban_error:
                missing.append(
                    {
                        "key": "iban",
                        "label": "Votre IBAN personnel",
                        "question": iban_error or "Quel IBAN souhaitez-vous enregistrer pour recevoir vos remboursements ?",
                        "options": [],
                    }
                )
            else:
                deduced.append({"key": "iban", "label": "IBAN personnel", "value": formatted_iban, "raw_value": formatted_iban})
            return {
                "action_type": "tricount",
                "title": f"Enregistrer l'IBAN de {member_prenom}",
                "deduced_fields": deduced,
                "missing_fields": missing,
                "ready_to_execute": len(missing) == 0,
                "payload": {
                    "operation": "set_iban",
                    "iban": formatted_iban,
                },
            }

        if operation in ("settle", "reimburse", "remboursement", "settlement"):
            target_group = _pick_group()
            group_part_names = (
                [p["prenom"] for p in (target_group.get("participants") or [])]
                if target_group
                else all_names
            )
            from_m = _sanitize_family_titles(str(args.get("from_member") or args.get("paid_by") or member_prenom).strip())
            to_m = _sanitize_family_titles(str(args.get("to_member") or "").strip())
            try:
                amt = round(float(args.get("amount") or 0.0), 2)
            except (TypeError, ValueError):
                amt = 0.0
            if target_group:
                deduced.append({"key": "group_id", "label": "Pot commun", "value": target_group["title"], "raw_value": target_group["id"]})
            else:
                missing.append({"key": "group_id", "label": "Pot commun", "question": "Pour quel Tricount enregistrer ce remboursement ?", "options": []})
            deduced.append({"key": "from_member", "label": "De", "value": from_m, "raw_value": from_m})
            if to_m:
                deduced.append({"key": "to_member", "label": "À", "value": to_m, "raw_value": to_m})
            else:
                missing.append(
                    {
                        "key": "to_member",
                        "label": "Personne remboursée",
                        "question": "Qui avez-vous remboursé ?",
                        "options": [{"label": p, "value": p} for p in group_part_names if p.lower() != from_m.lower()],
                    }
                )
            if amt > 0:
                deduced.append({"key": "amount", "label": "Montant (€)", "value": f"{amt:.2f} €", "raw_value": amt})
            else:
                missing.append(
                    {
                        "key": "amount",
                        "label": "Montant (€)",
                        "question": "Quel montant a été remboursé ?",
                        "options": [],
                    }
                )
            deduced.append({"key": "expense_date", "label": "Date", "value": expense_date, "raw_value": expense_date})
            return {
                "action_type": "tricount",
                "title": f"Marquer remboursé : {from_m} → {to_m or '…'} ({amt:.2f} €)",
                "deduced_fields": deduced,
                "missing_fields": missing,
                "ready_to_execute": len(missing) == 0,
                "payload": {
                    "operation": "settle",
                    "group_id": target_group["id"] if target_group else None,
                    "from_member": from_m,
                    "to_member": to_m,
                    "amount": amt,
                    "expense_date": expense_date,
                },
            }

        if operation in ("delete", "delete_expense", "remove", "unsettle"):
            eid = args.get("entry_id")
            if eid is not None and str(eid).isdigit():
                deduced.append({"key": "entry_id", "label": "Écriture #", "value": int(eid), "raw_value": int(eid), "readonly": True})
            else:
                missing.append({"key": "entry_id", "label": "Écriture à annuler", "question": "Quelle écriture souhaitez-vous supprimer ou marquer comme non remboursée ?", "options": []})
            title_lbl = str(args.get("title") or (f"Écriture #{eid}" if eid else "Écriture")).strip()
            return {
                "action_type": "tricount",
                "title": (
                    f"Marquer « pas encore fait » : « {title_lbl} »"
                    if operation == "unsettle"
                    else f"Supprimer du Tricount : « {title_lbl} »"
                ),
                "deduced_fields": deduced,
                "missing_fields": missing,
                "ready_to_execute": len(missing) == 0,
                "payload": {
                    "operation": "delete_expense",
                    "entry_id": int(eid) if eid is not None and str(eid).isdigit() else None,
                    "title": title_lbl,
                },
            }

        # Default: add_expense
        target_group = _pick_group()
        group_part_names = (
            [p["prenom"] for p in (target_group.get("participants") or [])]
            if target_group
            else all_names
        )
        title_val = str(args.get("title") or "").strip()
        try:
            amt = round(float(args.get("amount") or 0.0), 2)
        except (TypeError, ValueError):
            amt = 0.0
        paid_by = _sanitize_family_titles(str(args.get("paid_by") or member_prenom).strip())
        raw_parts = args.get("participants")
        parts_list = [_sanitize_family_titles(x) for x in parse_str_list(raw_parts)] if raw_parts else []
        if not parts_list or any(p.lower() in ("tous", "tout le monde", "all", "famille") for p in parts_list):
            parts_list = list(group_part_names)

        if target_group:
            deduced.append({"key": "group_id", "label": "Pot commun", "value": target_group["title"], "raw_value": target_group["id"]})
        if title_val:
            deduced.append({"key": "title", "label": "Intitulé", "value": title_val, "raw_value": title_val})
        else:
            missing.append({"key": "title", "label": "Intitulé", "question": "Pour quelle dépense s'agit-il (ex. Courses, Boulangerie) ?", "options": []})
        if amt > 0:
            deduced.append({"key": "amount", "label": "Montant (€)", "value": f"{amt:.2f} €", "raw_value": amt})
        else:
            missing.append({"key": "amount", "label": "Montant (€)", "question": "Quel est le montant total dépensé en euros ?", "options": []})
        deduced.append({"key": "paid_by", "label": "Payé par", "value": paid_by, "raw_value": paid_by})
        deduced.append({"key": "participants", "label": "Partagé entre", "value": ", ".join(parts_list), "raw_value": parts_list})
        deduced.append({"key": "expense_date", "label": "Date", "value": expense_date, "raw_value": expense_date})
        return {
            "action_type": "tricount",
            "title": f"Dépense partagée : « {title_val or 'Nouvelle dépense'} » ({amt:.2f} €)",
            "deduced_fields": deduced,
            "missing_fields": missing,
            "ready_to_execute": len(missing) == 0,
            "payload": {
                "operation": "add_expense",
                "group_id": target_group["id"] if target_group else None,
                "title": title_val,
                "amount": amt,
                "paid_by": paid_by,
                "participants": parts_list,
                "expense_date": expense_date,
            },
        }

    if func_name == "propose_vademecum_action":
        operation = str(args.get("operation") or ("update" if args.get("item_id") else "create")).lower()
        item_id = args.get("item_id")
        building = str(args.get("building") or "Presbytère").strip()
        category = str(args.get("category") or "Arrivée & Clés").strip()
        title = str(args.get("title") or "").strip()
        content = str(args.get("content") or "").strip()
        code_to_copy = str(args.get("code_to_copy") or "").strip()
        importance = str(args.get("importance") or "INFO").strip().upper()

        if item_id:
            deduced.append({"key": "item_id", "label": "Fiche #", "value": int(item_id), "raw_value": int(item_id)})
        deduced.append({"key": "building", "label": "Bâtiment", "value": building})
        deduced.append({"key": "category", "label": "Catégorie", "value": category})
        deduced.append({"key": "title", "label": "Titre", "value": title})
        deduced.append({"key": "importance", "label": "Importance", "value": importance})
        if code_to_copy:
            deduced.append({"key": "code_to_copy", "label": "Code / mot de passe", "value": code_to_copy})
        if not content:
            missing.append(
                {
                    "key": "content",
                    "label": "Contenu de la fiche",
                    "question": "Quel texte pratique souhaitez-vous inscrire dans cette fiche Vademecum ?",
                    "options": [],
                }
            )

        payload = {
            "operation": operation,
            "item_id": int(item_id) if item_id is not None else None,
            "building": building,
            "property_id": 1 if "rosing" in building.lower() else 2,
            "category": category,
            "title": title,
            "content": content,
            "code_to_copy": code_to_copy,
            "importance": importance,
        }
        return {
            "action_type": "vademecum",
            "title": f"{'Mise à jour' if operation == 'update' else 'Nouvelle'} fiche Vademecum : « {title} »",
            "deduced_fields": deduced,
            "missing_fields": missing,
            "ready_to_execute": len(missing) == 0,
            "payload": payload,
        }

    return None


def _prepare_gemini_contents(req: ToasterChatRequest) -> List[Dict[str, Any]]:
    raw_messages = list(req.messages or [])
    if req.message and (not raw_messages or raw_messages[-1].get("content") != req.message):
        raw_messages.append({"role": "user", "content": req.message})

    if not raw_messages and req.attachment_base64:
        raw_messages.append(
            {
                "role": "user",
                "content": f"Voici un document joint ({req.attachment_name or 'facture'}). Peux-tu l'analyser et préparer son enregistrement ?",
            }
        )

    if not raw_messages:
        raise HTTPException(status_code=400, detail="Aucun message ni pièce jointe fourni à /api/toaster/chat.")

    contents: List[Dict[str, Any]] = []
    for idx, msg in enumerate(raw_messages):
        role_raw = str(msg.get("role") or "user").lower()
        role = "model" if role_raw in ("assistant", "model", "bot") else "user"
        text_val = _sanitize_family_titles(str(msg.get("content") or msg.get("text") or "").strip())

        parts: List[Dict[str, Any]] = []
        if text_val:
            parts.append({"text": text_val})

        is_last = idx == len(raw_messages) - 1
        if is_last and req.attachment_base64:
            b64_str = req.attachment_base64.strip()
            mime_type = (req.attachment_mime or "").strip()
            if b64_str.startswith("data:") and ";base64," in b64_str:
                header, b64_str = b64_str.split(";base64,", 1)
                if not mime_type:
                    mime_type = header.replace("data:", "", 1).strip()
            if not mime_type:
                if req.attachment_name and req.attachment_name.lower().endswith(".pdf"):
                    mime_type = "application/pdf"
                elif req.attachment_name and req.attachment_name.lower().endswith(".png"):
                    mime_type = "image/png"
                else:
                    mime_type = "image/jpeg"
            if req.attachment_name:
                parts.append({"text": f"[Fichier joint par l'utilisateur : {req.attachment_name} ({mime_type})]"})
            parts.append({"inlineData": {"mimeType": mime_type, "data": b64_str}})
            if not text_val:
                parts.insert(
                    0,
                    {"text": f"Analyse cette pièce jointe ({req.attachment_name or 'document'}) et propose l'action correspondante (archivage bibliothèque, liaison à une tâche ou un vote existant/nouveau, ou enregistrement de facture)."},
                )
        elif is_last and req.attachment_name:
            parts.append(
                {
                    "text": f"[Fichier volumineux joint par l'utilisateur prêt à être téléversé sur Google Drive après validation : {req.attachment_name} ({req.attachment_mime or 'application/octet-stream'}). Le contenu binaire n'est pas prévisualisé inline car il dépasse 2,9 Mo, mais le bouton de confirmation de la carte téléversera directement ce fichier complet sur le portail.]"
                }
            )

        if not parts:
            continue
        if not contents and role == "model":
            continue
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"].extend(parts)
        else:
            contents.append({"role": role, "parts": parts})

    if not contents:
        contents.append({"role": "user", "parts": [{"text": "Bonjour !"}]})
    return contents


def _merge_streamed_part(accumulated_parts: List[Dict[str, Any]], incoming: Dict[str, Any]) -> None:
    is_thought = bool(incoming.get("thought"))
    has_fc = "functionCall" in incoming and incoming["functionCall"]

    if has_fc:
        accumulated_parts.append(dict(incoming))
        return

    if is_thought and "text" in incoming:
        if (
            accumulated_parts
            and accumulated_parts[-1].get("thought")
            and "functionCall" not in accumulated_parts[-1]
            and "thoughtSignature" not in accumulated_parts[-1]
        ):
            accumulated_parts[-1]["text"] = accumulated_parts[-1].get("text", "") + incoming["text"]
            if "thoughtSignature" in incoming:
                accumulated_parts[-1]["thoughtSignature"] = incoming["thoughtSignature"]
        else:
            accumulated_parts.append(dict(incoming))
        return

    if "text" in incoming:
        if (
            accumulated_parts
            and not accumulated_parts[-1].get("thought")
            and "text" in accumulated_parts[-1]
            and "functionCall" not in accumulated_parts[-1]
            and "thoughtSignature" not in accumulated_parts[-1]
        ):
            accumulated_parts[-1]["text"] = accumulated_parts[-1].get("text", "") + incoming["text"]
            if "thoughtSignature" in incoming:
                accumulated_parts[-1]["thoughtSignature"] = incoming["thoughtSignature"]
        else:
            accumulated_parts.append(dict(incoming))
        return

    if "thoughtSignature" in incoming and accumulated_parts and "thoughtSignature" not in accumulated_parts[-1]:
        accumulated_parts[-1]["thoughtSignature"] = incoming["thoughtSignature"]
    else:
        accumulated_parts.append(dict(incoming))


def _describe_tool_call(fc_name: str, fc_args: Dict[str, Any]) -> Tuple[str, str]:
    meta = TOOL_HUMAN_LABELS.get(fc_name) or {"label": fc_name, "icon": "build"}
    label = meta["label"]
    icon = meta["icon"]
    if fc_name == "display_ui_component":
        cid = str((fc_args or {}).get("component_id") or "")
        comp_names = {
            "stays_calendar": "Affichage du calendrier des séjours",
            "fuel_and_heating_graph": "Affichage du graphe fioul & températures",
            "pool_status_widget": "Affichage de l'état en direct de la piscine",
            "poll_status_card": "Affichage de la carte de vote",
            "tasks_overview_card": "Affichage des cartes de tâches",
            "treasury_overview_card": "Affichage de la synthèse financière",
            "document_viewer_card": "Affichage des documents officiels",
            "leaderboard_card": "Affichage du classement participatif",
            "custom_chart_card": "Génération d'un graphique personnalisé",
            "vademecum_card": "Affichage des fiches du Vademecum",
            "tricount_card": "Affichage des comptes de séjour (Tricount) & IBAN",
            "action_modal_buttons": "Affichage des boutons de formulaire",
        }
        label = comp_names.get(cid, label)
    elif fc_name == "inspect_ui_skill":
        sid = str((fc_args or {}).get("skill_id") or "")
        if sid:
            label = f"Exploration de la compétence « {sid} »"
    return label, icon


def _stream_toaster_orchestration(
    req: ToasterChatRequest,
    member_id: int,
    db: Session,
) -> Generator[Dict[str, Any], None, None]:
    state = get_toaster_state(prod_db=db, member_id=member_id)
    effective_attachment_name = req.attachment_name or req.session_attachment_name
    system_prompt = _build_system_prompt(
        state=state,
        attachment_name=req.attachment_name,
        session_attachment_name=req.session_attachment_name,
    )
    contents = _prepare_gemini_contents(req)
    api_key = _get_toaster_api_key()
    stream_url = f"{GEMINI_STREAM_ENDPOINT}?alt=sse&key={api_key}"

    tools_called_trace: List[str] = []
    tool_steps_log: List[Dict[str, Any]] = []
    thoughts_accum: List[str] = []
    ui_components_out: List[Dict[str, Any]] = []
    write_func_calls: List[Dict[str, Any]] = []
    final_text_parts: List[str] = []

    MAX_STEPS = 8
    retried_empty_thought = False
    retried_missing_action = False
    force_any_tool = False

    with httpx.Client(timeout=55.0) as client:
        for step_idx in range(MAX_STEPS + 1):
            force_text_only = step_idx == MAX_STEPS
            gemini_payload: Dict[str, Any] = {
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": contents,
                "tools": [{"functionDeclarations": TOASTER_FUNCTION_DECLARATIONS}],
                "generationConfig": {
                    "temperature": 0.2,
                    "thinkingConfig": {
                        "thinkingLevel": "MEDIUM",
                        "includeThoughts": True,
                    },
                },
            }
            if force_text_only:
                gemini_payload["toolConfig"] = {"functionCallingConfig": {"mode": "NONE"}}
            elif force_any_tool:
                gemini_payload["toolConfig"] = {"functionCallingConfig": {"mode": "ANY"}}
                force_any_tool = False

            accumulated_parts: List[Dict[str, Any]] = []
            step_texts: List[str] = []

            with client.stream("POST", stream_url, json=gemini_payload) as resp:
                if resp.status_code != 200:
                    err_body = resp.read().decode("utf-8", errors="replace")
                    logger.error(f"[TOASTER STREAM ERROR] HTTP {resp.status_code}: {err_body}")
                    raise HTTPException(
                        status_code=502,
                        detail=f"Erreur lors de l'appel à l'assistant (HTTP {resp.status_code}) : {err_body[:400]}",
                    )

                for raw_line in resp.iter_lines():
                    if not raw_line:
                        continue
                    line = raw_line.strip()
                    if not line.startswith("data:"):
                        continue
                    json_str = line[5:].strip()
                    if not json_str or json_str == "[DONE]":
                        continue
                    chunk = json.loads(json_str)
                    cands = chunk.get("candidates") or []
                    if not cands:
                        continue
                    c_content = cands[0].get("content") or {}
                    for part in c_content.get("parts") or []:
                        _merge_streamed_part(accumulated_parts, part)
                        if part.get("thought") and part.get("text"):
                            thoughts_accum.append(part["text"])
                            yield {"type": "thought_delta", "delta": part["text"]}
                        elif not part.get("thought") and part.get("text"):
                            clean_delta = _sanitize_family_titles(part["text"])
                            step_texts.append(clean_delta)
                            yield {"type": "text_delta", "delta": clean_delta}

            read_calls: List[Dict[str, Any]] = []
            step_write_calls: List[Dict[str, Any]] = []

            for part in accumulated_parts:
                if part.get("thought"):
                    continue
                if "functionCall" in part and part["functionCall"]:
                    fc = part["functionCall"]
                    fc_name = fc.get("name") or ""
                    tools_called_trace.append(fc_name)
                    if fc_name in READ_ONLY_TOOL_NAMES:
                        read_calls.append(fc)
                    else:
                        step_write_calls.append(fc)

            if step_write_calls:
                has_poll_write = any((wc.get("name") or "") == "propose_poll_or_vote_action" for wc in step_write_calls)
                for wc in step_write_calls:
                    w_name = wc.get("name") or ""
                    w_args = wc.get("args") or {}
                    w_label, w_icon = _describe_tool_call(w_name, w_args)
                    step_entry = {"id": f"tool-{len(tool_steps_log)+1}", "name": w_name, "label": w_label, "icon": w_icon, "status": "done"}
                    tool_steps_log.append(step_entry)
                    yield {"type": "tool_step", "step": step_entry}

                for rc in read_calls:
                    rc_name = rc.get("name") or ""
                    rc_args = rc.get("args") or {}
                    # Déduplication stricte Ann. 3 : ne pas afficher poll_status_card si on propose déjà une carte scrutin
                    if (
                        has_poll_write
                        and rc_name == "display_ui_component"
                        and str(rc_args.get("component_id") or "").lower() in ("poll_status_card", "poll", "vote", "scrutin")
                    ):
                        continue
                    r_label, r_icon = _describe_tool_call(rc_name, rc_args)
                    r_entry = {"id": f"tool-{len(tool_steps_log)+1}", "name": rc_name, "label": r_label, "icon": r_icon, "status": "running"}
                    yield {"type": "tool_step", "step": r_entry}
                    t_res = execute_toaster_read_tool(prod_db=db, member_id=member_id, tool_name=rc_name, args=rc_args)
                    if isinstance(t_res, dict) and "_ui_component" in t_res:
                        ui_comp = t_res.pop("_ui_component")
                        ui_components_out.append(ui_comp)
                        yield {"type": "ui_component", "component": ui_comp}
                    r_entry["status"] = "done"
                    tool_steps_log.append(r_entry)
                    yield {"type": "tool_step", "step": r_entry}

                # Si poll_status_card avait été émis dans une étape précédente du même tour pour le même scrutin, le retirer
                if has_poll_write:
                    ui_components_out = [
                        c for c in ui_components_out if c.get("component_id") != "poll_status_card"
                    ]

                write_func_calls.extend(step_write_calls)
                final_text_parts.extend(step_texts)
                break

            if read_calls and not force_text_only:
                contents.append({"role": "model", "parts": accumulated_parts})
                response_parts: List[Dict[str, Any]] = []

                for rc in read_calls:
                    rc_name = rc.get("name") or ""
                    rc_args = rc.get("args") or {}
                    rc_id = rc.get("id")
                    r_label, r_icon = _describe_tool_call(rc_name, rc_args)
                    step_id = f"tool-{len(tool_steps_log)+1}"
                    running_entry = {"id": step_id, "name": rc_name, "label": r_label, "icon": r_icon, "status": "running"}
                    yield {"type": "tool_step", "step": running_entry}

                    tool_result = execute_toaster_read_tool(
                        prod_db=db,
                        member_id=member_id,
                        tool_name=rc_name,
                        args=rc_args,
                    )
                    inline_att = tool_result.pop("_inline_attachment", None) if isinstance(tool_result, dict) else None
                    inline_atts_multi = tool_result.pop("_inline_attachments", None) if isinstance(tool_result, dict) else None
                    if isinstance(tool_result, dict) and "_ui_component" in tool_result:
                        ui_comp = tool_result.pop("_ui_component")
                        ui_components_out.append(ui_comp)
                        yield {"type": "ui_component", "component": ui_comp}

                    done_entry = {**running_entry, "status": "done"}
                    tool_steps_log.append(done_entry)
                    yield {"type": "tool_step", "step": done_entry}

                    fn_resp_obj: Dict[str, Any] = {"name": rc_name, "response": {"result": tool_result}}
                    if rc_id:
                        fn_resp_obj["id"] = rc_id
                    response_parts.append({"functionResponse": fn_resp_obj})

                    all_inline_atts = []
                    if inline_att and inline_att.get("data"):
                        all_inline_atts.append(inline_att)
                    if isinstance(inline_atts_multi, list):
                        for ia in inline_atts_multi:
                            if isinstance(ia, dict) and ia.get("data"):
                                all_inline_atts.append(ia)
                    for ia in all_inline_atts:
                        response_parts.append(
                            {
                                "inlineData": {
                                    "mimeType": ia.get("mimeType") or "application/pdf",
                                    "data": ia["data"],
                                }
                            }
                        )

                contents.append({"role": "user", "parts": response_parts})
                continue

            # Fix Ann. 5 & 6 : si Gemini a uniquement pensé sans émettre ni texte ni outil,
            # relancer 1 fois avec outils AUTORISÉS (AUTO) pour permettre propose_heating_or_pool_action, etc.
            if not step_texts and not force_text_only and not retried_empty_thought:
                retried_empty_thought = True
                if accumulated_parts:
                    contents.append({"role": "model", "parts": accumulated_parts})
                contents.append(
                    {
                        "role": "user",
                        "parts": [
                            {
                                "text": (
                                    "Continue immédiatement : appelle l'outil approprié (propose_* ou display_ui_component) "
                                    "si une action ou un visuel est demandé, ou réponds directement en français."
                                )
                            }
                        ],
                    }
                )
                continue

            if not step_texts and not force_text_only:
                if accumulated_parts:
                    contents.append({"role": "model", "parts": accumulated_parts})
                contents.append(
                    {
                        "role": "user",
                        "parts": [{"text": "Formule maintenant ta réponse claire et concise en français à partir de ces éléments."}],
                    }
                )
                gemini_synth = {
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": contents,
                    "tools": [{"functionDeclarations": TOASTER_FUNCTION_DECLARATIONS}],
                    "toolConfig": {"functionCallingConfig": {"mode": "NONE"}},
                    "generationConfig": {"temperature": 0.2},
                }
                s_resp = client.post(f"{GEMINI_GENERATE_ENDPOINT}?key={api_key}", json=gemini_synth)
                if s_resp.status_code == 200:
                    s_cands = s_resp.json().get("candidates") or []
                    if s_cands:
                        for sp in (s_cands[0].get("content") or {}).get("parts") or []:
                            if not sp.get("thought") and sp.get("text"):
                                clean_s = _sanitize_family_titles(sp["text"])
                                step_texts.append(clean_s)
                                yield {"type": "text_delta", "delta": clean_s}

            # Garde-fou anti-hallucination de carte en multi-tour : si le modèle annonce une carte
            # ci-dessous (« dans la carte ci-dessous », « j'ai pré-rempli ») sans avoir appelé d'outil,
            # forcer 1 tour d'appel d'outil (mode ANY) pour émettre la vraie action_card !
            if (
                step_texts
                and not write_func_calls
                and not ui_components_out
                and not force_text_only
                and not retried_missing_action
            ):
                joined_low = "".join(step_texts).lower()
                if any(
                    phrase in joined_low
                    for phrase in (
                        "carte ci-dessous",
                        "ci-dessous avant de confirmer",
                        "j'ai pré-rempli",
                        "je te prépare la proposition",
                        "je te prépare la réservation",
                        "je te prépare le scrutin",
                    )
                ):
                    retried_missing_action = True
                    force_any_tool = True
                    final_text_parts.extend(step_texts)
                    if accumulated_parts:
                        contents.append({"role": "model", "parts": accumulated_parts})
                    contents.append(
                        {
                            "role": "user",
                            "parts": [
                                {
                                    "text": (
                                        "Tu viens d'annoncer une carte récapitulative ci-dessous sans invoquer d'outil. "
                                        "Appelle IMMEDIATEMENT l'outil propose_* correspondant avec tous les paramètres demandés."
                                    )
                                }
                            ],
                        }
                    )
                    continue

            final_text_parts.extend(step_texts)
            break

    reply_text = _sanitize_family_titles("".join(final_text_parts).strip())
    action_cards: List[Dict[str, Any]] = []
    tool_called: Optional[str] = tools_called_trace[-1] if tools_called_trace else None

    if write_func_calls:
        collected_msgs: List[str] = []
        for wc in write_func_calls:
            w_name = wc.get("name") or ""
            tool_called = w_name
            tool_args = wc.get("args") or {}
            assistant_msg = _sanitize_family_titles(str(tool_args.get("assistant_message") or "").strip())
            if assistant_msg and assistant_msg not in collected_msgs:
                collected_msgs.append(assistant_msg)
            built_card = _build_action_card(
                func_name=w_name,
                args=tool_args,
                state=state,
                attachment_name=effective_attachment_name,
            )
            if built_card:
                action_cards.append(built_card)

        if collected_msgs and not reply_text:
            reply_text = "\n\n".join(collected_msgs)
            yield {"type": "text_delta", "delta": reply_text}

        if not reply_text and action_cards:
            if len(action_cards) == 1:
                first_card = action_cards[0]
                if first_card["missing_fields"]:
                    questions = " ".join(m["question"] for m in first_card["missing_fields"])
                    reply_text = f"J'ai préparé la carte **{first_card['title']}**. {questions}"
                else:
                    reply_text = f"J'ai préparé la carte **{first_card['title']}**. Vous pouvez vérifier les paramètres et confirmer l'action ci-dessous."
            else:
                titles_list = ", ".join(f"**{c['title']}**" for c in action_cards)
                reply_text = f"J'ai préparé les **{len(action_cards)} cartes d'action** ci-dessous ({titles_list}). Vous pouvez vérifier chacune et la confirmer indépendamment."
            yield {"type": "text_delta", "delta": reply_text}

        for card in action_cards:
            yield {"type": "action_card", "action_card": card}

    action_card: Optional[Dict[str, Any]] = action_cards[0] if action_cards else None

    if not reply_text and ui_components_out:
        reply_text = "Voici les informations demandées ci-dessous."
        yield {"type": "text_delta", "delta": reply_text}

    # Filet de sécurité serveur (Annotation 9) : si la réponse mentionne des tâches à valider / arbitrer
    # ou cite des IDs de tâches (#87, etc.) sans avoir affiché de tasks_overview_card ni action_card,
    # injecter automatiquement le composant interactif permettant d'ouvrir le modal de consultation & validation !
    has_tasks_card = any(c.get("component_id") == "tasks_overview_card" for c in ui_components_out)
    if reply_text and not has_tasks_card and not action_card:
        reply_low = reply_text.lower()
        state_tasks = state.get("tasks") or []
        known_task_ids = {int(t["id"]) for t in state_tasks if t.get("id") is not None}
        cited_ids = [int(m) for m in re.findall(r"#(\d+)", reply_text) if int(m) in known_task_ids]
        mentions_task_topic = bool(cited_ids) or ("tâche" in reply_low) or ("tache" in reply_low)
        mentions_review_kw = any(
            kw in reply_low
            for kw in ("à valider", "a valider", "en attente de validation", "arbitrer", "proposed", "pending_validation", "tâche #", "tache #")
        )
        if mentions_task_topic and mentions_review_kw:
            review_ids = [
                int(t["id"])
                for t in state_tasks
                if str(t.get("status") or "").upper() in ("PROPOSED", "PROPOSEE", "PENDING_VALIDATION", "EN_ATTENTE_VALIDATION")
            ]
            target_ids = list(dict.fromkeys(cited_ids + review_ids))
            if target_ids:
                auto_res = execute_toaster_read_tool(
                    prod_db=db,
                    member_id=member_id,
                    tool_name="display_ui_component",
                    args={"component_id": "tasks_overview_card", "props": {"task_ids": target_ids, "title": "Tâches à consulter & arbitrer"}},
                )
                if isinstance(auto_res, dict) and "_ui_component" in auto_res:
                    auto_comp = auto_res.pop("_ui_component")
                    if auto_comp.get("tasks"):
                        ui_components_out.append(auto_comp)
                        yield {"type": "ui_component", "component": auto_comp}

    if not reply_text:
        raise HTTPException(
            status_code=502,
            detail="L'assistant n'a produit aucune réponse exploitable (Fail-Fast). Merci de réessayer.",
        )

    yield {
        "type": "done",
        "reply": reply_text,
        "message": reply_text,
        "content": reply_text,
        "role": "assistant",
        "thoughts": "".join(thoughts_accum).strip(),
        "tool_called": tool_called,
        "tools_called": tools_called_trace,
        "tool_steps": tool_steps_log,
        "ui_components": ui_components_out,
        "action_card": action_card,
        "action_cards": action_cards,
        "state": state,
    }


@router.get("/state")
def get_toaster_state_endpoint(
    request: Request,
    member_id: Optional[int] = Query(None, description="ID optionnel du membre (déduit du JWT si connecté)"),
    db: Session = Depends(get_db),
):
    resolved_id = _resolve_request_member_id(request, db, fallback_member_id=member_id)
    return get_toaster_state(prod_db=db, member_id=resolved_id)


@router.get("/chat")
def toaster_chat_get_info(request: Request):
    accept = (request.headers.get("accept") or "").lower()
    if "text/html" in accept:
        return RedirectResponse(url="/grille-pain", status_code=302)
    return {
        "status": "ok",
        "endpoint": "POST /api/toaster/chat",
        "stream_endpoint": "POST /api/toaster/chat/stream",
        "ui_url": "https://hellenvilliers.henri-jamet.com/grille-pain",
        "mode": "production_confirmed_actions",
    }


@router.post("/chat/stream")
def toaster_chat_stream_endpoint(
    req: ToasterChatRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    resolved_id = _resolve_request_member_id(request, db, fallback_member_id=req.member_id)

    def event_generator():
        try:
            for ev in _stream_toaster_orchestration(req=req, member_id=resolved_id, db=db):
                yield f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"
        except HTTPException as http_exc:
            record_error_log(
                source="toaster_stream",
                severity="critical" if http_exc.status_code >= 500 else "error",
                status_code=http_exc.status_code,
                error_type="HTTPException",
                message=str(http_exc.detail),
                member_id=resolved_id,
                context={
                    "attachment_name": req.attachment_name,
                    "attachment_mime": req.attachment_mime,
                    "messages_count": len(req.messages or []),
                },
                request=request,
            )
            err_ev = {"type": "error", "detail": str(http_exc.detail)}
            yield f"data: {json.dumps(err_ev, ensure_ascii=False)}\n\n"
        except Exception as exc:
            logger.exception("[TOASTER STREAM EXCEPTION]")
            record_error_log(
                source="toaster_stream",
                severity="critical",
                status_code=500,
                error_type=type(exc).__name__,
                message=f"Erreur interne de l'assistant : {exc}",
                member_id=resolved_id,
                context={
                    "attachment_name": req.attachment_name,
                    "attachment_mime": req.attachment_mime,
                    "messages_count": len(req.messages or []),
                },
                request=request,
                exc=exc,
            )
            err_ev = {"type": "error", "detail": f"Erreur interne de l'assistant : {exc}"}
            yield f"data: {json.dumps(err_ev, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/chat")
def toaster_chat_endpoint(
    req: ToasterChatRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    resolved_id = _resolve_request_member_id(request, db, fallback_member_id=req.member_id)
    done_payload: Optional[Dict[str, Any]] = None
    for ev in _stream_toaster_orchestration(req=req, member_id=resolved_id, db=db):
        if ev.get("type") == "done":
            done_payload = ev
    if not done_payload:
        raise HTTPException(status_code=502, detail="Flux interrompu avant la fin de l'orchestration.")
    out = dict(done_payload)
    out.pop("type", None)
    return out


@router.post("/execute")
def toaster_execute_endpoint(
    req: ToasterExecuteRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    resolved_id = _resolve_request_member_id(request, db, fallback_member_id=req.member_id)
    merged_payload = dict(req.payload or {})
    if req.deduced_fields:
        for item in req.deduced_fields:
            if isinstance(item, dict) and item.get("key") and item.get("value") is not None:
                merged_payload[item["key"]] = item.get("raw_value") if item.get("raw_value") is not None else item["value"]
    if req.missing_fields:
        for item in req.missing_fields:
            if isinstance(item, dict) and item.get("key") and item.get("value") is not None:
                merged_payload[item["key"]] = item.get("raw_value") if item.get("raw_value") is not None else item["value"]

    try:
        return execute_toaster_action(
            prod_db=db,
            member_id=resolved_id,
            action_type=req.action_type,
            payload=merged_payload,
        )
    except ValueError as err:
        record_error_log(
            source="toaster_execute",
            severity="error",
            status_code=400,
            error_type="ValueError",
            message=str(err),
            member_id=resolved_id,
            context={"action_type": req.action_type, "payload": merged_payload},
            request=request,
        )
        raise HTTPException(status_code=400, detail=str(err))
    except Exception as exc:
        record_error_log(
            source="toaster_execute",
            severity="critical",
            status_code=500,
            error_type=type(exc).__name__,
            message=str(exc),
            member_id=resolved_id,
            context={"action_type": req.action_type, "payload": merged_payload},
            request=request,
            exc=exc,
        )
        raise


class ToasterTtsRequest(BaseModel):
    text: str
    voice_name: Optional[str] = "Charon"


def _strip_markdown_for_tts(raw_text: str) -> str:
    """Nettoie le Markdown et les artefacts visuels pour une lecture orale naturelle en français."""
    s = str(raw_text or "")
    s = re.sub(r"```[\s\S]*?```", " ", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", s)
    s = re.sub(r"(?m)^\s*[-*•]\s+", "", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"\*([^*]+)\*", r"\1", s)
    s = re.sub(r"__([^_]+)__", r"\1", s)
    s = re.sub(r"[•|]+", ", ", s)
    s = re.sub(r"\s+\n", "\n", s)
    s = re.sub(r"\n{2,}", ". ", s)
    s = re.sub(r"\n", ", ", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    if len(s) > 1800:
        cut = s[:1800].rsplit(".", 1)[0]
        s = (cut + ".") if len(cut) > 400 else (s[:1800] + "…")
    return s


def _pcm_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 24000, channels: int = 1, bits_per_sample: int = 16) -> bytes:
    byte_rate = sample_rate * channels * (bits_per_sample // 8)
    block_align = channels * (bits_per_sample // 8)
    data_size = len(pcm_bytes)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_size,
        b"WAVE",
        b"fmt ",
        16,
        1,  # PCM
        channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
        b"data",
        data_size,
    )
    return header + pcm_bytes


@router.post("/tts")
def toaster_tts_endpoint(req: ToasterTtsRequest):
    """
    Synthèse vocale à la demande via gemini-3.8-flash-lite-tts (voix posée Mr. Collins).
    Appelé UNIQUEMENT lors d'une demande vocale ou d'un clic explicite sur le bouton audio.
    """
    clean_text = _strip_markdown_for_tts(req.text)
    if not clean_text:
        raise HTTPException(status_code=400, detail="Aucun texte lisible à synthétiser.")

    api_key = _get_toaster_api_key()
    voice_name = (req.voice_name or "Charon").strip() or "Charon"
    body = {
        "contents": [{"parts": [{"text": clean_text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {
                        "voiceName": voice_name,
                    }
                }
            },
        },
    }

    try:
        with httpx.Client(timeout=httpx.Timeout(connect=10.0, read=45.0, write=10.0, pool=10.0)) as client:
            resp = client.post(
                f"{GEMINI_TTS_ENDPOINT}?key={api_key}",
                json=body,
                headers={"Content-Type": "application/json"},
            )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail=f"Erreur réseau Gemini TTS : {exc}")

    if resp.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"Gemini TTS (HTTP {resp.status_code}) : {resp.text[:300]}",
        )

    data = resp.json()
    inline_data = None
    for cand in data.get("candidates") or []:
        for part in (cand.get("content") or {}).get("parts") or []:
            if isinstance(part, dict) and part.get("inlineData", {}).get("data"):
                inline_data = part["inlineData"]
                break
        if inline_data:
            break

    if not inline_data:
        raise HTTPException(status_code=502, detail="Aucune donnée audio renvoyée par gemini-3.8-flash-lite-tts.")

    raw_audio = base64.b64decode(inline_data["data"])
    mime_raw = str(inline_data.get("mimeType") or "audio/wav").lower()

    if "audio/wav" in mime_raw or raw_audio[:4] == b"RIFF":
        return Response(
            content=raw_audio,
            media_type="audio/wav",
            headers={"Cache-Control": "private, max-age=3600"},
        )

    if "pcm" in mime_raw or "l16" in mime_raw:
        rate_match = re.search(r"rate=(\d+)", mime_raw)
        sr = int(rate_match.group(1)) if rate_match else 24000
        wav_bytes = _pcm_to_wav_bytes(raw_audio, sample_rate=sr)
        return Response(
            content=wav_bytes,
            media_type="audio/wav",
            headers={"Cache-Control": "private, max-age=3600"},
        )

    return Response(
        content=raw_audio,
        media_type=mime_raw.split(";")[0] or "audio/mpeg",
        headers={"Cache-Control": "private, max-age=3600"},
    )
