import json
import logging
import os
import re
import secrets
import unicodedata
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from ..models import Member, Notification, Reservation, TricountExpense, TricountGroup, TricountParticipant

logger = logging.getLogger("sci_api")

APP_BASE_URL = os.environ.get("APP_BASE_URL", "https://hellenvilliers.henri-jamet.com").rstrip("/")
_UNSET = object()

_FRENCH_MONTHS = {
    1: "janvier",
    2: "février",
    3: "mars",
    4: "avril",
    5: "mai",
    6: "juin",
    7: "juillet",
    8: "août",
    9: "septembre",
    10: "octobre",
    11: "novembre",
    12: "décembre",
}


def _norm_token(val: Optional[str]) -> str:
    if not val:
        return ""
    s = unicodedata.normalize("NFKD", str(val)).encode("ASCII", "ignore").decode("utf-8")
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def clean_display_prenom(member: Member) -> str:
    raw = (member.prenom or member.name or "Associé").strip()
    if re.search(r"\bmaman\b", raw, flags=re.IGNORECASE):
        return "Élisabeth"
    if re.search(r"\bpapa\b", raw, flags=re.IGNORECASE):
        return "Frédéric"
    return raw.split(" ")[0] if raw else "Associé"


def clean_display_name(member: Member) -> str:
    prenom = clean_display_prenom(member)
    raw_name = (member.name or "").strip()
    if not raw_name or re.search(r"\bmaman\b|\bpapa\b", raw_name, flags=re.IGNORECASE):
        return f"{prenom} Jamet"
    return raw_name


def normalize_and_validate_iban(raw: Optional[str]) -> Optional[str]:
    """
    Normalise et valide rigoureusement un IBAN (ISO 13616 + clé de contrôle Mod-97-10).
    Retourne None si vide (effacement volontaire), ou l'IBAN compact en majuscules.
    Lève ValueError (Fail-Fast) si l'IBAN est mal formé ou présente une erreur de frappe.
    """
    if raw is None:
        return None
    compact = re.sub(r"[\s\-._]+", "", str(raw)).upper()
    if not compact:
        return None

    if not re.match(r"^[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}$", compact):
        raise ValueError(
            "Format d'IBAN invalide (ex. FR76 3000 6000 0112 3456 7890 189 ou CH93 0076 2011 6238 5295 7)."
        )

    expected_lengths = {"FR": 27, "CH": 21, "BE": 16, "DE": 22, "ES": 24, "IT": 27, "LU": 20, "GB": 22}
    country = compact[:2]
    if country in expected_lengths and len(compact) != expected_lengths[country]:
        raise ValueError(
            f"Un IBAN {country} doit comporter exactement {expected_lengths[country]} caractères "
            f"(actuellement {len(compact)})."
        )

    rearranged = compact[4:] + compact[:4]
    numeric_str = "".join(str(ord(ch) - 55) if "A" <= ch <= "Z" else ch for ch in rearranged)
    remainder = 0
    for ch in numeric_str:
        remainder = (remainder * 10 + int(ch)) % 97
    if remainder != 1:
        raise ValueError("Clé de contrôle IBAN invalide : vérifiez qu'aucun chiffre n'est inversé ou manquant.")

    return compact


def format_iban_display(iban: Optional[str]) -> Optional[str]:
    if not iban:
        return None
    compact = re.sub(r"\s+", "", str(iban)).upper()
    if not compact:
        return None
    return " ".join(compact[i : i + 4] for i in range(0, len(compact), 4))


def normalize_and_validate_email(raw: Optional[str]) -> Optional[str]:
    """
    Normalise et valide une adresse e-mail.
    Retourne None si vide (effacement volontaire), ou l'adresse en minuscules.
    Lève ValueError (Fail-Fast) si l'adresse est manifestement invalide.
    """
    if raw is None:
        return None
    clean = str(raw).strip().lower()
    if not clean:
        return None
    if len(clean) > 255 or not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", clean):
        raise ValueError("Adresse e-mail invalide (ex. prenom.nom@exemple.fr).")
    return clean


def normalize_holder_name(raw: Optional[str]) -> Optional[str]:
    if raw is None:
        return None
    clean = re.sub(r"\s+", " ", str(raw)).strip()
    if not clean:
        return None
    return clean[:160]


def _format_stay_context_sentence(res: Optional[Reservation], group_title: str) -> str:
    """Formate le contexte d'en-tête du parcours guidé (« Pour le séjour du 20 au 24 décembre »)."""
    if res and res.start_date:
        try:
            s_parts = [int(x) for x in str(res.start_date)[:10].split("-")]
            s_day, s_month = s_parts[2], s_parts[1]
            s_month_lbl = _FRENCH_MONTHS.get(s_month, str(s_month))
            if res.end_date and str(res.end_date)[:10] != str(res.start_date)[:10]:
                e_parts = [int(x) for x in str(res.end_date)[:10].split("-")]
                e_day, e_month = e_parts[2], e_parts[1]
                e_month_lbl = _FRENCH_MONTHS.get(e_month, str(e_month))
                if s_month == e_month:
                    return f"Pour le séjour du {s_day} au {e_day} {e_month_lbl}"
                return f"Pour le séjour du {s_day} {s_month_lbl} au {e_day} {e_month_lbl}"
            return f"Pour le séjour du {s_day} {s_month_lbl}"
        except (ValueError, IndexError):
            pass
    return f"Pour « {(group_title or 'ce séjour').strip()} »"


def _match_member_in_list(members: List[Member], member_name: Optional[str]) -> Optional[Member]:
    token = _norm_token(member_name)
    if not token:
        return None
    if token in ("maman", "elisabeth", "elizabeth", "elisabeth jamet", "elizabeth jamet"):
        token = "elisabeth"
    elif token in ("papa", "frederic", "frederic jamet", "fred"):
        token = "frederic"
    elif token in ("maggie", "mag", "marguerite", "marguerite jamet"):
        token = "marguerite"
    elif token in ("jo", "josephine", "josephine jamet"):
        token = "josephine"
    elif token in ("eugenie", "eugenie jamet", "eugenie ducrocq"):
        token = "eugenie"
    elif token in ("hortense", "hortense jamet"):
        token = "hortense"
    elif token in ("henri", "henri jamet"):
        token = "henri"

    for m in members:
        p_norm = _norm_token(clean_display_prenom(m))
        n_norm = _norm_token(clean_display_name(m))
        raw_p = _norm_token(m.prenom)
        if token in (p_norm, n_norm, raw_p):
            return m
    for m in members:
        p_norm = _norm_token(clean_display_prenom(m))
        n_norm = _norm_token(clean_display_name(m))
        if p_norm and (token.startswith(p_norm) or p_norm in token or token in n_norm):
            return m
    return None


def resolve_member_by_id_or_name(
    db: Session,
    member_id: Optional[int] = None,
    member_name: Optional[str] = None,
) -> Optional[Member]:
    if member_id is not None:
        m = db.query(Member).filter(Member.id == int(member_id)).first()
        if m:
            return m
    if not member_name:
        return None
    members = db.query(Member).order_by(Member.id.asc()).all()
    return _match_member_in_list(members, member_name)


def _format_reservation_label(res: Optional[Reservation]) -> Optional[str]:
    if not res:
        return None
    prop = (res.property_name or ("Le Presbytère" if res.property_id == 2 else "Rosings")).strip()
    if res.start_date == res.end_date:
        return f"{prop} · {res.start_date}"
    return f"{prop} · {res.start_date} → {res.end_date}"


def extract_reservation_participants(
    db: Session,
    reservation: Reservation,
    members_cache: Optional[List[Member]] = None,
) -> Tuple[List[int], List[str]]:
    """
    Extrait automatiquement les associés SCI (`member_ids`) et les personnes extérieures
    (`external_guests`) déclarées sur une réservation (user_name, [Membres: ...], [Invités: ...]).
    """
    notes = str(reservation.notes or "")
    member_tokens: List[str] = []
    if reservation.user_name:
        member_tokens.append(str(reservation.user_name).strip())

    m_match = re.search(r"\[Membres:\s*([^\]]+)\]", notes, flags=re.IGNORECASE)
    if m_match:
        for tok in m_match.group(1).split(","):
            clean_tok = tok.strip()
            if clean_tok:
                member_tokens.append(clean_tok)

    external_guests: List[str] = []
    seen_ext = set()
    g_match = re.search(r"\[Invit[ée]s:\s*([^\]]+)\]", notes, flags=re.IGNORECASE)
    if g_match:
        for tok in g_match.group(1).split(","):
            clean_tok = tok.strip()
            if not clean_tok:
                continue
            # Ignorer les descriptions collectives vagues (ex. "Une dizaine de personnes...")
            if len(clean_tok) > 40 or re.search(r"\b(dizaine|personnes|groupe|amis|invités)\b", clean_tok, flags=re.IGNORECASE):
                continue
            key = _norm_token(clean_tok)
            if key and key not in seen_ext:
                seen_ext.add(key)
                external_guests.append(clean_tok)

    members_list = members_cache if members_cache is not None else db.query(Member).order_by(Member.id.asc()).all()
    member_ids: List[int] = []
    seen_mids = set()
    for tok in member_tokens:
        found = _match_member_in_list(members_list, tok)
        if found and found.id not in seen_mids:
            seen_mids.add(found.id)
            member_ids.append(found.id)

    return member_ids, external_guests


def _generate_unique_invite_token(db: Session) -> str:
    for _ in range(20):
        candidate = secrets.token_urlsafe(24)
        exists_p = db.query(TricountParticipant.id).filter(TricountParticipant.invite_token == candidate).first()
        exists_g = db.query(TricountGroup.id).filter(TricountGroup.invite_token == candidate).first()
        if not exists_p and not exists_g:
            return candidate
    raise RuntimeError("Impossible de générer un jeton d'invitation unique.")


def ensure_group_invite_token(db: Session, group: TricountGroup, *, commit: bool = True) -> str:
    """Garantit qu'un pot commun possède un unique lien d'invitation partagé pour tous ses invités extérieurs."""
    if group.invite_token and str(group.invite_token).strip():
        return str(group.invite_token).strip()
    token = _generate_unique_invite_token(db)
    group.invite_token = token
    if commit:
        db.commit()
        db.refresh(group)
    else:
        db.flush()
    return token


def _parse_int_id_list(raw_json: Optional[str], valid_ids: set) -> List[int]:
    if not raw_json:
        return []
    try:
        parsed = json.loads(raw_json)
    except (ValueError, TypeError):
        return []
    if not isinstance(parsed, list):
        return []
    seen = set()
    result: List[int] = []
    for item in parsed:
        if isinstance(item, int) or (isinstance(item, str) and item.isdigit()):
            pid = int(item)
            if pid in valid_ids and pid not in seen:
                seen.add(pid)
                result.append(pid)
    return result


def _participant_live_iban(p: TricountParticipant, members_by_id: Dict[int, Member]) -> Optional[str]:
    if not p.is_external and p.member_id and p.member_id in members_by_id:
        return (members_by_id[p.member_id].iban or "").strip() or None
    return (p.iban or "").strip() or None


def _participant_live_holder_name(p: TricountParticipant, members_by_id: Dict[int, Member]) -> str:
    if not p.is_external and p.member_id and p.member_id in members_by_id:
        m = members_by_id[p.member_id]
        explicit = (getattr(m, "iban_holder_name", None) or "").strip()
        return explicit or clean_display_name(m)
    explicit = (getattr(p, "iban_holder_name", None) or "").strip()
    return explicit or (p.display_name or "Invité").strip()


