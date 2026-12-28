import json
import logging
from datetime import datetime
from typing import List, Dict, Any, Optional, TYPE_CHECKING
from sqlalchemy import text
from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from .models import AppRelease, MemberReleaseView

logger = logging.getLogger("sci_onboarding")

INITIAL_RELEASE_VERSION = "1.0.0"
INITIAL_RELEASE_TITLE = "Guide de Bienvenue & Fonctionnement de la SCI Hellenvilliers"

PATCH_110_VERSION = "1.1.0"
PATCH_110_TITLE = "Nouveautés : une gestion des tâches plus simple"

PATCH_120_VERSION = "1.2.0"
PATCH_120_TITLE = "Nouveautés : Tricount & pots communs de séjour"

PATCH_120_PAGES: List[Dict[str, Any]] = [
    {
        "id": 1,
        "step": 1,
        "badge": "Page 1 sur 1",
        "title": "Partagez facilement vos frais de séjour avec Tricount",
        "icon": "account_balance_wallet",
        "subtitle": "Un nouvel onglet dédié pour les courses, repas et dépenses de groupe, séparé des comptes de la SCI",
        "cards": [
            {
                "icon": "groups",
                "title": "Un pot commun par séjour en un clic",
                "text": "Ouvrez un Tricount depuis le nouvel onglet Tricount. En cliquant sur l'un des trois derniers séjours du calendrier, tous les participants (associés et invités extérieurs) sont automatiquement ajoutés, et vous pouvez saisir votre première dépense dès l'ouverture."
            },
            {
                "icon": "link",
                "title": "Un lien d'invitation unique pour les invités",
                "text": "Conjoints, amis ou proches de passage n'ont pas besoin de compte sur le portail : un seul lien partagé par pot commun leur permet de sélectionner leur prénom à l'ouverture, consulter l'équilibre, ajouter leurs frais et renseigner leur IBAN."
            },
            {
                "icon": "account_balance",
                "title": "IBAN enregistré une fois et double confirmation souple",
                "text": "Enregistrez votre IBAN personnel une seule fois : il s'affiche avec un bouton de copie dès qu'on vous doit un virement. Chacun peut marquer un remboursement comme effectué dans n'importe quel ordre, puis le bénéficiaire confirme la réception (ou signale que le virement n'a pas eu lieu avec relance par e-mail)."
            },
            {
                "icon": "auto_awesome",
                "title": "Connecté à Mr. Collins et distinct de la SCI",
                "text": "Mr. Collins peut consulter vos pots communs, ajouter une dépense ou afficher qui doit combien à qui. Ces frais de séjour restent totalement séparés de la comptabilité de la SCI (les factures et travaux communs restent dans Administratif)."
            }
        ]
    }
]

PATCH_110_PAGES: List[Dict[str, Any]] = [
    {
        "id": 1,
        "step": 1,
        "badge": "Page 1 sur 2",
        "title": "Une nouvelle façon plus simple de gérer les tâches",
        "icon": "checklist",
        "subtitle": "Inspirée de vos retours et de ce qui fonctionne le mieux au quotidien",
        "cards": [
            {
                "icon": "forum",
                "title": "Pourquoi ce changement ?",
                "text": "À partir de vos retours et de ce que j'ai observé sur la manière dont les tâches avancent vraiment, j'ai simplifié toute la page des tâches. L'idée est d'éviter les attributions compliquées d'avance et de rendre les choses plus fluides pour tout le monde."
            },
            {
                "icon": "storefront",
                "title": "Chacun choisit librement",
                "text": "Toutes les tâches à faire sont rassemblées au même endroit, avec une étiquette claire « Sur place » ou « À distance ». Quand vous avez un moment, il vous suffit de choisir celle qui vous convient."
            },
            {
                "icon": "stars",
                "title": "Un petit côté ludique, sans rien compliquer",
                "text": "Chaque tâche rapporte quelques points selon l'effort demandé. Si une tâche attend longtemps sans trouver preneur, sa valeur monte doucement pour encourager quelqu'un à la prendre. Il n'y a rien de spécial à apprendre : tout se calcule tout seul."
            },
            {
                "icon": "auto_awesome",
                "title": "Mr. Collins reste à jour",
                "text": "Si vous préférez ne pas chercher dans les menus, vous pouvez toujours demander simplement à Mr. Collins quelles tâches sont libres ou lui dire celle que vous venez de terminer."
            }
        ]
    },
    {
        "id": 2,
        "step": 2,
        "badge": "Page 2 sur 2",
        "title": "En pratique : à plusieurs, et sans pression",
        "icon": "favorite",
        "subtitle": "Tout reste souple, familial et rassurant pour chacun",
        "cards": [
            {
                "icon": "group",
                "title": "Travailler à plusieurs sur une tâche",
                "text": "Plusieurs personnes peuvent se mettre ensemble sur une même tâche. Au moment de la valider, le site demande simplement si quelqu'un vous a aidé : les points sont alors partagés équitablement entre les participants."
            },
            {
                "icon": "done_all",
                "title": "Les rares tâches communes",
                "text": "Quand une tâche concerne tout le monde (par exemple ranger ses affaires personnelles), chacun coche simplement le bouton « J'ai fait ma part » une fois que c'est bon de son côté."
            },
            {
                "icon": "spa",
                "title": "Pour Maman et Papa : zéro obligation",
                "text": "Élisabeth et Frédéric ne sont pas dans le classement et ne reçoivent aucun e-mail de relance. Vous pouvez bien sûr prendre une tâche manuellement si cela vous fait plaisir, mais c'est 100 % libre et facultatif."
            },
            {
                "icon": "history_edu",
                "title": "Rien d'autre ne change pour vous",
                "text": "Vos séjours, le chauffage automatique, les documents et vos habitudes sur le site restent exactement les mêmes. Vous pourrez retrouver ces notes de mise à jour à tout moment dans l'onglet Statistiques."
            }
        ]
    }
]

