import json
import logging
import os
import re
import secrets
import unicodedata
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from ..models import Member, Reservation, TricountExpense, TricountGroup, TricountParticipant

logger = logging.getLogger("sci_api")

APP_BASE_URL = os.environ.get("APP_BASE_URL", "https://hellenvilliers.henri-jamet.com").rstrip("/")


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
    for _ in range(10):
        candidate = secrets.token_urlsafe(24)
        exists = db.query(TricountParticipant.id).filter(TricountParticipant.invite_token == candidate).first()
        if not exists:
            return candidate
    raise RuntimeError("Impossible de générer un jeton d'invitation unique.")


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


def _participant_display_prenom(p: TricountParticipant, members_by_id: Dict[int, Member]) -> str:
    if not p.is_external and p.member_id and p.member_id in members_by_id:
        return clean_display_prenom(members_by_id[p.member_id])
    return (p.display_name or "Invité").strip()


def _participant_display_name(p: TricountParticipant, members_by_id: Dict[int, Member]) -> str:
    if not p.is_external and p.member_id and p.member_id in members_by_id:
        return clean_display_name(members_by_id[p.member_id])
    return (p.display_name or "Invité").strip()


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
            completed_settlements.append(
                {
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
                    "to_prenom": _participant_display_prenom(target_p, members_by_id),
                    "to_name": _participant_display_name(target_p, members_by_id),
                    "to_is_external": bool(target_p.is_external),
                    "amount": round(amount_cents / 100.0, 2),
                    "expense_date": row.expense_date,
                    "is_done": True,
                    "can_undo": can_delete,
                }
            )

    # Algorithme glouton de simplification des dettes
    debtors: List[List[int]] = []
    creditors: List[List[int]] = []
    for pid, bal in balance_cents.items():
        if bal < 0:
            debtors.append([pid, -bal])
        elif bal > 0:
            creditors.append([pid, bal])

    debtors.sort(key=lambda x: (-x[1], x[0]))
    creditors.sort(key=lambda x: (-x[1], x[0]))

    settlements: List[Dict[str, Any]] = []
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
            can_mark_done = bool(
                is_coordinator
                or (resolved_active_pid is not None and resolved_active_pid in (from_p.id, to_p.id))
            )
            settlements.append(
                {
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
                    "to_is_external": bool(to_p.is_external),
                    "amount": round(transfer_cents / 100.0, 2),
                    "to_iban": format_iban_display(to_iban_compact),
                    "to_iban_compact": to_iban_compact,
                    "has_to_iban": bool(to_iban_compact),
                    "is_done": False,
                    "can_mark_done": can_mark_done,
                }
            )
        debtors[i_d][1] -= transfer_cents
        creditors[i_c][1] -= transfer_cents
        if debtors[i_d][1] == 0:
            i_d += 1
        if creditors[i_c][1] == 0:
            i_c += 1

    participants_out = []
    for p in participants:
        iban_compact = _participant_live_iban(p, members_by_id)
        expose_token = bool(
            p.is_external
            and p.invite_token
            and (include_invite_tokens or (resolved_active_pid is not None and p.id == resolved_active_pid))
        )
        participants_out.append(
            {
                "id": p.id,
                "group_id": group.id,
                "member_id": p.member_id,
                "display_name": _participant_display_prenom(p, members_by_id),
                "prenom": _participant_display_prenom(p, members_by_id),
                "name": _participant_display_name(p, members_by_id),
                "email": p.email if include_invite_tokens else None,
                "is_external": bool(p.is_external),
                "invite_token": p.invite_token if expose_token else None,
                "invite_url": f"{APP_BASE_URL}/tricount/invite/{p.invite_token}" if expose_token else None,
                "iban": format_iban_display(iban_compact),
                "iban_compact": iban_compact,
                "has_iban": bool(iban_compact),
                "net_balance": round(balance_cents[p.id] / 100.0, 2),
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

    return {
        "id": group.id,
        "title": group.title,
        "description": group.description,
        "status": group.status or "open",
        "reservation_id": group.reservation_id,
        "reservation_label": _format_reservation_label(res_obj),
        "created_by_member_id": group.created_by_member_id,
        "created_by_prenom": clean_display_prenom(creator_m) if creator_m else None,
        "email_notified_at": group.email_notified_at.isoformat() + "Z" if group.email_notified_at else None,
        "created_at": group.created_at.isoformat() + "Z" if group.created_at else None,
        "can_delete": can_delete_group,
        "participants": participants_out,
        "external_guests": [p for p in participants_out if p["is_external"]],
        "settlements": settlements,
        "completed_settlements": completed_settlements,
        "my_debts": my_debts,
        "my_credits": my_credits,
        "expenses": expenses_out,
        "total_expenses": round(total_expenses_cents / 100.0, 2),
        "expenses_count": sum(1 for e in expenses_out if e["entry_type"] == "expense"),
        "settlements_recorded_count": len(completed_settlements),
        "is_balanced": len(settlements) == 0,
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

    group = TricountGroup(
        title=clean_title[:255],
        description=(description or "").strip()[:1000] or None,
        reservation_id=res_obj.id if res_obj else None,
        created_by_member_id=creator.id,
        status="open",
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


def add_external_guest_to_group(
    db: Session,
    *,
    group_id: int,
    display_name: str,
    email: Optional[str] = None,
) -> TricountParticipant:
    group = db.query(TricountGroup).filter(TricountGroup.id == int(group_id)).first()
    if not group:
        raise LookupError(f"Pot commun #{group_id} introuvable.")
    clean_name = (display_name or "").strip()
    if not clean_name:
        raise ValueError("Indiquez le prénom ou nom de la personne extérieure.")

    # Vérifier absence de doublon de nom dans le même groupe
    existing = db.query(TricountParticipant).filter(TricountParticipant.group_id == group.id).all()
    norm_new = _norm_token(clean_name)
    for p in existing:
        if _norm_token(p.display_name) == norm_new:
            raise ValueError(f"« {clean_name} » fait déjà partie de ce pot commun.")

    token = _generate_unique_invite_token(db)
    guest = TricountParticipant(
        group_id=group.id,
        member_id=None,
        display_name=clean_name[:120],
        email=(email or "").strip()[:255] or None,
        is_external=True,
        invite_token=token,
        created_at=datetime.utcnow(),
    )
    db.add(guest)
    db.commit()
    db.refresh(guest)
    return guest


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
    amt = round(float(amount or 0.0), 2)
    if amt <= 0:
        raise ValueError("Le montant du remboursement doit être strictement supérieur à 0 €.")

    group = _resolve_target_group(db, group_id)
    group_parts = db.query(TricountParticipant).filter(TricountParticipant.group_id == group.id).all()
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

    date_str = (expense_date or datetime.utcnow().strftime("%Y-%m-%d")).strip()[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_str):
        date_str = datetime.utcnow().strftime("%Y-%m-%d")

    creator_pid = created_by_participant_id
    if creator_pid is None and created_by_member_id is not None and int(created_by_member_id) in part_by_mid:
        creator_pid = part_by_mid[int(created_by_member_id)].id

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
        created_by_participant_id=creator_pid or from_p.id,
        created_at=datetime.utcnow(),
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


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


def update_member_iban(db: Session, member: Member, raw_iban: Optional[str]) -> Optional[str]:
    clean_iban = normalize_and_validate_iban(raw_iban)
    member.iban = clean_iban
    db.commit()
    db.refresh(member)
    return format_iban_display(clean_iban)


def update_participant_iban(db: Session, participant: TricountParticipant, raw_iban: Optional[str]) -> Optional[str]:
    clean_iban = normalize_and_validate_iban(raw_iban)
    if not participant.is_external and participant.member_id:
        m = db.query(Member).filter(Member.id == participant.member_id).first()
        if m:
            m.iban = clean_iban
    participant.iban = clean_iban
    db.commit()
    db.refresh(participant)
    return format_iban_display(clean_iban)


def resolve_invite_token(db: Session, token: str) -> Tuple[TricountParticipant, TricountGroup]:
    clean_tok = (token or "").strip()
    if not clean_tok:
        raise LookupError("Lien d'invitation invalide.")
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
    return part, group


def compute_invite_view_state(db: Session, token: str) -> Dict[str, Any]:
    guest, group = resolve_invite_token(db, token)
    group_state = compute_group_state(
        db,
        group,
        active_participant_id=guest.id,
        include_invite_tokens=False,
    )
    guest_info = next((p for p in group_state["participants"] if p["id"] == guest.id), None)
    return {
        "guest": guest_info,
        "group": group_state,
    }