def _participant_live_email(p: TricountParticipant, members_by_id: Dict[int, Member]) -> Optional[str]:
    if not p.is_external and p.member_id and p.member_id in members_by_id:
        return (members_by_id[p.member_id].email or p.email or "").strip() or None
    return (p.email or "").strip() or None


def _participant_display_prenom(p: TricountParticipant, members_by_id: Dict[int, Member]) -> str:
    if not p.is_external and p.member_id and p.member_id in members_by_id:
        return clean_display_prenom(members_by_id[p.member_id])
    return (p.display_name or "Invité").strip()


def _participant_display_name(p: TricountParticipant, members_by_id: Dict[int, Member]) -> str:
    if not p.is_external and p.member_id and p.member_id in members_by_id:
        return clean_display_name(members_by_id[p.member_id])
    explicit = (getattr(p, "iban_holder_name", None) or "").strip()
    return explicit or (p.display_name or "Invité").strip()


def _ensure_legacy_expenses_migrated(db: Session) -> None:
    """
    Si des dépenses historiques sans group_id existent en base, les rattache proprement
    à un pot commun par défaut afin de ne jamais perdre d'écriture existante.
    """
    orphan_expenses = db.query(TricountExpense).filter(TricountExpense.group_id.is_(None)).all()
    if not orphan_expenses:
        return

    default_group = db.query(TricountGroup).order_by(TricountGroup.id.asc()).first()
    if not default_group:
        default_group = TricountGroup(
            title="Pot commun familial",
            description="Dépenses partagées générales",
            status="open",
            created_at=datetime.utcnow(),
        )
        db.add(default_group)
        db.flush()

    members = db.query(Member).order_by(Member.id.asc()).all()
    part_by_member: Dict[int, TricountParticipant] = {
        p.member_id: p
        for p in db.query(TricountParticipant).filter(TricountParticipant.group_id == default_group.id).all()
        if p.member_id is not None
    }
    for m in members:
        if m.id not in part_by_member:
            part = TricountParticipant(
                group_id=default_group.id,
                member_id=m.id,
                display_name=clean_display_prenom(m),
                email=m.email,
                is_external=False,
                created_at=datetime.utcnow(),
            )
            db.add(part)
            db.flush()
            part_by_member[m.id] = part

    for exp in orphan_expenses:
        exp.group_id = default_group.id
        if exp.paid_by_member_id and exp.paid_by_member_id in part_by_member:
            exp.paid_by_participant_id = part_by_member[exp.paid_by_member_id].id
        if exp.created_by_member_id and exp.created_by_member_id in part_by_member:
            exp.created_by_participant_id = part_by_member[exp.created_by_member_id].id
        legacy_mids = _parse_int_id_list(exp.participants_json, set(part_by_member.keys()))
        mapped_pids = [part_by_member[mid].id for mid in legacy_mids if mid in part_by_member]
        exp.participant_ids_json = json.dumps(mapped_pids)

    db.commit()


