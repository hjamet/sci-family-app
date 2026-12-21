from datetime import datetime, date
from typing import List, Dict, Any, Optional, Tuple
import unicodedata
import json
import re

def calculate_reservation_days(start_date: str, end_date: str) -> int:
    """
    Calculates the number of days for a reservation (inclusive of start and end dates).
    """
    try:
        d1 = datetime.strptime(start_date, "%Y-%m-%d")
        d2 = datetime.strptime(end_date, "%Y-%m-%d")
        return max((d2 - d1).days + 1, 1)
    except Exception:
        return 7  # Fallback standard week


def calculate_effective_rooms(
    accepts_extra_family: Optional[bool] = True,
    rooms_count: Optional[int] = 1,
    chambers_used: Optional[int] = 1,
    cohabitation_type: Optional[str] = None
) -> int:
    """
    Henri's Capacity Penalty Rule:
    If cohabitation_type == 'exclusive' or accepts_extra_family is False,
    exclusive booking penalty applies -> rooms_count = 7 (100% SCI capacity penalty, ratio = 1.0).
    Otherwise, returns selected rooms_count (0 allowed for day visits without bedrooms), fallback to chambers_used or 1.
    """
    if cohabitation_type == "exclusive" or accepts_extra_family is False:
        return 7
    if rooms_count is not None and rooms_count >= 0:
        return rooms_count
    if chambers_used is not None and chambers_used >= 0:
        return chambers_used
    return 1


def calculate_reservation_score(
    start_date: str,
    end_date: str,
    accepts_extra_family: Optional[bool] = True,
    rooms_count: Optional[int] = 1,
    chambers_used: Optional[int] = 1,
    cohabitation_type: Optional[str] = None
) -> float:
    """
    Calculates single reservation occupation score O_u_i = days * effective_rooms.
    """
    days = calculate_reservation_days(start_date, end_date)
    rooms = calculate_effective_rooms(accepts_extra_family, rooms_count, chambers_used, cohabitation_type)
    return float(days * rooms)


# ==============================================================================
# AXES ORTHOGONAUX OFFICIELS (ÉCHELLES 1–10) : DIFFICULTÉ (points) vs URGENCE
# ==============================================================================

MIN_SCALE_SCORE: int = 1
MAX_SCALE_SCORE: int = 10
DEFAULT_SCALE_SCORE: int = 5

# Constante unique partagée (moitié du minimum d'une tâche 1 pt) pour les micro-actions
# récompensées de façon identique : création d'une tâche ET revue coordinateur.
TASK_MICRO_ACTION_POINTS: float = MIN_SCALE_SCORE / 2.0

TASK_URGENCY_LEVELS: Tuple[str, ...] = (
    "Immédiate",
    "Rapide",
    "Normale",
    "Sans urgence",
)

TASK_DIFFICULTY_LEVELS: Tuple[str, ...] = (
    "Très facile",
    "Facile",
    "Moyenne",
    "Difficile",
    "Très difficile",
)

# Barème rétrocompatible libellé -> score 1..10 (pour anciennes tâches / entrées textuelles)
TASK_CHARGE_WEIGHTS: Dict[str, int] = {
    "Très facile": 1,
    "Facile": 3,
    "Moyenne": 5,
    "Difficile": 7,
    "Très difficile": 9,
    "Négligeable": 1,
    "Faible": 3,
    "Modérée": 5,
    "Élevée": 7,
    "Très élevée": 9,
}

TASK_URGENCY_SCORE_MAP: Dict[str, int] = {
    "Sans urgence": 2,
    "Normale": 5,
    "Rapide": 7,
    "Immédiate": 9,
}

CANCELLED_STAY_STATUSES = {
    "ANNULEE",
    "ANNULE",
    "REFUSEE",
    "REFUSE",
    "CANCELLED",
    "CANCELED",
    "REJECTED",
    "SUPPRIMEE",
    "SUPPRIME",
}


def _strip_accents_lower(value: Optional[str]) -> str:
    if not value:
        return ""
    return "".join(
        c for c in unicodedata.normalize("NFD", str(value).strip().lower())
        if unicodedata.category(c) != "Mn"
    )


_MEMBER_FIRST_TOKEN_ALIASES: Dict[str, str] = {
    "maman": "elisabeth",
    "elizabeth": "elisabeth",
    "elisabeth": "elisabeth",
    "papa": "frederic",
    "frederic": "frederic",
}


def canonicalize_member_token(value: Optional[str]) -> str:
    """Résout le prénom canonique sans accent (unifie Maman / Elizabeth / Élisabeth -> elisabeth, Papa -> frederic)."""
    clean = _strip_accents_lower(value)
    if not clean:
        return ""
    tokens = [t for t in re.split(r"[^a-z0-9]+", clean) if t]
    for tok in tokens:
        if tok in _MEMBER_FIRST_TOKEN_ALIASES:
            return _MEMBER_FIRST_TOKEN_ALIASES[tok]
    return tokens[0] if tokens else ""


def canonicalize_member_display(member: Any) -> Tuple[str, str]:
    """Retourne (prenom_canonique, nom_complet_canonique) en affichant toujours Élisabeth Jamet (jamais 'Maman' ni 'Les parents')."""
    if isinstance(member, dict):
        m_prenom = member.get("prenom") or ""
        m_name = member.get("name") or ""
    else:
        m_prenom = getattr(member, "prenom", None) or ""
        m_name = getattr(member, "name", None) or (str(member) if not hasattr(member, "prenom") else "")
    tok = canonicalize_member_token(f"{m_prenom} {m_name}")
    if tok == "elisabeth":
        return ("Élisabeth", "Élisabeth Jamet")
    if tok == "frederic":
        return ("Frédéric", "Frédéric Jamet")
    clean_p = str(m_prenom).strip() or (str(m_name).strip().split()[0] if str(m_name).strip() else "Associé")
    clean_n = str(m_name).strip() or f"{clean_p} Jamet"
    return (clean_p, clean_n)


def clamp_scale_score(raw: Any, default: int = DEFAULT_SCALE_SCORE) -> int:
    """Normalise un entier sur l'échelle canonique [1, 10]."""
    if raw is None or isinstance(raw, bool):
        return default
    try:
        val = int(round(float(str(raw).strip().replace(",", "."))))
        return max(MIN_SCALE_SCORE, min(MAX_SCALE_SCORE, val))
    except (ValueError, TypeError):
        return default


def urgency_score_to_label(score: int) -> str:
    s = clamp_scale_score(score)
    if s >= 9:
        return "Immédiate"
    if s >= 6:
        return "Rapide"
    if s >= 3:
        return "Normale"
    return "Sans urgence"


def difficulty_score_to_label(score: int) -> str:
    s = clamp_scale_score(score)
    if s <= 2:
        return "Très facile"
    if s <= 4:
        return "Facile"
    if s <= 6:
        return "Moyenne"
    if s <= 8:
        return "Difficile"
    return "Très difficile"


def normalize_urgency_score(raw_score: Any = None, fallback_priority: Optional[str] = None) -> int:
    """Résout le score d'urgence 1..10 depuis un entier ou un libellé historique."""
    if raw_score is not None and not isinstance(raw_score, bool):
        if isinstance(raw_score, (int, float)):
            return clamp_scale_score(raw_score)
        s_raw = str(raw_score).strip()
        if s_raw:
            try:
                return clamp_scale_score(float(s_raw.replace(",", ".")))
            except ValueError:
                lbl = normalize_urgency(s_raw)
                return TASK_URGENCY_SCORE_MAP.get(lbl, DEFAULT_SCALE_SCORE)
    if fallback_priority is not None:
        lbl = normalize_urgency(fallback_priority)
        return TASK_URGENCY_SCORE_MAP.get(lbl, DEFAULT_SCALE_SCORE)
    return DEFAULT_SCALE_SCORE


def normalize_difficulty_score(raw_score: Any = None, fallback_complexity: Optional[str] = None) -> int:
    """Résout le score de difficulté / points de base 1..10 depuis un entier ou un libellé historique."""
    if raw_score is not None and not isinstance(raw_score, bool):
        if isinstance(raw_score, (int, float)) and raw_score > 0:
            return clamp_scale_score(raw_score)
        s_raw = str(raw_score).strip()
        if s_raw:
            try:
                v = float(s_raw.replace(",", "."))
                if v > 0:
                    return clamp_scale_score(v)
            except ValueError:
                return TASK_CHARGE_WEIGHTS.get(normalize_difficulty(s_raw), DEFAULT_SCALE_SCORE)
    if fallback_complexity is not None:
        return TASK_CHARGE_WEIGHTS.get(normalize_difficulty(fallback_complexity), DEFAULT_SCALE_SCORE)
    return DEFAULT_SCALE_SCORE


