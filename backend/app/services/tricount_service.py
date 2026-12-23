import json
import re
import unicodedata
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from ..models import Member, Reservation, TricountExpense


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

    # Longueurs standard vérifiées pour les pays de la famille (FR=27, CH=21)
    expected_lengths = {"FR": 27, "CH": 21, "BE": 16, "DE": 22, "ES": 24, "IT": 27, "LU": 20, "GB": 22}
    country = compact[:2]
    if country in expected_lengths and len(compact) != expected_lengths[country]:
        raise ValueError(
            f"Un IBAN {country} doit comporter exactement {expected_lengths[country]} caractères "
            f"(actuellement {len(compact)})."
        )

    # Contrôle mathématique ISO 7064 Mod-97-10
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


def resolve_member_by_id_or_name(
    db: Session,
    member_id: Optional[int] = None,
    member_name: Optional[str] = None,
) -> Optional[Member]:
    if member_id is not None:
        m = db.query(Member).filter(Member.id == int(member_id)).first()
        if m:
            return m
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

    members = db.query(Member).order_by(Member.id.asc()).all()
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


def _parse_participant_ids(raw_json: Optional[str], valid_ids: set) -> List[int]:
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
            mid = int(item)
            if mid in valid_ids and mid not in seen:
                seen.add(mid)
                result.append(mid)
    return result