def compute_group_state(
    db: Session,
    group: TricountGroup,
    *,
    active_member_id: Optional[int] = None,
    active_participant_id: Optional[int] = None,
    include_invite_tokens: bool = True,
    members_by_id: Optional[Dict[int, Member]] = None,
) -> Dict[str, Any]:
    """
    Calcule l'état complet et exact en centimes entiers d'un pot commun (TricountGroup) :
    - Soldes nets par participant (associés SCI + invités extérieurs).
    - Réduction gloutonne au nombre minimal de virements (« Qui doit à qui ») avec IBAN live.
    - Liste dédiée `completed_settlements` (remboursements marqués « C'est fait » et réversibles).
    - Liens d'invitation uniques (strictement masqués aux autres invités externes).
    """
    if members_by_id is None:
        members = db.query(Member).order_by(Member.id.asc()).all()
        members_by_id = {m.id: m for m in members}

    group_invite_token = ensure_group_invite_token(db, group, commit=True)

    participants = (
        db.query(TricountParticipant)
        .filter(TricountParticipant.group_id == group.id)
        .order_by(TricountParticipant.is_external.asc(), TricountParticipant.id.asc())
        .all()
    )
    parts_by_id: Dict[int, TricountParticipant] = {p.id: p for p in participants}
    part_by_member_id: Dict[int, TricountParticipant] = {
        p.member_id: p for p in participants if p.member_id is not None
    }
    valid_pids = set(parts_by_id.keys())

    resolved_active_pid = active_participant_id
    if resolved_active_pid is None and active_member_id is not None and active_member_id in part_by_member_id:
        resolved_active_pid = part_by_member_id[active_member_id].id

    active_member = members_by_id.get(active_member_id) if active_member_id else None
    is_coordinator = bool(active_member and active_member.is_coordinator)

    validated_participants = [p for p in participants if p.expenses_validated_at is not None]
    pending_validation_participants = [p for p in participants if p.expenses_validated_at is None]
    is_all_validated = len(participants) > 0 and len(pending_validation_participants) == 0

    balance_cents: Dict[int, int] = {p.id: 0 for p in participants}
    paid_cents_by_part: Dict[int, int] = {p.id: 0 for p in participants}
    share_cents_by_part: Dict[int, int] = {p.id: 0 for p in participants}

    rows = (
        db.query(TricountExpense)
        .filter(TricountExpense.group_id == group.id)
        .order_by(TricountExpense.expense_date.desc(), TricountExpense.id.desc())
        .all()
    )

    total_expenses_cents = 0
    expenses_out: List[Dict[str, Any]] = []
    completed_settlements: List[Dict[str, Any]] = []
    partially_confirmed_active: List[Dict[str, Any]] = []
    disputed_by_pair: Dict[Tuple[int, int], Dict[str, Any]] = {}
    global_partially_confirmed_count = 0

    for row in rows:
        payer_pid = row.paid_by_participant_id
        if payer_pid is None and row.paid_by_member_id and row.paid_by_member_id in part_by_member_id:
            payer_pid = part_by_member_id[row.paid_by_member_id].id
        payer = parts_by_id.get(payer_pid) if payer_pid else None
        if not payer:
            continue

        if row.participant_ids_json:
            p_ids = _parse_int_id_list(row.participant_ids_json, valid_pids)
        else:
            legacy_mids = _parse_int_id_list(row.participants_json, set(part_by_member_id.keys()))
            p_ids = [part_by_member_id[mid].id for mid in legacy_mids if mid in part_by_member_id]
        if not p_ids:
            continue

        amount_cents = int(round(float(row.amount or 0.0) * 100))
        if amount_cents <= 0:
            continue

        entry_type = (row.entry_type or "expense").strip().lower()

        # Un remboursement contesté est ignoré dans les soldes afin de rouvrir la dette,
        # mais conservé comme trace visuelle pour afficher l'alerte au débiteur.
        if entry_type == "settlement_disputed":
            if len(p_ids) == 1:
                pair_key = (payer.id, p_ids[0])
                if pair_key not in disputed_by_pair:
                    disputer = parts_by_id.get(row.disputed_by_participant_id) if row.disputed_by_participant_id else parts_by_id.get(p_ids[0])
                    disputed_by_pair[pair_key] = {
                        "entry_id": row.id,
                        "disputed_at": (row.disputed_at or row.created_at).isoformat() + "Z" if (row.disputed_at or row.created_at) else None,
                        "disputed_by_prenom": _participant_display_prenom(disputer, members_by_id) if disputer else None,
                        "amount": round(amount_cents / 100.0, 2),
                    }
            continue

        if entry_type != "settlement":
            total_expenses_cents += amount_cents
            paid_cents_by_part[payer.id] += amount_cents

        balance_cents[payer.id] += amount_cents

        sorted_p_ids = sorted(p_ids)
        n_parts = len(sorted_p_ids)
        base_share = amount_cents // n_parts
        remainder = amount_cents % n_parts
        for idx, pid in enumerate(sorted_p_ids):
            share_c = base_share + (1 if idx < remainder else 0)
            balance_cents[pid] -= share_c
            if entry_type != "settlement":
                share_cents_by_part[pid] += share_c

        can_delete = bool(
            is_coordinator
            or (active_member_id is not None and active_member_id in (row.paid_by_member_id, row.created_by_member_id))
            or (
                resolved_active_pid is not None
                and resolved_active_pid in (payer.id, row.created_by_participant_id)
            )
            or (
                entry_type == "settlement"
                and resolved_active_pid is not None
                and resolved_active_pid in sorted_p_ids
            )
        )

        payer_prenom = _participant_display_prenom(payer, members_by_id)
        payer_name = _participant_display_name(payer, members_by_id)

        entry_dict = {
            "id": row.id,
            "group_id": group.id,
            "title": row.title,
            "amount": round(amount_cents / 100.0, 2),
            "expense_date": row.expense_date,
            "entry_type": entry_type,
            "paid_by_participant_id": payer.id,
            "paid_by_member_id": payer.member_id,
            "paid_by_prenom": payer_prenom,
            "paid_by_name": payer_name,
            "paid_by_is_external": bool(payer.is_external),
            "participant_ids": sorted_p_ids,
            "participants": [
                {
                    "id": pid,
                    "member_id": parts_by_id[pid].member_id,
                    "prenom": _participant_display_prenom(parts_by_id[pid], members_by_id),
                    "name": _participant_display_name(parts_by_id[pid], members_by_id),
                    "is_external": bool(parts_by_id[pid].is_external),
                }
                for pid in sorted_p_ids
            ],
            "share_per_person": round((amount_cents / n_parts) / 100.0, 2),
            "can_delete": can_delete,
            "created_at": row.created_at.isoformat() + "Z" if row.created_at else None,
        }
        expenses_out.append(entry_dict)

        if entry_type == "settlement" and len(sorted_p_ids) == 1:
            target_p = parts_by_id[sorted_p_ids[0]]
            target_prenom = _participant_display_prenom(target_p, members_by_id)
            target_name = _participant_display_name(target_p, members_by_id)
            target_holder_name = _participant_live_holder_name(target_p, members_by_id)
            to_iban_compact = _participant_live_iban(target_p, members_by_id)
            expose_iban = bool(is_all_validated)

            debtor_ok = bool(row.debtor_confirmed_at)
            creditor_ok = bool(row.creditor_confirmed_at)
            # Rétro-compatibilité : un remboursement historique sans horodatage de double confirmation est réputé confirmé.
            if not debtor_ok and not creditor_ok:
                debtor_ok = True
                creditor_ok = True

            if debtor_ok and creditor_ok:
                settlement_status = "confirmed"
            elif debtor_ok:
                settlement_status = "awaiting_creditor"
                global_partially_confirmed_count += 1
            else:
                settlement_status = "awaiting_debtor"
                global_partially_confirmed_count += 1

            debtor_conf_iso = row.debtor_confirmed_at.isoformat() + "Z" if row.debtor_confirmed_at else None
            creditor_conf_iso = row.creditor_confirmed_at.isoformat() + "Z" if row.creditor_confirmed_at else None

            base_settlement = {
                "entry_id": row.id,
                "group_id": group.id,
                "group_title": group.title,
                "from_participant_id": payer.id,
                "from_member_id": payer.member_id,
                "from_prenom": payer_prenom,
                "from_name": payer_name,
                "from_is_external": bool(payer.is_external),
                "to_participant_id": target_p.id,
                "to_member_id": target_p.member_id,
                "to_prenom": target_prenom,
                "to_name": target_name,
                "to_iban_holder_name": target_holder_name,
                "to_is_external": bool(target_p.is_external),
                "amount": round(amount_cents / 100.0, 2),
                "expense_date": row.expense_date,
                "to_iban": format_iban_display(to_iban_compact) if expose_iban else None,
                "to_iban_compact": to_iban_compact if expose_iban else None,
                "has_to_iban": bool(to_iban_compact) if expose_iban else False,
                "to_iban_configured": bool(to_iban_compact),
                "is_provisional": not is_all_validated,
                "iban_locked_until_validated": not is_all_validated,
                "settlement_status": settlement_status,
                "debtor_confirmed_at": debtor_conf_iso,
                "creditor_confirmed_at": creditor_conf_iso,
            }

            if settlement_status == "confirmed":
                completed_settlements.append(
                    {
                        **base_settlement,
                        "is_done": True,
                        "is_fully_confirmed": True,
                        "status_label": "Confirmé par les deux",
                        "can_undo": can_delete,
                    }
                )
            elif settlement_status == "awaiting_creditor":
                if resolved_active_pid is not None and resolved_active_pid == payer.id:
                    # Le débiteur a déjà cliqué « C'est fait » : la ligne disparaît de sa vue active
                    completed_settlements.append(
                        {
                            **base_settlement,
                            "is_done": True,
                            "is_fully_confirmed": False,
                            "status_label": f"C'est fait de votre côté · en attente de {target_prenom}",
                            "can_undo": True,
                        }
                    )
                else:
                    # Pour le bénéficiaire (confirmation ou contestation) ou un tiers observateur
                    is_viewer_creditor = bool(resolved_active_pid is not None and resolved_active_pid == target_p.id)
                    partially_confirmed_active.append(
                        {
                            **base_settlement,
                            "is_done": False,
                            "can_mark_done": False,
                            "can_confirm": is_viewer_creditor,
                            "can_dispute": is_viewer_creditor,
                            "can_undo": False,
                            "last_disputed_at": None,
                            "last_disputed_by_prenom": None,
                        }
                    )
            else:  # awaiting_debtor
                if resolved_active_pid is not None and resolved_active_pid == target_p.id:
                    # Le bénéficiaire a déjà cliqué « C'est fait » : la ligne disparaît de sa vue active
                    completed_settlements.append(
                        {
                            **base_settlement,
                            "is_done": True,
                            "is_fully_confirmed": False,
                            "status_label": f"C'est fait de votre côté · en attente de {payer_prenom}",
                            "can_undo": True,
                        }
                    )
                else:
                    # Pour le débiteur (peut confirmer ou indiquer « Pas encore payé ») ou un tiers observateur
                    is_viewer_debtor = bool(resolved_active_pid is not None and resolved_active_pid == payer.id)
                    partially_confirmed_active.append(
                        {
                            **base_settlement,
                            "is_done": False,
                            "can_mark_done": False,
                            "can_confirm": is_viewer_debtor,
                            "can_dispute": False,
                            "can_undo": is_viewer_debtor,
                            "last_disputed_at": None,
                            "last_disputed_by_prenom": None,
                        }
                    )

    # Algorithme glouton de simplification des dettes sur le solde résiduel
    debtors: List[List[int]] = []
    creditors: List[List[int]] = []
    for pid, bal in balance_cents.items():
        if bal < 0:
            debtors.append([pid, -bal])
        elif bal > 0:
            creditors.append([pid, bal])

    debtors.sort(key=lambda x: (-x[1], x[0]))
    creditors.sort(key=lambda x: (-x[1], x[0]))

    open_settlements: List[Dict[str, Any]] = []
    i_d = 0
    i_c = 0
    while i_d < len(debtors) and i_c < len(creditors):
        d_pid, d_rem = debtors[i_d]
        c_pid, c_rem = creditors[i_c]
        transfer_cents = min(d_rem, c_rem)
        if transfer_cents > 0:
            from_p = parts_by_id[d_pid]
            to_p = parts_by_id[c_pid]
            to_iban_compact = _participant_live_iban(to_p, members_by_id)
            to_holder_name = _participant_live_holder_name(to_p, members_by_id)
            expose_iban = bool(is_all_validated)
            can_mark_done = bool(
                is_all_validated
                and resolved_active_pid is not None
                and resolved_active_pid in (from_p.id, to_p.id)
            )
            dispute_info = disputed_by_pair.get((from_p.id, to_p.id))
            open_settlements.append(
                {
                    "entry_id": None,
                    "group_id": group.id,
                    "group_title": group.title,
                    "from_participant_id": from_p.id,
                    "from_member_id": from_p.member_id,
                    "from_prenom": _participant_display_prenom(from_p, members_by_id),
                    "from_name": _participant_display_name(from_p, members_by_id),
                    "from_is_external": bool(from_p.is_external),
                    "to_participant_id": to_p.id,
                    "to_member_id": to_p.member_id,
                    "to_prenom": _participant_display_prenom(to_p, members_by_id),
                    "to_name": _participant_display_name(to_p, members_by_id),
                    "to_iban_holder_name": to_holder_name,
                    "to_is_external": bool(to_p.is_external),
                    "amount": round(transfer_cents / 100.0, 2),
                    "to_iban": format_iban_display(to_iban_compact) if expose_iban else None,
                    "to_iban_compact": to_iban_compact if expose_iban else None,
                    "has_to_iban": bool(to_iban_compact) if expose_iban else False,
                    "to_iban_configured": bool(to_iban_compact),
                    "is_provisional": not is_all_validated,
                    "iban_locked_until_validated": not is_all_validated,
                    "is_done": False,
                    "settlement_status": "open",
                    "debtor_confirmed_at": None,
                    "creditor_confirmed_at": None,
                    "can_mark_done": can_mark_done,
                    "can_confirm": False,
                    "can_dispute": False,
                    "can_undo": False,
                    "last_disputed_at": dispute_info["disputed_at"] if dispute_info else None,
                    "last_disputed_by_prenom": dispute_info["disputed_by_prenom"] if dispute_info else None,
                }
            )
        debtors[i_d][1] -= transfer_cents
        creditors[i_c][1] -= transfer_cents
        if debtors[i_d][1] == 0:
            i_d += 1
        if creditors[i_c][1] == 0:
            i_c += 1

    # Fusion des virements visibles pour l'utilisateur courant : confirmations attendues + virements ouverts
    settlements: List[Dict[str, Any]] = partially_confirmed_active + open_settlements

    # Soldes nets cohérents avec la vue active (les virements encore en attente de confirmation
    # de l'utilisateur courant restent reflétés dans les soldes affichés jusqu'à sa validation)
    display_balance_cents = dict(balance_cents)
    for ps in partially_confirmed_active:
        amt_c = int(round(float(ps["amount"]) * 100))
        display_balance_cents[ps["from_participant_id"]] -= amt_c
        display_balance_cents[ps["to_participant_id"]] += amt_c

    participants_out = []
    for p in participants:
        iban_compact = _participant_live_iban(p, members_by_id)
        holder_name = _participant_live_holder_name(p, members_by_id)
        live_email = _participant_live_email(p, members_by_id)
        is_self_viewer = bool(resolved_active_pid is not None and p.id == resolved_active_pid)
        expose_this_iban = bool(is_all_validated or is_self_viewer)
        expose_token = bool(
            p.is_external
            and p.invite_token
            and (include_invite_tokens or is_self_viewer)
        )
        expose_email = bool(include_invite_tokens or is_self_viewer)
        has_declared_expenses = bool(paid_cents_by_part[p.id] > 0)
        needs_iban_for_reimb = bool((paid_cents_by_part[p.id] > 0 or display_balance_cents[p.id] > 0) and not iban_compact)
        participants_out.append(
            {
                "id": p.id,
                "group_id": group.id,
                "member_id": p.member_id,
                "display_name": _participant_display_prenom(p, members_by_id),
                "prenom": _participant_display_prenom(p, members_by_id),
                "name": _participant_display_name(p, members_by_id),
                "iban_holder_name": holder_name,
                "explicit_iban_holder_name": (
                    (getattr(members_by_id[p.member_id], "iban_holder_name", None) or "").strip() or None
                    if (not p.is_external and p.member_id and p.member_id in members_by_id)
                    else ((getattr(p, "iban_holder_name", None) or "").strip() or None)
                ),
                "email": live_email if expose_email else None,
                "has_email": bool(live_email),
                "is_external": bool(p.is_external),
                "invite_token": p.invite_token if expose_token else None,
                "invite_url": f"{APP_BASE_URL}/tricount/invite/{p.invite_token}" if expose_token else None,
                "iban": format_iban_display(iban_compact) if expose_this_iban else None,
                "iban_compact": iban_compact if expose_this_iban else None,
                "has_iban": bool(iban_compact),
                "expenses_validated_at": p.expenses_validated_at.isoformat() + "Z" if p.expenses_validated_at else None,
                "is_validated": bool(p.expenses_validated_at is not None),
                "last_validation_reminder_at": (
                    p.last_validation_reminder_at.isoformat() + "Z" if p.last_validation_reminder_at else None
                ),
                "has_declared_expenses": has_declared_expenses,
                "needs_iban_for_reimbursement": needs_iban_for_reimb,
                "net_balance": round(display_balance_cents[p.id] / 100.0, 2),
                "total_paid": round(paid_cents_by_part[p.id] / 100.0, 2),
                "total_share": round(share_cents_by_part[p.id] / 100.0, 2),
            }
        )

    res_obj = db.query(Reservation).filter(Reservation.id == group.reservation_id).first() if group.reservation_id else None
    creator_m = members_by_id.get(group.created_by_member_id) if group.created_by_member_id else None
    can_delete_group = bool(
        active_member
        and (is_coordinator or (group.created_by_member_id and group.created_by_member_id == active_member.id))
    )

    my_part_out = next((p for p in participants_out if resolved_active_pid is not None and p["id"] == resolved_active_pid), None)

    from .email_service import is_tricount_validation_reminders_enabled

    my_debts = [
        s
        for s in settlements
        if (resolved_active_pid is not None and s["from_participant_id"] == resolved_active_pid)
        or (active_member_id is not None and s["from_member_id"] == active_member_id)
    ]
    my_credits = [
        s
        for s in settlements
        if (resolved_active_pid is not None and s["to_participant_id"] == resolved_active_pid)
        or (active_member_id is not None and s["to_member_id"] == active_member_id)
    ]
    my_pending_net_cents = sum(int(round(float(s["amount"]) * 100)) for s in my_credits) - sum(
        int(round(float(s["amount"]) * 100)) for s in my_debts
    )
    total_pending_count = len(open_settlements) + global_partially_confirmed_count

    return {
        "id": group.id,
        "title": group.title,
        "description": group.description,
        "status": group.status or "open",
        "reservation_id": group.reservation_id,
        "reservation_label": _format_reservation_label(res_obj),
        "stay_period_label": _format_stay_context_sentence(res_obj, group.title),
        "created_by_member_id": group.created_by_member_id,
        "created_by_prenom": clean_display_prenom(creator_m) if creator_m else None,
        "invite_token": group_invite_token if include_invite_tokens else None,
        "invite_url": f"{APP_BASE_URL}/tricount/invite/{group_invite_token}" if include_invite_tokens else None,
        "email_notified_at": group.email_notified_at.isoformat() + "Z" if group.email_notified_at else None,
        "is_all_validated": is_all_validated,
        "validated_count": len(validated_participants),
        "participants_count": len(participants),
        "pending_validation_prenoms": [
            _participant_display_prenom(p, members_by_id) for p in pending_validation_participants
        ],
        "all_validated_at": group.all_validated_at.isoformat() + "Z" if group.all_validated_at else None,
        "all_validated_notified_at": (
            group.all_validated_notified_at.isoformat() + "Z" if group.all_validated_notified_at else None
        ),
        "my_is_validated": bool(my_part_out["is_validated"]) if my_part_out else True,
        "my_has_declared_expenses": bool(my_part_out["has_declared_expenses"]) if my_part_out else False,
        "my_needs_iban": bool(my_part_out["needs_iban_for_reimbursement"]) if my_part_out else False,
        "my_has_email": bool(my_part_out["has_email"]) if my_part_out else True,
        "validation_reminders_enabled": is_tricount_validation_reminders_enabled(),
        "created_at": group.created_at.isoformat() + "Z" if group.created_at else None,
        "can_delete": can_delete_group,
        "participants": participants_out,
        "external_guests": [p for p in participants_out if p["is_external"]],
        "settlements": settlements,
        "completed_settlements": completed_settlements,
        "my_debts": my_debts,
        "my_credits": my_credits,
        "my_pending_net_balance": round(my_pending_net_cents / 100.0, 2),
        "expenses": expenses_out,
        "total_expenses": round(total_expenses_cents / 100.0, 2),
        "expenses_count": sum(1 for e in expenses_out if e["entry_type"] == "expense"),
        "settlements_recorded_count": len(completed_settlements),
        "pending_transfers_count": total_pending_count,
        "is_balanced": total_pending_count == 0,
    }