CURRENT_RELEASE_VERSION = PATCH_120_VERSION
CURRENT_RELEASE_TITLE = PATCH_120_TITLE

DEFAULT_ONBOARDING_PAGES: List[Dict[str, Any]] = [
    {
        "id": 1,
        "step": 1,
        "badge": "Étape 1 sur 6",
        "title": "Connexion, Mot de Passe & Notifications",
        "icon": "vpn_key",
        "emoji": "🔑",
        "subtitle": "Naviguer brillamment sur le portail et configurer vos alertes",
        "cards": [
            {
                "icon": "login",
                "title": "Comment vous connecter",
                "text": "Rendez-vous sur https://hellenvilliers.henri-jamet.com. Sur la page d'accueil, il vous suffit de cliquer directement sur votre prénom ou votre photo, puis de saisir votre mot de passe personnel."
            },
            {
                "icon": "password",
                "title": "Votre mot de passe personnel",
                "text": "Chacun dispose d'un mot de passe initial sécurisé. Dès votre première connexion, vous pouvez le changer en deux clics dans l'onglet Paramètres pour mettre celui de votre choix."
            },
            {
                "icon": "help_outline",
                "title": "Mot de passe oublié ?",
                "text": "Pas de panique, cliquez sur « Mot de passe oublié » sur l'écran de connexion. Le système vous envoie immédiatement un lien sécurisé par email pour en choisir un nouveau."
            },
            {
                "icon": "notifications_active",
                "title": "Notifications & Alertes",
                "text": "Toutes les informations importantes (nouvelle tâche, vote ouvert, réservation d'un séjour) atterrissent directement dans la petite cloche 🔔 en haut à droite. Dans vos Paramètres, vous êtes libres de choisir si vous souhaitez également recevoir un courriel pour chaque événement ou uniquement les consulter sur le site."
            }
        ]
    },
    {
        "id": 2,
        "step": 2,
        "badge": "Étape 2 sur 6",
        "title": "Calendrier, Séjours & Confort Thermique Automatique",
        "icon": "calendar_month",
        "emoji": "📅",
        "subtitle": "Coordonnez les venues et profitez d'une maison toujours chauffée",
        "cards": [
            {
                "icon": "event",
                "title": "Réserver votre séjour",
                "text": "Rendez-vous sur le calendrier, sélectionnez les dates ou la semaine de votre passage, et indiquez les chambres occupées ainsi que vos accompagnants."
            },
            {
                "icon": "thermostat",
                "title": "Gestion automatique du chauffage",
                "text": "Plus besoin de vous soucier de la chaudière en arrivant ! Dès que votre séjour est enregistré sur le calendrier, le système déclenche automatiquement le préchauffage de la maison à 20°C environ 12h avant votre arrivée (selon la température intérieure et extérieure) pour trouver une maison chaude et accueillante."
            },
            {
                "icon": "ac_unit",
                "title": "Départ et mode hors-gel",
                "text": "À la fin de votre séjour, le système repasse automatiquement la chaudière fioul en mode économique hors-gel (5.0°C)."
            },
            {
                "icon": "water_drop",
                "title": "Eau chaude et sécurité sanitaire",
                "text": "Hors séjour, le ballon de 250L reste en veille économique à 10.0°C pour ne pas gaspiller de fioul. Dès votre arrivée, il monte automatiquement à 52.0°C (avec un cycle préventif au-dessus de 60°C contre la légionelle)."
            },
            {
                "icon": "cottage",
                "title": "Page Séjour et vadémécum",
                "text": "Pendant que vous êtes sur place, l'onglet Séjour affiche les missions qui vous sont attribuées à faire sur place, la température de la piscine Klereo, le niveau de la cuve à fioul, ainsi que la liste des super fiches du vadémécum de Frédéric ! :D"
            }
        ]
    },
    {
        "id": 3,
        "step": 3,
        "badge": "Étape 3 sur 6",
        "title": "Prise de Décision & Scrutins Familiaux",
        "icon": "how_to_vote",
        "emoji": "🗳️",
        "subtitle": "Participez aux choix du domaine en toute simplicité",
        "cards": [
            {
                "icon": "add_comment",
                "title": "Proposer un vote",
                "text": "N'importe quel associé peut soumettre une proposition (un projet d'embellissement, un achat d'équipement, une décision de gestion)."
            },
            {
                "icon": "sync_alt",
                "title": "Le cycle d'un vote",
                "text": "1. Proposition : vous déposez votre idée avec une description claire et les choix possibles.\n2. Validation par la coordination : Henri ou Joséphine vérifie la complétude du dossier et lance officiellement le vote.\n3. Expression de chacun : vous recevez une alerte pour voter directement en ligne (Pour, Contre, Abstention ou options sur-mesure) et partager vos avis dans le chat intégré."
            },
            {
                "icon": "event_repeat",
                "title": "Option « Reporter à la prochaine AG »",
                "text": "Si une question nécessite un débat de visu, vous pouvez choisir de la décaler à notre prochaine Assemblée Générale. Attention, un seul vote suffit pour annuler le scrutin en ligne et le reporter à l'assemblée : à ne pas cliquer à la légère donc ! :)"
            },
            {
                "icon": "inventory_2",
                "title": "Clôture et archivage",
                "text": "Dès que tout le monde a voté, la coordination valide le résultat final, et un récapitulatif est archivé dans l'historique, consultable à tout moment."
            }
        ]
    },
    {
        "id": 4,
        "step": 4,
        "badge": "Étape 4 sur 6",
        "title": "Missions, Tâches & Équité Familiale",
        "icon": "checklist",
        "emoji": "📋",
        "subtitle": "Entretenir le domaine ensemble et répartir la charge équitablement",
        "cards": [
            {
                "icon": "help",
                "title": "Pourquoi des tâches ?",
                "text": "Entretenir un domaine comme Hellenvilliers demande du temps. Pour que la charge ne repose pas toujours sur les mêmes épaules, toutes les actions à mener sont répertoriées ici."
            },
            {
                "icon": "build",
                "title": "Missions sur place vs Missions de fond",
                "text": "• Sur place : ranger le bois, tondre une parcelle, changer un filtre, relever un compteur.\n• Périodiques : nettoyage de fond d'une ou plusieurs pièces sélectionnées, tour du propriétaire pour inspecter les bâtiments et repérer d'éventuels soucis.\n• De fond : négocier une commande groupée de fioul, suivre un contrat d'assurance, superviser un devis d'artisan."
            },
            {
                "icon": "check_circle",
                "title": "Le cycle d'une tâche",
                "text": "Comme pour les votes, toute tâche proposée est validée par la coordination, assignée à un ou plusieurs responsables, réalisée sur place puis marquée comme complétée."
            },
            {
                "icon": "balance",
                "title": "Attribution équitable et expérience",
                "text": "Les tâches peuvent être confiées manuellement par Henri et Jo, ou attribuées automatiquement par le système selon deux critères objectifs :\n1. Votre expérience : le nombre de tâches similaires que vous maîtrisez déjà.\n2. Votre occupation de la maison : plus vous réservez de jours et de chambres au cours de l'année, plus vous participez à la vie du domaine !"
            }
        ]
    },
    {
        "id": 5,
        "step": 5,
        "badge": "Étape 5 sur 6",
        "title": "Espace Administratif & Compte Bancaire Indy",
        "icon": "account_balance",
        "emoji": "🏛️",
        "subtitle": "Documents officiels centralisés et transparence financière totale",
        "cards": [
            {
                "icon": "folder_shared",
                "title": "Centralisation des documents",
                "text": "Plus besoin de chercher partout les contrats d'assurance, les statuts notariés de la SCI, les attestations RNE de l'INPI, les devis ou les factures des prestataires. Tout est archivé, classé par catégorie et téléchargeable dans l'onglet Administratif (et également synchronisé sur le Drive du compte de la SCI pour consultation :))."
            },
            {
                "icon": "credit_card",
                "title": "Compte bancaire de la SCI",
                "text": "J'ai ouvert le compte professionnel de la SCI chez Indy (adossé à Swan et BNP Paribas). Ce compte est 100% gratuit et sans frais de gestion. J'ai aussi complété les déclarations fiscales et associé le compte à la SCI et à un compte de facturation professionnel."
            },
            {
                "icon": "payments",
                "title": "Transparence financière",
                "text": "Vous pouvez suivre en temps réel la trésorerie disponible, l'enregistrement des cotisations mensuelles de 50 € par branche en compte courant d'associé, ainsi que l'ensemble des dépenses acquittées par la SCI. Si vous avez dû payer quelque chose pour la SCI, merci de garder la note et de la téléverser sur le site : le montant sera automatiquement déduit de vos prochaines factures. Si c'est pas beau !"
            }
        ]
    },
    {
        "id": 6,
        "step": 6,
        "badge": "Étape 6 sur 6",
        "title": "Statistiques & Vie du Domaine",
        "icon": "insights",
        "emoji": "📊",
        "subtitle": "Rétrospective conviviale, présence et valorisation de l'engagement",
        "cards": [
            {
                "icon": "celebration",
                "title": "Rétrospective et statistiques ludiques",
                "text": "L'onglet Statistiques vous donne une vision globale de la vie de notre famille à Hellenvilliers."
            },
            {
                "icon": "pie_chart",
                "title": "Ce que vous y trouverez",
                "text": "Le nombre total de nuitées passées par chacun, la répartition de la charge de travail entre les branches, les domaines d'activité les plus actifs (espaces verts, thermique, administratif, piscine) et l'évolution de nos dépenses au fil des saisons.\n\nVous y trouverez également les notes de version du site si vous souhaitez à nouveau consulter mes belles patch notes ! :D"
            }
        ]
    }
]