def compute_urgency_escalation_step_days(urgency_score: int) -> int:
    """
    Cadence fluide d'escalade temporelle (+1 pt tous les N jours sans preneur au Magasin),
    dérivée directement du score d'urgence u ∈ [1, 10] (sans compteur de boudage n_pass) :
    - u <= 2 (Sans urgence) : 0 (pas d'escalade automatique)
    - u >= 3 : max(2, round(20 / u)) -> u=10: 2j, u=9: 2j, u=7..8: 3j, u=5: 4j, u=4: 5j, u=3: 7j.
    """
    u = clamp_scale_score(urgency_score)
    if u <= 2:
        return 0
    return max(2, int(round((MAX_SCALE_SCORE * 2.0) / float(u))))


def normalize_urgency(raw: Any) -> str:
    """
    Normalise l'axe URGENCE (« à quel point faut-il agir vite ? ») :
    accepte un score numérique 1..10 ou un libellé (Immédiate | Rapide | Normale | Sans urgence).
    """
    if raw is None:
        return "Normale"
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return urgency_score_to_label(int(round(raw)))
    s_raw = str(raw).strip()
    if not s_raw:
        return "Normale"
    try:
        return urgency_score_to_label(int(round(float(s_raw.replace(",", ".")))))
    except ValueError:
        pass
    clean = _strip_accents_lower(s_raw)
    if clean in ("immediate", "critique", "urgent", "urgente", "tres urgente", "immédiate"):
        return "Immédiate"
    if clean in ("rapide", "haute", "high", "elevee", "importante", "prioritaire"):
        return "Rapide"
    if clean in ("sans urgence", "planifie", "planifiee", "basse", "low", "faible", "aucune", "quand possible"):
        return "Sans urgence"
    return "Normale"


def normalize_difficulty(raw: Any) -> str:
    """
    Normalise l'axe DIFFICULTÉ (« à quel point la tâche est pesante ? ») :
    accepte un score numérique 1..10 ou un libellé (Très facile..Très difficile).
    """
    if raw is None:
        return "Moyenne"
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return difficulty_score_to_label(int(round(raw)))
    s_raw = str(raw).strip()
    if not s_raw:
        return "Moyenne"
    try:
        return difficulty_score_to_label(int(round(float(s_raw.replace(",", ".")))))
    except ValueError:
        pass
    clean = _strip_accents_lower(s_raw)
    if "tres facile" in clean or "neglig" in clean:
        return "Très facile"
    if "tres difficile" in clean or "tres elev" in clean:
        return "Très difficile"
    if "facile" in clean or "faible" in clean:
        return "Facile"
    if "difficile" in clean or "elev" in clean or "expertise" in clean:
        return "Difficile"
    if "moyen" in clean or "moder" in clean:
        return "Moyenne"
    return "Moyenne"


def get_task_charge_points(complexity: Any) -> int:
    """
    Retourne les points d'équité de base (1..10) d'une tâche selon sa Difficulté (entier 1..10 ou libellé).
    """
    return normalize_difficulty_score(complexity, fallback_complexity=str(complexity) if complexity is not None else None)


ACTIVE_STATUSES = {"EN_COURS", "A_FAIRE", "TODO"}
COMPLETED_STATUSES = {"DONE", "TERMINEE", "TERMINE", "VALIDE", "VALIDEE", "CLOS", "CLOTUREE", "COMPLETED", "ARCHIVEE", "ARCHIVE"}
UNAPPROVED_STATUSES = {"PROPOSED", "PROPOSEE", "REJECTED", "REJETEE", "BROUILLON", "DRAFT"}

# Cadence d'escalade temporelle du Magasin de tâches (+1 pt tous les N jours sans preneur)
MARKET_ESCALATION_STEP_DAYS: Dict[str, int] = {
    "Immédiate": 2,
    "Rapide": 4,
    "Normale": 7,
    "Sans urgence": 14,
}

# Associés éligibles par défaut pour une tâche collective (les 5 enfants uniquement ; parents Élisabeth & Frédéric facultatifs)
DEFAULT_COLLECTIVE_MEMBERS: Tuple[str, ...] = (
    "Henri Jamet",
    "Joséphine Jamet",
    "Hortense Jamet",
    "Marguerite Jamet",
    "Eugénie Jamet",
)


def parse_assigned_members_list(raw: Any) -> List[str]:
    if not raw:
        return []
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if x and str(x).strip()]
    if isinstance(raw, str):
        s = raw.strip()
        if not s or s == "[]":
            return []
        try:
            parsed = json.loads(s)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if x and str(x).strip()]
            if isinstance(parsed, str) and parsed.strip():
                return [parsed.strip()]
        except ValueError:
            return [s]
    return []


def parse_collective_completions(raw: Any) -> Dict[str, str]:
    if not raw:
        return {}
    if isinstance(raw, dict):
        return {str(k).strip(): str(v) for k, v in raw.items() if k and str(k).strip()}
    if isinstance(raw, str):
        s = raw.strip()
        if not s or s == "{}":
            return {}
        try:
            parsed = json.loads(s)
            if isinstance(parsed, dict):
                return {str(k).strip(): str(v) for k, v in parsed.items() if k and str(k).strip()}
        except ValueError:
            return {}
    return {}