def compute_tricount_state(
    db: Session,
    active_member_id: Optional[int] = None,
    selected_group_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Source unique de vérité (DRY) pour la page Tricount (/tricount) et Mr. Collins :
    - Liste complète des pots communs (`groups`) avec détail de chaque événement/séjour.
    - Séjours disponibles (`available_reservations`) pré-parsés avec associés & invités extérieurs.
    - Agrégat global `my_debts` / `my_credits` à travers tous les pots communs ouverts.
    - Rétro-compatibilité complète des champs racine (`settlements`, `expenses`, `members`, `active_member`).
    """
    _ensure_legacy_expenses_migrated(db)

    members = db.query(Member).order_by(Member.id.asc()).all()
    members_by_id: Dict[int, Member] = {m.id: m for m in members}

    groups_rows = (
        db.query(TricountGroup)
        .order_by(TricountGroup.created_at.desc(), TricountGroup.id.desc())
        .all()
    )

    groups_out: List[Dict[str, Any]] = []
    all_my_debts: List[Dict[str, Any]] = []
    all_my_credits: List[Dict[str, Any]] = []
    all_settlements: List[Dict[str, Any]] = []

    for g in groups_rows:
        gs = compute_group_state(
            db,
            g,
            active_member_id=active_member_id,
            include_invite_tokens=True,
            members_by_id=members_by_id,
        )
        groups_out.append(gs)
        all_my_debts.extend(gs["my_debts"])
        all_my_credits.extend(gs["my_credits"])
        all_settlements.extend(gs["settlements"])

    active_group = None
    if selected_group_id is not None:
        active_group = next((g for g in groups_out if g["id"] == int(selected_group_id)), None)
    if active_group is None and groups_out:
        # Privilégier le pot commun le plus récent non équilibré, sinon le plus récent
        active_group = next((g for g in groups_out if not g["is_balanced"]), groups_out[0])

    # Séjours confirmés récents & à venir (pour créer facilement un Tricount lié à un séjour)
    res_rows = (
        db.query(Reservation)
        .filter(Reservation.status == "Confirmée")
        .order_by(Reservation.start_date.desc(), Reservation.id.desc())
        .limit(25)
        .all()
    )
    available_reservations = []
    for r in res_rows:
        r_mids, r_guests = extract_reservation_participants(db, r, members_cache=members)
        available_reservations.append(
            {
                "id": r.id,
                "property_name": r.property_name or ("Le Presbytère" if r.property_id == 2 else "Rosings"),
                "label": _format_reservation_label(r),
                "user_name": r.user_name,
                "start_date": r.start_date,
                "end_date": r.end_date,
                "member_ids": r_mids,
                "member_prenoms": [clean_display_prenom(members_by_id[mid]) for mid in r_mids if mid in members_by_id],
                "external_guests": r_guests,
                "suggested_title": f"{r.property_name or 'Séjour'} ({r.start_date} → {r.end_date})"
                if r.start_date != r.end_date
                else f"{r.property_name or 'Séjour'} ({r.start_date})",
            }
        )

    members_out = []
    for m in members:
        iban_compact = (m.iban or "").strip() or None
        # Solde net sur le groupe actif (ou 0 si aucun groupe)
        active_bal = 0.0
        if active_group:
            p_match = next((p for p in active_group["participants"] if p["member_id"] == m.id), None)
            if p_match:
                active_bal = p_match["net_balance"]
        members_out.append(
            {
                "id": m.id,
                "prenom": clean_display_prenom(m),
                "name": clean_display_name(m),
                "iban_holder_name": (getattr(m, "iban_holder_name", None) or "").strip() or clean_display_name(m),
                "email": m.email,
                "iban": format_iban_display(iban_compact),
                "iban_compact": iban_compact,
                "has_iban": bool(iban_compact),
                "is_coordinator": bool(m.is_coordinator),
                "net_balance": active_bal,
            }
        )

    active_m_info = next((m for m in members_out if m["id"] == active_member_id), None)

    return {
        "groups": groups_out,
        "active_group_id": active_group["id"] if active_group else None,
        "active_group": active_group,
        "available_reservations": available_reservations,
        "members": members_out,
        "active_member": active_m_info,
        # Champs agrégés / rétro-compatibles pour Mr. Collins et la vue rapide
        "settlements": active_group["settlements"] if active_group else [],
        "completed_settlements": active_group["completed_settlements"] if active_group else [],
        "all_settlements": all_settlements,
        "my_debts": all_my_debts,
        "my_credits": all_my_credits,
        "expenses": active_group["expenses"] if active_group else [],
        "total_expenses": active_group["total_expenses"] if active_group else 0.0,
        "expenses_count": active_group["expenses_count"] if active_group else 0,
        "settlements_recorded_count": active_group["settlements_recorded_count"] if active_group else 0,
        "is_balanced": len(all_settlements) == 0,
    }


def create_tricount_group(
    db: Session,
    *,
    title: str,
    creator: Member,
    member_ids: Optional[List[int]] = None,
    external_guests: Optional[List[Dict[str, Any]]] = None,
    reservation_id: Optional[int] = None,
    description: Optional[str] = None,
    notify_by_email: bool = True,
    initial_expense: Optional[Dict[str, Any]] = None,
) -> Tuple[TricountGroup, Dict[str, Any]]:
    """
    Crée un pot commun (Tricount) lié à un séjour ou un événement, rattache automatiquement
    les associés SCI sélectionnés, génère un lien d'invitation cryptographique unique par
    personne extérieure, enregistre le cas échéant la dépense initiale du créateur (partagée
    entre tous les participants) et envoie un e-mail sobre aux associés concernés (si activé).
    """
    res_obj = None
    if reservation_id is not None:
        res_obj = db.query(Reservation).filter(Reservation.id == int(reservation_id)).first()
        if not res_obj:
            raise ValueError(f"Séjour #{reservation_id} introuvable.")

    clean_title = (title or "").strip()
    if not clean_title and res_obj:
        clean_title = _format_reservation_label(res_obj) or "Séjour au Domaine"
    if not clean_title:
        raise ValueError("Indiquez un nom pour ce pot commun (ex. Week-end de Pâques).")

    parsed_init_expense: Optional[Dict[str, Any]] = None
    if initial_expense is not None:
        raw_amt = initial_expense.get("amount")
        try:
            init_amt = round(float(raw_amt or 0.0), 2)
        except (ValueError, TypeError):
            raise ValueError("Le montant de la première dépense est invalide.")
        if init_amt <= 0:
            raise ValueError("Le montant de la première dépense doit être strictement supérieur à 0 €.")
        init_title = str(initial_expense.get("title") or "").strip()[:255] or "Première dépense"
        init_date = str(initial_expense.get("expense_date") or datetime.utcnow().strftime("%Y-%m-%d")).strip()[:10]
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", init_date):
            init_date = datetime.utcnow().strftime("%Y-%m-%d")
        parsed_init_expense = {
            "title": init_title,
            "amount": init_amt,
            "expense_date": init_date,
        }

    members = db.query(Member).order_by(Member.id.asc()).all()
    members_by_id = {m.id: m for m in members}

    selected_mids: List[int] = []
    if member_ids is not None:
        seen = set()
        for mid in member_ids:
            if int(mid) in members_by_id and int(mid) not in seen:
                seen.add(int(mid))
                selected_mids.append(int(mid))
    elif res_obj is not None:
        selected_mids, auto_guests = extract_reservation_participants(db, res_obj, members_cache=members)
        if external_guests is None and auto_guests:
            external_guests = [{"name": g} for g in auto_guests]

    # Si une première dépense est déclarée par le créateur, garantir sa présence comme payeur
    if parsed_init_expense is not None and creator.id in members_by_id and creator.id not in selected_mids:
        selected_mids.insert(0, creator.id)

    # S'assurer qu'au moins le créateur est inclus si aucun membre sélectionné
    if not selected_mids and not external_guests:
        selected_mids = [creator.id]

    clean_ext_guests: List[Dict[str, Optional[str]]] = []
    seen_ext_names = set()
    for g in (external_guests or []):
        if isinstance(g, str):
            g_name = g.strip()
            g_email = None
        elif isinstance(g, dict):
            g_name = str(g.get("name") or g.get("display_name") or "").strip()
            g_email = str(g.get("email") or "").strip() or None
        else:
            continue
        if not g_name:
            continue
        norm_g = _norm_token(g_name)
        if norm_g and norm_g not in seen_ext_names:
            seen_ext_names.add(norm_g)
            clean_ext_guests.append({"name": g_name[:120], "email": g_email[:255] if g_email else None})

    total_count = len(selected_mids) + len(clean_ext_guests)
    if total_count < 1:
        raise ValueError("Ajoutez au moins un participant au pot commun.")

    group_token = _generate_unique_invite_token(db)
    group = TricountGroup(
        title=clean_title[:255],
        description=(description or "").strip()[:1000] or None,
        reservation_id=res_obj.id if res_obj else None,
        created_by_member_id=creator.id,
        status="open",
        invite_token=group_token,
        created_at=datetime.utcnow(),
    )
    db.add(group)
    db.flush()

    created_parts: List[TricountParticipant] = []
    for mid in selected_mids:
        m = members_by_id[mid]
        p = TricountParticipant(
            group_id=group.id,
            member_id=m.id,
            display_name=clean_display_prenom(m),
            email=m.email,
            is_external=False,
            invite_token=None,
            created_at=datetime.utcnow(),
        )
        db.add(p)
        created_parts.append(p)

    for g in clean_ext_guests:
        token = _generate_unique_invite_token(db)
        p = TricountParticipant(
            group_id=group.id,
            member_id=None,
            display_name=g["name"],
            email=g["email"],
            is_external=True,
            invite_token=token,
            created_at=datetime.utcnow(),
        )
        db.add(p)
        created_parts.append(p)

    db.flush()

    if parsed_init_expense is not None:
        creator_part = next((p for p in created_parts if p.member_id == creator.id), None)
        if not creator_part:
            raise ValueError("Impossible d'associer la première dépense au créateur du pot commun.")
        all_pids = sorted(p.id for p in created_parts)
        legacy_mids = [p.member_id for p in created_parts if p.member_id is not None]
        init_entry = TricountExpense(
            group_id=group.id,
            title=parsed_init_expense["title"],
            amount=parsed_init_expense["amount"],
            expense_date=parsed_init_expense["expense_date"],
            paid_by_member_id=creator.id,
            paid_by_participant_id=creator_part.id,
            participants_json=json.dumps(legacy_mids),
            participant_ids_json=json.dumps(all_pids),
            entry_type="expense",
            reservation_id=res_obj.id if res_obj else None,
            created_by_member_id=creator.id,
            created_by_participant_id=creator_part.id,
            created_at=datetime.utcnow(),
        )
        db.add(init_entry)

    db.commit()
    db.refresh(group)

    email_result: Dict[str, Any] = {"sent": False, "recipients": []}
    if notify_by_email:
        # Notifier uniquement les autres associés SCI concernés (pour ne pas auto-notifier le créateur)
        other_members = [
            members_by_id[mid]
            for mid in selected_mids
            if mid != creator.id and members_by_id[mid].email
        ]
        if other_members:
            try:
                from .email_service import send_tricount_created_email

                to_emails = [m.email for m in other_members if m.email]
                recipient_names = [clean_display_prenom(m) for m in other_members]
                all_part_names = [clean_display_prenom(members_by_id[mid]) for mid in selected_mids] + [
                    g["name"] for g in clean_ext_guests
                ]
                res_mail = send_tricount_created_email(
                    to_email=to_emails,
                    group_title=group.title,
                    creator_name=clean_display_name(creator),
                    group_id=group.id,
                    stay_label=_format_reservation_label(res_obj),
                    participants_names=all_part_names,
                    external_guests_names=[g["name"] for g in clean_ext_guests],
                    recipient_names=recipient_names,
                    initial_expense=parsed_init_expense,
                )
                mail_status = res_mail.get("status") if isinstance(res_mail, dict) else None
                was_sent = mail_status in ("sent", "simulated")
                if was_sent:
                    group.email_notified_at = datetime.utcnow()
                    db.commit()
                else:
                    logger.warning(
                        f"[tricount] E-mail création pot commun #{group.id} non envoyé (status={mail_status})"
                    )
                email_result = {
                    "sent": was_sent,
                    "status": mail_status,
                    "recipients": recipient_names if was_sent else [],
                }
            except Exception as mail_exc:
                logger.warning(f"[tricount] E-mail création pot commun #{group.id} non bloquant : {mail_exc}")
                email_result = {"sent": False, "error": str(mail_exc), "recipients": []}

    return group, email_result


def add_participant_to_group(
    db: Session,
    *,
    group_id: int,
    member_id: Optional[int] = None,
    display_name: Optional[str] = None,
    email: Optional[str] = None,
    include_in_shared_expenses: bool = True,
) -> Tuple[TricountParticipant, int]:
    """
    Ajoute un participant (associé SCI ou personne extérieure) à un pot commun existant
    et rééquilibre automatiquement les dépenses déjà partagées entre tous si demandé.
    """
    group = db.query(TricountGroup).filter(TricountGroup.id == int(group_id)).first()
    if not group:
        raise LookupError(f"Pot commun #{group_id} introuvable.")

    ensure_group_invite_token(db, group, commit=False)
    existing = db.query(TricountParticipant).filter(TricountParticipant.group_id == group.id).all()
    old_all_pids = {p.id for p in existing}

    if member_id is not None:
        member = db.query(Member).filter(Member.id == int(member_id)).first()
        if not member:
            raise LookupError(f"Associé #{member_id} introuvable.")
        if any(p.member_id == member.id for p in existing):
            raise ValueError(f"{clean_display_prenom(member)} fait déjà partie de ce pot commun.")
        new_part = TricountParticipant(
            group_id=group.id,
            member_id=member.id,
            display_name=clean_display_prenom(member),
            email=member.email,
            is_external=False,
            invite_token=None,
            created_at=datetime.utcnow(),
        )
    else:
        clean_name = (display_name or "").strip()
        if not clean_name:
            raise ValueError("Indiquez le prénom ou nom de la personne extérieure.")
        norm_new = _norm_token(clean_name)
        for p in existing:
            if _norm_token(p.display_name) == norm_new:
                raise ValueError(f"« {clean_name} » fait déjà partie de ce pot commun.")
        token = _generate_unique_invite_token(db)
        new_part = TricountParticipant(
            group_id=group.id,
            member_id=None,
            display_name=clean_name[:120],
            email=(email or "").strip()[:255] or None,
            is_external=True,
            invite_token=token,
            created_at=datetime.utcnow(),
        )

    db.add(new_part)
    # L'ajout d'un nouveau participant rouvre l'état de validation globale tant qu'il n'a pas validé
    group.all_validated_at = None
    db.flush()

    rebalanced_count = 0
    if include_in_shared_expenses and old_all_pids:
        exp_rows = (
            db.query(TricountExpense)
            .filter(
                TricountExpense.group_id == group.id,
                TricountExpense.entry_type == "expense",
            )
            .all()
        )
        for exp in exp_rows:
            cur_pids = _parse_int_id_list(exp.participant_ids_json, old_all_pids)
            if cur_pids and set(cur_pids) == old_all_pids:
                updated_pids = sorted(set(cur_pids) | {new_part.id})
                exp.participant_ids_json = json.dumps(updated_pids)
                if new_part.member_id is not None:
                    cur_mids = _parse_int_id_list(exp.participants_json, {p.member_id for p in existing if p.member_id is not None})
                    exp.participants_json = json.dumps(sorted(set(cur_mids) | {new_part.member_id}))
                rebalanced_count += 1

    db.commit()
    db.refresh(new_part)
    return new_part, rebalanced_count


def add_external_guest_to_group(
    db: Session,
    *,
    group_id: int,
    display_name: str,
    email: Optional[str] = None,
    include_in_shared_expenses: bool = True,
) -> TricountParticipant:
    guest, _ = add_participant_to_group(
        db,
        group_id=group_id,
        display_name=display_name,
        email=email,
        include_in_shared_expenses=include_in_shared_expenses,
    )
    return guest


def remove_participant_from_group(
    db: Session,
    *,
    group_id: int,
    participant_id: int,
) -> Dict[str, Any]:
    """
    Supprime un participant (associé ou invité extérieur) d'un pot commun et rééquilibre
    automatiquement toutes les dépenses partagées entre les participants restants.
    """
    group = db.query(TricountGroup).filter(TricountGroup.id == int(group_id)).first()
    if not group:
        raise LookupError(f"Pot commun #{group_id} introuvable.")

    participants = db.query(TricountParticipant).filter(TricountParticipant.group_id == group.id).all()
    target = next((p for p in participants if p.id == int(participant_id)), None)
    if not target:
        raise LookupError(f"Participant #{participant_id} introuvable dans ce pot commun.")
    if len(participants) <= 1:
        raise ValueError("Impossible de retirer le dernier participant du pot commun.")

    valid_pids = {p.id for p in participants}
    target_name = target.display_name
    rows = db.query(TricountExpense).filter(TricountExpense.group_id == group.id).all()

    paid_expenses = [
        r for r in rows
        if (r.entry_type or "expense").lower() == "expense" and r.paid_by_participant_id == target.id
    ]
    if paid_expenses:
        raise ValueError(
            f"Impossible de retirer {target_name} car cette personne a payé {len(paid_expenses)} dépense(s) dans ce pot commun. Supprimez d'abord ses dépenses."
        )

    for r in rows:
        etype = (r.entry_type or "expense").lower()
        r_pids = _parse_int_id_list(r.participant_ids_json, valid_pids)
        if etype == "settlement":
            if r.paid_by_participant_id == target.id or target.id in r_pids:
                raise ValueError(
                    f"Impossible de retirer {target_name} car un remboursement enregistré ou en cours de confirmation concerne cette personne (annulez-le d'abord si nécessaire)."
                )
        elif etype == "expense" and target.id in r_pids and len(r_pids) <= 1:
            raise ValueError(
                f"Impossible de retirer {target_name} car la dépense « {r.title} » ne concerne que cette personne."
            )

    rebalanced_count = 0
    for r in rows:
        etype = (r.entry_type or "expense").lower()
        r_pids = _parse_int_id_list(r.participant_ids_json, valid_pids)
        if etype == "settlement_disputed":
            if r.paid_by_participant_id == target.id or target.id in r_pids:
                db.delete(r)
            continue
        if etype == "expense" and target.id in r_pids:
            next_pids = [pid for pid in r_pids if pid != target.id]
            r.participant_ids_json = json.dumps(next_pids)
            if target.member_id is not None:
                cur_mids = _parse_int_id_list(
                    r.participants_json,
                    {p.member_id for p in participants if p.member_id is not None},
                )
                r.participants_json = json.dumps([mid for mid in cur_mids if mid != target.member_id])
            rebalanced_count += 1

    summary = {
        "id": target.id,
        "group_id": group.id,
        "display_name": target_name,
        "is_external": bool(target.is_external),
        "rebalanced_expenses_count": rebalanced_count,
    }
    db.delete(target)
    db.commit()
    _finalize_group_validation_if_complete(db, group, send_email_if_newly_complete=True)
    return summary


def delete_tricount_group(db: Session, *, group_id: int, actor: Member) -> Dict[str, Any]:
    group = db.query(TricountGroup).filter(TricountGroup.id == int(group_id)).first()
    if not group:
        raise LookupError(f"Pot commun #{group_id} introuvable.")
    if not (actor.is_coordinator or (group.created_by_member_id and group.created_by_member_id == actor.id)):
        raise PermissionError("Seul le créateur ou un coordinateur peut supprimer ce pot commun.")
    summary = {"id": group.id, "title": group.title}
    db.delete(group)
    db.commit()
    return summary


def resolve_group_participant(
    db: Session,
    group_id: int,
    *,
    participant_id: Optional[int] = None,
    member_id: Optional[int] = None,
    name: Optional[str] = None,
) -> Optional[TricountParticipant]:
    parts = db.query(TricountParticipant).filter(TricountParticipant.group_id == int(group_id)).all()
    if participant_id is not None:
        for p in parts:
            if p.id == int(participant_id):
                return p
    if member_id is not None:
        for p in parts:
            if p.member_id == int(member_id):
                return p
    if name:
        norm = _norm_token(name)
        for p in parts:
            if _norm_token(p.display_name) == norm:
                return p
        # Fallback via résolution membre
        m = resolve_member_by_id_or_name(db, member_name=name)
        if m:
            for p in parts:
                if p.member_id == m.id:
                    return p
        for p in parts:
            pn = _norm_token(p.display_name)
            if pn and (norm.startswith(pn) or pn in norm):
                return p
    return None


def _resolve_target_group(db: Session, group_id: Optional[int]) -> TricountGroup:
    if group_id is not None:
        g = db.query(TricountGroup).filter(TricountGroup.id == int(group_id)).first()
        if not g:
            raise LookupError(f"Pot commun #{group_id} introuvable.")
        return g
    g = db.query(TricountGroup).order_by(TricountGroup.created_at.desc(), TricountGroup.id.desc()).first()
    if not g:
        raise ValueError("Aucun pot commun ouvert : créez d'abord un Tricount pour un séjour ou un événement.")
    return g


def create_tricount_expense(
    db: Session,
    *,
    title: str,
    amount: float,
    group_id: Optional[int] = None,
    paid_by_participant_id: Optional[int] = None,
    paid_by_member_id: Optional[int] = None,
    participant_ids: Optional[List[int]] = None,
    participant_member_ids: Optional[List[int]] = None,
    expense_date: Optional[str] = None,
    reservation_id: Optional[int] = None,
    created_by_member_id: Optional[int] = None,
    created_by_participant_id: Optional[int] = None,
) -> TricountExpense:
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("L'intitulé de la dépense est requis.")
    amt = round(float(amount or 0.0), 2)
    if amt <= 0:
        raise ValueError("Le montant doit être strictement supérieur à 0 €.")

    group = _resolve_target_group(db, group_id)
    group_parts = db.query(TricountParticipant).filter(TricountParticipant.group_id == group.id).all()
    parts_by_id = {p.id: p for p in group_parts}
    part_by_mid = {p.member_id: p for p in group_parts if p.member_id is not None}

    payer = None
    if paid_by_participant_id is not None and int(paid_by_participant_id) in parts_by_id:
        payer = parts_by_id[int(paid_by_participant_id)]
    elif paid_by_member_id is not None and int(paid_by_member_id) in part_by_mid:
        payer = part_by_mid[int(paid_by_member_id)]
    if not payer:
        raise ValueError("Le payeur doit faire partie des participants de ce pot commun.")

    resolved_pids: List[int] = []
    if participant_ids:
        for pid in participant_ids:
            if int(pid) in parts_by_id:
                resolved_pids.append(int(pid))
            elif int(pid) in part_by_mid:
                # Tolérance rétro-compatibilité si un client ancien envoie des member_ids
                resolved_pids.append(part_by_mid[int(pid)].id)
    elif participant_member_ids:
        for mid in participant_member_ids:
            if int(mid) in part_by_mid:
                resolved_pids.append(part_by_mid[int(mid)].id)

    clean_pids = sorted(set(resolved_pids))
    if not clean_pids:
        raise ValueError("Sélectionnez au moins un participant pour partager cette dépense.")

    date_str = (expense_date or datetime.utcnow().strftime("%Y-%m-%d")).strip()[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_str):
        date_str = datetime.utcnow().strftime("%Y-%m-%d")

    creator_pid = created_by_participant_id
    if creator_pid is None and created_by_member_id is not None and int(created_by_member_id) in part_by_mid:
        creator_pid = part_by_mid[int(created_by_member_id)].id

    legacy_mids = [parts_by_id[pid].member_id for pid in clean_pids if parts_by_id[pid].member_id is not None]

    entry = TricountExpense(
        group_id=group.id,
        title=clean_title[:255],
        amount=amt,
        expense_date=date_str,
        paid_by_member_id=payer.member_id,
        paid_by_participant_id=payer.id,
        participants_json=json.dumps(legacy_mids),
        participant_ids_json=json.dumps(clean_pids),
        entry_type="expense",
        reservation_id=int(reservation_id) if reservation_id else group.reservation_id,
        created_by_member_id=int(created_by_member_id) if created_by_member_id else payer.member_id,
        created_by_participant_id=creator_pid or payer.id,
        created_at=datetime.utcnow(),
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def create_tricount_settlement(
    db: Session,
    *,
    amount: float,
    group_id: Optional[int] = None,
    from_participant_id: Optional[int] = None,
    to_participant_id: Optional[int] = None,
    from_member_id: Optional[int] = None,
    to_member_id: Optional[int] = None,
    expense_date: Optional[str] = None,
    created_by_member_id: Optional[int] = None,
    created_by_participant_id: Optional[int] = None,
) -> TricountExpense:
    """
    Déclare ou confirme un remboursement dans un flux de double confirmation souple :
    - N'importe laquelle des deux personnes concernées (débiteur ou bénéficiaire) peut cliquer en premier.
    - La ligne disparaît aussitôt pour la personne qui a cliqué, mais reste visible pour la seconde
      afin qu'elle confirme la réception (ou signale que le remboursement n'a pas eu lieu).
    - Si un remboursement identique en attente de la seconde confirmation existe déjà, l'appel
      complète de manière idempotente la confirmation manquante au lieu de créer un doublon.
    """
    amt = round(float(amount or 0.0), 2)
    if amt <= 0:
        raise ValueError("Le montant du remboursement doit être strictement supérieur à 0 €.")

    group = _resolve_target_group(db, group_id)
    group_parts = db.query(TricountParticipant).filter(TricountParticipant.group_id == group.id).all()
    if any(p.expenses_validated_at is None for p in group_parts):
        raise ValueError(
            "Ce Tricount est encore en cours de validation par tous les participants : les remboursements seront débloqués dès que tout le monde aura validé ses dépenses."
        )
    parts_by_id = {p.id: p for p in group_parts}
    part_by_mid = {p.member_id: p for p in group_parts if p.member_id is not None}

    from_p = (
        parts_by_id.get(int(from_participant_id))
        if from_participant_id is not None
        else (part_by_mid.get(int(from_member_id)) if from_member_id is not None else None)
    )
    to_p = (
        parts_by_id.get(int(to_participant_id))
        if to_participant_id is not None
        else (part_by_mid.get(int(to_member_id)) if to_member_id is not None else None)
    )
    if not from_p or not to_p:
        raise ValueError("Participant introuvable dans ce pot commun pour ce remboursement.")
    if from_p.id == to_p.id:
        raise ValueError("Le débiteur et le bénéficiaire d'un remboursement doivent être différents.")

    actor_pid = created_by_participant_id
    if actor_pid is None and created_by_member_id is not None and int(created_by_member_id) in part_by_mid:
        actor_pid = part_by_mid[int(created_by_member_id)].id
    if actor_pid not in (from_p.id, to_p.id):
        raise PermissionError(
            "Seules les deux personnes concernées par ce remboursement peuvent le marquer comme effectué."
        )

    now = datetime.utcnow()
    amt_cents = int(round(amt * 100))

    # Vérifier s'il existe déjà un remboursement en attente de la 2e confirmation pour cette paire/montant
    existing_settlements = (
        db.query(TricountExpense)
        .filter(
            TricountExpense.group_id == group.id,
            TricountExpense.entry_type == "settlement",
            TricountExpense.paid_by_participant_id == from_p.id,
        )
        .all()
    )
    for ex in existing_settlements:
        ex_pids = _parse_int_id_list(ex.participant_ids_json, set(parts_by_id.keys()))
        if ex_pids == [to_p.id] and abs(int(round(float(ex.amount or 0.0) * 100)) - amt_cents) <= 1:
            if actor_pid == from_p.id and ex.debtor_confirmed_at is None:
                ex.debtor_confirmed_at = now
                db.commit()
                db.refresh(ex)
                return ex
            if actor_pid == to_p.id and ex.creditor_confirmed_at is None:
                ex.creditor_confirmed_at = now
                db.commit()
                db.refresh(ex)
                return ex
            if (actor_pid == from_p.id and ex.debtor_confirmed_at is not None) or (
                actor_pid == to_p.id and ex.creditor_confirmed_at is not None
            ):
                return ex

    # Purger d'éventuelles anciennes alertes de contestation sur cette paire
    old_disputes = (
        db.query(TricountExpense)
        .filter(
            TricountExpense.group_id == group.id,
            TricountExpense.entry_type == "settlement_disputed",
            TricountExpense.paid_by_participant_id == from_p.id,
        )
        .all()
    )
    for disp in old_disputes:
        d_pids = _parse_int_id_list(disp.participant_ids_json, set(parts_by_id.keys()))
        if d_pids == [to_p.id]:
            db.delete(disp)

    date_str = (expense_date or now.strftime("%Y-%m-%d")).strip()[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_str):
        date_str = now.strftime("%Y-%m-%d")

    entry = TricountExpense(
        group_id=group.id,
        title=f"Remboursement {from_p.display_name} → {to_p.display_name}",
        amount=amt,
        expense_date=date_str,
        paid_by_member_id=from_p.member_id,
        paid_by_participant_id=from_p.id,
        participants_json=json.dumps([to_p.member_id] if to_p.member_id is not None else []),
        participant_ids_json=json.dumps([to_p.id]),
        entry_type="settlement",
        reservation_id=group.reservation_id,
        created_by_member_id=int(created_by_member_id) if created_by_member_id else from_p.member_id,
        created_by_participant_id=actor_pid,
        debtor_confirmed_at=now if actor_pid == from_p.id else None,
        creditor_confirmed_at=now if actor_pid == to_p.id else None,
        created_at=now,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def confirm_tricount_settlement(
    db: Session,
    *,
    entry_id: int,
    actor_member: Optional[Member] = None,
    actor_participant: Optional[TricountParticipant] = None,
) -> TricountExpense:
    """Confirme un remboursement déjà marqué par l'autre personne (double confirmation)."""
    entry = db.query(TricountExpense).filter(TricountExpense.id == int(entry_id)).first()
    if not entry or (entry.entry_type or "").lower() != "settlement":
        raise LookupError(f"Remboursement #{entry_id} introuvable ou déjà réouvert.")

    group_parts = db.query(TricountParticipant).filter(TricountParticipant.group_id == entry.group_id).all()
    parts_by_id = {p.id: p for p in group_parts}
    part_by_mid = {p.member_id: p for p in group_parts if p.member_id is not None}

    actor_pid = None
    if actor_participant is not None:
        if actor_participant.group_id != entry.group_id:
            raise PermissionError("Accès refusé à un autre pot commun.")
        actor_pid = actor_participant.id
    elif actor_member is not None and actor_member.id in part_by_mid:
        actor_pid = part_by_mid[actor_member.id].id

    from_pid = entry.paid_by_participant_id
    target_pids = _parse_int_id_list(entry.participant_ids_json, set(parts_by_id.keys()))
    to_pid = target_pids[0] if len(target_pids) == 1 else None
    if actor_pid is None or actor_pid not in (from_pid, to_pid):
        raise PermissionError("Vous ne pouvez confirmer que les remboursements qui vous concernent.")

    now = datetime.utcnow()
    if actor_pid == from_pid:
        entry.debtor_confirmed_at = entry.debtor_confirmed_at or now
    elif actor_pid == to_pid:
        entry.creditor_confirmed_at = entry.creditor_confirmed_at or now
    db.commit()
    db.refresh(entry)
    return entry