INITIAL_RELEASE_PAGES = DEFAULT_ONBOARDING_PAGES


def run_onboarding_migrations(target_engine):
    """
    Migration auto-guérison idempotente pour app_releases et member_release_views.
    Supporte SQLite et PostgreSQL (Supabase).
    """
    if not target_engine:
        return
    dialect = target_engine.dialect.name
    logger.info(f"[ONBOARDING MIGRATION] Running migrations on dialect '{dialect}'...")

    with target_engine.connect() as conn:
        try:
            if dialect == "sqlite":
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS app_releases (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        version VARCHAR(50) UNIQUE NOT NULL,
                        title VARCHAR(255) NOT NULL,
                        pages_json TEXT NOT NULL,
                        is_active BOOLEAN DEFAULT 1,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    );
                """))
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS member_release_views (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
                        release_version VARCHAR(50) NOT NULL,
                        viewed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        CONSTRAINT uq_member_release_view UNIQUE (member_id, release_version)
                    );
                """))
                conn.commit()
            else:
                # PostgreSQL (Supabase)
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS app_releases (
                        id SERIAL PRIMARY KEY,
                        version VARCHAR(50) UNIQUE NOT NULL,
                        title VARCHAR(255) NOT NULL,
                        pages_json TEXT NOT NULL,
                        is_active BOOLEAN DEFAULT TRUE,
                        created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
                    );
                """))
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS member_release_views (
                        id SERIAL PRIMARY KEY,
                        member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
                        release_version VARCHAR(50) NOT NULL,
                        viewed_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                        CONSTRAINT uq_member_release_view UNIQUE (member_id, release_version)
                    );
                """))
                conn.execute(text("""
                    CREATE UNIQUE INDEX IF NOT EXISTS idx_member_release_views_member_version 
                    ON member_release_views(member_id, release_version);
                """))
                conn.commit()

            # Synchronisation garantie de la release historique v1.0.0 et de la release active v1.1.0
            pages_100_str = json.dumps(DEFAULT_ONBOARDING_PAGES, ensure_ascii=False)
            res_100 = conn.execute(
                text("SELECT id, pages_json, title, is_active FROM app_releases WHERE version = :version"),
                {"version": INITIAL_RELEASE_VERSION}
            ).fetchone()
            if not res_100:
                conn.execute(
                    text("""
                        INSERT INTO app_releases (version, title, pages_json, is_active, created_at)
                        VALUES (:version, :title, :pages_json, :is_active, :created_at)
                    """),
                    {
                        "version": INITIAL_RELEASE_VERSION,
                        "title": INITIAL_RELEASE_TITLE,
                        "pages_json": pages_100_str,
                        "is_active": False,
                        "created_at": datetime(2026, 10, 15, 12, 0, 0)
                    }
                )
                logger.info(f"[ONBOARDING MIGRATION] Inserted historical release v{INITIAL_RELEASE_VERSION}.")
            elif res_100[1] != pages_100_str or res_100[2] != INITIAL_RELEASE_TITLE or bool(res_100[3]):
                conn.execute(
                    text("UPDATE app_releases SET pages_json = :pages_json, title = :title, is_active = :is_active WHERE version = :version"),
                    {
                        "pages_json": pages_100_str,
                        "title": INITIAL_RELEASE_TITLE,
                        "is_active": False,
                        "version": INITIAL_RELEASE_VERSION
                    }
                )

            pages_110_str = json.dumps(PATCH_110_PAGES, ensure_ascii=False)
            res_110 = conn.execute(
                text("SELECT id, pages_json, title, is_active FROM app_releases WHERE version = :version"),
                {"version": PATCH_110_VERSION}
            ).fetchone()
            if not res_110:
                conn.execute(
                    text("""
                        INSERT INTO app_releases (version, title, pages_json, is_active, created_at)
                        VALUES (:version, :title, :pages_json, :is_active, :created_at)
                    """),
                    {
                        "version": PATCH_110_VERSION,
                        "title": PATCH_110_TITLE,
                        "pages_json": pages_110_str,
                        "is_active": False,
                        "created_at": datetime(2026, 11, 29, 18, 0, 0)
                    }
                )
                logger.info(f"[ONBOARDING MIGRATION] Inserted historical release v{PATCH_110_VERSION}.")
            elif res_110[1] != pages_110_str or res_110[2] != PATCH_110_TITLE or bool(res_110[3]):
                conn.execute(
                    text("UPDATE app_releases SET pages_json = :pages_json, title = :title, is_active = :is_active WHERE version = :version"),
                    {
                        "pages_json": pages_110_str,
                        "title": PATCH_110_TITLE,
                        "is_active": False,
                        "version": PATCH_110_VERSION
                    }
                )

            pages_120_str = json.dumps(PATCH_120_PAGES, ensure_ascii=False)
            res_120 = conn.execute(
                text("SELECT id, pages_json, title, is_active FROM app_releases WHERE version = :version"),
                {"version": PATCH_120_VERSION}
            ).fetchone()
            if not res_120:
                conn.execute(
                    text("""
                        INSERT INTO app_releases (version, title, pages_json, is_active, created_at)
                        VALUES (:version, :title, :pages_json, :is_active, :created_at)
                    """),
                    {
                        "version": PATCH_120_VERSION,
                        "title": PATCH_120_TITLE,
                        "pages_json": pages_120_str,
                        "is_active": True,
                        "created_at": datetime.utcnow()
                    }
                )
                logger.info(f"[ONBOARDING MIGRATION] Inserted active release v{PATCH_120_VERSION}.")
            elif res_120[1] != pages_120_str or res_120[2] != PATCH_120_TITLE or not bool(res_120[3]):
                conn.execute(
                    text("UPDATE app_releases SET pages_json = :pages_json, title = :title, is_active = :is_active WHERE version = :version"),
                    {
                        "pages_json": pages_120_str,
                        "title": PATCH_120_TITLE,
                        "is_active": True,
                        "version": PATCH_120_VERSION
                    }
                )
                logger.info(f"[ONBOARDING MIGRATION] Updated release v{PATCH_120_VERSION} pages_json in database.")
            conn.commit()
            logger.info("[ONBOARDING MIGRATION] Migrations completed successfully.")
        except Exception as exc:
            logger.error(f"[ONBOARDING MIGRATION ERROR] {exc}")
            conn.rollback()
            raise


