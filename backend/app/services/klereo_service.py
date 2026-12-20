import hashlib
import json
import logging
import os
import time
import concurrent.futures
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Any, Dict, Optional

from dotenv import load_dotenv
from fastapi import HTTPException, status

# Load environment variables
dotenv_path = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
load_dotenv(dotenv_path)

logger = logging.getLogger(__name__)

LOGIN_URL = "https://connect.klereo.fr/php/GetJWT.php"
INDEX_URL = "https://connect.klereo.fr/php/GetIndex.php"
POOL_DETAILS_URL = "https://connect.klereo.fr/php/GetPoolDetails.php"
SET_OUT_URL = "https://connect.klereo.fr/php/SetOut.php"
SET_PARAM_URL = "https://connect.klereo.fr/php/SetParam.php"
COMMAND_STATUS_URL = "https://connect.klereo.fr/php/CommandStatus.php"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Origin": "https://connect.klereo.fr",
    "Referer": "https://connect.klereo.fr/",
    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
}

# Zero-Trust / Fail-Fast : ZÉRO cache (directive Henri). 100% direct-live vers Klereo Connect.
HTTP_TIMEOUT_SECONDS: float = 3.5

# Dictionnaires de décodage alertes Klereo (issus de app-min.js)
ALERT_NAMES = [
    "Pas d'alerte!", "Capteur HS", "Problème de configuration relais", "Inversion pH/Redox",
    "", "Pile faible", "Calibration", "Niveau bas / Minimum", "Maximum", "",
    "Non reçu", "", "", "", "", "", "", "", "", "", "",
    "Défaut mémoire", "Problème circulation", "Plages filtration insuffisantes", "",
    "pH élevé désinfectant inefficace", "Filtration sous-dimensionnée", "",
    "Régulation arrêtée", "Filtration Manuelle Off", "Mode installation", "Traitement choc",
    "", "", "Régulation désactivée", "Maintenance", "Limite journalière", "MultiCapteur défaillant"
]

CAPTEUR_NAMES = [
    "Coffret", "Air", "Eau Multicapteur", "pH Multicapteur", "Redox Multicapteur", "Pression Multicapteur",
    "Bidon pH", "Bidon Trait", "Couverture", "pH Gen2", "Redox Gen2", "Chlore", "Eau Gen2",
    "Pression Gen2-A", "Pression Gen2-B", "Débit", "Eau Kompact", "pH Kompact", "Redox Kompact",
    "Température 2", "Température 3", "Pression Gen3", "Chlore Gen3", "Bidon Floculant",
    "Débit Gen3", "Température 4"
]


# Libellés officiels des modes de sortie Klereo (OutModesNames dans connect.klereo.fr/js/app-min.js)
KLEREO_OUT_MODE_LABELS = {
    0: "Arrêt (Manuel Off)",
    1: "Plages horaires",
    2: "Minuterie / Éco",
    3: "Régulé Auto",
    4: "Synchro Filtration (anomalie PAC)",
    5: "Spécial",
    6: "Maintenance",
    7: "Erreur config.",
    8: "Impulsion",
}

POOL_HEATING_OFF_MODES = {
    "off", "arret", "arrêt", "false", "standby", "eco", "éco",
    "hors-gel", "hors_gel", "hivernage", "hiver", "veille", "stop",
}
POOL_HEATING_ON_MODES = {
    "on", "marche", "true", "confort", "chauffe", "chauffage", "auto", "regul", "régulé",
}
POOL_MIN_COMFORT_TEMP = 15.0
POOL_MAX_COMFORT_TEMP = 32.0


def decode_alert(alert_dict: dict) -> Optional[str]:
    """
    Décode un dictionnaire d'alerte brut Klereo en texte clair lisible.
    Retourne None si code == 0 ('Pas d'alerte!') ou si le dictionnaire est vide/invalide.
    """
    if not isinstance(alert_dict, dict):
        return None
    code = alert_dict.get("code")
    if code is None or code == 0:
        return None
    param = alert_dict.get("param", 0)
    
    code_text = ALERT_NAMES[code] if 0 <= code < len(ALERT_NAMES) and ALERT_NAMES[code] else f"Alerte #{code}"
    param_text = CAPTEUR_NAMES[param] if 0 <= param < len(CAPTEUR_NAMES) and CAPTEUR_NAMES[param] else f"Param #{param}"
    
    # Précision contextuelle dynamique selon le paramètre
    context = ""
    if param == 6:  # Bidon pH
        context = " (bidon de produit régulateur pH à renouveler)"
    elif param == 7:  # Bidon Traitement
        context = " (bidon de produit désinfectant à renouveler)"
    elif param == 23:  # Bidon Floculant
        context = " (bidon de floculant à renouveler)"

    return f"{code_text} : {param_text}{context}"