def dispute_tricount_settlement(
    db: Session,
    *,
    entry_id: int,
    actor_member: Optional[Member] = None,
    actor_participant: Optional[TricountParticipant] = None,
) -> Dict[str, Any]:
    """
    Contestation par le bénéficiaire (« Non, le remboursement n'a pas eu lieu ») :
    - Réouvre immédiatement la dette chez le débiteur (avec bandeau explicite).
    - Crée une notification in-app (si associé SCI) et envoie un e-mail au débiteur avec l'IBAN
      du bénéficiaire pour lui demander de procéder au règlement.
    """
    entry = db.query(TricountExpense).filter(TricountExpense.id == int(entry_id)).first()
    if not entry or (entry.entry_type or "").lower() != "settlement":
        raise LookupError(f"Remboursement #{entry_id} introuvable ou déjà réouvert.")

    group = db.query(TricountGroup).filter(TricountGroup.id == entry.group_id).first()
    if not group:
        raise LookupError("Pot commun introuvable.")
    group_token = ensure_group_invite_token(db, group, commit=False)

    members = db.query(Member).order_by(Member.id.asc()).all()
    members_by_id = {m.id: m for m in members}
    group_parts = db.query(TricountParticipant).filter(TricountParticipant.group_id == group.id).all()
    parts_by_id = {p.id: p for p in group_parts}
    part_by_mid = {p.member_id: p for p in group_parts if p.member_id is not None}

    actor_pid = None
    if actor_participant is not None:
        if actor_participant.group_id != entry.group_id:
            raise PermissionError("Accès refusé à un autre pot commun.")
        actor_pid = actor_participant.id
    elif actor_member is not None and actor_member.id in part_by_mid:
        actor_pid = part_by_mid[actor_member.id].id

    from_p = parts_by_id.get(entry.paid_by_participant_id)
    target_pids = _parse_int_id_list(entry.participant_ids_json, set(parts_by_id.keys()))
    to_p = parts_by_id.get(target_pids[0]) if len(target_pids) == 1 else None
    if not from_p or not to_p:
        raise LookupError("Participants introuvables pour ce remboursement.")
    if actor_pid != to_p.id:
        raise PermissionError(
            "Seule la personne censée recevoir le remboursement peut indiquer qu'il n'a pas eu lieu."
        )

    now = datetime.utcnow()
    amount_val = round(float(entry.amount or 0.0), 2)
    from_prenom = _participant_display_prenom(from_p, members_by_id)
    to_prenom = _participant_display_prenom(to_p, members_by_id)
    to_name = _participant_display_name(to_p, members_by_id)
    to_iban_formatted = format_iban_display(_participant_live_iban(to_p, members_by_id))

    entry.entry_type = "settlement_disputed"
    entry.disputed_at = now
    entry.disputed_by_participant_id = to_p.id
    entry.debtor_confirmed_at = None
    entry.creditor_confirmed_at = None

    # Notification in-app dans la cloche du portail si le débiteur est un associé SCI
    if from_p.member_id is not None:
        amt_fr = f"{amount_val:,.2f}".replace(",", " ").replace(".", ",") + " €"
        db.add(
            Notification(
                member_id=from_p.member_id,
                title=f"Remboursement non reçu ({group.title})",
                description=(
                    f"{to_prenom} a indiqué ne pas avoir reçu votre remboursement de {amt_fr} "
                    f"sur le Tricount « {group.title} ». Le virement est de nouveau affiché dans vos comptes."
                ),
                type="alert",
                link_path=f"/tricount?group={group.id}",
                link_id=str(group.id),
                created_at=now,
            )
        )

    db.commit()

    debtor_email = None
    if not from_p.is_external and from_p.member_id and from_p.member_id in members_by_id:
        debtor_email = (members_by_id[from_p.member_id].email or "").strip() or None
    elif from_p.email:
        debtor_email = (from_p.email or "").strip() or None

    action_url = (
        f"{APP_BASE_URL}/tricount/invite/{group_token}"
        if from_p.is_external
        else f"{APP_BASE_URL}/tricount?group={group.id}"
    )

    email_sent = False
    email_status = "no_email"
    if debtor_email:
        try:
            from .email_service import send_tricount_settlement_disputed_email

            mail_res = send_tricount_settlement_disputed_email(
                to_email=debtor_email,
                debtor_name=from_prenom,
                creditor_name=to_name,
                group_title=group.title,
                group_id=group.id,
                amount=amount_val,
                creditor_iban=to_iban_formatted,
                action_url=action_url,
            )
            email_status = mail_res.get("status") if isinstance(mail_res, dict) else "unknown"
            email_sent = email_status in ("sent", "simulated")
        except Exception as mail_exc:
            logger.warning(f"[tricount] Échec e-mail contestation remboursement #{entry.id} : {mail_exc}")
            email_status = f"error: {mail_exc}"

    return {
        "entry_id": entry.id,
        "group_id": group.id,
        "from_prenom": from_prenom,
        "to_prenom": to_prenom,
        "amount": amount_val,
        "debtor_has_email": bool(debtor_email),
        "email_sent": email_sent,
        "email_status": email_status,
    }