def seed_initial_onboarding(db: Session) -> "AppRelease":
    """
    Seed idempotent des releases canoniques :
    - v1.0.0 : guide complet historique (conservé dans VersionHistoryTable, is_active=False)
    - v1.1.0 : patch notes simples du nouveau fonctionnement des tâches (is_active=True, affichée 1x à la connexion)
    """
    from .models import AppRelease
    try:
        updated_100 = json.dumps(DEFAULT_ONBOARDING_PAGES, ensure_ascii=False)
        rel_100 = db.query(AppRelease).filter(AppRelease.version == INITIAL_RELEASE_VERSION).first()
        if not rel_100:
            rel_100 = AppRelease(
                version=INITIAL_RELEASE_VERSION,
                title=INITIAL_RELEASE_TITLE,
                pages_json=updated_100,
                is_active=False,
                created_at=datetime(2026, 10, 15, 12, 0, 0)
            )
            db.add(rel_100)
        else:
            if rel_100.pages_json != updated_100 or rel_100.title != INITIAL_RELEASE_TITLE or rel_100.is_active:
                rel_100.pages_json = updated_100
                rel_100.title = INITIAL_RELEASE_TITLE
                rel_100.is_active = False

        updated_110 = json.dumps(PATCH_110_PAGES, ensure_ascii=False)
        rel_110 = db.query(AppRelease).filter(AppRelease.version == PATCH_110_VERSION).first()
        if not rel_110:
            rel_110 = AppRelease(
                version=PATCH_110_VERSION,
                title=PATCH_110_TITLE,
                pages_json=updated_110,
                is_active=False,
                created_at=datetime(2026, 11, 29, 18, 0, 0)
            )
            db.add(rel_110)
        else:
            if rel_110.pages_json != updated_110 or rel_110.title != PATCH_110_TITLE or rel_110.is_active:
                rel_110.pages_json = updated_110
                rel_110.title = PATCH_110_TITLE
                rel_110.is_active = False

        updated_120 = json.dumps(PATCH_120_PAGES, ensure_ascii=False)
        rel_120 = db.query(AppRelease).filter(AppRelease.version == PATCH_120_VERSION).first()
        if not rel_120:
            rel_120 = AppRelease(
                version=PATCH_120_VERSION,
                title=PATCH_120_TITLE,
                pages_json=updated_120,
                is_active=True,
                created_at=datetime.utcnow()
            )
            db.add(rel_120)
        else:
            if rel_120.pages_json != updated_120 or rel_120.title != PATCH_120_TITLE or not rel_120.is_active:
                rel_120.pages_json = updated_120
                rel_120.title = PATCH_120_TITLE
                rel_120.is_active = True

        db.commit()
        db.refresh(rel_120)
        return rel_120
    except Exception as exc:
        logger.error(f"[ONBOARDING SEED ERROR] Failed to seed release: {exc}")
        db.rollback()
        raise