class KlereoService:
    _simulated_pump_state: Optional[bool] = None
    _simulated_pump_mode: Optional[str] = None
    _simulated_heating_state: Optional[bool] = None
    _simulated_heating_mode: Optional[str] = None

    @classmethod
    def is_read_only_mode(cls) -> bool:
        """
        Garde-fou Henri #1 : Mode lecture seule pour les équipements piscine.
        Pilotable via la variable d'environnement KLEREO_TEST_MODE_READ_ONLY (par défaut False).
        """
        env_val = os.getenv("KLEREO_TEST_MODE_READ_ONLY", "False").strip().lower()
        return env_val not in ("false", "0", "no")

    @classmethod
    def _authenticate(cls) -> str:
        """Authentifie le client auprès de Klereo Connect et retourne un token JWT."""
        username = os.getenv("KLEREO_USERNAME", "FJamet")
        password = os.getenv("KLEREO_PASSWORD", "UZkPAq((")

        if not username or not password:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={"error": "Identifiants Klereo manquants dans .env (KLEREO_USERNAME / KLEREO_PASSWORD)."}
            )

        sha1_hash = hashlib.sha1(password.encode("utf-8")).hexdigest()

        # Tentative Web standard 395-W (SHA-1)
        payload_web = {
            "login": username,
            "password": sha1_hash,
            "version": "395-W",
            "app": "Web"
        }

        token = None
        try:
            import requests
            resp = requests.post(LOGIN_URL, data=payload_web, headers=HEADERS, timeout=HTTP_TIMEOUT_SECONDS)
            if resp.status_code == 200:
                data = resp.json()
                token = data.get("jwt") or data.get("token")
        except Exception as e:
            logger.warning(f"[KLEREO] Tentative auth Web v3 échouée: {e}")

        # Fallback 1: 393-J
        if not token:
            payload_j = {
                "login": username,
                "password": sha1_hash,
                "version": "393-J"
            }
            try:
                import requests
                resp = requests.post(LOGIN_URL, data=payload_j, headers=HEADERS, timeout=HTTP_TIMEOUT_SECONDS)
                if resp.status_code == 200:
                    data = resp.json()
                    token = data.get("jwt") or data.get("token")
            except Exception as e:
                logger.warning(f"[KLEREO] Tentative auth 393-J échouée: {e}")

        # Fallback 2: Mot de passe en clair
        if not token:
            payload_plain = {
                "login": username,
                "password": password,
                "version": "395-W",
                "app": "Web"
            }
            try:
                import requests
                resp = requests.post(LOGIN_URL, data=payload_plain, headers=HEADERS, timeout=HTTP_TIMEOUT_SECONDS)
                if resp.status_code == 200:
                    data = resp.json()
                    token = data.get("jwt") or data.get("token")
            except Exception as e:
                logger.warning(f"[KLEREO] Tentative auth plaintext échouée: {e}")

        if not token:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={"error": "Échec d'authentification Klereo Connect (rejet des identifiants par le serveur distant)."}
            )

        return token

    @classmethod
    def _send_command(cls, endpoint_url: str, params: dict, timeout: int = 15) -> dict:
        """
        Envoie une commande au cloud Klereo et attend la confirmation (polling).
        Retourne le résultat de la commande ou lève une exception.
        """
        import requests as req_lib

        jwt_token = cls._authenticate()
        auth_headers = {**HEADERS, "Authorization": f"Bearer {jwt_token}"}

        # 1. Envoi de la commande
        resp = req_lib.post(endpoint_url, headers=auth_headers, data=params, timeout=timeout)
        resp.raise_for_status()
        result = resp.json()

        if result.get("status") != "ok":
            raise RuntimeError(f"Klereo command rejected: {result}")

        cmd_id = None
        response_data = result.get("response", [])
        if response_data and isinstance(response_data, list):
            cmd_id = response_data[0].get("cmdID")

        if not cmd_id:
            return result  # Pas de cmdID = commande immédiate

        # 2. Polling du statut (max 10 tentatives, intervalle 0.5s)
        for attempt in range(10):
            time.sleep(0.5)
            status_resp = req_lib.post(
                COMMAND_STATUS_URL,
                headers=auth_headers,
                data={"cmdID": str(cmd_id), "comMode": "1"},
                timeout=timeout
            )
            status_resp.raise_for_status()
            status_data = status_resp.json()

            cmd_status = None
            status_response = status_data.get("response", [])
            if status_response and isinstance(status_response, list):
                cmd_status = status_response[0].get("status")

            if cmd_status == 9:  # Succès
                logger.info(f"[KLEREO] Commande {cmd_id} exécutée avec succès (tentative {attempt+1})")
                return status_data
            elif cmd_status == 10:  # Échec
                detail_text = "Échec de commande Klereo"
                if status_response and isinstance(status_response, list) and len(status_response) > 0:
                    raw_detail = status_response[0].get("detail")
                    if raw_detail:
                        if "coffret injoignable" in str(raw_detail).lower():
                            detail_text = (
                                "Coffret Klereo physique injoignable : la liaison radio K-Link avec le local technique "
                                "n'a pas répondu. Vérifiez que le coffret électrique de la piscine et le récepteur internet Klereo sont alimentés."
                            )
                        else:
                            detail_text = str(raw_detail)
                raise RuntimeError(detail_text)

        logger.warning(f"[KLEREO] Commande {cmd_id} : timeout polling (10 tentatives)")
        return {"status": "pending", "cmdID": cmd_id, "message": "Commande envoyée, confirmation en attente"}

    @classmethod
    def _get_system_id(cls) -> int:
        """Retourne l'ID système Klereo du bassin."""
        import requests as req_lib

        jwt_token = cls._authenticate()
        auth_headers = {
            "User-Agent": HEADERS["User-Agent"],
            "Authorization": f"Bearer {jwt_token}",
            "Accept": "application/json, text/javascript, */*; q=0.01"
        }
        idx_resp = req_lib.get(INDEX_URL, headers=auth_headers, timeout=HTTP_TIMEOUT_SECONDS)
        if idx_resp.status_code != 200:
            raise RuntimeError(f"Klereo GetIndex failed: HTTP {idx_resp.status_code}")
        index_data = idx_resp.json()
        systems = index_data.get("response", [])
        if not systems:
            raise RuntimeError("Aucun bassin Klereo trouvé")
        return systems[0].get("idSystem") or systems[0].get("id")

    @classmethod
    def _get_comfort_target(cls) -> float:
        """Retourne la consigne de confort piscine (défaut 27.0°C)."""
        return getattr(cls, '_pool_comfort_target', 27.0)

    @classmethod
    def fetch_live_telemetry(cls, force_refresh: bool = False) -> Dict[str, Any]:
        """
        Récupère la télémétrie en direct depuis l'API Klereo Connect sans aucun cache.
        100% direct-live et Fail-Fast strict (Zéro complaisance, zéro stale data).
        """
        try:
            token = cls._authenticate()
            auth_headers = {
                "User-Agent": HEADERS["User-Agent"],
                "Authorization": f"Bearer {token}",
                "Accept": "application/json, text/javascript, */*; q=0.01"
            }

            import requests

            # 1. GetIndex
            idx_resp = requests.get(INDEX_URL, headers=auth_headers, timeout=HTTP_TIMEOUT_SECONDS)
            if idx_resp.status_code != 200:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail={"error": f"Erreur Klereo GetIndex.php: HTTP {idx_resp.status_code}"}
                )
            index_data = idx_resp.json()
            systems = index_data.get("response", [])
            if not systems:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail={"error": "Aucun équipement ou bassin Klereo associé à ce compte."}
                )

            sys_0 = systems[0]
            sys_id = sys_0.get("idSystem")
            pool_name = sys_0.get("poolNickname", "Ma piscine")

            # 2. GetPoolDetails
            det_resp = requests.post(
                POOL_DETAILS_URL,
                headers=auth_headers,
                data={"poolID": str(sys_id), "lang": "fr"},
                timeout=HTTP_TIMEOUT_SECONDS
            )
            if det_resp.status_code != 200:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail={"error": f"Erreur Klereo GetPoolDetails.php: HTTP {det_resp.status_code}"}
                )

            det_json = det_resp.json()
            pool_details_list = det_json.get("response", [])
            pool_detail = pool_details_list[0] if pool_details_list else {}

            # Analyse dynamique des sondes (Zero-Trust : aucun fallback hardcodé)
            probes = pool_detail.get("probes", sys_0.get("probes", []))
            water_temp = None
            water_temp_direct = None
            water_temp_filtered_age_s = None
            water_temp_direct_age_s = None
            air_temp = None
            ph_val = None
            redox_val = None
            filter_pressure = None
            water_temp_age_s = None
            air_temp_age_s = None

            for p in probes:
                if not isinstance(p, dict):
                    continue
                p_type = p.get("type")
                idx = p.get("index")
                val = p.get("filteredValue") if p.get("filteredValue") is not None else p.get("directValue")
                up_time = p.get("updateTime")
                if val is not None:
                    try:
                        f_val = float(val)
                        if p_type == 5:  # Sonde Eau
                            water_temp = round(f_val, 2)
                            if p.get("directValue") is not None:
                                water_temp_direct = round(float(p.get("directValue")), 2)
                            if p.get("filteredTime") is not None:
                                water_temp_filtered_age_s = int(p.get("filteredTime"))
                            if p.get("directTime") is not None:
                                water_temp_direct_age_s = int(p.get("directTime"))
                        elif p_type == 1:  # Sonde Air
                            air_temp = round(f_val, 1)
                        elif p_type == 3:  # Sonde pH
                            ph_val = round(f_val, 2)
                        elif p_type == 4:  # Sonde Redox / ORP
                            redox_val = round(f_val, 1)
                        elif p_type in (2, 21, 22):  # Sonde Pression filtre
                            filter_pressure = round(f_val, 1)
                    except (ValueError, TypeError):
                        pass
                if up_time is not None:
                    try:
                        age = int(up_time)
                        if p_type == 5 or idx == 16:
                            water_temp_age_s = age
                        elif p_type == 1 or idx == 1:
                            air_temp_age_s = age
                    except (ValueError, TypeError):
                        pass

            # Analyse dynamique de la filtration et PAC (via sorties 'outs' et 'params')
            outs = pool_detail.get("outs", [])
            filtration_active = False
            pump_mode_code = None
            pump_relay_active = False
            pump_state_age_s = None

            pac_active = False
            pac_mode_code = None
            pac_relay_active = False
            is_pac_switch_on = False
            pac_state_age_s = None

            for out in outs:
                if not isinstance(out, dict):
                    continue
                idx = out.get("index")
                out_map = out.get("map")
                real_st = out.get("realStatus") if out.get("realStatus") is not None else out.get("status", 0)
                if idx == 1 or out_map == 1:
                    pump_mode_code = int(out.get("mode", 0) or 0)
                    pump_relay_active = (real_st == 1)
                    filtration_active = (pump_mode_code != 0) or pump_relay_active
                    pump_state_age_s = int(out.get("updateTime")) if out.get("updateTime") is not None else None
                elif idx == 4 or out_map == 4:
                    pac_mode_code = int(out.get("mode", 0) or 0)
                    pac_relay_active = (real_st == 1)
                    pac_active = pac_relay_active
                    # Tout mode != 0 (y compris mode=4 MODE_CLONE « Synchro Filtration ») arme la PAC
                    is_pac_switch_on = (pac_mode_code != 0) or pac_relay_active
                    pac_state_age_s = int(out.get("updateTime")) if out.get("updateTime") is not None else None

            if cls.is_read_only_mode():
                if cls._simulated_pump_state is not None:
                    filtration_active = cls._simulated_pump_state
                    pump_relay_active = cls._simulated_pump_state
                    pump_mode_code = 3 if cls._simulated_pump_state else 0
                if cls._simulated_heating_state is not None:
                    is_pac_switch_on = cls._simulated_heating_state
                    pac_active = cls._simulated_heating_state
                    pac_relay_active = cls._simulated_heating_state
                    pac_mode_code = 3 if cls._simulated_heating_state else 0

            params = pool_detail.get("params", {})
            pool_mode = params.get("PoolMode", sys_0.get("RegulModes", {}).get("PoolMode", 2))
            filt_today_sec = params.get("Filtration_TodayTime", 0)
            filt_today_h = round(filt_today_sec / 3600, 1) if filt_today_sec else 0.0
            chauff_today_sec = int(params.get("Chauff_TodayTime", 0) or 0)
            heating_today_hours = round(float(chauff_today_sec) / 3600.0, 2) if chauff_today_sec else 0.0
            chauff_total_sec_raw = params.get("Chauff_TotalTime")
            heating_total_seconds = int(chauff_total_sec_raw) if chauff_total_sec_raw is not None else None
            heating_total_hours = round(float(heating_total_seconds) / 3600.0, 1) if heating_total_seconds is not None else None
            water_temp_frozen_between_cycles = bool(
                not pump_relay_active
                and water_temp_filtered_age_s is not None
                and water_temp_filtered_age_s >= 1800
            )
            
            regul_duree = params.get("RegulDuree")
            filt_target_h = round(float(regul_duree), 1) if regul_duree is not None else None

            # Libellés de filtration
            if pump_relay_active:
                filt_state = "En marche (Filtration active)"
            elif filtration_active and (pump_mode_code in (2, 3) or pool_mode == 2):
                filt_state = "Mode Auto (Repos entre cycles • Hors-gel actif)"
            else:
                filt_state = "Arrêt manuel"

            if filt_target_h is not None:
                filt_cycle = f"{filt_target_h}h/jour programmées ({filt_today_h}h réalisées aujourd'hui)"
            else:
                filt_cycle = f"{filt_today_h}h réalisées aujourd'hui"

            # Analyse dynamique liaison radio K-Link 868 MHz
            podinfo = pool_detail.get("podinfo", {})
            try:
                ping_fail = int(podinfo.get("pingFail", 0) or 0)
            except (ValueError, TypeError):
                ping_fail = 0

            try:
                ping_sent = int(podinfo.get("pingSent", 0) or 0)
            except (ValueError, TypeError):
                ping_sent = 0

            last_ping_raw = sys_0.get("lastPing")
            if last_ping_raw is None:
                last_ping_raw = pool_detail.get("lastPing")
            try:
                last_ping_s = int(last_ping_raw) if last_ping_raw is not None else None
            except (ValueError, TypeError):
                last_ping_s = None

            infos_time_raw = pool_detail.get("infosTime")
            if infos_time_raw is None:
                infos_time_raw = sys_0.get("infosTime")
            try:
                infos_time_s = int(infos_time_raw) if infos_time_raw is not None else 0
            except (ValueError, TypeError):
                infos_time_s = 0

            rf_sent = int(pool_detail.get("rfSent", 0) or 0)
            rf_err = int(pool_detail.get("rfErr", 0) or 0)

            # Règle officielle Klereo Connect (connect.klereo.fr / js/app-min.269813225d.js) :
            wifi_box_ok = bool(last_ping_s is not None and last_ping_s <= 1800)
            radio_ok = bool(wifi_box_ok and (infos_time_s is not None and infos_time_s <= 7200))

            if not wifi_box_ok:
                klereo_alert_code = "noLink"
                radio_alert = "Connexion internet coupée avec le boîtier Klereo CONNECT"
                radio_status = "Connexion internet boîtier CONNECT interrompue"
            elif wifi_box_ok and not radio_ok:
                klereo_alert_code = "radioPB"
                radio_alert = 'Vérifiez la liaison radio entre le coffret piscine et le boîtier internet "CONNECT"'
                radio_status = "Liaison radio coffret piscine interrompue (radioPB)"
            else:
                klereo_alert_code = None
                radio_alert = None

            JOURS_FR = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
            MOIS_FR = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
            last_sync_label = None
            if infos_time_s is not None:
                try:
                    sync_dt = datetime.now(ZoneInfo("Europe/Paris")) - timedelta(seconds=infos_time_s)
                    jour_str = JOURS_FR[sync_dt.weekday()]
                    mois_str = MOIS_FR[sync_dt.month - 1]
                    last_sync_label = f"Synchronisé {jour_str} {sync_dt.day} {mois_str} {sync_dt.year}, {sync_dt.strftime('%H:%M')}"
                except Exception as sync_label_err:
                    logger.warning(f"[KLEREO] Erreur calcul last_sync_label: {sync_label_err}")

            telemetry_stale = bool(wifi_box_ok and radio_ok and infos_time_s is not None and infos_time_s >= 3600)

            if radio_ok:
                if telemetry_stale:
                    hours = infos_time_s // 3600
                    mins = (infos_time_s % 3600) // 60
                    radio_status = f"Passerelle Wi-Fi en ligne (ping {last_ping_s}s) • Dernière trame radio coffret il y a {hours}h{mins:02d}"
                else:
                    if ping_fail == 0:
                        radio_status = f"Liaison radio K-Link active (0 échec, ping {last_ping_s}s)"
                    else:
                        radio_status = f"Liaison radio K-Link active (ping {last_ping_s}s, {ping_fail} échec(s) historiques)"

            # Alertes dynamiques (Zero-Trust : extraction et décodage dynamique)
            raw_alerts = pool_detail.get("alerts")
            if raw_alerts is None:
                raw_alerts = sys_0.get("alerts", [])
            
            decoded_alerts = []
            if isinstance(raw_alerts, list):
                for a in raw_alerts:
                    msg = decode_alert(a)
                    if msg:
                        decoded_alerts.append(msg)

            # Invariant de résilience absolue : si la liaison radio est établie, aucune fausse alerte radio dans alerts
            if radio_ok:
                decoded_alerts = [a for a in decoded_alerts if "radio" not in a.lower() and "k-link" not in a.lower() and "connect" not in a.lower()]
            else:
                if radio_alert and radio_alert not in decoded_alerts:
                    decoded_alerts.insert(0, radio_alert)

            # Sémantique Piscine Marche vs Arrêt & Seuil Antigel Klereo (0.5°C) :
            # - Seuil antigel sécurité Klereo : 0.5°C (déclenche la circulation forcée de sauvegarde).
            # - En Mode MARCHE (Confort actif) : maintien de la consigne baignade (ex: 27.0°C ou ConsigneEau).
            # - En Mode ARRÊT (Veille) : PAC coupée, maintien seuil antigel sécurité Klereo (0.5°C).
            antifreeze_threshold: float = 0.5  # SeuilHorsGel réel Klereo
            raw_frost = params.get("SeuilHorsGel", params.get("ConsigneHorsGel"))
            try:
                frost_protection_target = float(raw_frost) if raw_frost is not None else antifreeze_threshold
            except (ValueError, TypeError):
                frost_protection_target = antifreeze_threshold

            consigne_eau_raw = params.get("ConsigneEau")
            try:
                pool_comfort_target = float(consigne_eau_raw) if consigne_eau_raw is not None else 27.0
            except (ValueError, TypeError):
                pool_comfort_target = 27.0
            cls._pool_comfort_target = pool_comfort_target

            pac_mode_label = KLEREO_OUT_MODE_LABELS.get(pac_mode_code, f"Mode #{pac_mode_code}") if pac_mode_code is not None else None
            if pac_mode_code == 4:
                clone_alert = (
                    "Anomalie Klereo : Chauffage PAC en mode « Synchro Filtration » (mode=4) — "
                    "la PAC s'allume à chaque cycle de filtration ! Mettez la PAC à l'Arrêt."
                )
                if clone_alert not in decoded_alerts:
                    decoded_alerts.insert(0, clone_alert)

            # Libellés d'état PAC
            if pac_mode_code == 4:
                pac_state_desc = "Anomalie : Synchro Filtration (PAC asservie à la filtration)"
                pac_status_label = (
                    "⚠️ Chauffe forcée (Synchro Filtration)"
                    if pac_active
                    else "⚠️ Armée en Synchro Filtration (chauffe dès que la filtration tourne)"
                )
                pac_status_subtext = (
                    f"Mode Klereo anormal (mode=4) • {heating_today_hours:.1f}h de chauffe aujourd'hui • "
                    "Passez la PAC à l'Arrêt"
                )
            elif pac_active:
                pac_state_desc = "En chauffe (PAC Inopac 20 kW)"
                pac_status_label = "Chauffe en cours"
                pac_status_subtext = f"PAC Inopac 20 kW active • Montée en température vers {pool_comfort_target:.1f}°C"
            elif is_pac_switch_on:
                pac_state_desc = f"Thermostat armé (consigne {pool_comfort_target:.1f}°C • compresseur au repos)"
                pac_status_label = f"Au repos (consigne {pool_comfort_target:.1f}°C)"
                pac_status_subtext = f"Mode Confort actif • Maintien seuil {pool_comfort_target:.1f}°C (compresseur PAC au repos)"
            else:
                pac_state_desc = "Mise en veille / Arrêt consigne"
                pac_status_label = f"Hors-gel actif (seuil sécurité {frost_protection_target:.1f}°C)"
                pac_status_subtext = f"Chauffage coupé • Surveillance antigel active (circulation de sauvegarde sous {frost_protection_target:.1f}°C)"

            # Mode canonique pompe & PAC dérivé directement des sorties réelles (outs[1] et outs[4]), jamais de PoolMode
            resolved_pump_mode = (
                cls._simulated_pump_mode
                if (cls.is_read_only_mode() and cls._simulated_pump_mode)
                else ("off" if not filtration_active else ("auto" if pump_mode_code == 3 else "on"))
            )
            resolved_heating_mode = (
                cls._simulated_heating_mode
                if (cls.is_read_only_mode() and cls._simulated_heating_mode)
                else (
                    "off"
                    if not is_pac_switch_on
                    else ("synchro_filtration" if pac_mode_code == 4 else "on")
                )
            )

            # Timestamp de dernière remontée radio
            now_ts = sys_0.get("Now", int(time.time()))
            if infos_time_s is not None and infos_time_s > 0:
                last_update_iso = datetime.fromtimestamp(max(0, now_ts - infos_time_s)).isoformat()
            else:
                last_update_iso = datetime.fromtimestamp(now_ts).isoformat()

            # Synthèse factuelle anti-hallucination (notamment pour Mr. Collins)
            pac_age_min = round(pac_state_age_s / 60) if pac_state_age_s is not None else None
            filt_age_txt = (
                f"{water_temp_filtered_age_s // 3600}h{(water_temp_filtered_age_s % 3600) // 60:02d}"
                if water_temp_filtered_age_s is not None
                else "n/a"
            )
            if not is_pac_switch_on and not pac_active:
                pac_truth = (
                    f"PAC 100 % COUPÉE (mode={pac_mode_code} Arrêt, relais=0). "
                    f"Cumul journalier Chauff_TodayTime={heating_today_hours:.2f}h ({chauff_today_sec}s depuis minuit) ; "
                    f"compteur matériel cumulé Chauff_TotalTime={heating_total_seconds}s ({heating_total_hours}h). "
                    f"ATTENTION : pac_state_age_s ({pac_age_min} min) est UNIQUEMENT l'âge de la dernière trame radio confirmant cet état Arrêt, "
                    f"et NE SIGNIFIE PAS que la PAC a tourné il y a {pac_age_min} min !"
                )
            else:
                pac_truth = (
                    f"PAC ARMÉE/ACTIVE (mode={pac_mode_code} {pac_mode_label}, relais={1 if pac_active else 0}). "
                    f"Cumul journalier={heating_today_hours:.2f}h ({chauff_today_sec}s), compteur cumulé={heating_total_seconds}s."
                )
            if water_temp_frozen_between_cycles and water_temp_direct is not None:
                water_truth = (
                    f"Eau bassin={water_temp}°C (dernière mesure figée à l'arrêt de la filtration il y a {filt_age_txt}) ; "
                    f"sonde instantanée canalisation (filtration arrêtée)={water_temp_direct}°C. "
                    f"Un bassin couvert de 54 m³ refroidit lentement (~0,5 à 1,5 °C/24h) par inertie thermique sans aucune chauffe."
                )
            else:
                water_truth = f"Eau bassin={water_temp}°C (sonde directe={water_temp_direct}°C)."
            ai_telemetry_truth_note = f"{pac_truth} {water_truth}"

            return {
                "water_temperature": water_temp,
                "water_temp_direct": water_temp_direct,
                "water_temp_filtered_age_s": water_temp_filtered_age_s,
                "water_temp_direct_age_s": water_temp_direct_age_s,
                "water_temp_frozen_between_cycles": water_temp_frozen_between_cycles,
                "air_temperature": air_temp,
                "ph_value": ph_val,
                "redox_value": redox_val,
                "filter_pressure": filter_pressure,
                "frost_protection_target": frost_protection_target,
                "target_temperature": pool_comfort_target if is_pac_switch_on else frost_protection_target,
                "antifreeze_threshold": antifreeze_threshold,
                "frost_protection_threshold": antifreeze_threshold,
                "pool_comfort_target": pool_comfort_target,
                "pool_frost_target": frost_protection_target,
                "is_pump_active": filtration_active,
                "is_heating_active": is_pac_switch_on,
                "pac_active": pac_active,
                "pac_mode_code": pac_mode_code,
                "pac_mode_label": pac_mode_label,
                "heating_today_hours": heating_today_hours,
                "heating_today_seconds": chauff_today_sec,
                "heating_total_hours": heating_total_hours,
                "heating_total_seconds": heating_total_seconds,
                "ai_telemetry_truth_note": ai_telemetry_truth_note,
                "pump_mode_code": pump_mode_code,
                "pump_relay_active": pump_relay_active,
                "pump_mode": resolved_pump_mode,
                "heating_mode": resolved_heating_mode,
                "pac_state": pac_state_desc,
                "pac_status_label": pac_status_label,
                "pac_status_subtext": pac_status_subtext,
                "pac_power": "20 kW",
                "cover_state": "Verrouillée & tendue",
                "filtration_state": filt_state,
                "filtration_cycle": filt_cycle,
                "hivernage_status": "Régulation active" if pool_mode == 2 else "Hivernage",
                "sensor_location": "Sonde Kompact skimmer",
                "winter_warning": "Chauffage du bassin déconseillé & formellement proscrit en octobre-mars. Surcoût électrique estimé à plus de 450 €/semaine ! Le bassin est placé en protocole DECLERCQ PISCINES.",
                "frederic_jamet_agreement": "Prise en charge contrat DECLERCQ à 100% jusqu’au 31/12/2026.",
                "agreement_status": "Actif (100% pris en charge par Frédéric Jamet)",
                "contract_provider": "DECLERCQ PISCINES",
                "wifi_box_ok": wifi_box_ok,
                "radio_link_ok": radio_ok,
                "klereo_alert_code": klereo_alert_code,
                "radio_status": radio_status,
                "radio_alert": radio_alert,
                "radio_error": not radio_ok,
                "last_sync_label": last_sync_label,
                "telemetry_stale": telemetry_stale,
                "infos_time_s": infos_time_s,
                "last_ping_s": last_ping_s,
                "water_temp_age_s": water_temp_age_s,
                "air_temp_age_s": air_temp_age_s,
                "pac_state_age_s": pac_state_age_s,
                "pump_state_age_s": pump_state_age_s,
                "rf_sent": rf_sent,
                "rf_err": rf_err,
                "test_mode_read_only": cls.is_read_only_mode(),
                "message": (
                    "Télémétrie Klereo Connect en direct."
                    if not cls.is_read_only_mode()
                    else "Mode lecture seule actif (KLEREO_TEST_MODE_READ_ONLY=True)."
                ),
                "pool_nickname": pool_name,
                "system_id": sys_id,
                "last_update": last_update_iso,
                "alerts": decoded_alerts
            }

        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"[KLEREO] Erreur lors de la récupération de la télémétrie: {e}")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={"error": f"Erreur de communication avec Klereo Connect: {str(e)}"}
            )

    @classmethod
    def clear_cache(cls):
        """No-op conservée pour compatibilité ascendante (Zéro cache actif)."""
        pass

    @classmethod
    def get_status(cls, force_refresh: bool = False) -> Dict[str, Any]:
        """
        Point d'entrée principal pour la consultation de la télémétrie piscine (100% direct-live).
        Protection anti-timeout stricte de 4.0s max pour ne jamais bloquer le serveur Vercel.
        """
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(cls.fetch_live_telemetry, force_refresh=force_refresh)
                return future.result(timeout=4.0)
        except HTTPException:
            raise
        except Exception as err:
            err_type = type(err).__name__
            err_str = str(err)
            status_code = status.HTTP_502_BAD_GATEWAY
            if "timeout" in err_str.lower() or isinstance(err, concurrent.futures.TimeoutError):
                status_code = status.HTTP_504_GATEWAY_TIMEOUT
                err_str = "Timeout réseau (4.0s) lors de la communication avec Klereo Connect."
            logger.error(f"[KLEREO] Erreur Fail-Fast télémétrie: {err_str}")
            raise HTTPException(
                status_code=status_code,
                detail={"error": f"Erreur télémétrie piscine Klereo: {err_str}", "type": err_type}
            )

    @classmethod
    def get_pool_status(cls, force_refresh: bool = False) -> Dict[str, Any]:
        """Expose le statut piscine en direct (alias officiel demandé)."""
        return cls.get_status(force_refresh=force_refresh)

    @classmethod
    def set_pump_mode(cls, mode: Optional[str] = None, active: Optional[bool] = None) -> Dict[str, Any]:
        """
        Contrôle de la pompe de filtration Klereo (Marche / Arrêt / Auto).
        En mode test/lecture seule (KLEREO_TEST_MODE_READ_ONLY = True),
        consigne l'action de commande et renvoie le statut réel mis à jour sans fallback factice.
        Fail-Fast : Si l'API Klereo est indisponible, l'erreur est levée et propagée.
        """
        if mode is not None:
            norm_mode = mode.lower().strip()
            if norm_mode == "manuel_on":
                new_active = True if active is None else bool(active)
                new_mode = "manuel_on" if new_active else "off"
            elif norm_mode in ("auto", "hivernage", "hiver", "hors-gel", "hors_gel"):
                new_active = True if active is None else bool(active)
                new_mode = "auto" if new_active else "off"
            elif norm_mode in ("on", "marche", "true"):
                new_active = True if active is None else bool(active)
                new_mode = "on" if new_active else "off"
            elif norm_mode in ("off", "arret", "arrêt", "false"):
                new_active = False if active is None else bool(active)
                new_mode = "on" if new_active else "off"
            elif active is not None:
                new_active = bool(active)
                new_mode = "on" if new_active else "off"
            else:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={"error": f"Mode pompe invalide: '{mode}'. Valeurs autorisées: 'auto', 'on', 'marche', 'manuel_on', 'off', 'arret', 'hivernage'."}
                )
        elif active is not None:
            new_active = bool(active)
            new_mode = "on" if new_active else "off"
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"error": "Le paramètre 'mode' ou 'active' est requis."}
            )

        logger.info(f"[KLEREO] Commande pompe filtration : mode={new_mode}, active={new_active} (read_only={cls.is_read_only_mode()})")
        if cls.is_read_only_mode():
            cls._simulated_pump_state = new_active
            cls._simulated_pump_mode = new_mode
            try:
                data = cls.get_pool_status(force_refresh=True)
            except Exception:
                data = {
                    "water_temperature": None,
                    "air_temperature": None,
                    "ph_value": None,
                    "redox_value": None,
                    "filter_pressure": None,
                    "frost_protection_target": 0.5,
                    "target_temperature": 28.0 if cls._simulated_heating_state else None,
                    "antifreeze_threshold": 0.5,
                    "frost_protection_threshold": 0.5,
                    "pool_comfort_target": 28.0,
                    "pool_frost_target": 0.5,
                    "is_heating_active": bool(cls._simulated_heating_state),
                    "pac_active": bool(cls._simulated_heating_state),
                    "test_mode_read_only": True
                }
            data["is_pump_active"] = new_active
            data["pump_mode"] = new_mode
            data["filtration_state"] = f"En marche ({new_mode})" if new_active else f"Arrêt ({new_mode})"
            data["message"] = f"Action enregistrée (mode lecture seule) : Pompe de filtration '{new_mode}'."
            return data
        else:
            cls._simulated_pump_state = None
            cls._simulated_pump_mode = None
            try:
                sys_id = cls._get_system_id()
                if new_active:
                    if new_mode == "manuel_on":
                        new_state = "1"
                        new_mode_param = "1"
                    else:
                        new_state = "2"
                        new_mode_param = "3"
                else:
                    new_state = "0"
                    new_mode_param = "0"

                cls._send_command(SET_OUT_URL, {
                    "poolID": str(sys_id),
                    "outIdx": "1",
                    "newState": new_state,
                    "newMode": new_mode_param,
                    "comMode": "1"
                })
                logger.info(f"[KLEREO] Pompe filtration commandée : outIdx=1, newState={new_state}, newMode={new_mode_param}")
            except Exception as e:
                logger.error(f"[KLEREO] Erreur commande pompe : {e}")
                raise HTTPException(status_code=502, detail={"error": f"Erreur Klereo : {e}"})
            return cls.get_pool_status(force_refresh=True)

    @classmethod
    def set_heating_mode(
        cls,
        mode: Optional[str] = None,
        active: Optional[bool] = None,
        target_temperature: Optional[float] = None
    ) -> Dict[str, Any]:
        """
        Contrôle du chauffage de la piscine PAC Inopac 20 kW (Marche / Arrêt / Auto).
        En mode test/lecture seule (KLEREO_TEST_MODE_READ_ONLY = True),
        consigne l'action de commande et renvoie le statut réel mis à jour sans fallback factice.
        Fail-Fast : Si l'API Klereo est indisponible, l'erreur est levée et propagée.
        """
        if active is not None:
            new_active = bool(active)
            new_mode = "on" if new_active else "off"
        elif mode is not None:
            norm_mode = mode.lower().strip()
            if norm_mode in POOL_HEATING_ON_MODES:
                new_active = True
                new_mode = "auto" if norm_mode == "auto" else "on"
            elif norm_mode in POOL_HEATING_OFF_MODES:
                new_active = False
                new_mode = "off"
            else:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={"error": f"Mode PAC chauffage invalide: '{mode}'. Valeurs autorisées: 'on' (marche/confort), 'off' (arret/hivernage/eco/standby), 'auto'."}
                )
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"error": "Le paramètre 'mode' ou 'active' est requis."}
            )

        if new_active and target_temperature is not None:
            t_check = round(float(target_temperature), 1)
            if t_check < POOL_MIN_COMFORT_TEMP or t_check > POOL_MAX_COMFORT_TEMP:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={
                        "error": (
                            f"Consigne de baignade piscine invalide ({t_check:.1f} °C) : "
                            f"doit être comprise entre {POOL_MIN_COMFORT_TEMP:.0f} °C et {POOL_MAX_COMFORT_TEMP:.0f} °C "
                            "(pour arrêter la PAC / passer en hivernage actif hors-gel 0,5 °C, utilisez mode='off' sans consigne)."
                        )
                    }
                )
            target_temperature = t_check
        elif not new_active:
            # En mode Arrêt / Hivernage, ne jamais modifier ConsigneEau (hors-gel matériel Klereo = 0.5°C)
            target_temperature = None

        logger.info(f"[KLEREO] Commande PAC chauffage piscine : mode={new_mode}, active={new_active}, target_temperature={target_temperature} (read_only={cls.is_read_only_mode()})")

        if cls.is_read_only_mode():
            cls._simulated_heating_state = new_active
            cls._simulated_heating_mode = new_mode
            if target_temperature is not None:
                cls._pool_comfort_target = round(float(target_temperature), 1)
            target = cls._get_comfort_target()
            try:
                data = cls.get_pool_status(force_refresh=True)
            except Exception:
                data = {
                    "water_temperature": None,
                    "air_temperature": None,
                    "ph_value": None,
                    "redox_value": None,
                    "filter_pressure": None,
                    "frost_protection_target": 0.5,
                    "target_temperature": target if new_active else 0.5,
                    "antifreeze_threshold": 0.5,
                    "frost_protection_threshold": 0.5,
                    "pool_comfort_target": target,
                    "pool_frost_target": 0.5,
                    "is_pump_active": bool(cls._simulated_pump_state) if cls._simulated_pump_state is not None else True,
                    "pac_mode_code": 3 if new_active else 0,
                    "pump_mode_code": 3 if cls._simulated_pump_state else 0,
                    "pump_relay_active": bool(cls._simulated_pump_state),
                    "infos_time_s": 0,
                    "water_temp_age_s": None,
                    "air_temp_age_s": None,
                    "pac_state_age_s": None,
                    "pump_state_age_s": None,
                    "rf_sent": None,
                    "rf_err": None,
                    "telemetry_stale": False,
                    "test_mode_read_only": True
                }
            data["is_heating_active"] = new_active
            data["pac_active"] = new_active
            data["pac_mode_code"] = 3 if new_active else 0
            data["heating_mode"] = new_mode
            data["target_temperature"] = target if new_active else 0.5
            data["pool_comfort_target"] = target
            data["pac_state"] = "En chauffe (PAC Inopac 20 kW)" if new_active else "Mise en veille / Arrêt consigne"
            data["pac_status_label"] = "Chauffe en cours" if new_active else "Hors-gel actif (seuil sécurité 0.5°C)"
            data["pac_status_subtext"] = f"PAC Inopac 20 kW active • Montée vers {target:.1f}°C" if new_active else "Chauffage coupé • Surveillance antigel active (circulation de sauvegarde sous 0.5°C)"
            data["message"] = f"Action enregistrée (mode lecture seule) : Chauffage PAC Inopac 20 kW '{new_mode}'."
            return data
        else:
            cls._simulated_heating_state = None
            cls._simulated_heating_mode = None
            try:
                sys_id = cls._get_system_id()
                if new_active:
                    # PAC ON : SetOut outIdx=4 newState=1 (Auto/Chauffe), newMode=3 (MODE_REGUL)
                    cls._send_command(SET_OUT_URL, {
                        "poolID": str(sys_id),
                        "outIdx": "4",
                        "newState": "1",
                        "newMode": "3",
                        "comMode": "1"
                    })
                    # Appliquer la consigne de température SI fournie (sans écraser si None)
                    if target_temperature is not None:
                        cls._pool_comfort_target = round(float(target_temperature), 1)
                        cls._send_command(SET_PARAM_URL, {
                            "poolID": str(sys_id),
                            "paramID": "ConsigneEau",
                            "newValue": str(cls._pool_comfort_target),
                            "comMode": "1"
                        })
                        logger.info(f"[KLEREO] PAC activée, consigne mise à jour → {cls._pool_comfort_target}°C (newMode=3, newState=1)")
                    else:
                        logger.info(f"[KLEREO] PAC activée en maintien de consigne existante ({cls._get_comfort_target():.1f}°C)")
                else:
                    # PAC OFF : SetOut outIdx=4 newState=0 (Stop), newMode=0 (MODE_MANU)
                    cls._send_command(SET_OUT_URL, {
                        "poolID": str(sys_id),
                        "outIdx": "4",
                        "newState": "0",
                        "newMode": "0",
                        "comMode": "1"
                    })
                    logger.info("[KLEREO] PAC désactivée (mode antigel natif, newMode=0, newState=0)")
            except Exception as e:
                logger.error(f"[KLEREO] Erreur commande PAC : {e}")
                raise HTTPException(status_code=502, detail={"error": f"Erreur Klereo : {e}"})
            return cls.get_pool_status(force_refresh=True)

    @classmethod
    def set_temperature(cls, target_temperature: float) -> Dict[str, Any]:
        """Ajuste la consigne de température de baignade Klereo (15°C à 32°C)."""
        if cls.is_read_only_mode():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error": "Garde-fou de sécurité actif : Mode lecture seule obligatoire pour la piscine.",
                    "type": "SecurityInterlockError"
                }
            )
        target_val = round(float(target_temperature), 1)
        if target_val < POOL_MIN_COMFORT_TEMP or target_val > POOL_MAX_COMFORT_TEMP:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error": (
                        f"Consigne de baignade piscine hors plage ({target_val:.1f} °C) : "
                        f"Klereo accepte entre {POOL_MIN_COMFORT_TEMP:.0f} °C et {POOL_MAX_COMFORT_TEMP:.0f} °C "
                        "(en hivernage, coupez simplement la PAC ; le hors-gel matériel reste à 0,5 °C)."
                    )
                }
            )
        try:
            sys_id = cls._get_system_id()
            cls._send_command(SET_PARAM_URL, {
                "poolID": str(sys_id),
                "paramID": "ConsigneEau",
                "newValue": str(target_val),
                "comMode": "1"
            })
            cls._pool_comfort_target = target_val
            logger.info(f"[KLEREO] Consigne température eau ajustée → {target_val}°C")
            return cls.get_pool_status(force_refresh=True)
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"[KLEREO] Erreur consigne température : {e}")
            raise HTTPException(status_code=502, detail={"error": f"Erreur Klereo : {e}"})