def delete_tricount_entry(
    db: Session,
    *,
    entry_id: int,
    actor: Optional[Member] = None,
    actor_participant: Optional[TricountParticipant] = None,
) -> Dict[str, Any]:
    entry = db.query(TricountExpense).filter(TricountExpense.id == int(entry_id)).first()
    if not entry:
        raise LookupError(f"Écriture #{entry_id} introuvable.")

    if actor is not None:
        is_allowed = (
            bool(actor.is_coordinator)
            or actor.id in (entry.paid_by_member_id, entry.created_by_member_id)
        )
        if not is_allowed and (entry.entry_type or "").lower() == "settlement":
            # Le bénéficiaire d'un remboursement peut aussi basculer son statut en « Pas encore fait »
            part = (
                db.query(TricountParticipant)
                .filter(
                    TricountParticipant.group_id == entry.group_id,
                    TricountParticipant.member_id == actor.id,
                )
                .first()
            )
            if part and entry.participant_ids_json:
                try:
                    if part.id in json.loads(entry.participant_ids_json):
                        is_allowed = True
                except (ValueError, TypeError):
                    pass
    elif actor_participant is not None:
        if entry.group_id != actor_participant.group_id:
            raise PermissionError("Accès refusé à un autre pot commun.")
        is_allowed = actor_participant.id in (entry.paid_by_participant_id, entry.created_by_participant_id)
        if not is_allowed and (entry.entry_type or "").lower() == "settlement" and entry.participant_ids_json:
            try:
                if actor_participant.id in json.loads(entry.participant_ids_json):
                    is_allowed = True
            except (ValueError, TypeError):
                pass
    else:
        is_allowed = False

    if not is_allowed:
        raise PermissionError("Vous n'avez pas l'autorisation de modifier ou supprimer cette écriture.")

    summary = {"id": entry.id, "group_id": entry.group_id, "title": entry.title, "amount": entry.amount}
    db.delete(entry)
    db.commit()
    return summary


