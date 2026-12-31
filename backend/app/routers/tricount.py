from typing import Any, Dict, List, Optional, Union

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import ensure_tricount_schema_once, get_db
from ..models import Member
from ..security import decode_access_token
from ..services.tricount_service import (
    APP_BASE_URL,
    _UNSET,
    add_external_guest_to_group,
    add_participant_to_group,
    compute_invite_view_state,
    compute_tricount_state,
    confirm_tricount_settlement,
    create_tricount_expense,
    create_tricount_group,
    create_tricount_settlement,
    delete_tricount_entry,
    delete_tricount_group,
    dispute_tricount_settlement,
    remove_participant_from_group,
    resolve_group_participant,
    resolve_invite_token,
    resolve_member_by_id_or_name,
    update_member_iban,
    update_participant_iban,
    update_participant_profile,
    validate_participant_expenses,
)

router = APIRouter(prefix="/api/tricount", tags=["Tricount & Pots Communs"])


class ExternalGuestInput(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    email: Optional[str] = Field(default=None, max_length=255)
    include_in_shared_expenses: bool = True


class TricountParticipantAddRequest(BaseModel):
    member_id: Optional[int] = None
    name: Optional[str] = Field(default=None, max_length=120)
    email: Optional[str] = Field(default=None, max_length=255)
    include_in_shared_expenses: bool = True


class InitialExpenseInput(BaseModel):
    title: Optional[str] = Field(default=None, max_length=255)
    amount: float = Field(..., gt=0)
    expense_date: Optional[str] = None


class TricountGroupCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = Field(default=None, max_length=1000)
    reservation_id: Optional[int] = None
    member_ids: Optional[List[int]] = None
    external_guests: Optional[List[Union[str, ExternalGuestInput]]] = None
    notify_by_email: bool = True
    initial_expense: Optional[InitialExpenseInput] = None


class TricountExpenseCreateRequest(BaseModel):
    group_id: Optional[int] = None
    title: str = Field(..., min_length=1, max_length=255)
    amount: float = Field(..., gt=0)
    paid_by_participant_id: Optional[int] = None
    paid_by_member_id: Optional[int] = None
    participant_ids: List[int] = Field(..., min_length=1)
    expense_date: Optional[str] = None
    reservation_id: Optional[int] = None
    actor_participant_id: Optional[int] = None


class TricountSettlementCreateRequest(BaseModel):
    group_id: Optional[int] = None
    from_participant_id: Optional[int] = None
    to_participant_id: Optional[int] = None
    from_member_id: Optional[int] = None
    to_member_id: Optional[int] = None
    amount: float = Field(..., gt=0)
    expense_date: Optional[str] = None
    actor_participant_id: Optional[int] = None


class MemberIbanUpdateRequest(BaseModel):
    iban: Optional[str] = None
    holder_name: Optional[str] = Field(default=None, max_length=160)
    actor_participant_id: Optional[int] = None


class TricountProfileUpdateRequest(BaseModel):
    email: Optional[str] = Field(default=None, max_length=255)
    holder_name: Optional[str] = Field(default=None, max_length=160)
    iban: Optional[str] = Field(default=None, max_length=64)
    actor_participant_id: Optional[int] = None


class TricountValidateRequest(BaseModel):
    email: Optional[str] = Field(default=None, max_length=255)
    holder_name: Optional[str] = Field(default=None, max_length=160)
    iban: Optional[str] = Field(default=None, max_length=64)
    actor_participant_id: Optional[int] = None
    send_validation_email: bool = True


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


# ==============================================================================
# ROUTES AUTHENTIFIÉES (ASSOCIÉS SCI)
# ==============================================================================

@router.get("")
def get_tricount(
    request: Request,
    group_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    member = _require_authenticated_member(request, db)
    return compute_tricount_state(db, active_member_id=member.id, selected_group_id=group_id)


@router.post("/groups", status_code=201)
def post_tricount_group(
    body: TricountGroupCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    member = _require_authenticated_member(request, db)
    guests_payload: List[Dict[str, Any]] = []
    for g in (body.external_guests or []):
        if isinstance(g, str):
            guests_payload.append({"name": g})
        else:
            guests_payload.append({"name": g.name, "email": g.email})
    initial_expense_payload: Optional[Dict[str, Any]] = None
    if body.initial_expense is not None:
        initial_expense_payload = {
            "title": body.initial_expense.title,
            "amount": body.initial_expense.amount,
            "expense_date": body.initial_expense.expense_date,
        }
    try:
        group, email_info = create_tricount_group(
            db,
            title=body.title,
            creator=member,
            member_ids=body.member_ids,
            external_guests=guests_payload,
            reservation_id=body.reservation_id,
            description=body.description,
            notify_by_email=body.notify_by_email,
            initial_expense=initial_expense_payload,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    state = compute_tricount_state(db, active_member_id=member.id, selected_group_id=group.id)
    return {"id": group.id, "email_info": email_info, "state": state}


@router.delete("/groups/{group_id}")
def delete_tricount_group_endpoint(
    group_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    member = _require_authenticated_member(request, db)
    try:
        deleted = delete_tricount_group(db, group_id=group_id, actor=member)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    state = compute_tricount_state(db, active_member_id=member.id)
    return {"deleted": deleted, "state": state}


@router.post("/groups/{group_id}/participants", status_code=201)
def post_tricount_group_participant(
    group_id: int,
    body: TricountParticipantAddRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    member = _require_authenticated_member(request, db)
    try:
        participant, rebalanced_count = add_participant_to_group(
            db,
            group_id=group_id,
            member_id=body.member_id,
            display_name=body.name,
            email=body.email,
            include_in_shared_expenses=body.include_in_shared_expenses,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    state = compute_tricount_state(db, active_member_id=member.id, selected_group_id=group_id)
    active_group = state.get("active_group") or {}
    return {
        "participant_id": participant.id,
        "display_name": participant.display_name,
        "is_external": bool(participant.is_external),
        "rebalanced_expenses_count": rebalanced_count,
        "group_invite_url": active_group.get("invite_url"),
        "state": state,
    }


@router.delete("/groups/{group_id}/participants/{participant_id}")
def delete_tricount_group_participant(
    group_id: int,
    participant_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    member = _require_authenticated_member(request, db)
    try:
        removed = remove_participant_from_group(
            db,
            group_id=group_id,
            participant_id=participant_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    state = compute_tricount_state(db, active_member_id=member.id, selected_group_id=group_id)
    return {"removed": removed, "state": state}


@router.post("/groups/{group_id}/guests", status_code=201)
def post_tricount_group_guest(
    group_id: int,
    body: ExternalGuestInput,
    request: Request,
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    member = _require_authenticated_member(request, db)
    try:
        guest, rebalanced_count = add_participant_to_group(
            db,
            group_id=group_id,
            display_name=body.name,
            email=body.email,
            include_in_shared_expenses=body.include_in_shared_expenses,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    state = compute_tricount_state(db, active_member_id=member.id, selected_group_id=group_id)
    active_group = state.get("active_group") or {}
    return {
        "guest_id": guest.id,
        "display_name": guest.display_name,
        "invite_token": active_group.get("invite_token") or guest.invite_token,
        "group_invite_url": active_group.get("invite_url") or (
            f"{APP_BASE_URL}/tricount/invite/{guest.invite_token}" if guest.invite_token else None
        ),
        "rebalanced_expenses_count": rebalanced_count,
        "state": state,
    }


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
            group_id=body.group_id,
            paid_by_participant_id=body.paid_by_participant_id,
            paid_by_member_id=body.paid_by_member_id or (None if body.paid_by_participant_id else member.id),
            participant_ids=body.participant_ids,
            expense_date=body.expense_date,
            reservation_id=body.reservation_id,
            created_by_member_id=member.id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    state = compute_tricount_state(db, active_member_id=member.id, selected_group_id=entry.group_id)
    return {"id": entry.id, "group_id": entry.group_id, "state": state}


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
            amount=body.amount,
            group_id=body.group_id,
            from_participant_id=body.from_participant_id,
            to_participant_id=body.to_participant_id,
            from_member_id=body.from_member_id,
            to_member_id=body.to_member_id,
            expense_date=body.expense_date,
            created_by_member_id=member.id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    state = compute_tricount_state(db, active_member_id=member.id, selected_group_id=entry.group_id)
    return {"id": entry.id, "group_id": entry.group_id, "state": state}


@router.post("/settlements/{entry_id}/confirm")
def post_confirm_tricount_settlement(
    entry_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    member = _require_authenticated_member(request, db)
    try:
        entry = confirm_tricount_settlement(db, entry_id=entry_id, actor_member=member)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    state = compute_tricount_state(db, active_member_id=member.id, selected_group_id=entry.group_id)
    return {"id": entry.id, "group_id": entry.group_id, "state": state}


@router.post("/settlements/{entry_id}/dispute")
def post_dispute_tricount_settlement(
    entry_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    member = _require_authenticated_member(request, db)
    try:
        result = dispute_tricount_settlement(db, entry_id=entry_id, actor_member=member)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    state = compute_tricount_state(db, active_member_id=member.id, selected_group_id=result["group_id"])
    return {**result, "state": state}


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
    state = compute_tricount_state(db, active_member_id=member.id, selected_group_id=deleted.get("group_id"))
    return {"deleted": deleted, "state": state}


@router.put("/iban")
def put_my_iban(
    body: MemberIbanUpdateRequest,
    request: Request,
    group_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    member = _require_authenticated_member(request, db)
    fields_set = getattr(body, "model_fields_set", None)
    if fields_set is None:
        fields_set = getattr(body, "__fields_set__", set())
    try:
        formatted = update_member_iban(
            db,
            member,
            body.iban,
            holder_name=body.holder_name if "holder_name" in fields_set else _UNSET,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    state = compute_tricount_state(db, active_member_id=member.id, selected_group_id=group_id)
    return {
        "member_id": member.id,
        "iban": formatted,
        "iban_compact": member.iban,
        "iban_holder_name": member.iban_holder_name,
        "state": state,
    }


@router.put("/groups/{group_id}/profile")
def put_member_group_profile(
    group_id: int,
    body: TricountProfileUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    member = _require_authenticated_member(request, db)
    participant = resolve_group_participant(db, group_id, member_id=member.id)
    if not participant:
        raise HTTPException(status_code=404, detail="Vous ne faites pas partie de ce pot commun.")
    fields_set = getattr(body, "model_fields_set", None)
    if fields_set is None:
        fields_set = getattr(body, "__fields_set__", set())
    try:
        update_participant_profile(
            db,
            participant,
            email=body.email if "email" in fields_set else _UNSET,
            holder_name=body.holder_name if "holder_name" in fields_set else _UNSET,
            iban=body.iban if "iban" in fields_set else _UNSET,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    state = compute_tricount_state(db, active_member_id=member.id, selected_group_id=group_id)
    return {"participant_id": participant.id, "state": state}


@router.post("/groups/{group_id}/validate")
def post_validate_member_tricount(
    group_id: int,
    body: TricountValidateRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    member = _require_authenticated_member(request, db)
    fields_set = getattr(body, "model_fields_set", None)
    if fields_set is None:
        fields_set = getattr(body, "__fields_set__", set())
    try:
        validation_info = validate_participant_expenses(
            db,
            group_id=group_id,
            actor_member=member,
            email=body.email if "email" in fields_set else _UNSET,
            holder_name=body.holder_name if "holder_name" in fields_set else _UNSET,
            iban=body.iban if "iban" in fields_set else _UNSET,
            send_validation_email=body.send_validation_email,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    state = compute_tricount_state(db, active_member_id=member.id, selected_group_id=group_id)
    return {"validation": validation_info, "state": state}


# ==============================================================================
# ROUTES PUBLIQUES PAR LIEN D'INVITATION PARTAGÉ (PERSONNES EXTÉRIEURES)
# ==============================================================================

@router.get("/invite/{token}")
def get_invite_tricount(
    token: str,
    participant_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    try:
        return compute_invite_view_state(db, token, participant_id=participant_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/invite/{token}/expenses", status_code=201)
def post_invite_tricount_expense(
    token: str,
    body: TricountExpenseCreateRequest,
    participant_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    resolved_pid = participant_id if participant_id is not None else body.actor_participant_id
    try:
        guest, group = resolve_invite_token(db, token, participant_id=resolved_pid)
        entry = create_tricount_expense(
            db,
            title=body.title,
            amount=body.amount,
            group_id=group.id,
            paid_by_participant_id=body.paid_by_participant_id or guest.id,
            participant_ids=body.participant_ids,
            expense_date=body.expense_date,
            created_by_participant_id=guest.id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"id": entry.id, "view": compute_invite_view_state(db, token, participant_id=guest.id)}


@router.post("/invite/{token}/settlements", status_code=201)
def post_invite_tricount_settlement(
    token: str,
    body: TricountSettlementCreateRequest,
    participant_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    resolved_pid = participant_id if participant_id is not None else body.actor_participant_id
    try:
        guest, group = resolve_invite_token(db, token, participant_id=resolved_pid)
        from_pid = body.from_participant_id or guest.id
        to_pid = body.to_participant_id
        if guest.id not in (from_pid, to_pid):
            raise HTTPException(
                status_code=403,
                detail="Vous ne pouvez marquer comme remboursés que les virements qui vous concernent.",
            )
        entry = create_tricount_settlement(
            db,
            amount=body.amount,
            group_id=group.id,
            from_participant_id=from_pid,
            to_participant_id=to_pid,
            expense_date=body.expense_date,
            created_by_participant_id=guest.id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"id": entry.id, "view": compute_invite_view_state(db, token, participant_id=guest.id)}


@router.post("/invite/{token}/settlements/{entry_id}/confirm")
def post_invite_confirm_tricount_settlement(
    token: str,
    entry_id: int,
    participant_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    try:
        guest, _ = resolve_invite_token(db, token, participant_id=participant_id)
        entry = confirm_tricount_settlement(db, entry_id=entry_id, actor_participant=guest)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"id": entry.id, "view": compute_invite_view_state(db, token, participant_id=guest.id)}


@router.post("/invite/{token}/settlements/{entry_id}/dispute")
def post_invite_dispute_tricount_settlement(
    token: str,
    entry_id: int,
    participant_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    try:
        guest, _ = resolve_invite_token(db, token, participant_id=participant_id)
        result = dispute_tricount_settlement(db, entry_id=entry_id, actor_participant=guest)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {**result, "view": compute_invite_view_state(db, token, participant_id=guest.id)}


@router.delete("/invite/{token}/expenses/{entry_id}")
def delete_invite_tricount_expense(
    token: str,
    entry_id: int,
    participant_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    try:
        guest, _ = resolve_invite_token(db, token, participant_id=participant_id)
        deleted = delete_tricount_entry(db, entry_id=entry_id, actor_participant=guest)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"deleted": deleted, "view": compute_invite_view_state(db, token, participant_id=guest.id)}


@router.put("/invite/{token}/iban")
def put_invite_iban(
    token: str,
    body: MemberIbanUpdateRequest,
    participant_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    resolved_pid = participant_id if participant_id is not None else body.actor_participant_id
    fields_set = getattr(body, "model_fields_set", None)
    if fields_set is None:
        fields_set = getattr(body, "__fields_set__", set())
    try:
        guest, _ = resolve_invite_token(db, token, participant_id=resolved_pid)
        formatted = update_participant_iban(
            db,
            guest,
            body.iban,
            holder_name=body.holder_name if "holder_name" in fields_set else _UNSET,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "iban": formatted,
        "iban_compact": guest.iban,
        "iban_holder_name": guest.iban_holder_name,
        "view": compute_invite_view_state(db, token, participant_id=guest.id),
    }


@router.put("/invite/{token}/profile")
def put_invite_profile(
    token: str,
    body: TricountProfileUpdateRequest,
    participant_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    resolved_pid = participant_id if participant_id is not None else body.actor_participant_id
    fields_set = getattr(body, "model_fields_set", None)
    if fields_set is None:
        fields_set = getattr(body, "__fields_set__", set())
    try:
        guest, _ = resolve_invite_token(db, token, participant_id=resolved_pid)
        update_participant_profile(
            db,
            guest,
            email=body.email if "email" in fields_set else _UNSET,
            holder_name=body.holder_name if "holder_name" in fields_set else _UNSET,
            iban=body.iban if "iban" in fields_set else _UNSET,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "participant_id": guest.id,
        "view": compute_invite_view_state(db, token, participant_id=guest.id),
    }


@router.post("/invite/{token}/validate")
def post_invite_validate_tricount(
    token: str,
    body: TricountValidateRequest,
    participant_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
):
    ensure_tricount_schema_once()
    resolved_pid = participant_id if participant_id is not None else body.actor_participant_id
    fields_set = getattr(body, "model_fields_set", None)
    if fields_set is None:
        fields_set = getattr(body, "__fields_set__", set())
    try:
        guest, group = resolve_invite_token(db, token, participant_id=resolved_pid)
        validation_info = validate_participant_expenses(
            db,
            group_id=group.id,
            actor_participant=guest,
            email=body.email if "email" in fields_set else _UNSET,
            holder_name=body.holder_name if "holder_name" in fields_set else _UNSET,
            iban=body.iban if "iban" in fields_set else _UNSET,
            send_validation_email=body.send_validation_email,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "validation": validation_info,
        "view": compute_invite_view_state(db, token, participant_id=guest.id),
    }