def _to_naive_utc_dt(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo else value
    s = str(value).strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.replace(tzinfo=None) if dt.tzinfo else dt
    except ValueError:
        try:
            return datetime.strptime(s[:10], "%Y-%m-%d")
        except ValueError:
            return None


def _member_matches_key(member_label: str, key_label: str) -> bool:
    m_clean = _strip_accents_lower(member_label)
    k_clean = _strip_accents_lower(key_label)
    if not m_clean or not k_clean:
        return False
    if m_clean == k_clean:
        return True
    m_tok = canonicalize_member_token(m_clean)
    k_tok = canonicalize_member_token(k_clean)
    return len(m_tok) >= 3 and m_tok == k_tok


def compute_collective_progress(task: Any) -> Dict[str, Any]:
    """
    Calcule l'avancement individuel d'une tâche collective (ex. cartons Emmaüs).
    Chaque participant coche sa propre part sans clôturer la tâche tant que tous n'ont pas fini.
    """
    is_dict = isinstance(task, dict)
    is_collective = bool(task.get("is_collective") if is_dict else getattr(task, "is_collective", False))
    raw_members = task.get("assigned_members") if is_dict else getattr(task, "assigned_members", None)
    raw_completions = task.get("collective_completions") if is_dict else getattr(task, "collective_completions", None)

    completions_map = parse_collective_completions(raw_completions)
    if not is_collective:
        return {
            "is_collective": False,
            "done_count": 0,
            "total_count": 0,
            "percent": 0,
            "completed_members": [],
            "pending_members": [],
            "participants": [],
        }

    participants_list = parse_assigned_members_list(raw_members)
    if not participants_list:
        participants_list = list(DEFAULT_COLLECTIVE_MEMBERS)

    participants: List[Dict[str, Any]] = []
    completed_members: List[str] = []
    pending_members: List[str] = []

    for p_name in participants_list:
        matched_ts = None
        for k, ts in completions_map.items():
            if _member_matches_key(p_name, k):
                matched_ts = ts
                break
        is_done = matched_ts is not None
        participants.append({
            "name": p_name,
            "prenom": p_name.split()[0] if p_name else p_name,
            "done": is_done,
            "completed_at": matched_ts,
        })
        if is_done:
            completed_members.append(p_name)
        else:
            pending_members.append(p_name)

    total_count = len(participants)
    done_count = len(completed_members)
    percent = int(round((done_count / total_count) * 100)) if total_count > 0 else 0

    return {
        "is_collective": True,
        "done_count": done_count,
        "total_count": total_count,
        "percent": percent,
        "completed_members": completed_members,
        "pending_members": pending_members,
        "participants": participants,
    }


def compute_task_market_value(task: Any, now: Optional[datetime] = None) -> Dict[str, Any]:
    """
    Calcule la valeur dynamique d'une tâche dans le Magasin unifié (à distance ET sur place) :
    - base_points : barème de difficulté (1, 2, 3, 5, 8 pts).
    - Tant que la tâche est active, non collective et sans preneur (`is_in_market=True`),
      sa valeur grimpe automatiquement avec le temps d'attente (+1 pt tous les 2/4/7/14 jours
      selon l'urgence), plafonnée à +2x base_points (max 3x la base).
    - Dès qu'un associé clique « Je prends ! », la valeur est figée dans `locked_points`
      pour empêcher toute inflation artificielle en conservant une tâche sans la faire.
    """
    ref_now = (now.replace(tzinfo=None) if (now and now.tzinfo) else now) or datetime.utcnow()
    is_dict = isinstance(task, dict)

    raw_complexity = (task.get("complexity") or task.get("difficulty")) if is_dict else getattr(task, "complexity", "Moyenne")
    raw_charge = (task.get("difficulty_score") if task.get("difficulty_score") is not None else task.get("charge_points")) if is_dict else getattr(task, "charge_points", None)
    base_points = normalize_difficulty_score(raw_charge, fallback_complexity=raw_complexity)

    raw_status = task.get("status") if is_dict else getattr(task, "status", "")
    st_norm = normalize_status(raw_status)
    raw_urgency_score = task.get("urgency_score") if is_dict else getattr(task, "urgency_score", None)
    raw_urgency = (task.get("urgency") or task.get("priority")) if is_dict else getattr(task, "priority", "Normale")
    urgency_score = normalize_urgency_score(raw_urgency_score, fallback_priority=raw_urgency)
    step_days = compute_urgency_escalation_step_days(urgency_score)
    max_bonus = min(base_points * 2, MAX_SCALE_SCORE)

    is_collective = bool(task.get("is_collective") if is_dict else getattr(task, "is_collective", False))
    assignee_id = task.get("assignee_id") if is_dict else getattr(task, "assignee_id", None)
    assigned_list = parse_assigned_members_list(
        task.get("assigned_members") if is_dict else getattr(task, "assigned_members", None)
    )
    has_assignee = bool(assignee_id is not None or len(assigned_list) > 0)

    is_in_market = bool(st_norm in ACTIVE_STATUSES and not is_collective and not has_assignee)

    raw_locked = task.get("locked_points") if is_dict else getattr(task, "locked_points", None)
    locked_val = None
    if raw_locked is not None:
        try:
            lv = round(float(raw_locked), 2)
            if lv > 0:
                locked_val = lv
        except (ValueError, TypeError):
            locked_val = None

    raw_pub = task.get("published_at") if is_dict else getattr(task, "published_at", None)
    raw_created = task.get("created_at") if is_dict else getattr(task, "created_at", None)
    pub_dt = _to_naive_utc_dt(raw_pub) or _to_naive_utc_dt(raw_created)

    if is_in_market:
        if pub_dt is not None:
            days_waiting = max(0, (ref_now - pub_dt).days)
        else:
            days_waiting = 0
        if step_days > 0:
            bonus_points = min(max_bonus, days_waiting // step_days)
            next_increase_in_days = (step_days - (days_waiting % step_days)) if bonus_points < max_bonus else None
        else:
            bonus_points = 0
            next_increase_in_days = None
        effective_points = base_points + bonus_points
    elif locked_val is not None:
        effective_points = round(max(float(base_points), locked_val), 2)
        bonus_points = round(max(0.0, effective_points - float(base_points)), 2)
        days_waiting = 0
        next_increase_in_days = None
    else:
        effective_points = base_points
        bonus_points = 0
        days_waiting = 0
        next_increase_in_days = None

    return {
        "difficulty_score": base_points,
        "urgency_score": urgency_score,
        "base_points": base_points,
        "bonus_points": bonus_points,
        "effective_points": effective_points,
        "locked_points": locked_val,
        "days_waiting": days_waiting,
        "step_days": step_days,
        "max_bonus": max_bonus,
        "next_increase_in_days": next_increase_in_days,
        "is_in_market": is_in_market,
    }


def normalize_status(st: Optional[str]) -> str:
    if not st:
        return ""
    clean = unicodedata.normalize("NFD", str(st).strip().upper())
    clean = "".join(c for c in clean if unicodedata.category(c) != "Mn")
    clean = clean.replace(" ", "_").replace("-", "_")
    return clean


def is_parent_member(member: Any) -> bool:
    """
    Identifie les deux parents (Frédéric Jamet & Élisabeth Jamet / Maman).
    Leur participation aux tâches est purement facultative : ils peuvent toujours prendre
    des tâches manuellement s'ils le souhaitent, sans aucune obligation, classement ni relance e-mail.
    """
    m_name = (getattr(member, "name", None) or (member.get("name") if isinstance(member, dict) else "") or str(member)).lower()
    m_prenom = (getattr(member, "prenom", None) or (member.get("prenom") if isinstance(member, dict) else "")).lower()
    m_email = (getattr(member, "email", None) or (member.get("email") if isinstance(member, dict) else "") or "").strip().lower()
    if canonicalize_member_token(f"{m_prenom} {m_name}") in ("frederic", "elisabeth"):
        return True
    if m_email in ("frdjamet@gmail.com", "frederic_jamet@orange.fr", "elizabeth_jamet@yahoo.fr", "elisabeth.jamet@yahoo.fr"):
        return True
    monthly = getattr(member, "monthly_contribution", 0.0) or (member.get("monthly_contribution", 0.0) if isinstance(member, dict) else 0.0)
    try:
        if float(monthly) >= 500.0:
            return True
    except (ValueError, TypeError):
        pass
    return False


def is_exempt_member(member: Any) -> bool:
    """
    Détermine si un associé est en participation facultative (hors classement, hors suggestions automatiques
    et hors e-mails de relance) :
    1. Respecte en priorité le réglage explicite `include_in_leaderboard` par associé (False => facultatif/exclu, True => inclus).
    2. Repli canonique si le champ est absent : les deux parents (Frédéric & Élisabeth / Maman) sont purement
       facultatifs par défaut ; seuls les 5 enfants participent au classement et aux relances.
    """
    explicit_flag = (
        member.get("include_in_leaderboard")
        if isinstance(member, dict)
        else getattr(member, "include_in_leaderboard", None)
    )
    if explicit_flag is False:
        return True
    if explicit_flag is True:
        return False

    return is_parent_member(member)


TASK_DOMAIN_LABELS: Tuple[str, ...] = (
    "Artisan & Devis",
    "Bricolage",
    "Administratif",
    "Factures & Banque",
    "Domotique",
    "Jardin & Extérieurs",
    "Piscine",
    "Rangement & Tri",
    "Saisonnier",
)

_FR_STOPWORDS = {
    "les", "des", "une", "pour", "avec", "dans", "sur", "par", "pas", "plus",
    "tout", "tous", "toute", "toutes", "cette", "cet", "ces", "son", "ses",
    "leur", "leurs", "notre", "nos", "votre", "vos", "aux", "est", "sont",
    "etre", "avoir", "faire", "fait", "faut", "peut", "mais", "donc", "aussi",
    "bien", "tres", "comme", "chez", "sous", "entre", "vers", "sans", "apres",
    "avant", "pendant", "depuis", "alors", "ainsi", "quand", "quel", "quelle",
    "tache", "taches", "sci", "hellenvilliers", "domaine", "maison", "famille",
}


def parse_task_labels(raw: Any) -> List[str]:
    """Parse et déduplique les labels de domaine/compétences d'une tâche."""
    if not raw:
        return []
    items: List[str] = []
    if isinstance(raw, list):
        items = [str(x).strip() for x in raw if x and str(x).strip()]
    elif isinstance(raw, str):
        s = raw.strip()
        if not s or s == "[]":
            return []
        try:
            parsed = json.loads(s)
            if isinstance(parsed, list):
                items = [str(x).strip() for x in parsed if x and str(x).strip()]
            elif isinstance(parsed, str) and parsed.strip():
                items = [p.strip() for p in parsed.split(",") if p.strip()]
        except ValueError:
            items = [p.strip() for p in s.split(",") if p.strip()]
    seen = set()
    result: List[str] = []
    for lbl in items:
        key = _strip_accents_lower(lbl)
        if key and key not in seen:
            seen.add(key)
            result.append(lbl[:60])
    return result


def parse_task_contributors(task: Any) -> List[str]:
    """
    Retourne la liste canonique dédupliquée des contributeurs d'une tâche individuelle :
    - Priorité au champ `contributors` (renseigné lors de la co-validation) s'il est non vide ;
    - Repli sur `assigned_members`, puis sur `assignee` / `assignee_id`.
    """
    is_dict = isinstance(task, dict)
    raw_contrib = task.get("contributors") if is_dict else getattr(task, "contributors", None)
    parsed = parse_assigned_members_list(raw_contrib)
    if not parsed:
        raw_assigned = task.get("assigned_members") if is_dict else getattr(task, "assigned_members", None)
        parsed = parse_assigned_members_list(raw_assigned)
    if not parsed:
        single_assignee = task.get("assignee") if is_dict else getattr(task, "assignee", None)
        if single_assignee:
            _, full_n = canonicalize_member_display(single_assignee)
            if full_n:
                parsed = [full_n]
    seen_tokens = set()
    canonical_list: List[str] = []
    for name in parsed:
        tok = canonicalize_member_token(name)
        dedup_key = tok or _strip_accents_lower(name)
        if not dedup_key or dedup_key in seen_tokens:
            continue
        seen_tokens.add(dedup_key)
        _, disp_full = canonicalize_member_display(name)
        canonical_list.append(disp_full)
    return canonical_list


def compute_task_member_points_share(task: Any) -> Dict[str, Any]:
    """
    Calcule la répartition uniforme des points (autorisant les nombres à virgule arrondis à 2 décimales) :
    - Tâche collective : chaque associé ayant validé sa part reçoit le barème fixe `base_points` (zéro prime de boudage).
    - Tâche individuelle : `effective_points` divisés uniformément entre tous les contributeurs
      (ex. 10 pts à 3 personnes -> 3.33 pts chacun).
    """
    market = compute_task_market_value(task)
    is_dict = isinstance(task, dict)
    is_coll = bool(task.get("is_collective") if is_dict else getattr(task, "is_collective", False))

    if is_coll:
        coll = compute_collective_progress(task)
        base_pts = round(float(market["base_points"]), 2)
        shares = {m_name: base_pts for m_name in coll["completed_members"]}
        return {
            "is_collective": True,
            "total_points": base_pts,
            "participant_count": len(coll["completed_members"]),
            "participants": list(coll["completed_members"]),
            "per_member_share": base_pts,
            "shares": shares,
        }

    participants = parse_task_contributors(task)
    total_pts = round(float(market["effective_points"]), 2)
    count = len(participants)
    if count <= 0:
        return {
            "is_collective": False,
            "total_points": total_pts,
            "participant_count": 0,
            "participants": [],
            "per_member_share": total_pts,
            "shares": {},
        }
    per_share = round(total_pts / float(count), 2)
    shares = {p: per_share for p in participants}
    return {
        "is_collective": False,
        "total_points": total_pts,
        "participant_count": count,
        "participants": participants,
        "per_member_share": per_share,
        "shares": shares,
    }


def is_member_contributor_to_task(member: Any, task: Any) -> bool:
    """Vérifie si un membre fait partie des contributeurs effectifs (co-validation) ou titulaires d'une tâche."""
    is_dict = isinstance(task, dict)
    raw_contrib = task.get("contributors") if is_dict else getattr(task, "contributors", None)
    contrib_list = parse_assigned_members_list(raw_contrib)
    if contrib_list:
        m_prenom, m_name = canonicalize_member_display(member)
        for c in contrib_list:
            if _member_matches_key(m_name, c) or _member_matches_key(m_prenom, c):
                return True
        return False
    return is_member_assigned_to_task(member, task)


_SEMANTIC_TOPIC_CLUSTERS: Dict[str, Tuple[str, ...]] = {
    "topic_chauffage": ("chaudiere", "chauffage", "fioul", "fuel", "bruleur", "viessmann", "vitoladens", "bompais", "josse", "cuve", "radiateur", "vitoconnect", "ramonage", "thermostat"),
    "topic_piscine": ("piscine", "klereo", "filtration", "chlore", "bassin", "declercq", "pompe", "chaleur", "hivernage", "bidon", "redox"),
    "topic_bricolage": ("porte", "fenetre", "volet", "serrure", "bricolage", "menuiserie", "riffet", "chad", "reparation", "reparer", "casse", "cassee", "desaxe", "desaxee", "charpente", "poutre", "toiture", "peinture", "artisan", "devis"),
    "topic_jardin": ("jardin", "jardinier", "jardinage", "haie", "tonte", "tondre", "elagage", "perrot", "paysage", "arbre", "pelouse", "taille", "parc", "exterieur"),
    "topic_electricite": ("electricite", "electrique", "enedis", "linky", "tempo", "compteur", "disjoncteur", "electricien", "meance", "tableau", "wifi", "fibre", "bbox", "reseau"),
    "topic_eau": ("sepase", "assainissement", "fosse", "septique", "vidange", "conchoise", "plomberie", "fuite", "robinet", "gouttiere"),
    "topic_admin": ("assurance", "maif", "banque", "swan", "indy", "impot", "fonciere", "facture", "contrat", "notaire", "statut", "fiscal", "cotisation", "tresorerie", "comptable", "mairie"),
    "topic_rangement": ("rangement", "ranger", "carton", "cartons", "emmaus", "placard", "placards", "linge", "drap", "draps", "vaisselle", "menage", "nettoyage", "cuisine", "bibliotheque", "palier"),
}

_SEMANTIC_WORD_TO_TOPICS: Dict[str, List[str]] = {}
for _topic_key, _words in _SEMANTIC_TOPIC_CLUSTERS.items():
    for _w in _words:
        _SEMANTIC_WORD_TO_TOPICS.setdefault(_w, []).append(_topic_key)


def _extract_semantic_keywords(text_val: Optional[str]) -> set:
    clean = _strip_accents_lower(text_val)
    if not clean:
        return set()
    tokens = re.findall(r"[a-z]{3,}", clean)
    result = set()
    for tok in tokens:
        if tok in ("edf", "pac", "cpl"):
            if tok == "edf":
                result.add("topic_electricite")
            elif tok == "pac":
                result.add("topic_piscine")
            elif tok == "cpl":
                result.add("topic_electricite")
            continue
        if len(tok) < 4 or tok in _FR_STOPWORDS:
            continue
        for topic_tag in _SEMANTIC_WORD_TO_TOPICS.get(tok, ()):
            result.add(topic_tag)
        # Léger stemming français (pluriels / suffixes courants)
        stem = tok
        for suf in ("ements", "ement", "ations", "ation", "iques", "ique", "eurs", "euse", "ages", "age", "ees", "ies", "es", "s"):
            if len(stem) > len(suf) + 3 and stem.endswith(suf):
                stem = stem[:-len(suf)]
                break
        result.add(stem)
        for topic_tag in _SEMANTIC_WORD_TO_TOPICS.get(stem, ()):
            result.add(topic_tag)
    return result


def compute_task_similarity_suggestions(
    task: Any,
    members: List[Any],
    all_tasks: Optional[List[Any]] = None,
    max_suggestions: int = 2,
) -> List[Dict[str, Any]]:
    """
    Suggère discrètement 1 à 2 associés pertinents à partir des tâches similaires déjà attribuées/accomplies
    (chevauchement de labels de domaine + sujet + similarité lexicale FR titre/description).
    Ne restreint jamais la prise libre : renvoie [] s'il n'existe aucun signal historique réel.
    """
    if not members or not all_tasks:
        return []
    is_dict = isinstance(task, dict)
    t_id = task.get("id") if is_dict else getattr(task, "id", None)
    t_labels = {_strip_accents_lower(l) for l in parse_task_labels(task.get("labels") if is_dict else getattr(task, "labels", None))}
    t_subject = _strip_accents_lower(task.get("subject") if is_dict else getattr(task, "subject", None))
    t_cat = _strip_accents_lower(task.get("category") if is_dict else getattr(task, "category", None))
    t_title = (task.get("title") if is_dict else getattr(task, "title", "")) or ""
    t_desc = (task.get("description") if is_dict else getattr(task, "description", "")) or ""
    t_keywords = _extract_semantic_keywords(f"{t_title} {t_desc}")

    generic_subjects = {"", "sci", "general", "autre", "sci & administratif"}
    meaningful_subjects = {s for s in (t_subject, t_cat) if s and s not in generic_subjects}
    if not t_labels and not meaningful_subjects and not t_keywords:
        return []

    eligible = [m for m in members if not is_exempt_member(m)]
    if not eligible:
        return []

    member_scores: Dict[str, Dict[str, Any]] = {}
    for m in eligible:
        m_prenom, m_name = canonicalize_member_display(m)
        member_scores[m_name] = {
            "name": m_name,
            "prenom": m_prenom,
            "score": 0.0,
            "similar_count": 0,
            "matching_labels": set(),
            "matching_keywords": set(),
        }

    for hist in all_tasks:
        h_id = hist.get("id") if isinstance(hist, dict) else getattr(hist, "id", None)
        if t_id is not None and h_id == t_id:
            continue
        h_status = normalize_status(hist.get("status") if isinstance(hist, dict) else getattr(hist, "status", ""))
        if h_status in UNAPPROVED_STATUSES:
            continue
        is_completed_hist = h_status in COMPLETED_STATUSES
        status_weight = 1.25 if is_completed_hist else 0.85

        h_labels_raw = parse_task_labels(hist.get("labels") if isinstance(hist, dict) else getattr(hist, "labels", None))
        h_labels_norm = {_strip_accents_lower(l): l for l in h_labels_raw}
        h_sub = _strip_accents_lower(hist.get("subject") if isinstance(hist, dict) else getattr(hist, "subject", None))
        h_cat = _strip_accents_lower(hist.get("category") if isinstance(hist, dict) else getattr(hist, "category", None))
        h_title = (hist.get("title") if isinstance(hist, dict) else getattr(hist, "title", "")) or ""
        h_desc = (hist.get("description") if isinstance(hist, dict) else getattr(hist, "description", "")) or ""
        h_keywords = _extract_semantic_keywords(f"{h_title} {h_desc}")

        shared_labels = t_labels.intersection(h_labels_norm.keys())
        shared_sub = bool(meaningful_subjects and ({h_sub, h_cat}.intersection(meaningful_subjects)))
        shared_kw = t_keywords.intersection(h_keywords)

        sim = (len(shared_labels) * 3.0) + (1.8 if shared_sub else 0.0) + min(len(shared_kw), 4) * 0.9
        if sim < 1.8:
            continue

        for m in eligible:
            if not is_member_contributor_to_task(m, hist):
                continue
            _, m_name = canonicalize_member_display(m)
            entry = member_scores[m_name]
            entry["score"] += sim * status_weight
            entry["similar_count"] += 1
            for lk in shared_labels:
                entry["matching_labels"].add(h_labels_norm[lk])
            for kw in list(shared_kw)[:3]:
                entry["matching_keywords"].add(kw)

    ranked = [v for v in member_scores.values() if v["score"] >= 2.0 and v["similar_count"] >= 1]
    ranked.sort(key=lambda x: (-x["score"], -x["similar_count"], x["prenom"]))

    suggestions: List[Dict[str, Any]] = []
    for item in ranked[:max_suggestions]:
        lbls = sorted(item["matching_labels"])
        if lbls:
            reason = f"{item['similar_count']} tâche{'s' if item['similar_count'] > 1 else ''} similaire{'s' if item['similar_count'] > 1 else ''} ({', '.join(lbls[:2])})"
        else:
            reason = f"{item['similar_count']} tâche{'s' if item['similar_count'] > 1 else ''} similaire{'s' if item['similar_count'] > 1 else ''} déjà gérée{'s' if item['similar_count'] > 1 else ''}"
        suggestions.append({
            "name": item["name"],
            "prenom": item["prenom"],
            "score": round(item["score"], 2),
            "similar_count": item["similar_count"],
            "matching_labels": lbls,
            "reason": reason,
        })
    return suggestions


def is_member_assigned_to_task(member: Any, task: Any) -> bool:
    m_id = getattr(member, "id", None) or (member.get("id") if isinstance(member, dict) else None)
    t_assignee_id = getattr(task, "assignee_id", None) if not isinstance(task, dict) else task.get("assignee_id")
    if m_id is not None and t_assignee_id is not None and m_id == t_assignee_id:
        return True

    m_prenom, m_name = canonicalize_member_display(member)
    assigned = getattr(task, "assigned_members", None) if not isinstance(task, dict) else task.get("assigned_members")
    if isinstance(assigned, str):
        try:
            assigned = json.loads(assigned)
        except Exception:
            assigned = [assigned]
    elif not isinstance(assigned, list):
        assigned = [getattr(task, "assignee", None)] if getattr(task, "assignee", None) else []

    clean_prenom = _strip_accents_lower(m_prenom)
    clean_name = _strip_accents_lower(m_name)

    for a in (assigned or []):
        if not a:
            continue
        a_str = str(a).strip()
        if _member_matches_key(m_name, a_str) or _member_matches_key(m_prenom, a_str):
            return True
        a_clean = _strip_accents_lower(a_str)
        if clean_name and (clean_name in a_clean or a_clean in clean_name):
            return True
        if clean_prenom and (clean_prenom in a_clean or a_clean in clean_prenom):
            return True

    return False


def is_member_creator_of_task(member: Any, task: Any) -> bool:
    creator = getattr(task, "created_by", None) if not isinstance(task, dict) else task.get("created_by")
    if not creator:
        return False
    c_str = str(creator).strip()
    m_prenom, m_name = canonicalize_member_display(member)
    if _member_matches_key(m_name, c_str) or _member_matches_key(m_prenom, c_str):
        return True
    c_clean = _strip_accents_lower(c_str)
    clean_prenom = _strip_accents_lower(m_prenom)
    clean_name = _strip_accents_lower(m_name)
    if clean_name and (clean_name in c_clean or c_clean in clean_name):
        return True
    if clean_prenom and (clean_prenom in c_clean or c_clean in clean_prenom):
        return True
    return False


def is_member_reviewer_of_task(member: Any, task: Any) -> bool:
    reviewer = getattr(task, "reviewed_by", None) if not isinstance(task, dict) else task.get("reviewed_by")
    if not reviewer:
        return False
    r_str = str(reviewer).strip()
    m_prenom, m_name = canonicalize_member_display(member)
    if _member_matches_key(m_name, r_str) or _member_matches_key(m_prenom, r_str):
        return True
    r_clean = _strip_accents_lower(r_str)
    clean_prenom = _strip_accents_lower(m_prenom)
    clean_name = _strip_accents_lower(m_name)
    if clean_name and (clean_name in r_clean or r_clean in clean_name):
        return True
    if clean_prenom and (clean_prenom in r_clean or r_clean in clean_prenom):
        return True
    return False


def calculate_workload_distribution(
    reservations: List[Any],
    total_charge_points: float = 100.0,
    tasks: Optional[List[Any]] = None
) -> Dict[str, Any]:
    """
    Henri's Proportional Usage Workload Model:
    - User occupation score: O_u = sum(days * rooms_count)
    - If cohabitation_type == 'exclusive' or accepts_extra_family == False: rooms_count = 7 (100% capacity penalty).
    - Target Charge Points: C_u^target = (O_u / sum(O_v)) * Total Charge Points.
    - Points de charge réalisés ou assignés basés sur la Charge de la tâche (1, 2, 3, 5, 8 pts).
    
    Accepts SQLAlchemy Reservation objects or dictionary representations.
    """
    user_scores: Dict[str, float] = {}
    user_days: Dict[str, int] = {}

    for res in reservations:
        # Support both SQLAlchemy model instances and dicts
        if isinstance(res, dict):
            user_name = res.get("user_name", "Anonyme")
            notes_raw = res.get("notes", "") or ""
            start_date = res.get("start_date", "")
            end_date = res.get("end_date", "")
            accepts_extra = res.get("accepts_extra_family", True)
            cohab_type = res.get("cohabitation_type")
            rc = res.get("rooms_count", 1)
            cu = res.get("chambers_used", 1)
        else:
            user_name = getattr(res, "user_name", "Anonyme")
            notes_raw = getattr(res, "notes", "") or ""
            start_date = getattr(res, "start_date", "")
            end_date = getattr(res, "end_date", "")
            accepts_extra = getattr(res, "accepts_extra_family", True)
            cohab_type = getattr(res, "cohabitation_type", None)
            rc = getattr(res, "rooms_count", 1)
            cu = getattr(res, "chambers_used", 1)

        days = calculate_reservation_days(start_date, end_date)
        rooms = calculate_effective_rooms(accepts_extra, rc, cu, cohab_type)
        score = float(days * rooms)

        # Répartir équitablement le coût du séjour (jours × chambres) entre tous les associés mentionnés
        involved_names: List[str] = []
        m_match = re.search(r"\[Membres\s*:\s*([^\]]+)\]", str(notes_raw), flags=re.IGNORECASE)
        if m_match:
            for part in m_match.group(1).split(","):
                cleaned_p = part.strip()
                if cleaned_p:
                    _, canon_p = canonicalize_member_display(cleaned_p)
                    if canon_p not in involved_names:
                        involved_names.append(canon_p)
        if user_name:
            _, canon_u = canonicalize_member_display(user_name)
            if canon_u not in involved_names:
                involved_names.insert(0, canon_u)
        if not involved_names:
            involved_names = [user_name or "Anonyme"]

        split_score = score / float(len(involved_names))
        for participant_name in involved_names:
            user_scores[participant_name] = user_scores.get(participant_name, 0.0) + split_score
            user_days[participant_name] = user_days.get(participant_name, 0) + days

    total_o = sum(user_scores.values())

    # Points de charge réalisés par membre (si les tâches sont fournies) — partage uniforme décimal
    user_performed_charge: Dict[str, float] = {}
    if tasks:
        for t in tasks:
            st_raw = getattr(t, "status", None) if not isinstance(t, dict) else t.get("status")
            st_norm = normalize_status(st_raw)
            is_coll = bool(t.get("is_collective") if isinstance(t, dict) else getattr(t, "is_collective", False))
            share_info = compute_task_member_points_share(t)

            if is_coll:
                for member_done, m_pts in share_info["shares"].items():
                    user_performed_charge[member_done] = round(user_performed_charge.get(member_done, 0.0) + float(m_pts), 2)
            else:
                # Tâches terminées ou validées : partage uniforme décimal entre contributeurs
                if st_norm in COMPLETED_STATUSES or not st_norm:
                    for contrib_name, m_pts in share_info["shares"].items():
                        user_performed_charge[contrib_name] = round(user_performed_charge.get(contrib_name, 0.0) + float(m_pts), 2)

            # Bonus micro-action identique (+TASK_MICRO_ACTION_POINTS) pour création ET pour revue coordinateur
            if st_norm not in UNAPPROVED_STATUSES:
                creator = getattr(t, "created_by", None) if not isinstance(t, dict) else t.get("created_by")
                if creator:
                    _, c_str = canonicalize_member_display(str(creator).strip())
                    user_performed_charge[c_str] = round(user_performed_charge.get(c_str, 0.0) + TASK_MICRO_ACTION_POINTS, 2)
                reviewer = getattr(t, "reviewed_by", None) if not isinstance(t, dict) else t.get("reviewed_by")
                if reviewer:
                    _, r_str = canonicalize_member_display(str(reviewer).strip())
                    user_performed_charge[r_str] = round(user_performed_charge.get(r_str, 0.0) + TASK_MICRO_ACTION_POINTS, 2)

    user_stats = []
    for user_name, o_u in user_scores.items():
        charge_pct = (o_u / total_o * 100.0) if total_o > 0 else 0.0
        target_charge = (o_u / total_o * total_charge_points) if total_o > 0 else 0.0
        perf_charge = user_performed_charge.get(user_name, 0.0)

        user_stats.append({
            "user_name": user_name,
            "total_days": user_days.get(user_name, 0),
            "occupation_score": round(o_u, 2),
            "target_charge_points": round(target_charge, 2),
            "charge_percentage": round(charge_pct, 2),
            "performed_charge_points": round(perf_charge, 2)
        })

    return {
        "total_charge_points": total_charge_points,
        "total_occupation_score": round(total_o, 2),
        "user_stats": user_stats
    }


def _to_date_only(value: Any) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    if not s:
        return None
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _reservation_involves_member(res: Any, member: Any) -> bool:
    """
    Vérifie si un associé est le titulaire ou un co-participant familial d'une réservation
    (user_name ou section participants dans notes, en ignorant le bloc [Domotique: ...]).
    Gère l'équivalence Maman / Elizabeth / Élisabeth.
    """
    m_prenom, m_name = canonicalize_member_display(member)
    m_tok = canonicalize_member_token(m_prenom or m_name)
    clean_name = _strip_accents_lower(m_name)
    clean_prenom = _strip_accents_lower(m_prenom)
    if not clean_prenom and clean_name:
        clean_prenom = clean_name.split()[0]

    aliases = {clean_prenom}
    if m_tok == "elisabeth":
        aliases.update({"elisabeth", "elizabeth", "maman"})
    elif m_tok == "frederic":
        aliases.update({"frederic", "papa"})
    aliases = {a for a in aliases if a and len(a) >= 3}

    u_name = res.get("user_name", "") if isinstance(res, dict) else getattr(res, "user_name", "")
    clean_u = _strip_accents_lower(u_name)
    if clean_name and clean_name in clean_u:
        return True
    for al in aliases:
        if re.search(rf"\b{re.escape(al)}\b", clean_u):
            return True

    notes = res.get("notes", "") if isinstance(res, dict) else getattr(res, "notes", "")
    if notes:
        # Retirer les blocs techniques [Domotique: ...] avant de chercher les prénoms de co-participants
        notes_without_dom = re.sub(r"\[Domotique:[^\]]*\]", " ", str(notes), flags=re.IGNORECASE)
        clean_notes = _strip_accents_lower(notes_without_dom)
        # Ne matcher que si la note mentionne des participants / membres / famille ou le nom complet
        has_participant_hint = any(
            k in clean_notes for k in ("participant", "membre", "famille", "avec ", "cohab")
        )
        if clean_name and clean_name in clean_notes:
            return True
        if has_participant_hint:
            for al in aliases:
                if re.search(rf"\b{re.escape(al)}\b", clean_notes):
                    return True
    return False


def extract_upcoming_member_stays(
    members: List[Any],
    reservations: List[Any],
    today: Optional[date] = None
) -> Dict[str, Dict[str, Any]]:
    """
    Pour chaque associé non exempté, retourne son séjour confirmé actif ou le plus proche à venir.
    """
    ref_day = _to_date_only(today) or datetime.utcnow().date()
    eligible_members = [m for m in (members or []) if not is_exempt_member(m)]
    best_by_member: Dict[str, Dict[str, Any]] = {}

    for res in (reservations or []):
        st_raw = res.get("status", "") if isinstance(res, dict) else getattr(res, "status", "")
        if normalize_status(st_raw) in CANCELLED_STAY_STATUSES:
            continue

        start_d = _to_date_only(res.get("start_date") if isinstance(res, dict) else getattr(res, "start_date", None))
        end_d = _to_date_only(res.get("end_date") if isinstance(res, dict) else getattr(res, "end_date", None))
        if not start_d or not end_d:
            continue
        if end_d < ref_day:
            continue

        is_now = start_d <= ref_day <= end_d
        days_until = 0 if is_now else (start_d - ref_day).days
        res_id = res.get("id") if isinstance(res, dict) else getattr(res, "id", None)
        prop_name = res.get("property_name") if isinstance(res, dict) else getattr(res, "property_name", None)
        label = (
            f"Sur place jusqu'au {end_d.strftime('%d/%m')}"
            if is_now
            else f"Vient le {start_d.strftime('%d/%m')} (J-{days_until})"
        )

        for m in eligible_members:
            if not _reservation_involves_member(res, m):
                continue
            _, m_name = canonicalize_member_display(m)
            prev = best_by_member.get(m_name)
            if prev is None or (days_until, start_d.isoformat()) < (prev["days_until_stay"], prev["start_date"]):
                best_by_member[m_name] = {
                    "reservation_id": res_id,
                    "start_date": start_d.isoformat(),
                    "end_date": end_d.isoformat(),
                    "days_until_stay": days_until,
                    "is_on_site_now": is_now,
                    "property_name": prop_name or "Domaine",
                    "label": label,
                }

    return best_by_member


def compute_member_subject_expertise(
    members: List[Any],
    tasks: Optional[List[Any]],
    subject: Optional[str] = None,
    category: Optional[str] = None,
) -> Dict[str, int]:
    """
    Calcule l'expertise thématique réelle de chaque associé : nombre de tâches
    terminées dans le même sujet/domaine (100 % issu de l'historique BDD).
    """
    target_tokens = {
        tok for tok in (_strip_accents_lower(subject), _strip_accents_lower(category))
        if tok and tok not in ("general", "général", "autre", "sci")
    }
    counts: Dict[str, int] = {}
    for m in (members or []):
        _, m_name = canonicalize_member_display(m)
        counts[m_name] = 0

    if not target_tokens or not tasks:
        return counts

    for t in tasks:
        st_raw = getattr(t, "status", None) if not isinstance(t, dict) else t.get("status")
        if normalize_status(st_raw) not in COMPLETED_STATUSES:
            continue
        t_sub = _strip_accents_lower(getattr(t, "subject", None) if not isinstance(t, dict) else t.get("subject"))
        t_cat = _strip_accents_lower(getattr(t, "category", None) if not isinstance(t, dict) else t.get("category"))
        matched_domain = any(
            (tok and ((t_sub and (tok in t_sub or t_sub in tok)) or (t_cat and (tok in t_cat or t_cat in tok))))
            for tok in target_tokens
        )
        if not matched_domain:
            continue
        for m in (members or []):
            if is_exempt_member(m):
                continue
            if is_member_assigned_to_task(m, t):
                _, m_name = canonicalize_member_display(m)
                counts[m_name] = counts.get(m_name, 0) + 1

    return counts


def compute_anticipation_horizon_days(
    urgency: Optional[str] = None,
    deadline: Optional[str] = None,
    created_at: Optional[Any] = None,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """
    Calcule le « système d'avance » (horizon H en jours avant une venue confirmée)
    STRICTEMENT à partir de l'Urgence et de la date d'échéance (jamais de la Difficulté) :
    - Immédiate (ou échéance dépassée / <= 14 j) -> horizon None (∞ : prochaine venue)
    - Rapide (ou échéance <= 30 j)               -> 30 j (ou ∞ si attend depuis > 14 j)
    - Normale                                    -> 14 j (ou échéance <= 21 j)
    - Sans urgence                               -> 0 j (vivier volontaire pur jusqu'à échéance <= 21 j)
    """
    ref_day = _to_date_only(today) or datetime.utcnow().date()
    base_urgency = normalize_urgency(urgency)
    effective_urgency = base_urgency

    deadline_d = _to_date_only(deadline)
    days_to_deadline = (deadline_d - ref_day).days if deadline_d is not None else None

    if days_to_deadline is not None:
        if days_to_deadline <= 14:
            effective_urgency = "Immédiate"
        elif days_to_deadline <= 30 and effective_urgency in ("Normale", "Sans urgence"):
            effective_urgency = "Rapide"
        elif days_to_deadline <= 21 and effective_urgency == "Sans urgence":
            effective_urgency = "Normale"

    created_d = _to_date_only(created_at)
    age_days = max(0, (ref_day - created_d).days) if created_d is not None else 0

    horizon_days: Optional[int]
    is_voluntary_pool_only = False
    if effective_urgency == "Immédiate":
        horizon_days = None  # Infini : dès la toute prochaine venue confirmée
        reason = "Urgence immédiate : à attribuer dès la prochaine venue confirmée."
    elif effective_urgency == "Rapide":
        if age_days > 14:
            horizon_days = None
            reason = f"Urgence rapide en attente depuis {age_days} j : élargie à la prochaine venue confirmée."
        else:
            horizon_days = 30
            reason = "Urgence rapide : attribution automatique si une venue confirmée a lieu dans les 30 prochains jours."
    elif effective_urgency == "Normale":
        horizon_days = 14
        reason = "Urgence normale : attribution automatique si une venue confirmée a lieu sous 14 jours, sinon vivier sur place."
    else:
        horizon_days = 0
        is_voluntary_pool_only = True
        reason = "Sans urgence : laissée au vivier volontaire sur place (/sejour) sans assignation forcée."

    return {
        "base_urgency": base_urgency,
        "effective_urgency": effective_urgency,
        "horizon_days": horizon_days,
        "is_voluntary_pool_only": is_voluntary_pool_only,
        "days_to_deadline": days_to_deadline,
        "age_days": age_days,
        "reason": reason,
    }


def get_task_recommendations(
    members: List[Any],
    reservations: List[Any],
    tasks: Optional[List[Any]] = None,
    subject: Optional[str] = None,
    category: Optional[str] = None,
    complexity: Optional[str] = None,
    limit: int = 7,
    onsite_presence: bool = False,
    urgency: Optional[str] = None,
    deadline: Optional[str] = None,
    created_at: Optional[Any] = None,
    today: Optional[date] = None,
) -> List[Dict[str, Any]]:
    """
    Calcule dynamiquement les associés les plus recommandés pour une tâche :
    1. Frédéric Jamet est systématiquement exempté des corvées.
    2. Équité globale basée sur les points de Difficulté (active + terminée + ratio).
    3. Expertise thématique réelle issue des tâches terminées sur le même domaine (bonus borné à -3 pts).
    4. Si onsite_presence=True : intègre la présence physique (prochain séjour confirmé + vague 7 j + système d'avance piloté par l'Urgence).
    """
    if not members:
        return []

    eligible_members = [m for m in members if not is_exempt_member(m)]
    if not eligible_members:
        eligible_members = members

    # 1. Calcul des scores d'usage par associé (jours * chambres effectives)
    usage_by_name: Dict[str, float] = {}
    for res in (reservations or []):
        st_raw = res.get("status", "") if isinstance(res, dict) else getattr(res, "status", "")
        if normalize_status(st_raw) in CANCELLED_STAY_STATUSES:
            continue
        u_name = res.get("user_name") if isinstance(res, dict) else getattr(res, "user_name", "")
        if not u_name:
            continue
        s_date = res.get("start_date") if isinstance(res, dict) else getattr(res, "start_date", "")
        e_date = res.get("end_date") if isinstance(res, dict) else getattr(res, "end_date", "")
        accepts_extra = res.get("accepts_extra_family", True) if isinstance(res, dict) else getattr(res, "accepts_extra_family", True)
        cohab = res.get("cohabitation_type") if isinstance(res, dict) else getattr(res, "cohabitation_type", None)
        rc = res.get("rooms_count", 1) if isinstance(res, dict) else getattr(res, "rooms_count", 1)
        cu = res.get("chambers_used", 1) if isinstance(res, dict) else getattr(res, "chambers_used", 1)

        score = calculate_reservation_score(s_date, e_date, accepts_extra, rc, cu, cohab)
        involved_all = [m for m in (members or []) if _reservation_involves_member(res, m)]
        divisor = float(max(1, len(involved_all)))
        split_score = score / divisor
        for m in eligible_members:
            if _reservation_involves_member(res, m):
                _, m_name = canonicalize_member_display(m)
                usage_by_name[m_name] = usage_by_name.get(m_name, 0.0) + split_score

    # 2. Analyse des tâches à l'échelle globale de la SCI
    m_active_tasks: Dict[str, List[Dict[str, Any]]] = {}
    m_active_charge: Dict[str, float] = {}
    m_completed_charge: Dict[str, float] = {}
    m_completed_tasks_count: Dict[str, int] = {}
    m_creation_bonus: Dict[str, float] = {}

    for m in eligible_members:
        _, m_name = canonicalize_member_display(m)
        m_active_tasks[m_name] = []
        m_active_charge[m_name] = 0.0
        m_completed_charge[m_name] = 0.0
        m_completed_tasks_count[m_name] = 0
        m_creation_bonus[m_name] = 0.0

    if tasks:
        for t in tasks:
            st_raw = getattr(t, "status", None) if not isinstance(t, dict) else t.get("status")
            st_norm = normalize_status(st_raw)
            t_title = str(getattr(t, "title", "") if not isinstance(t, dict) else t.get("title", "")).strip()
            share_info = compute_task_member_points_share(t)
            per_share = float(share_info["per_member_share"])

            is_active = st_norm in ACTIVE_STATUSES
            is_completed = st_norm in COMPLETED_STATUSES
            is_approved = st_norm not in UNAPPROVED_STATUSES

            for m in eligible_members:
                _, m_name = canonicalize_member_display(m)
                if is_active and is_member_assigned_to_task(m, t):
                    m_active_tasks[m_name].append({
                        "title": t_title,
                        "points": per_share
                    })
                    m_active_charge[m_name] = round(m_active_charge[m_name] + per_share, 2)
                elif is_completed and is_member_contributor_to_task(m, t):
                    m_share = float(share_info["shares"].get(m_name, per_share))
                    m_completed_charge[m_name] = round(m_completed_charge[m_name] + m_share, 2)
                    m_completed_tasks_count[m_name] += 1

                if is_approved and is_member_creator_of_task(m, t):
                    m_creation_bonus[m_name] = round(m_creation_bonus[m_name] + TASK_MICRO_ACTION_POINTS, 2)
                if is_approved and is_member_reviewer_of_task(m, t):
                    m_creation_bonus[m_name] = round(m_creation_bonus[m_name] + TASK_MICRO_ACTION_POINTS, 2)

    # 3. Présence physique & expertise thématique réelle
    upcoming_stays = extract_upcoming_member_stays(eligible_members, reservations, today=today)
    expertise_by_name = compute_member_subject_expertise(eligible_members, tasks, subject=subject, category=category)
    horizon_info = compute_anticipation_horizon_days(
        urgency=urgency, deadline=deadline, created_at=created_at, today=today
    )
    horizon_days = horizon_info["horizon_days"]
    eff_urgency = horizon_info["effective_urgency"]
    task_weight_pts = get_task_charge_points(complexity)

    # Déterminer la vague d'arrivée la plus proche parmi les visiteurs dans l'horizon H
    eligible_stay_days: List[int] = []
    if onsite_presence:
        for stay in upcoming_stays.values():
            d = stay["days_until_stay"]
            if horizon_days is None or (horizon_days > 0 and d <= horizon_days):
                eligible_stay_days.append(d)
    d_min = min(eligible_stay_days) if eligible_stay_days else None

    urgency_arrival_weights = {
        "Immédiate": 6.0,
        "Rapide": 3.0,
        "Normale": 1.5,
        "Sans urgence": 0.5,
    }
    arrival_week_weight = urgency_arrival_weights.get(eff_urgency, 1.5)

    priority_order = [
        "Joséphine Jamet", "Hortense Jamet", "Marguerite Jamet",
        "Eugénie Jamet", "Élisabeth Jamet", "Henri Jamet"
    ]

    candidates = []
    for m in eligible_members:
        m_prenom, m_name = canonicalize_member_display(m)

        u_score = usage_by_name.get(m_name, 0.0)
        act_tasks = m_active_tasks.get(m_name, [])
        act_count = len(act_tasks)
        act_charge = m_active_charge.get(m_name, 0.0)
        comp_charge = m_completed_charge.get(m_name, 0.0)
        comp_count = m_completed_tasks_count.get(m_name, 0)
        bonus_pts = m_creation_bonus.get(m_name, 0.0)
        exp_count = expertise_by_name.get(m_name, 0)
        exp_bonus = min(exp_count * 1.5, 3.0)

        total_charge = act_charge + comp_charge + bonus_pts
        equity_base = act_charge + comp_charge
        heavy_task_guard = (0.5 * act_charge) if task_weight_pts >= 5 else 0.0
        ratio = (total_charge + 0.5) / (u_score + 0.5)

        stay_info = upcoming_stays.get(m_name)
        days_until = stay_info["days_until_stay"] if stay_info else None
        is_on_site_now = bool(stay_info["is_on_site_now"]) if stay_info else False

        presence_eligible = False
        arrival_penalty = 0.0
        if onsite_presence and stay_info is not None:
            if horizon_days is None or (horizon_days > 0 and days_until <= horizon_days):
                presence_eligible = True
                if d_min is not None:
                    delay_days = max(0, days_until - d_min)
                    if delay_days > 7:
                        arrival_penalty = (delay_days / 7.0) * arrival_week_weight

        composite_score = equity_base + heavy_task_guard + arrival_penalty - exp_bonus

        pref_idx = 99
        clean_m_prenom = _strip_accents_lower(m_prenom)
        clean_m_name = _strip_accents_lower(m_name)
        for idx, pref_name in enumerate(priority_order):
            clean_pref = _strip_accents_lower(pref_name)
            if clean_m_prenom in clean_pref or clean_m_name in clean_pref:
                pref_idx = idx
                break

        candidates.append({
            "name": m_name,
            "prenom": m_prenom,
            "score_usage": round(u_score, 1),
            "active_tasks": act_tasks,
            "active_tasks_count": act_count,
            "active_charge_points": round(act_charge, 1),
            "completed_tasks_count": comp_count,
            "completed_charge_points": round(comp_charge, 1),
            "creation_bonus": round(bonus_pts, 1),
            "total_charge_points": round(total_charge, 1),
            "global_tasks_count": act_count + comp_count,
            "global_charge_points": round(equity_base, 1),
            "domain_charge_points": round(act_charge, 1),
            "domain_tasks_count": act_count,
            "expertise_count": exp_count,
            "expertise_bonus": round(exp_bonus, 2),
            "next_stay": stay_info,
            "next_stay_label": stay_info["label"] if stay_info else "Aucun séjour prévu",
            "days_until_stay": days_until,
            "is_on_site_now": is_on_site_now,
            "presence_eligible": presence_eligible,
            "arrival_penalty": round(arrival_penalty, 2),
            "composite_score": round(composite_score, 2),
            "ratio": round(ratio, 3),
            "pref_idx": pref_idx,
        })

    if onsite_presence:
        # 1) Visiteurs éligibles dans l'horizon H (triés par score composite : équité + vague d'arrivée - expertise)
        # 2) Autres associés ayant un séjour ultérieur (du plus proche au plus lointain)
        # 3) Associés sans séjour prévu (triés par équité)
        candidates.sort(key=lambda x: (
            0 if x["presence_eligible"] else (1 if x["next_stay"] is not None else 2),
            x["composite_score"] if x["presence_eligible"] else (x["days_until_stay"] if x["days_until_stay"] is not None else 9999),
            x["composite_score"],
            x["active_tasks_count"],
            x["ratio"],
            -x["score_usage"],
            x["pref_idx"],
        ))
    else:
        candidates.sort(key=lambda x: (
            x["composite_score"],
            x["active_tasks_count"],
            x["ratio"],
            -x["score_usage"],
            x["pref_idx"],
        ))

    results = []
    for rank_idx, c in enumerate(candidates[:limit]):
        rank = rank_idx + 1
        act_cnt = c["active_tasks_count"]
        act_pts = c["active_charge_points"]
        comp_cnt = c["completed_tasks_count"]
        exp_cnt = c["expertise_count"]

        parts: List[str] = []
        if onsite_presence:
            parts.append(c["next_stay_label"])

        if act_cnt == 0 and rank == 1:
            parts.append("charge la plus basse · aucune tâche en cours")
        elif act_cnt == 0:
            if comp_cnt > 0:
                parts.append(f"aucune tâche en cours ({comp_cnt} terminée{'s' if comp_cnt > 1 else ''})")
            else:
                parts.append("aucune tâche en cours")
        elif act_cnt == 1:
            raw_title = c["active_tasks"][0]["title"] if c["active_tasks"] else "tâche"
            short_title = raw_title if len(raw_title) <= 28 else (raw_title[:26].rstrip() + "…")
            parts.append(f"1 tâche en cours ({int(act_pts)} pts) : {short_title}")
        else:
            parts.append(f"{act_cnt} tâches en cours ({int(act_pts)} pts)")

        if exp_cnt > 0 and subject:
            parts.append(f"expertise {subject} ({exp_cnt} terminée{'s' if exp_cnt > 1 else ''})")

        results.append({
            "rank": rank,
            "name": c["name"],
            "prenom": c["prenom"],
            "reason": " · ".join(parts),
            "score_usage": c["score_usage"],
            "active_tasks_count": act_cnt,
            "active_charge_points": act_pts,
            "completed_tasks_count": comp_cnt,
            "completed_charge_points": c["completed_charge_points"],
            "global_charge_points": c["global_charge_points"],
            "domain_charge_points": c["domain_charge_points"],
            "domain_tasks_count": c["domain_tasks_count"],
            "expertise_count": exp_cnt,
            "expertise_bonus": c["expertise_bonus"],
            "next_stay": c["next_stay"],
            "next_stay_label": c["next_stay_label"],
            "days_until_stay": c["days_until_stay"],
            "is_on_site_now": c["is_on_site_now"],
            "presence_eligible": c["presence_eligible"],
            "composite_score": c["composite_score"],
            "ratio": c["ratio"],
        })

    return results


def evaluate_presence_task_assignment(
    task: Any,
    members: List[Any],
    reservations: List[Any],
    tasks: Optional[List[Any]] = None,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    """
    Décide si une tâche sur place doit être attribuée automatiquement maintenant
    ou patienter au vivier sur place (/sejour) selon le système d'avance (Urgence + Échéance).
    """
    is_onsite = bool(getattr(task, "onsite_presence", True) if not isinstance(task, dict) else task.get("onsite_presence", True))
    t_urgency = (getattr(task, "priority", None) if not isinstance(task, dict) else (task.get("urgency") or task.get("priority"))) or "Normale"
    t_deadline = getattr(task, "deadline", None) if not isinstance(task, dict) else task.get("deadline")
    t_created = getattr(task, "created_at", None) if not isinstance(task, dict) else task.get("created_at")
    t_subject = getattr(task, "subject", None) if not isinstance(task, dict) else task.get("subject")
    t_category = getattr(task, "category", None) if not isinstance(task, dict) else task.get("category")
    t_complexity = getattr(task, "complexity", None) if not isinstance(task, dict) else (task.get("difficulty") or task.get("complexity"))
    t_id = getattr(task, "id", None) if not isinstance(task, dict) else task.get("id")

    other_tasks = [t for t in (tasks or []) if (getattr(t, "id", None) if not isinstance(t, dict) else t.get("id")) != t_id]

    if not is_onsite:
        recs = get_task_recommendations(
            members=members,
            reservations=reservations,
            tasks=other_tasks,
            subject=t_subject,
            category=t_category or t_subject,
            complexity=t_complexity,
            onsite_presence=False,
            urgency=t_urgency,
            deadline=t_deadline,
            created_at=t_created,
            today=today,
            limit=1,
        )
        chosen = recs[0] if recs else None
        return {
            "should_assign": bool(chosen),
            "keep_in_pool": False,
            "onsite_presence": False,
            "member_name": chosen["name"] if chosen else None,
            "reservation_id": None,
            "horizon_days": None,
            "effective_urgency": normalize_urgency(t_urgency),
            "reason": f"Tâche à distance : attribution immédiate par équité & expertise ({chosen['name']})." if chosen else "Aucun associé éligible.",
        }

    horizon_info = compute_anticipation_horizon_days(
        urgency=t_urgency, deadline=t_deadline, created_at=t_created, today=today
    )

    if horizon_info["is_voluntary_pool_only"]:
        return {
            "should_assign": False,
            "keep_in_pool": True,
            "onsite_presence": True,
            "member_name": None,
            "reservation_id": None,
            "horizon_days": 0,
            "effective_urgency": horizon_info["effective_urgency"],
            "reason": horizon_info["reason"],
        }

    recs = get_task_recommendations(
        members=members,
        reservations=reservations,
        tasks=other_tasks,
        subject=t_subject,
        category=t_category or t_subject,
        complexity=t_complexity,
        onsite_presence=True,
        urgency=t_urgency,
        deadline=t_deadline,
        created_at=t_created,
        today=today,
        limit=7,
    )
    eligible_recs = [r for r in recs if r.get("presence_eligible")]
    if not eligible_recs:
        h_txt = "prochaine venue" if horizon_info["horizon_days"] is None else f"{horizon_info['horizon_days']} prochains jours"
        return {
            "should_assign": False,
            "keep_in_pool": True,
            "onsite_presence": True,
            "member_name": None,
            "reservation_id": None,
            "horizon_days": horizon_info["horizon_days"],
            "effective_urgency": horizon_info["effective_urgency"],
            "reason": f"Aucun séjour confirmé dans les {h_txt} : conservée au vivier sur place (/sejour) sans assignation prématurée.",
        }

    top = eligible_recs[0]
    next_stay = top.get("next_stay") or {}
    return {
        "should_assign": True,
        "keep_in_pool": False,
        "onsite_presence": True,
        "member_name": top["name"],
        "reservation_id": next_stay.get("reservation_id"),
        "next_stay": next_stay,
        "horizon_days": horizon_info["horizon_days"],
        "effective_urgency": horizon_info["effective_urgency"],
        "reason": f"Attribuée à {top['name']} ({top['reason']}).",
    }


def resolve_auto_assignment_by_workload(
    members: List[Any],
    reservations: List[Any],
    tasks: Optional[List[Any]] = None,
    subject: Optional[str] = None,
    category: Optional[str] = None,
    complexity: Optional[str] = None,
    onsite_presence: bool = False,
    urgency: Optional[str] = None,
    deadline: Optional[str] = None,
    created_at: Optional[Any] = None,
) -> Optional[str]:
    """
    Détermine l'associé auquel attribuer automatiquement une tâche
    selon le modèle proportionnel d'équité + expertise (+ présence si onsite_presence=True).
    """
    if onsite_presence:
        decision = evaluate_presence_task_assignment(
            task={
                "onsite_presence": True,
                "priority": urgency or "Normale",
                "deadline": deadline,
                "created_at": created_at,
                "subject": subject,
                "category": category or subject,
                "complexity": complexity,
            },
            members=members,
            reservations=reservations,
            tasks=tasks,
        )
        return decision["member_name"] if decision.get("should_assign") else None

    recs = get_task_recommendations(
        members=members,
        reservations=reservations,
        tasks=tasks,
        subject=subject,
        category=category,
        complexity=complexity,
        onsite_presence=False,
        urgency=urgency,
        deadline=deadline,
        created_at=created_at,
        limit=1,
    )
    if recs:
        return recs[0]["name"]
    return "Joséphine Jamet"