def update_member_iban(
    db: Session,
    member: Member,
    raw_iban: Optional[str],
    holder_name: Any = _UNSET,
) -> Optional[str]:
    clean_iban = normalize_and_validate_iban(raw_iban)
    member.iban = clean_iban
    if holder_name is not _UNSET:
        member.iban_holder_name = normalize_holder_name(holder_name)
    db.commit()
    db.refresh(member)
    return format_iban_display(clean_iban)


def update_participant_iban(
    db: Session,
    participant: TricountParticipant,
    raw_iban: Optional[str],
    holder_name: Any = _UNSET,
) -> Optional[str]:
    clean_iban = normalize_and_validate_iban(raw_iban)
    clean_holder = normalize_holder_name(holder_name) if holder_name is not _UNSET else _UNSET
    if not participant.is_external and participant.member_id:
        m = db.query(Member).filter(Member.id == participant.member_id).first()
        if m:
            m.iban = clean_iban
            if clean_holder is not _UNSET:
                m.iban_holder_name = clean_holder
    participant.iban = clean_iban
    if clean_holder is not _UNSET:
        participant.iban_holder_name = clean_holder
    db.commit()
    db.refresh(participant)
    return format_iban_display(clean_iban)


def update_participant_profile(
    db: Session,
    participant: TricountParticipant,
    *,
    email: Any = _UNSET,
    holder_name: Any = _UNSET,
    iban: Any = _UNSET,
    commit: bool = True,
) -> TricountParticipant:
    """Met à jour de façon atomique l'e-mail, le nom/prénom du titulaire et/ou l'IBAN d'un participant."""
    member = None
    if not participant.is_external and participant.member_id:
        member = db.query(Member).filter(Member.id == participant.member_id).first()

    if email is not _UNSET:
        clean_email = normalize_and_validate_email(email)
        participant.email = clean_email
        if member is not None and clean_email and not (member.email or "").strip():
            member.email = clean_email

    if holder_name is not _UNSET:
        clean_holder = normalize_holder_name(holder_name)
        participant.iban_holder_name = clean_holder
        if member is not None:
            member.iban_holder_name = clean_holder

    if iban is not _UNSET:
        clean_iban = normalize_and_validate_iban(iban)
        participant.iban = clean_iban
        if member is not None:
            member.iban = clean_iban

    if commit:
        db.commit()
        db.refresh(participant)
    else:
        db.flush()
    return participant


def _finalize_group_validation_if_complete(
    db: Session,
    group: TricountGroup,
    *,
    send_email_if_newly_complete: bool = True,
) -> Dict[str, Any]:
    """
    Vérifie si 100 % des participants d'un Tricount ont validé leurs dépenses.
    Si oui, renseigne `all_validated_at` et envoie (une seule fois) l'e-mail général de
    validation complète récapitulant qui doit combien à qui (associés SCI + invités extérieurs
    ayant renseigné leur e-mail).
    """
    parts = db.query(TricountParticipant).filter(TricountParticipant.group_id == group.id).all()
    validated_count = sum(1 for p in parts if p.expenses_validated_at is not None)
    total_count = len(parts)
    is_all_validated = total_count > 0 and validated_count == total_count

    if not is_all_validated:
        if group.all_validated_at is not None:
            group.all_validated_at = None
            db.commit()
        return {
            "all_validated": False,
            "validated_count": validated_count,
            "total_count": total_count,
            "email_sent": False,
            "email_recipients": [],
        }

    now = datetime.utcnow()
    if group.all_validated_at is None:
        group.all_validated_at = now
        db.commit()
        db.refresh(group)

    email_sent = False
    emailed_names: List[str] = []
    if send_email_if_newly_complete and group.all_validated_notified_at is None:
        members = db.query(Member).order_by(Member.id.asc()).all()
        members_by_id = {m.id: m for m in members}
        group_state = compute_group_state(
            db,
            group,
            include_invite_tokens=True,
            members_by_id=members_by_id,
        )
        group_token = ensure_group_invite_token(db, group, commit=True)
        member_emails: List[str] = []
        guest_emails: List[str] = []
        seen_emails: Set[str] = set()
        for p in parts:
            addr = _participant_live_email(p, members_by_id)
            if not addr:
                continue
            low = addr.lower()
            if low in seen_emails:
                continue
            seen_emails.add(low)
            emailed_names.append(_participant_display_prenom(p, members_by_id))
            if p.is_external:
                guest_emails.append(addr)
            else:
                member_emails.append(addr)

        try:
            from .email_service import send_tricount_validated_email

            sent_any = False
            if member_emails:
                res_m = send_tricount_validated_email(
                    to_email=member_emails,
                    group_title=group.title,
                    group_id=group.id,
                    settlements=group_state.get("settlements") or [],
                    total_expenses=float(group_state.get("total_expenses") or 0.0),
                    stay_label=group_state.get("reservation_label"),
                    action_url=f"{APP_BASE_URL}/tricount?group={group.id}",
                )
                if isinstance(res_m, dict) and res_m.get("status") in ("sent", "simulated"):
                    sent_any = True

            if guest_emails:
                res_g = send_tricount_validated_email(
                    to_email=guest_emails,
                    group_title=group.title,
                    group_id=group.id,
                    settlements=group_state.get("settlements") or [],
                    total_expenses=float(group_state.get("total_expenses") or 0.0),
                    stay_label=group_state.get("reservation_label"),
                    action_url=f"{APP_BASE_URL}/tricount/invite/{group_token}",
                    extra_allowed_recipients=set(guest_emails),
                )
                if isinstance(res_g, dict) and res_g.get("status") in ("sent", "simulated"):
                    sent_any = True

            if sent_any:
                group.all_validated_notified_at = datetime.utcnow()
                db.commit()
                email_sent = True
        except Exception as mail_exc:
            logger.warning(f"[tricount] Échec e-mail validation globale pot commun #{group.id} : {mail_exc}")

    return {
        "all_validated": True,
        "validated_count": validated_count,
        "total_count": total_count,
        "email_sent": email_sent,
        "email_recipients": emailed_names if email_sent else [],
    }