# Alias conforme aux conventions
seed_initial_release_if_empty = seed_initial_onboarding


def get_current_release(db: Session, version: Optional[str] = None) -> Optional["AppRelease"]:
    """Retourne la release spécifiée ou la dernière release active (synchronise v1.0.0 et v1.1.0 au vol)."""
    from .models import AppRelease
    seed_initial_onboarding(db)
    query = db.query(AppRelease)
    if version:
        rel = query.filter(AppRelease.version == version).first()
    else:
        rel = query.filter(AppRelease.is_active == True).order_by(AppRelease.created_at.desc()).first()
    return rel


def has_member_seen_release(db: Session, member_id: int, version: str) -> bool:
    """Vérifie si un membre a acquitté/vu la version donnée."""
    from .models import MemberReleaseView
    if not member_id or not version:
        return False
    return db.query(MemberReleaseView).filter(
        MemberReleaseView.member_id == member_id,
        MemberReleaseView.release_version == version
    ).first() is not None


def mark_release_viewed(db: Session, member_id: int, version: str) -> "MemberReleaseView":
    """Enregistre l'acquittement de la release par le membre (idempotent)."""
    from .models import MemberReleaseView
    view = db.query(MemberReleaseView).filter(
        MemberReleaseView.member_id == member_id,
        MemberReleaseView.release_version == version
    ).first()
    now = datetime.utcnow()
    if not view:
        view = MemberReleaseView(
            member_id=member_id,
            release_version=version,
            viewed_at=now
        )
        db.add(view)
    else:
        view.viewed_at = now
    db.commit()
    db.refresh(view)
    return view
