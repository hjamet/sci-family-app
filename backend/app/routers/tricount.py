from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import ensure_tricount_schema_once, get_db
from ..models import Member
from ..security import decode_access_token
from ..services.tricount_service import (
    compute_tricount_state,
    create_tricount_expense,
    create_tricount_settlement,
    delete_tricount_entry,
    format_iban_display,
    resolve_member_by_id_or_name,
    update_member_iban,
)

router = APIRouter(prefix="/api/tricount", tags=["Comptes & Remboursements (Tricount)"])


class TricountExpenseCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    amount: float = Field(..., gt=0)
    paid_by_member_id: Optional[int] = None
    participant_ids: List[int] = Field(..., min_length=1)
    expense_date: Optional[str] = None
    reservation_id: Optional[int] = None


class TricountSettlementCreateRequest(BaseModel):
    from_member_id: int
    to_member_id: int
    amount: float = Field(..., gt=0)
    expense_date: Optional[str] = None


class MemberIbanUpdateRequest(BaseModel):
    iban: Optional[str] = None


def _require_authenticated_member(request: Request, db: Session) -> Member:
    auth_header = request.headers.get("authorization") or request.headers.get("Authorization") or ""
    if not auth_header.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Authentification requise.")
    token = auth_header[7:].strip()
    payload = decode_access_token(token)
    if not isinstance(payload, dict):
        raise HTTPException(status_code=401, detail="Jeton d'authentification invalide ou expiré.")

    sub_id = payload.get("user_id") or payload.get("member_id") or payload.get("id")
    sub_name = payload.get("sub") or payload.get("prenom") or payload.get("username")
    member = resolve_member_by_id_or_name(
        db,
        member_id=int(sub_id) if (sub_id is not None and str(sub_id).isdigit()) else None,
        member_name=str(sub_name) if sub_name else None,
    )
    if not member:
        raise HTTPException(status_code=401, detail="Associé introuvable pour ce jeton.")
    return member


@router.get("")
def get_tricount(request: Request, db: Session = Depends(get_db)):
    ensure_tricount_schema_once()
    member = _require_authenticated_member(request, db)
    return compute_tricount_state(db, active_member_id=member.id)


@router.post("/expenses", status_code=201)
def post_tricount_expense(
    body: TricountExpenseCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    member = _require_authenticated_member(request, db)
    try:
        entry = create_tricount_expense(
            db,
            title=body.title,
            amount=body.amount,
            paid_by_member_id=body.paid_by_member_id or member.id,
            participant_ids=body.participant_ids,
            expense_date=body.expense_date,
            reservation_id=body.reservation_id,
            created_by_member_id=member.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    state = compute_tricount_state(db, active_member_id=member.id)
    return {"id": entry.id, "state": state}


@router.post("/settlements", status_code=201)
def post_tricount_settlement(
    body: TricountSettlementCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    member = _require_authenticated_member(request, db)
    try:
        entry = create_tricount_settlement(
            db,
            from_member_id=body.from_member_id,
            to_member_id=body.to_member_id,
            amount=body.amount,
            expense_date=body.expense_date,
            created_by_member_id=member.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    state = compute_tricount_state(db, active_member_id=member.id)
    return {"id": entry.id, "state": state}


@router.delete("/expenses/{entry_id}")
def delete_tricount_expense_endpoint(
    entry_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    member = _require_authenticated_member(request, db)
    try:
        deleted = delete_tricount_entry(db, entry_id=entry_id, actor=member)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    state = compute_tricount_state(db, active_member_id=member.id)
    return {"deleted": deleted, "state": state}


@router.put("/iban")
def put_my_iban(
    body: MemberIbanUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    member = _require_authenticated_member(request, db)
    try:
        formatted = update_member_iban(db, member, body.iban)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    state = compute_tricount_state(db, active_member_id=member.id)
    return {
        "member_id": member.id,
        "iban": formatted,
        "iban_compact": member.iban,
        "state": state,
    }