def validate_participant_expenses(
    db: Session,
    *,
    group_id: int,
    actor_member: Optional[Member] = None,
    actor_participant: Optional[TricountParticipant] = None,
    email: Any = _UNSET,
    holder_name: Any = _UNSET,
    iban: Any = _UNSET,
    send_validation_email: bool = True,
) -> Dict[str, Any]:
    """
    Valide la déclaration de dépenses d'un participant (soit après avoir saisi ses dépenses,
    soit via « Je n'ai rien dépensé pour ce séjour »), enregistre facultativement son e-mail,
    son nom/prénom de titulaire et son IBAN, puis déclenche l'e-mail général si 100 % des
    participants du pot commun ont validé.
    """
    group = db.query(TricountGroup).filter(TricountGroup.id == int(group_id)).first()
    if not group:
        raise LookupError(f"Pot commun #{group_id} introuvable.")

    participant = actor_participant
    if participant is None and actor_member is not None:
        participant = (
            db.query(TricountParticipant)
            .filter(
                TricountParticipant.group_id == group.id,
                TricountParticipant.member_id == actor_member.id,
            )
            .first()
        )
    if participant is None or participant.group_id != group.id:
        raise LookupError("Vous ne faites pas partie des participants de ce pot commun.")

    update_participant_profile(
        db,
        participant,
        email=email,
        holder_name=holder_name,
        iban=iban,
        commit=False,
    )
    if participant.expenses_validated_at is None:
        participant.expenses_validated_at = datetime.utcnow()
    db.commit()
    db.refresh(participant)

    return _finalize_group_validation_if_complete(
        db,
        group,
        send_email_if_newly_complete=send_validation_email,
    )


def dispatch_tricount_validation_reminders(
    db: Session,
    *,
    dry_run: Optional[bool] = None,
    interval_days: int = 3,
) -> Dict[str, Any]:
    """
    Système de rappel automatique tous les 3 jours pour les participants n'ayant pas encore
    validé leurs dépenses sur un Tricount ouvert (associés SCI + invités ayant saisi leur e-mail).

    GARDE-FOU CRITIQUE (directive d'Henri du 31/12/2026) :
    Tant que `is_tricount_validation_reminders_enabled()` est False (défaut en production),
    cette fonction bascule systématiquement en mode `dry_run=True` : 0 e-mail envoyé, 0 écriture BDD.
    """
    from .email_service import (
        is_tricount_validation_reminders_enabled,
        send_tricount_validation_reminder_email,
    )

    reminders_enabled = is_tricount_validation_reminders_enabled()
    effective_dry_run = True if (dry_run is True or not reminders_enabled) else False
    now = datetime.utcnow()
    min_delta = timedelta(days=max(1, int(interval_days)))

    members = db.query(Member).order_by(Member.id.asc()).all()
    members_by_id = {m.id: m for m in members}

    open_groups = (
        db.query(TricountGroup)
        .filter(TricountGroup.status == "open")
        .order_by(TricountGroup.created_at.desc())
        .all()
    )

    eligible_preview: List[Dict[str, Any]] = []
    sent_items: List[Dict[str, Any]] = []
    skipped_too_recent: List[Dict[str, Any]] = []
    skipped_no_email: List[Dict[str, Any]] = []

    for group in open_groups:
        parts = (
            db.query(TricountParticipant)
            .filter(TricountParticipant.group_id == group.id)
            .order_by(TricountParticipant.id.asc())
            .all()
        )
        if not parts:
            continue
        validated_count = sum(1 for p in parts if p.expenses_validated_at is not None)
        total_count = len(parts)
        if validated_count >= total_count:
            continue

        res_obj = db.query(Reservation).filter(Reservation.id == group.reservation_id).first() if group.reservation_id else None
        stay_label = _format_reservation_label(res_obj)
        group_token = group.invite_token or ensure_group_invite_token(db, group, commit=not effective_dry_run)

        for p in parts:
            if p.expenses_validated_at is not None:
                continue
            prenom = _participant_display_prenom(p, members_by_id)
            addr = _participant_live_email(p, members_by_id)
            if not addr:
                skipped_no_email.append(
                    {
                        "group_id": group.id,
                        "group_title": group.title,
                        "participant_id": p.id,
                        "prenom": prenom,
                        "is_external": bool(p.is_external),
                    }
                )
                continue

            ref_dt = p.last_validation_reminder_at or p.created_at or group.created_at or now
            elapsed = now - ref_dt
            if elapsed < min_delta:
                skipped_too_recent.append(
                    {
                        "group_id": group.id,
                        "group_title": group.title,
                        "participant_id": p.id,
                        "prenom": prenom,
                        "email": addr,
                        "hours_since_ref": round(elapsed.total_seconds() / 3600.0, 1),
                    }
                )
                continue

            action_url = (
                f"{APP_BASE_URL}/tricount/invite/{group_token}"
                if p.is_external
                else f"{APP_BASE_URL}/tricount?group={group.id}"
            )
            item = {
                "group_id": group.id,
                "group_title": group.title,
                "participant_id": p.id,
                "prenom": prenom,
                "is_external": bool(p.is_external),
                "email": addr,
                "validated_count": validated_count,
                "total_count": total_count,
                "action_url": action_url,
            }
            eligible_preview.append(item)

            if not effective_dry_run:
                res_mail = send_tricount_validation_reminder_email(
                    to_email=addr,
                    recipient_name=prenom,
                    group_title=group.title,
                    group_id=group.id,
                    validated_count=validated_count,
                    total_count=total_count,
                    stay_label=stay_label,
                    action_url=action_url,
                    extra_allowed_recipients={addr} if p.is_external else None,
                )
                mail_status = res_mail.get("status") if isinstance(res_mail, dict) else "unknown"
                if mail_status in ("sent", "simulated"):
                    p.last_validation_reminder_at = now
                    db.commit()
                    sent_items.append({**item, "mail_status": mail_status})

    return {
        "reminders_enabled": reminders_enabled,
        "dry_run": effective_dry_run,
        "interval_days": max(1, int(interval_days)),
        "eligible_count": len(eligible_preview),
        "sent_count": len(sent_items),
        "eligible": eligible_preview,
        "sent": sent_items,
        "skipped_too_recent_count": len(skipped_too_recent),
        "skipped_no_email_count": len(skipped_no_email),
    }


def resolve_invite_group_or_guest(
    db: Session,
    token: str,
    participant_id: Optional[int] = None,
) -> Tuple[str, TricountGroup, Optional[TricountParticipant], List[TricountParticipant]]:
    """
    Résout un lien d'invitation Tricount :
    1. En priorité, le lien d'invitation unique partagé du pot commun (`TricountGroup.invite_token`) :
       retourne la liste des invités extérieurs disponibles et, si `participant_id` est fourni,
       l'invité sélectionné.
    2. En rétro-compatibilité, un ancien lien individuel (`TricountParticipant.invite_token`).
    """
    clean_tok = (token or "").strip()
    if not clean_tok:
        raise LookupError("Lien d'invitation invalide.")

    group = db.query(TricountGroup).filter(TricountGroup.invite_token == clean_tok).first()
    if group:
        ext_guests = (
            db.query(TricountParticipant)
            .filter(
                TricountParticipant.group_id == group.id,
                TricountParticipant.is_external.is_(True),
            )
            .order_by(TricountParticipant.id.asc())
            .all()
        )
        matched_guest = None
        if participant_id is not None:
            matched_guest = next((g for g in ext_guests if g.id == int(participant_id)), None)
        return "shared", group, matched_guest, ext_guests

    # Fallback rétro-compatibilité pour un ancien lien individuel
    part = (
        db.query(TricountParticipant)
        .filter(
            TricountParticipant.invite_token == clean_tok,
            TricountParticipant.is_external.is_(True),
        )
        .first()
    )
    if not part:
        raise LookupError("Ce lien d'invitation est invalide ou a expiré.")
    group = db.query(TricountGroup).filter(TricountGroup.id == part.group_id).first()
    if not group:
        raise LookupError("Le pot commun associé à ce lien n'existe plus.")
    ensure_group_invite_token(db, group, commit=True)
    ext_guests = (
        db.query(TricountParticipant)
        .filter(
            TricountParticipant.group_id == group.id,
            TricountParticipant.is_external.is_(True),
        )
        .order_by(TricountParticipant.id.asc())
        .all()
    )
    return "individual", group, part, ext_guests


def resolve_invite_token(
    db: Session,
    token: str,
    participant_id: Optional[int] = None,
) -> Tuple[TricountParticipant, TricountGroup]:
    _, group, guest, _ = resolve_invite_group_or_guest(db, token, participant_id=participant_id)
    if guest is None:
        raise ValueError("Sélectionnez d'abord qui vous êtes parmi la liste des invités.")
    return guest, group


def compute_invite_view_state(
    db: Session,
    token: str,
    participant_id: Optional[int] = None,
) -> Dict[str, Any]:
    mode, group, guest, ext_guests = resolve_invite_group_or_guest(db, token, participant_id=participant_id)
    choices = [
        {
            "id": g.id,
            "prenom": (g.display_name or "Invité").strip(),
            "display_name": (g.display_name or "Invité").strip(),
            "has_iban": bool((g.iban or "").strip()),
            "is_validated": bool(g.expenses_validated_at is not None),
        }
        for g in ext_guests
    ]

    if guest is None:
        res_obj = db.query(Reservation).filter(Reservation.id == group.reservation_id).first() if group.reservation_id else None
        all_parts_count = db.query(TricountParticipant.id).filter(TricountParticipant.group_id == group.id).count()
        return {
            "mode": "select_identity",
            "is_shared_link": True,
            "group_summary": {
                "id": group.id,
                "title": group.title,
                "description": group.description,
                "reservation_label": _format_reservation_label(res_obj),
                "stay_period_label": _format_stay_context_sentence(res_obj, group.title),
                "participants_count": all_parts_count,
            },
            "choices": choices,
            "guest": None,
            "group": None,
        }

    group_state = compute_group_state(
        db,
        group,
        active_participant_id=guest.id,
        include_invite_tokens=False,
    )
    guest_info = next((p for p in group_state["participants"] if p["id"] == guest.id), None)
    return {
        "mode": "workspace",
        "is_shared_link": mode == "shared",
        "guest": guest_info,
        "group": group_state,
        "choices": choices,
    }