def compute_tricount_state(
    db: Session,
    active_member_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Source unique de vérité (DRY) pour l'onglet Comptes (/comptes) et Mr. Collins :
    - Calcul exact en centimes entiers (zéro dérive d'arrondi flottant).
    - Algorithme glouton de réduction au nombre minimal de virements (« X doit Y € à Z »).
    - Rattachement automatique de l'IBAN enregistré du bénéficiaire sur chaque remboursement.
    """
    members = db.query(Member).order_by(Member.id.asc()).all()
    members_by_id: Dict[int, Member] = {m.id: m for m in members}
    valid_ids = set(members_by_id.keys())

    # Soldes en centimes entiers (somme strictement égale à 0)
    balance_cents: Dict[int, int] = {m.id: 0 for m in members}
    paid_cents_by_member: Dict[int, int] = {m.id: 0 for m in members}
    share_cents_by_member: Dict[int, int] = {m.id: 0 for m in members}

    rows = (
        db.query(TricountExpense)
        .order_by(TricountExpense.expense_date.desc(), TricountExpense.id.desc())
        .all()
    )

    reservation_ids = {r.reservation_id for r in rows if r.reservation_id}
    reservations_by_id: Dict[int, Reservation] = {}
    if reservation_ids:
        for res in db.query(Reservation).filter(Reservation.id.in_(reservation_ids)).all():
            reservations_by_id[res.id] = res

    total_expenses_cents = 0
    expenses_out: List[Dict[str, Any]] = []

    for row in rows:
        payer = members_by_id.get(row.paid_by_member_id)
        if not payer:
            continue
        p_ids = _parse_participant_ids(row.participants_json, valid_ids)
        if not p_ids:
            continue
        amount_cents = int(round(float(row.amount or 0.0) * 100))
        if amount_cents <= 0:
            continue

        entry_type = (row.entry_type or "expense").strip().lower()
        if entry_type != "settlement":
            total_expenses_cents += amount_cents
            paid_cents_by_member[payer.id] += amount_cents

        # Crédit du payeur (+amount_cents)
        balance_cents[payer.id] += amount_cents

        # Partage exact en centimes entiers entre les participants (déterministe)
        sorted_p_ids = sorted(p_ids)
        n_parts = len(sorted_p_ids)
        base_share = amount_cents // n_parts
        remainder = amount_cents % n_parts
        for idx, pid in enumerate(sorted_p_ids):
            share_c = base_share + (1 if idx < remainder else 0)
            balance_cents[pid] -= share_c
            if entry_type != "settlement":
                share_cents_by_member[pid] += share_c

        res_obj = reservations_by_id.get(row.reservation_id) if row.reservation_id else None
        res_label = (
            f"{res_obj.property_name or 'Domaine'} ({res_obj.start_date} → {res_obj.end_date})"
            if res_obj
            else None
        )

        active_member = members_by_id.get(active_member_id) if active_member_id else None
        can_delete = bool(
            active_member
            and (
                active_member.id in (row.paid_by_member_id, row.created_by_member_id)
                or bool(active_member.is_coordinator)
            )
        )

        expenses_out.append(
            {
                "id": row.id,
                "title": row.title,
                "amount": round(amount_cents / 100.0, 2),
                "expense_date": row.expense_date,
                "entry_type": entry_type,
                "paid_by_member_id": payer.id,
                "paid_by_prenom": clean_display_prenom(payer),
                "paid_by_name": clean_display_name(payer),
                "participant_ids": sorted_p_ids,
                "participants": [
                    {
                        "id": pid,
                        "prenom": clean_display_prenom(members_by_id[pid]),
                        "name": clean_display_name(members_by_id[pid]),
                    }
                    for pid in sorted_p_ids
                ],
                "share_per_person": round((amount_cents / n_parts) / 100.0, 2),
                "reservation_id": row.reservation_id,
                "reservation_label": res_label,
                "can_delete": can_delete,
                "created_at": row.created_at.isoformat() + "Z" if row.created_at else None,
            }
        )

    # Algorithme glouton de simplification des dettes (nombre minimal de transferts)
    debtors: List[List[int]] = []
    creditors: List[List[int]] = []
    for mid, bal in balance_cents.items():
        if bal < 0:
            debtors.append([mid, -bal])
        elif bal > 0:
            creditors.append([mid, bal])

    debtors.sort(key=lambda x: (-x[1], x[0]))
    creditors.sort(key=lambda x: (-x[1], x[0]))

    settlements: List[Dict[str, Any]] = []
    i_d = 0
    i_c = 0
    while i_d < len(debtors) and i_c < len(creditors):
        d_id, d_rem = debtors[i_d]
        c_id, c_rem = creditors[i_c]
        transfer_cents = min(d_rem, c_rem)
        if transfer_cents > 0:
            from_m = members_by_id[d_id]
            to_m = members_by_id[c_id]
            to_iban_compact = (to_m.iban or "").strip() or None
            settlements.append(
                {
                    "from_member_id": d_id,
                    "from_prenom": clean_display_prenom(from_m),
                    "from_name": clean_display_name(from_m),
                    "to_member_id": c_id,
                    "to_prenom": clean_display_prenom(to_m),
                    "to_name": clean_display_name(to_m),
                    "amount": round(transfer_cents / 100.0, 2),
                    "to_iban": format_iban_display(to_iban_compact),
                    "to_iban_compact": to_iban_compact,
                    "has_to_iban": bool(to_iban_compact),
                }
            )
        debtors[i_d][1] -= transfer_cents
        creditors[i_c][1] -= transfer_cents
        if debtors[i_d][1] == 0:
            i_d += 1
        if creditors[i_c][1] == 0:
            i_c += 1

    members_out = []
    for m in members:
        iban_compact = (m.iban or "").strip() or None
        members_out.append(
            {
                "id": m.id,
                "prenom": clean_display_prenom(m),
                "name": clean_display_name(m),
                "iban": format_iban_display(iban_compact),
                "iban_compact": iban_compact,
                "has_iban": bool(iban_compact),
                "is_coordinator": bool(m.is_coordinator),
                "net_balance": round(balance_cents[m.id] / 100.0, 2),
                "total_paid": round(paid_cents_by_member[m.id] / 100.0, 2),
                "total_share": round(share_cents_by_member[m.id] / 100.0, 2),
            }
        )

    my_debts = [s for s in settlements if active_member_id and s["from_member_id"] == active_member_id]
    my_credits = [s for s in settlements if active_member_id and s["to_member_id"] == active_member_id]
    active_m_info = next((m for m in members_out if m["id"] == active_member_id), None)

    return {
        "members": members_out,
        "active_member": active_m_info,
        "settlements": settlements,
        "my_debts": my_debts,
        "my_credits": my_credits,
        "expenses": expenses_out,
        "total_expenses": round(total_expenses_cents / 100.0, 2),
        "expenses_count": sum(1 for e in expenses_out if e["entry_type"] == "expense"),
        "settlements_recorded_count": sum(1 for e in expenses_out if e["entry_type"] == "settlement"),
        "is_balanced": len(settlements) == 0,
    }


def create_tricount_expense(
    db: Session,
    *,
    title: str,
    amount: float,
    paid_by_member_id: int,
    participant_ids: List[int],
    expense_date: Optional[str] = None,
    reservation_id: Optional[int] = None,
    created_by_member_id: Optional[int] = None,
) -> TricountExpense:
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("L'intitulé de la dépense est requis.")
    amt = round(float(amount or 0.0), 2)
    if amt <= 0:
        raise ValueError("Le montant doit être strictement supérieur à 0 €.")

    payer = db.query(Member).filter(Member.id == int(paid_by_member_id)).first()
    if not payer:
        raise ValueError(f"Associé payeur introuvable (id={paid_by_member_id}).")

    valid_members = {m.id for m in db.query(Member.id).all()}
    clean_p_ids = sorted({int(pid) for pid in (participant_ids or []) if int(pid) in valid_members})
    if not clean_p_ids:
        raise ValueError("Sélectionnez au moins un participant pour partager cette dépense.")

    date_str = (expense_date or datetime.utcnow().strftime("%Y-%m-%d")).strip()[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_str):
        date_str = datetime.utcnow().strftime("%Y-%m-%d")

    entry = TricountExpense(
        title=clean_title[:255],
        amount=amt,
        expense_date=date_str,
        paid_by_member_id=payer.id,
        participants_json=json.dumps(clean_p_ids),
        entry_type="expense",
        reservation_id=int(reservation_id) if reservation_id else None,
        created_by_member_id=int(created_by_member_id) if created_by_member_id else payer.id,
        created_at=datetime.utcnow(),
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def create_tricount_settlement(
    db: Session,
    *,
    from_member_id: int,
    to_member_id: int,
    amount: float,
    expense_date: Optional[str] = None,
    created_by_member_id: Optional[int] = None,
) -> TricountExpense:
    amt = round(float(amount or 0.0), 2)
    if amt <= 0:
        raise ValueError("Le montant du remboursement doit être strictement supérieur à 0 €.")
    if int(from_member_id) == int(to_member_id):
        raise ValueError("Le débiteur et le bénéficiaire d'un remboursement doivent être différents.")

    from_m = db.query(Member).filter(Member.id == int(from_member_id)).first()
    to_m = db.query(Member).filter(Member.id == int(to_member_id)).first()
    if not from_m or not to_m:
        raise ValueError("Associé introuvable pour ce remboursement.")

    date_str = (expense_date or datetime.utcnow().strftime("%Y-%m-%d")).strip()[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_str):
        date_str = datetime.utcnow().strftime("%Y-%m-%d")

    entry = TricountExpense(
        title=f"Remboursement {clean_display_prenom(from_m)} → {clean_display_prenom(to_m)}",
        amount=amt,
        expense_date=date_str,
        paid_by_member_id=from_m.id,
        participants_json=json.dumps([to_m.id]),
        entry_type="settlement",
        reservation_id=None,
        created_by_member_id=int(created_by_member_id) if created_by_member_id else from_m.id,
        created_at=datetime.utcnow(),
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def delete_tricount_entry(db: Session, entry_id: int, actor: Member) -> Dict[str, Any]:
    entry = db.query(TricountExpense).filter(TricountExpense.id == int(entry_id)).first()
    if not entry:
        raise LookupError(f"Écriture #{entry_id} introuvable.")
    is_allowed = (
        actor.id in (entry.paid_by_member_id, entry.created_by_member_id)
        or bool(actor.is_coordinator)
    )
    if not is_allowed:
        raise PermissionError("Seul l'auteur, le payeur ou un coordinateur peut supprimer cette écriture.")
    summary = {"id": entry.id, "title": entry.title, "amount": entry.amount}
    db.delete(entry)
    db.commit()
    return summary


def update_member_iban(db: Session, member: Member, raw_iban: Optional[str]) -> Optional[str]:
    clean_iban = normalize_and_validate_iban(raw_iban)
    member.iban = clean_iban
    db.commit()
    db.refresh(member)
    return format_iban_display(clean_iban)
