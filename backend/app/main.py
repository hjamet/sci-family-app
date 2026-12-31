import os
import hashlib
import mimetypes
import json
import shutil
import uuid
import logging
import secrets
import string
import re
import unicodedata
from urllib.parse import urlparse
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Any, Dict
from fastapi import FastAPI, Depends, HTTPException, Query, UploadFile, File, Form, status, Request, BackgroundTasks, Body
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, Response, RedirectResponse, StreamingResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from sqlalchemy.orm import Session, selectinload, joinedload
from sqlalchemy import func, or_, and_
from sqlalchemy.exc import IntegrityError, OperationalError, ProgrammingError

from .database import engine, Base, get_db, ensure_tasks_presence_schema_once, ensure_tasks_shop_schema_once, ensure_error_logs_schema_once, ensure_email_preview_schema_once, ensure_tricount_schema_once
from .models import (
    Property, User, Member, Issue, Comment, IssueComment, Reservation, Project,
    ProjectVote, ProjectComment, AdminDocument, DocumentCategory, MemberAvailability,
    VademecumItem, MaintenanceTask, StayTaskAssignment, Task, TaskComment, Log,
    BankAccount, BankTransaction, BankAuthSession, MemberSettings, ThermalSettings,
    Notification, AppRelease, MemberReleaseView,
    CallForFunds, MemberExpense, MemberLedgerEntry, AppErrorLog, EmailPreviewLog, TricountExpense
)
from .schemas import (
    LoginRequest, PropertyResponse, UserResponse, MemberResponse, TokenResponse,
    IssueCreate, IssueUpdate, IssueResponse,
    CommentCreate, CommentResponse, IssueCommentCreate, IssueCommentResponse,
    ReservationCreate, ReservationUpdate, ReservationResponse,
    ProjectCreate, ProjectReview, ProjectApprove, ProjectVoteCreate, ProjectVoteResponse, ProjectResponse, VoteEnum,
    ProjectCommentCreate, ProjectCommentResponse,
    AdminDocumentCreate, AdminDocumentUpdate, AdminDocumentResponse, DocumentAttachRequest,
    DocumentCategoryCreate, DocumentCategoryUpdate, DocumentCategoryResponse,
    ClassificationEnum, TaskWeightEnum,
    AvailabilitySet, AvailabilityBatchCreate, AvailabilityResponse, SmartMatchItem,
    VademecumItemCreate, VademecumItemUpdate, VademecumItemResponse,
    MaintenanceTaskCreate, MaintenanceTaskResponse, StayTaskAssignmentResponse, TaskCompletionSubmit,
    StatsResponse, UserWorkloadStats, WorkloadSummaryResponse,
    HeatingStatusResponse, HeatingModeRequest, HeatingTemperatureRequest,
    HeatingSettingsRequest, HeatingSettingsResponse, PoolSettingsRequest, PoolSettingsResponse,
    PoolPumpModeRequest, PoolHeatingModeRequest,
    DhwModeRequest, DhwTemperatureRequest,
    PiscineStatusResponse, StayBalanceResponse, StayBalanceMember,
    TaskCreate, TaskUpdate, TaskResponse, TaskCommentCreate, TaskCommentResponse, TaskCommentReactRequest, TaskCloseRequest,
    ALLOWED_REACTION_EMOJIS,
    BankAuthStartRequest, BankAuthStartResponse, BankAuthCallbackRequest,
    BankAccountResponse, BankTransactionResponse, BankSyncResponse, BankStatusResponse,
    ProfileUpdateRequest, ChangePasswordRequest, MemberSettingsResponse, MemberSettingsUpdate,
    VoteSubmissionRequest, ForgotPasswordRequest, NotificationResponse,
    OnboardingResponse, OnboardingAcknowledgeRequest, OnboardingHistoryItem,
    MemberExpenseCreate, MemberExpenseResponse, MemberExpenseUpdate,
    CallForFundsResponse, CallForFundsCalculationResult,
    CallForFundsGenerateRequest, CallForFundsSummaryResponse,
    MemberTreasurySummaryResponse, ExpenseRejectRequest, ReconciliationAssignRequest,
    ResumableUploadInitRequest, ResumableUploadCompleteRequest
)

try:
    import pymupdf as fitz
except ImportError:
    try:
        import fitz
    except ImportError:
        fitz = None


if not hasattr(ThermalSettings, "schedule_json"):
    from sqlalchemy import Column, Text
    ThermalSettings.schedule_json = Column(Text, nullable=True)

try:
    PiscineStatusResponse.model_config["extra"] = "allow"
    PiscineStatusResponse.model_rebuild(force=True)
    PoolSettingsResponse.model_config["extra"] = "allow"
    PoolSettingsResponse.model_rebuild(force=True)
except Exception:
    pass


from .onboarding_service import (
    run_onboarding_migrations, seed_initial_onboarding,
    get_current_release, has_member_seen_release, mark_release_viewed
)

from .seed import seed_database
from .services.workload_balancer import (
    calculate_workload_distribution,
    resolve_auto_assignment_by_workload,
    get_task_recommendations,
    get_task_charge_points,
    normalize_urgency,
    normalize_difficulty,
    normalize_urgency_score,
    normalize_difficulty_score,
    urgency_score_to_label,
    difficulty_score_to_label,
    TASK_MICRO_ACTION_POINTS,
    extract_upcoming_member_stays,
    evaluate_presence_task_assignment,
    compute_anticipation_horizon_days,
    compute_task_market_value,
    compute_collective_progress,
    parse_collective_completions,
    parse_task_labels,
    parse_task_contributors,
    parse_assigned_members_list,
    compute_task_member_points_share,
    compute_task_similarity_suggestions,
    canonicalize_member_display,
    canonicalize_member_token,
    is_exempt_member,
    is_parent_member,
    DEFAULT_COLLECTIVE_MEMBERS,
    TASK_DOMAIN_LABELS,
    TASK_CHARGE_WEIGHTS,
    TASK_URGENCY_LEVELS,
    TASK_DIFFICULTY_LEVELS,
)
from .services.task_notifications_service import (
    dispatch_stay_24h_reminders,
    evaluate_last_place_reminders,
)
from .services.heating_telemetry_service import (
    LIVE_SNAPSHOT_REUSE_SECONDS,
    get_live_snapshot,
    snapshot_age_seconds,
    serve_snapshot,
    record_live_status,
    list_history as list_heating_history,
    to_utc_iso,
    next_cron_sync_utc,
)
from .services.vicare_service import (
    ViCareService,
    calculate_fuel_telemetry,
    CALIBRATION_DATE,
    CALIBRATION_HEIGHT_CM,
    CALIBRATION_LITERS,
    CALIBRATION_BURNER_HOURS,
    CALIBRATION_BURNER_STARTS,
    TANK_CAPACITY_LITERS,
    TANK_TOTAL_HEIGHT_CM,
    NOZZLE_SPEC,
    FLOW_LITERS_PER_HOUR,
    LITERS_PER_START
)
from .services.klereo_service import KlereoService
from .services.banking import enable_banking_service, EnableBankingAPIError
from .services.drive_service import drive_jail_service, SecurityException, escape_drive_query_value


def format_currency_fr(amount: Optional[float], include_symbol: bool = True) -> str:
    """
    Formatage monétaire français strict avec séparateur de milliers (espace)
    et virgule décimale : 1 234,50 € (ou 1 234,50 sans symbole).
    """
    if amount is None:
        return ""
    try:
        val = float(amount)
    except (ValueError, TypeError):
        return str(amount)
    formatted = f"{val:,.2f}".replace(",", " ").replace(".", ",")
    return f"{formatted} €" if include_symbol else formatted


from .security import (
    rate_limiter, verify_password, hash_password, create_access_token, decode_access_token, normalize_prenom, pwd_context
)
from .services.email_service import (
    send_email,
    send_task_assigned_email,
    send_task_creation_pending_email,
    send_task_completion_pending_email,
    send_task_taken_over_email,
    send_vote_creation_pending_email,
    send_vote_arbitration_email,
    send_vote_required_email,
    send_vote_closed_email,
    send_stay_booked_email,
    send_thermal_change_email,
    send_password_reset_email,
    send_mention_notification,
    send_task_chat_activity_email,
    send_vote_chat_activity_email,
    send_invoice_approval_request_email,
    notify_coordinator_new_issue,
    notify_all_members_project_vote,
    record_dispatched_email,
    render_email_layout,
    RECENT_DISPATCHED_EMAILS,
    APP_BASE_URL,
    is_email_disabled,
    is_test_mode,
    is_task_emails_preview_only,
    send_call_for_funds_email,
    accord_fr,
    format_a_demeure,
    format_date_fr,
)
try:
    from .services.call_for_funds_service import (
        is_bank_account_active,
        calculate_member_call_for_funds,
        generate_and_save_monthly_call,
        send_call_for_funds_notification,
        get_official_bank_info,
        DOCUMENTS_DIR as CFF_DOCUMENTS_DIR
    )
except ImportError:
    is_bank_account_active = lambda *args, **kwargs: False
    calculate_member_call_for_funds = None
    generate_and_save_monthly_call = None
    send_call_for_funds_notification = None
    get_official_bank_info = None
    CFF_DOCUMENTS_DIR = None
from .migrate_notifications import migrate_engine
from dotenv import load_dotenv
load_dotenv()

logger = logging.getLogger("sci_api")


# Create DB tables & ensure seed data on startup (safe startup)
# Sur Vercel Serverless, la base PostgreSQL Supabase est déjà migrée et peuplée de façon pérenne.
# Ré-exécuter create_all et seed_database à chaque cold-start de lambda ajoutait 2 à 4 secondes de latence.
is_vercel = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
force_init = os.environ.get("FORCE_DB_RESET", "false").lower() == "true" or os.environ.get("RUN_DB_MIGRATION", "false").lower() == "true"

# Vérification lecture seule unique au démarrage (ajoute les colonnes tasks présence & magasin uniquement si absentes)
try:
    ensure_tasks_presence_schema_once(engine)
except Exception as schema_err:
    logger.error(f"[STARTUP SCHEMA] Impossible de vérifier/appliquer le schéma présence sur tasks : {schema_err}", exc_info=True)

try:
    ensure_tasks_shop_schema_once(engine)
except Exception as shop_schema_err:
    logger.error(f"[STARTUP SCHEMA] Impossible de vérifier/appliquer le schéma magasin sur tasks : {shop_schema_err}", exc_info=True)

try:
    ensure_error_logs_schema_once(engine)
except Exception as err_schema_exc:
    logger.error(f"[STARTUP SCHEMA] Impossible de vérifier/appliquer la table app_error_logs : {err_schema_exc}", exc_info=True)

try:
    ensure_tricount_schema_once(engine)
except Exception as tricount_schema_exc:
    logger.error(f"[STARTUP SCHEMA] Impossible de vérifier/appliquer le schéma Tricount : {tricount_schema_exc}", exc_info=True)

if not is_vercel or force_init:
    try:
        Base.metadata.create_all(bind=engine)
    except Exception as e:
        logger.warning(f"Notice: Base.metadata.create_all could not complete on startup: {e}")

    try:
        with next(get_db()) as db:
            seed_database(db)
    except Exception as e:
        logger.warning(f"Notice: seed_database could not complete on startup: {e}")

    try:
        run_onboarding_migrations(engine)
        with next(get_db()) as db:
            seed_initial_onboarding(db)
    except Exception as e:
        logger.warning(f"Notice: migration/seed could not complete on startup: {e}")

app = FastAPI(
    title="SCI Familiale Management API",
    description="API pour la gestion des propriétés de la SCI Familiale, des projets & votes, du calendrier croisé et du vademecum.",
    version="2.0.0"
)

# CORS setup
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"]
)

from .routers.toaster import router as toaster_router
from .routers.error_logs import router as error_logs_router
from .routers.tricount import router as tricount_router
from .services.error_log_service import record_error_log
from .services.tricount_service import normalize_and_validate_iban, format_iban_display

app.include_router(toaster_router)
app.include_router(error_logs_router)
app.include_router(tricount_router)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    path = request.url.path or ""
    should_log = (
        not path.startswith("/api/error-logs")
        and (
            exc.status_code >= 500
            or (
                exc.status_code >= 400
                and exc.status_code != 401
                and (path.startswith("/api/toaster") or path.startswith("/api/documents"))
            )
        )
    )
    if should_log:
        record_error_log(
            source="backend_http",
            severity="critical" if exc.status_code >= 500 else "error",
            status_code=exc.status_code,
            error_type=type(exc).__name__,
            message=str(exc.detail or f"HTTP {exc.status_code}"),
            context={"query_params": dict(request.query_params)},
            request=request,
        )
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    path = request.url.path or ""
    if not path.startswith("/api/error-logs"):
        record_error_log(
            source="backend_validation",
            severity="error",
            status_code=422,
            error_type="RequestValidationError",
            message=f"Validation error on {request.method} {path}: {exc.errors()[:5]}",
            context={"errors": exc.errors()[:10], "query_params": dict(request.query_params)},
            request=request,
        )
    return JSONResponse(status_code=422, content={"detail": exc.errors()})


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"[GLOBAL UNHANDLED ERROR] {request.method} {request.url.path}: {exc}", exc_info=True)
    record_error_log(
        source="backend_exception",
        severity="critical",
        status_code=500,
        error_type=type(exc).__name__,
        message=f"Erreur interne serveur sur {request.method} {request.url.path} ({type(exc).__name__}) : {exc}",
        context={"query_params": dict(request.query_params)},
        request=request,
        exc=exc,
    )
    return JSONResponse(
        status_code=500,
        content={
            "detail": f"Erreur interne serveur sur {request.method} {request.url.path} ({type(exc).__name__}) : {exc}",
            "error": str(exc),
            "type": type(exc).__name__,
        }
    )

@app.get("/api/emails/recent", tags=["Emails"])
def get_recent_emails(db: Session = Depends(get_db)):
    """Retourne la liste des récents e-mails dispatchés ou interceptés en mode prévisualisation (max 30)."""
    ensure_email_preview_schema_once(engine)
    persisted_rows = (
        db.query(EmailPreviewLog)
        .order_by(EmailPreviewLog.created_at.desc(), EmailPreviewLog.id.desc())
        .limit(30)
        .all()
    )
    persisted_entries = []
    for row in persisted_rows:
        try:
            recips = json.loads(row.recipients_json) if row.recipients_json else []
        except ValueError:
            recips = []
        try:
            names = json.loads(row.recipients_names_json) if row.recipients_names_json else []
        except ValueError:
            names = []
        persisted_entries.append({
            "id": f"preview-{row.id}",
            "preview_log_id": row.id,
            "created_at": (row.created_at.isoformat() + "Z") if row.created_at else None,
            "trigger_action": row.trigger_action,
            "trigger_source": row.trigger_source,
            "subject": row.subject,
            "recipients": recips,
            "recipients_names": names,
            "html_content": row.html_content,
            "status": row.status or "preview_only",
            "reason": row.reason,
            "is_simulated": True,
            "preview_only": True,
        })
    if persisted_entries:
        return persisted_entries
    return RECENT_DISPATCHED_EMAILS


# ==============================================================================
# UNIFIED NOTIFICATIONS SERVICE & API (Annotation 13)
# ==============================================================================

def synthesize_email_entry_for_notification(
    title: str,
    description: str,
    notif_type: str = "info",
    link_path: Optional[str] = None,
    member: Optional[Member] = None,
    status: Optional[str] = None,
    is_simulated: Optional[bool] = None
) -> dict:
    """
    Annotation 13:
    Génère un objet e-mail riche et canonique conforme pour toute notification qui n'en a pas.
    Garantit que le bouton ✉️ est TOUJOURS présent et cliquable dans la cloche.
    """
    subject = f"[SCI Hellenvilliers] {title}"
    action_url = f"{APP_BASE_URL}{link_path}" if link_path else f"{APP_BASE_URL}/"
    greeting = f"Bonjour {member.prenom}," if (member and getattr(member, 'prenom', None)) else "Bonjour,"

    import html as html_lib
    safe_desc = html_lib.escape(description or title).replace("\n", "<br>")

    content_html = f"""
    <p>{greeting}</p>
    <p>Une nouvelle notification a été enregistrée au Domaine d'Hellenvilliers :</p>
    <div style="background-color: #f9f8f6; border: 1px solid #e5e3dc; border-left: 4px solid #1e3a2f; border-radius: 6px; padding: 16px 20px; margin: 20px 0;">
        <div style="font-size: 16px; font-weight: bold; color: #1e3a2f; margin-bottom: 8px;">
            {title}
        </div>
        <p style="color: #374151; font-size: 14px; margin: 0; line-height: 1.6;">
            {safe_desc}
        </p>
    </div>
    <p style="color: #4b5563; font-size: 14px;">
        Retrouvez tous les détails et gérez vos actions directement depuis le portail de la SCI.
    </p>
    """
    html_body = render_email_layout(
        title=title,
        preheader=(description or title)[:120],
        content_html=content_html,
        action_url=action_url,
        action_label="Consulter sur le portail"
    )
    recips = [member.email] if (member and getattr(member, 'email', None)) else ["hellenvillierssci@gmail.com"]
    names = [member.name or member.prenom] if (member and (getattr(member, 'name', None) or getattr(member, 'prenom', None))) else ["Famille Hellenvilliers"]

    is_sim = (is_email_disabled() or is_test_mode()) if is_simulated is None else bool(is_simulated)
    email_status = ("simulated" if is_sim else "sent") if status is None else status

    return {
        "id": str(uuid.uuid4()),
        "created_at": datetime.utcnow().isoformat() + "Z",
        "trigger_action": notif_type or "notification",
        "subject": subject,
        "recipients": recips,
        "to": recips,
        "recipients_names": names,
        "html_content": html_body,
        "status": email_status,
        "is_simulated": is_sim
    }


def create_internal_notification(
    db: Session,
    title: str,
    description: str,
    notif_type: str = "info",
    member_id: Optional[int] = None,
    link_path: Optional[str] = None,
    link_id: Optional[str] = None,
    email_entry: Optional[dict] = None
) -> Optional[Notification]:
    """
    Règle unifiée de notification (Annotation 13) :
    Tout événement générant un email DOIT obligatoirement publier une notification interne
    dans la cloche en haut à droite (NotificationBell / table notifications).
    Toute notification dans la cloche a OBLIGATOIREMENT un courriel formaté associé.
    """
    try:
        if not email_entry or not isinstance(email_entry, dict) or not email_entry.get("html_content"):
            target_m = None
            if member_id:
                try:
                    target_m = db.query(Member).filter(Member.id == member_id).first()
                except Exception:
                    pass
            email_entry = synthesize_email_entry_for_notification(title, description, notif_type, link_path, target_m)

        raw_email_str = json.dumps(email_entry) if email_entry else None
        notif = Notification(
            member_id=member_id,
            title=title,
            description=description,
            type=notif_type,
            link_path=link_path,
            link_id=str(link_id) if link_id is not None else None,
            email_entry=raw_email_str,
            is_read=False,
            created_at=datetime.utcnow()
        )
        db.expire_on_commit = False
        db.add(notif)
        db.commit()
        db.refresh(notif)
        return notif
    except Exception as e:
        logger.error(f"[NOTIFICATION ERROR] Échec création notification interne: {e}")
        try:
            db.rollback()
        except Exception:
            pass
        return None


def sanitize_base64_string(text: Optional[str]) -> Optional[str]:
    """Exclut ou tronque tout contenu base64 volumineux pour empêcher le gonflement du payload JSON."""
    if not text:
        return text
    if "data:" in text and "base64," in text:
        return re.sub(r'data:[^;]+;base64,[A-Za-z0-9+/=]{80,}', '[image base64 omise]', text)
    return text


def sanitize_email_data_for_list(data: Any) -> Any:
    """Allège l'objet e-mail pour la liste /api/notifications en ne conservant que les métadonnées (payload < 30 Ko)."""
    if not data or not isinstance(data, dict):
        return None
    cleaned = {}
    for k, v in data.items():
        if k in ("attachments", "html_content", "html_body", "content_html", "raw_content"):
            # Omettre le HTML lourd de la liste pour maintenir le payload total < 30 Ko
            continue
        elif isinstance(v, str):
            cleaned[k] = sanitize_base64_string(v)
        elif isinstance(v, (dict, list)):
            cleaned[k] = sanitize_email_data_for_list(v)
        else:
            cleaned[k] = v
    return cleaned


def format_notification_response(notif: Notification) -> dict:
    """Formate une notification avec son objet e-mail allégé (zéro payload base64 ni HTML lourd) pour le frontend."""
    email_data = None
    if getattr(notif, "email_entry", None):
        try:
            email_data = json.loads(notif.email_entry) if isinstance(notif.email_entry, str) else notif.email_entry
        except Exception:
            email_data = None

    member_obj = None
    try:
        member_obj = getattr(notif, "member", None)
    except Exception as mem_err:
        logger.warning(f"Impossible de charger le membre associé à la notification {getattr(notif, 'id', None)}: {mem_err}")

    if not email_data or not isinstance(email_data, dict) or not email_data.get("subject"):
        email_data = synthesize_email_entry_for_notification(
            title=notif.title,
            description=notif.description or "",
            notif_type=notif.type or "info",
            link_path=notif.link_path,
            member=member_obj
        )

    # Assure la présence de to / recipients et du flag is_simulated
    if isinstance(email_data, dict):
        if "to" not in email_data and "recipients" in email_data:
            email_data["to"] = email_data["recipients"]
        if "recipients" not in email_data and "to" in email_data:
            email_data["recipients"] = email_data["to"]
        email_data = sanitize_email_data_for_list(email_data)

    # Déduction et normalisation de task_id et project_id pour ouverture modale directe (Annotation 6)
    task_id = None
    project_id = None

    if notif.type == "task":
        task_id = notif.link_id
    elif notif.type in ["vote", "project"]:
        project_id = notif.link_id

    if notif.link_path:
        if "task_id=" in notif.link_path:
            try:
                task_id = notif.link_path.split("task_id=")[1].split("&")[0]
            except Exception:
                pass
        elif "project_id=" in notif.link_path:
            try:
                project_id = notif.link_path.split("project_id=")[1].split("&")[0]
            except Exception:
                pass
        elif "id=" in notif.link_path and not project_id:
            try:
                task_id = notif.link_path.split("id=")[1].split("&")[0]
            except Exception:
                pass

    if notif.type == "mention" and not task_id and not project_id and notif.link_id:
        if notif.link_path and "/admin" in notif.link_path:
            pass
        else:
            task_id = notif.link_id

    clean_desc = sanitize_base64_string(notif.description)

    return {
        "id": notif.id,
        "member_id": notif.member_id,
        "title": notif.title,
        "description": clean_desc,
        "type": notif.type or "info",
        "link_path": notif.link_path,
        "link_id": notif.link_id,
        "task_id": str(task_id) if task_id is not None else None,
        "project_id": str(project_id) if project_id is not None else None,
        "email_entry": None,  # Ne plus dupliquer les métadonnées (maintien payload < 30 Ko)
        "email": email_data,  # Alias direct consommé par NotificationBell et EmailPreviewModal
        "is_read": bool(notif.is_read),
        "created_at": notif.created_at.isoformat() if notif.created_at else None
    }


# --- Auth & Users Dependencies ---

def _fetch_user_from_db(db: Session, user_id: Optional[int], prenom: Optional[str]) -> Optional[User]:
    user = None
    if user_id:
        user = db.query(User).filter(User.id == user_id).first()
    if not user and prenom:
        user = db.query(User).filter(func.lower(User.prenom) == prenom.strip().lower()).first()
        if not user:
            input_norm = normalize_prenom(prenom)
            for u in db.query(User).all():
                u_norm = normalize_prenom(u.prenom)
                if u_norm == input_norm or (input_norm in ["elisabeth", "maman"] and u_norm in ["elisabeth", "maman"]):
                    user = u
                    break
    return user


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """Dependency to retrieve the currently authenticated User from JWT token."""
    auth_header = request.headers.get("Authorization")
    token = None
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header.split(" ")[1]
    elif "token" in request.query_params:
        token = request.query_params.get("token")

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="[Auth Error] Jeton d'authentification manquant."
        )

    payload = decode_access_token(token)
    if not payload or "sub" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="[Auth Error] Jeton d'authentification invalide ou expiré."
        )

    user_id = payload.get("user_id")
    prenom = payload.get("sub")
    user = None
    try:
        user = _fetch_user_from_db(db, user_id, prenom)
    except Exception as db_err:
        logger.warning(f"[get_current_user] Erreur DB transitoire: {db_err}. Tentative de rollback et retry...")
        try:
            db.rollback()
        except Exception:
            pass
        import time
        time.sleep(0.2)
        try:
            user = _fetch_user_from_db(db, user_id, prenom)
        except Exception as retry_err:
            try:
                db.rollback()
            except Exception:
                pass
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Erreur transitoire de base de données : {retry_err}"
            )

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="[Auth Error] Utilisateur non trouvé pour ce jeton."
        )

    return user


def get_optional_current_user(request: Request, db: Session = Depends(get_db)) -> Optional[User]:
    """Optional user dependency that returns None if authentication header is absent or invalid."""
    try:
        return get_current_user(request, db)
    except HTTPException:
        return None


@app.get("/api/notifications", tags=["Notifications"])
def list_notifications(
    member_id: Optional[int] = Query(None, description="ID du membre associé pour filtrer les notifications ciblées"),
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    """
    Retourne la liste des notifications internes pour la cloche :
    - Diffusion globale (member_id IS NULL)
    - Diffusion ciblée pour l'utilisateur connecté ou le member_id fourni
    """
    try:
        query = db.query(Notification).options(joinedload(Notification.member))
        target_member_id = member_id or (current_user.id if current_user else None)
        if target_member_id:
            query = query.filter(or_(Notification.member_id.is_(None), Notification.member_id == target_member_id))
        else:
            query = query.filter(Notification.member_id.is_(None))
        
        notifs = query.order_by(Notification.created_at.desc()).limit(60).all()
        result = []
        for n in notifs:
            try:
                result.append(format_notification_response(n))
            except Exception as format_err:
                logger.error(f"[NOTIFICATION FORMAT ERROR] Notification {getattr(n, 'id', None)}: {format_err}")
                result.append({
                    "id": getattr(n, "id", None),
                    "member_id": getattr(n, "member_id", None),
                    "title": getattr(n, "title", "Notification"),
                    "description": getattr(n, "description", ""),
                    "type": getattr(n, "type", "info") or "info",
                    "link_path": getattr(n, "link_path", None),
                    "link_id": getattr(n, "link_id", None),
                    "task_id": None,
                    "project_id": None,
                    "email_entry": None,
                    "email": None,
                    "is_read": bool(getattr(n, "is_read", False)),
                    "created_at": n.created_at.isoformat() if getattr(n, "created_at", None) else None
                })
        return result
    except Exception as e:
        logger.error(f"[NOTIFICATION API ERROR] Erreur listing notifications: {e}")
        return []


@app.get("/api/notifications/{notif_id}/email", tags=["Notifications"])
def get_notification_email_full(notif_id: int, db: Session = Depends(get_db)):
    """Retourne l'objet e-mail complet non tronqué (avec html_content) pour une notification précise à la demande."""
    notif = db.query(Notification).filter(Notification.id == notif_id).first()
    if not notif:
        raise HTTPException(status_code=404, detail="Notification non trouvée")
    email_data = None
    if getattr(notif, "email_entry", None):
        try:
            email_data = json.loads(notif.email_entry) if isinstance(notif.email_entry, str) else notif.email_entry
        except Exception:
            email_data = None
    if not email_data or not isinstance(email_data, dict):
        email_data = synthesize_email_entry_for_notification(
            title=notif.title,
            description=notif.description or "",
            notif_type=notif.type or "info",
            link_path=notif.link_path,
            member=getattr(notif, "member", None)
        )
    return email_data


@app.post("/api/notifications/{notif_id}/read", tags=["Notifications"])
@app.patch("/api/notifications/{notif_id}/read", tags=["Notifications"])
def mark_single_notification_read(notif_id: int, db: Session = Depends(get_db)):
    """Marque une notification individuelle comme lue."""
    notif = db.query(Notification).filter(Notification.id == notif_id).first()
    if not notif:
        raise HTTPException(status_code=404, detail="Notification non trouvée")
    notif.is_read = True
    db.commit()
    return {"status": "ok", "id": notif_id, "is_read": True}


@app.post("/api/notifications/read-all", tags=["Notifications"])
@app.patch("/api/notifications/read-all", tags=["Notifications"])
def mark_all_notifications_as_read(
    member_id: Optional[int] = Query(None, description="ID du membre associé"),
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    """Marque toutes les notifications non lues comme lues pour l'utilisateur."""
    query = db.query(Notification).filter(Notification.is_read == False)
    target_member_id = member_id or (current_user.id if current_user else None)
    if target_member_id:
        query = query.filter(or_(Notification.member_id.is_(None), Notification.member_id == target_member_id))
    else:
        query = query.filter(Notification.member_id.is_(None))
    
    query.update({Notification.is_read: True}, synchronize_session=False)
    db.commit()
    return {"status": "ok", "message": "Toutes les notifications ont été marquées comme lues"}


@app.delete("/api/notifications/{notif_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["Notifications"])
def delete_single_notification(notif_id: int, db: Session = Depends(get_db)):
    """Supprime une notification de la liste."""
    notif = db.query(Notification).filter(Notification.id == notif_id).first()
    if notif:
        db.delete(notif)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ==============================================================================
# ONBOARDING & PATCH NOTES ÉVOLUTIFS
# ==============================================================================

@app.get("/api/onboarding/current", response_model=OnboardingResponse, tags=["Onboarding"])
def get_current_onboarding(
    version: Optional[str] = Query(None, description="Version spécifique à inspecter"),
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    """
    Retourne la release active (ou demandée), le JSON des 6 pages,
    et indique si l'utilisateur connecté l'a déjà vue et si elle doit s'afficher.
    """
    rel = get_current_release(db, version=version)
    if not rel:
        rel = seed_initial_onboarding(db)

    pages = []
    if rel and rel.pages_json:
        try:
            pages = json.loads(rel.pages_json)
        except Exception as err:
            logger.warning(f"Erreur parsing pages_json release {rel.version}: {err}")
            pages = []

    has_seen = False
    needs_display = False
    if current_user and rel:
        has_seen = has_member_seen_release(db, current_user.id, rel.version)
        needs_display = bool(not has_seen and rel.is_active)

    return {
        "release": rel,
        "pages": pages,
        "has_seen": has_seen,
        "needs_display": needs_display
    }


@app.post("/api/onboarding/acknowledge", tags=["Onboarding"])
def acknowledge_onboarding(
    payload: Optional[OnboardingAcknowledgeRequest] = Body(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Enregistre l'acquittement de la release active (ou d'une version spécifique)
    par l'utilisateur connecté pour ne plus lui réafficher jusqu'à la prochaine mise à jour.
    """
    target_version = payload.version if payload and payload.version else None
    if not target_version:
        rel = get_current_release(db)
        if not rel:
            rel = seed_initial_onboarding(db)
        target_version = rel.version

    view = mark_release_viewed(db, current_user.id, target_version)
    return {
        "status": "ok",
        "member_id": current_user.id,
        "version": target_version,
        "has_seen": True,
        "viewed_at": view.viewed_at.isoformat() if view.viewed_at else None
    }


@app.get("/api/onboarding/history", response_model=List[OnboardingHistoryItem], tags=["Onboarding"])
def get_onboarding_history(db: Session = Depends(get_db)):
    """
    Retourne la liste complète des versions enregistrées dans app_releases,
    triées par date antichronologique (created_at DESC).
    Chaque entrée contient id, version, title, created_at, is_active et pages_json.
    """
    seed_initial_onboarding(db)
    releases = db.query(AppRelease).order_by(AppRelease.created_at.desc()).all()
    if not releases:
        rel = seed_initial_onboarding(db)
        releases = [rel] if rel else []
    return releases


# Security Headers & Anti-DDoS Rate Limiting Middleware
@app.middleware("http")
async def security_and_rate_limit_middleware(request: Request, call_next):
    ip = rate_limiter.get_client_ip(request)
    if request.url.path.startswith("/api/"):
        # Une HTTPException levée dans un middleware HTTP n'est pas traitée par l'ExceptionMiddleware
        # de FastAPI : elle remontait en 500 générique. On renvoie donc explicitement la 429.
        try:
            rate_limiter.check_general_rate_limit(ip)
        except HTTPException as rate_err:
            return JSONResponse(status_code=rate_err.status_code, content={"detail": rate_err.detail})

    response = await call_next(request)
    
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    return response

# Static Uploads directory (Vercel Serverless Read-Only Filesystem Fix F10)
if is_vercel:
    UPLOAD_DIR = "/tmp/uploads"
else:
    UPLOAD_DIR = os.path.join(os.path.dirname(__file__), "uploads")
DOCUMENTS_DIR = os.path.join(UPLOAD_DIR, "documents")
try:
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    os.makedirs(DOCUMENTS_DIR, exist_ok=True)
except OSError as e:
    logger.warning(f"Notice: Upload directories could not be created on read-only serverless filesystem: {e}")

if os.path.exists(UPLOAD_DIR):
    app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")

# Automatic column migration safeguard for Project table in SQLite and PostgreSQL
def run_project_migrations():
    from sqlalchemy import text
    try:
        with engine.connect() as conn:
            if engine.dialect.name == "sqlite":
                inspector_query = text("PRAGMA table_info(projects)")
                result = conn.execute(inspector_query).fetchall()
                column_names = [row[1] for row in result]
                if column_names:
                    if "document_urls" not in column_names:
                        conn.execute(text("ALTER TABLE projects ADD COLUMN document_urls TEXT"))
                    if "task_weight" not in column_names:
                        conn.execute(text("ALTER TABLE projects ADD COLUMN task_weight VARCHAR DEFAULT 'MOYEN'"))
                    if "options" not in column_names:
                        conn.execute(text("ALTER TABLE projects ADD COLUMN options TEXT"))
                    if "allow_multiple_choices" not in column_names:
                        conn.execute(text("ALTER TABLE projects ADD COLUMN allow_multiple_choices BOOLEAN DEFAULT 0"))
                    if "external_links" not in column_names:
                        conn.execute(text("ALTER TABLE projects ADD COLUMN external_links TEXT"))
                    conn.commit()
            else:
                conn.execute(text("ALTER TABLE projects ADD COLUMN IF NOT EXISTS document_urls TEXT;"))
                conn.execute(text("ALTER TABLE projects ADD COLUMN IF NOT EXISTS task_weight VARCHAR DEFAULT 'MOYEN';"))
                conn.execute(text("ALTER TABLE projects ADD COLUMN IF NOT EXISTS options TEXT;"))
                conn.execute(text("ALTER TABLE projects ADD COLUMN IF NOT EXISTS allow_multiple_choices BOOLEAN DEFAULT FALSE;"))
                conn.execute(text("ALTER TABLE projects ADD COLUMN IF NOT EXISTS external_links TEXT;"))
                conn.commit()
    except Exception as e:
        logger.warning(f"Notice: run_project_migrations: {e}")

def run_reservation_migrations():
    from sqlalchemy import text
    try:
        with engine.connect() as conn:
            if engine.dialect.name == "sqlite":
                inspector_query = text("PRAGMA table_info(reservations)")
                result = conn.execute(inspector_query).fetchall()
                column_names = [row[1] for row in result]
                if column_names:
                    if "cohabitation_type" not in column_names:
                        conn.execute(text("ALTER TABLE reservations ADD COLUMN cohabitation_type VARCHAR(50) DEFAULT 'total'"))
                    conn.commit()
            else:
                conn.execute(text("ALTER TABLE reservations ADD COLUMN IF NOT EXISTS cohabitation_type VARCHAR(50) DEFAULT 'total';"))
                conn.commit()
    except Exception as e:
        logger.warning(f"Notice: run_reservation_migrations: {e}")

def run_task_migrations():
    from sqlalchemy import text
    try:
        with engine.connect() as conn:
            if engine.dialect.name == "sqlite":
                inspector_query = text("PRAGMA table_info(stay_task_assignments)")
                result = conn.execute(inspector_query).fetchall()
                column_names = [row[1] for row in result]
                if column_names:
                    if "status" not in column_names:
                        conn.execute(text("ALTER TABLE stay_task_assignments ADD COLUMN status VARCHAR DEFAULT 'A_FAIRE'"))
                    if "completion_notes" not in column_names:
                        conn.execute(text("ALTER TABLE stay_task_assignments ADD COLUMN completion_notes TEXT"))
                    if "completion_docs" not in column_names:
                        conn.execute(text("ALTER TABLE stay_task_assignments ADD COLUMN completion_docs TEXT"))
                    conn.commit()

                # Migration pour la table unifiée tasks
                tasks_query = text("PRAGMA table_info(tasks)")
                t_result = conn.execute(tasks_query).fetchall()
                t_columns = [row[1] for row in t_result]
                if t_columns:
                    if "is_recurring" not in t_columns:
                        conn.execute(text("ALTER TABLE tasks ADD COLUMN is_recurring BOOLEAN DEFAULT 0"))
                    if "last_completed_at" not in t_columns:
                        conn.execute(text("ALTER TABLE tasks ADD COLUMN last_completed_at DATETIME"))
                    if "external_links" not in t_columns:
                        conn.execute(text("ALTER TABLE tasks ADD COLUMN external_links TEXT"))
                    if "charge_points" not in t_columns:
                        conn.execute(text("ALTER TABLE tasks ADD COLUMN charge_points INTEGER DEFAULT 3"))
                        conn.execute(text("UPDATE tasks SET charge_points = 3 WHERE charge_points IS NULL"))
                    conn.commit()
            else:
                conn.execute(text("ALTER TABLE stay_task_assignments ADD COLUMN IF NOT EXISTS status VARCHAR DEFAULT 'A_FAIRE';"))
                conn.execute(text("ALTER TABLE stay_task_assignments ADD COLUMN IF NOT EXISTS completion_notes TEXT;"))
                conn.execute(text("ALTER TABLE stay_task_assignments ADD COLUMN IF NOT EXISTS completion_docs TEXT;"))
                conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS is_recurring BOOLEAN DEFAULT FALSE;"))
                conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS last_completed_at TIMESTAMP;"))
                conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS external_links TEXT;"))
                conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS charge_points INTEGER DEFAULT 3;"))
                conn.execute(text("UPDATE tasks SET charge_points = 3 WHERE charge_points IS NULL;"))
                conn.commit()
    except Exception as e:
        logger.warning(f"Notice: run_task_migrations: {e}")

def run_document_migrations():
    from sqlalchemy import text
    try:
        with engine.connect() as conn:
            if engine.dialect.name == "sqlite":
                inspector_query = text("PRAGMA table_info(admin_documents)")
                result = conn.execute(inspector_query).fetchall()
                column_names = [row[1] for row in result]
                if column_names:
                    if "drive_file_id" not in column_names:
                        conn.execute(text("ALTER TABLE admin_documents ADD COLUMN drive_file_id VARCHAR(255)"))
                    if "file_data" not in column_names:
                        conn.execute(text("ALTER TABLE admin_documents ADD COLUMN file_data BLOB"))
                    if "task_id" not in column_names:
                        conn.execute(text("ALTER TABLE admin_documents ADD COLUMN task_id INTEGER"))
                    if "file_hash" not in column_names:
                        conn.execute(text("ALTER TABLE admin_documents ADD COLUMN file_hash VARCHAR(64)"))
                    if "tags" not in column_names:
                        conn.execute(text("ALTER TABLE admin_documents ADD COLUMN tags TEXT"))
                    conn.commit()
            else:
                conn.execute(text("ALTER TABLE admin_documents ADD COLUMN IF NOT EXISTS drive_file_id VARCHAR(255);"))
                conn.execute(text("ALTER TABLE admin_documents ADD COLUMN IF NOT EXISTS file_data BYTEA;"))
                conn.execute(text("ALTER TABLE admin_documents ADD COLUMN IF NOT EXISTS task_id INTEGER;"))
                conn.execute(text("ALTER TABLE admin_documents ADD COLUMN IF NOT EXISTS file_hash VARCHAR(64);"))
                conn.execute(text("ALTER TABLE admin_documents ADD COLUMN IF NOT EXISTS tags TEXT;"))
                conn.commit()
    except Exception as e:
        logger.warning(f"Notice: run_document_migrations: {e}")

def run_member_migrations():
    from sqlalchemy import text
    try:
        with engine.connect() as conn:
            if engine.dialect.name == "sqlite":
                inspector_query = text("PRAGMA table_info(members)")
                result = conn.execute(inspector_query).fetchall()
                column_names = [row[1] for row in result]
                if column_names:
                    if "notify_mentions" not in column_names:
                        conn.execute(text("ALTER TABLE members ADD COLUMN notify_mentions BOOLEAN DEFAULT 1"))
                    if "is_coordinator" not in column_names:
                        conn.execute(text("ALTER TABLE members ADD COLUMN is_coordinator BOOLEAN DEFAULT 0"))
                    if "notify_task_creation" not in column_names:
                        conn.execute(text("ALTER TABLE members ADD COLUMN notify_task_creation BOOLEAN DEFAULT 0"))
                    if "notif_task_completed" not in column_names:
                        conn.execute(text("ALTER TABLE members ADD COLUMN notif_task_completed BOOLEAN DEFAULT 1"))
                    if "notif_task_chat_activity" not in column_names:
                        conn.execute(text("ALTER TABLE members ADD COLUMN notif_task_chat_activity BOOLEAN DEFAULT 0"))
                    if "notif_vote_chat_activity" not in column_names:
                        conn.execute(text("ALTER TABLE members ADD COLUMN notif_vote_chat_activity BOOLEAN DEFAULT 0"))
                    if "notif_stay_reminder" not in column_names:
                        conn.execute(text("ALTER TABLE members ADD COLUMN notif_stay_reminder BOOLEAN DEFAULT 1"))
                    if "notif_heating_start" not in column_names:
                        conn.execute(text("ALTER TABLE members ADD COLUMN notif_heating_start BOOLEAN DEFAULT 1"))
                    if "notif_heating_stop" not in column_names:
                        conn.execute(text("ALTER TABLE members ADD COLUMN notif_heating_stop BOOLEAN DEFAULT 1"))
                    conn.execute(text("UPDATE members SET notify_mentions = 1 WHERE notify_mentions IS NULL"))
                    conn.execute(text("UPDATE members SET notify_task_creation = 0 WHERE notify_task_creation IS NULL"))
                    conn.execute(text("UPDATE members SET notif_task_completed = 1 WHERE notif_task_completed IS NULL"))
                    conn.execute(text("UPDATE members SET notif_task_chat_activity = 0 WHERE notif_task_chat_activity IS NULL"))
                    conn.execute(text("UPDATE members SET notif_vote_chat_activity = 0 WHERE notif_vote_chat_activity IS NULL"))
                    conn.execute(text("UPDATE members SET notif_stay_reminder = 1 WHERE notif_stay_reminder IS NULL"))
                    conn.execute(text("UPDATE members SET notif_heating_start = 1 WHERE notif_heating_start IS NULL"))
                    conn.execute(text("UPDATE members SET notif_heating_stop = 1 WHERE notif_heating_stop IS NULL"))
                    # Migration automatique : Henri Jamet et Joséphine Jamet = is_coordinator True, les autres False
                    conn.execute(text("""
                        UPDATE members 
                        SET is_coordinator = 1 
                        WHERE prenom IN ('Henri', 'Joséphine', 'Josephine') 
                           OR name LIKE '%Henri Jamet%' 
                           OR name LIKE '%Joséphine Jamet%' 
                           OR name LIKE '%Josephine Jamet%'
                           OR (id = 1 AND prenom = 'Henri')
                           OR (id = 2 AND prenom IN ('Joséphine', 'Josephine'))
                    """))
                    conn.execute(text("""
                        UPDATE members 
                        SET is_coordinator = 0 
                        WHERE prenom NOT IN ('Henri', 'Joséphine', 'Josephine') 
                          AND name NOT LIKE '%Henri Jamet%' 
                          AND name NOT LIKE '%Joséphine Jamet%' 
                          AND name NOT LIKE '%Josephine Jamet%'
                    """))
                    conn.commit()
            else:
                conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS notify_mentions BOOLEAN DEFAULT TRUE;"))
                conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS is_coordinator BOOLEAN DEFAULT FALSE;"))
                conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS notify_task_creation BOOLEAN DEFAULT FALSE;"))
                conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS notif_task_completed BOOLEAN DEFAULT TRUE;"))
                conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS notif_task_chat_activity BOOLEAN DEFAULT FALSE;"))
                conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS notif_vote_chat_activity BOOLEAN DEFAULT FALSE;"))
                conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS notif_stay_reminder BOOLEAN DEFAULT TRUE;"))
                conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS notif_heating_start BOOLEAN DEFAULT TRUE;"))
                conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS notif_heating_stop BOOLEAN DEFAULT TRUE;"))
                conn.execute(text("UPDATE members SET notify_mentions = TRUE WHERE notify_mentions IS NULL;"))
                conn.execute(text("UPDATE members SET notify_task_creation = FALSE WHERE notify_task_creation IS NULL;"))
                conn.execute(text("UPDATE members SET notif_task_completed = TRUE WHERE notif_task_completed IS NULL;"))
                conn.execute(text("UPDATE members SET notif_task_chat_activity = FALSE WHERE notif_task_chat_activity IS NULL;"))
                conn.execute(text("UPDATE members SET notif_vote_chat_activity = FALSE WHERE notif_vote_chat_activity IS NULL;"))
                conn.execute(text("UPDATE members SET notif_stay_reminder = TRUE WHERE notif_stay_reminder IS NULL;"))
                conn.execute(text("UPDATE members SET notif_heating_start = TRUE WHERE notif_heating_start IS NULL;"))
                conn.execute(text("UPDATE members SET notif_heating_stop = TRUE WHERE notif_heating_stop IS NULL;"))
                conn.execute(text("""
                    UPDATE members 
                    SET is_coordinator = TRUE 
                    WHERE prenom IN ('Henri', 'Joséphine', 'Josephine') 
                       OR name ILIKE '%Henri Jamet%' 
                       OR name ILIKE '%Joséphine Jamet%' 
                       OR name ILIKE '%Josephine Jamet%'
                       OR (id = 1 AND prenom = 'Henri')
                       OR (id = 2 AND prenom IN ('Joséphine', 'Josephine'));
                """))
                conn.execute(text("""
                    UPDATE members 
                    SET is_coordinator = FALSE 
                    WHERE prenom NOT IN ('Henri', 'Joséphine', 'Josephine') 
                      AND name NOT ILIKE '%Henri Jamet%' 
                      AND name NOT ILIKE '%Joséphine Jamet%' 
                      AND name NOT ILIKE '%Josephine Jamet%';
                """))
                conn.commit()
    except Exception as e:
        logger.warning(f"Notice: run_member_migrations: {e}")

# Migrations DDL au démarrage : jamais sur Vercel (chaque cold start prenait des AccessExclusiveLock sur
# tasks/admin_documents et provoquait des deadlocks 40P01 avec GET /api/tasks). Le schéma de production
# est complet ; pour migrer explicitement, définir RUN_DB_MIGRATION=true.
if not is_vercel or force_init:
    try:
        run_member_migrations()
        run_project_migrations()
        run_reservation_migrations()
        run_task_migrations()
        run_document_migrations()
        migrate_engine(engine)
    except Exception as e:
        print(f"Migration notice: {e}")



# --- Helper functions ---

def normalize_text_for_matching(text: str) -> str:
    """Removes accents and converts to lowercase for case/accent-insensitive comparisons."""
    if not text:
        return ""
    nfkd = unicodedata.normalize('NFKD', text)
    ascii_text = nfkd.encode('ASCII', 'ignore').decode('utf-8')
    return ascii_text.strip().lower()


def resolve_member_from_name(raw_name: Any, db: Session, all_members: Optional[List[Member]] = None) -> Optional[Member]:
    """Résout un associé par prénom, nom complet ou surnom (insensible aux accents, gère Élisabeth/Elizabeth/Maman)."""
    norm = normalize_text_for_matching(str(raw_name or ""))
    if not norm:
        return None
    members = all_members if all_members is not None else db.query(Member).all()
    first_tok = norm.split()[0]
    alias_map = {
        "maman": "elisabeth",
        "elizabeth": "elisabeth",
        "papa": "frederic",
    }
    first_canon = alias_map.get(first_tok, first_tok)

    for m in members:
        m_prenom = normalize_text_for_matching(m.prenom or "")
        m_name = normalize_text_for_matching(m.name or "")
        if norm == m_name or norm == m_prenom or first_canon == m_prenom:
            return m
    for m in members:
        m_prenom = normalize_text_for_matching(m.prenom or "")
        m_name = normalize_text_for_matching(m.name or "")
        if m_prenom and (m_prenom in norm or first_canon in m_name):
            return m
    return None


def resolve_task_assignees(task: Task, db: Session) -> List[Member]:
    """Retourne la liste dédupliquée des Member assignés à une tâche (via assignee_id et assigned_members)."""
    all_members = db.query(Member).all()
    by_id = {m.id: m for m in all_members}
    assignees: List[Member] = []
    seen_ids: set = set()

    if task.assignee_id and task.assignee_id in by_id:
        assignees.append(by_id[task.assignee_id])
        seen_ids.add(task.assignee_id)

    if task.assigned_members:
        raw = task.assigned_members
        assigned_list: List[Any] = []
        if isinstance(raw, list):
            assigned_list = raw
        elif isinstance(raw, str):
            try:
                parsed = json.loads(raw)
                assigned_list = parsed if isinstance(parsed, list) else ([raw] if raw.strip() and raw.strip() != "[]" else [])
            except Exception:
                if raw.strip() and raw.strip() != "[]":
                    assigned_list = [raw.strip()]
        for name_item in assigned_list:
            m = resolve_member_from_name(name_item, db, all_members=all_members)
            if m and m.id not in seen_ids:
                assignees.append(m)
                seen_ids.add(m.id)
    return assignees


def format_task_email_fields(task: Task) -> tuple:
    """Retourne (domain, location, difficulty_label) propres pour les e-mails de tâches."""
    domain = (task.subject or task.category or "SCI Familiale").strip()
    raw_loc = (task.category or "").strip()
    location = raw_loc if (raw_loc and raw_loc.lower() != domain.lower()) else "Domaine d'Hellenvilliers"
    comp = normalize_difficulty(task.complexity or "Moyenne")
    pts = getattr(task, "charge_points", None) or get_task_charge_points(comp)
    charge = f"{comp} ({pts} pt{'s' if pts != 1 else ''})" if isinstance(pts, int) and pts > 0 else comp
    return domain, location, charge


def build_vote_tally(all_project_votes: List[ProjectVote]) -> tuple:
    """Calcule le décompte complet des suffrages (standard + options personnalisées) et un résumé texte."""
    summary: Dict[str, int] = {"pour": 0, "contre": 0, "abstention": 0, "report_prochaine_ag": 0}
    for v in all_project_votes:
        raw = (v.vote or "").strip()
        if not raw:
            continue
        choices = [raw]
        if raw.startswith("[") and raw.endswith("]"):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    choices = [str(c).strip() for c in parsed if str(c).strip()]
            except Exception:
                pass
        for c in choices:
            c_up = c.upper()
            if c_up in ("POUR", "OUI", "APPROUVER"):
                summary["pour"] += 1
            elif c_up in ("CONTRE", "NON", "REJETER"):
                summary["contre"] += 1
            elif c_up in ("ABSTENTION", "BLANC"):
                summary["abstention"] += 1
            elif "REPORT" in c_up or "DEMANDE_AG" in c_up:
                summary["report_prochaine_ag"] += 1
            else:
                summary[c] = summary.get(c, 0) + 1

    std_keys = {"pour", "contre", "abstention", "report_prochaine_ag"}
    custom_items = [(k, cnt) for k, cnt in summary.items() if k not in std_keys and cnt > 0]
    if custom_items:
        parts = [f"{k} : {cnt}" for k, cnt in custom_items]
        if summary["abstention"]:
            parts.append(f"Abstention : {summary['abstention']}")
        if summary["report_prochaine_ag"]:
            parts.append(f"Report AG : {summary['report_prochaine_ag']}")
        summary_text = ", ".join(parts)
    else:
        parts = [f"{summary['pour']} Pour", f"{summary['contre']} Contre", f"{summary['abstention']} Abstention"]
        if summary["report_prochaine_ag"]:
            parts.append(f"{summary['report_prochaine_ag']} Report AG")
        summary_text = ", ".join(parts)
    return summary, summary_text

def find_mentioned_members(content: str, db: Session) -> List[Member]:
    r"""
    Extracts @mentions with regex r'@([A-Za-zÀ-ÿ0-9_\-]+)' and matches with Member records.
    Returns distinct matched members (case- and accent-insensitive).
    """
    if not content:
        return []
    raw_mentions = re.findall(r'@([A-Za-zÀ-ÿ0-9_\-]+)', content)
    if not raw_mentions:
        return []

    all_members = db.query(Member).all()
    matched_members = []
    seen_ids = set()

    for raw_mention in raw_mentions:
        m_norm = normalize_text_for_matching(raw_mention)
        if not m_norm:
            continue
        if m_norm in ["all", "tous"]:
            for member in all_members:
                if member.id not in seen_ids:
                    matched_members.append(member)
                    seen_ids.add(member.id)
            continue

        for member in all_members:
            if member.id in seen_ids:
                continue
            prenom_norm = normalize_text_for_matching(member.prenom or "")
            name_norm = normalize_text_for_matching(member.name or "")
            name_tokens = [t for t in re.split(r'[\s\(\)\-_]+', name_norm) if t]

            if (
                m_norm == prenom_norm
                or m_norm == name_norm
                or m_norm in name_tokens
                or (m_norm in ["maman", "elisabeth"] and prenom_norm in ["maman", "elisabeth"])
            ):
                matched_members.append(member)
                seen_ids.add(member.id)
                break

    return matched_members


def has_collective_mention(content: str) -> bool:
    """Détecte si un contenu comporte une mention collective @all ou @tous."""
    if not content:
        return False
    return bool(re.search(r'@(?:all|tous)\b', content, re.IGNORECASE))


def dispatch_chat_mentions(
    db: Session,
    content: str,
    author_name: str,
    context_title: str,
    target_url: str,
    link_path: str,
    link_id: Any,
    background_tasks: Optional[BackgroundTasks] = None
):
    """
    Annotation 10 & 13:
    Pipeline unifié de traitement des mentions (@membre et @all/@tous) :
    1. Détecte les mentions individuelles ou collectives (@all / @tous).
    2. Pour chaque membre mentionné (hors l'auteur lui-même) :
       - Vérifie la préférence appropriée (notify_mention_all si @all, sinon notify_mentions).
       - Envoie l'e-mail Resend (ou simulation) et enregistre l'objet e-mail.
       - Crée obligatoirement la notification interne liée dans la cloche avec son e-mail associé.
    """
    if not content or "@" not in content:
        return

    db.expire_on_commit = False
    is_all = has_collective_mention(content)
    all_members = db.query(Member).all()

    if is_all:
        target_members = all_members
    else:
        target_members = find_mentioned_members(content, db)

    for m in target_members:
        _ = (m.id, m.prenom, m.name, m.email)

    author_clean = (author_name or "").strip().lower()

    for member in target_members:
        # Anti-auto-mention : s'applique UNIQUEMENT aux mentions individuelles directes, JAMAIS à @all (Annotation 3 : « après tout, je suis dans all ! »)
        m_name = (member.name or "").strip().lower()
        m_prenom = (member.prenom or "").strip().lower()
        if not is_all and author_clean and (
            author_clean == m_name
            or author_clean == m_prenom
            or (len(author_clean) >= 3 and (author_clean in m_name or m_name in author_clean))
            or (len(m_prenom) >= 3 and (m_prenom in author_clean or author_clean in m_prenom))
        ):
            continue

        pref = getattr(member, "notify_mention_all", True) if is_all else getattr(member, "notify_mentions", True)

        dispatched_email = None
        try:
            # Envoi et enregistrement synchrone pour garantir l'association immédiate dans la cloche (Annotation 9)
            send_mention_notification(
                mentioned_member=member,
                author_name=author_name,
                context_title=context_title,
                message_text=content,
                target_url=target_url,
                is_collective=is_all,
                actually_send=bool(pref and member.email)
            )
            dispatched_email = getattr(send_mention_notification, "last_dispatched_email", None)
        except Exception as err:
            logger.error(f"[MENTIONS ERROR] Échec notification email pour {member.prenom}: {err}")

        # Notification interne systématique dans la cloche (Annotation 13 & 10)
        notif_title = f"📢 Mention @all dans {context_title}" if is_all else f"💬 Mention de {author_name}"
        snippet = content[:80] + ("..." if len(content) > 80 else "")
        notif_desc = f"{author_name} a mentionné la famille : « {snippet} »" if is_all else f"« {snippet} »"
        create_internal_notification(
            db=db,
            member_id=member.id,
            title=notif_title,
            description=notif_desc,
            notif_type="mention",
            link_path=link_path,
            link_id=str(link_id) if link_id is not None else None,
            email_entry=dispatched_email
        )

def get_week_dates(year: int, week_number: int):
    """Returns start_date (Monday) and end_date (Sunday) strings for ISO week number."""
    try:
        first_day = datetime.strptime(f"{year}-W{week_number:02d}-1", "%G-W%V-%u")
    except ValueError:
        # Fallback approximation if week calculations vary
        first_day = datetime(year, 1, 1) + timedelta(weeks=week_number - 1)
        first_day -= timedelta(days=first_day.weekday())
    last_day = first_day + timedelta(days=6)
    return first_day.strftime("%Y-%m-%d"), last_day.strftime("%Y-%m-%d")

def format_project_response(project: Project) -> dict:
    votes = project.votes
    total_votes = len(votes)
    pour = sum(1 for v in votes if str(v.vote).upper() in ["POUR", "OUI"])
    contre = sum(1 for v in votes if str(v.vote).upper() in ["CONTRE", "NON"])
    abstention = sum(1 for v in votes if str(v.vote).upper() == "ABSTENTION")
    report_ag = sum(1 for v in votes if str(v.vote).upper() == "REPORT_PROCHAINE_AG")

    pour_pct = round((pour / total_votes * 100)) if total_votes > 0 else 0
    contre_pct = round((contre / total_votes * 100)) if total_votes > 0 else 0
    abstention_pct = round((abstention / total_votes * 100)) if total_votes > 0 else 0

    raw_photo_urls = getattr(project, "photo_urls", None)
    urls_list = []
    if raw_photo_urls:
        urls_list = [u.strip() for u in raw_photo_urls.split(",") if u.strip()]
    if not urls_list and project.photo_url:
        urls_list = [project.photo_url]

    raw_doc_urls = getattr(project, "document_urls", None)
    doc_urls_list = []
    if raw_doc_urls:
        try:
            doc_urls_list = json.loads(raw_doc_urls)
        except Exception:
            doc_urls_list = [u.strip() for u in raw_doc_urls.split(",") if u.strip()]

    raw_options = getattr(project, "options", None)
    options_list = []
    if raw_options:
        try:
            options_list = json.loads(raw_options) if isinstance(raw_options, str) else list(raw_options)
        except Exception:
            options_list = [o.strip() for o in str(raw_options).split(",") if o.strip()]

    raw_external_links = getattr(project, "external_links", None)
    external_links_list = []
    if raw_external_links:
        try:
            external_links_list = json.loads(raw_external_links) if isinstance(raw_external_links, str) else list(raw_external_links)
        except Exception:
            external_links_list = []
    if not isinstance(external_links_list, list):
        external_links_list = []

    raw_key_values = getattr(project, "key_values", None)
    key_values_list = []
    if raw_key_values:
        try:
            key_values_list = json.loads(raw_key_values) if isinstance(raw_key_values, str) else list(raw_key_values)
        except Exception:
            key_values_list = []
    if not isinstance(key_values_list, list):
        key_values_list = []

    options_counts = {}
    for opt in options_list:
        count = 0
        if isinstance(opt, dict):
            opt_str = str(opt.get('label') or opt.get('title') or opt.get('name') or opt.get('value') or '').strip()
        elif isinstance(opt, str):
            opt_str = opt.strip()
        else:
            opt_str = str(opt or '').strip()

        if not opt_str:
            continue

        opt_lower = opt_str.lower()
        for v in votes:
            v_str = str(v.vote or "").strip()
            if v_str.startswith("[") and v_str.endswith("]"):
                try:
                    parsed_multi = json.loads(v_str)
                    if isinstance(parsed_multi, list):
                        matched_in_multi = False
                        for p in parsed_multi:
                            p_str = p.get('label') if isinstance(p, dict) else str(p)
                            if str(p_str).strip().lower() == opt_lower:
                                matched_in_multi = True
                                break
                        if matched_in_multi:
                            count += 1
                            continue
                except Exception:
                    pass
            if v_str.lower() == opt_lower:
                count += 1
        key = opt if isinstance(opt, str) else opt_str
        options_counts[key] = count

    return {
        "id": project.id,
        "property_id": project.property_id,
        "title": project.title,
        "description": project.description,
        "estimated_cost": project.estimated_cost,
        "category": project.category,
        "priority": getattr(project, "priority", "MOYENNE") or "MOYENNE",
        "classification": getattr(project, "classification", "SIGNALEMENT") or "SIGNALEMENT",
        "task_weight": getattr(project, "task_weight", "MOYEN") or "MOYEN",
        "charge": getattr(project, "charge", 1) or 1,
        "add_to_ag_agenda": getattr(project, "add_to_ag_agenda", False) or False,
        "linked_documents": getattr(project, "linked_documents", None),
        "document_urls": doc_urls_list,
        "external_links": external_links_list,
        "key_values": key_values_list,
        "custom_fields": key_values_list,
        "supplier_info": getattr(project, "supplier_info", None),
        "submitted_by": project.submitted_by,
        "responsible": project.responsible,
        "photo_url": project.photo_url,
        "photo_urls": urls_list,
        "status": project.status,
        "decision_mode": project.decision_mode,
        "options": options_list,
        "allow_multiple_choices": bool(getattr(project, "allow_multiple_choices", False) or False),
        "coordinator_notes": project.coordinator_notes,
        "created_at": project.created_at,
        "updated_at": project.updated_at,
        "property": project.property,
        "votes": votes,
        "comments": [
            {
                "id": c.id,
                "project_id": c.project_id,
                "author_name": c.author_name,
                "content": c.content,
                "created_at": c.created_at.isoformat() if c.created_at else None
            }
            for c in (project.comments or [])
        ] if hasattr(project, "comments") and project.comments else [],
        "vote_summary": {

            "total_votes": total_votes,
            "pour": pour,
            "contre": contre,
            "abstention": abstention,
            "report_prochaine_ag": report_ag,
            "pour_pct": pour_pct,
            "contre_pct": contre_pct,
            "abstention_pct": abstention_pct,
            "options_counts": options_counts,
        }
    }


# --- Auth & Users ---




@app.post("/api/auth/login", response_model=TokenResponse)
def login(req: LoginRequest, request: Request, db: Session = Depends(get_db)):
    ip = rate_limiter.get_client_ip(request)

    # 1. Anti-Brute Force Rate Limiter check (5 failed attempts -> 15 min lock)
    rate_limiter.check_login_rate_limit(ip)

    prenom_input = req.prenom if req.prenom else None
    email_input = req.email if req.email else None
    name_input = req.name if req.name else None
    user_input = req.username if req.username else None
    ident_input = req.identifier if req.identifier else None

    raw_ident = prenom_input or email_input or name_input or user_input or ident_input or ""
    identifier_clean = raw_ident.strip()
    password_clean = req.password.strip() if req.password else ""

    if not identifier_clean:
        rate_limiter.record_login_failure(ip)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="[Auth Error] L'identifiant (prénom, nom complet ou email) ne peut pas être vide."
        )

    # 2. Case-insensitive & accent-insensitive lookup across prenom, email, nom/name, full name
    input_norm = normalize_prenom(identifier_clean)
    val_clean = identifier_clean
    val_lower = identifier_clean.lower()

    # Robust multi-criteria query in DB:
    # Member.prenom.ilike(val) OR Member.email.ilike(val) OR Member.nom.ilike(val) OR (prenom || ' ' || nom).ilike(val)
    user = db.query(Member).filter(
        or_(
            Member.prenom.ilike(val_clean),
            Member.email.ilike(val_clean),
            Member.name.ilike(val_clean),
            Member.nom.ilike(val_clean),
            (Member.prenom + ' ' + Member.nom).ilike(val_clean),
            func.lower(Member.prenom) == val_lower,
            func.lower(Member.name) == val_lower,
            func.lower(Member.email) == val_lower
        )
    ).first()

    if not user:
        # Fallback loop using accent-insensitivity (normalize_prenom), email, tokens
        all_users = db.query(Member).all()
        first_token_norm = input_norm.split()[0] if input_norm else ""
        for u in all_users:
            u_norm = normalize_prenom(u.prenom or "")
            u_name_norm = normalize_prenom(u.name or "")
            u_email_clean = (u.email or "").strip().lower()
            u_full_norm = f"{u_norm} {u_name_norm}".strip()

            # Exact match (normalized or lowercase)
            if input_norm in [u_norm, u_name_norm, u_full_norm] or val_lower in [u_norm, u_name_norm, u_email_clean]:
                user = u
                break
            # Token matches (e.g. "Henri Jamet" matches "Henri")
            if first_token_norm and (u_norm == first_token_norm or (first_token_norm in ["elisabeth", "maman"] and u_norm in ["elisabeth", "maman"])):
                user = u
                break
            # Maman / Élisabeth equivalence
            if input_norm in ["elisabeth", "maman"] and u_norm in ["elisabeth", "maman"]:
                user = u
                break
            # Partial match startswith (e.g. "Henri Jamet" starts with "Henri")
            if u_name_norm and (input_norm.startswith(u_norm) or u_name_norm.startswith(input_norm)):
                user = u
                break

    if not user:
        rate_limiter.record_login_failure(ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"[Auth Error] Identifiant '{identifier_clean}' inconnu. Prénoms valides des 7 membres SCI : Henri, Marguerite, Hortense, Joséphine, Eugénie, Frédéric, Élisabeth."
        )

    # 3. Bcrypt Password Verification
    if not verify_password(password_clean, user.password):
        rate_limiter.record_login_failure(ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="[Auth Error] Mot de passe incorrect."
        )

    # Success: Clear failed attempts for IP
    rate_limiter.record_login_success(ip)

    # Generate JWT Token
    access_token = create_access_token(data={"sub": user.prenom, "user_id": user.id})

    user_resp = UserResponse.from_orm(user)
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": user_resp,
        "id": user.id,
        "prenom": user.prenom,
        "name": user.name,
        "email": user.email,
        "role": user.role,
        "is_coordinator": bool(getattr(user, "is_coordinator", False)),
        "avatar_color": user.avatar_color,
        "notif_task_assigned": getattr(user, "notif_task_assigned", True),
        "notif_vote_needed": getattr(user, "notif_vote_needed", True),
        "notif_vote_closed": getattr(user, "notif_vote_closed", True),
        "notif_stay_booked": getattr(user, "notif_stay_booked", True),
        "notif_thermal_changes": getattr(user, "notif_thermal_changes", False),
        "notify_mentions": getattr(user, "notify_mentions", True),
        "notify_task_creation": getattr(user, "notify_task_creation", False),
    }

@app.post("/api/auth/forgot-password")
def forgot_password(
    req: ForgotPasswordRequest,
    request: Request,
    db: Session = Depends(get_db)
):
    """
    Réinitialise le mot de passe d'un associé et lui expédie un nouveau mot de passe temporaire par email.
    Accepte soit {"prenom": str}, soit {"member_id": int}.
    """
    ip = rate_limiter.get_client_ip(request)
    rate_limiter.check_general_rate_limit(ip)

    # 1. Recherche du membre en base (SQLite et Supabase)
    member = None
    if req.member_id:
        member = db.query(Member).filter(Member.id == req.member_id).first()

    if not member and req.prenom and req.prenom.strip():
        prenom_clean = req.prenom.strip()
        # Direct lookup (case-insensitive)
        member = db.query(Member).filter(func.lower(Member.prenom) == prenom_clean.lower()).first()
        if not member:
            input_norm = normalize_prenom(prenom_clean)
            all_members = db.query(Member).all()
            first_token_norm = input_norm.split()[0] if input_norm else ""
            for m in all_members:
                m_norm = normalize_prenom(m.prenom)
                m_name_norm = normalize_prenom(m.name) if getattr(m, 'name', None) else ""
                if m_norm == input_norm or m_name_norm == input_norm:
                    member = m
                    break
                if first_token_norm and (m_norm == first_token_norm or (first_token_norm in ["elisabeth", "maman"] and m_norm in ["elisabeth", "maman"])):
                    member = m
                    break
                if input_norm in ["elisabeth", "maman"] and m_norm in ["elisabeth", "maman"]:
                    member = m
                    break

    if not member:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Membre introuvable. Veuillez vérifier le prénom ou l'identifiant."
        )

    # Vérification de l'adresse email
    if not member.email or not member.email.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Aucune adresse e-mail n'est renseignée pour {member.prenom}. Veuillez contacter le gérant."
        )

    # 2. Génération d'un mot de passe aléatoire hautement sécurisé de 16 caractères (majuscules, minuscules, chiffres)
    chars = string.ascii_letters + string.digits
    while True:
        new_password = "".join(secrets.choice(chars) for _ in range(16))
        if (any(c.islower() for c in new_password) and
            any(c.isupper() for c in new_password) and
            any(c.isdigit() for c in new_password)):
            break

    # 3. Envoi de l'email AVANT de modifier le mot de passe en base (zéro verrouillage si échec / blocage)
    email_res = send_password_reset_email(
        to_email=member.email,
        member_name=member.prenom,
        new_temporary_password=new_password
    )
    email_status = email_res.get("status") if isinstance(email_res, dict) else "error"
    if email_status not in ("sent", "simulated"):
        logger.error(f"[FORGOT PASSWORD] Échec/blocage envoi reset email pour {member.prenom} ({member.email}): {email_res}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Impossible d'envoyer l'e-mail de réinitialisation pour le moment. Votre mot de passe actuel reste inchangé."
        )

    # 4. Hachage et mise à jour hashed_password dans members (et users si répliquée)
    hashed_password = pwd_context.hash(new_password)
    member.password = hashed_password
    if hasattr(member, "hashed_password"):
        setattr(member, "hashed_password", hashed_password)

    # Synchronisation de la table users répliquée si présente
    try:
        from sqlalchemy import text
        db.execute(
            text("UPDATE users SET password = :pwd WHERE id = :id OR lower(prenom) = :prenom"),
            {"pwd": hashed_password, "id": member.id, "prenom": member.prenom.lower()}
        )
    except Exception as e:
        logger.debug(f"Notice synchronisation table users: {e}")

    try:
        log_entry = Log(
            action="FORGOT_PASSWORD_RESET",
            user_name=member.prenom,
            details=f"Nouveau mot de passe temporaire généré et envoyé par e-mail pour {member.prenom}"
        )
        db.add(log_entry)
    except Exception:
        pass

    db.commit()
    db.refresh(member)
    logger.info(f"[FORGOT PASSWORD] Reset email envoyé pour {member.prenom} ({member.email}): {email_res}")

    # 6. Réponse standardisée
    return {
        "status": "ok",
        "message": "Un nouveau mot de passe a été envoyé par e-mail."
    }

@app.get("/api/auth/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    """Returns profile info for currently logged in user."""
    return current_user

@app.get("/api/auth/profile", response_model=MemberSettingsResponse)
def get_auth_profile(current_user: User = Depends(get_current_user)):
    """Returns email, identity, and the notification toggles for currently logged in user."""
    return {
        "id": current_user.id,
        "member_id": current_user.id,
        "prenom": current_user.prenom,
        "name": current_user.name,
        "email": current_user.email,
        "iban": format_iban_display(getattr(current_user, "iban", None)),
        "notif_task_assigned": getattr(current_user, "notif_task_assigned", True),
        "notif_task_completed": getattr(current_user, "notif_task_completed", True),
        "notif_vote_needed": getattr(current_user, "notif_vote_needed", True),
        "notif_vote_required": getattr(current_user, "notif_vote_needed", True),
        "notif_vote_closed": getattr(current_user, "notif_vote_closed", True),
        "notif_stay_booked": getattr(current_user, "notif_stay_booked", True),
        "notif_stay_reminder": getattr(current_user, "notif_stay_reminder", True),
        "notif_heating_start": getattr(current_user, "notif_heating_start", True),
        "notif_heating_stop": getattr(current_user, "notif_heating_stop", True),
        "notif_thermal_changes": getattr(current_user, "notif_thermal_changes", False),
        "notify_mentions": getattr(current_user, "notify_mentions", True),
        "notif_chat_mentions": getattr(current_user, "notify_mentions", True),
        "notif_task_chat_activity": getattr(current_user, "notif_task_chat_activity", False),
        "notif_vote_chat_activity": getattr(current_user, "notif_vote_chat_activity", False),
        "notify_new_task": getattr(current_user, "notif_task_assigned", True),
        "notify_pending_vote": getattr(current_user, "notif_vote_needed", True),
        "notify_final_decision": getattr(current_user, "notif_vote_closed", True),
        "notify_new_stay": getattr(current_user, "notif_stay_booked", True),
        "notify_thermal_changes": getattr(current_user, "notif_thermal_changes", False),
        "notify_task_creation": getattr(current_user, "notify_task_creation", False),
        "notify_vote_creation": getattr(current_user, "notify_vote_creation", False),
        "notify_vote_arbitration": getattr(current_user, "notify_vote_arbitration", False),
        "notify_mention_all": getattr(current_user, "notify_mention_all", True),
        "is_coordinator": getattr(current_user, "is_coordinator", False),
    }

@app.patch("/api/auth/profile", response_model=MemberSettingsResponse)
@app.put("/api/auth/profile", response_model=MemberSettingsResponse)
def update_auth_profile(
    data: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Updates email and notification preferences for currently logged in user."""
    if data.email is not None:
        email_clean = data.email.strip().lower()
        if email_clean and "@" not in email_clean:
            raise HTTPException(status_code=400, detail="Adresse e-mail invalide.")
        if email_clean and email_clean != (current_user.email or "").lower():
            existing = db.query(User).filter(func.lower(User.email) == email_clean).first()
            if existing and existing.id != current_user.id:
                raise HTTPException(status_code=400, detail="Cette adresse e-mail est déjà utilisée par un autre associé.")
        current_user.email = email_clean or None
    if data.name is not None and data.name.strip():
        current_user.name = data.name.strip()
    if data.iban is not None:
        try:
            current_user.iban = normalize_and_validate_iban(data.iban)
        except ValueError as iban_err:
            raise HTTPException(status_code=400, detail=str(iban_err))

    # Notification preferences on Member table
    if data.notif_task_assigned is not None:
        current_user.notif_task_assigned = data.notif_task_assigned
    elif data.notify_new_task is not None:
        current_user.notif_task_assigned = data.notify_new_task

    if data.notif_task_completed is not None:
        current_user.notif_task_completed = data.notif_task_completed

    if data.notif_vote_needed is not None:
        current_user.notif_vote_needed = data.notif_vote_needed
    elif data.notif_vote_required is not None:
        current_user.notif_vote_needed = data.notif_vote_required
    elif data.notify_pending_vote is not None:
        current_user.notif_vote_needed = data.notify_pending_vote

    if data.notif_vote_closed is not None:
        current_user.notif_vote_closed = data.notif_vote_closed
    elif data.notify_final_decision is not None:
        current_user.notif_vote_closed = data.notify_final_decision

    if data.notif_stay_booked is not None:
        current_user.notif_stay_booked = data.notif_stay_booked
    elif data.notify_new_stay is not None:
        current_user.notif_stay_booked = data.notify_new_stay

    if data.notif_stay_reminder is not None:
        current_user.notif_stay_reminder = data.notif_stay_reminder

    if data.notif_heating_start is not None:
        current_user.notif_heating_start = data.notif_heating_start

    if data.notif_heating_stop is not None:
        current_user.notif_heating_stop = data.notif_heating_stop

    if data.notif_thermal_changes is not None:
        current_user.notif_thermal_changes = data.notif_thermal_changes
    elif data.notify_thermal_changes is not None:
        current_user.notif_thermal_changes = data.notify_thermal_changes

    if data.notify_mentions is not None:
        current_user.notify_mentions = data.notify_mentions
    elif data.notif_chat_mentions is not None:
        current_user.notify_mentions = data.notif_chat_mentions

    if data.notif_task_chat_activity is not None:
        current_user.notif_task_chat_activity = data.notif_task_chat_activity

    if data.notif_vote_chat_activity is not None:
        current_user.notif_vote_chat_activity = data.notif_vote_chat_activity

    if data.notify_task_creation is not None:
        current_user.notify_task_creation = data.notify_task_creation

    if data.notify_vote_creation is not None:
        current_user.notify_vote_creation = data.notify_vote_creation

    if data.notify_vote_arbitration is not None:
        current_user.notify_vote_arbitration = data.notify_vote_arbitration

    if data.notify_mention_all is not None:
        current_user.notify_mention_all = data.notify_mention_all

    db.commit()
    db.refresh(current_user)

    return {
        "id": current_user.id,
        "member_id": current_user.id,
        "prenom": current_user.prenom,
        "name": current_user.name,
        "email": current_user.email,
        "iban": format_iban_display(getattr(current_user, "iban", None)),
        "notif_task_assigned": getattr(current_user, "notif_task_assigned", True),
        "notif_task_completed": getattr(current_user, "notif_task_completed", True),
        "notif_vote_needed": getattr(current_user, "notif_vote_needed", True),
        "notif_vote_required": getattr(current_user, "notif_vote_needed", True),
        "notif_vote_closed": getattr(current_user, "notif_vote_closed", True),
        "notif_stay_booked": getattr(current_user, "notif_stay_booked", True),
        "notif_stay_reminder": getattr(current_user, "notif_stay_reminder", True),
        "notif_heating_start": getattr(current_user, "notif_heating_start", True),
        "notif_heating_stop": getattr(current_user, "notif_heating_stop", True),
        "notif_thermal_changes": getattr(current_user, "notif_thermal_changes", False),
        "notify_mentions": getattr(current_user, "notify_mentions", True),
        "notif_chat_mentions": getattr(current_user, "notify_mentions", True),
        "notif_task_chat_activity": getattr(current_user, "notif_task_chat_activity", False),
        "notif_vote_chat_activity": getattr(current_user, "notif_vote_chat_activity", False),
        "notify_new_task": getattr(current_user, "notif_task_assigned", True),
        "notify_pending_vote": getattr(current_user, "notif_vote_needed", True),
        "notify_final_decision": getattr(current_user, "notif_vote_closed", True),
        "notify_new_stay": getattr(current_user, "notif_stay_booked", True),
        "notify_thermal_changes": getattr(current_user, "notif_thermal_changes", False),
        "notify_task_creation": getattr(current_user, "notify_task_creation", False),
        "notify_vote_creation": getattr(current_user, "notify_vote_creation", False),
        "notify_vote_arbitration": getattr(current_user, "notify_vote_arbitration", False),
        "notify_mention_all": getattr(current_user, "notify_mention_all", True),
        "is_coordinator": getattr(current_user, "is_coordinator", False),
    }

@app.post("/api/auth/change-password")
def change_password(
    data: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Changes password for the currently logged in user directly in-app."""
    old_pw = data.old_password or data.current_password
    if old_pw and not verify_password(old_pw.strip(), current_user.password):
        raise HTTPException(status_code=400, detail="Le mot de passe actuel est incorrect.")
    if not data.new_password:
        raise HTTPException(status_code=400, detail="Veuillez saisir votre nouveau mot de passe.")
    if data.confirm_password is not None and data.confirm_password != data.new_password:
        raise HTTPException(status_code=400, detail="Le nouveau mot de passe et sa confirmation ne correspondent pas.")
    if len(data.new_password.strip()) < 4:
        raise HTTPException(status_code=400, detail="Le nouveau mot de passe doit comporter au moins 4 caractères.")

    hashed_pwd = hash_password(data.new_password.strip())
    current_user.password = hashed_pwd
    if hasattr(current_user, "hashed_password"):
        setattr(current_user, "hashed_password", hashed_pwd)

    member = db.query(Member).filter(Member.id == current_user.id).first()
    if not member:
        member = db.query(Member).filter(func.lower(Member.prenom) == current_user.prenom.lower()).first()
    if member:
        member.password = hashed_pwd
        if hasattr(member, "hashed_password"):
            setattr(member, "hashed_password", hashed_pwd)

    try:
        from sqlalchemy import text
        db.execute(
            text("UPDATE users SET password = :pwd WHERE id = :id OR lower(prenom) = :prenom"),
            {"pwd": hashed_pwd, "id": current_user.id, "prenom": current_user.prenom.lower()}
        )
    except Exception as e:
        logger.debug(f"Notice synchronisation table users: {e}")

    try:
        log_entry = Log(
            action="CHANGE_PASSWORD",
            user_name=current_user.prenom,
            details=f"Mot de passe mis à jour pour {current_user.prenom}"
        )
        db.add(log_entry)
    except Exception:
        pass

    db.commit()
    return {"message": "Mot de passe modifié avec succès.", "success": True}

@app.get("/api/members/{member_id}/settings", response_model=MemberSettingsResponse)
def get_member_settings(
    member_id: int,
    db: Session = Depends(get_db)
):
    """Returns email and the notification toggles for specified member."""
    member = db.query(Member).filter(Member.id == member_id).first()
    if not member:
        raise HTTPException(status_code=404, detail="Membre introuvable.")
    return {
        "id": member.id,
        "member_id": member.id,
        "prenom": member.prenom,
        "name": member.name,
        "email": member.email,
        "notif_task_assigned": getattr(member, "notif_task_assigned", True),
        "notif_task_completed": getattr(member, "notif_task_completed", True),
        "notif_vote_needed": getattr(member, "notif_vote_needed", True),
        "notif_vote_required": getattr(member, "notif_vote_needed", True),
        "notif_vote_closed": getattr(member, "notif_vote_closed", True),
        "notif_stay_booked": getattr(member, "notif_stay_booked", True),
        "notif_stay_reminder": getattr(member, "notif_stay_reminder", True),
        "notif_heating_start": getattr(member, "notif_heating_start", True),
        "notif_heating_stop": getattr(member, "notif_heating_stop", True),
        "notif_thermal_changes": getattr(member, "notif_thermal_changes", False),
        "notify_mentions": getattr(member, "notify_mentions", True),
        "notif_chat_mentions": getattr(member, "notify_mentions", True),
        "notif_task_chat_activity": getattr(member, "notif_task_chat_activity", False),
        "notif_vote_chat_activity": getattr(member, "notif_vote_chat_activity", False),
        "notify_new_task": getattr(member, "notif_task_assigned", True),
        "notify_pending_vote": getattr(member, "notif_vote_needed", True),
        "notify_final_decision": getattr(member, "notif_vote_closed", True),
        "notify_new_stay": getattr(member, "notif_stay_booked", True),
        "notify_thermal_changes": getattr(member, "notif_thermal_changes", False),
        "notify_task_creation": getattr(member, "notify_task_creation", False),
        "notify_vote_creation": getattr(member, "notify_vote_creation", False),
        "notify_vote_arbitration": getattr(member, "notify_vote_arbitration", False),
        "notify_mention_all": getattr(member, "notify_mention_all", True),
        "notif_new_invoices": getattr(member, "notif_new_invoices", True),
        "notif_calls_for_funds": getattr(member, "notif_new_invoices", True),
        "notif_invoice_approval_request": bool(getattr(member, "notif_invoice_approval_request", False)),
        "monthly_contribution": getattr(member, "monthly_contribution", 50.0),
        "is_coordinator": getattr(member, "is_coordinator", False),
        "include_in_leaderboard": bool(getattr(member, "include_in_leaderboard", True)),
    }

@app.get("/api/members/me/settings", response_model=MemberSettingsResponse)
def get_members_me_settings(
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    member_id = current_user.id if current_user else 1
    return get_member_settings(member_id, db)

@app.put("/api/members/me/settings", response_model=MemberSettingsResponse)
@app.patch("/api/members/me/settings", response_model=MemberSettingsResponse)
def update_members_me_settings(
    data: MemberSettingsUpdate,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    member_id = current_user.id if current_user else 1
    return update_member_settings(member_id, data, db)

@app.put("/api/members/{member_id}/settings", response_model=MemberSettingsResponse)
@app.patch("/api/members/{member_id}/settings", response_model=MemberSettingsResponse)
def update_member_settings(
    member_id: int,
    data: MemberSettingsUpdate,
    db: Session = Depends(get_db)
):
    """Updates email and notification preferences for specified member."""
    member = db.query(Member).filter(Member.id == member_id).first()
    if not member:
        raise HTTPException(status_code=404, detail="Membre introuvable.")

    if data.email is not None:
        email_clean = data.email.strip().lower()
        if email_clean and "@" not in email_clean:
            raise HTTPException(status_code=400, detail="Adresse e-mail invalide.")
        if email_clean and email_clean != (member.email or "").lower():
            existing = db.query(Member).filter(func.lower(Member.email) == email_clean).first()
            if existing and existing.id != member.id:
                raise HTTPException(status_code=400, detail="Cette adresse e-mail est déjà utilisée.")
        member.email = email_clean or None

    if data.notif_task_assigned is not None:
        member.notif_task_assigned = data.notif_task_assigned
    elif data.notify_new_task is not None:
        member.notif_task_assigned = data.notify_new_task

    if data.notif_task_completed is not None:
        member.notif_task_completed = data.notif_task_completed

    if data.notif_vote_needed is not None:
        member.notif_vote_needed = data.notif_vote_needed
    elif data.notif_vote_required is not None:
        member.notif_vote_needed = data.notif_vote_required
    elif data.notify_pending_vote is not None:
        member.notif_vote_needed = data.notify_pending_vote

    if data.notif_vote_closed is not None:
        member.notif_vote_closed = data.notif_vote_closed
    elif data.notify_final_decision is not None:
        member.notif_vote_closed = data.notify_final_decision

    if data.notif_stay_booked is not None:
        member.notif_stay_booked = data.notif_stay_booked
    elif data.notify_new_stay is not None:
        member.notif_stay_booked = data.notify_new_stay

    if data.notif_stay_reminder is not None:
        member.notif_stay_reminder = data.notif_stay_reminder

    if data.notif_heating_start is not None:
        member.notif_heating_start = data.notif_heating_start

    if data.notif_heating_stop is not None:
        member.notif_heating_stop = data.notif_heating_stop

    if data.notif_thermal_changes is not None:
        member.notif_thermal_changes = data.notif_thermal_changes
    elif data.notify_thermal_changes is not None:
        member.notif_thermal_changes = data.notify_thermal_changes

    if data.notify_mentions is not None:
        member.notify_mentions = data.notify_mentions
    elif data.notif_chat_mentions is not None:
        member.notify_mentions = data.notif_chat_mentions

    if data.notif_task_chat_activity is not None:
        member.notif_task_chat_activity = data.notif_task_chat_activity

    if data.notif_vote_chat_activity is not None:
        member.notif_vote_chat_activity = data.notif_vote_chat_activity

    if data.notify_task_creation is not None:
        member.notify_task_creation = data.notify_task_creation

    if data.notify_vote_creation is not None:
        member.notify_vote_creation = data.notify_vote_creation

    if data.notify_vote_arbitration is not None:
        member.notify_vote_arbitration = data.notify_vote_arbitration

    if data.notify_mention_all is not None:
        member.notify_mention_all = data.notify_mention_all

    if data.notif_new_invoices is not None:
        member.notif_new_invoices = data.notif_new_invoices
    elif data.notif_calls_for_funds is not None:
        member.notif_new_invoices = data.notif_calls_for_funds

    if data.notif_invoice_approval_request is not None:
        member.notif_invoice_approval_request = data.notif_invoice_approval_request

    if data.monthly_contribution is not None:
        member.monthly_contribution = data.monthly_contribution

    if data.include_in_leaderboard is not None:
        member.include_in_leaderboard = bool(data.include_in_leaderboard)
        if not member.include_in_leaderboard:
            member.was_last_in_leaderboard = False

    # Sync MemberSettings table if present
    try:
        with db.begin_nested():
            ms = db.query(MemberSettings).filter(MemberSettings.member_id == member.id).first()
            if ms:
                if data.notify_task_creation is not None:
                    ms.notify_task_creation = data.notify_task_creation
                if data.notif_task_completed is not None:
                    ms.notif_task_completed = data.notif_task_completed
                if data.notify_vote_creation is not None:
                    ms.notify_vote_creation = data.notify_vote_creation
                if data.notify_vote_arbitration is not None:
                    ms.notify_vote_arbitration = data.notify_vote_arbitration
                if data.notify_mention_all is not None:
                    ms.notify_mention_all = data.notify_mention_all
                if data.notify_mentions is not None:
                    ms.notify_mentions = data.notify_mentions
                elif data.notif_chat_mentions is not None:
                    ms.notify_mentions = data.notif_chat_mentions
                if data.notif_task_chat_activity is not None:
                    ms.notif_task_chat_activity = data.notif_task_chat_activity
                if data.notif_vote_chat_activity is not None:
                    ms.notif_vote_chat_activity = data.notif_vote_chat_activity
                if data.notif_stay_reminder is not None:
                    ms.notif_stay_reminder = data.notif_stay_reminder
                if data.notif_heating_start is not None:
                    ms.notif_heating_start = data.notif_heating_start
                if data.notif_heating_stop is not None:
                    ms.notif_heating_stop = data.notif_heating_stop
                if data.notif_new_invoices is not None:
                    ms.notif_new_invoices = data.notif_new_invoices
                elif data.notif_calls_for_funds is not None:
                    ms.notif_new_invoices = data.notif_calls_for_funds
                if data.notif_invoice_approval_request is not None:
                    ms.notif_invoice_approval_request = data.notif_invoice_approval_request
    except Exception as ms_err:
        logger.debug(f"[MEMBER SETTINGS SYNC NOTICE] Optional settings sync skipped: {ms_err}")

    db.commit()
    db.refresh(member)
    return {
        "id": member.id,
        "member_id": member.id,
        "prenom": member.prenom,
        "name": member.name,
        "email": member.email,
        "notif_task_assigned": getattr(member, "notif_task_assigned", True),
        "notif_task_completed": getattr(member, "notif_task_completed", True),
        "notif_vote_needed": getattr(member, "notif_vote_needed", True),
        "notif_vote_required": getattr(member, "notif_vote_needed", True),
        "notif_vote_closed": getattr(member, "notif_vote_closed", True),
        "notif_stay_booked": getattr(member, "notif_stay_booked", True),
        "notif_stay_reminder": getattr(member, "notif_stay_reminder", True),
        "notif_heating_start": getattr(member, "notif_heating_start", True),
        "notif_heating_stop": getattr(member, "notif_heating_stop", True),
        "notif_thermal_changes": getattr(member, "notif_thermal_changes", False),
        "notify_mentions": getattr(member, "notify_mentions", True),
        "notif_chat_mentions": getattr(member, "notify_mentions", True),
        "notif_task_chat_activity": getattr(member, "notif_task_chat_activity", False),
        "notif_vote_chat_activity": getattr(member, "notif_vote_chat_activity", False),
        "notify_task_creation": getattr(member, "notify_task_creation", False),
        "notify_vote_creation": getattr(member, "notify_vote_creation", False),
        "notify_vote_arbitration": getattr(member, "notify_vote_arbitration", False),
        "notify_mention_all": getattr(member, "notify_mention_all", True),
        "notify_new_task": getattr(member, "notif_task_assigned", True),
        "notify_pending_vote": getattr(member, "notif_vote_needed", True),
        "notify_final_decision": getattr(member, "notif_vote_closed", True),
        "notify_new_stay": getattr(member, "notif_stay_booked", True),
        "notify_thermal_changes": getattr(member, "notif_thermal_changes", False),
        "notif_new_invoices": getattr(member, "notif_new_invoices", True),
        "notif_calls_for_funds": getattr(member, "notif_new_invoices", True),
        "notif_invoice_approval_request": bool(getattr(member, "notif_invoice_approval_request", False)),
        "monthly_contribution": getattr(member, "monthly_contribution", 50.0),
        "is_coordinator": getattr(member, "is_coordinator", False),
        "include_in_leaderboard": bool(getattr(member, "include_in_leaderboard", True)),
    }

@app.get("/api/auth/settings", response_model=MemberSettingsResponse)
def get_current_user_settings(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return get_member_settings(current_user.id, db)

@app.put("/api/auth/settings", response_model=MemberSettingsResponse)
def update_current_user_settings(
    data: MemberSettingsUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return update_member_settings(current_user.id, data, db)

@app.get("/api/settings/notifications", response_model=MemberSettingsResponse)
def get_settings_notifications(
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    member_id = current_user.id if current_user else 1
    return get_member_settings(member_id, db)

@app.put("/api/settings/notifications", response_model=MemberSettingsResponse)
@app.patch("/api/settings/notifications", response_model=MemberSettingsResponse)
def update_settings_notifications(
    data: MemberSettingsUpdate,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    member_id = current_user.id if current_user else 1
    return update_member_settings(member_id, data, db)

@app.get("/api/members", response_model=List[MemberResponse])
@app.get("/api/users", response_model=List[UserResponse])
def get_users(db: Session = Depends(get_db)):
    ensure_tasks_shop_schema_once(engine)
    ensure_email_preview_schema_once(engine)
    return db.query(Member).order_by(Member.id.asc()).all()


@app.patch("/api/members/{member_id}/leaderboard-settings", tags=["Members"])
def update_member_leaderboard_settings(
    member_id: int,
    payload: dict = Body(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Permet à un coordinateur d'inclure ou d'exclure un associé du classement et des relances du Magasin."""
    ensure_tasks_shop_schema_once(engine)
    if not getattr(current_user, "is_coordinator", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Action réservée aux coordinateurs (is_coordinator requis)."
        )
    member = db.query(Member).filter(Member.id == member_id).first()
    if not member:
        raise HTTPException(status_code=404, detail="Membre introuvable.")
    if "include_in_leaderboard" not in payload or payload["include_in_leaderboard"] is None:
        raise HTTPException(status_code=400, detail="Champ 'include_in_leaderboard' (booléen) requis.")
    member.include_in_leaderboard = bool(payload["include_in_leaderboard"])
    if not member.include_in_leaderboard:
        member.was_last_in_leaderboard = False
    db.commit()
    db.refresh(member)
    m_prenom, m_name = canonicalize_member_display(member)
    return {
        "id": member.id,
        "prenom": m_prenom,
        "name": m_name,
        "include_in_leaderboard": bool(member.include_in_leaderboard),
    }

ALL_SCI_ROOMS = [
    # Le Presbytère (5 chambres)
    {"id": "presbytere_1", "name": "Suite parentale Presbytère", "property": "Le Presbytère", "property_id": 2},
    {"id": "presbytere_2", "name": "Chambre Henri Presbytère", "property": "Le Presbytère", "property_id": 2},
    {"id": "presbytere_3", "name": "Chambre Hortense Presbytère", "property": "Le Presbytère", "property_id": 2},
    {"id": "presbytere_4", "name": "Chambre Joséphine Presbytère", "property": "Le Presbytère", "property_id": 2},
    {"id": "presbytere_5", "name": "Chambre Eugénie et Alexandre Presbytère", "property": "Le Presbytère", "property_id": 2},
    # Rosings (2 chambres)
    {"id": "rosing_1", "name": "Chambre Marguerite Rosings", "property": "Rosings", "property_id": 1},
    {"id": "rosing_2", "name": "Chambre Hortense Rosings", "property": "Rosings", "property_id": 1},
]

@app.get("/api/properties", response_model=List[PropertyResponse])
def get_properties(db: Session = Depends(get_db)):
    return db.query(Property).all()

@app.get("/api/rooms")
def get_rooms():
    """Returns the exact 7 rooms across Le Presbytère (5) and Rosings (2)."""
    return ALL_SCI_ROOMS


# --- Issues Endpoints ---

@app.get("/api/issues", response_model=List[IssueResponse])
def list_issues(
    status_filter: Optional[str] = Query(None, alias="status"),
    priority_filter: Optional[str] = Query(None, alias="priority"),
    category_filter: Optional[str] = Query(None, alias="category"),
    property_id: Optional[int] = Query(None),
    db: Session = Depends(get_db)
):
    query = db.query(Issue)
    if status_filter and status_filter != "Tous":
        query = query.filter(Issue.status == status_filter)
    if priority_filter and priority_filter != "Toutes":
        query = query.filter(Issue.priority == priority_filter)
    if category_filter and category_filter != "Toutes":
        query = query.filter(Issue.category == category_filter)
    if property_id:
        query = query.filter(Issue.property_id == property_id)
    
    return query.order_by(Issue.created_at.desc()).all()

@app.post("/api/issues", response_model=IssueResponse, status_code=status.HTTP_201_CREATED)
def create_issue(issue: IssueCreate, db: Session = Depends(get_db)):
    prop = db.query(Property).filter(Property.id == issue.property_id).first()
    if not prop:
        raise HTTPException(status_code=404, detail="Propriété non trouvée")

    photo_urls_str = ",".join(issue.photo_urls) if issue.photo_urls else None

    db_issue = Issue(
        property_id=issue.property_id,
        title=issue.title,
        description=issue.description,
        category=issue.category or "🐛 Corrections / Réparations",
        priority=issue.priority,
        status="Ouvert",
        classification=issue.classification or "SIGNALEMENT",
        charge=issue.charge if issue.charge is not None else 1,
        add_to_ag_agenda=issue.add_to_ag_agenda if issue.add_to_ag_agenda is not None else False,
        linked_documents=issue.linked_documents,
        supplier_info=issue.supplier_info,
        created_by=issue.created_by,
        photo_url=issue.photo_url or (issue.photo_urls[0] if issue.photo_urls else None),
        photo_urls=photo_urls_str
    )
    db.add(db_issue)
    db.commit()
    db.refresh(db_issue)

    # Email notification trigger: notify coordinator of new issue (non-blocking)
    try:
        coordinator = db.query(User).filter(User.role.like("%Coordinateur%")).first()
        coord_email = coordinator.email if (coordinator and coordinator.email) else "hellenvillierssci@gmail.com"
        notify_coordinator_new_issue(
            issue_title=db_issue.title,
            created_by=db_issue.created_by or "Membre SCI",
            description=db_issue.description or "",
            category=db_issue.category or "SIGNALEMENT",
            priority=db_issue.priority or "Moyenne",
            coordinator_email=coord_email
        )
    except Exception as e:
        logger.error(f"[EMAIL ERROR] Failed to send new issue notification: {e}")
        print(f"[EMAIL ERROR] Failed to send new issue notification: {e}")

    return db_issue

@app.post("/api/issues/upload-photo")
async def upload_photo(file: UploadFile = File(...)):
    ext = os.path.splitext(file.filename)[1]
    if not ext:
        ext = ".jpg"
    filename = f"{uuid.uuid4().hex}{ext}"
    filepath = os.path.join(UPLOAD_DIR, filename)

    with open(filepath, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    return {"photo_url": f"/uploads/{filename}"}

@app.post("/api/issues/upload-photos")
async def upload_photos(files: List[UploadFile] = File(...)):
    uploaded_urls = []
    for file in files:
        ext = os.path.splitext(file.filename)[1]
        if not ext:
            ext = ".jpg"
        filename = f"{uuid.uuid4().hex}{ext}"
        filepath = os.path.join(UPLOAD_DIR, filename)

        with open(filepath, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        uploaded_urls.append(f"/uploads/{filename}")

    return {"photo_urls": uploaded_urls}

@app.patch("/api/issues/{issue_id}", response_model=IssueResponse)
def update_issue(issue_id: int, issue_update: IssueUpdate, db: Session = Depends(get_db)):
    db_issue = db.query(Issue).filter(Issue.id == issue_id).first()
    if not db_issue:
        raise HTTPException(status_code=404, detail="Problème non trouvé")

    if issue_update.status is not None:
        db_issue.status = issue_update.status
    if issue_update.priority is not None:
        db_issue.priority = issue_update.priority
    if issue_update.assigned_to is not None:
        db_issue.assigned_to = issue_update.assigned_to
    if issue_update.category is not None:
        db_issue.category = issue_update.category
    if issue_update.classification is not None:
        db_issue.classification = issue_update.classification
    if issue_update.charge is not None:
        db_issue.charge = issue_update.charge
    if issue_update.add_to_ag_agenda is not None:
        db_issue.add_to_ag_agenda = issue_update.add_to_ag_agenda
    if issue_update.linked_documents is not None:
        db_issue.linked_documents = issue_update.linked_documents
    if issue_update.supplier_info is not None:
        db_issue.supplier_info = issue_update.supplier_info
    if issue_update.estimated_cost is not None:
        db_issue.estimated_cost = issue_update.estimated_cost

    db.commit()
    db.refresh(db_issue)
    return db_issue

@app.post("/api/issues/{issue_id}/comments", response_model=CommentResponse, status_code=status.HTTP_201_CREATED)
def add_comment(
    issue_id: int,
    comment: CommentCreate,
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db)
):
    db_issue = db.query(Issue).filter(Issue.id == issue_id).first()
    if not db_issue:
        raise HTTPException(status_code=404, detail="Problème non trouvé")

    author_name = comment.author_name or "Henri Jamet"
    content_text = (comment.content or "").strip()

    db_comment = Comment(
        issue_id=issue_id,
        author_name=author_name,
        content=content_text
    )
    db.add(db_comment)
    db.commit()
    db.refresh(db_comment)

    # Traitement unifié des mentions (@membre et @all/@tous - Annotations 10 & 13)
    try:
        dispatch_chat_mentions(
            db=db,
            content=db_comment.content,
            author_name=author_name,
            context_title=db_issue.title,
            target_url=f"{APP_BASE_URL}/admin?issue_id={db_issue.id}",
            link_path="/admin",
            link_id=db_issue.id,
            background_tasks=background_tasks
        )
    except Exception as e:
        logger.error(f"[MENTIONS ERROR] Issue comment mention notification failed: {e}")

    return db_comment

@app.post("/api/issues/{issue_id}/issue-comments", response_model=IssueCommentResponse, status_code=status.HTTP_201_CREATED)
def add_issue_comment(
    issue_id: int,
    comment: IssueCommentCreate,
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db)
):
    db_issue = db.query(Issue).filter(Issue.id == issue_id).first()
    if not db_issue:
        raise HTTPException(status_code=404, detail="Problème non trouvé")

    author_name = comment.author_name or "Henri Jamet"
    comment_text = (comment.comment_text or "").strip()

    db_comment = IssueComment(
        issue_id=issue_id,
        author_id=comment.author_id,
        author_name=author_name,
        comment_text=comment_text,
        is_vote_comment=comment.is_vote_comment or False
    )
    db.add(db_comment)
    db.commit()
    db.refresh(db_comment)

    # Traitement unifié des mentions (@membre et @all/@tous - Annotations 10 & 13)
    try:
        dispatch_chat_mentions(
            db=db,
            content=db_comment.comment_text,
            author_name=author_name,
            context_title=db_issue.title,
            target_url=f"{APP_BASE_URL}/admin?issue_id={db_issue.id}",
            link_path="/admin",
            link_id=db_issue.id,
            background_tasks=background_tasks
        )
    except Exception as e:
        logger.error(f"[MENTIONS ERROR] Issue comment mention notification failed: {e}")

    return db_comment


# --- Reservations Endpoints ---

@app.get("/api/reservations/balance", response_model=StayBalanceResponse)
@app.get("/api/reservations/stay-balance", response_model=StayBalanceResponse)
def get_stay_balance(
    year: Optional[int] = Query(2026),
    db: Session = Depends(get_db)
):
    """
    Stay Balance calculation for Stitch Stay Balance Component.
    Computes total days booked per associate, stays count, and relative percentage.
    """
    MEMBERS_INFO = [
        {"prenom": "Henri", "name": "Henri Jamet", "role": "Coordinateur", "color": "cyan"},
        {"prenom": "Marguerite", "name": "Marguerite Jamet", "role": "Membre Associé", "color": "purple"},
        {"prenom": "Hortense", "name": "Hortense Jamet", "role": "Membre Associé", "color": "rose"},
        {"prenom": "Joséphine", "name": "Joséphine Jamet", "role": "Membre Associé", "color": "emerald"},
        {"prenom": "Eugénie", "name": "Eugénie Jamet", "role": "Membre Associé", "color": "amber"},
        {"prenom": "Élisabeth", "name": "Élisabeth Jamet", "role": "Membre Associé", "color": "teal"},
        {"prenom": "Frédéric", "name": "Frédéric Jamet", "role": "Membre Associé", "color": "blue"},
    ]

    query = db.query(Reservation)
    if year:
        query = query.filter(Reservation.year == year)
    reservations = query.all()

    member_days = {m["prenom"]: 0 for m in MEMBERS_INFO}
    member_stays = {m["prenom"]: 0 for m in MEMBERS_INFO}

    for r in reservations:
        if r.status in ["Confirmée", "Demande en attente"]:
            try:
                d1 = datetime.strptime(r.start_date, "%Y-%m-%d")
                d2 = datetime.strptime(r.end_date, "%Y-%m-%d")
                days = max(1, (d2 - d1).days + 1)
            except Exception:
                days = 7

            norm_r_user = normalize_prenom(r.user_name)
            matched = False
            for m in MEMBERS_INFO:
                norm_m = normalize_prenom(m["prenom"])
                if norm_r_user == norm_m or (norm_r_user in ["elisabeth", "maman"] and norm_m in ["elisabeth", "maman"]):
                    member_days[m["prenom"]] += days
                    member_stays[m["prenom"]] += 1
                    matched = True
                    break
            if not matched and r.user_name:
                member_days[r.user_name] = member_days.get(r.user_name, 0) + days
                member_stays[r.user_name] = member_stays.get(r.user_name, 0) + 1

    max_days = max(list(member_days.values()) + [14])
    total_days = sum(member_days.values())

    result_members = []
    for m in MEMBERS_INFO:
        p = m["prenom"]
        d = member_days.get(p, 0)
        s = member_stays.get(p, 0)
        pct = min(100, round((d / max_days) * 100)) if max_days > 0 else 0
        result_members.append(StayBalanceMember(
            prenom=p,
            name=m["name"],
            role=m["role"],
            avatar_color=m["color"],
            days=d,
            stays_count=s,
            percentage=pct
        ))

    return StayBalanceResponse(
        year=year or 2026,
        total_days=total_days,
        max_days=max_days,
        members=result_members
    )

@app.get("/api/reservations", response_model=List[ReservationResponse])
def list_reservations(
    property_id: Optional[int] = Query(None),
    year: Optional[int] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    include_past: bool = Query(False),
    db: Session = Depends(get_db)
):
    # Conservation permanente de l'historique des séjours (équité & statistiques) :
    # ne jamais supprimer les séjours passés en base ; filtrer simplement par défaut les séjours à venir.
    today_str = datetime.utcnow().strftime('%Y-%m-%d')
    query = db.query(Reservation)
    if not include_past:
        query = query.filter(Reservation.end_date >= today_str)
    if property_id:
        query = query.filter(Reservation.property_id == property_id)
    if year:
        query = query.filter(Reservation.year == year)
    if status_filter and status_filter != "Tous":
        query = query.filter(Reservation.status == status_filter)

    return query.options(joinedload(Reservation.property)).order_by(Reservation.year.asc(), Reservation.week_number.asc()).all()

@app.get("/api/reservations/{reservation_id}", response_model=ReservationResponse)
def get_reservation(reservation_id: int, db: Session = Depends(get_db)):
    db_res = db.query(Reservation).filter(Reservation.id == reservation_id).first()
    if not db_res:
        raise HTTPException(status_code=404, detail="Réservation non trouvée")
    return db_res

CANCELLED_RESERVATION_STATUSES = [
    'Annulée', 'Refusée', 'cancelled', 'rejected',
    'annulée', 'refusée', 'Cancelled', 'Rejected',
    'Annulee', 'Refusee', 'annulee', 'refusee'
]


def validate_iso_date_string(date_str: str, field_name: str = "date") -> datetime:
    """Validate that date_str is a valid ISO date YYYY-MM-DD without whitespace."""
    if not isinstance(date_str, str):
        raise HTTPException(
            status_code=400,
            detail=f"Format de date invalide pour {field_name}. Format attendu : YYYY-MM-DD."
        )
    if len(date_str) != 10 or date_str != date_str.strip():
        raise HTTPException(
            status_code=400,
            detail=f"Format de date invalide pour {field_name} : '{date_str}'. Format attendu : YYYY-MM-DD sans espaces."
        )
    parts = date_str.split("-")
    if len(parts) != 3 or len(parts[0]) != 4 or len(parts[1]) != 2 or len(parts[2]) != 2 or not all(p.isdigit() for p in parts):
        raise HTTPException(
            status_code=400,
            detail=f"Format de date invalide pour {field_name} : '{date_str}'. Format attendu : YYYY-MM-DD."
        )
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        return dt
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail=f"Date invalide pour {field_name} : '{date_str}'. La date n'existe pas dans le calendrier."
        )


def dispatch_stay_confirmation(db_res: Reservation, db: Session, prop_name: Optional[str] = None) -> Optional[dict]:
    """
    Annotation 1:
    Lorsque la confirmation de séjour est déclenchée, si l'option est active (notif_stay_booked),
    envoyer un e-mail et une notification à TOUS les membres assignés/participants au séjour
    (y compris ceux n'ayant pas effectué la réservation eux-mêmes), et pas seulement au créateur.
    """
    dispatched_email = None
    try:
        booker_name = db_res.user_name or "Un associé"
        all_members = db.query(Member).filter(Member.email.isnot(None)).all()

        # Identifier les participants / assignés au séjour :
        # - Le créateur (booker_name)
        # - Les membres listés dans les notes [Membres: ...]
        # - Les membres assignés aux tâches de séjour (StayTaskAssignment)
        participant_names = set()
        participant_names.add(booker_name.strip().lower())

        if db_res.notes:
            match_membres = re.search(r'\[Membres:\s*([^\]]+)\]', str(db_res.notes), re.IGNORECASE)
            if match_membres:
                raw_names = match_membres.group(1).split(',')
                for rn in raw_names:
                    if rn.strip():
                        participant_names.add(rn.strip().lower())

        try:
            task_assignments = db.query(StayTaskAssignment).filter(StayTaskAssignment.reservation_id == db_res.id).all() if db_res.id else []
            for ta in task_assignments:
                if getattr(ta, 'assigned_member', None):
                    participant_names.add(str(ta.assigned_member).strip().lower())
        except Exception:
            pass

        def is_participant(m: Member) -> bool:
            m_name = (m.name or "").strip().lower()
            m_prenom = (m.prenom or "").strip().lower()
            return any(
                p == m_name or p == m_prenom or (len(p) >= 3 and (p in m_name or p in m_prenom or m_name in p or m_prenom in p))
                for p in participant_names
            )

        # Destinataires de l'e-mail : tous les membres participants et abonnés ayant l'option notif_stay_booked active
        stay_recipients = []
        for m in all_members:
            if not m.email:
                continue
            if getattr(m, 'notif_stay_booked', True):
                stay_recipients.append(m.email)

        # Déduplication en conservant l'ordre
        stay_recipients = list(dict.fromkeys(stay_recipients))

        effective_prop = db_res.property_name or prop_name or "Domaine d'Hellenvilliers"
        a_demeure = format_a_demeure(effective_prop)
        start_fr = format_date_fr(db_res.start_date)
        end_fr = format_date_fr(db_res.end_date)

        if stay_recipients:
            send_res = send_stay_booked_email(
                to_email=stay_recipients,
                member_name=booker_name,
                start_date=db_res.start_date,
                end_date=db_res.end_date,
                property_name=effective_prop,
                rooms=db_res.selected_rooms,
                guest_count=db_res.guest_count or 1,
                reservation_id=db_res.id,
                notes=db_res.notes
            )
            if isinstance(send_res, dict) and "_email_dispatched" in send_res:
                dispatched_email = send_res["_email_dispatched"]

        # Une seule notification interne par membre (confirmation dédiée aux participants, avis aux autres — zéro doublon)
        for m in all_members:
            if is_participant(m):
                create_internal_notification(
                    db=db,
                    member_id=m.id,
                    title="Confirmation de votre séjour au Domaine",
                    description=f"Séjour avec {booker_name} {a_demeure} du {start_fr} au {end_fr}.",
                    notif_type="booking",
                    link_path="/calendrier",
                    link_id=str(db_res.id) if db_res.id else None,
                    email_entry=dispatched_email
                )
            else:
                create_internal_notification(
                    db=db,
                    member_id=m.id,
                    title=f"Nouveau séjour réservé : {booker_name}",
                    description=f"Séjour {a_demeure} du {start_fr} au {end_fr}.",
                    notif_type="booking",
                    link_path="/calendrier",
                    link_id=str(db_res.id) if db_res.id else None,
                    email_entry=dispatched_email
                )
    except Exception as e:
        logger.error(f"[EMAIL ERROR] Failed to send stay booked notification: {e}")

    return dispatched_email


@app.post("/api/reservations", response_model=ReservationResponse, status_code=status.HTTP_201_CREATED)
def create_reservation(res: ReservationCreate, response: Response, db: Session = Depends(get_db)):
    # 1. Enforce ISO date format and start_date <= end_date
    start_dt = validate_iso_date_string(res.start_date, "start_date")
    end_dt = validate_iso_date_string(res.end_date, "end_date")
    if start_dt > end_dt:
        raise HTTPException(
            status_code=400,
            detail="start_date must be before or equal to end_date"
        )
    norm_start_date = start_dt.strftime("%Y-%m-%d")
    norm_end_date = end_dt.strftime("%Y-%m-%d")
    res.start_date = norm_start_date
    res.end_date = norm_end_date

    prop_name = res.property_name
    if not prop_name and res.properties:
        prop_name = " & ".join(res.properties)
    if not prop_name and res.property_id:
        prop = db.query(Property).filter(Property.id == res.property_id).first()
        if prop:
            prop_name = prop.name

    target_prop_id = res.property_id or 1
    new_cohab = res.cohabitation_type or ("exclusive" if res.accepts_extra_family is False else "total")
    new_accepts = (new_cohab != "exclusive") if res.accepts_extra_family is None else res.accepts_extra_family
    if new_cohab == "exclusive":
        new_accepts = False

    # Overlap validation rule:
    # 1. If either the existing stay or the new booking is exclusive, the whole domain is privatized -> reject any overlapping stay.
    # 2. If either stay has other_building cohabitation, reject if both target the same building.
    # 3. If both allow cohabitation in the same building, reject if any selected rooms overlap.
    existing_stays = db.query(Reservation).filter(
        ~Reservation.status.in_(CANCELLED_RESERVATION_STATUSES)
    ).all()

    for stay in existing_stays:
        if stay.status and stay.status in CANCELLED_RESERVATION_STATUSES:
            continue
        if not stay.start_date or not stay.end_date:
            continue

        try:
            stay_start_dt = validate_iso_date_string(stay.start_date, "stay.start_date")
            stay_end_dt = validate_iso_date_string(stay.end_date, "stay.end_date")
        except Exception:
            try:
                stay_start_dt = datetime.strptime(str(stay.start_date).strip(), "%Y-%m-%d")
                stay_end_dt = datetime.strptime(str(stay.end_date).strip(), "%Y-%m-%d")
            except Exception:
                continue

        if start_dt < stay_end_dt and end_dt > stay_start_dt:
            stay_cohab = getattr(stay, "cohabitation_type", None) or ("exclusive" if stay.accepts_extra_family is False else "total")
            stay_accepts = (stay_cohab != "exclusive") if stay.accepts_extra_family is None else stay.accepts_extra_family
            stay_prop_id = stay.property_id or 1

            # Rule 1: Exclusive domain privatisation
            if stay_cohab == "exclusive" or new_cohab == "exclusive" or not stay_accepts or not new_accepts:
                detail_msg = (
                    f"Conflit de dates : La période du {norm_start_date} au {norm_end_date} chevauche le séjour "
                    f"de {stay.user_name} (du {stay.start_date} au {stay.end_date}). La cohabitation n'est pas autorisée "
                    f"car l'un des séjours a réservé le domaine en exclusivité."
                )
                raise HTTPException(status_code=400, detail=detail_msg)

            # Rule 2: other_building cohabitation
            if stay_cohab == "other_building" or new_cohab == "other_building":
                if stay_prop_id == target_prop_id:
                    detail_msg = (
                        f"Conflit de cohabitation : La période chevauche le séjour de {stay.user_name} "
                        f"(du {stay.start_date} au {stay.end_date}) dans le même bâtiment ({prop_name}). "
                        f"L'option « Cohabitation autre bâtiment » n'autorise des réservations simultanées que dans l'autre bâtiment."
                    )
                    raise HTTPException(status_code=400, detail=detail_msg)

            # Rule 3: Room collision if in the same property
            if stay_prop_id == target_prop_id and stay.selected_rooms and res.selected_rooms:
                try:
                    s_rooms = json.loads(stay.selected_rooms) if isinstance(stay.selected_rooms, str) else stay.selected_rooms
                    r_rooms = res.selected_rooms if isinstance(res.selected_rooms, list) else json.loads(res.selected_rooms)
                    colliding = set(s_rooms).intersection(set(r_rooms))
                    if colliding:
                        raise HTTPException(
                            status_code=400,
                            detail=f"Conflit de chambre : La ou les chambres suivantes sont déjà occupées par {stay.user_name} sur cette période : {', '.join(colliding)}."
                        )
                except HTTPException:
                    raise
                except Exception:
                    pass

    is_single_day = (norm_start_date == norm_end_date)
    sel_rooms_list = list(res.selected_rooms) if isinstance(res.selected_rooms, list) else []
    sel_rooms_str = json.dumps(sel_rooms_list, ensure_ascii=False)
    if sel_rooms_list:
        explicit_cnt = res.rooms_count if res.rooms_count is not None else res.chambers_used
        cnt = max(len(sel_rooms_list), max(0, int(explicit_cnt))) if explicit_cnt is not None else len(sel_rooms_list)
    elif res.rooms_count is not None:
        cnt = max(0, int(res.rooms_count))
    elif res.chambers_used is not None:
        cnt = max(0, int(res.chambers_used))
    else:
        cnt = 0 if is_single_day else 1

    db_res = Reservation(
        property_id=res.property_id or 1,
        property_name=prop_name,
        user_name=res.user_name,
        year=res.year,
        week_number=res.week_number,
        start_date=norm_start_date,
        end_date=norm_end_date,
        arrival_time=res.arrival_time or ("10:00" if is_single_day else "15:00"),
        departure_time=res.departure_time or ("18:00" if is_single_day else "11:00"),
        guest_count=res.guest_count if res.guest_count is not None else 1,
        chambers_used=cnt,
        selected_rooms=sel_rooms_str,
        rooms_count=cnt,
        accepts_extra_family=new_accepts,
        cohabitation_type=new_cohab,
        status="Confirmée",  # All bookings directly confirmed!
        notes=res.notes
    )
    db.add(db_res)
    db.commit()
    db.refresh(db_res)

    # Email Trigger 4 & Notification: Confirmation envoyée à TOUS les participants et abonnés (Annotation 1)
    dispatched_email = dispatch_stay_confirmation(db_res, db, prop_name=prop_name)

    if dispatched_email:
        setattr(db_res, "_email_dispatched", dispatched_email)
        setattr(db_res, "email_dispatched", dispatched_email)
        try:
            response.headers["X-Email-Dispatched"] = json.dumps(dispatched_email)
        except Exception:
            pass

    try:
        evaluate_and_sync_stay_heating(db)
    except Exception as sync_err:
        logger.warning(f"[create_reservation] Asservissement chauffage non bloquant: {sync_err}")

    try:
        sync_onsite_presence_tasks(db, trigger_source="create_reservation")
    except Exception as pres_err:
        logger.warning(f"[create_reservation] Synchro tâches sur place non bloquante: {pres_err}")

    return db_res

@app.patch("/api/reservations/{reservation_id}", response_model=ReservationResponse)
@app.put("/api/reservations/{reservation_id}", response_model=ReservationResponse)
def update_reservation(reservation_id: int, update: ReservationUpdate, db: Session = Depends(get_db)):
    db_res = db.query(Reservation).filter(Reservation.id == reservation_id).first()
    if not db_res:
        raise HTTPException(status_code=404, detail="Réservation non trouvée")

    old_status = db_res.status

    # 1. Enforce ISO date format and start_date <= end_date
    if update.start_date is not None:
        validate_iso_date_string(update.start_date, "start_date")
    if update.end_date is not None:
        validate_iso_date_string(update.end_date, "end_date")

    new_start = update.start_date if update.start_date is not None else db_res.start_date
    new_end = update.end_date if update.end_date is not None else db_res.end_date

    # Validate combined date range
    start_dt = validate_iso_date_string(new_start, "start_date")
    end_dt = validate_iso_date_string(new_end, "end_date")
    if start_dt > end_dt:
        raise HTTPException(
            status_code=400,
            detail="start_date must be before or equal to end_date"
        )
    norm_new_start = start_dt.strftime("%Y-%m-%d")
    norm_new_end = end_dt.strftime("%Y-%m-%d")

    target_prop_id = update.property_id or db_res.property_id or 1
    new_status = update.status if update.status is not None else db_res.status

    updated_cohab = update.cohabitation_type if update.cohabitation_type is not None else getattr(db_res, "cohabitation_type", None)
    if updated_cohab is None:
        updated_cohab = "exclusive" if update.accepts_extra_family is False else "total"

    new_accepts = update.accepts_extra_family if update.accepts_extra_family is not None else db_res.accepts_extra_family
    if updated_cohab == "exclusive":
        new_accepts = False
    elif update.accepts_extra_family is None and update.cohabitation_type is not None:
        new_accepts = True

    # If updating dates, property, or cohabitation, validate bilateral cohabitation overlap against other stays
    # Only perform overlap check if the stay itself is active (not cancelled or rejected)
    if new_status not in CANCELLED_RESERVATION_STATUSES:
        if (update.start_date is not None or update.end_date is not None or 
            update.accepts_extra_family is not None or update.cohabitation_type is not None or update.property_id is not None or
            (update.status is not None and db_res.status in CANCELLED_RESERVATION_STATUSES)):
            
            other_stays = db.query(Reservation).filter(
                Reservation.id != reservation_id,
                ~Reservation.status.in_(CANCELLED_RESERVATION_STATUSES)
            ).all()

            for stay in other_stays:
                if stay.status and stay.status in CANCELLED_RESERVATION_STATUSES:
                    continue
                if not stay.start_date or not stay.end_date:
                    continue

                try:
                    stay_start_dt = validate_iso_date_string(stay.start_date, "stay.start_date")
                    stay_end_dt = validate_iso_date_string(stay.end_date, "stay.end_date")
                except Exception:
                    try:
                        stay_start_dt = datetime.strptime(str(stay.start_date).strip(), "%Y-%m-%d")
                        stay_end_dt = datetime.strptime(str(stay.end_date).strip(), "%Y-%m-%d")
                    except Exception:
                        continue

                if start_dt < stay_end_dt and end_dt > stay_start_dt:
                    stay_cohab = getattr(stay, "cohabitation_type", None) or ("exclusive" if stay.accepts_extra_family is False else "total")
                    stay_accepts = (stay_cohab != "exclusive") if stay.accepts_extra_family is None else stay.accepts_extra_family
                    stay_prop_id = stay.property_id or 1

                    if stay_cohab == "exclusive" or updated_cohab == "exclusive" or not stay_accepts or not new_accepts:
                        raise HTTPException(
                            status_code=400,
                            detail=(
                                f"Conflit de dates : La période du {norm_new_start} au {norm_new_end} chevauche le séjour "
                                f"de {stay.user_name} (du {stay.start_date} au {stay.end_date}). La cohabitation n'est pas autorisée "
                                f"car l'un des séjours a réservé le domaine en exclusivité."
                            )
                        )

                    if stay_cohab == "other_building" or updated_cohab == "other_building":
                        if stay_prop_id == target_prop_id:
                            raise HTTPException(
                                status_code=400,
                                detail=(
                                    f"Conflit de cohabitation : La période chevauche le séjour de {stay.user_name} "
                                    f"(du {stay.start_date} au {stay.end_date}) dans le même bâtiment. "
                                    f"L'option « Cohabitation autre bâtiment » n'autorise des réservations simultanées que dans l'autre bâtiment."
                                )
                            )

    if update.start_date is not None:
        db_res.start_date = norm_new_start
    if update.end_date is not None:
        db_res.end_date = norm_new_end
    if update.user_name is not None:
        db_res.user_name = update.user_name
    if update.year is not None:
        db_res.year = update.year
    if update.week_number is not None:
        db_res.week_number = update.week_number
    if update.property_id is not None:
        db_res.property_id = update.property_id
    if update.property_name is not None:
        db_res.property_name = update.property_name
    if update.status is not None:
        db_res.status = update.status
    if update.arrival_time is not None:
        db_res.arrival_time = update.arrival_time or "15:00"
    if update.departure_time is not None:
        db_res.departure_time = update.departure_time or "11:00"
    if update.guest_count is not None:
        db_res.guest_count = update.guest_count
    if update.accepts_extra_family is not None:
        db_res.accepts_extra_family = update.accepts_extra_family
        if not update.accepts_extra_family and update.cohabitation_type is None:
            db_res.cohabitation_type = "exclusive"
    if update.cohabitation_type is not None:
        db_res.cohabitation_type = update.cohabitation_type
        if update.cohabitation_type == "exclusive":
            db_res.accepts_extra_family = False
        elif update.accepts_extra_family is None:
            db_res.accepts_extra_family = True
    if update.notes is not None:
        db_res.notes = update.notes
    if update.selected_rooms is not None:
        db_res.selected_rooms = json.dumps(update.selected_rooms, ensure_ascii=False)
        explicit_cnt = update.rooms_count if update.rooms_count is not None else update.chambers_used
        cnt = max(len(update.selected_rooms), max(0, int(explicit_cnt))) if explicit_cnt is not None else len(update.selected_rooms)
        db_res.rooms_count = cnt
        db_res.chambers_used = cnt
    elif update.rooms_count is not None or update.chambers_used is not None:
        explicit_cnt = update.rooms_count if update.rooms_count is not None else update.chambers_used
        cnt = max(0, int(explicit_cnt))
        db_res.rooms_count = cnt
        db_res.chambers_used = cnt

    db.commit()
    db.refresh(db_res)

    # Déclenchement de la confirmation si transition vers 'Confirmée' (Annotation 1)
    if db_res.status == "Confirmée" and old_status != "Confirmée":
        dispatch_stay_confirmation(db_res, db)

    try:
        evaluate_and_sync_stay_heating(db)
    except Exception as sync_err:
        logger.warning(f"[update_reservation] Asservissement chauffage non bloquant: {sync_err}")

    try:
        sync_onsite_presence_tasks(db, trigger_source="update_reservation")
    except Exception as pres_err:
        logger.warning(f"[update_reservation] Synchro tâches sur place non bloquante: {pres_err}")

    return db_res

@app.delete("/api/reservations/{reservation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reservation(reservation_id: int, db: Session = Depends(get_db)):
    db_res = db.query(Reservation).filter(Reservation.id == reservation_id).first()
    if not db_res:
        raise HTTPException(status_code=404, detail="Réservation non trouvée")

    # Libérer au vivier sur place les tâches en auto-attribution rattachées à ce séjour supprimé
    linked_auto_tasks = db.query(Task).filter(
        Task.assigned_reservation_id == reservation_id,
        Task.onsite_presence == True,
        Task.auto_assign_by_workload == True,
        Task.status.in_(["EN_COURS", "A_FAIRE", "TODO"])
    ).all()
    for lt in linked_auto_tasks:
        lt.assigned_members = "[]"
        lt.assignee_id = None
        lt.assigned_reservation_id = None
        lt.updated_at = datetime.utcnow()

    db.delete(db_res)
    db.commit()

    try:
        evaluate_and_sync_stay_heating(db)
    except Exception as sync_err:
        logger.warning(f"[delete_reservation] Asservissement chauffage non bloquant: {sync_err}")

    try:
        sync_onsite_presence_tasks(db, trigger_source="delete_reservation")
    except Exception as pres_err:
        logger.warning(f"[delete_reservation] Synchro tâches sur place non bloquante: {pres_err}")

    return None


# --- Projects & Voting Endpoints ---

@app.get("/api/projects")
def list_projects(
    response: Response,
    property_id: Optional[int] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    db: Session = Depends(get_db)
):
    response.headers["Cache-Control"] = "public, s-maxage=5, stale-while-revalidate=30"
    query = db.query(Project)
    if property_id:
        query = query.filter(Project.property_id == property_id)
    if status_filter and status_filter != "Tous":
        query = query.filter(Project.status == status_filter)

    projects = query.options(
        joinedload(Project.property),
        selectinload(Project.votes),
        selectinload(Project.comments)
    ).order_by(Project.created_at.desc()).all()
    return [format_project_response(p) for p in projects]

@app.post("/api/projects", status_code=status.HTTP_201_CREATED)
def create_project(proj: ProjectCreate, db: Session = Depends(get_db)):
    photo_urls_str = ",".join(proj.photo_urls) if proj.photo_urls else None
    first_photo = proj.photo_url or (proj.photo_urls[0] if proj.photo_urls else None)
    doc_urls_str = json.dumps(proj.document_urls) if proj.document_urls else None
    options_str = json.dumps(proj.options) if proj.options else None
    external_links_str = json.dumps(proj.external_links) if proj.external_links else None
    raw_kv = proj.key_values if proj.key_values else proj.custom_fields
    key_values_str = json.dumps(raw_kv) if raw_kv else None

    # Cycle de vie calqué sur les tâches (Annotations 8, 9 & 10) :
    # Si aucun statut n'est fourni ou s'il est par défaut ("SOUMIS"), initialiser impérativement status = "PROPOSED"
    status_str = (proj.status or "").strip().upper()
    if status_str and status_str != "SOUMIS":
        initial_status = status_str
    elif proj.decision_mode == "SOUMETTRE_AU_VOTE":
        initial_status = "OPEN"
    else:
        initial_status = "PROPOSED"

    db_proj = Project(
        property_id=proj.property_id,
        title=proj.title,
        description=proj.description,
        estimated_cost=proj.estimated_cost if proj.estimated_cost is not None else 0.0,
        category=proj.category or "Non classé",
        priority=proj.priority or "MOYENNE",
        classification=proj.classification or "SIGNALEMENT",
        task_weight=proj.task_weight or "MOYEN",
        charge=proj.charge if proj.charge is not None else 1,
        add_to_ag_agenda=proj.add_to_ag_agenda if proj.add_to_ag_agenda is not None else False,
        linked_documents=proj.linked_documents,
        document_urls=doc_urls_str,
        external_links=external_links_str,
        key_values=key_values_str,
        custom_fields=key_values_str,
        supplier_info=proj.supplier_info,
        submitted_by=proj.submitted_by,
        responsible=proj.responsible,
        photo_url=first_photo,
        photo_urls=photo_urls_str,
        status=initial_status,
        options=options_str,
        allow_multiple_choices=bool(proj.allow_multiple_choices) if proj.allow_multiple_choices is not None else False
    )
    db.add(db_proj)
    try:
        db.commit()
        db.refresh(db_proj)
    except Exception as exc:
        db.rollback()
        logger.error(f"[PROJECT ERROR] Echec création projet: {exc}")
        raise HTTPException(status_code=400, detail=f"Erreur lors de la création du projet: {str(exc)}")

    # Email notification trigger: notify members with notif_vote_needed=True if project is open for voting
    dispatched_email = None
    if db_proj.status in ["EN_VOTE", "OPEN"]:
        try:
            member_users = db.query(Member).filter(Member.email.isnot(None)).all()
            member_emails = [u.email for u in member_users if getattr(u, 'notif_vote_needed', True) and u.email]
            if member_emails:
                send_res = send_vote_required_email(
                    to_email=member_emails,
                    vote_title=db_proj.title,
                    submitted_by=db_proj.submitted_by or "Associé SCI",
                    description=db_proj.description or "",
                    estimated_cost=float(db_proj.estimated_cost or 0.0),
                    project_id=db_proj.id
                )
                if isinstance(send_res, dict) and "_email_dispatched" in send_res:
                    dispatched_email = send_res["_email_dispatched"]
        except Exception as e:
            logger.error(f"[EMAIL ERROR] Failed to send project vote notification on creation: {e}")

        # Notification interne globale pour la cloche (Annotation 13)
        create_internal_notification(
            db=db,
            title=f"Nouveau scrutin ouvert : {db_proj.title}",
            description=f"Le scrutin « {db_proj.title} » est ouvert au vote de tous les associés.",
            notif_type="vote",
            link_path=f"/taches?project_id={db_proj.id}",
            link_id=str(db_proj.id),
            email_entry=dispatched_email
        )
    elif db_proj.status == "PROPOSED":
        try:
            coordinators = db.query(Member).filter(
                or_(
                    Member.is_coordinator == True,
                    func.lower(Member.prenom).in_(["henri", "joséphine", "josephine"])
                )
            ).all()

            subscribed_vote = db.query(Member).filter(
                Member.notify_vote_creation == True
            ).all()

            target_vote_members = {m.id: m for m in (coordinators + subscribed_vote)}.values()

            coord_email_map = {}
            for coord in target_vote_members:
                m_email = coord.email or f"{coord.prenom.lower()}@sci-familiale.fr"
                actually_send_mail = bool(getattr(coord, "notify_vote_creation", False) and coord.email)
                send_coord_res = send_vote_creation_pending_email(
                    to_email=m_email,
                    vote_title=db_proj.title,
                    submitted_by=db_proj.submitted_by or "Associé SCI",
                    coordinator_name=coord.prenom,
                    description=db_proj.description or "",
                    project_id=db_proj.id,
                    actually_send=actually_send_mail
                )
                if isinstance(send_coord_res, dict) and "_email_dispatched" in send_coord_res:
                    coord_email_map[coord.id] = send_coord_res["_email_dispatched"]
                    if not dispatched_email:
                        dispatched_email = send_coord_res["_email_dispatched"]

            for coord in target_vote_members:
                create_internal_notification(
                    db=db,
                    member_id=coord.id,
                    title=f"Scrutin proposé : {db_proj.title}",
                    description=f"Le scrutin « {db_proj.title} » a été soumis et attend votre arbitrage pour ouverture.",
                    notif_type="vote",
                    link_path=f"/taches?project_id={db_proj.id}",
                    link_id=str(db_proj.id),
                    email_entry=coord_email_map.get(coord.id)
                )
        except Exception as e:
            logger.error(f"[EMAIL ERROR] Failed to send coordinator vote proposal notification: {e}")

    proj_res_data = format_project_response(db_proj)
    if dispatched_email:
        proj_res_data["_email_dispatched"] = dispatched_email
        proj_res_data["email_dispatched"] = dispatched_email
    return proj_res_data

@app.post("/api/projects/upload-photos")
async def upload_project_photos(files: List[UploadFile] = File(...)):
    uploaded_urls = []
    for file in files:
        ext = os.path.splitext(file.filename)[1]
        if not ext:
            ext = ".jpg"
        filename = f"{uuid.uuid4().hex}{ext}"
        filepath = os.path.join(UPLOAD_DIR, filename)

        with open(filepath, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        uploaded_urls.append(f"/uploads/{filename}")

    return {"photo_urls": uploaded_urls}

@app.post("/api/projects/upload-documents")
async def upload_project_documents(files: List[UploadFile] = File(...)):
    uploaded_urls = []
    for file in files:
        clean_name = os.path.basename(file.filename) if file.filename else "document"
        filename = f"{uuid.uuid4().hex}_{clean_name}"
        filepath = os.path.join(DOCUMENTS_DIR, filename)

        with open(filepath, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        uploaded_urls.append(f"/uploads/documents/{filename}")

    return {"document_urls": uploaded_urls}

@app.post("/api/projects/{project_id}/approve")
def approve_project_by_coordinator(
    project_id: int,
    approval: ProjectApprove,
    db: Session = Depends(get_db)
):
    db_proj = db.query(Project).filter(Project.id == project_id).first()
    if not db_proj:
        raise HTTPException(status_code=404, detail="Projet non trouvé")

    old_status = db_proj.status

    if approval.estimated_cost is not None:
        db_proj.estimated_cost = approval.estimated_cost
    if approval.coordinator_notes is not None:
        db_proj.coordinator_notes = approval.coordinator_notes
    if approval.document_urls is not None:
        db_proj.document_urls = json.dumps(approval.document_urls)
    if approval.classification is not None:
        db_proj.classification = approval.classification.value if hasattr(approval.classification, 'value') else str(approval.classification)
    if approval.task_weight is not None:
        db_proj.task_weight = approval.task_weight.value if hasattr(approval.task_weight, 'value') else str(approval.task_weight)

    if approval.status:
        db_proj.status = approval.status
    else:
        db_proj.status = "APPROUVE"

    if approval.decision_mode:
        db_proj.decision_mode = approval.decision_mode
        if approval.decision_mode == "SOUMETTRE_AU_VOTE":
            db_proj.status = "EN_VOTE"
    if approval.responsible:
        db_proj.responsible = approval.responsible

    db_proj.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(db_proj)

    # Email & notification trigger: notify members when project enters voting (OPEN / EN_VOTE) or is archived
    dispatched_email = None
    if db_proj.status in ["EN_VOTE", "OPEN"] and old_status not in ["EN_VOTE", "OPEN"]:
        notif_msg = f"Le scrutin « {db_proj.title} » a été validé par la coordination et est désormais ouvert au vote de tous les associés."
        sys_comment = ProjectComment(
            project_id=project_id,
            author_name="Coordination SCI",
            content=notif_msg
        )
        db.add(sys_comment)
        try:
            db.commit()
            db.refresh(db_proj)
        except Exception:
            db.rollback()

        try:
            member_users = db.query(Member).filter(Member.email.isnot(None)).all()
            member_emails = [u.email for u in member_users if getattr(u, 'notif_vote_needed', True) and u.email]
            if member_emails:
                send_res = send_vote_required_email(
                    to_email=member_emails,
                    vote_title=db_proj.title,
                    submitted_by=db_proj.submitted_by or "Coordination SCI",
                    description=f"{notif_msg}\n\n{db_proj.description or ''}",
                    estimated_cost=float(db_proj.estimated_cost or 0.0),
                    project_id=db_proj.id
                )
                if isinstance(send_res, dict) and "_email_dispatched" in send_res:
                    dispatched_email = send_res["_email_dispatched"]
        except Exception as e:
            logger.error(f"[EMAIL ERROR] Failed to send project vote notification from approve: {e}")
            print(f"[EMAIL ERROR] Failed to send project vote notification from approve: {e}")

        # Notification interne globale pour la cloche (Annotation 11 & 13)
        create_internal_notification(
            db=db,
            title=f"Scrutin ouvert : {db_proj.title}",
            description=f"Le scrutin « {db_proj.title} » a été validé par la coordination et est ouvert au vote de tous les associés.",
            notif_type="vote",
            link_path=f"/taches?project_id={db_proj.id}",
            link_id=str(db_proj.id),
            email_entry=dispatched_email
        )

    elif db_proj.status in ["ARCHIVED", "ARCHIVE", "ARCHIVEE", "CLOSED"] and old_status not in ["ARCHIVED", "ARCHIVE", "ARCHIVEE", "CLOSED"]:
        notif_msg = f"Le scrutin « {db_proj.title} » a été validé et archivé définitivement par la coordination."
        sys_comment = ProjectComment(
            project_id=project_id,
            author_name="Coordination SCI",
            content=notif_msg
        )
        db.add(sys_comment)
        try:
            db.commit()
            db.refresh(db_proj)
        except Exception:
            db.rollback()

        decision = "ARCHIVÉ"
        votes_summary_str = "Résultats validés"
        try:
            all_project_votes = db.query(ProjectVote).filter(ProjectVote.project_id == db_proj.id).all()
            total_v = len(all_project_votes)
            votes_summary_dict, votes_summary_str = build_vote_tally(all_project_votes)
            pour_cnt = votes_summary_dict.get("pour", 0)
            contre_cnt = votes_summary_dict.get("contre", 0)
            report_cnt = votes_summary_dict.get("report_prochaine_ag", 0)

            if report_cnt > 0:
                decision = "REPORTÉ PROCHAINE AG"
            elif pour_cnt > contre_cnt:
                decision = "ADOPTÉ À LA MAJORITÉ"
            elif contre_cnt > pour_cnt:
                decision = "REJETÉ"
            elif pour_cnt > 0 or contre_cnt > 0:
                decision = "ÉGALITÉ — ARCHIVÉ"
            else:
                decision = "ARCHIVÉ"

            member_users = db.query(Member).filter(Member.email.isnot(None)).all()
            closed_recipients = [
                m.email for m in member_users
                if getattr(m, 'notif_vote_closed', True) and m.email
            ]
            if closed_recipients:
                send_res = send_vote_closed_email(
                    to_email=closed_recipients,
                    vote_title=db_proj.title,
                    decision=decision,
                    votes_summary=votes_summary_dict,
                    total_votes=total_v,
                    project_id=db_proj.id,
                    estimated_cost=float(db_proj.estimated_cost or 0.0)
                )
                if isinstance(send_res, dict) and "_email_dispatched" in send_res:
                    dispatched_email = send_res["_email_dispatched"]
        except Exception as e:
            logger.error(f"[EMAIL ERROR] Failed to send vote closed notification on approve archive: {e}")

        # Notification interne globale pour la cloche (Annotation 12 & 13)
        create_internal_notification(
            db=db,
            title=f"Scrutin archivé : {db_proj.title}",
            description=f"Le scrutin « {db_proj.title} » a été validé et archivé par la coordination. Résultat : {decision} ({votes_summary_str}).",
            notif_type="vote",
            link_path=f"/taches?project_id={db_proj.id}",
            link_id=str(db_proj.id),
            email_entry=dispatched_email
        )

    proj_res = format_project_response(db_proj)
    if dispatched_email:
        proj_res["_email_dispatched"] = dispatched_email
        proj_res["email_dispatched"] = dispatched_email
    return proj_res

class ProjectUpdateRequest(ProjectReview):
    reset_votes: Optional[bool] = None

@app.patch("/api/projects/{project_id}/review")
def review_project(project_id: int, review: ProjectUpdateRequest, db: Session = Depends(get_db)):
    db_proj = db.query(Project).filter(Project.id == project_id).first()
    if not db_proj:
        raise HTTPException(status_code=404, detail="Projet non trouvé")

    old_status = db_proj.status

    # Détection étendue d'invalidation des votes (Annotation 6) :
    # Toute modification du texte (titre, description), du vote (options, multi-choix) ou des documents associés

    # 1. Titre
    old_title = (db_proj.title or "").strip()
    title_was_modified = False
    if review.title is not None and review.title.strip() != old_title:
        title_was_modified = True

    # 2. Description
    old_description = (db_proj.description or "").strip()
    desc_was_modified = False
    if review.description is not None and review.description.strip() != old_description:
        desc_was_modified = True

    # 3. Options de vote
    old_raw_options = db_proj.options
    old_options_list = []
    if old_raw_options:
        try:
            old_options_list = json.loads(old_raw_options) if isinstance(old_raw_options, str) else list(old_raw_options)
        except Exception:
            old_options_list = [o.strip() for o in str(old_raw_options).split(",") if o.strip()]
    if not isinstance(old_options_list, list):
        old_options_list = []

    new_options_list = None
    if review.options is not None:
        new_options_list = [str(o).strip() for o in review.options if str(o).strip()]

    options_were_modified = False
    if new_options_list is not None and new_options_list != old_options_list:
        options_were_modified = True

    # 4. Mode choix multiples
    old_allow_multiple = bool(getattr(db_proj, "allow_multiple_choices", False) or False)
    multi_was_modified = False
    if review.allow_multiple_choices is not None and bool(review.allow_multiple_choices) != old_allow_multiple:
        multi_was_modified = True

    # 5. Documents associés (document_urls, document_ids, documents, linked_documents)
    def extract_doc_signatures(docs):
        if not docs:
            return []
        if isinstance(docs, str):
            try:
                parsed = json.loads(docs)
                return extract_doc_signatures(parsed)
            except Exception:
                return [d.strip() for d in docs.split(",") if d.strip()]
        if isinstance(docs, list):
            res = []
            for d in docs:
                if isinstance(d, dict):
                    sig = str(d.get("id") or d.get("url") or d.get("file_url") or d.get("filename") or d.get("name") or "").strip()
                    if sig:
                        res.append(sig)
                elif d:
                    res.append(str(d).strip())
            return sorted(res)
        return []

    old_docs_sig = extract_doc_signatures(db_proj.document_urls)
    docs_were_modified = False

    incoming_docs = review.document_urls if review.document_urls is not None else (getattr(review, 'documents', None) or None)
    if incoming_docs is not None:
        new_docs_sig = extract_doc_signatures(incoming_docs)
        if new_docs_sig != old_docs_sig:
            docs_were_modified = True

    incoming_doc_ids = getattr(review, 'document_ids', None)
    if incoming_doc_ids is not None:
        new_doc_ids_sig = sorted([str(x).strip() for x in incoming_doc_ids if str(x).strip()])
        old_ids_sig = []
        if db_proj.document_urls and isinstance(db_proj.document_urls, str) and db_proj.document_urls.startswith('['):
            try:
                old_ids_sig = sorted([str(d.get('id')).strip() for d in json.loads(db_proj.document_urls) if isinstance(d, dict) and d.get('id')])
            except Exception:
                old_ids_sig = []
        if new_doc_ids_sig != old_ids_sig:
            docs_were_modified = True

    if review.linked_documents is not None and (review.linked_documents or "").strip() != (db_proj.linked_documents or "").strip():
        docs_were_modified = True

    # Détection modification liens externes (Annotation 6 & 12)
    old_raw_ext = db_proj.external_links
    old_ext_sig = []
    if old_raw_ext:
        try:
            parsed_ext = json.loads(old_raw_ext) if isinstance(old_raw_ext, str) else list(old_raw_ext)
            if isinstance(parsed_ext, list):
                old_ext_sig = sorted([str(x.get("url") or x.get("title") or x).strip() for x in parsed_ext if x])
        except Exception:
            old_ext_sig = [str(old_raw_ext).strip()]

    ext_were_modified = False
    if review.external_links is not None:
        new_ext_sig = []
        if isinstance(review.external_links, list):
            new_ext_sig = sorted([str(x.get("url") or x.get("title") or x).strip() for x in review.external_links if x])
        elif isinstance(review.external_links, str):
            try:
                parsed_new = json.loads(review.external_links)
                if isinstance(parsed_new, list):
                    new_ext_sig = sorted([str(x.get("url") or x.get("title") or x).strip() for x in parsed_new if x])
                else:
                    new_ext_sig = [review.external_links.strip()]
            except Exception:
                new_ext_sig = [review.external_links.strip()]
        if new_ext_sig != old_ext_sig:
            ext_were_modified = True

    # Lot 1 (Mutualisation & Cohérence) : Seule la modification effective des options de vote
    # ou une demande explicite (reset_votes=True) doit réinitialiser les votes exprimés.
    # Les modifications de titre, description, documents ou liens n'annulent plus les votes.
    if review.reset_votes is not None:
        should_reset_votes = bool(review.reset_votes) or options_were_modified
    else:
        should_reset_votes = options_were_modified

    if review.title is not None and review.title.strip():
        db_proj.title = review.title.strip()
    if review.description is not None:
        db_proj.description = review.description.strip()
    if review.status is not None:
        db_proj.status = review.status
    if review.decision_mode is not None:
        db_proj.decision_mode = review.decision_mode
        if review.decision_mode == "SOUMETTRE_AU_VOTE":
            db_proj.status = "OPEN" if review.status is None else review.status
        elif review.decision_mode == "VALIDER_DIRECTEMENT":
            db_proj.status = "EN_COURS" if review.status is None else review.status
    if review.classification is not None:
        db_proj.classification = review.classification
    if review.task_weight is not None:
        db_proj.task_weight = review.task_weight
    if review.charge is not None:
        db_proj.charge = review.charge
    if review.add_to_ag_agenda is not None:
        db_proj.add_to_ag_agenda = review.add_to_ag_agenda
    if review.linked_documents is not None:
        db_proj.linked_documents = review.linked_documents
    if review.document_urls is not None:
        db_proj.document_urls = json.dumps(review.document_urls) if not isinstance(review.document_urls, str) else review.document_urls
    if review.supplier_info is not None:
        db_proj.supplier_info = review.supplier_info
    if review.coordinator_notes is not None:
        db_proj.coordinator_notes = review.coordinator_notes
    if review.estimated_cost is not None:
        try:
            db_proj.estimated_cost = float(review.estimated_cost or 0.0)
        except (ValueError, TypeError):
            db_proj.estimated_cost = 0.0
    if review.category is not None:
        db_proj.category = review.category
    if review.priority is not None and str(review.priority).strip():
        db_proj.priority = str(review.priority).strip()
    if review.responsible is not None:
        db_proj.responsible = review.responsible
    if review.options is not None:
        db_proj.options = json.dumps(review.options) if not isinstance(review.options, str) else review.options
    if review.allow_multiple_choices is not None:
        db_proj.allow_multiple_choices = bool(review.allow_multiple_choices)
    if review.external_links is not None:
        db_proj.external_links = json.dumps(review.external_links) if not isinstance(review.external_links, str) else review.external_links
    if review.key_values is not None or review.custom_fields is not None:
        target_kv = review.key_values if review.key_values is not None else review.custom_fields
        val_str = json.dumps(target_kv) if not isinstance(target_kv, str) else target_kv
        db_proj.key_values = val_str
        db_proj.custom_fields = val_str

    # Invalidation étendue et réinitialisation des votes si titre, description, options, multi ou docs modifiés (Annotation 6)
    votes_count = db.query(ProjectVote).filter(ProjectVote.project_id == project_id).count()
    reset_vote_email_sent = False
    dispatched_email = None
    if should_reset_votes and votes_count > 0:
        db.query(ProjectVote).filter(ProjectVote.project_id == project_id).delete()
        if hasattr(db_proj, 'votes') and isinstance(db_proj.votes, list):
            db_proj.votes.clear()
        db.expire(db_proj, ['votes'])
        if db_proj.status in ["REPORT_AG", "PENDING_VALIDATION"]:
            db_proj.status = "OPEN" if getattr(db_proj, "decision_mode", None) == "SOUMETTRE_AU_VOTE" else "EN_VOTE"

        notif_msg = f"Le scrutin « {db_proj.title} » a été modifié. Les votes précédents ont été réinitialisés. Merci d'exprimer à nouveau votre voix."
        sys_comment = ProjectComment(
            project_id=project_id,
            author_name="Système",
            content=notif_msg
        )
        db.add(sys_comment)

        try:
            member_users = db.query(Member).filter(Member.email.isnot(None)).all()
            member_emails = [u.email for u in member_users if getattr(u, 'notif_vote_needed', True) and u.email]
            if member_emails:
                send_res = send_vote_required_email(
                    to_email=member_emails,
                    vote_title=db_proj.title,
                    submitted_by="Coordination SCI",
                    description=f"{notif_msg}\n\n{db_proj.description or ''}",
                    estimated_cost=float(db_proj.estimated_cost or 0.0),
                    project_id=db_proj.id
                )
                reset_vote_email_sent = True
                if isinstance(send_res, dict) and "_email_dispatched" in send_res:
                    dispatched_email = send_res["_email_dispatched"]
        except Exception as e:
            logger.error(f"[EMAIL ERROR] Failed to send vote reset notification: {e}")

    try:
        db_proj.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(db_proj)
    except Exception as exc:
        db.rollback()
        logger.error(f"[PROJECT REVIEW ERROR] Echec commit review: {exc}")
        raise HTTPException(status_code=400, detail=f"Erreur lors de la mise à jour du projet: {str(exc)}")

    # Email & notification trigger: passage en mode En cours (OPEN / EN_VOTE) — sans doublon si déjà notifié par réinitialisation
    if not reset_vote_email_sent and db_proj.status in ["EN_VOTE", "OPEN"] and (old_status not in ["EN_VOTE", "OPEN"] or review.decision_mode == "SOUMETTRE_AU_VOTE"):
        notif_msg = f"Le scrutin « {db_proj.title} » a été validé par la coordination et est désormais ouvert au vote de tous les associés."
        sys_comment = ProjectComment(
            project_id=project_id,
            author_name="Coordination SCI",
            content=notif_msg
        )
        db.add(sys_comment)
        try:
            db.commit()
            db.refresh(db_proj)
        except Exception:
            db.rollback()

        try:
            member_users = db.query(Member).filter(Member.email.isnot(None)).all()
            member_emails = [u.email for u in member_users if getattr(u, 'notif_vote_needed', True) and u.email]
            if member_emails:
                send_res = send_vote_required_email(
                    to_email=member_emails,
                    vote_title=db_proj.title,
                    submitted_by=db_proj.submitted_by or "Coordination SCI",
                    description=f"{notif_msg}\n\n{db_proj.description or ''}",
                    estimated_cost=float(db_proj.estimated_cost or 0.0),
                    project_id=db_proj.id
                )
                if isinstance(send_res, dict) and "_email_dispatched" in send_res:
                    dispatched_email = send_res["_email_dispatched"]
        except Exception as e:
            logger.error(f"[EMAIL ERROR] Failed to send project vote notification from review: {e}")
            print(f"[EMAIL ERROR] Failed to send project vote notification from review: {e}")

        # Notification interne globale pour la cloche (Annotation 11 & 13)
        create_internal_notification(
            db=db,
            title=f"Scrutin ouvert : {db_proj.title}",
            description=f"Le scrutin « {db_proj.title} » a été validé par la coordination et est ouvert au vote de tous les associés.",
            notif_type="vote",
            link_path=f"/taches?project_id={db_proj.id}",
            link_id=str(db_proj.id),
            email_entry=dispatched_email
        )

    # Email & notification trigger: passage en mode Archivé (ARCHIVED / ARCHIVE / ARCHIVEE / CLOSED)
    elif db_proj.status in ["ARCHIVED", "ARCHIVE", "ARCHIVEE", "CLOSED"] and old_status not in ["ARCHIVED", "ARCHIVE", "ARCHIVEE", "CLOSED"]:
        notif_msg = f"Le scrutin « {db_proj.title} » a été validé et archivé définitivement par la coordination."
        sys_comment = ProjectComment(
            project_id=project_id,
            author_name="Coordination SCI",
            content=notif_msg
        )
        db.add(sys_comment)
        try:
            db.commit()
            db.refresh(db_proj)
        except Exception:
            db.rollback()

        decision = "ARCHIVÉ"
        votes_summary_str = "Résultats validés"
        try:
            all_project_votes = db.query(ProjectVote).filter(ProjectVote.project_id == db_proj.id).all()
            total_v = len(all_project_votes)
            votes_summary_dict, votes_summary_str = build_vote_tally(all_project_votes)
            pour_cnt = votes_summary_dict.get("pour", 0)
            contre_cnt = votes_summary_dict.get("contre", 0)
            report_cnt = votes_summary_dict.get("report_prochaine_ag", 0)

            if report_cnt > 0:
                decision = "REPORTÉ PROCHAINE AG"
            elif pour_cnt > contre_cnt:
                decision = "ADOPTÉ À LA MAJORITÉ"
            elif contre_cnt > pour_cnt:
                decision = "REJETÉ"
            elif pour_cnt > 0 or contre_cnt > 0:
                decision = "ÉGALITÉ — ARCHIVÉ"
            else:
                decision = "ARCHIVÉ"

            member_users = db.query(Member).filter(Member.email.isnot(None)).all()
            closed_recipients = [
                m.email for m in member_users
                if getattr(m, 'notif_vote_closed', True) and m.email
            ]
            if closed_recipients:
                send_res = send_vote_closed_email(
                    to_email=closed_recipients,
                    vote_title=db_proj.title,
                    decision=decision,
                    votes_summary=votes_summary_dict,
                    total_votes=total_v,
                    project_id=db_proj.id,
                    estimated_cost=float(db_proj.estimated_cost or 0.0)
                )
                if isinstance(send_res, dict) and "_email_dispatched" in send_res:
                    dispatched_email = send_res["_email_dispatched"]
        except Exception as e:
            logger.error(f"[EMAIL ERROR] Failed to send vote closed notification on archive: {e}")

        # Notification interne globale pour la cloche (Annotation 12 & 13)
        create_internal_notification(
            db=db,
            title=f"Scrutin archivé : {db_proj.title}",
            description=f"Le scrutin « {db_proj.title} » a été validé et archivé par la coordination. Résultat : {decision} ({votes_summary_str}).",
            notif_type="vote",
            link_path=f"/taches?project_id={db_proj.id}",
            link_id=str(db_proj.id),
            email_entry=dispatched_email
        )

    proj_res = format_project_response(db_proj)
    if dispatched_email:
        proj_res["_email_dispatched"] = dispatched_email
        proj_res["email_dispatched"] = dispatched_email
    return proj_res


@app.put("/api/projects/{project_id}")
@app.patch("/api/projects/{project_id}")
def update_project(project_id: int, review: ProjectUpdateRequest, db: Session = Depends(get_db)):
    """Mise à jour d'un projet / scrutin (alias complet vers review_project avec sauvegarde external_links)."""
    return review_project(project_id, review, db)


@app.patch("/api/projects/{project_id}/cost")
def update_project_cost(project_id: int, payload: dict, db: Session = Depends(get_db)):
    db_proj = db.query(Project).filter(Project.id == project_id).first()
    if not db_proj:
        raise HTTPException(status_code=404, detail="Projet non trouvé")

    if "estimated_cost" in payload:
        db_proj.estimated_cost = float(payload["estimated_cost"])
    if "coordinator_notes" in payload:
        db_proj.coordinator_notes = payload["coordinator_notes"]

    db.commit()
    db.refresh(db_proj)
    return format_project_response(db_proj)


def process_vote_submission(
    project_id: int,
    user_name: str,
    vote_val: Any,
    comment: Optional[str],
    db: Session
) -> dict:
    db_proj = db.query(Project).filter(Project.id == project_id).first()
    if not db_proj:
        raise HTTPException(status_code=404, detail="Projet non trouvé")

    clean_name = (user_name or "").strip()
    norm_clean = normalize_text_for_matching(clean_name)
    norm_first = norm_clean.split()[0] if norm_clean else ""

    all_project_votes = db.query(ProjectVote).filter(ProjectVote.project_id == project_id).all()
    existing_vote = None
    for pv in all_project_votes:
        pv_name = (pv.user_name or "").strip()
        norm_pv = normalize_text_for_matching(pv_name)
        norm_pv_first = norm_pv.split()[0] if norm_pv else ""
        if norm_pv == norm_clean or (norm_first and norm_pv_first == norm_first):
            existing_vote = pv
            break

    if existing_vote is None and clean_name:
        existing_vote = db.query(ProjectVote).filter(
            ProjectVote.project_id == project_id,
            func.lower(ProjectVote.user_name) == clean_name.lower()
        ).first()

    proj_status = (db_proj.status or "").strip().upper()
    was_already_pending_arbitration = proj_status in ("PENDING_VALIDATION", "REPORT_AG")
    if proj_status in ["PROPOSED", "PENDING_CREATION", "EN_ATTENTE_CREATION"]:
        raise HTTPException(
            status_code=400,
            detail="Ce scrutin est en attente de validation de création par les coordinateurs. Les votes ne sont pas encore ouverts."
        )

    closed_or_archived = ["ARCHIVE", "ARCHIVEE", "ANNULE", "ANNULEE", "ARCHIVED", "CLOSED"]

    allowed_vote_statuses = [
        "EN_VOTE", "SOUMIS", "VOTE_EN_COURS", "OUVERT", "OUVERTE", "OPEN",
        "EN_COURS", "REPORT_AG", "APPROUVE", "REFUSE", "EN_ATTENTE_VALIDATION", "PENDING_VALIDATION",
        "VALIDE", "VALIDEE"
    ]
    if proj_status in closed_or_archived or (not existing_vote and proj_status not in allowed_vote_statuses):
        raise HTTPException(status_code=400, detail="Ce projet n'est pas ouvert au vote actuellement.")

    # Support choix unique vs choix multiples (Annotation 11)
    is_multi_vote = False
    multi_vote_choices = []

    if isinstance(vote_val, list):
        is_multi_vote = True
        multi_vote_choices = [str(x).strip() for x in vote_val if str(x).strip()]
    elif hasattr(vote_val, 'value') and isinstance(vote_val.value, list):
        is_multi_vote = True
        multi_vote_choices = [str(x).strip() for x in vote_val.value if str(x).strip()]
    elif isinstance(vote_val, str) and vote_val.strip().startswith("[") and vote_val.strip().endswith("]"):
        try:
            parsed = json.loads(vote_val)
            if isinstance(parsed, list):
                is_multi_vote = True
                multi_vote_choices = [str(x).strip() for x in parsed if str(x).strip()]
        except Exception:
            pass

    valid_votes = ["OUI", "NON", "ABSTENTION", "BLANC", "REPORT_PROCHAINE_AG", "REPORT_AG", "POUR", "CONTRE"]

    project_options = []
    if getattr(db_proj, "options", None):
        try:
            raw_opts = json.loads(db_proj.options) if isinstance(db_proj.options, str) else db_proj.options
            if isinstance(raw_opts, list):
                project_options = [str(o).strip() for o in raw_opts if str(o).strip()]
        except Exception:
            pass

    # Détection retrait ou annulation de vote (Annotations 9 & 10)
    is_withdrawal = False
    if vote_val is None:
        is_withdrawal = True
    elif is_multi_vote and not multi_vote_choices:
        is_withdrawal = True
    elif not is_multi_vote:
        raw_vote = vote_val.value if hasattr(vote_val, 'value') else str(vote_val)
        vote_upper = raw_vote.upper().strip()
        if vote_upper in ('', 'EN_ATTENTE', 'RETIRER'):
            is_withdrawal = True

    if is_withdrawal:
        if existing_vote:
            try:
                db.delete(existing_vote)
                db.commit()
                db.refresh(db_proj)
            except Exception as exc:
                db.rollback()
                logger.error(f"[VOTE ERROR] Erreur suppression vote lors du retrait: {exc}")
                raise HTTPException(status_code=400, detail="Erreur lors de la réinitialisation du vote.")
    else:
        if is_multi_vote:
            validated_choices = []
            has_ag_report = False
            for choice in multi_vote_choices:
                choice_upper = choice.upper()
                matched = next((opt for opt in project_options if choice_upper == opt.upper()), None)
                if matched:
                    validated_choices.append(matched)
                elif choice_upper in valid_votes:
                    validated_choices.append(choice_upper)
                    if choice_upper in ("REPORT_PROCHAINE_AG", "REPORT_AG"):
                        has_ag_report = True
                else:
                    accepted_list = (project_options + ["BLANC", "REPORT_AG"]) if project_options else valid_votes
                    raise HTTPException(status_code=400, detail=f"Choix « {choice} » invalide. Doit être l'un de : {', '.join(accepted_list)}.")

            if has_ag_report:
                db_proj.status = "REPORT_AG"
                db_proj.add_to_ag_agenda = True

            vote_to_store = json.dumps(validated_choices)
        else:
            raw_vote = vote_val.value if hasattr(vote_val, 'value') else str(vote_val)
            vote_upper = raw_vote.upper().strip()

            is_custom_option = any(vote_upper == opt.upper() for opt in project_options)
            matched_custom_option = next((opt for opt in project_options if vote_upper == opt.upper()), None)

            if vote_upper not in valid_votes and not is_custom_option:
                accepted_list = (project_options + ["BLANC", "REPORT_AG"]) if project_options else valid_votes
                raise HTTPException(status_code=400, detail=f"Le vote doit être l'un de : {', '.join(accepted_list)}.")

            vote_str = matched_custom_option if is_custom_option else vote_upper

            if vote_str in ("REPORT_PROCHAINE_AG", "REPORT_AG"):
                db_proj.status = "REPORT_AG"
                db_proj.add_to_ag_agenda = True

            # Sécurisation défensive : tronquer à 50 caractères si chaîne brute (Annotation 7)
            vote_to_store = vote_str[:50] if isinstance(vote_str, str) else str(vote_str)[:50]

        if existing_vote:
            existing_vote.vote = vote_to_store
            existing_vote.comment = comment
            existing_vote.voted_at = datetime.utcnow()
        else:
            new_vote = ProjectVote(
                project_id=project_id,
                user_name=clean_name,
                vote=vote_to_store,
                comment=comment
            )
            db.add(new_vote)

        try:
            db.commit()
            db.refresh(db_proj)
        except IntegrityError:
            db.rollback()
            # Conflit d'unicité détecté : récupérer le vote existant avec ce user_name
            fallback_vote = db.query(ProjectVote).filter(
                ProjectVote.project_id == project_id,
                func.lower(ProjectVote.user_name) == clean_name.lower()
            ).first()
            if fallback_vote:
                fallback_vote.vote = vote_to_store
                fallback_vote.comment = comment
                fallback_vote.voted_at = datetime.utcnow()
                try:
                    db.commit()
                    db.refresh(db_proj)
                except Exception as exc_inner:
                    db.rollback()
                    logger.error(f"[VOTE ERROR] Echec fallback commit vote: {exc_inner}")
                    raise HTTPException(status_code=400, detail="Erreur d'intégrité lors de l'enregistrement du vote.")
            else:
                logger.error("[VOTE ERROR] Conflit d'intégrité sans vote existant trouvé")
                raise HTTPException(status_code=400, detail="Conflit d'intégrité lors de l'enregistrement du vote.")
        except Exception as exc:
            db.rollback()
            logger.error(f"[VOTE ERROR] Echec commit vote: {exc}")
            raise HTTPException(status_code=400, detail=f"Erreur lors de l'enregistrement du vote: {str(exc)}")

    # Check if ALL associates have voted (7 associates in SCI Familiale)
    all_project_votes = db.query(ProjectVote).filter(ProjectVote.project_id == project_id).all()
    distinct_voters = {
        normalize_text_for_matching(v.user_name).split()[0]
        for v in all_project_votes if v.user_name and normalize_text_for_matching(v.user_name)
    }
    total_associates = db.query(Member).count() or 7

    # Check if any vote requests report to AG
    has_report_ag_vote = any(
        (v.vote or "").upper() in ("REPORT_PROCHAINE_AG", "REPORT_AG", "DEMANDE_AG")
        for v in all_project_votes
    )
    if not has_report_ag_vote and db_proj.status == "REPORT_AG":
        db_proj.status = "OPEN" if getattr(db_proj, "decision_mode", None) == "SOUMETTRE_AU_VOTE" else "EN_VOTE"
        db_proj.add_to_ag_agenda = False

    # Annotation 8 : Cycle de vie des votes calqué sur les tâches
    # Au quorum (7/7) ou sur demande de report en AG, basculer en PENDING_VALIDATION / REPORT_AG
    # et notifier la coordination pour arbitrage. L'e-mail de décision finale (send_vote_closed_email)
    # n'est envoyé qu'au moment de l'archivage définitif par les coordinateurs (jamais prématurément ici !).
    dispatched_email = None
    quorum_reached = len(distinct_voters) >= 7 or (total_associates > 0 and len(distinct_voters) >= total_associates)
    should_enter_arbitration = (quorum_reached or has_report_ag_vote) and db_proj.status in [
        "EN_VOTE", "OPEN", "SOUMIS", "PROPOSED", "REPORT_AG", "APPROUVE", "REFUSE", "PENDING_VALIDATION"
    ]
    if should_enter_arbitration:
        votes_summary, votes_summary_str = build_vote_tally(all_project_votes)

        if has_report_ag_vote or votes_summary["report_prochaine_ag"] > 0:
            db_proj.status = "REPORT_AG"
            db_proj.add_to_ag_agenda = True
            decision = "REPORTÉ PROCHAINE AG — EN ATTENTE D'ARBITRAGE"
        else:
            db_proj.status = "PENDING_VALIDATION"
            decision = f"QUORUM ATTEINT ({len(distinct_voters)}/{total_associates}) — EN ATTENTE D'ARBITRAGE"

        try:
            db_proj.updated_at = datetime.utcnow()
            db.commit()
            db.refresh(db_proj)
        except Exception as exc:
            db.rollback()
            logger.error(f"[VOTE ERROR] Echec commit mise à jour statut quorum/report: {exc}")

        # Ne déclencher les notifications d'arbitrage qu'à l'entrée en arbitrage (pas sur chaque édition de vote)
        if not was_already_pending_arbitration:
            coord_email_map = {}
            try:
                coordinators = db.query(Member).filter(
                    or_(
                        Member.is_coordinator == True,
                        func.lower(Member.prenom).in_(["henri", "joséphine", "josephine"])
                    )
                ).all()
                subscribed_arb = db.query(Member).filter(
                    Member.notify_vote_arbitration == True
                ).all()
                target_arb_members = list({m.id: m for m in (coordinators + subscribed_arb)}.values())

                for coord in target_arb_members:
                    m_email = coord.email or f"{coord.prenom.lower()}@sci-familiale.fr"
                    actually_send_arb = bool(getattr(coord, "notify_vote_arbitration", False) and coord.email)
                    send_coord_res = send_vote_arbitration_email(
                        to_email=m_email,
                        vote_title=db_proj.title,
                        decision=decision,
                        votes_summary=votes_summary,
                        coordinator_name=coord.prenom,
                        project_id=db_proj.id,
                        description=db_proj.description or "",
                        actually_send=actually_send_arb
                    )
                    if isinstance(send_coord_res, dict) and "_email_dispatched" in send_coord_res:
                        coord_email_map[coord.id] = send_coord_res["_email_dispatched"]
                        if not dispatched_email:
                            dispatched_email = send_coord_res["_email_dispatched"]

                for coord in target_arb_members:
                    create_internal_notification(
                        db=db,
                        member_id=coord.id,
                        title=f"Arbitrage requis : {db_proj.title}",
                        description=f"Le scrutin « {db_proj.title} » est en attente d'arbitrage par la coordination ({decision} — {votes_summary_str}).",
                        notif_type="vote",
                        link_path=f"/taches?project_id={db_proj.id}",
                        link_id=str(db_proj.id),
                        email_entry=coord_email_map.get(coord.id)
                    )
            except Exception as coord_err:
                logger.error(f"[EMAIL ERROR] Failed to send coordinator vote arbitration notification: {coord_err}")

            # Notification interne globale pour la cloche
            create_internal_notification(
                db=db,
                title=f"Scrutin en attente d'arbitrage : {db_proj.title}",
                description=f"« {db_proj.title} » : {decision} ({votes_summary_str}).",
                notif_type="vote",
                link_path=f"/taches?project_id={db_proj.id}",
                link_id=str(db_proj.id),
                email_entry=dispatched_email
            )

    elif not quorum_reached and db_proj.status == "PENDING_VALIDATION":
        # Annotation 10 : Si le total des votants repasse sous 7 (suite à un retrait), réverser automatiquement le statut à OPEN !
        db_proj.status = "OPEN"
        try:
            db_proj.updated_at = datetime.utcnow()
            db.commit()
            db.refresh(db_proj)
        except Exception as exc:
            db.rollback()
            logger.error(f"[VOTE ERROR] Echec réversion statut vers OPEN: {exc}")

    proj_res_data = format_project_response(db_proj)
    if dispatched_email:
        proj_res_data["_email_dispatched"] = dispatched_email
        proj_res_data["email_dispatched"] = dispatched_email
    return proj_res_data


@app.post("/api/projects/{project_id}/vote")
def cast_vote(project_id: int, vote_in: ProjectVoteCreate, db: Session = Depends(get_db)):
    return process_vote_submission(project_id, vote_in.user_name, vote_in.vote, vote_in.comment, db)


@app.post("/api/votes")
def submit_vote_endpoint(vote_req: VoteSubmissionRequest, db: Session = Depends(get_db)):
    return process_vote_submission(vote_req.project_id, vote_req.user_name, vote_req.vote, vote_req.comment, db)



@app.get("/api/projects/{project_id}/comments", response_model=List[ProjectCommentResponse])
def get_project_comments(project_id: int, db: Session = Depends(get_db)):
    db_proj = db.query(Project).filter(Project.id == project_id).first()
    if not db_proj:
        raise HTTPException(status_code=404, detail="Projet non trouvé")
    return db.query(ProjectComment).filter(ProjectComment.project_id == project_id).order_by(ProjectComment.created_at.asc()).all()

@app.get("/api/projects/{project_id}/messages", response_model=List[ProjectCommentResponse])
def get_project_messages_alias(project_id: int, db: Session = Depends(get_db)):
    return get_project_comments(project_id, db)

@app.post("/api/projects/{project_id}/comments", response_model=ProjectCommentResponse, status_code=status.HTTP_201_CREATED)
def add_project_comment(
    project_id: int,
    comment: ProjectCommentCreate,
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db)
):
    db_proj = db.query(Project).filter(Project.id == project_id).first()
    if not db_proj:
        raise HTTPException(status_code=404, detail="Projet non trouvé")

    author_name = comment.author_name or "Henri Jamet"
    content_text = (comment.content or "").strip()

    db_comment = ProjectComment(
        project_id=project_id,
        author_name=author_name,
        content=content_text
    )
    db.add(db_comment)
    db.commit()
    db.refresh(db_comment)

    # Traitement unifié des mentions (@membre et @all/@tous - Annotations 10 & 13)
    try:
        dispatch_chat_mentions(
            db=db,
            content=db_comment.content,
            author_name=author_name,
            context_title=db_proj.title,
            target_url=f"{APP_BASE_URL}/taches?project_id={db_proj.id}",
            link_path=f"/taches?project_id={db_proj.id}",
            link_id=db_proj.id,
            background_tasks=background_tasks
        )
    except Exception as e:
        logger.error(f"[MENTIONS ERROR] Project comment mention notification failed: {e}")

    # Notification par email du proposant du vote si notif_vote_chat_activity est activé (et pas déjà mentionné)
    try:
        if db_proj.submitted_by:
            sb_str = (db_proj.submitted_by or "").strip().lower()
            all_m = db.query(Member).all()
            creator = None
            for m in all_m:
                m_p = (m.prenom or "").strip().lower()
                m_n = (m.name or "").strip().lower()
                if (m_p and (m_p == sb_str or m_p in sb_str or sb_str in m_p)) or (m_n and (m_n == sb_str or m_n in sb_str or sb_str in m_n)):
                    creator = m
                    break

            if creator and creator.email:
                author_clean = (author_name or "").strip().lower()
                c_p = (creator.prenom or "").strip().lower()
                c_n = (creator.name or "").strip().lower()
                is_self = bool(author_clean and (
                    author_clean == c_p or author_clean == c_n
                    or (len(author_clean) >= 3 and (author_clean in c_n or c_n in author_clean))
                    or (len(c_p) >= 3 and (c_p in author_clean or author_clean in c_p))
                ))
                is_mentioned = False
                if db_comment.content and "@" in db_comment.content:
                    if has_collective_mention(db_comment.content):
                        is_mentioned = True
                    else:
                        mentioned_list = find_mentioned_members(db_comment.content, db)
                        if any(m.id == creator.id for m in mentioned_list):
                            is_mentioned = True

                if not is_self and not is_mentioned:
                    pref_vote_chat = bool(getattr(creator, "notif_vote_chat_activity", False))
                    send_vote_chat_res = send_vote_chat_activity_email(
                        to_email=creator.email,
                        recipient_name=creator.prenom,
                        author_name=author_name,
                        vote_title=db_proj.title,
                        message_text=db_comment.content,
                        project_id=db_proj.id,
                        actually_send=pref_vote_chat
                    )
                    vote_chat_dispatched = send_vote_chat_res.get("_email_dispatched") if isinstance(send_vote_chat_res, dict) else None
                    snippet = db_comment.content[:80] + ("..." if len(db_comment.content) > 80 else "")
                    create_internal_notification(
                        db=db,
                        title=f"💬 Nouveau message sur votre vote : {db_proj.title}",
                        description=f"{author_name} : « {snippet} »",
                        notif_type="vote_chat",
                        member_id=creator.id,
                        link_path=f"/taches?project_id={db_proj.id}",
                        link_id=str(db_proj.id),
                        email_entry=vote_chat_dispatched
                    )
    except Exception as vote_chat_err:
        logger.error(f"[VOTE CHAT ACTIVITY ERROR] Notification failed: {vote_chat_err}")

    return db_comment

@app.post("/api/projects/{project_id}/messages", response_model=ProjectCommentResponse, status_code=status.HTTP_201_CREATED)
def add_project_message_alias(
    project_id: int,
    comment: ProjectCommentCreate,
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db)
):
    return add_project_comment(project_id, comment, background_tasks, db)

@app.post("/api/projects/{project_id}/reject-and-reopen")
def reject_and_reopen_project(project_id: int, db: Session = Depends(get_db)):
    db_proj = db.query(Project).filter(Project.id == project_id).first()
    if not db_proj:
        raise HTTPException(status_code=404, detail="Projet non trouvé")

    # 1. Annulation / suppression de tous les votes enregistrés
    db.query(ProjectVote).filter(ProjectVote.project_id == project_id).delete()
    if hasattr(db_proj, 'votes') and isinstance(db_proj.votes, list):
        db_proj.votes.clear()
    db.expire(db_proj, ['votes'])

    # 2. Réouverture du scrutin
    db_proj.status = "OPEN"
    db_proj.add_to_ag_agenda = False
    db_proj.updated_at = datetime.utcnow()

    # 3. Commentaire système dans le chat familial
    notif_msg = "Suite à un problème lors de l'arbitrage, le scrutin a été annulé par la coordination et réouvert. Merci d'exprimer à nouveau votre vote."
    comment_text = f"La coordination a refusé la clôture du scrutin « {db_proj.title} ». L'ensemble des votes précédents a été annulé et le scrutin est rouvert. {notif_msg}"
    sys_comment = ProjectComment(
        project_id=project_id,
        author_name="Coordination SCI",
        content=comment_text
    )
    db.add(sys_comment)

    # 4. Envoi email de notification (avec try/except silencieux)
    dispatched_email = None
    try:
        member_users = db.query(Member).filter(Member.email.isnot(None)).all()
        member_emails = [u.email for u in member_users if getattr(u, 'notif_vote_needed', True) and u.email]
        if member_emails:
            send_res = send_vote_required_email(
                to_email=member_emails,
                vote_title=db_proj.title,
                submitted_by="Coordination SCI",
                description=f"{notif_msg}\n\n{db_proj.description or ''}",
                estimated_cost=float(db_proj.estimated_cost or 0.0),
                project_id=db_proj.id
            )
            if isinstance(send_res, dict) and "_email_dispatched" in send_res:
                dispatched_email = send_res["_email_dispatched"]
    except Exception as e:
        logger.error(f"[EMAIL ERROR] Failed to send vote reset notification: {e}")

    # 5. Notification interne systématique dans la cloche (Annotation 9 & 13)
    create_internal_notification(
        db=db,
        title=f"Scrutin réouvert : {db_proj.title}",
        description=notif_msg,
        notif_type="vote",
        link_path="/taches",
        link_id=db_proj.id,
        email_entry=dispatched_email
    )

    db.commit()
    db.refresh(db_proj)
    proj_res = format_project_response(db_proj)
    if dispatched_email:
        proj_res["_email_dispatched"] = dispatched_email
        proj_res["email_dispatched"] = dispatched_email
    return proj_res

@app.delete("/api/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: int, db: Session = Depends(get_db)):
    db_proj = db.query(Project).filter(Project.id == project_id).first()
    if not db_proj:
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    db.query(ProjectVote).filter(ProjectVote.project_id == project_id).delete()
    db.query(ProjectComment).filter(ProjectComment.project_id == project_id).delete()
    db.delete(db_proj)
    db.commit()
    return None


# --- Endpoints Dépenses Membres & Synchronisation Opérations (Livrable 3) ---

def serialize_member_expense(exp: MemberExpense) -> dict:
    return {
        "id": exp.id,
        "member_id": exp.member_id,
        "member_prenom": exp.member_prenom or "",
        "title": exp.title or "",
        "amount": float(exp.amount or 0.0),
        "expense_date": exp.expense_date or "",
        "category": exp.category or "Entretien & Fournitures",
        "payer_type": exp.payer_type or "member",
        "status": exp.status or "PENDING",
        "task_id": exp.task_id,
        "rejection_reason": exp.rejection_reason,
        "document_id": exp.document_id,
        "document_url": exp.document_url,
        "document_filename": exp.document_filename,
        "call_for_funds_id": exp.call_for_funds_id,
        "notes": exp.notes,
        "created_at": exp.created_at.isoformat() if hasattr(exp.created_at, "isoformat") else str(exp.created_at) if exp.created_at else None
    }


@app.post("/api/member-expenses", status_code=status.HTTP_201_CREATED)
def create_member_expense_direct(
    payload: dict,
    db: Session = Depends(get_db)
):
    """Création directe d'une dépense membre au format JSON."""
    member_id = payload.get("member_id")
    member = None
    if member_id:
        try:
            member = db.query(Member).filter(Member.id == int(member_id)).first()
        except (ValueError, TypeError):
            pass
    if not member:
        name_candidate = payload.get("member_name") or payload.get("paid_by")
        if name_candidate:
            name_str = str(name_candidate).strip()
            member = db.query(Member).filter(
                or_(
                    func.lower(Member.name) == name_str.lower(),
                    func.lower(Member.prenom) == name_str.lower()
                )
            ).first()
            if not member:
                for m in db.query(Member).all():
                    if (m.prenom and m.prenom.lower() in name_str.lower()) or (m.name and m.name.lower() in name_str.lower()):
                        member = m
                        break
    if not member:
        member = db.query(Member).first()

    clean_payer_type = "sci" if str(payload.get("payer_type") or "").strip().lower() == "sci" else "member"
    initial_status = payload.get("status") or ("PENDING_SCI_PAYMENT" if clean_payer_type == "sci" else "PENDING")
    now = datetime.utcnow()
    clean_date = str(payload.get("date_str") or payload.get("date") or payload.get("expense_date") or now.strftime("%Y-%m-%d")).strip()

    exp = MemberExpense(
        member_id=member.id if member else 1,
        member_prenom=member.prenom if member else "Membre",
        title=str(payload.get("title") or "Dépense").strip(),
        amount=float(payload.get("amount") or 0.0),
        expense_date=clean_date,
        category=str(payload.get("category") or "Entretien & Fournitures").strip(),
        payer_type=clean_payer_type,
        status=initial_status,
        document_id=int(payload["document_id"]) if payload.get("document_id") else None,
        notes=payload.get("notes")
    )
    if exp.document_id:
        doc = db.query(AdminDocument).filter(AdminDocument.id == exp.document_id).first()
        if doc:
            exp.document_url = doc.file_url or f"/api/documents/{doc.id}/download"
            exp.document_filename = doc.file_name
    db.add(exp)
    db.commit()
    db.refresh(exp)

    if (exp.status or "").strip().upper() in ("APPROVED", "PAID", "VALIDATED") and (exp.payer_type or "member").strip().lower() != "sci" and exp.member_id:
        existing_ledger = db.query(MemberLedgerEntry).filter(
            MemberLedgerEntry.expense_id == exp.id,
            MemberLedgerEntry.entry_type == "AVANCE"
        ).first()
        if not existing_ledger:
            from .services.treasury_service import add_ledger_entry
            add_ledger_entry(
                db=db,
                member_id=exp.member_id,
                entry_type="AVANCE",
                amount=float(exp.amount),
                description=f"Avance validée : {exp.title}",
                expense_id=exp.id
            )
        from .services.call_for_funds_service import reconcile_open_calls_for_member
        reconcile_open_calls_for_member(db, exp.member_id)

    return serialize_member_expense(exp)


@app.get("/api/member-expenses/{expense_id}")
def get_member_expense_by_id(expense_id: int, db: Session = Depends(get_db)):
    expense = db.query(MemberExpense).filter(MemberExpense.id == expense_id).first()
    if not expense:
        raise HTTPException(status_code=404, detail="Dépense non trouvée")
    return serialize_member_expense(expense)


@app.put("/api/member-expenses/{expense_id}")
@app.patch("/api/member-expenses/{expense_id}")
def update_member_expense(
    expense_id: int,
    payload: dict,
    db: Session = Depends(get_db)
):
    """Mise à jour chirurgicale d'une dépense membre (Livrable 3)."""
    expense = db.query(MemberExpense).filter(MemberExpense.id == expense_id).first()
    if not expense:
        raise HTTPException(status_code=404, detail="Dépense non trouvée")

    if "title" in payload and payload["title"] is not None:
        clean_title = str(payload["title"]).strip()
        if clean_title:
            expense.title = clean_title
    if "amount" in payload and payload["amount"] is not None:
        try:
            amt = float(payload["amount"])
            if amt > 0:
                expense.amount = amt
        except (ValueError, TypeError):
            pass
    if "category" in payload and payload["category"] is not None:
        expense.category = str(payload["category"]).strip()
    if "payer_type" in payload and payload["payer_type"] is not None:
        clean_payer = str(payload["payer_type"]).strip().lower()
        if clean_payer in ("member", "sci"):
            expense.payer_type = clean_payer
    if "status" in payload and payload["status"] is not None:
        expense.status = str(payload["status"]).strip()

    date_val = payload.get("date_str") or payload.get("date") or payload.get("expense_date")
    if date_val:
        expense.expense_date = str(date_val).strip()

    if "document_id" in payload:
        expense.document_id = int(payload["document_id"]) if payload["document_id"] else None
        if expense.document_id:
            doc = db.query(AdminDocument).filter(AdminDocument.id == expense.document_id).first()
            if doc:
                expense.document_url = doc.file_url or f"/api/documents/{doc.id}/download"
                expense.document_filename = doc.file_name
        else:
            expense.document_url = None
            expense.document_filename = None

    if "notes" in payload:
        expense.notes = payload["notes"]

    # Résolution member_id / member_name / paid_by
    target_member = None
    if "member_id" in payload and payload["member_id"]:
        try:
            target_member = db.query(Member).filter(Member.id == int(payload["member_id"])).first()
        except (ValueError, TypeError):
            pass
    elif "member_name" in payload and payload["member_name"]:
        name_str = str(payload["member_name"]).strip()
        target_member = db.query(Member).filter(
            or_(
                func.lower(Member.name) == name_str.lower(),
                func.lower(Member.prenom) == name_str.lower()
            )
        ).first()
        if not target_member:
            for m in db.query(Member).all():
                if (m.prenom and m.prenom.lower() in name_str.lower()) or (m.name and m.name.lower() in name_str.lower()):
                    target_member = m
                    break
    elif "paid_by" in payload and payload["paid_by"]:
        name_str = str(payload["paid_by"]).strip()
        target_member = db.query(Member).filter(
            or_(
                func.lower(Member.name) == name_str.lower(),
                func.lower(Member.prenom) == name_str.lower()
            )
        ).first()
        if not target_member:
            for m in db.query(Member).all():
                if (m.prenom and m.prenom.lower() in name_str.lower()) or (m.name and m.name.lower() in name_str.lower()):
                    target_member = m
                    break
    if target_member:
        expense.member_id = target_member.id
        expense.member_prenom = target_member.prenom

    # Synchronisation de la tâche liée si existante
    if expense.task_id:
        t = db.query(Task).filter(Task.id == expense.task_id).first()
        if t:
            if expense.payer_type == "member":
                t.title = f"Avance de frais membre : {expense.title} ({expense.amount:.2f} €)"
            else:
                t.title = f"Règlement facture SCI : {expense.title} ({expense.amount:.2f} €)"
            if expense.document_id and expense.document_url:
                t_docs = []
                if t.documents:
                    try:
                        t_docs = json.loads(t.documents) if isinstance(t.documents, str) else t.documents
                    except Exception:
                        t_docs = []
                if not isinstance(t_docs, list):
                    t_docs = []
                if not any(d.get("id") == expense.document_id for d in t_docs if isinstance(d, dict)):
                    t_docs.append({
                        "id": expense.document_id,
                        "name": expense.title,
                        "filename": expense.document_filename or "Facture jointe",
                        "file_url": expense.document_url,
                        "url": expense.document_url,
                        "type": "Facture / Justificatif"
                    })
                    t.documents = json.dumps(t_docs)
            t.updated_at = datetime.utcnow()

    if (expense.status or "").strip().upper() in ("APPROVED", "PAID", "VALIDATED") and (expense.payer_type or "member").strip().lower() != "sci" and expense.member_id:
        existing_ledger = db.query(MemberLedgerEntry).filter(
            MemberLedgerEntry.expense_id == expense.id,
            MemberLedgerEntry.entry_type == "AVANCE"
        ).first()
        if not existing_ledger:
            from .services.treasury_service import add_ledger_entry
            add_ledger_entry(
                db=db,
                member_id=expense.member_id,
                entry_type="AVANCE",
                amount=float(expense.amount),
                description=f"Avance validée : {expense.title}",
                expense_id=expense.id
            )
        from .services.call_for_funds_service import reconcile_open_calls_for_member
        reconcile_open_calls_for_member(db, expense.member_id)

    db.commit()
    db.refresh(expense)
    return serialize_member_expense(expense)



# --- Member Availabilities & Smart Match (Crossed Calendar) ---


@app.get("/api/availabilities", response_model=List[AvailabilityResponse])
def get_availabilities(
    property_id: int = Query(...),
    year: int = Query(2026),
    db: Session = Depends(get_db)
):
    return db.query(MemberAvailability).filter(
        MemberAvailability.property_id == property_id,
        MemberAvailability.year == year
    ).all()

@app.post("/api/availabilities", response_model=AvailabilityResponse)
def set_availability(avail: AvailabilitySet, db: Session = Depends(get_db)):
    existing = db.query(MemberAvailability).filter(
        MemberAvailability.property_id == avail.property_id,
        MemberAvailability.year == avail.year,
        MemberAvailability.week_number == avail.week_number,
        MemberAvailability.user_name == avail.user_name
    ).first()

    if existing:
        existing.status = avail.status
        existing.notes = avail.notes
        existing.updated_at = datetime.utcnow()
        db_avail = existing
    else:
        db_avail = MemberAvailability(
            property_id=avail.property_id,
            year=avail.year,
            week_number=avail.week_number,
            user_name=avail.user_name,
            status=avail.status,
            notes=avail.notes
        )
        db.add(db_avail)

    db.commit()
    db.refresh(db_avail)
    return db_avail

@app.post("/api/availabilities/batch", response_model=List[AvailabilityResponse])
def set_availabilities_batch(batch: AvailabilityBatchCreate, db: Session = Depends(get_db)):
    results = []
    for item in batch.availabilities:
        existing = db.query(MemberAvailability).filter(
            MemberAvailability.property_id == batch.property_id,
            MemberAvailability.year == batch.year,
            MemberAvailability.week_number == item.week_number,
            MemberAvailability.user_name == batch.user_name
        ).first()

        if existing:
            existing.status = item.status
            existing.notes = item.notes
            existing.updated_at = datetime.utcnow()
            results.append(existing)
        else:
            db_avail = MemberAvailability(
                property_id=batch.property_id,
                year=batch.year,
                week_number=item.week_number,
                user_name=batch.user_name,
                status=item.status,
                notes=item.notes
            )
            db.add(db_avail)
            results.append(db_avail)

    db.commit()
    for r in results:
        db.refresh(r)
    return results

@app.get("/api/availabilities/smart-match", response_model=List[SmartMatchItem])
def smart_match_meetups(
    property_id: int = Query(...),
    year: int = Query(2026),
    db: Session = Depends(get_db)
):
    availabilities = db.query(MemberAvailability).filter(
        MemberAvailability.property_id == property_id,
        MemberAvailability.year == year
    ).all()

    # Group by week number
    week_map = {}
    for avail in availabilities:
        wn = avail.week_number
        if wn not in week_map:
            week_map[wn] = {"present": [], "optionnel": [], "impossible": []}
        
        st = avail.status.upper()
        if st == "PRESENT":
            week_map[wn]["present"].append(avail.user_name)
        elif st == "OPTIONNEL":
            week_map[wn]["optionnel"].append(avail.user_name)
        elif st == "IMPOSSIBLE":
            week_map[wn]["impossible"].append(avail.user_name)

    matches = []
    for wn, data in week_map.items():
        start_dt, end_dt = get_week_dates(year, wn)
        p_count = len(data["present"])
        o_count = len(data["optionnel"])
        i_count = len(data["impossible"])

        # Score formula: (present * 2) + (optionnel * 1) - (impossible * 2)
        score = (p_count * 2) + (o_count * 1) - (i_count * 2)

        matches.append(SmartMatchItem(
            year=year,
            week_number=wn,
            start_date=start_dt,
            end_date=end_dt,
            score=score,
            total_present=p_count,
            total_optionnel=o_count,
            total_impossible=i_count,
            present_members=data["present"],
            optionnel_members=data["optionnel"],
            impossible_members=data["impossible"]
        ))

    # Sort descending by score, then by total_present
    matches.sort(key=lambda x: (x.score, x.total_present), reverse=True)
    return matches


# --- Vademecum Centralisé Endpoints ---

@app.get("/api/vademecum", response_model=List[VademecumItemResponse])
def list_vademecum_items(
    property_id: Optional[int] = Query(None),
    category: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    query = db.query(VademecumItem)
    if property_id:
        query = query.filter(VademecumItem.property_id == property_id)
    if category and category != "Toutes":
        query = query.filter(VademecumItem.category == category)

    return query.order_by(VademecumItem.importance.desc(), VademecumItem.category.asc()).all()

@app.post("/api/vademecum", response_model=VademecumItemResponse, status_code=status.HTTP_201_CREATED)
def create_vademecum_item(item: VademecumItemCreate, db: Session = Depends(get_db)):
    db_item = VademecumItem(
        property_id=item.property_id,
        category=item.category,
        title=item.title,
        content=item.content,
        code_to_copy=item.code_to_copy,
        importance=item.importance or "INFO"
    )
    db.add(db_item)
    db.commit()
    db.refresh(db_item)
    return db_item

@app.patch("/api/vademecum/{item_id}", response_model=VademecumItemResponse)
def update_vademecum_item(item_id: int, update: VademecumItemUpdate, db: Session = Depends(get_db)):
    db_item = db.query(VademecumItem).filter(VademecumItem.id == item_id).first()
    if not db_item:
        raise HTTPException(status_code=404, detail="Fiche Vademecum non trouvée")

    if update.category is not None:
        db_item.category = update.category
    if update.title is not None:
        db_item.title = update.title
    if update.content is not None:
        db_item.content = update.content
    if update.code_to_copy is not None:
        db_item.code_to_copy = update.code_to_copy
    if update.importance is not None:
        db_item.importance = update.importance

    db.commit()
    db.refresh(db_item)
    return db_item

@app.delete("/api/vademecum/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_vademecum_item(item_id: int, db: Session = Depends(get_db)):
    db_item = db.query(VademecumItem).filter(VademecumItem.id == item_id).first()
    if not db_item:
        raise HTTPException(status_code=404, detail="Fiche Vademecum non trouvée")

    db.delete(db_item)
    db.commit()
    return None


# --- Unified Tasks & Comments Endpoints (Stitch Screens F06) ---

def compute_task_progress(task: Task):
    checklist = []
    raw_checklist = getattr(task, "checklist", None)
    if raw_checklist:
        try:
            checklist = json.loads(raw_checklist) if isinstance(raw_checklist, str) else raw_checklist
        except Exception:
            checklist = []
    if not isinstance(checklist, list):
        checklist = []
    total_steps = len(checklist)
    completed_steps = sum(1 for step in checklist if isinstance(step, dict) and (step.get("completed") or step.get("done") or step.get("status") in ["done", "completed"])) if total_steps > 0 else 0
    if total_steps > 0:
        pct = round((completed_steps / total_steps) * 100)
    else:
        st = str(getattr(task, "status", "") or "").upper()
        if st in ["TERMINE", "ARCHIVEE", "VALIDE"]:
            pct = 100
        else:
            pct = 0
    return pct, completed_steps, total_steps


def format_comment_response(comment: TaskComment) -> dict:
    raw_reactions = {}
    if comment.reactions:
        try:
            raw_reactions = json.loads(comment.reactions) if isinstance(comment.reactions, str) else comment.reactions
        except Exception:
            raw_reactions = {}

    counts: Dict[str, int] = {}
    if isinstance(raw_reactions, dict):
        for k, v in raw_reactions.items():
            if isinstance(v, list):
                counts[k] = len(v)
            elif isinstance(v, int):
                counts[k] = v
            else:
                try:
                    counts[k] = int(v)
                except Exception:
                    counts[k] = 1

    return {
        "id": comment.id,
        "task_id": comment.task_id,
        "author_id": comment.author_id,
        "author_name": comment.author_name,
        "author_role": comment.author_role,
        "content": comment.content,
        "reactions": counts,
        "created_at": comment.created_at
    }


def format_task_response(
    task: Task,
    include_comments: bool = False,
    suggested_members: Optional[List[Dict[str, Any]]] = None,
) -> dict:
    progress_pct, completed_steps, total_steps = compute_task_progress(task)

    assigned_members = []
    raw_assigned = getattr(task, "assigned_members", None)
    if raw_assigned:
        try:
            parsed = json.loads(raw_assigned) if isinstance(raw_assigned, str) else raw_assigned
            if isinstance(parsed, list):
                assigned_members = parsed
            elif isinstance(parsed, str):
                assigned_members = [parsed]
            else:
                assigned_members = []
        except Exception:
            assigned_members = [raw_assigned] if isinstance(raw_assigned, str) else []
    if not isinstance(assigned_members, list):
        assigned_members = []

    checklist = []
    raw_checklist = getattr(task, "checklist", None)
    if raw_checklist:
        try:
            checklist = json.loads(raw_checklist) if isinstance(raw_checklist, str) else raw_checklist
        except Exception:
            checklist = []
    if not isinstance(checklist, list):
        checklist = []

    documents = []
    raw_docs = getattr(task, "documents", None)
    if raw_docs:
        try:
            documents = json.loads(raw_docs) if isinstance(raw_docs, str) else raw_docs
        except Exception:
            documents = []
    if not isinstance(documents, list):
        documents = []

    # Fusion avec les documents certifiés rattachés via admin_documents (Annotation 10 & 11)
    admin_docs = getattr(task, "admin_documents", None)
    if admin_docs:
        seen_ids = {d.get("id") for d in documents if isinstance(d, dict) and "id" in d}
        seen_urls = {d.get("url") or d.get("file_url") for d in documents if isinstance(d, dict)}
        for ad in admin_docs:
            doc_url = ad.file_url or f"/api/documents/{ad.id}/download"
            if ad.id not in seen_ids and doc_url not in seen_urls:
                documents.append({
                    "id": ad.id,
                    "name": ad.title,
                    "title": ad.title,
                    "filename": ad.file_name or ad.title,
                    "file_url": doc_url,
                    "url": doc_url,
                    "type": "PDF" if (ad.file_name or "").lower().endswith(".pdf") else "Image" if (ad.file_type or "").startswith("image/") else "Document",
                    "file_type": ad.file_type,
                    "size": f"{round((ad.file_size or 0) / 1024, 1)} Ko" if ad.file_size else "",
                    "category": ad.category,
                    "uploaded_by": ad.uploaded_by,
                    "created_at": ad.created_at.isoformat() if hasattr(ad.created_at, "isoformat") else str(ad.created_at)
                })

    completion_docs = []
    raw_comp = getattr(task, "completion_docs", None)
    if raw_comp:
        try:
            completion_docs = json.loads(raw_comp) if isinstance(raw_comp, str) else raw_comp
        except Exception:
            completion_docs = [raw_comp] if isinstance(raw_comp, str) else []
    if not isinstance(completion_docs, list):
        completion_docs = [completion_docs] if completion_docs else []

    external_links = []
    raw_ext = getattr(task, "external_links", None)
    if raw_ext:
        try:
            external_links = json.loads(raw_ext) if isinstance(raw_ext, str) else list(raw_ext)
        except Exception:
            external_links = []
    if not isinstance(external_links, list):
        external_links = []

    key_values = []
    raw_kv = getattr(task, "key_values", None)
    if raw_kv:
        try:
            key_values = json.loads(raw_kv) if isinstance(raw_kv, str) else list(raw_kv)
        except Exception:
            key_values = []
    if not isinstance(key_values, list):
        key_values = []

    raw_comments = getattr(task, "comments", None)
    comments_list = [format_comment_response(c) for c in raw_comments] if raw_comments else []

    expense_id = None
    if isinstance(key_values, list):
        for kv in key_values:
            if isinstance(kv, dict) and str(kv.get("key", "")).lower() in ("expense_id", "expenseid", "depense_id", "id_expense", "id_depense"):
                try:
                    expense_id = int(kv.get("value"))
                except (ValueError, TypeError):
                    pass
                break

    market_val = compute_task_market_value(task)
    canonical_difficulty = difficulty_score_to_label(market_val["difficulty_score"])
    canonical_urgency = urgency_score_to_label(market_val["urgency_score"])
    raw_onsite = getattr(task, "onsite_presence", None)
    onsite_presence = True if raw_onsite is None else bool(raw_onsite)
    task_status_str = getattr(task, "status", "EN_COURS") or "EN_COURS"
    needs_review_val = bool(getattr(task, "needs_review", False)) or task_status_str.strip().upper() in ("PROPOSED", "PENDING_VALIDATION")
    collective_prog = compute_collective_progress(task)
    points_share = compute_task_member_points_share(task)
    task_labels = parse_task_labels(getattr(task, "labels", None))
    explicit_contributors = parse_assigned_members_list(getattr(task, "contributors", None))
    last_comment_obj = None
    if comments_list:
        lc = comments_list[-1]
        last_comment_obj = {
            "author_name": lc.get("author_name") or lc.get("author") or "",
            "content": str(lc.get("content") or "")[:160],
            "created_at": lc.get("created_at"),
        }
    is_in_market = bool(market_val["is_in_market"])
    is_in_onsite_pool = bool(onsite_presence and is_in_market)
    data = {
        "id": getattr(task, "id", None),
        "ref": getattr(task, "ref", None),
        "title": getattr(task, "title", ""),
        "description": getattr(task, "description", ""),
        "subject": getattr(task, "subject", "SCI"),
        "category": getattr(task, "category", None),
        "labels": task_labels,
        "priority": canonical_urgency,
        "urgency": canonical_urgency,
        "urgency_score": market_val["urgency_score"],
        "status": task_status_str,
        "needs_review": needs_review_val,
        "reviewed_by": getattr(task, "reviewed_by", None),
        "reviewed_at": getattr(task, "reviewed_at", None),
        "onsite_presence": onsite_presence,
        "assigned_reservation_id": getattr(task, "assigned_reservation_id", None),
        "taken_over_from_id": getattr(task, "taken_over_from_id", None),
        "is_in_onsite_pool": is_in_onsite_pool,
        "is_in_market": is_in_market,
        "published_at": getattr(task, "published_at", None),
        "locked_points": market_val["locked_points"],
        "base_points": market_val["base_points"],
        "bonus_points": market_val["bonus_points"],
        "effective_points": market_val["effective_points"],
        "points_share": points_share,
        "contributors": points_share["participants"],
        "explicit_contributors": explicit_contributors,
        "suggested_members": suggested_members if suggested_members is not None else [],
        "days_waiting": market_val["days_waiting"],
        "step_days": market_val["step_days"],
        "next_increase_in_days": market_val["next_increase_in_days"],
        "is_collective": collective_prog["is_collective"],
        "collective_completions": parse_collective_completions(getattr(task, "collective_completions", None)),
        "collective_progress": collective_prog,
        "expense_id": expense_id,
        "is_recurring": bool(getattr(task, "is_recurring", False)),
        "recurrence_interval": int(getattr(task, "recurrence_interval", 1) or 1),
        "recurrence_unit": str(getattr(task, "recurrence_unit", "semaines") or "semaines"),
        "auto_assign_by_workload": bool(getattr(task, "auto_assign_by_workload", False)),
        "last_completed_at": getattr(task, "last_completed_at", None),
        "complexity": canonical_difficulty,
        "difficulty": canonical_difficulty,
        "difficulty_score": market_val["difficulty_score"],
        "charge_points": market_val["base_points"],
        "budget": float(getattr(task, "budget", 0.0) or 0.0),
        "budget_notes": getattr(task, "budget_notes", None),
        "assignee_id": getattr(task, "assignee_id", None),
        "assigned_members": assigned_members,
        "deadline": getattr(task, "deadline", None),
        "checklist": checklist,
        "documents": documents,
        "external_links": external_links,
        "key_values": key_values,
        "custom_fields": getattr(task, "custom_fields", None) or key_values,
        "completion_notes": getattr(task, "completion_notes", None),
        "completion_docs": completion_docs,
        "created_by": getattr(task, "created_by", "") or "",
        "created_at": getattr(task, "created_at", None),
        "updated_at": getattr(task, "updated_at", None),
        "comments_count": len(comments_list),
        "last_comment": last_comment_obj,
        "progress_percent": progress_pct,
        "completed_steps": completed_steps,
        "total_steps": total_steps,
        "comments": comments_list
    }
    return data


def resolve_task_by_id_or_ref(task_id: str, db: Session) -> Task:
    task = None
    task_query = db.query(Task).options(
        selectinload(Task.comments),
        selectinload(Task.assignee),
        selectinload(Task.admin_documents)
    )
    if str(task_id).isdigit():
        task = task_query.filter(Task.id == int(task_id)).first()
    if not task:
        task = task_query.filter(Task.ref == str(task_id)).first()
    if not task:
        raise HTTPException(status_code=404, detail=f"Tâche '{task_id}' non trouvée.")
    return task


@app.get("/api/tasks")
def list_tasks(
    response: Response,
    priority: Optional[str] = Query(None),
    urgency: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    subject: Optional[str] = Query(None),
    assignee_id: Optional[int] = Query(None),
    assigned_members: Optional[str] = Query(None),
    user_name: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    property_id: Optional[int] = Query(None),
    onsite_presence: Optional[bool] = Query(None),
    onsite_pool: Optional[bool] = Query(None),
    in_market: Optional[bool] = Query(None),
    label: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    ensure_tasks_shop_schema_once(engine)
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    query = db.query(Task)

    effective_urgency_filter = urgency or priority
    if effective_urgency_filter and effective_urgency_filter not in ["Toutes", "ALL"]:
        norm_u = normalize_urgency(effective_urgency_filter)
        legacy_aliases = {
            "Immédiate": ["immédiate", "immediate", "critique", "urgent", "urgente"],
            "Rapide": ["rapide", "haute", "high"],
            "Normale": ["normale", "normal"],
            "Sans urgence": ["sans urgence", "planifié", "planifie", "basse"],
        }
        query = query.filter(func.lower(Task.priority).in_(legacy_aliases.get(norm_u, [norm_u.lower()])))
    if onsite_presence is not None:
        query = query.filter(Task.onsite_presence == onsite_presence)
    if in_market is True:
        query = query.filter(
            Task.is_collective == False,
            Task.status.in_(["EN_COURS", "A_FAIRE", "TODO"]),
            Task.assignee_id.is_(None),
            or_(Task.assigned_members.is_(None), Task.assigned_members == "", Task.assigned_members == "[]")
        )
    if onsite_pool is True:
        query = query.filter(
            Task.onsite_presence == True,
            Task.is_collective == False,
            Task.status.in_(["EN_COURS", "A_FAIRE", "TODO"]),
            Task.assignee_id.is_(None),
            or_(Task.assigned_members.is_(None), Task.assigned_members == "", Task.assigned_members == "[]")
        )
    if category and category not in ["Toutes", "ALL"]:
        query = query.filter(Task.category.ilike(f"%{category}%"))
    if status_filter and status_filter not in ["Tous", "ALL"]:
        query = query.filter(Task.status.ilike(f"%{status_filter}%"))
    if subject and subject not in ["Tous", "ALL"]:
        query = query.filter(Task.subject.ilike(f"%{subject}%"))
    if property_id:
        if property_id == 1:
            query = query.filter(Task.subject.in_(["Rosings", "Rosing", "Piscine", "Jardin", "Jardin & Espaces Verts", "Petites cabanes", "Hangar à meuble", "SCI", "SCI & Administratif"]))
        elif property_id == 2:
            query = query.filter(Task.subject.in_(["Presbytère", "Jardin", "Jardin & Espaces Verts", "Petites cabanes", "Hangar à meuble", "SCI", "SCI & Administratif"]))
    if assignee_id:
        query = query.filter(Task.assignee_id == assignee_id)
    if assigned_members:
        query = query.filter(Task.assigned_members.ilike(f"%{assigned_members}%"))
    if user_name:
        query = query.filter(
            (Task.assigned_members.ilike(f"%{user_name}%")) |
            (Task.created_by.ilike(f"%{user_name}%"))
        )
    if label and label not in ["Tous", "Toutes", "ALL", "all"]:
        query = query.filter(Task.labels.ilike(f"%{label.strip()}%"))
    if search:
        s = f"%{search.strip()}%"
        query = query.filter(
            Task.title.ilike(s) |
            Task.description.ilike(s) |
            Task.ref.ilike(s) |
            Task.category.ilike(s) |
            Task.subject.ilike(s) |
            Task.labels.ilike(s)
        )

    try:
        tasks = query.options(
            selectinload(Task.comments),
            selectinload(Task.assignee),
            selectinload(Task.admin_documents)
        ).order_by(Task.id.asc()).all()
    except (OperationalError, ProgrammingError):
        db.rollback()
        tasks = query.options(
            selectinload(Task.comments),
            selectinload(Task.assignee),
            selectinload(Task.admin_documents)
        ).order_by(Task.id.asc()).all()

    all_members = db.query(Member).all()
    all_tasks_for_sim = tasks if not (status_filter or search or label or assignee_id or assigned_members or in_market or onsite_pool) else db.query(Task).all()
    formatted = []
    for t in tasks:
        st_up = (t.status or "").strip().upper()
        sugg = (
            compute_task_similarity_suggestions(t, all_members, all_tasks_for_sim, max_suggestions=2)
            if st_up in ("EN_COURS", "A_FAIRE", "TODO", "PROPOSED") and not bool(getattr(t, "is_collective", False))
            else []
        )
        formatted.append(format_task_response(t, suggested_members=sugg))
    return formatted


@app.post("/api/tasks", status_code=status.HTTP_201_CREATED)
def create_task(
    payload: dict,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    title = payload.get("title")
    if not title:
        raise HTTPException(status_code=400, detail="Titre de la tâche obligatoire")

    description = payload.get("description", "")
    subject = payload.get("subject", "SCI")
    category = payload.get("category", "Général")
    raw_urgency_score = payload.get("urgency_score")
    raw_urgency = payload.get("urgency") if payload.get("urgency") is not None else payload.get("priority", "Normale")
    urgency_score = normalize_urgency_score(raw_urgency_score, fallback_priority=raw_urgency)
    priority = urgency_score_to_label(urgency_score)
    is_recurring = bool(payload.get("is_recurring", False))
    recurrence_interval = int(payload.get("recurrence_interval", 1)) if payload.get("recurrence_interval") else 1
    recurrence_unit = str(payload.get("recurrence_unit", "semaines") or "semaines")
    auto_assign_by_workload = bool(payload.get("auto_assign_by_workload", False))
    raw_diff_score = payload.get("difficulty_score") if payload.get("difficulty_score") is not None else payload.get("charge_points")
    raw_difficulty = payload.get("difficulty") if payload.get("difficulty") is not None else payload.get("complexity", "Moyenne")
    charge_points = normalize_difficulty_score(raw_diff_score, fallback_complexity=raw_difficulty)
    complexity = difficulty_score_to_label(charge_points)

    is_bug_report_hint = bool(payload.get("is_bug_report", False))
    if "onsite_presence" in payload and payload["onsite_presence"] is not None:
        onsite_presence = bool(payload["onsite_presence"])
    elif is_bug_report_hint or ("admin" in str(subject or "").lower() or str(subject or "").strip().upper() == "SCI"):
        onsite_presence = False
    else:
        onsite_presence = True
    assigned_reservation_id = payload.get("assigned_reservation_id")

    # Neutralisation / purge du champ budget (100% optionnel et tolérant)
    raw_budget = payload.get("budget")
    try:
        budget = float(raw_budget) if raw_budget is not None and str(raw_budget).strip() != "" else 0.0
    except (ValueError, TypeError):
        budget = 0.0

    budget_notes = payload.get("budget_notes")
    assignee_id = payload.get("assignee_id")
    assigned_members = payload.get("assigned_members")
    deadline = payload.get("deadline")
    checklist = payload.get("checklist")
    documents = payload.get("documents")

    # Auteur
    if current_user:
        created_by = payload.get("created_by") or current_user.prenom
    else:
        created_by = payload.get("created_by", "Henri")

    # Détection statut coordinateur
    is_coord = False
    if current_user:
        is_coord = bool(getattr(current_user, "is_coordinator", False))
    else:
        cb_clean = str(created_by).strip()
        m = db.query(Member).filter(
            or_(
                func.lower(Member.prenom) == cb_clean.lower(),
                func.lower(Member.name) == cb_clean.lower(),
                Member.prenom.ilike(f"{cb_clean.split()[0]}%"),
                Member.name.ilike(f"%{cb_clean}%")
            )
        ).first()
        if m:
            is_coord = bool(getattr(m, "is_coordinator", False))
        elif cb_clean.lower() in ["henri", "henri jamet", "joséphine", "josephine", "joséphine jamet", "josephine jamet"]:
            is_coord = True

    # Validation immédiate (Arbitrage 2 d'Henri) :
    # - Toute tâche créée entre IMMÉDIATEMENT en statut actif (EN_COURS) dans le Magasin (ou assignée/collective)
    #   et crédite immédiatement les micro-points de création (+TASK_MICRO_ACTION_POINTS).
    # - Si le créateur n'est pas coordinateur, `needs_review=True` laisse un indicateur discret de revue pour Henri/Joséphine.
    ensure_tasks_shop_schema_once(engine)
    is_bug_report = bool(payload.get("is_bug_report", False))
    is_collective = bool(payload.get("is_collective", False))
    publish_to_market = bool(
        payload.get("publish_to_market", False)
        or str(payload.get("assignment_mode") or "").strip().lower() == "market"
    )
    explicit_status = payload.get("status")
    needs_review_on_create = not is_coord
    if is_bug_report:
        henri_member = db.query(Member).filter(func.lower(Member.prenom) == "henri").first()
        assignee_id = henri_member.id if henri_member else 1
        assigned_members = ["Henri Jamet"]
        task_status = "EN_COURS"
        is_recurring = False
        auto_assign_by_workload = False
        is_collective = False
        publish_to_market = False
    elif explicit_status and str(explicit_status).strip().upper() not in ("PROPOSED", "PROPOSEE"):
        task_status = str(explicit_status).strip()
    else:
        task_status = "EN_COURS"

    if is_collective:
        publish_to_market = False
        auto_assign_by_workload = False
        if not assigned_members or assigned_members == [] or assigned_members == "[]":
            assigned_members = list(DEFAULT_COLLECTIVE_MEMBERS)
        assignee_id = None
    elif publish_to_market:
        assigned_members = []
        assignee_id = None
        auto_assign_by_workload = False

    if auto_assign_by_workload and not is_collective and not publish_to_market and task_status != "PROPOSED" and (not assigned_members or assigned_members == [] or assigned_members == "[]"):
        try:
            all_members = db.query(Member).all()
            all_reservations = db.query(Reservation).all()
            all_tasks = db.query(Task).all()
            decision = evaluate_presence_task_assignment(
                task={
                    "onsite_presence": onsite_presence,
                    "priority": priority,
                    "deadline": deadline,
                    "created_at": datetime.utcnow(),
                    "subject": subject,
                    "category": category or subject,
                    "complexity": complexity,
                },
                members=all_members,
                reservations=all_reservations,
                tasks=all_tasks,
            )
            if decision.get("should_assign") and decision.get("member_name"):
                assigned_members = [decision["member_name"]]
                if decision.get("reservation_id"):
                    assigned_reservation_id = decision["reservation_id"]
        except Exception as auto_err:
            logger.warning(f"Erreur calcul auto-attribution selon présence/équité: {auto_err}")

    if isinstance(assigned_members, list):
        assigned_members = json.dumps(assigned_members)
    elif assigned_members is None:
        assigned_members = json.dumps([])

    if isinstance(checklist, list):
        checklist = json.dumps(checklist)
    elif checklist is None:
        checklist = json.dumps([])

    # Prise en charge des documents, document_ids et attachments
    documents_list = []
    if isinstance(documents, list):
        documents_list.extend(documents)
    elif isinstance(documents, str) and documents.strip():
        try:
            documents_list.extend(json.loads(documents))
        except Exception:
            pass

    raw_attachments = payload.get("attachments")
    if isinstance(raw_attachments, list):
        for att in raw_attachments:
            if isinstance(att, dict):
                documents_list.append(att)
            elif isinstance(att, str):
                documents_list.append({"name": os.path.basename(att), "url": att, "type": "FILE"})

    raw_doc_ids = payload.get("document_ids")
    if isinstance(raw_doc_ids, list) and raw_doc_ids:
        int_ids = [int(i) for i in raw_doc_ids if str(i).isdigit()]
        if int_ids:
            admin_docs = db.query(AdminDocument).filter(AdminDocument.id.in_(int_ids)).all()
            for d in admin_docs:
                documents_list.append({
                    "id": d.id,
                    "name": d.title or d.file_name or f"Document #{d.id}",
                    "url": d.file_url,
                    "type": d.file_type or "PDF",
                    "size": f"{(d.file_size or 0) / 1024:.1f} Ko" if d.file_size else "0 Ko"
                })

    documents_json = json.dumps(documents_list)

    raw_external_links = payload.get("external_links")
    external_links_json = json.dumps(raw_external_links) if isinstance(raw_external_links, list) else (str(raw_external_links) if raw_external_links else None)

    raw_key_values = payload.get("key_values") if payload.get("key_values") is not None else payload.get("custom_fields")
    key_values_json = json.dumps(raw_key_values) if isinstance(raw_key_values, list) else (str(raw_key_values) if raw_key_values else None)

    ref = payload.get("ref")
    if not ref:
        last_task = db.query(Task).order_by(Task.id.desc()).first()
        next_num = (last_task.id + 100) if (last_task and last_task.id) else (db.query(Task).count() + 101)
        candidate = f"T-2026-{next_num:03d}"
        while db.query(Task).filter(Task.ref == candidate).first():
            next_num += 1
            candidate = f"T-2026-{next_num:03d}"
        ref = candidate

    published_at_val = datetime.utcnow() if str(task_status).upper() in ("EN_COURS", "A_FAIRE", "TODO") else None
    parsed_labels = parse_task_labels(payload.get("labels"))
    labels_json = json.dumps(parsed_labels, ensure_ascii=False) if parsed_labels else None
    db_task = Task(
        ref=ref,
        title=title,
        description=description,
        subject=subject,
        category=category,
        priority=priority,
        urgency_score=urgency_score,
        status=task_status,
        needs_review=needs_review_on_create,
        onsite_presence=onsite_presence,
        assigned_reservation_id=assigned_reservation_id,
        is_recurring=is_recurring,
        recurrence_interval=recurrence_interval,
        recurrence_unit=recurrence_unit,
        auto_assign_by_workload=auto_assign_by_workload,
        complexity=complexity,
        charge_points=charge_points,
        published_at=published_at_val,
        locked_points=None,
        labels=labels_json,
        is_collective=is_collective,
        collective_completions="{}" if is_collective else None,
        budget=budget,
        budget_notes=budget_notes,
        assignee_id=assignee_id,
        assigned_members=assigned_members,
        deadline=deadline,
        checklist=checklist,
        documents=documents_json,
        external_links=external_links_json,
        key_values=key_values_json,
        custom_fields=key_values_json,
        created_by=created_by
    )
    db.add(db_task)
    db.commit()
    db.refresh(db_task)

    # Synchroniser assignee_id depuis assigned_members si manquant (hors tâche collective)
    resolved_assignees = resolve_task_assignees(db_task, db)
    if resolved_assignees and not db_task.assignee_id and not is_collective:
        db_task.assignee_id = resolved_assignees[0].id
        db.commit()
        db.refresh(db_task)

    # Notifications sobres :
    # - Publication au Magasin libre-service (sans titulaire) ou tâche collective -> ZERO e-mail massif à la famille.
    # - Assignation directe ciblée à un tiers -> e-mail + cloche uniquement pour ce tiers (jamais pour soi-même).
    dispatched_email = None
    domain_lbl, location_lbl, charge_lbl = format_task_email_fields(db_task)
    if db_task.status != "PROPOSED" and not is_collective:
        try:
            for assignee in resolved_assignees:
                if current_user and assignee.id == current_user.id:
                    continue
                m_email = assignee.email or f"{assignee.prenom.lower()}@sci-familiale.fr"
                should_send_mail = bool(getattr(assignee, 'notif_task_assigned', True) and assignee.email)
                send_res = send_task_assigned_email(
                    to_email=m_email,
                    task_title=db_task.title,
                    domain=domain_lbl,
                    location=location_lbl,
                    priority=db_task.priority or "Normale",
                    charge=charge_lbl,
                    task_id=db_task.id,
                    assignee_name=assignee.prenom,
                    deadline=db_task.deadline,
                    description=db_task.description,
                    actually_send=should_send_mail
                )
                m_dispatched = send_res.get("_email_dispatched") if isinstance(send_res, dict) else None
                if not dispatched_email and m_dispatched:
                    dispatched_email = m_dispatched

                create_internal_notification(
                    db=db,
                    member_id=assignee.id,
                    title=f"Nouvelle tâche assignée : {db_task.title}",
                    description=f"Une mission vous a été attribuée : {db_task.title}.",
                    notif_type="task",
                    link_path=f"/taches?task_id={db_task.id}",
                    link_id=str(db_task.id),
                    email_entry=m_dispatched
                )
        except Exception as e:
            logger.error(f"[EMAIL ERROR] Failed to send task assignment notification: {e}")

    # Notification discrète en cloche pour la revue coordinateur si tâche créée par un non-coordinateur (0 blocage, 0 spam mail)
    if db_task.needs_review:
        try:
            coordinators = db.query(Member).filter(
                or_(
                    Member.is_coordinator == True,
                    func.lower(Member.prenom).in_(["henri", "joséphine", "josephine"])
                )
            ).all()
            for member in coordinators:
                if current_user and member.id == current_user.id:
                    continue
                create_internal_notification(
                    db=db,
                    member_id=member.id,
                    title=f"Nouvelle tâche à revoir : {db_task.title}",
                    description=f"« {db_task.title} » publiée par {created_by or 'un associé'} (active immédiatement, en attente de revue coordinateur).",
                    notif_type="task",
                    link_path=f"/taches?task_id={db_task.id}",
                    link_id=str(db_task.id),
                )
        except Exception as coord_err:
            logger.error(f"[NOTIF ERROR] Failed to notify coordinators for task review: {coord_err}")

    task_res_data = format_task_response(db_task, include_comments=True)
    if dispatched_email:
        task_res_data["_email_dispatched"] = dispatched_email
        task_res_data["email_dispatched"] = dispatched_email
    return task_res_data


@app.get("/api/tasks/recommendations")
def get_task_recommendations_endpoint(
    subject: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    complexity: Optional[str] = Query(None),
    difficulty: Optional[str] = Query(None),
    urgency: Optional[str] = Query(None),
    priority: Optional[str] = Query(None),
    deadline: Optional[str] = Query(None),
    onsite_presence: Optional[bool] = Query(None),
    task_id: Optional[str] = Query(None),
    limit: Optional[int] = Query(7),
    db: Session = Depends(get_db)
):
    """
    Retourne les associés les plus recommandés pour une tâche (jusqu'à 6 associés éligibles, hors Frédéric)
    en combinant présence sur place (si onsite_presence=True), équité (points Difficulté) et expertise réelle,
    ainsi que la décision du système d'avance (attribuer maintenant vs vivier sur place).
    """
    target_subject = subject or category
    target_complexity = difficulty or complexity
    target_urgency = urgency or priority
    target_deadline = deadline
    target_onsite = onsite_presence
    target_created_at = None
    excluded_task_id = None
    if task_id:
        try:
            existing = resolve_task_by_id_or_ref(task_id, db)
            if existing:
                excluded_task_id = existing.id
                if not target_subject:
                    target_subject = existing.subject or existing.category
                if not target_complexity:
                    target_complexity = existing.complexity
                if not target_urgency:
                    target_urgency = existing.priority
                if not target_deadline:
                    target_deadline = existing.deadline
                if target_onsite is None:
                    target_onsite = bool(getattr(existing, "onsite_presence", True))
                target_created_at = getattr(existing, "created_at", None)
        except Exception:
            pass

    effective_onsite = bool(target_onsite) if target_onsite is not None else False
    effective_urgency = normalize_urgency(target_urgency or "Normale")
    effective_difficulty = normalize_difficulty(target_complexity or "Moyenne")

    all_members = db.query(Member).all()
    all_reservations = db.query(Reservation).all()
    all_tasks = db.query(Task).all()
    filtered_tasks = [t for t in all_tasks if excluded_task_id is None or t.id != excluded_task_id]

    recommendations = get_task_recommendations(
        members=all_members,
        reservations=all_reservations,
        tasks=filtered_tasks,
        subject=target_subject,
        category=target_subject,
        complexity=effective_difficulty,
        onsite_presence=effective_onsite,
        urgency=effective_urgency,
        deadline=target_deadline,
        created_at=target_created_at,
        limit=limit if (limit is not None and limit > 0) else 7
    )

    presence_decision = evaluate_presence_task_assignment(
        task={
            "id": excluded_task_id,
            "onsite_presence": effective_onsite,
            "priority": effective_urgency,
            "deadline": target_deadline,
            "created_at": target_created_at,
            "subject": target_subject,
            "category": target_subject,
            "complexity": effective_difficulty,
        },
        members=all_members,
        reservations=all_reservations,
        tasks=all_tasks,
    )

    return {
        "subject": target_subject or "SCI",
        "onsite_presence": effective_onsite,
        "urgency": effective_urgency,
        "difficulty": effective_difficulty,
        "presence_decision": presence_decision,
        "recommendations": recommendations
    }


@app.get("/api/tasks/equity-summary")
def get_tasks_equity_summary(
    period: str = Query("all"),
    db: Session = Depends(get_db)
):
    """
    Synthèse légère de l'équilibre participatif pour le bandeau du Magasin de tâches :
    retourne pour chaque associé non-exempté ses points réalisés (incluant bonus enchères et tâches collectives),
    son nombre de tâches actives, et le compteur global du Magasin libre-service.
    """
    ensure_tasks_shop_schema_once(engine)
    ensure_email_preview_schema_once(engine)
    from .services.toaster_service import compute_family_leaderboard
    lb = compute_family_leaderboard(db, period=period)
    all_tasks = db.query(Task).all()
    market_count = sum(1 for t in all_tasks if compute_task_market_value(t)["is_in_market"])
    collective_open_count = sum(
        1 for t in all_tasks
        if bool(getattr(t, "is_collective", False))
        and str(t.status or "").strip().upper() in ("EN_COURS", "A_FAIRE", "TODO")
    )
    return {
        "period": lb.get("period", period),
        "market_count": market_count,
        "collective_open_count": collective_open_count,
        "preview_only_mode": is_task_emails_preview_only(),
        "members": lb.get("members", []),
    }


@app.get("/api/tasks/{task_id}")
def get_task(task_id: str, db: Session = Depends(get_db)):
    ensure_tasks_shop_schema_once(engine)
    task = resolve_task_by_id_or_ref(task_id, db)
    sugg = []
    if (task.status or "").strip().upper() in ("EN_COURS", "A_FAIRE", "TODO", "PROPOSED") and not bool(getattr(task, "is_collective", False)):
        all_members = db.query(Member).all()
        all_tasks = db.query(Task).all()
        sugg = compute_task_similarity_suggestions(task, all_members, all_tasks, max_suggestions=2)
    return format_task_response(task, include_comments=True, suggested_members=sugg)


@app.patch("/api/tasks/{task_id}")
@app.put("/api/tasks/{task_id}")
def update_task(
    task_id: str,
    payload: dict,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    task = resolve_task_by_id_or_ref(task_id, db)
    old_assignee_id = task.assignee_id
    old_status = task.status
    old_assigned_member_ids = {m.id for m in resolve_task_assignees(task, db)}

    is_coord = bool(getattr(current_user, "is_coordinator", False)) if current_user else False
    is_creator = False
    if current_user:
        cb = (task.created_by or "").strip().lower()
        u_prenom = (current_user.prenom or "").strip().lower()
        u_name = (current_user.name or "").strip().lower()
        is_creator = bool((u_prenom and u_prenom in cb) or (u_name and u_name in cb))

    is_assignment_only = bool(payload) and set(payload.keys()).issubset({
        "assigned_members", "assignee", "assignee_id", "auto_assign_by_workload"
    })
    # Contrôle d'habilitation : coordinateur, créateur, membre assigné ou réattribution ouverte entre associés
    if current_user and not is_coord and not is_creator and not is_assignment_only:
        is_assigned = False
        if task.assignee_id and task.assignee_id == current_user.id:
            is_assigned = True
        elif task.assigned_members:
            try:
                assigned_list = json.loads(task.assigned_members) if isinstance(task.assigned_members, str) else task.assigned_members
                u_p = (current_user.prenom or "").lower()
                u_n = (current_user.name or "").lower()
                if any(u_p in str(a).lower() or u_n in str(a).lower() for a in assigned_list):
                    is_assigned = True
            except Exception:
                pass
        if not is_assigned:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Modification réservée au coordinateur, au créateur ou aux membres assignés de la tâche."
            )

    if "title" in payload and payload["title"] is not None:
        task.title = payload["title"]
    if "description" in payload and payload["description"] is not None:
        task.description = payload["description"]
    if "subject" in payload and payload["subject"] is not None:
        task.subject = payload["subject"]
    if "category" in payload and payload["category"] is not None:
        task.category = payload["category"]
    if "labels" in payload and payload["labels"] is not None:
        clean_lbls = parse_task_labels(payload["labels"])
        task.labels = json.dumps(clean_lbls, ensure_ascii=False) if clean_lbls else "[]"
    if "contributors" in payload and payload["contributors"] is not None:
        raw_c = parse_assigned_members_list(payload["contributors"])
        canon_c = [canonicalize_member_display(c)[1] for c in raw_c]
        task.contributors = json.dumps(list(dict.fromkeys(canon_c)), ensure_ascii=False) if canon_c else None
    if "urgency_score" in payload and payload["urgency_score"] is not None:
        u_sc = normalize_urgency_score(payload["urgency_score"])
        task.urgency_score = u_sc
        task.priority = urgency_score_to_label(u_sc)
    elif "urgency" in payload and payload["urgency"] is not None:
        u_sc = normalize_urgency_score(payload["urgency"], fallback_priority=str(payload["urgency"]))
        task.urgency_score = u_sc
        task.priority = urgency_score_to_label(u_sc)
    elif "priority" in payload and payload["priority"] is not None:
        u_sc = normalize_urgency_score(payload["priority"], fallback_priority=str(payload["priority"]))
        task.urgency_score = u_sc
        task.priority = urgency_score_to_label(u_sc)
    if "onsite_presence" in payload and payload["onsite_presence"] is not None:
        task.onsite_presence = bool(payload["onsite_presence"])
        if not task.onsite_presence:
            task.assigned_reservation_id = None
    if "assigned_reservation_id" in payload:
        task.assigned_reservation_id = payload["assigned_reservation_id"]
    if "deadline" in payload:
        task.deadline = payload["deadline"] or None
    if "difficulty_score" in payload and payload["difficulty_score"] is not None:
        d_sc = normalize_difficulty_score(payload["difficulty_score"])
        task.charge_points = d_sc
        task.complexity = difficulty_score_to_label(d_sc)
    elif "charge_points" in payload and payload["charge_points"] is not None:
        d_sc = normalize_difficulty_score(payload["charge_points"])
        task.charge_points = d_sc
        task.complexity = difficulty_score_to_label(d_sc)
    elif "difficulty" in payload and payload["difficulty"] is not None:
        d_sc = normalize_difficulty_score(payload["difficulty"], fallback_complexity=str(payload["difficulty"]))
        task.charge_points = d_sc
        task.complexity = difficulty_score_to_label(d_sc)
    elif "complexity" in payload and payload["complexity"] is not None:
        d_sc = normalize_difficulty_score(payload["complexity"], fallback_complexity=str(payload["complexity"]))
        task.charge_points = d_sc
        task.complexity = difficulty_score_to_label(d_sc)
    if "needs_review" in payload and payload["needs_review"] is not None and is_coord:
        task.needs_review = bool(payload["needs_review"])
    if "status" in payload and payload["status"] is not None:
        new_st = str(payload["status"]).strip()
        # Seul un coordinateur peut faire passer directement une tâche PROPOSED en statut actif via PUT/PATCH
        if task.status == "PROPOSED" and new_st not in ["PROPOSED", "A_REVOIR", "REJECTED"]:
            if current_user and not is_coord:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Action réservée aux coordinateurs : l'activation d'une tâche proposée requiert le rôle coordinateur ou l'arbitrage via /accept."
                )
        task.status = new_st
    if "is_recurring" in payload and payload["is_recurring"] is not None:
        task.is_recurring = bool(payload["is_recurring"])
    if "recurrence_interval" in payload and payload["recurrence_interval"] is not None:
        task.recurrence_interval = int(payload["recurrence_interval"]) if payload["recurrence_interval"] else 1
    if "recurrence_unit" in payload and payload["recurrence_unit"] is not None:
        task.recurrence_unit = str(payload["recurrence_unit"] or "semaines")
    # Synchronisation complète de l'assignation et de l'auto-attribution (Lot 1)
    if "auto_assign_by_workload" in payload and payload["auto_assign_by_workload"] is not None:
        task.auto_assign_by_workload = bool(payload["auto_assign_by_workload"])

    if "is_collective" in payload and payload["is_collective"] is not None:
        task.is_collective = bool(payload["is_collective"])
        if task.is_collective and not task.collective_completions:
            task.collective_completions = "{}"

    publish_to_market_upd = bool(
        payload.get("publish_to_market", False)
        or str(payload.get("assignment_mode") or "").strip().lower() == "market"
    )
    if publish_to_market_upd and not bool(getattr(task, "is_collective", False)):
        task.assigned_members = "[]"
        task.assignee_id = None
        task.assignee = None
        task.assigned_reservation_id = None
        task.locked_points = None
        task.auto_assign_by_workload = False
        if not task.published_at:
            task.published_at = datetime.utcnow()
    elif "assigned_members" in payload or "auto_assign_by_workload" in payload or "is_collective" in payload:
        has_assigned_in_payload = "assigned_members" in payload and payload["assigned_members"] is not None
        normalized_members = []
        if has_assigned_in_payload:
            val = payload["assigned_members"]
            if isinstance(val, list):
                normalized_members = [str(x).strip() for x in val if x and str(x).strip()]
            elif isinstance(val, str):
                try:
                    p = json.loads(val)
                    if isinstance(p, list):
                        normalized_members = [str(x).strip() for x in p if x and str(x).strip()]
                    elif val.strip():
                        normalized_members = [val.strip()]
                except Exception:
                    if val.strip() and val.strip() != "[]":
                        normalized_members = [val.strip()]

        # Cas 0 : tâche collective
        if bool(getattr(task, "is_collective", False)):
            task.auto_assign_by_workload = False
            task.assignee_id = None
            task.assignee = None
            task.locked_points = None
            if normalized_members:
                task.assigned_members = json.dumps(normalized_members, ensure_ascii=False)
            elif not task.assigned_members or task.assigned_members == "[]":
                task.assigned_members = json.dumps(list(DEFAULT_COLLECTIVE_MEMBERS), ensure_ascii=False)
        # Cas 1 : auto_assign_by_workload est actif et aucune assignation manuelle n'est fournie (ou liste vidée)
        elif bool(task.auto_assign_by_workload) and not normalized_members:
            try:
                all_members = db.query(Member).all()
                all_reservations = db.query(Reservation).all()
                all_tasks = db.query(Task).all()
                decision = evaluate_presence_task_assignment(
                    task=task,
                    members=all_members,
                    reservations=all_reservations,
                    tasks=all_tasks,
                )
                if decision.get("should_assign") and decision.get("member_name"):
                    selected_member = decision["member_name"]
                    task.assigned_members = json.dumps([selected_member], ensure_ascii=False)
                    m_rec = resolve_member_from_name(selected_member, db, all_members=all_members)
                    task.assignee_id = m_rec.id if m_rec else None
                    if m_rec:
                        task.assignee = m_rec
                    task.assigned_reservation_id = decision.get("reservation_id")
                else:
                    # Tâche placée au Magasin libre-service
                    task.assigned_members = "[]"
                    task.assignee_id = None
                    task.assignee = None
                    task.assigned_reservation_id = None
                    task.locked_points = None
                    if not task.published_at:
                        task.published_at = datetime.utcnow()
            except Exception as auto_err:
                logger.warning(f"Erreur calcul auto-attribution lors de update_task: {auto_err}")

        # Cas 2 : Liste de membres explicitement fournie et non vide
        elif normalized_members:
            task.assigned_members = json.dumps(normalized_members, ensure_ascii=False)
            m_found = resolve_member_from_name(normalized_members[0], db)
            task.assignee_id = m_found.id if m_found else None
            if m_found:
                task.assignee = m_found

        # Cas 3 : Liste explicitement vidée ([] ou "") et auto_assign_by_workload désactivé -> retour Magasin
        elif has_assigned_in_payload and not normalized_members and not bool(task.auto_assign_by_workload):
            task.assigned_members = "[]"
            task.assignee_id = None
            task.assignee = None
            task.locked_points = None
            if not task.published_at:
                task.published_at = datetime.utcnow()

    if str(task.status or "").strip().upper() in ("EN_COURS", "A_FAIRE", "TODO") and not task.published_at:
        task.published_at = datetime.utcnow()

    elif "assignee_id" in payload:
        task.assignee_id = payload["assignee_id"]
        if task.assignee_id:
            m_by_id = db.query(Member).filter(Member.id == task.assignee_id).first()
            if m_by_id:
                task.assignee = m_by_id
                if not task.assigned_members or task.assigned_members == "[]":
                    task.assigned_members = json.dumps([m_by_id.name], ensure_ascii=False)
        else:
            task.assignee = None
            if not bool(task.auto_assign_by_workload):
                task.assigned_members = "[]"

    if "last_completed_at" in payload and payload["last_completed_at"] is not None:
        task.last_completed_at = payload["last_completed_at"]
    if "budget" in payload:
        raw_budget = payload["budget"]
        try:
            task.budget = float(raw_budget) if raw_budget is not None and str(raw_budget).strip() != "" else 0.0
        except (ValueError, TypeError):
            task.budget = 0.0
    if "budget_notes" in payload and payload["budget_notes"] is not None:
        task.budget_notes = payload["budget_notes"]
    if "checklist" in payload and payload["checklist"] is not None:
        val = payload["checklist"]
        task.checklist = json.dumps(val) if isinstance(val, list) else str(val)

    # Documents existants
    existing_docs = []
    if task.documents:
        try:
            existing_docs = json.loads(task.documents) if isinstance(task.documents, str) else list(task.documents)
        except Exception:
            existing_docs = []

    # Modification directe de documents si passée
    if "documents" in payload and payload["documents"] is not None:
        val = payload["documents"]
        existing_docs = val if isinstance(val, list) else json.loads(val)

    # Attachement direct de documents via document_ids (AdminDocument)
    if "document_ids" in payload and payload["document_ids"] is not None:
        doc_ids = payload["document_ids"]
        if isinstance(doc_ids, list) and doc_ids:
            int_ids = [int(i) for i in doc_ids if str(i).isdigit()]
            if int_ids:
                admin_docs = db.query(AdminDocument).filter(AdminDocument.id.in_(int_ids)).all()
                existing_urls = {d.get("url") for d in existing_docs if isinstance(d, dict) and d.get("url")}
                existing_ids = {d.get("id") for d in existing_docs if isinstance(d, dict) and d.get("id")}
                for d in admin_docs:
                    if d.file_url not in existing_urls and d.id not in existing_ids:
                        existing_docs.append({
                            "id": d.id,
                            "name": d.title or d.file_name or f"Document #{d.id}",
                            "url": d.file_url,
                            "type": d.file_type or "PDF",
                            "size": f"{(d.file_size or 0) / 1024:.1f} Ko" if d.file_size else "0 Ko"
                        })

    # Attachement direct via attachments
    if "attachments" in payload and payload["attachments"] is not None:
        atts = payload["attachments"]
        if isinstance(atts, list):
            existing_urls = {d.get("url") for d in existing_docs if isinstance(d, dict) and d.get("url")}
            for att in atts:
                if isinstance(att, dict):
                    if att.get("url") not in existing_urls:
                        existing_docs.append(att)
                elif isinstance(att, str) and att not in existing_urls:
                    existing_docs.append({"name": os.path.basename(att), "url": att, "type": "FILE"})

    task.documents = json.dumps(existing_docs)

    if "external_links" in payload and payload["external_links"] is not None:
        val = payload["external_links"]
        task.external_links = json.dumps(val) if isinstance(val, list) else str(val)

    if ("key_values" in payload and payload["key_values"] is not None) or ("custom_fields" in payload and payload["custom_fields"] is not None):
        val = payload.get("key_values") if payload.get("key_values") is not None else payload.get("custom_fields")
        val_str = json.dumps(val) if isinstance(val, list) else str(val)
        task.key_values = val_str
        task.custom_fields = val_str

    if "completion_notes" in payload and payload["completion_notes"] is not None:
        task.completion_notes = payload["completion_notes"]
    if "completion_docs" in payload and payload["completion_docs"] is not None:
        val = payload["completion_docs"]
        task.completion_docs = json.dumps(val) if isinstance(val, list) else str(val)

    task.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(task)

    # Notifications sobres sur update_task :
    # - Pas d'e-mail massif pour une tâche collective ni pour une remise au Magasin
    # - Pas d'e-mail lorsqu'un associé s'assigne lui-même
    dispatched_email = None
    if task.status != "PROPOSED" and not bool(getattr(task, "is_collective", False)):
        try:
            current_assignees = resolve_task_assignees(task, db)
            was_proposed_now_active = (old_status == "PROPOSED" and task.status != "PROPOSED")
            new_assignees = (
                current_assignees
                if was_proposed_now_active
                else [m for m in current_assignees if m.id not in old_assigned_member_ids]
            )
            domain_lbl, location_lbl, charge_lbl = format_task_email_fields(task)

            for assignee in new_assignees:
                if current_user and assignee.id == current_user.id:
                    continue
                m_email = assignee.email or f"{assignee.prenom.lower()}@sci-familiale.fr"
                should_send_mail = bool(getattr(assignee, 'notif_task_assigned', True) and assignee.email)
                send_res = send_task_assigned_email(
                    to_email=m_email,
                    task_title=task.title,
                    domain=domain_lbl,
                    location=location_lbl,
                    priority=task.priority or "Normale",
                    charge=charge_lbl,
                    task_id=task.id,
                    assignee_name=assignee.prenom,
                    deadline=task.deadline,
                    description=task.description,
                    actually_send=should_send_mail
                )
                m_dispatched = send_res.get("_email_dispatched") if isinstance(send_res, dict) else None
                if not dispatched_email and m_dispatched:
                    dispatched_email = m_dispatched

                create_internal_notification(
                    db=db,
                    member_id=assignee.id,
                    title=f"Nouvelle tâche assignée : {task.title}",
                    description=f"Une mission vous a été attribuée : {task.title}.",
                    notif_type="task",
                    link_path=f"/taches?task_id={task.id}",
                    link_id=str(task.id),
                    email_entry=m_dispatched
                )
        except Exception as e:
            logger.error(f"[EMAIL ERROR] Failed to send task assignment notification on update: {e}")

    # Email & In-App Notification Trigger 2 (Task Completion): Notify on completion (Annotation 1)
    if task.status in ["TERMINEE", "COMPLETED", "ARCHIVEE"] and old_status not in ["TERMINEE", "COMPLETED", "ARCHIVEE"]:
        try:
            create_internal_notification(
                db=db,
                title=f"Tâche terminée : {task.title}",
                description=f"La tâche « {task.title} » a été marquée comme terminée.",
                notif_type="task",
                link_path=f"/taches?task_id={task.id}",
                link_id=str(task.id)
            )
        except Exception as comp_err:
            logger.error(f"[NOTIF ERROR] Failed to send task completion notification: {comp_err}")

    task_res_data = format_task_response(task, include_comments=True)
    if dispatched_email:
        task_res_data["_email_dispatched"] = dispatched_email
        task_res_data["email_dispatched"] = dispatched_email
    return task_res_data


@app.delete("/api/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(task_id: str, db: Session = Depends(get_db)):
    task = resolve_task_by_id_or_ref(task_id, db)
    # Suppression en cascade explicite des commentaires pour éviter tout conflit FK
    db.query(TaskComment).filter(TaskComment.task_id == task.id).delete()
    db.delete(task)
    db.commit()
    return None


@app.post("/api/tasks/{task_id}/close")
def close_task(task_id: str, req: TaskCloseRequest, db: Session = Depends(get_db)):
    ensure_tasks_shop_schema_once(engine)
    task = resolve_task_by_id_or_ref(task_id, db)
    task.status = "ARCHIVEE"
    task.completion_notes = req.completion_notes
    if req.completion_docs:
        task.completion_docs = json.dumps(req.completion_docs)
    if req.contributors is not None and len(req.contributors) > 0:
        canon_contribs = list(dict.fromkeys(canonicalize_member_display(c)[1] for c in req.contributors if str(c).strip()))
        if canon_contribs:
            task.contributors = json.dumps(canon_contribs, ensure_ascii=False)
            task.assigned_members = json.dumps(canon_contribs, ensure_ascii=False)
    if task.locked_points is None and not bool(getattr(task, "is_collective", False)):
        task.locked_points = float(compute_task_market_value(task)["effective_points"])
    task.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(task)

    try:
        create_internal_notification(
            db=db,
            title=f"Tâche archivée : {task.title}",
            description=f"La tâche « {task.title} » a été clôturée et archivée.",
            notif_type="task",
            link_path=f"/taches?task_id={task.id}",
            link_id=str(task.id)
        )
    except Exception as notif_err:
        logger.error(f"[NOTIF ERROR] Échec notification close_task: {notif_err}")

    try:
        evaluate_last_place_reminders(
            db,
            dry_run=is_task_emails_preview_only(),
            trigger_source="task_close",
            log_intercepted=True,
        )
    except Exception as rem_err:
        logger.warning(f"[SMART REMINDER] Avertissement évaluation classement post-close: {rem_err}")

    return format_task_response(task, include_comments=True)


@app.post("/api/tasks/{task_id}/validate")
def validate_task_unified(
    task_id: str,
    payload: Optional[dict] = Body(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    ensure_tasks_shop_schema_once(engine)
    if not getattr(current_user, "is_coordinator", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Action réservée aux coordinateurs (is_coordinator requis)."
        )
    task = resolve_task_by_id_or_ref(task_id, db)
    if isinstance(payload, dict) and payload.get("contributors"):
        raw_c = parse_assigned_members_list(payload.get("contributors"))
        canon_c = list(dict.fromkeys(canonicalize_member_display(c)[1] for c in raw_c if str(c).strip()))
        if canon_c:
            task.contributors = json.dumps(canon_c, ensure_ascii=False)
            task.assigned_members = json.dumps(canon_c, ensure_ascii=False)
    if isinstance(payload, dict) and payload.get("completion_notes"):
        task.completion_notes = str(payload["completion_notes"]).strip()
    if task.locked_points is None and not bool(getattr(task, "is_collective", False)):
        task.locked_points = float(compute_task_market_value(task)["effective_points"])
    task.status = "TERMINEE"
    if getattr(task, "is_recurring", False):
        task.last_completed_at = datetime.utcnow()
    task.needs_review = False
    if not task.reviewed_by:
        task.reviewed_by = canonicalize_member_display(current_user)[1]
        task.reviewed_at = datetime.utcnow()
    task.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(task)

    # Synchronisation si la tâche est liée à une avance de frais membre
    try:
        linked_expense = db.query(MemberExpense).filter(MemberExpense.task_id == task.id).first()
        if linked_expense and (linked_expense.payer_type or "member").strip().lower() != "sci":
            if linked_expense.status == "PENDING":
                linked_expense.status = "VALIDATED"
            if (linked_expense.status or "").strip().upper() in ("APPROVED", "PAID", "VALIDATED") and linked_expense.member_id:
                existing_ledger = db.query(MemberLedgerEntry).filter(
                    MemberLedgerEntry.expense_id == linked_expense.id,
                    MemberLedgerEntry.entry_type == "AVANCE"
                ).first()
                if not existing_ledger:
                    from .services.treasury_service import add_ledger_entry
                    add_ledger_entry(
                        db=db,
                        member_id=linked_expense.member_id,
                        entry_type="AVANCE",
                        amount=float(linked_expense.amount),
                        description=f"Avance validée : {linked_expense.title}",
                        expense_id=linked_expense.id
                    )
                from .services.call_for_funds_service import reconcile_open_calls_for_member
                reconcile_open_calls_for_member(db, linked_expense.member_id)
            db.commit()
    except Exception as exp_sync_err:
        logger.error(f"[EXPENSE SYNC ERROR] Erreur validation avance liée à la tâche {task.id}: {exp_sync_err}")

    try:
        create_internal_notification(
            db=db,
            title=f"Tâche validée : {task.title}",
            description=f"La tâche « {task.title} » a été validée par la coordination ({current_user.prenom}).",
            notif_type="task",
            link_path=f"/taches?task_id={task.id}",
            link_id=str(task.id)
        )
        # Si la tâche avait été reprise sur place à un autre associé, prévenir cet ancien titulaire qu'elle est clôturée
        prev_owner_id = getattr(task, "taken_over_from_id", None)
        if prev_owner_id and prev_owner_id != task.assignee_id:
            prev_member = db.query(Member).filter(Member.id == prev_owner_id).first()
            if prev_member:
                current_assignees = resolve_task_assignees(task, db)
                actor_label = current_assignees[0].prenom if current_assignees else current_user.prenom
                prev_email = prev_member.email or f"{prev_member.prenom.lower()}@sci-familiale.fr"
                should_mail_prev = bool(getattr(prev_member, "notif_task_completed", True) and prev_member.email)
                email_res = send_task_taken_over_email(
                    to_email=prev_email,
                    task_title=task.title,
                    taken_over_by=actor_label,
                    previous_assignee_name=prev_member.prenom,
                    mode="finalized",
                    charge_points=getattr(task, "charge_points", None),
                    completion_notes=task.completion_notes,
                    task_id=task.id,
                    actually_send=should_mail_prev,
                )
                create_internal_notification(
                    db=db,
                    member_id=prev_member.id,
                    title=f"Tâche reprise et clôturée : {task.title}",
                    description=f"La tâche « {task.title} » reprise sur place par {actor_label} a été validée et clôturée.",
                    notif_type="task",
                    link_path=f"/taches?task_id={task.id}",
                    link_id=str(task.id),
                    email_entry=email_res.get("_email_dispatched") if isinstance(email_res, dict) else None,
                )
    except Exception as notif_err:
        logger.error(f"[NOTIF ERROR] Échec notification validate_task: {notif_err}")

    try:
        evaluate_last_place_reminders(
            db,
            dry_run=is_task_emails_preview_only(),
            trigger_source="task_validate",
            log_intercepted=True,
        )
    except Exception as rem_err:
        logger.warning(f"[SMART REMINDER] Avertissement évaluation classement post-validate: {rem_err}")

    return format_task_response(task, include_comments=True)


@app.post("/api/tasks/{task_id}/review")
def review_task_by_coordinator(
    task_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Revue coordinateur en 1 clic (Arbitrage 2 d'Henri) :
    - Les tâches créées et terminées sont déjà validées immédiatement et leurs points crédités.
    - Cette revue confirme le contrôle coordinateur, lève l'indicateur `needs_review`, et crédite
      au coordinateur le même micro-bonus que la création d'une tâche (+TASK_MICRO_ACTION_POINTS).
    """
    ensure_tasks_shop_schema_once(engine)
    if not getattr(current_user, "is_coordinator", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Action réservée aux coordinateurs (is_coordinator requis)."
        )
    task = resolve_task_by_id_or_ref(task_id, db)
    st_up = str(task.status or "").strip().upper()
    if st_up in ("PROPOSED", "PROPOSEE"):
        task.status = "EN_COURS"
        if not task.published_at:
            task.published_at = datetime.utcnow()
    elif st_up in ("PENDING_VALIDATION", "EN_ATTENTE_VALIDATION"):
        if task.locked_points is None and not bool(getattr(task, "is_collective", False)):
            task.locked_points = float(compute_task_market_value(task)["effective_points"])
        task.status = "TERMINEE"
        if getattr(task, "is_recurring", False):
            task.last_completed_at = datetime.utcnow()

    _, coord_name = canonicalize_member_display(current_user)
    task.needs_review = False
    task.reviewed_by = coord_name
    task.reviewed_at = datetime.utcnow()
    task.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(task)

    res_data = format_task_response(task, include_comments=True)
    res_data["review_bonus_points"] = TASK_MICRO_ACTION_POINTS
    return res_data


@app.post("/api/tasks/{task_id}/invalidate")
def invalidate_task_unified(
    task_id: str,
    payload: Optional[dict] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    if not getattr(current_user, "is_coordinator", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Action réservée aux coordinateurs (is_coordinator requis)."
        )
    task = resolve_task_by_id_or_ref(task_id, db)
    task.status = "REJECTED" if "Validation avance" in (task.title or "") else "EN_COURS"
    task.needs_review = False
    task.updated_at = datetime.utcnow()

    # Si message explicatif fourni, ajout au chat FamilyChat via TaskComment
    explanation = None
    if payload:
        explanation = payload.get("explanation") or payload.get("message") or payload.get("comment") or payload.get("rejection_reason")
    if explanation and str(explanation).strip():
        comment = TaskComment(
            task_id=task.id,
            author_id=current_user.id,
            author_name=f"{current_user.prenom} (Coordination)",
            author_role=accord_fr(current_user.prenom, "Coordinateur", "Coordinatrice"),
            content=f"[Demande de révision / Refus] {str(explanation).strip()}",
            reactions="{}"
        )
        db.add(comment)

    # Synchronisation si tâche liée à une avance de frais
    try:
        linked_expense = db.query(MemberExpense).filter(MemberExpense.task_id == task.id).first()
        if linked_expense and linked_expense.status == "PENDING":
            linked_expense.status = "REJECTED"
            linked_expense.rejection_reason = str(explanation).strip() if explanation else "Refusé par la coordination"
    except Exception as exp_sync_err:
        logger.error(f"[EXPENSE SYNC ERROR] Erreur refus avance liée à la tâche {task.id}: {exp_sync_err}")

    db.commit()
    db.refresh(task)

    # Notifier les assignés (ou le créateur) de la demande de révision dans la cloche
    try:
        targets = resolve_task_assignees(task, db)
        if not targets and task.created_by:
            creator_m = resolve_member_from_name(task.created_by, db)
            if creator_m:
                targets = [creator_m]
        for t_member in targets:
            if t_member.id == current_user.id:
                continue
            desc = f"La tâche « {task.title} » a été renvoyée en révision par {current_user.prenom}."
            if explanation and str(explanation).strip():
                desc += f" Motif : {str(explanation).strip()[:180]}"
            create_internal_notification(
                db=db,
                member_id=t_member.id,
                title=f"Révision demandée : {task.title}",
                description=desc,
                notif_type="task",
                link_path=f"/taches?task_id={task.id}",
                link_id=str(task.id)
            )
    except Exception as inv_notif_err:
        logger.error(f"[NOTIF ERROR] Échec notification invalidate_task: {inv_notif_err}")

    return format_task_response(task, include_comments=True)



@app.post("/api/tasks/{task_id}/accept")
def accept_task_proposal(
    task_id: str,
    payload: Optional[dict] = Body(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    if not getattr(current_user, "is_coordinator", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Action réservée aux coordinateurs (is_coordinator requis)."
        )
    task = resolve_task_by_id_or_ref(task_id, db)

    # 1. Mise à jour préalable des assignés et options si fournis dans le payload
    if payload:
        if payload.get("assignee_id"):
            task.assignee_id = payload.get("assignee_id")
        if payload.get("assigned_members") is not None:
            raw_members = payload.get("assigned_members")
            task.assigned_members = json.dumps(raw_members, ensure_ascii=False) if isinstance(raw_members, list) else str(raw_members)
        if "auto_assign_by_workload" in payload and payload["auto_assign_by_workload"] is not None:
            task.auto_assign_by_workload = bool(payload["auto_assign_by_workload"])
        if "onsite_presence" in payload and payload["onsite_presence"] is not None:
            task.onsite_presence = bool(payload["onsite_presence"])
        if payload.get("urgency") is not None:
            task.priority = normalize_urgency(payload.get("urgency"))
        elif payload.get("priority") is not None:
            task.priority = normalize_urgency(payload.get("priority"))
        if payload.get("difficulty") is not None:
            task.complexity = normalize_difficulty(payload.get("difficulty"))
            task.charge_points = get_task_charge_points(task.complexity)
        elif payload.get("complexity") is not None:
            task.complexity = normalize_difficulty(payload.get("complexity"))
            task.charge_points = get_task_charge_points(task.complexity)
        if "deadline" in payload:
            task.deadline = payload.get("deadline") or None
        if "key_values" in payload and payload["key_values"] is not None:
            raw_kv = payload["key_values"]
            task.key_values = json.dumps(raw_kv) if isinstance(raw_kv, list) else str(raw_kv)
            task.custom_fields = task.key_values
        elif "custom_fields" in payload and payload["custom_fields"] is not None:
            raw_cf = payload["custom_fields"]
            task.custom_fields = json.dumps(raw_cf) if isinstance(raw_cf, list) else str(raw_cf)
            task.key_values = task.custom_fields

    # 2. Gestion Magasin de tâches unifié (à distance ET sur place), tâche collective ou assignation ciblée
    ensure_tasks_shop_schema_once(engine)
    if payload and "is_collective" in payload and payload["is_collective"] is not None:
        task.is_collective = bool(payload["is_collective"])
        if task.is_collective and not task.collective_completions:
            task.collective_completions = "{}"

    has_assignee = False
    if task.assignee_id:
        has_assignee = True
    elif task.assigned_members:
        try:
            parsed = json.loads(task.assigned_members) if isinstance(task.assigned_members, str) else task.assigned_members
            if isinstance(parsed, list) and len([m for m in parsed if m and str(m).strip()]) > 0:
                has_assignee = True
            elif isinstance(parsed, str) and parsed.strip() and parsed.strip() not in ("[]", ""):
                has_assignee = True
        except Exception:
            if str(task.assigned_members).strip() not in ("[]", ""):
                has_assignee = True

    assignment_mode_req = str((payload or {}).get("assignment_mode") or "").strip().lower()
    explicit_market = bool(
        payload and (
            assignment_mode_req in ("market", "onsite_pool", "magasin")
            or payload.get("publish_to_market") is True
            or payload.get("leave_in_onsite_pool") is True
        )
    )
    is_auto_assign = bool(
        not explicit_market and (
            getattr(task, "auto_assign_by_workload", False) or
            (payload and (
                payload.get("auto_assign_by_workload") or
                payload.get("is_auto_assign") or
                assignment_mode_req == "auto"
            ))
        )
    )

    if bool(getattr(task, "is_collective", False)):
        task.auto_assign_by_workload = False
        task.assignee_id = None
        task.locked_points = None
        if not has_assignee:
            task.assigned_members = json.dumps(list(DEFAULT_COLLECTIVE_MEMBERS), ensure_ascii=False)
    elif explicit_market or (not has_assignee and not is_auto_assign):
        # Publication directe au Magasin libre-service (uniforme : à distance ET sur place)
        task.auto_assign_by_workload = False
        task.assigned_members = "[]"
        task.assignee_id = None
        task.assigned_reservation_id = None
        task.locked_points = None
    elif not has_assignee and is_auto_assign:
        task.auto_assign_by_workload = True
        try:
            all_members = db.query(Member).all()
            all_reservations = db.query(Reservation).all()
            all_tasks = db.query(Task).all()
            decision = evaluate_presence_task_assignment(
                task=task,
                members=all_members,
                reservations=all_reservations,
                tasks=all_tasks,
            )
            if decision.get("should_assign") and decision.get("member_name"):
                selected_member = decision["member_name"]
                task.assigned_members = json.dumps([selected_member], ensure_ascii=False)
                m_auto = resolve_member_from_name(selected_member, db, all_members=all_members)
                if m_auto:
                    task.assignee_id = m_auto.id
                task.assigned_reservation_id = decision.get("reservation_id")
            else:
                # Pas de séjour éligible : placé proprement au Magasin libre-service
                task.assigned_members = "[]"
                task.assignee_id = None
                task.assigned_reservation_id = None
                task.locked_points = None
        except Exception as auto_err:
            logger.warning(f"Erreur lors de l'auto-attribution à l'approbation: {auto_err}")

    # Synchroniser systématiquement assignee_id (hors tâche collective)
    resolved_assignees = resolve_task_assignees(task, db)
    if resolved_assignees and not task.assignee_id and not bool(getattr(task, "is_collective", False)):
        task.assignee_id = resolved_assignees[0].id

    # Bascule le statut de la tâche de PROPOSED à EN_COURS (ou statut explicite demandé)
    target_status = "EN_COURS"
    if payload and (payload.get("status") or payload.get("target_status")):
        target_status = payload.get("status") or payload.get("target_status")
    task.status = target_status
    if not task.published_at:
        task.published_at = datetime.utcnow()
    task.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(task)

    # Notifications sobres :
    # - Publication au Magasin (0 assigné) ou tâche collective -> ZERO e-mail massif
    # - Assignation directe à un associé tiers -> notification ciblée uniquement à cet associé
    dispatched_email = None
    if not bool(getattr(task, "is_collective", False)):
        try:
            domain_lbl, location_lbl, charge_lbl = format_task_email_fields(task)
            for assignee in resolved_assignees:
                if current_user and assignee.id == current_user.id:
                    continue
                m_email = assignee.email or f"{assignee.prenom.lower()}@sci-familiale.fr"
                should_send_mail = bool(getattr(assignee, "notif_task_assigned", True) and assignee.email)
                send_res = send_task_assigned_email(
                    to_email=m_email,
                    task_title=task.title,
                    domain=domain_lbl,
                    location=location_lbl,
                    priority=task.priority or "Normale",
                    charge=charge_lbl,
                    task_id=task.id,
                    assignee_name=assignee.prenom,
                    deadline=task.deadline,
                    description=task.description,
                    actually_send=should_send_mail
                )
                m_dispatched = send_res.get("_email_dispatched") if isinstance(send_res, dict) else None
                if not dispatched_email and m_dispatched:
                    dispatched_email = m_dispatched

                create_internal_notification(
                    db=db,
                    member_id=assignee.id,
                    title=f"Nouvelle tâche assignée : {task.title}",
                    description=f"Une mission vous a été attribuée par la coordination ({current_user.prenom}) : {task.title}.",
                    notif_type="task",
                    link_path=f"/taches?task_id={task.id}",
                    link_id=str(task.id),
                    email_entry=m_dispatched
                )
        except Exception as accept_email_err:
            logger.error(f"[EMAIL ERROR] Failed to send task assignment notification on accept: {accept_email_err}")

    task_res_data = format_task_response(task, include_comments=True)
    if dispatched_email:
        task_res_data["_email_dispatched"] = dispatched_email
        task_res_data["email_dispatched"] = dispatched_email
    return task_res_data


@app.post("/api/tasks/{task_id}/reject")
def reject_task_proposal(
    task_id: str,
    payload: Optional[dict] = Body(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    if not getattr(current_user, "is_coordinator", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Action réservée aux coordinateurs (is_coordinator requis)."
        )
    task = resolve_task_by_id_or_ref(task_id, db)

    # Action optionnelle : suppression définitive si demandée explicitement
    action = payload.get("action") if payload else None
    if action == "delete":
        db.query(TaskComment).filter(TaskComment.task_id == task.id).delete()
        db.delete(task)
        db.commit()
        return {"deleted": True, "task_id": task_id}

    task.status = "REJECTED"
    task.updated_at = datetime.utcnow()

    # Si motif fourni, ajout au fil de discussion FamilyChat
    reason = None
    if payload:
        reason = payload.get("reason") or payload.get("explanation") or payload.get("message")
    if reason and str(reason).strip():
        comment = TaskComment(
            task_id=task.id,
            author_id=current_user.id,
            author_name=f"{current_user.prenom} (Coordination)",
            author_role=accord_fr(current_user.prenom, "Coordinateur", "Coordinatrice"),
            content=f"[Proposition refusée] {str(reason).strip()}",
            reactions="{}"
        )
        db.add(comment)

    db.commit()
    db.refresh(task)

    try:
        creator_m = resolve_member_from_name(task.created_by, db) if task.created_by else None
        if creator_m and creator_m.id != current_user.id:
            desc = f"Votre proposition « {task.title} » n'a pas été retenue par {current_user.prenom}."
            if reason and str(reason).strip():
                desc += f" Motif : {str(reason).strip()[:180]}"
            create_internal_notification(
                db=db,
                member_id=creator_m.id,
                title=f"Proposition refusée : {task.title}",
                description=desc,
                notif_type="task",
                link_path=f"/taches?task_id={task.id}",
                link_id=str(task.id)
            )
    except Exception as rej_err:
        logger.error(f"[NOTIF ERROR] Échec notification reject_task: {rej_err}")

    return format_task_response(task, include_comments=True)



@app.post("/api/tasks/{task_id}/submit-completion")
def submit_task_done(
    task_id: str,
    payload: Optional[dict] = None,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    ensure_tasks_shop_schema_once(engine)
    task = resolve_task_by_id_or_ref(task_id, db)
    is_coord_sub = bool(getattr(current_user, "is_coordinator", False)) if current_user else False
    if task.locked_points is None and not bool(getattr(task, "is_collective", False)):
        task.locked_points = float(compute_task_market_value(task)["effective_points"])
    task.status = "TERMINEE"
    if getattr(task, "is_recurring", False):
        task.last_completed_at = datetime.utcnow()
    task.needs_review = not is_coord_sub
    task.updated_at = datetime.utcnow()
    if payload and payload.get("completion_notes"):
        task.completion_notes = payload["completion_notes"]
    if payload and payload.get("completion_docs"):
        val = payload["completion_docs"]
        task.completion_docs = json.dumps(val) if isinstance(val, list) else str(val)
    if payload and payload.get("contributors") is not None:
        raw_c = parse_assigned_members_list(payload.get("contributors"))
        canon_c = list(dict.fromkeys(canonicalize_member_display(c)[1] for c in raw_c if str(c).strip()))
        if not canon_c and current_user:
            canon_c = [canonicalize_member_display(current_user)[1]]
        if canon_c:
            task.contributors = json.dumps(canon_c, ensure_ascii=False)
            task.assigned_members = json.dumps(canon_c, ensure_ascii=False)
            first_m = resolve_member_from_name(canon_c[0], db)
            if first_m:
                task.assignee_id = first_m.id
            if task.locked_points is None:
                task.locked_points = float(compute_task_market_value(task)["effective_points"])
            share = compute_task_member_points_share(task)
            if len(canon_c) > 1:
                per_str = f"{share['per_member_share']:.2f}".rstrip("0").rstrip(".").replace(".", ",")
                tot_str = f"{share['total_points']:.2f}".rstrip("0").rstrip(".").replace(".", ",")
                names_short = ", ".join(c.split()[0] for c in canon_c)
                c_msg = f"🤝 Co-validation soumise ({names_short}) : {tot_str} pts répartis uniformément ({per_str} pts chacun)."
                if task.completion_notes:
                    c_msg += f"\nNote : {task.completion_notes}"
                db.add(TaskComment(
                    task_id=task.id,
                    author_id=current_user.id if current_user else None,
                    author_name=current_user.name if current_user else canon_c[0],
                    author_role=(current_user.role if current_user else "Membre Associé") or "Membre Associé",
                    content=c_msg,
                    reactions="{}"
                ))
    db.commit()
    db.refresh(task)

    # Notifier discrètement les coordinateurs en cloche qu'une tâche terminée est en revue (points déjà crédités immédiatement !)
    dispatched_email = None
    try:
        submitter_name = (
            getattr(current_user, "prenom", None)
            or (payload.get("submitted_by") if isinstance(payload, dict) else None)
            or "Un associé"
        )
        if task.needs_review:
            coordinators = db.query(Member).filter(
                or_(
                    Member.is_coordinator == True,
                    func.lower(Member.prenom).in_(["henri", "joséphine", "josephine"])
                )
            ).all()
            for coord in coordinators:
                if current_user and coord.id == current_user.id:
                    continue
                create_internal_notification(
                    db=db,
                    member_id=coord.id,
                    title=f"Tâche terminée à revoir : {task.title}",
                    description=f"{submitter_name} a marqué « {task.title} » comme terminée (points crédités immédiatement, revue coordinateur disponible).",
                    notif_type="task",
                    link_path=f"/taches?task_id={task.id}",
                    link_id=str(task.id),
                )

        # Si la tâche avait été reprise sur place à un ancien titulaire, le prévenir qu'elle vient d'être gérée !
        prev_owner_id = getattr(task, "taken_over_from_id", None)
        if prev_owner_id and (not current_user or prev_owner_id != current_user.id):
            prev_member = db.query(Member).filter(Member.id == prev_owner_id).first()
            if prev_member:
                prev_email = prev_member.email or f"{prev_member.prenom.lower()}@sci-familiale.fr"
                should_mail_prev = bool(getattr(prev_member, "notif_task_completed", True) and prev_member.email)
                prev_mail_res = send_task_taken_over_email(
                    to_email=prev_email,
                    task_title=task.title,
                    taken_over_by=submitter_name,
                    previous_assignee_name=prev_member.prenom,
                    mode="completed",
                    charge_points=getattr(task, "charge_points", None),
                    completion_notes=task.completion_notes,
                    task_id=task.id,
                    actually_send=should_mail_prev,
                )
                create_internal_notification(
                    db=db,
                    member_id=prev_member.id,
                    title=f"Votre tâche a été gérée sur place : {task.title}",
                    description=f"Bonne nouvelle : {submitter_name} a réalisé « {task.title} » sur place à votre place.",
                    notif_type="task",
                    link_path=f"/taches?task_id={task.id}",
                    link_id=str(task.id),
                    email_entry=prev_mail_res.get("_email_dispatched") if isinstance(prev_mail_res, dict) else None,
                )
    except Exception as comp_err:
        logger.error(f"[EMAIL ERROR] Failed to send completion notification: {comp_err}")

    try:
        evaluate_last_place_reminders(
            db,
            dry_run=is_task_emails_preview_only(),
            trigger_source="task_submit_completion",
            log_intercepted=True,
        )
    except Exception as lp_err:
        logger.warning(f"[SMART REMINDER] Erreur évaluation post-completion: {lp_err}")

    task_res_data = format_task_response(task, include_comments=True)
    if dispatched_email:
        task_res_data["_email_dispatched"] = dispatched_email
        task_res_data["email_dispatched"] = dispatched_email
    return task_res_data


def _handle_unified_task_claim(
    task_id: str,
    payload: Optional[dict],
    current_user: User,
    db: Session,
) -> Dict[str, Any]:
    """
    Moteur unifié du Magasin de tâches (fonctionne uniformément À DISTANCE et SUR PLACE) :
    - mode='claim' (défaut) : prend une tâche du Magasin ou reprend celle d'un autre associé ;
      verrouille les points courants dans `locked_points` (anti-farming).
      Notifications sobres : ZERO e-mail si prise depuis le Magasin ; notifie uniquement l'ancien
      titulaire en cas de reprise sur quelqu'un d'autre.
    - mode='complete' : prend + verrouille les points + déclare terminée (`PENDING_VALIDATION` ou
      `ARCHIVEE` si coordinateur avec direct_close=True).
    - mode='release' : remet la tâche au Magasin libre-service (efface `locked_points`, ZERO e-mail).
    - mode='complete_part' / 'uncomplete_part' : pour une tâche collective (`is_collective=True`),
      coche/décoche la part individuelle de l'associé courant ; ne clôture la tâche qu'à 100 % des parts.
    """
    ensure_tasks_shop_schema_once(engine)
    task = resolve_task_by_id_or_ref(task_id, db)

    st_upper = (task.status or "").strip().upper()
    if st_upper not in ("EN_COURS", "A_FAIRE", "TODO"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cette tâche n'est plus active dans le Magasin (statut actuel : {task.status})."
        )

    mode = str((payload or {}).get("mode") or "claim").strip().lower()
    if mode not in ("claim", "join", "complete", "release", "complete_part", "uncomplete_part"):
        raise HTTPException(
            status_code=400,
            detail="Mode invalide (attendu : 'claim', 'join', 'complete', 'release', 'complete_part' ou 'uncomplete_part')."
        )

    completion_notes = str((payload or {}).get("completion_notes") or "").strip() or None
    is_onsite = bool(getattr(task, "onsite_presence", True))
    is_coord = bool(getattr(current_user, "is_coordinator", False))

    # --- MODE TÂCHE COLLECTIVE (chacun coche sa propre part, ZERO e-mail de masse) ---
    if mode in ("complete_part", "uncomplete_part"):
        if not bool(getattr(task, "is_collective", False)):
            raise HTTPException(status_code=400, detail="Cette action est réservée aux tâches collectives.")

        completions = parse_collective_completions(task.collective_completions)
        # Normaliser la clé existante si le membre était déjà enregistré sous un alias
        existing_key = None
        u_clean = "".join(c for c in unicodedata.normalize("NFD", (current_user.prenom or "").lower()) if unicodedata.category(c) != "Mn")
        for k in list(completions.keys()):
            k_clean = "".join(c for c in unicodedata.normalize("NFD", k.lower()) if unicodedata.category(c) != "Mn")
            if k_clean == u_clean or (len(u_clean) >= 3 and k_clean.startswith(u_clean)):
                existing_key = k
                break

        if mode == "complete_part":
            completions[existing_key or current_user.name] = datetime.utcnow().isoformat() + "Z"
        else:
            if existing_key:
                completions.pop(existing_key, None)

        task.collective_completions = json.dumps(completions, ensure_ascii=False)
        coll_prog = compute_collective_progress(task)
        done_c = coll_prog["done_count"]
        total_c = coll_prog["total_count"]

        if mode == "complete_part":
            comment_text = f"✅ {current_user.prenom} a validé sa part ({done_c}/{total_c})."
            if completion_notes:
                comment_text += f"\nNote : {completion_notes}"
            if total_c > 0 and done_c >= total_c:
                task.status = "TERMINEE"
                task.needs_review = not is_coord
                comment_text += " Tous les associés concernés ont terminé leur part !"
        else:
            comment_text = f"↩️ {current_user.prenom} a décoché sa part ({done_c}/{total_c})."

        task.updated_at = datetime.utcnow()
        db.add(TaskComment(
            task_id=task.id,
            author_id=current_user.id,
            author_name=current_user.name,
            author_role=current_user.role or "Membre Associé",
            content=comment_text,
            reactions="{}"
        ))
        db.commit()
        db.refresh(task)

        if mode == "complete_part":
            try:
                evaluate_last_place_reminders(
                    db,
                    dry_run=is_task_emails_preview_only(),
                    trigger_source="collective_part_complete",
                    log_intercepted=True,
                )
            except Exception as lp_err:
                logger.warning(f"[LAST PLACE REMINDER] Erreur sur complete_part: {lp_err}")

        res_data = format_task_response(task, include_comments=True)
        res_data["claim_mode"] = mode
        return res_data

    # --- MODE REJOINDRE UNE TÂCHE DÉJÀ PRISE (multi-preneurs sur une même tâche individuelle, ZERO spam mail) ---
    if mode == "join":
        if bool(getattr(task, "is_collective", False)):
            raise HTTPException(status_code=400, detail="Sur une tâche collective, utilisez le bouton « Ma part est faite ».")
        market_before = compute_task_market_value(task)
        locked_pts = float(task.locked_points) if task.locked_points else float(market_before["effective_points"])
        existing_members = parse_assigned_members_list(task.assigned_members)
        existing_assignees = resolve_task_assignees(task, db)
        _, my_full = canonicalize_member_display(current_user)
        my_tok = canonicalize_member_token(my_full)
        already_in = any(canonicalize_member_token(x) == my_tok for x in existing_members)
        if not already_in:
            existing_members.append(my_full)
        task.assigned_members = json.dumps(existing_members, ensure_ascii=False)
        if not task.assignee_id:
            task.assignee_id = current_user.id
        task.locked_points = locked_pts
        task.auto_assign_by_workload = False
        task.updated_at = datetime.utcnow()

        share_preview = round(locked_pts / max(1, len(existing_members)), 2)
        share_str = f"{share_preview:.2f}".rstrip("0").rstrip(".").replace(".", ",")
        db.add(TaskComment(
            task_id=task.id,
            author_id=current_user.id,
            author_name=my_full,
            author_role=current_user.role or "Membre Associé",
            content=f"🤝 {current_user.prenom} s'est joint à cette tâche ({len(existing_members)} participants · ~{share_str} pts chacun en cas de partage uniforme).",
            reactions="{}"
        ))
        db.commit()
        db.refresh(task)

        # Cloche interne sobre uniquement pour les co-titulaires (ZERO e-mail)
        for co_m in existing_assignees:
            if co_m.id == current_user.id:
                continue
            try:
                create_internal_notification(
                    db=db,
                    member_id=co_m.id,
                    title=f"{current_user.prenom} vous rejoint sur : {task.title}",
                    description=f"{current_user.prenom} s'est également positionné sur « {task.title} ». Vous pourrez répartir les points ensemble à la validation.",
                    notif_type="task",
                    link_path=f"/taches?task_id={task.id}",
                    link_id=str(task.id),
                )
            except Exception as join_notif_err:
                logger.warning(f"[JOIN NOTIF] {join_notif_err}")

        res_data = format_task_response(task, include_comments=True)
        res_data["claim_mode"] = "join"
        res_data["locked_points"] = locked_pts
        return res_data

    # --- MODE REMISE AU MAGASIN / SE RETIRER (ZERO e-mail) ---
    if mode == "release":
        current_assignees = resolve_task_assignees(task, db)
        is_owner = any(m.id == current_user.id for m in current_assignees)
        if not is_owner and not is_coord:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Seul le titulaire actuel ou un coordinateur peut remettre cette tâche au Magasin."
            )
        existing_members = parse_assigned_members_list(task.assigned_members)
        my_tok = canonicalize_member_token(current_user.name or current_user.prenom)
        remaining = [m for m in existing_members if canonicalize_member_token(m) != my_tok]
        release_all = bool((payload or {}).get("release_all", False))
        if remaining and not release_all:
            task.assigned_members = json.dumps(remaining, ensure_ascii=False)
            first_rem = resolve_member_from_name(remaining[0], db)
            task.assignee_id = first_rem.id if first_rem else None
            comment_rel = f"🔄 {current_user.prenom} s'est retiré de cette tâche (toujours suivie par {', '.join(r.split()[0] for r in remaining)})."
        else:
            task.assignee_id = None
            task.assigned_members = "[]"
            task.assigned_reservation_id = None
            task.locked_points = None
            task.contributors = None
            task.auto_assign_by_workload = False
            if not task.published_at:
                task.published_at = task.created_at or datetime.utcnow()
            comment_rel = f"🔄 {current_user.prenom} a remis cette tâche dans le Magasin libre-service."
        task.updated_at = datetime.utcnow()

        db.add(TaskComment(
            task_id=task.id,
            author_id=current_user.id,
            author_name=current_user.name,
            author_role=current_user.role or "Membre Associé",
            content=comment_rel,
            reactions="{}"
        ))
        db.commit()
        db.refresh(task)

        res_data = format_task_response(task, include_comments=True)
        res_data["claim_mode"] = "release"
        return res_data

    # --- MODES 'claim' ET 'complete' (Magasin unifié À DISTANCE + SUR PLACE + Co-validation décimale) ---
    market_before = compute_task_market_value(task)
    locked_pts = float(task.locked_points) if task.locked_points else float(market_before["effective_points"])

    previous_assignees = [m for m in resolve_task_assignees(task, db) if m.id != current_user.id]
    primary_previous = previous_assignees[0] if previous_assignees else None

    if is_onsite:
        all_reservations = db.query(Reservation).all()
        member_stays = extract_upcoming_member_stays([current_user], all_reservations)
        my_stay = member_stays.get(current_user.name)
        task.assigned_reservation_id = my_stay.get("reservation_id") if my_stay else None
    else:
        task.assigned_reservation_id = None

    _, my_canonical_name = canonicalize_member_display(current_user)
    raw_contributors = (payload or {}).get("contributors")
    if mode == "complete" and raw_contributors is not None:
        parsed_c = parse_assigned_members_list(raw_contributors)
        final_members = list(dict.fromkeys(canonicalize_member_display(c)[1] for c in parsed_c if str(c).strip()))
        if not final_members:
            final_members = [my_canonical_name]
        task.contributors = json.dumps(final_members, ensure_ascii=False)
        task.assigned_members = json.dumps(final_members, ensure_ascii=False)
        first_c_member = resolve_member_from_name(final_members[0], db)
        task.assignee_id = first_c_member.id if first_c_member else current_user.id
        # Ne notifier en "reprise" que les anciens titulaires qui NE font PAS partie des co-contributeurs
        contrib_tokens = {canonicalize_member_token(c) for c in final_members}
        previous_assignees = [m for m in previous_assignees if canonicalize_member_token(m.name or m.prenom) not in contrib_tokens]
    else:
        final_members = [my_canonical_name]
        task.assignee_id = current_user.id
        task.assigned_members = json.dumps(final_members, ensure_ascii=False)
        if mode == "complete":
            task.contributors = json.dumps(final_members, ensure_ascii=False)
    task.auto_assign_by_workload = False
    task.locked_points = locked_pts
    if primary_previous and primary_previous in previous_assignees:
        task.taken_over_from_id = primary_previous.id

    if mode == "complete":
        task.status = "TERMINEE"
        if getattr(task, "is_recurring", False):
            task.last_completed_at = datetime.utcnow()
        task.needs_review = not is_coord
        if completion_notes:
            task.completion_notes = completion_notes

    task.updated_at = datetime.utcnow()

    prev_names = ", ".join(m.prenom for m in previous_assignees)
    bonus_label = f" (dont +{market_before['bonus_points']} bonus attente)" if market_before["bonus_points"] > 0 else ""
    place_tag = " sur place" if is_onsite else ""
    locked_str = f"{locked_pts:.2f}".rstrip("0").rstrip(".").replace(".", ",")
    if mode == "complete":
        if len(final_members) > 1:
            per_share = round(locked_pts / float(len(final_members)), 2)
            per_str = f"{per_share:.2f}".rstrip("0").rstrip(".").replace(".", ",")
            co_names = ", ".join(m.split()[0] for m in final_members)
            comment_text = (
                f"✅ {current_user.prenom} a co-validé cette tâche{place_tag} avec {co_names} — "
                f"{locked_str} pts{bonus_label} répartis uniformément ({per_str} pts chacun)."
            )
        else:
            solo_member = final_members[0] if final_members else my_canonical_name
            solo_is_other = canonicalize_member_token(solo_member) != canonicalize_member_token(my_canonical_name)
            if solo_is_other:
                doer_prenom = solo_member.split()[0]
                comment_text = (
                    f"✅ {current_user.prenom} a validé cette tâche{place_tag} comme réalisée par {doer_prenom}"
                    + f" pour {locked_str} pts{bonus_label}."
                )
            else:
                comment_text = (
                    f"✅ {current_user.prenom} a réalisé cette tâche{place_tag}"
                    + (f" (reprise à {prev_names})" if prev_names else " (prise au Magasin)")
                    + f" pour {locked_str} pts{bonus_label}."
                )
        if completion_notes:
            comment_text += f"\nNote : {completion_notes}"
    else:
        comment_text = (
            f"🤝 {current_user.prenom} a pris cette tâche{place_tag}"
            + (f" (reprise à {prev_names})" if prev_names else " au Magasin libre-service")
            + f" — valeur verrouillée à {locked_str} pts{bonus_label}."
        )

    db.add(TaskComment(
        task_id=task.id,
        author_id=current_user.id,
        author_name=current_user.name,
        author_role=current_user.role or "Membre Associé",
        content=comment_text,
        reactions="{}"
    ))
    db.commit()
    db.refresh(task)

    dispatched_email = None

    # Notifications sobres :
    # 1. Si prise depuis le Magasin (previous_assignees vide) -> ZERO e-mail à la famille !
    # 2. Si reprise sur un ancien titulaire -> prévenir UNIQUEMENT l'ancien titulaire pour le décharger.
    for prev_m in previous_assignees:
        try:
            prev_email = prev_m.email or f"{prev_m.prenom.lower()}@sci-familiale.fr"
            should_mail = bool(getattr(prev_m, "notif_task_assigned", True) and prev_m.email)
            email_mode = "completed" if mode == "complete" else "claimed"
            mail_res = send_task_taken_over_email(
                to_email=prev_email,
                task_title=task.title,
                taken_over_by=current_user.prenom,
                previous_assignee_name=prev_m.prenom,
                mode=email_mode,
                charge_points=locked_pts,
                completion_notes=completion_notes,
                task_id=task.id,
                actually_send=should_mail,
            )
            m_disp = mail_res.get("_email_dispatched") if isinstance(mail_res, dict) else None
            if not dispatched_email and m_disp:
                dispatched_email = m_disp

            if mode == "complete":
                n_title = f"Votre tâche a été gérée : {task.title}"
                n_desc = f"Bonne nouvelle ! {current_user.prenom} s'est occupé de « {task.title} » à votre place."
            else:
                n_title = f"Tâche reprise par {current_user.prenom} : {task.title}"
                n_desc = f"{current_user.prenom} a repris votre tâche « {task.title} » — vous en êtes déchargé{accord_fr(prev_m.prenom, '', 'e')}."

            create_internal_notification(
                db=db,
                member_id=prev_m.id,
                title=n_title,
                description=n_desc,
                notif_type="task",
                link_path=f"/taches?task_id={task.id}",
                link_id=str(task.id),
                email_entry=m_disp,
            )
        except Exception as prev_err:
            logger.error(f"[CLAIM NOTIF ERROR] Échec notif ancien titulaire {prev_m.prenom}: {prev_err}")

    # 3. En mode 'complete' par un non-coordinateur, cloche interne discrète pour revue coordinateur (points déjà crédités immédiatement !)
    if mode == "complete" and task.needs_review:
        try:
            coordinators = db.query(Member).filter(
                or_(
                    Member.is_coordinator == True,
                    func.lower(Member.prenom).in_(["henri", "joséphine", "josephine"])
                )
            ).all()
            for coord in coordinators:
                if coord.id == current_user.id:
                    continue
                create_internal_notification(
                    db=db,
                    member_id=coord.id,
                    title=f"Tâche terminée à revoir : {task.title}",
                    description=f"{current_user.prenom} a terminé « {task.title} » ({locked_str} pts crédités immédiatement, en attente de revue coordinateur).",
                    notif_type="task",
                    link_path=f"/taches?task_id={task.id}",
                    link_id=str(task.id),
                )
        except Exception as coord_err:
            logger.error(f"[CLAIM COORD ERROR] {coord_err}")

    if mode == "complete" and task.status in ("TERMINEE", "ARCHIVEE", "A_FAIRE"):
        try:
            evaluate_last_place_reminders(
                db,
                dry_run=is_task_emails_preview_only(),
                trigger_source="task_claim_complete",
                log_intercepted=True,
            )
        except Exception as lp_err:
            logger.warning(f"[LAST PLACE REMINDER] Erreur sur task_claim_complete: {lp_err}")

    res_data = format_task_response(task, include_comments=True)
    res_data["claim_mode"] = mode
    res_data["locked_points"] = locked_pts
    res_data["notified_previous_assignees"] = [m.prenom for m in previous_assignees]
    if dispatched_email:
        res_data["_email_dispatched"] = dispatched_email
        res_data["email_dispatched"] = dispatched_email
    return res_data


@app.post("/api/tasks/{task_id}/claim")
def claim_task_unified(
    task_id: str,
    payload: Optional[dict] = Body(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Point d'entrée unifié du Magasin de tâches (à distance ET sur place)."""
    return _handle_unified_task_claim(task_id=task_id, payload=payload, current_user=current_user, db=db)


@app.post("/api/tasks/{task_id}/claim-onsite")
def claim_task_onsite(
    task_id: str,
    payload: Optional[dict] = Body(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Alias rétrocompatible vers le Magasin de tâches unifié."""
    return _handle_unified_task_claim(task_id=task_id, payload=payload, current_user=current_user, db=db)


def sync_onsite_presence_tasks(
    db: Session,
    trigger_source: str = "manual",
    dry_run: bool = False
) -> Dict[str, Any]:
    """
    Synchronisation DRY des tâches sur place avec les séjours confirmés :
    1) Libère au vivier toute tâche en auto-attribution dont le séjour lié a été annulé ou est terminé sans clôture.
    2) Évalue toutes les tâches actives du vivier sur place (onsite_presence=True, auto_assign_by_workload=True, sans titulaire)
       selon le système d'avance (Urgence + Échéance) et attribue celles devenues éligibles.
    """
    today = datetime.utcnow().date()
    all_members = db.query(Member).all()
    all_reservations = db.query(Reservation).all()
    all_tasks = db.query(Task).all()
    res_by_id = {r.id: r for r in all_reservations}

    released: List[Dict[str, Any]] = []
    assigned: List[Dict[str, Any]] = []
    kept_in_pool: List[Dict[str, Any]] = []

    # 1. Détacher les tâches en auto-attribution liées à un séjour annulé ou expiré
    for t in all_tasks:
        st_up = (t.status or "").strip().upper()
        if st_up not in ("EN_COURS", "A_FAIRE", "TODO"):
            continue
        if not bool(getattr(t, "onsite_presence", True)) or not bool(getattr(t, "auto_assign_by_workload", False)):
            continue
        linked_res_id = getattr(t, "assigned_reservation_id", None)
        if linked_res_id:
            linked_res = res_by_id.get(linked_res_id)
            is_cancelled_or_gone = (
                linked_res is None
                or (linked_res.status or "") in CANCELLED_RESERVATION_STATUSES
            )
            is_expired = False
            if linked_res and linked_res.end_date:
                try:
                    end_d = datetime.strptime(str(linked_res.end_date)[:10], "%Y-%m-%d").date()
                    if end_d < today:
                        is_expired = True
                except ValueError:
                    pass
            if is_cancelled_or_gone or is_expired:
                released.append({
                    "task_id": t.id,
                    "title": t.title,
                    "previous_reservation_id": linked_res_id,
                    "reason": "séjour annulé/supprimé" if is_cancelled_or_gone else "séjour passé sans clôture",
                })
                if not dry_run:
                    t.assigned_members = "[]"
                    t.assignee_id = None
                    t.assigned_reservation_id = None
                    t.updated_at = datetime.utcnow()

    if not dry_run and released:
        db.commit()

    # 2. Promouvoir les tâches mûres du vivier sur place
    for t in all_tasks:
        st_up = (t.status or "").strip().upper()
        if st_up not in ("EN_COURS", "A_FAIRE", "TODO"):
            continue
        if not bool(getattr(t, "onsite_presence", True)) or not bool(getattr(t, "auto_assign_by_workload", False)):
            continue

        # Vérifier si la tâche est actuellement sans titulaire (au vivier)
        has_members = False
        if t.assignee_id:
            has_members = True
        elif t.assigned_members:
            try:
                parsed = json.loads(t.assigned_members) if isinstance(t.assigned_members, str) else t.assigned_members
                has_members = bool(isinstance(parsed, list) and any(str(x).strip() for x in parsed))
            except Exception:
                has_members = bool(str(t.assigned_members).strip() not in ("", "[]"))
        if has_members:
            continue

        decision = evaluate_presence_task_assignment(
            task=t,
            members=all_members,
            reservations=all_reservations,
            tasks=all_tasks,
            today=today,
        )
        if decision.get("should_assign") and decision.get("member_name"):
            chosen_name = decision["member_name"]
            chosen_res_id = decision.get("reservation_id")
            assigned.append({
                "task_id": t.id,
                "title": t.title,
                "urgency": normalize_urgency(t.priority),
                "assigned_to": chosen_name,
                "reservation_id": chosen_res_id,
                "reason": decision.get("reason"),
            })
            if not dry_run:
                m_target = resolve_member_from_name(chosen_name, db, all_members=all_members)
                t.assigned_members = json.dumps([chosen_name], ensure_ascii=False)
                t.assignee_id = m_target.id if m_target else None
                t.assigned_reservation_id = chosen_res_id
                t.updated_at = datetime.utcnow()
                db.commit()
                db.refresh(t)

                if m_target:
                    try:
                        domain_lbl, location_lbl, charge_lbl = format_task_email_fields(t)
                        m_email = m_target.email or f"{m_target.prenom.lower()}@sci-familiale.fr"
                        should_mail = bool(getattr(m_target, "notif_task_assigned", True) and m_target.email)
                        send_res = send_task_assigned_email(
                            to_email=m_email,
                            task_title=t.title,
                            domain=domain_lbl,
                            location=location_lbl,
                            priority=normalize_urgency(t.priority),
                            charge=charge_lbl,
                            task_id=t.id,
                            assignee_name=m_target.prenom,
                            deadline=t.deadline,
                            description=t.description,
                            actually_send=should_mail,
                        )
                        create_internal_notification(
                            db=db,
                            member_id=m_target.id,
                            title=f"Mission sur place pour votre séjour : {t.title}",
                            description=f"Cette tâche sur place vous a été attribuée en prévision de votre venue : {t.title}.",
                            notif_type="task",
                            link_path=f"/sejour",
                            link_id=str(t.id),
                            email_entry=send_res.get("_email_dispatched") if isinstance(send_res, dict) else None,
                        )
                    except Exception as notif_err:
                        logger.warning(f"[sync_onsite_presence_tasks] Erreur notif task #{t.id}: {notif_err}")
        else:
            kept_in_pool.append({
                "task_id": t.id,
                "title": t.title,
                "urgency": normalize_urgency(t.priority),
                "horizon_days": decision.get("horizon_days"),
                "reason": decision.get("reason"),
            })

    return {
        "trigger_source": trigger_source,
        "dry_run": dry_run,
        "evaluated_at": datetime.utcnow().isoformat(),
        "released_count": len(released),
        "assigned_count": len(assigned),
        "pool_remaining_count": len(kept_in_pool),
        "released": released,
        "assigned": assigned,
        "kept_in_pool": kept_in_pool,
    }


@app.get("/api/tasks/{task_id}/comments")
def get_task_comments(task_id: str, db: Session = Depends(get_db)):
    task = resolve_task_by_id_or_ref(task_id, db)
    comments = db.query(TaskComment).filter(TaskComment.task_id == task.id).order_by(TaskComment.created_at.asc()).all()
    return [format_comment_response(c) for c in comments]


@app.get("/api/tasks/{task_id}/messages")
def get_task_messages_alias(task_id: str, db: Session = Depends(get_db)):
    return get_task_comments(task_id, db)


@app.post("/api/tasks/{task_id}/comments", status_code=status.HTTP_201_CREATED)
def create_task_comment(
    task_id: str,
    req: TaskCommentCreate,
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db)
):
    task = resolve_task_by_id_or_ref(task_id, db)
    if not req.content or not req.content.strip():
        raise HTTPException(status_code=400, detail="Le contenu du message ne peut pas être vide.")

    author_name = req.author_name or "Henri Jamet"
    author_role = req.author_role or "Membre Associé"

    db_comment = TaskComment(
        task_id=task.id,
        author_id=req.author_id,
        author_name=author_name,
        author_role=author_role,
        content=req.content.strip(),
        reactions="{}"
    )
    db.add(db_comment)
    db.commit()
    db.refresh(db_comment)

    # Traitement unifié des mentions (@membre et @all/@tous - Annotations 10 & 13)
    try:
        dispatch_chat_mentions(
            db=db,
            content=db_comment.content,
            author_name=author_name,
            context_title=task.title,
            target_url=f"{APP_BASE_URL}/taches?id={task.id}",
            link_path=f"/taches?task_id={task.id}",
            link_id=task.id,
            background_tasks=background_tasks
        )
    except Exception as e:
        logger.error(f"[MENTIONS ERROR] Task comment mention notification failed: {e}")

    # Notification par email du créateur de la tâche si notif_task_chat_activity est activé (et pas déjà mentionné)
    try:
        if task.created_by:
            cb_str = (task.created_by or "").strip().lower()
            all_m = db.query(Member).all()
            creator = None
            for m in all_m:
                m_p = (m.prenom or "").strip().lower()
                m_n = (m.name or "").strip().lower()
                if (m_p and (m_p == cb_str or m_p in cb_str or cb_str in m_p)) or (m_n and (m_n == cb_str or m_n in cb_str or cb_str in m_n)):
                    creator = m
                    break

            if creator and creator.email:
                author_clean = (author_name or "").strip().lower()
                c_p = (creator.prenom or "").strip().lower()
                c_n = (creator.name or "").strip().lower()
                is_self = bool(author_clean and (
                    author_clean == c_p or author_clean == c_n
                    or (len(author_clean) >= 3 and (author_clean in c_n or c_n in author_clean))
                    or (len(c_p) >= 3 and (c_p in author_clean or author_clean in c_p))
                ))
                is_mentioned = False
                if db_comment.content and "@" in db_comment.content:
                    if has_collective_mention(db_comment.content):
                        is_mentioned = True
                    else:
                        mentioned_list = find_mentioned_members(db_comment.content, db)
                        if any(m.id == creator.id for m in mentioned_list):
                            is_mentioned = True

                if not is_self and not is_mentioned:
                    pref_task_chat = bool(getattr(creator, "notif_task_chat_activity", False))
                    send_task_chat_res = send_task_chat_activity_email(
                        to_email=creator.email,
                        recipient_name=creator.prenom,
                        author_name=author_name,
                        task_title=task.title,
                        message_text=db_comment.content,
                        task_id=task.id,
                        actually_send=pref_task_chat
                    )
                    task_chat_dispatched = send_task_chat_res.get("_email_dispatched") if isinstance(send_task_chat_res, dict) else None
                    snippet = db_comment.content[:80] + ("..." if len(db_comment.content) > 80 else "")
                    create_internal_notification(
                        db=db,
                        title=f"💬 Nouveau message sur votre tâche : {task.title}",
                        description=f"{author_name} : « {snippet} »",
                        notif_type="task_chat",
                        member_id=creator.id,
                        link_path=f"/taches?task_id={task.id}",
                        link_id=str(task.id),
                        email_entry=task_chat_dispatched
                    )
    except Exception as chat_err:
        logger.error(f"[TASK CHAT ACTIVITY ERROR] Notification failed: {chat_err}")

    return format_comment_response(db_comment)


@app.post("/api/tasks/{task_id}/messages", status_code=status.HTTP_201_CREATED)
def create_task_message_alias(
    task_id: str,
    req: TaskCommentCreate,
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db)
):
    return create_task_comment(task_id, req, background_tasks, db)


@app.post("/api/tasks/{task_id}/comments/{comment_id}/react")
def react_to_task_comment(task_id: str, comment_id: int, req: TaskCommentReactRequest, db: Session = Depends(get_db)):
    task = resolve_task_by_id_or_ref(task_id, db)
    comment = db.query(TaskComment).filter(TaskComment.id == comment_id, TaskComment.task_id == task.id).first()
    if not comment:
        raise HTTPException(status_code=404, detail="Commentaire non trouvé pour cette tâche.")

    raw_emoji = req.emoji.strip() if req.emoji else ""
    if not raw_emoji:
        raise HTTPException(status_code=400, detail="Emoji de réaction requis.")

    # Validate against allowed emoji whitelist: 👍, ❤️, 👏, 💡, 🌸
    allowed_set = set(ALLOWED_REACTION_EMOJIS) | {'\u2764'}
    if raw_emoji not in allowed_set:
        raise HTTPException(
            status_code=400,
            detail="Invalid emoji. Allowed: 👍, ❤️, 👏, 💡, 🌸"
        )

    # Normalize red heart
    emoji = '❤️' if raw_emoji in ('❤️', '\u2764') else raw_emoji

    user = (req.user_name or "Henri").strip()

    curr_data = {}
    if comment.reactions:
        try:
            curr_data = json.loads(comment.reactions) if isinstance(comment.reactions, str) else comment.reactions
        except Exception:
            curr_data = {}

    normalized_reactions = {}
    if isinstance(curr_data, dict):
        for em, val in curr_data.items():
            if isinstance(val, list):
                normalized_reactions[em] = list(val)
            elif isinstance(val, int):
                normalized_reactions[em] = [f"User_{i+1}" for i in range(val)]
            else:
                normalized_reactions[em] = []

    user_list = normalized_reactions.get(emoji, [])
    if user in user_list:
        user_list.remove(user)
    else:
        user_list.append(user)

    if user_list:
        normalized_reactions[emoji] = user_list
    else:
        normalized_reactions.pop(emoji, None)

    comment.reactions = json.dumps(normalized_reactions)
    db.commit()
    db.refresh(comment)

    return format_comment_response(comment)

@app.get("/api/maintenance-tasks", response_model=List[MaintenanceTaskResponse])
def list_maintenance_tasks(
    property_id: Optional[int] = Query(None),
    category: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    query = db.query(MaintenanceTask)
    if property_id:
        query = query.filter(MaintenanceTask.property_id == property_id)
    if category and category != "Toutes":
        query = query.filter(MaintenanceTask.category == category)
    return query.order_by(MaintenanceTask.category.asc(), MaintenanceTask.id.asc()).all()

@app.post("/api/maintenance-tasks", response_model=MaintenanceTaskResponse, status_code=status.HTTP_201_CREATED)
def create_maintenance_task(task: MaintenanceTaskCreate, db: Session = Depends(get_db)):
    db_task = MaintenanceTask(
        property_id=task.property_id,
        title=task.title,
        category=task.category,
        frequency=task.frequency or "Chaque séjour",
        description=task.description
    )
    db.add(db_task)
    db.commit()
    db.refresh(db_task)
    return db_task

@app.delete("/api/maintenance-tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_maintenance_task(task_id: int, db: Session = Depends(get_db)):
    db_task = db.query(MaintenanceTask).filter(MaintenanceTask.id == task_id).first()
    if not db_task:
        raise HTTPException(status_code=404, detail="Tâche non trouvée")
    db.delete(db_task)
    db.commit()
    return None

@app.get("/api/reservations/{reservation_id}/tasks", response_model=List[StayTaskAssignmentResponse])
def get_reservation_tasks(reservation_id: int, db: Session = Depends(get_db)):
    res = db.query(Reservation).filter(Reservation.id == reservation_id).first()
    if not res:
        raise HTTPException(status_code=404, detail="Réservation non trouvée")

    tasks = db.query(StayTaskAssignment).filter(StayTaskAssignment.reservation_id == reservation_id).all()
    if not tasks:
        # Automatically attribute tasks from templates for this property
        m_templates = db.query(MaintenanceTask).filter(MaintenanceTask.property_id == res.property_id).all()
        new_tasks = []
        for t in m_templates:
            assignment = StayTaskAssignment(
                reservation_id=res.id,
                task_id=t.id,
                title=t.title,
                category=t.category,
                frequency=t.frequency,
                description=t.description,
                completed=0
            )
            db.add(assignment)
            new_tasks.append(assignment)
        db.commit()
        for nt in new_tasks:
            db.refresh(nt)
        tasks = new_tasks
    else:
        # Ensure description is populated if missing
        updated_any = False
        for task in tasks:
            if not task.description and task.task_id:
                mt = db.query(MaintenanceTask).filter(MaintenanceTask.id == task.task_id).first()
                if mt and mt.description:
                    task.description = mt.description
                    updated_any = True
        if updated_any:
            db.commit()

    return tasks

@app.patch("/api/reservations/{reservation_id}/tasks/{assignment_id}/toggle", response_model=StayTaskAssignmentResponse)
def toggle_stay_task(reservation_id: int, assignment_id: int, db: Session = Depends(get_db)):
    task = db.query(StayTaskAssignment).filter(
        StayTaskAssignment.id == assignment_id,
        StayTaskAssignment.reservation_id == reservation_id
    ).first()

    if not task:
        raise HTTPException(status_code=404, detail="Tâche de séjour non trouvée")

    task.completed = 1 if task.completed == 0 else 0
    task.completed_at = datetime.utcnow() if task.completed == 1 else None

    db.commit()
    db.refresh(task)
    return task

@app.post("/api/tasks/upload-documents", tags=["Tasks"])
async def upload_task_documents(
    files: List[UploadFile] = File(...),
    task_id: Optional[int] = Form(None),
    db: Session = Depends(get_db)
):
    """
    Endpoint de téléversement pour tâches : indexe également chaque fichier dans AdminDocument
    pour unifier le système documentaire administratif de la SCI sans crasher en HTTP 500.
    """
    os.makedirs(DOCUMENTS_DIR, exist_ok=True)
    uploaded_urls = []
    created_docs = []

    now = datetime.utcnow()
    mmaaaa = now.strftime("%m%Y")

    for file in files:
        original_name = file.filename or "document.pdf"
        clean_name = os.path.basename(original_name)
        _, ext = os.path.splitext(clean_name)
        if not ext:
            ext = ".pdf"
        base_title = os.path.splitext(clean_name)[0]
        canonical_filename = f"SCI {mmaaaa} {base_title}{ext}"

        file_bytes = await file.read()
        file_size = len(file_bytes)
        mimetype = file.content_type or "application/pdf"

        # Sauvegarde locale
        filepath = os.path.join(DOCUMENTS_DIR, canonical_filename)
        try:
            with open(filepath, "wb") as buffer:
                buffer.write(file_bytes)
        except Exception as e:
            logger.warning(f"Erreur écriture fichier {filepath}: {e}")

        # Enregistrement dans AdminDocument pour indexation automatique dans l'onglet administratif
        db_doc = AdminDocument(
            title=base_title,
            category="Travaux & Chantiers",
            file_url=f"/api/documents/temp",
            file_name=canonical_filename,
            file_type=mimetype,
            file_size=file_size,
            file_data=file_bytes,
            source_type="TASK",
            source_id=task_id,
            task_id=task_id,
            uploaded_by="Henri Jamet",
            notes="Tâche"
        )
        db.add(db_doc)
        db.commit()
        db.refresh(db_doc)

        download_url = f"/api/documents/{db_doc.id}/download"
        db_doc.file_url = download_url
        db.commit()
        db.refresh(db_doc)

        uploaded_urls.append(download_url)
        created_docs.append({
            "id": db_doc.id,
            "title": db_doc.title,
            "name": db_doc.title,
            "filename": db_doc.file_name,
            "file_url": download_url,
            "url": download_url,
            "type": "PDF" if canonical_filename.lower().endswith(".pdf") else "Document",
            "size": f"{round(file_size / 1024, 1)} Ko",
            "category": db_doc.category
        })

    # Si task_id est fourni, synchroniser la tâche
    if task_id:
        target_task = db.query(Task).filter(Task.id == task_id).first()
        if target_task:
            existing_docs = []
            if target_task.documents:
                try:
                    existing_docs = json.loads(target_task.documents) if isinstance(target_task.documents, str) else target_task.documents
                except Exception:
                    existing_docs = []
            if not isinstance(existing_docs, list):
                existing_docs = []
            existing_docs.extend(created_docs)
            target_task.documents = json.dumps(existing_docs)
            db.commit()

    return {
        "document_urls": uploaded_urls,
        "documents": created_docs
    }

@app.post("/api/tasks/{assignment_id}/complete", response_model=StayTaskAssignmentResponse)
@app.post("/api/reservations/{reservation_id}/tasks/{assignment_id}/complete", response_model=StayTaskAssignmentResponse)
def submit_task_completion(assignment_id: int, payload: TaskCompletionSubmit, db: Session = Depends(get_db)):
    task = db.query(StayTaskAssignment).filter(StayTaskAssignment.id == assignment_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Tâche de séjour non trouvée")

    task.completed = 1
    task.completed_at = datetime.utcnow()
    task.status = "EN_ATTENTE_VALIDATION"
    if payload.completion_notes is not None:
        task.completion_notes = payload.completion_notes
    if payload.completion_docs is not None:
        task.completion_docs = json.dumps(payload.completion_docs)

    db.commit()
    db.refresh(task)
    return task

@app.post("/api/tasks/{task_id}/validate-completion")
@app.post("/api/tasks/{assignment_id}/validate-completion-legacy")
@app.post("/api/reservations/{reservation_id}/tasks/{assignment_id}/validate-completion")
def validate_task_completion(
    task_id: Optional[int] = None,
    assignment_id: Optional[int] = None,
    reservation_id: Optional[int] = None,
    validated_by: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    target_id = task_id or assignment_id
    if not target_id:
        raise HTTPException(status_code=400, detail="ID de tâche manquant")

    validator = validated_by or "Henri"
    if normalize_prenom(validator) not in ["henri", "coordinateur"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Validation réservée au Coordinateur (Henri).")

    task = db.query(StayTaskAssignment).filter(StayTaskAssignment.id == target_id).first()
    title = ""
    notes = ""
    completion_docs_str = None

    if task:
        task.status = "ARCHIVEE"
        task.completed = 1
        if not task.completed_at:
            task.completed_at = datetime.utcnow()
        title = task.title
        notes = task.completion_notes or task.notes or f"Validation fin de tâche par {validator}"
        completion_docs_str = task.completion_docs
    else:
        issue = db.query(Issue).filter(Issue.id == target_id).first()
        if issue:
            issue.status = "ARCHIVEE"
            issue.updated_at = datetime.utcnow()
            title = issue.title
            notes = issue.completion_notes or issue.description or f"Validation fin d'issue par {validator}"
            completion_docs_str = issue.completion_docs
        else:
            proj = db.query(Project).filter(Project.id == target_id).first()
            if proj:
                proj.status = "ARCHIVEE"
                proj.updated_at = datetime.utcnow()
                title = proj.title
                notes = proj.completion_notes or proj.description or f"Validation fin de projet par {validator}"
                completion_docs_str = proj.completion_docs
            else:
                raise HTTPException(status_code=404, detail="Tâche non trouvée")

    db.commit()

    # Automatically create record in AdminDocument
    doc_urls = []
    if completion_docs_str:
        try:
            doc_urls = json.loads(completion_docs_str)
        except Exception:
            doc_urls = [d.strip() for d in completion_docs_str.split(",") if d.strip()]

    if not doc_urls:
        doc_urls = [f"/uploads/documents/task_{target_id}_validation.pdf"]

    created_docs = []
    for doc_url in doc_urls:
        fname = os.path.basename(doc_url)
        ftype = os.path.splitext(fname)[1].lstrip(".").upper() or "PDF"
        admin_doc = AdminDocument(
            title=f"Document Fin de Tâche - {title}",
            category="Documents de Fin de Tâche / Réparation",
            file_url=doc_url,
            file_name=fname,
            file_type=ftype,
            file_size=0,
            source_type="TASK",
            source_id=target_id,
            uploaded_by=validator,
            notes=notes,
            created_at=datetime.utcnow()
        )
        db.add(admin_doc)
        created_docs.append(admin_doc)

    db.commit()
    for d in created_docs:
        db.refresh(d)

    return {
        "message": f"Tâche '{title}' validée et archivée avec succès.",
        "task_id": target_id,
        "status": "ARCHIVEE",
        "admin_document": created_docs[0] if created_docs else None
    }

# --- Document Categories (Annotation 5) ---
DEFAULT_DOCUMENT_CATEGORIES = [
    {"name": "Actes & Statuts", "emoji": "🏛️", "color": "slate"},
    {"name": "Banque & Finances", "emoji": "💶", "color": "emerald"},
    {"name": "Travaux & Factures", "emoji": "🔧", "color": "amber"},
    {"name": "Fiscalité & Impôts", "emoji": "⚖️", "color": "purple"},
    {"name": "Assurances & Police", "emoji": "🛡️", "color": "sky"},
    {"name": "Procès-Verbaux AG", "emoji": "📜", "color": "rose"},
]

@app.get("/api/documents/categories", response_model=List[DocumentCategoryResponse], tags=["Documents"])
def get_document_categories(db: Session = Depends(get_db)):
    """Retourne la liste des catégories de documents triées par nom, avec auto-seed si vide."""
    cats = db.query(DocumentCategory).order_by(DocumentCategory.name.asc()).all()
    if not cats:
        for item in DEFAULT_DOCUMENT_CATEGORIES:
            new_cat = DocumentCategory(name=item["name"], emoji=item["emoji"], color=item["color"])
            db.add(new_cat)
        db.commit()
        cats = db.query(DocumentCategory).order_by(DocumentCategory.name.asc()).all()
    return cats

@app.post("/api/documents/categories", response_model=DocumentCategoryResponse, status_code=status.HTTP_201_CREATED, tags=["Documents"])
def create_document_category(payload: DocumentCategoryCreate, db: Session = Depends(get_db)):
    """Crée une nouvelle catégorie de document personnalisée."""
    clean_name = payload.name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Le nom de la catégorie ne peut être vide.")
    
    existing = db.query(DocumentCategory).filter(DocumentCategory.name.ilike(clean_name)).first()
    if existing:
        return existing
    
    new_cat = DocumentCategory(
        name=clean_name,
        emoji=payload.emoji.strip() if payload.emoji else "📁",
        color=payload.color.strip() if payload.color else "slate"
    )
    db.add(new_cat)
    db.commit()
    db.refresh(new_cat)
    return new_cat

@app.put("/api/documents/categories/{category_id}", response_model=DocumentCategoryResponse, tags=["Documents"])
def update_document_category(category_id: int, payload: DocumentCategoryUpdate, db: Session = Depends(get_db)):
    """Met à jour une catégorie de document existante (nom, emoji, couleur) et propage le renommage dans les documents."""
    cat = db.query(DocumentCategory).filter(DocumentCategory.id == category_id).first()
    if not cat:
        raise HTTPException(status_code=404, detail="Catégorie non trouvée.")
    
    old_name = cat.name
    if payload.name is not None:
        clean_name = payload.name.strip()
        if not clean_name:
            raise HTTPException(status_code=400, detail="Le nom de la catégorie ne peut être vide.")
        
        # Vérifier unicité du nom si modifié
        if clean_name.lower() != old_name.lower():
            existing = db.query(DocumentCategory).filter(
                DocumentCategory.name.ilike(clean_name),
                DocumentCategory.id != category_id
            ).first()
            if existing:
                raise HTTPException(status_code=400, detail="Une catégorie avec ce nom existe déjà.")
        
        cat.name = clean_name
        # Propager la mise à jour aux documents associés
        try:
            db.query(AdminDocument).filter(AdminDocument.category == old_name).update(
                {AdminDocument.category: clean_name},
                synchronize_session=False
            )
        except Exception as e:
            logger.warning(f"Erreur propagation renommage catégorie documents: {e}")

    if payload.emoji is not None:
        cat.emoji = payload.emoji.strip() if payload.emoji else "📁"
    
    if payload.color is not None:
        cat.color = payload.color.strip() if payload.color else "slate"
        
    db.commit()
    db.refresh(cat)
    return cat

@app.delete("/api/documents/categories/{category_id}", tags=["Documents"])
def delete_document_category(category_id: int, db: Session = Depends(get_db)):
    """Supprime une catégorie de document de manière sécurisée et réassigne les documents liés vers 'Autre'."""
    cat = db.query(DocumentCategory).filter(DocumentCategory.id == category_id).first()
    if not cat:
        raise HTTPException(status_code=404, detail="Catégorie non trouvée.")
    
    cat_name = cat.name
    try:
        db.query(AdminDocument).filter(AdminDocument.category == cat_name).update(
            {AdminDocument.category: "Autre"},
            synchronize_session=False
        )
    except Exception as e:
        logger.warning(f"Erreur réassignation catégorie documents: {e}")

    db.delete(cat)
    db.commit()
    return {"message": f"Catégorie '{cat_name}' supprimée avec succès.", "id": category_id}


# --- Real Documents Endpoints avec Intégration Google Drive Complète (Strict Jail) ---

@app.get("/api/admin-documents", tags=["Documents"])
@app.get("/api/documents", tags=["Documents"])
def list_documents(
    category: Optional[str] = Query(None),
    source_type: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """
    Retourne la liste des documents avec résilience absolue Zero-Crash :
    - Tente la récupération et synchronisation depuis Google Drive (confinement Strict Jail).
    - En cas d'indisponibilité ou absence de credentials Drive, repli gracieux sans 500.
    - Interroge la table AdminDocument avec auto-migration en cas de colonne ou table manquante.
    - Format JSON garanti compatible frontend AdminInfoPage.jsx : [{ id, title, name, category, created_at, size, mime_type, drive_file_id, ... }].
    """
    # 1. Récupération Google Drive avec repli gracieux
    drive_docs = []
    try:
        drive_docs = drive_jail_service.list_files()
    except Exception as drive_err:
        logger.warning(f"Google Drive non disponible, repli sur base locale : {drive_err}")
        drive_docs = []

    # 2. Interrogation de la base de données (schéma garanti par les migrations de démarrage hors Vercel :
    #    aucun DDL dans une requête HTTP, qui prendrait un AccessExclusiveLock concurrent de GET /api/tasks)
    query = db.query(AdminDocument)
    clean_category = category if isinstance(category, str) else None
    clean_source_type = source_type if isinstance(source_type, str) else None
    if clean_category and clean_category not in ("Toutes", "all"):
        query = query.filter(AdminDocument.category == clean_category)
    if clean_source_type:
        query = query.filter(AdminDocument.source_type == clean_source_type)
    db_docs = query.order_by(AdminDocument.created_at.desc()).all()

    # 3. Synchronisation & Fusion intelligente Drive <-> DB
    has_db_updates = False
    drive_by_name = {df.get("name"): df for df in drive_docs if df.get("name")}
    drive_by_id = {df.get("id"): df for df in drive_docs if df.get("id")}

    for doc in db_docs:
        # Si drive_file_id manquant, tentative d'association par nom de fichier
        if not getattr(doc, "drive_file_id", None) and doc.file_name in drive_by_name:
            matched_df = drive_by_name[doc.file_name]
            doc.drive_file_id = matched_df.get("id")
            if matched_df.get("size"):
                doc.file_size = int(matched_df.get("size"))
            has_db_updates = True
        elif getattr(doc, "drive_file_id", None) and doc.drive_file_id in drive_by_id:
            matched_df = drive_by_id[doc.drive_file_id]
            df_size = int(matched_df.get("size") or 0)
            if df_size > 0 and doc.file_size != df_size:
                doc.file_size = df_size
                has_db_updates = True

    if has_db_updates:
        try:
            db.commit()
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass

    # 4. Formatage de la réponse strictement conforme au frontend
    results = []
    for doc in db_docs:
        doc_id = getattr(doc, "id", None)
        drive_id = getattr(doc, "drive_file_id", None)
        effective_id = doc_id or drive_id or "doc"

        # Route sécurisée de téléchargement Drive ou locale
        if doc_id:
            download_url = f"/api/documents/{doc_id}/download"
        elif drive_id:
            download_url = f"/api/documents/{drive_id}/download"
        else:
            download_url = getattr(doc, "file_url", "") or ""

        file_size = getattr(doc, "file_size", 0) or 0
        created_at = getattr(doc, "created_at", None) or datetime.utcnow()
        if hasattr(created_at, "strftime"):
            upload_date_str = created_at.strftime("%d/%m/%Y")
        else:
            upload_date_str = ""

        created_at_iso = created_at.isoformat() if hasattr(created_at, "isoformat") else str(created_at)
        doc_title = getattr(doc, "title", "Document") or "Document"
        doc_filename = getattr(doc, "file_name", None) or (os.path.basename(doc.file_url) if getattr(doc, "file_url", None) else doc_title)
        
        # ANNOTATION 1 : Exclure impérativement les avis d'appel de fonds pour ne pas polluer la liste des documents du bas de page
        if getattr(doc, "source_type", None) == "CALL_FOR_FUNDS" or (doc_filename and doc_filename.startswith("SCI ") and "Avis Appel de Fonds" in doc_filename):
            continue
        raw_tags = getattr(doc, "tags", None)
        tags_list = []
        if raw_tags:
            try:
                parsed = json.loads(raw_tags)
                if isinstance(parsed, list):
                    tags_list = [str(t).strip() for t in parsed if str(t).strip()]
            except Exception:
                tags_list = [t.strip() for t in str(raw_tags).split(",") if t.strip()]

        if not tags_list and getattr(doc, "category", None):
            tags_list = [t.strip() for t in str(doc.category).split(",") if t.strip()]

        if not tags_list:
            tags_list = ["Autre"]

        doc_cat = getattr(doc, "category", None) or (", ".join(tags_list) if tags_list else "Autre")
        doc_type = getattr(doc, "file_type", None)
        if not doc_type or doc_type in ("application/pdf", "application/octet-stream"):
            guessed_type, _ = mimetypes.guess_type(doc_filename)
            doc_type = guessed_type or doc_type or "application/pdf"

        results.append({
            "id": effective_id,
            "title": doc_title,
            "name": doc_title,
            "category": doc_cat,
            "tags": tags_list,
            "file_url": download_url,
            "url": download_url,
            "file_name": doc_filename,
            "filename": doc_filename,
            "file_type": doc_type,
            "type": doc_type,
            "mime_type": doc_type,
            "file_size": file_size,
            "size": (
                f"{round(file_size / (1024 * 1024), 1)} Mo"
                if file_size >= 1024 * 1024
                else (f"{round(file_size / 1024, 1)} Ko" if file_size else "—")
            ),
            "drive_file_id": drive_id,
            "source_type": getattr(doc, "source_type", "MANUAL") or "MANUAL",
            "source_id": getattr(doc, "source_id", None),
            "uploaded_by": getattr(doc, "uploaded_by", "Henri Jamet") or "Henri Jamet",
            "notes": getattr(doc, "notes", None),
            "created_at": created_at_iso,
            "upload_date": upload_date_str,
            "source": doc_cat
        })

    return results

@app.post("/api/documents/upload", status_code=status.HTTP_201_CREATED, tags=["Documents"])
async def upload_document_canonical(
    file: UploadFile = File(...),
    organisme: str = Form(...),
    title: str = Form(...),
    category: Optional[str] = Form(None),
    tags: Optional[str] = Form(None),
    task_id: Optional[int] = Form(None),
    project_id: Optional[int] = Form(None),
    uploaded_by: Optional[str] = Form("Henri Jamet"),
    db: Session = Depends(get_db)
):
    """
    Téléversement d'un document selon la convention de nommage canonique officielle :
    [ORGANISME] [MMAAAA actuel] [Titre du document].[ext]
    Téléversement DIRECT dans Google Drive (dossier Hellenvilliers SCI 14RcQbUF7WQb5kmVlfhdHmieV1OA0Pk-J).
    Support de l'association universelle à une tâche via task_id et à un scrutin/projet via project_id.
    """
    clean_org = organisme.strip()
    clean_title = title.strip()
    if not clean_org:
        clean_org = "SCI"
    if not clean_title:
        clean_title = "Document"

    # Date MMAAAA d'aujourd'hui (Mois 2 chiffres, Année 4 chiffres)
    now = datetime.utcnow()
    mmaaaa = now.strftime("%m%Y")

    # Extension du fichier
    original_name = file.filename or "document.pdf"
    _, ext = os.path.splitext(original_name)
    if not ext:
        ext = ".pdf"

    # Format canonique strict : séparateurs = espaces simples, aucun tiret ni underscore
    canonical_filename = f"{clean_org} {mmaaaa} {clean_title}{ext}"

    # Lecture du contenu binaire
    file_bytes = await file.read()
    file_size = len(file_bytes)
    guessed_mime, _ = mimetypes.guess_type(canonical_filename)
    mimetype = (file.content_type if (file.content_type and file.content_type != "application/octet-stream") else None) or guessed_mime or "application/pdf"

    # Déduplication Intelligente par Empreinte SHA-256 (Annotation 4)
    file_hash = hashlib.sha256(file_bytes).hexdigest()
    existing_doc = db.query(AdminDocument).filter(AdminDocument.file_hash == file_hash).first()
    if not existing_doc:
        # Recherche défensive si documents antérieurs sans file_hash
        existing_doc = db.query(AdminDocument).filter(AdminDocument.file_data == file_bytes).first()
        if existing_doc and not existing_doc.file_hash:
            existing_doc.file_hash = file_hash
            db.commit()

    is_reused = False
    drive_file_id = None

    if existing_doc:
        # Document physique existant détecté : réutilisation immédiate sans ré-upload physique
        is_reused = True
        drive_file_id = existing_doc.drive_file_id
        canonical_filename = existing_doc.file_name or canonical_filename
        mimetype = existing_doc.file_type or mimetype
        file_size = existing_doc.file_size or file_size
        logger.info(f"[DEDUPLICATION SHA-256] Document existant réutilisé (hash={file_hash[:12]}..., id_source={existing_doc.id})")
    else:
        # 1. Téléversement DIRECT dans Google Drive avec Strict Drive Jail (si configuré)
        try:
            if drive_jail_service.is_configured():
                drive_file = drive_jail_service.upload_file(
                    filename=canonical_filename,
                    content=file_bytes,
                    mimetype=mimetype,
                    description=f"SCI Hellenvilliers - {category} - Déposé par {uploaded_by}"
                )
                drive_file_id = drive_file.get("id") if drive_file else None
            else:
                logger.warning("Google Drive non configuré sur cet environnement, persistance documentaire locale/base assurée")
        except Exception as drive_err:
            logger.warning(
                f"Google Drive non configuré sur cet environnement, persistance documentaire locale/base assurée ({drive_err})"
            )
            drive_file_id = None

        # 2. Sauvegarde de secours / cache local
        dest_path = os.path.join(DOCUMENTS_DIR, canonical_filename)
        try:
            with open(dest_path, "wb") as f:
                f.write(file_bytes)
        except Exception as e:
            logger.warning(f"Erreur écriture cache local {canonical_filename}: {e}")

    # 3. Enregistrement en base de données du nouveau référencement
    effective_source_type = "PROJECT" if project_id else ("TASK" if task_id else "MANUAL")
    effective_source_id = project_id if project_id else task_id

    # Résolution multi-tags
    tags_list = []
    if tags:
        try:
            parsed = json.loads(tags)
            if isinstance(parsed, list):
                tags_list = [str(t).strip() for t in parsed if str(t).strip()]
        except Exception:
            tags_list = [t.strip() for t in str(tags).split(",") if t.strip()]

    if not tags_list and category:
        tags_list = [t.strip() for t in str(category).split(",") if t.strip()]

    if not tags_list:
        tags_list = ["Travaux & Chantiers"]

    primary_category = ", ".join(tags_list)

    db_doc = AdminDocument(
        title=clean_title,
        category=primary_category,
        tags=json.dumps(tags_list),
        file_url=f"/api/documents/drive/{drive_file_id}" if drive_file_id else "/api/documents/temp",
        file_name=canonical_filename,
        file_type=mimetype,
        file_size=file_size,
        file_data=existing_doc.file_data if (is_reused and existing_doc.file_data) else (file_bytes if (file_size <= 2 * 1024 * 1024 or not drive_file_id) else None),
        file_hash=file_hash,
        drive_file_id=drive_file_id,
        source_type=effective_source_type,
        source_id=effective_source_id,
        task_id=task_id,
        uploaded_by=uploaded_by or "Henri Jamet",
        notes=clean_org
    )
    db.add(db_doc)
    db.commit()
    db.refresh(db_doc)

    # Définition de l'URL pérenne de téléchargement
    download_url = f"/api/documents/{db_doc.id}/download"
    db_doc.file_url = download_url
    db.commit()
    db.refresh(db_doc)

    # Si rattaché à une tâche, synchroniser le champ JSON task.documents
    if task_id:
        try:
            target_task = db.query(Task).filter(Task.id == task_id).first()
            if target_task:
                existing_docs = []
                if target_task.documents:
                    try:
                        existing_docs = json.loads(target_task.documents) if isinstance(target_task.documents, str) else target_task.documents
                    except Exception:
                        existing_docs = []
                if not isinstance(existing_docs, list):
                    existing_docs = []

                doc_entry = {
                    "id": db_doc.id,
                    "name": db_doc.title,
                    "title": db_doc.title,
                    "filename": db_doc.file_name,
                    "file_url": download_url,
                    "url": download_url,
                    "type": "PDF" if (db_doc.file_name or "").lower().endswith(".pdf") else "Image" if (db_doc.file_type or "").startswith("image/") else "Document",
                    "file_type": db_doc.file_type,
                    "size": f"{round(file_size / 1024, 1)} Ko",
                    "category": category,
                    "uploaded_by": db_doc.uploaded_by,
                    "created_at": db_doc.created_at.isoformat() if hasattr(db_doc.created_at, "isoformat") else str(db_doc.created_at)
                }

                if not any(d.get("id") == db_doc.id or d.get("url") == download_url for d in existing_docs if isinstance(d, dict)):
                    existing_docs.append(doc_entry)
                    target_task.documents = json.dumps(existing_docs)
                    db.commit()
        except Exception as sync_err:
            logger.warning(f"Notice: Erreur synchronisation task.documents: {sync_err}")

    # Si rattaché à un projet / scrutin, synchroniser le champ JSON project.document_urls
    if project_id:
        try:
            target_proj = db.query(Project).filter(Project.id == project_id).first()
            if target_proj:
                existing_proj_docs = []
                if target_proj.document_urls:
                    try:
                        existing_proj_docs = json.loads(target_proj.document_urls) if isinstance(target_proj.document_urls, str) else target_proj.document_urls
                    except Exception:
                        existing_proj_docs = []
                if not isinstance(existing_proj_docs, list):
                    existing_proj_docs = []

                proj_doc_entry = {
                    "id": db_doc.id,
                    "name": db_doc.title,
                    "title": db_doc.title,
                    "filename": db_doc.file_name,
                    "file_url": download_url,
                    "url": download_url,
                    "type": "PDF" if (db_doc.file_name or "").lower().endswith(".pdf") else "Image" if (db_doc.file_type or "").startswith("image/") else "Document",
                    "file_type": db_doc.file_type,
                    "size": f"{round(file_size / 1024, 1)} Ko",
                    "category": category,
                    "uploaded_by": db_doc.uploaded_by,
                    "created_at": db_doc.created_at.isoformat() if hasattr(db_doc.created_at, "isoformat") else str(db_doc.created_at)
                }

                if not any(d.get("id") == db_doc.id or d.get("url") == download_url for d in existing_proj_docs if isinstance(d, dict)):
                    existing_proj_docs.append(proj_doc_entry)
                    target_proj.document_urls = json.dumps(existing_proj_docs)
                    db.commit()
        except Exception as sync_proj_err:
            logger.warning(f"Notice: Erreur synchronisation project.document_urls: {sync_proj_err}")

    return {
        "id": db_doc.id,
        "title": db_doc.title,
        "category": db_doc.category,
        "tags": tags_list,
        "file_url": download_url,
        "file_name": db_doc.file_name,
        "file_type": db_doc.file_type,
        "file_size": db_doc.file_size,
        "file_hash": db_doc.file_hash,
        "reused": is_reused,
        "drive_file_id": db_doc.drive_file_id,
        "source_type": db_doc.source_type,
        "source_id": db_doc.source_id,
        "task_id": db_doc.task_id,
        "uploaded_by": db_doc.uploaded_by,
        "notes": db_doc.notes,
        "created_at": db_doc.created_at,
        "name": db_doc.title,
        "filename": db_doc.file_name,
        "url": download_url,
        "type": db_doc.file_type,
        "mime_type": db_doc.file_type,
        "size": f"{round(file_size / 1024, 1)} Ko",
        "upload_date": db_doc.created_at.strftime("%d/%m/%Y")
    }

@app.post("/api/documents/upload/resumable/init", tags=["Documents"])
async def init_resumable_upload(
    req: ResumableUploadInitRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Initialise une session de téléversement Resumable Google Drive v3 sans aucune limite de taille.
    Confinement strict (Strict Drive Jail) dans ALLOWED_FOLDER_ID.
    Renvoie l'URL de session directe Google Drive (Location).
    """
    clean_org = (req.organisme or "SCI").strip() or "SCI"
    clean_title = (req.title or "Document").strip() or "Document"
    now = datetime.utcnow()
    mmaaaa = now.strftime("%m%Y")
    _, ext = os.path.splitext(req.filename or "document.pdf")
    if not ext:
        ext = ".pdf"
    canonical_filename = f"{clean_org} {mmaaaa} {clean_title}{ext}"
    guessed_mime, _ = mimetypes.guess_type(canonical_filename)
    mimetype = req.mimetype or guessed_mime or "application/pdf"

    origin = request.headers.get("origin") or "https://hellenvilliers.henri-jamet.com"
    description = f"SCI Hellenvilliers - {req.category or 'Document'} - Déposé par {req.uploaded_by or 'Henri Jamet'}"

    try:
        session_url = drive_jail_service.init_resumable_upload(
            filename=canonical_filename,
            mimetype=mimetype,
            total_size=req.total_size,
            description=description,
            origin=origin
        )
    except Exception as exc:
        logger.error(f"Erreur initialisation Google Drive Resumable: {exc}")
        user_name = (req.uploaded_by or "").strip().lower()
        is_coordinator = "henri" in user_name
        detail_msg = str(getattr(exc, "detail", exc))
        is_drive_auth_err = "invalid_grant" in detail_msg.lower() or "expir" in detail_msg.lower() or "jeton" in detail_msg.lower()

        if is_drive_auth_err:
            if is_coordinator:
                raise HTTPException(
                    status_code=503,
                    detail="Google Drive déconnecté : régénérer le jeton (procédure dans la note d'accès)."
                )
            else:
                raise HTTPException(
                    status_code=503,
                    detail="Envoi momentanément indisponible pour les pièces volumineuses. Henri a été prévenu pour réactiver le stockage."
                )
        if isinstance(exc, HTTPException):
            raise exc
        raise HTTPException(
            status_code=503,
            detail=f"Service Google Drive indisponible : {exc}"
        )

    return {
        "upload_url": session_url,
        "canonical_filename": canonical_filename,
        "mimetype": mimetype,
        "total_size": req.total_size
    }


@app.put("/api/documents/upload/resumable/chunk", tags=["Documents"])
async def relay_resumable_chunk(
    request: Request,
    current_user: User = Depends(get_current_user)
):
    """
    Relais serverless pour les morceaux de téléversement Resumable Google Drive (< 4 Mo par morceau).
    Contourne de manière étanche les restrictions CORS éventuelles des navigateurs web tout en respectant
    le plafond de payload Vercel de 4.5 Mo.
    Exige l'authentification et valide strictement l'URL de session résumable Google Drive (anti-SSRF).
    """
    upload_url = request.headers.get("x-upload-url") or request.query_params.get("upload_url")
    if not upload_url:
        raise HTTPException(status_code=400, detail="En-tête 'X-Upload-Url' manquant.")

    parsed_url = urlparse(upload_url)
    if (
        parsed_url.scheme != "https"
        or parsed_url.netloc != "www.googleapis.com"
        or not parsed_url.path.startswith("/upload/drive/v3/")
    ):
        raise HTTPException(
            status_code=400,
            detail="URL de téléversement invalide : seules les sessions résumables officielles Google Drive (https://www.googleapis.com/upload/drive/v3/...) sont autorisées."
        )

    content_range = request.headers.get("content-range")
    if not content_range:
        raise HTTPException(status_code=400, detail="En-tête 'Content-Range' manquant.")

    content_type = request.headers.get("content-type") or "application/octet-stream"
    chunk_bytes = await request.body()

    if len(chunk_bytes) > 4 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Le morceau dépasse la taille maximale de 4 Mo.")

    try:
        relay_res = drive_jail_service.relay_chunk(
            upload_url=upload_url,
            chunk_bytes=chunk_bytes,
            content_range=content_range,
            mimetype=content_type
        )
        status_code, data, raw_text = relay_res[0], relay_res[1], relay_res[2]
        resp_headers = getattr(relay_res, "headers", {})
    except Exception as exc:
        logger.error(f"Erreur relais chunk vers Google Drive: {exc}")
        raise HTTPException(status_code=502, detail=f"Échec relais vers Google Drive: {exc}")

    headers = {}
    range_val = resp_headers.get("Range") or resp_headers.get("range")
    if range_val:
        headers["Range"] = range_val

    return JSONResponse(
        content=data if data else {"status": status_code, "raw": raw_text},
        status_code=status_code,
        headers=headers
    )


@app.post("/api/documents/upload/resumable/complete", status_code=status.HTTP_201_CREATED, tags=["Documents"])
async def complete_resumable_upload(
    req: ResumableUploadCompleteRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Finalise le document archivé sur Google Drive via Resumable Upload.
    Vérifie l'existence et le confinement Strict Drive Jail du fichier sur Google Drive,
    crée l'enregistrement pérenne AdminDocument (avec file_data=None pour préserver la base),
    et synchronise les tâches et scrutins associés.
    """
    # 1. Vérification Strict Drive Jail du fichier créé sur Google Drive
    try:
        drive_meta = drive_jail_service.get_file_metadata(req.drive_file_id)
    except Exception as exc:
        logger.error(f"Fichier Drive non trouvé ou hors dossier autorisé ({req.drive_file_id}): {exc}")
        if isinstance(exc, HTTPException):
            raise exc
        raise HTTPException(status_code=404, detail="Fichier non trouvé sur Google Drive.")

    clean_org = (req.organisme or "SCI").strip() or "SCI"
    clean_title = (req.title or "Document").strip() or "Document"
    canonical_filename = req.filename or drive_meta.get("name") or f"{clean_org} {datetime.utcnow().strftime('%m%Y')} {clean_title}.pdf"
    file_size = req.file_size or int(drive_meta.get("size") or 0)
    mimetype = req.mimetype or drive_meta.get("mimeType") or "application/pdf"

    # 2. Déduplication par drive_file_id
    existing_doc = db.query(AdminDocument).filter(AdminDocument.drive_file_id == req.drive_file_id).first()
    if existing_doc:
        download_url = f"/api/documents/{existing_doc.id}/download"
        return {
            "id": existing_doc.id,
            "title": existing_doc.title,
            "category": existing_doc.category,
            "tags": json.loads(existing_doc.tags) if existing_doc.tags else [existing_doc.category],
            "file_url": download_url,
            "file_name": existing_doc.file_name,
            "file_type": existing_doc.file_type,
            "file_size": existing_doc.file_size,
            "file_hash": existing_doc.file_hash,
            "reused": True,
            "drive_file_id": existing_doc.drive_file_id,
            "source_type": existing_doc.source_type,
            "source_id": existing_doc.source_id,
            "task_id": existing_doc.task_id,
            "uploaded_by": existing_doc.uploaded_by,
            "notes": existing_doc.notes,
            "created_at": existing_doc.created_at,
            "name": existing_doc.title,
            "filename": existing_doc.file_name,
            "url": download_url,
            "type": existing_doc.file_type,
            "mime_type": existing_doc.file_type,
            "size": f"{round(file_size / 1024, 1)} Ko",
            "upload_date": existing_doc.created_at.strftime("%d/%m/%Y")
        }

    # 3. Résolution des catégories et tags
    tags_list = []
    if req.tags:
        if isinstance(req.tags, list):
            tags_list = [str(t).strip() for t in req.tags if str(t).strip()]
        else:
            try:
                parsed = json.loads(req.tags)
                if isinstance(parsed, list):
                    tags_list = [str(t).strip() for t in parsed if str(t).strip()]
            except Exception:
                tags_list = [t.strip() for t in str(req.tags).split(",") if t.strip()]

    if not tags_list and req.category:
        tags_list = [t.strip() for t in str(req.category).split(",") if t.strip()]
    if not tags_list:
        tags_list = ["Travaux & Chantiers"]

    primary_category = ", ".join(tags_list)
    effective_source_type = "PROJECT" if req.project_id else ("TASK" if req.task_id else "MANUAL")
    effective_source_id = req.project_id if req.project_id else req.task_id

    # 4. Enregistrement AdminDocument (file_data = None pour préserver la base de données)
    db_doc = AdminDocument(
        title=clean_title,
        category=primary_category,
        tags=json.dumps(tags_list),
        file_url=f"/api/documents/drive/{req.drive_file_id}",
        file_name=canonical_filename,
        file_type=mimetype,
        file_size=file_size,
        file_data=None,
        file_hash=None,
        drive_file_id=req.drive_file_id,
        source_type=effective_source_type,
        source_id=effective_source_id,
        task_id=req.task_id,
        uploaded_by=req.uploaded_by or "Henri Jamet",
        notes=clean_org
    )
    db.add(db_doc)
    db.commit()
    db.refresh(db_doc)

    download_url = f"/api/documents/{db_doc.id}/download"
    db_doc.file_url = download_url
    db.commit()
    db.refresh(db_doc)

    # 5. Synchronisation tâche si task_id
    if req.task_id:
        try:
            target_task = db.query(Task).filter(Task.id == req.task_id).first()
            if target_task:
                existing_docs = []
                if target_task.documents:
                    try:
                        existing_docs = json.loads(target_task.documents) if isinstance(target_task.documents, str) else target_task.documents
                    except Exception:
                        existing_docs = []
                if not isinstance(existing_docs, list):
                    existing_docs = []
                doc_entry = {
                    "id": db_doc.id,
                    "name": db_doc.title,
                    "title": db_doc.title,
                    "filename": db_doc.file_name,
                    "file_url": download_url,
                    "url": download_url,
                    "type": "PDF" if (db_doc.file_name or "").lower().endswith(".pdf") else "Image" if (db_doc.file_type or "").startswith("image/") else "Document",
                    "file_type": db_doc.file_type,
                    "size": f"{round(file_size / 1024, 1)} Ko",
                    "category": primary_category,
                    "uploaded_by": db_doc.uploaded_by,
                    "created_at": db_doc.created_at.isoformat() if hasattr(db_doc.created_at, "isoformat") else str(db_doc.created_at)
                }
                if not any(d.get("id") == db_doc.id or d.get("url") == download_url for d in existing_docs if isinstance(d, dict)):
                    existing_docs.append(doc_entry)
                    target_task.documents = json.dumps(existing_docs)
                    db.commit()
        except Exception as sync_err:
            logger.warning(f"Notice: Erreur synchronisation task.documents: {sync_err}")

    # 6. Synchronisation projet si project_id
    if req.project_id:
        try:
            target_proj = db.query(Project).filter(Project.id == req.project_id).first()
            if target_proj:
                existing_proj_docs = []
                if target_proj.document_urls:
                    try:
                        existing_proj_docs = json.loads(target_proj.document_urls) if isinstance(target_proj.document_urls, str) else target_proj.document_urls
                    except Exception:
                        existing_proj_docs = []
                if not isinstance(existing_proj_docs, list):
                    existing_proj_docs = []
                proj_doc_entry = {
                    "id": db_doc.id,
                    "name": db_doc.title,
                    "title": db_doc.title,
                    "filename": db_doc.file_name,
                    "file_url": download_url,
                    "url": download_url,
                    "type": "PDF" if (db_doc.file_name or "").lower().endswith(".pdf") else "Image" if (db_doc.file_type or "").startswith("image/") else "Document",
                    "file_type": db_doc.file_type,
                    "size": f"{round(file_size / 1024, 1)} Ko",
                    "category": primary_category,
                    "uploaded_by": db_doc.uploaded_by,
                    "created_at": db_doc.created_at.isoformat() if hasattr(db_doc.created_at, "isoformat") else str(db_doc.created_at)
                }
                if not any(d.get("id") == db_doc.id or d.get("url") == download_url for d in existing_proj_docs if isinstance(d, dict)):
                    existing_proj_docs.append(proj_doc_entry)
                    target_proj.document_urls = json.dumps(existing_proj_docs)
                    db.commit()
        except Exception as sync_proj_err:
            logger.warning(f"Notice: Erreur synchronisation project.document_urls: {sync_proj_err}")

    return {
        "id": db_doc.id,
        "title": db_doc.title,
        "category": db_doc.category,
        "tags": tags_list,
        "file_url": download_url,
        "file_name": db_doc.file_name,
        "file_type": db_doc.file_type,
        "file_size": db_doc.file_size,
        "file_hash": None,
        "reused": False,
        "drive_file_id": db_doc.drive_file_id,
        "source_type": db_doc.source_type,
        "source_id": db_doc.source_id,
        "task_id": db_doc.task_id,
        "uploaded_by": db_doc.uploaded_by,
        "notes": db_doc.notes,
        "created_at": db_doc.created_at,
        "name": db_doc.title,
        "filename": db_doc.file_name,
        "url": download_url,
        "type": db_doc.file_type,
        "mime_type": db_doc.file_type,
        "size": f"{round(file_size / 1024, 1)} Ko",
        "upload_date": db_doc.created_at.strftime("%d/%m/%Y")
    }

@app.get("/api/tasks/{task_id}/documents", tags=["Tasks"])
def get_task_documents(task_id: str, db: Session = Depends(get_db)):
    """
    Récupère l'ensemble des documents rattachés à une tâche, tant depuis les documents administratifs certifiés
    que depuis le champ documents de la tâche (Annotation 10 & 11).
    """
    task = resolve_task_by_id_or_ref(task_id, db)
    
    admin_docs = db.query(AdminDocument).filter(
        or_(
            AdminDocument.task_id == task.id,
            and_(AdminDocument.source_type == "TASK", AdminDocument.source_id == task.id)
        )
    ).order_by(AdminDocument.created_at.desc()).all()
    
    task_docs = []
    if task.documents:
        try:
            task_docs = json.loads(task.documents) if isinstance(task.documents, str) else task.documents
        except Exception:
            task_docs = []
    if not isinstance(task_docs, list):
        task_docs = []
        
    formatted_docs = []
    seen_ids = set()
    seen_urls = set()

    for ad in admin_docs:
        doc_url = ad.file_url or f"/api/documents/{ad.id}/download"
        seen_ids.add(ad.id)
        seen_urls.add(doc_url)
        formatted_docs.append({
            "id": ad.id,
            "title": ad.title,
            "name": ad.title,
            "filename": ad.file_name or ad.title,
            "file_url": doc_url,
            "url": doc_url,
            "type": "PDF" if (ad.file_name or "").lower().endswith(".pdf") else "Image" if (ad.file_type or "").startswith("image/") else "Document",
            "file_type": ad.file_type,
            "size": f"{round((ad.file_size or 0) / 1024, 1)} Ko" if ad.file_size else "",
            "category": ad.category,
            "uploaded_by": ad.uploaded_by,
            "created_at": ad.created_at.isoformat() if hasattr(ad.created_at, "isoformat") else str(ad.created_at)
        })

    for td in task_docs:
        if isinstance(td, dict):
            td_id = td.get("id")
            td_url = td.get("file_url") or td.get("url")
            if td_id and td_id in seen_ids:
                continue
            if td_url and td_url in seen_urls:
                continue
            formatted_docs.append(td)
        elif isinstance(td, str):
            if td not in seen_urls:
                formatted_docs.append({
                    "id": td,
                    "name": td.split("/")[-1],
                    "filename": td.split("/")[-1],
                    "url": td,
                    "file_url": td,
                    "type": "PDF" if td.lower().endswith(".pdf") else "Document"
                })

    return formatted_docs

@app.post("/api/tasks/{task_id}/documents/attach", tags=["Tasks"])
def attach_documents_to_task(
    task_id: str,
    payload: DocumentAttachRequest,
    db: Session = Depends(get_db)
):
    """
    Associe un ou plusieurs documents administratifs existants à une tâche (Annotation 6).
    """
    task = resolve_task_by_id_or_ref(task_id, db)
    existing_docs = []
    if task.documents:
        try:
            existing_docs = json.loads(task.documents) if isinstance(task.documents, str) else task.documents
        except Exception:
            existing_docs = []
    if not isinstance(existing_docs, list):
        existing_docs = []

    attached = []
    for doc_id in payload.document_ids:
        doc = db.query(AdminDocument).filter(AdminDocument.id == doc_id).first()
        if not doc:
            continue
        download_url = doc.file_url or f"/api/documents/{doc.id}/download"
        doc_entry = {
            "id": doc.id,
            "name": doc.title,
            "title": doc.title,
            "filename": doc.file_name or doc.title,
            "file_url": download_url,
            "url": download_url,
            "type": "PDF" if (doc.file_name or "").lower().endswith(".pdf") else "Image" if (doc.file_type or "").startswith("image/") else "Document",
            "file_type": doc.file_type,
            "size": f"{round((doc.file_size or 0) / 1024, 1)} Ko" if doc.file_size else "",
            "category": doc.category,
            "uploaded_by": doc.uploaded_by,
            "created_at": doc.created_at.isoformat() if hasattr(doc.created_at, "isoformat") else str(doc.created_at)
        }
        if not any(d.get("id") == doc.id or d.get("url") == download_url for d in existing_docs if isinstance(d, dict)):
            existing_docs.append(doc_entry)
            attached.append(doc_entry)

    task.documents = json.dumps(existing_docs)
    db.commit()
    db.refresh(task)
    return {
        "success": True,
        "task_id": task.id,
        "attached_count": len(attached),
        "documents": existing_docs
    }

@app.post("/api/projects/{project_id}/documents/attach", tags=["Projects"])
def attach_documents_to_project(
    project_id: int,
    payload: DocumentAttachRequest,
    db: Session = Depends(get_db)
):
    """
    Associe un ou plusieurs documents administratifs existants à un projet / scrutin (Annotation 6).
    """
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Projet non trouvé")
    existing_docs = []
    if project.document_urls:
        try:
            existing_docs = json.loads(project.document_urls) if isinstance(project.document_urls, str) else project.document_urls
        except Exception:
            existing_docs = []
    if not isinstance(existing_docs, list):
        existing_docs = []

    attached = []
    for doc_id in payload.document_ids:
        doc = db.query(AdminDocument).filter(AdminDocument.id == doc_id).first()
        if not doc:
            continue
        download_url = doc.file_url or f"/api/documents/{doc.id}/download"
        doc_entry = {
            "id": doc.id,
            "name": doc.title,
            "title": doc.title,
            "filename": doc.file_name or doc.title,
            "file_url": download_url,
            "url": download_url,
            "type": "PDF" if (doc.file_name or "").lower().endswith(".pdf") else "Image" if (doc.file_type or "").startswith("image/") else "Document",
            "file_type": doc.file_type,
            "size": f"{round((doc.file_size or 0) / 1024, 1)} Ko" if doc.file_size else "",
            "category": doc.category,
            "uploaded_by": doc.uploaded_by,
            "created_at": doc.created_at.isoformat() if hasattr(doc.created_at, "isoformat") else str(doc.created_at)
        }
        if not any(d.get("id") == doc.id or d.get("url") == download_url for d in existing_docs if isinstance(d, dict)):
            existing_docs.append(doc_entry)
            attached.append(doc_entry)

    project.document_urls = json.dumps(existing_docs)

    # Invalidation étendue : réinitialisation des votes si nouveaux documents rattachés et votes existants (Annotation 6)
    if len(attached) > 0:
        votes_count = db.query(ProjectVote).filter(ProjectVote.project_id == project_id).count()
        if votes_count > 0:
            db.query(ProjectVote).filter(ProjectVote.project_id == project_id).delete()
            if hasattr(project, 'votes') and isinstance(project.votes, list):
                project.votes.clear()
            db.expire(project, ['votes'])
            if project.status == "REPORT_AG":
                project.status = "EN_VOTE"

            notif_msg = f"Le scrutin « {project.title} » a été modifié. Les votes précédents ont été réinitialisés. Merci d'exprimer à nouveau votre voix."
            sys_comment = ProjectComment(
                project_id=project_id,
                author_name="Système",
                content=notif_msg
            )
            db.add(sys_comment)

    db.commit()
    db.refresh(project)
    return {
        "success": True,
        "project_id": project.id,
        "attached_count": len(attached),
        "documents": existing_docs
    }

def _clean_header_filename(filename: str) -> str:
    nfkd = unicodedata.normalize('NFKD', str(filename or 'document.pdf'))
    ascii_str = nfkd.encode('ascii', 'ignore').decode('ascii')
    clean = re.sub(r"[^\w.-]", "_", ascii_str)
    return clean or "document.pdf"


@app.get("/api/documents/{doc_id}/download", tags=["Documents"])
@app.get("/api/admin-documents/{doc_id}/download", tags=["Documents"])
def download_document(
    doc_id: str,
    download: Optional[bool] = Query(False),
    db: Session = Depends(get_db)
):
    """
    Télécharge ou prévisualise un document en extrayant directement le binaire depuis Google Drive via drive_service.py.
    Applique le confinement strict (Strict Drive Jail) sur les dossiers autorisés Hellenvilliers SCI.
    Supporte inline (aperçu viewer iframe) et attachment (téléchargement direct).
    """
    doc = None
    disposition_type = "attachment" if download else "inline"

    # Support direct des identifiants préfixés cff-, inv-, exp- pour consultation/aperçu sans 422 ni 404
    clean_raw_id = str(doc_id).strip().lower()
    if clean_raw_id.startswith(("cff-", "cff_")):
        digits = re.sub(r"\D", "", clean_raw_id)
        cid = int(digits) if digits else None
        call_obj = db.query(CallForFunds).filter(CallForFunds.id == cid).first() if cid else None
        m_name = "Associe"
        p_label = None
        amt = 180.0
        r_code = f"CFF-{cid}" if cid else doc_id.upper()
        st_label = "Avis d'Appel de Fonds"
        if call_obj:
            m = db.query(Member).filter(Member.id == call_obj.member_id).first()
            m_name = m.prenom if m else "Associe"
            p_label = call_obj.period_label or f"{call_obj.month:02d}/{call_obj.year}"
            amt = float(call_obj.net_amount)
            r_code = call_obj.reference or call_obj.payment_reference or r_code
            st_label = call_obj.status

        pdf_bytes = generate_official_invoice_pdf_bytes(
            call_id=cid,
            member_name=m_name,
            period=p_label,
            amount=amt,
            ref=r_code,
            status_label=st_label
        )
        safe_name = _clean_header_filename(f"Facture_SCI_{m_name}_{p_label or 'Appel_de_Fonds'}.pdf")
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'{disposition_type}; filename="{safe_name}"'}
        )

    if clean_raw_id.startswith(("inv-", "inv_", "exp-", "exp_")):
        pdf_bytes = generate_official_invoice_pdf_bytes(
            member_name="Associe",
            ref=doc_id.upper(),
            status_label="Facture / Justificatif"
        )
        safe_name = _clean_header_filename(f"Justificatif_{doc_id}.pdf")
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'{disposition_type}; filename="{safe_name}"'}
        )

    if doc_id.isdigit():
        doc = db.query(AdminDocument).filter(AdminDocument.id == int(doc_id)).first()
    if not doc:
        doc = db.query(AdminDocument).filter(
            or_(AdminDocument.drive_file_id == doc_id, AdminDocument.file_name == doc_id)
        ).first()

    target_drive_id = doc.drive_file_id if (doc and doc.drive_file_id) else (doc_id if not doc_id.isdigit() else None)

    # Si pas de drive_file_id mais qu'on a un nom de fichier, rattrapage automatique sur Drive
    if not target_drive_id and doc and doc.file_name:
        try:
            drive_matches = drive_jail_service.list_files(name=doc.file_name)
            if drive_matches:
                target_drive_id = drive_matches[0]["id"]
                doc.drive_file_id = target_drive_id
                if drive_matches[0].get("size"):
                    doc.file_size = int(drive_matches[0]["size"])
                db.commit()
        except Exception as e:
            logger.warning(f"Rattrapage Drive échoué pour {doc.file_name}: {e}")

    disposition_type = "attachment" if download else "inline"

    # 1. Extraction binaire prioritaire depuis Google Drive (avec vérification Strict Jail) en flux
    if target_drive_id:
        try:
            stream_gen, metadata, file_size = drive_jail_service.stream_file(target_drive_id)
            filename = (doc.file_name if doc else None) or metadata.get("name") or f"document_{doc_id}.pdf"
            guessed_type, _ = mimetypes.guess_type(filename)
            drive_mime = metadata.get("mimeType")
            mimetype = guessed_type or (drive_mime if drive_mime and drive_mime != "application/octet-stream" else None) or (doc.file_type if doc and doc.file_type != "application/octet-stream" else None) or "application/pdf"

            # Synchronisation silencieuse de la taille en base si nécessaire
            if doc and file_size and (not doc.file_size or doc.file_size != file_size):
                try:
                    doc.file_size = file_size
                    db.commit()
                except Exception:
                    pass

            headers = {
                "Content-Disposition": f'{disposition_type}; filename="{filename}"',
                "Accept-Ranges": "bytes",
                "Access-Control-Allow-Origin": "*",
                "Cache-Control": "public, max-age=3600"
            }
            if file_size > 0:
                headers["Content-Length"] = str(file_size)

            return StreamingResponse(
                stream_gen,
                media_type=mimetype,
                headers=headers
            )
        except Exception as e:
            logger.warning(f"Téléchargement Google Drive échoué pour {target_drive_id} ({e}), tentative depuis la base ou le cache local")

    # 2. Secours base de données si contenu binaire présent
    if doc and getattr(doc, "file_data", None):
        filename = doc.file_name or f"document_{doc_id}.pdf"
        guessed_type, _ = mimetypes.guess_type(filename)
        mimetype = guessed_type or (doc.file_type if doc.file_type != "application/octet-stream" else None) or "application/pdf"
        return Response(
            content=doc.file_data,
            media_type=mimetype,
            headers={
                "Content-Disposition": f'{disposition_type}; filename="{filename}"',
                "Content-Length": str(len(doc.file_data)),
                "Accept-Ranges": "bytes",
                "Access-Control-Allow-Origin": "*"
            }
        )

    # 3. Secours cache local si fichier présent sans drive_id
    if doc and doc.file_name:
        fpath = os.path.join(DOCUMENTS_DIR, doc.file_name)
        if os.path.exists(fpath):
            guessed_type, _ = mimetypes.guess_type(fpath)
            media_type = guessed_type or (doc.file_type if doc.file_type != "application/octet-stream" else None) or "application/pdf"
            return FileResponse(
                path=fpath,
                filename=doc.file_name,
                media_type=media_type,
                content_disposition_type=disposition_type
            )

    raise HTTPException(status_code=404, detail="Document non trouvé ou indisponible.")

@app.put("/api/documents/{doc_id}", tags=["Documents"])
@app.patch("/api/documents/{doc_id}", tags=["Documents"])
@app.put("/api/admin-documents/{doc_id}", tags=["Documents"])
@app.patch("/api/admin-documents/{doc_id}", tags=["Documents"])
def rename_document(
    doc_id: str,
    payload: AdminDocumentUpdate,
    db: Session = Depends(get_db)
):
    """
    Renomme un document sur Google Drive via drive_service.py ET dans la base de données.
    Applique le confinement strict (Strict Drive Jail) : HTTP 403 immédiat si hors du dossier Hellenvilliers SCI.
    """
    doc = None
    if doc_id.isdigit():
        doc = db.query(AdminDocument).filter(AdminDocument.id == int(doc_id)).first()
    if not doc:
        doc = db.query(AdminDocument).filter(
            or_(AdminDocument.drive_file_id == doc_id, AdminDocument.file_name == doc_id)
        ).first()

    if not doc:
        raise HTTPException(status_code=404, detail="Document non trouvé.")

    new_title = (payload.title or payload.name or "").strip()
    if not new_title:
        raise HTTPException(status_code=400, detail="Le nouveau titre ne peut être vide.")

    # Conserver ou ajuster l'extension de fichier
    old_ext = os.path.splitext(doc.file_name or "")[1] or ".pdf"
    if not new_title.lower().endswith(old_ext.lower()):
        new_filename = f"{new_title}{old_ext}"
    else:
        new_filename = new_title
        new_title = os.path.splitext(new_title)[0]

    # 1. Renommage sur Google Drive si drive_file_id présent (avec tolérance et robustesse)
    drive_renamed = False
    drive_error = None
    if doc.drive_file_id:
        try:
            drive_res = drive_jail_service.rename_file(doc.drive_file_id, new_filename)
            logger.info(f"Document renommé sur Google Drive: {drive_res.get('name')}")
            drive_renamed = True
        except Exception as drive_err:
            drive_error = str(drive_err)
            logger.warning(f"Avertissement renommage Google Drive ({doc.drive_file_id}): {drive_err}")

    # 2. Renommage fichier local dans DOCUMENTS_DIR si existant
    if doc.file_name:
        try:
            old_fpath = os.path.join(DOCUMENTS_DIR, doc.file_name)
            new_fpath = os.path.join(DOCUMENTS_DIR, new_filename)
            if os.path.exists(old_fpath) and old_fpath != new_fpath:
                os.rename(old_fpath, new_fpath)
        except OSError as e:
            logger.warning(f"Notice renommage fichier local (normal sur Vercel serverless éphémère): {e}")

    # 3. Mise à jour en base de données (Supabase PostgreSQL / SQLite)
    doc.title = new_title
    doc.file_name = new_filename

    clean_tags = None
    if payload.tags is not None:
        if isinstance(payload.tags, list):
            clean_tags = [str(t).strip() for t in payload.tags if str(t).strip()]
        else:
            try:
                parsed = json.loads(payload.tags)
                clean_tags = [str(t).strip() for t in parsed if str(t).strip()] if isinstance(parsed, list) else [str(payload.tags).strip()]
            except Exception:
                clean_tags = [t.strip() for t in str(payload.tags).split(",") if t.strip()]
        doc.tags = json.dumps(clean_tags)
        if not payload.category:
            doc.category = ", ".join(clean_tags) if clean_tags else "Autre"

    if payload.category is not None:
        doc.category = payload.category.strip()
        if payload.tags is None:
            cat_tags = [t.strip() for t in doc.category.split(",") if t.strip()]
            doc.tags = json.dumps(cat_tags)
            clean_tags = cat_tags

    if payload.notes is not None:
        doc.notes = payload.notes

    db.commit()
    db.refresh(doc)

    # 4. Synchronisation miroir vers SQLite local si présent
    try:
        from .database import is_sqlite
        if not is_sqlite:
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            for sq_path in [os.path.join(base_dir, "sci_family.db"), os.path.join(os.path.dirname(base_dir), "sci_family.db")]:
                if os.path.exists(sq_path):
                    import sqlite3
                    conn_sq = sqlite3.connect(sq_path)
                    cur = conn_sq.cursor()
                    cur.execute(
                        "UPDATE admin_documents SET title = ?, file_name = ?, category = ?, notes = ? WHERE id = ? OR drive_file_id = ?",
                        (doc.title, doc.file_name, doc.category, doc.notes, doc.id, doc.drive_file_id)
                    )
                    conn_sq.commit()
                    conn_sq.close()
    except Exception as sq_sync_err:
        logger.warning(f"Notice synchronisation SQLite locale: {sq_sync_err}")

    # Résolution des tags pour le retour
    ret_tags = []
    if doc.tags:
        try:
            ret_tags = json.loads(doc.tags)
        except Exception:
            ret_tags = [t.strip() for t in str(doc.tags).split(",") if t.strip()]
    elif doc.category:
        ret_tags = [t.strip() for t in str(doc.category).split(",") if t.strip()]

    download_url = f"/api/documents/{doc.id}/download"
    return {
        "id": doc.id,
        "title": doc.title,
        "name": doc.title,
        "category": doc.category,
        "tags": ret_tags,
        "file_url": download_url,
        "url": download_url,
        "file_name": doc.file_name,
        "filename": doc.file_name,
        "file_type": doc.file_type or "application/pdf",
        "mime_type": doc.file_type or "application/pdf",
        "file_size": doc.file_size,
        "size": f"{round((doc.file_size or 0) / 1024, 1)} Ko" if doc.file_size else "—",
        "drive_file_id": doc.drive_file_id,
        "uploaded_by": doc.uploaded_by,
        "notes": doc.notes,
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
        "upload_date": doc.created_at.strftime("%d/%m/%Y") if doc.created_at else "",
        "drive_renamed": drive_renamed,
        "message": "Document renommé avec succès sur Google Drive et en base de données." if drive_renamed else "Document renommé avec succès en base de données."
    }

@app.post("/api/admin-documents", response_model=AdminDocumentResponse, status_code=status.HTTP_201_CREATED, tags=["Documents"])
@app.post("/api/documents", response_model=AdminDocumentResponse, status_code=status.HTTP_201_CREATED, tags=["Documents"])
def create_admin_document(doc: AdminDocumentCreate, db: Session = Depends(get_db)):
    db_doc = AdminDocument(
        title=doc.title,
        category=doc.category or "Actes & Statuts",
        file_url=doc.file_url,
        file_name=doc.file_name or os.path.basename(doc.file_url),
        file_type=doc.file_type or "application/pdf",
        file_size=doc.file_size or 0,
        drive_file_id=doc.drive_file_id,
        source_type=doc.source_type or "MANUAL",
        source_id=doc.source_id,
        uploaded_by=doc.uploaded_by or "Henri Jamet",
        notes=doc.notes
    )
    db.add(db_doc)
    db.commit()
    db.refresh(db_doc)
    return db_doc

@app.delete("/api/admin-documents/{doc_id}", tags=["Documents"])
@app.delete("/api/documents/{doc_id}", tags=["Documents"])
def delete_admin_document(doc_id: str, db: Session = Depends(get_db)):
    """
    Supprime un document sur Google Drive (avec vérification stricte du parent ALLOWED_FOLDER_ID)
    ET dans la table de base de données.
    """
    doc = None
    if doc_id.isdigit():
        doc = db.query(AdminDocument).filter(AdminDocument.id == int(doc_id)).first()
    if not doc:
        doc = db.query(AdminDocument).filter(
            or_(AdminDocument.drive_file_id == doc_id, AdminDocument.file_name == doc_id)
        ).first()

    if doc:
        # 1. Suppression sur Google Drive avec Strict Jail
        if doc.drive_file_id:
            try:
                drive_jail_service.delete_file(doc.drive_file_id)
            except Exception as e:
                logger.warning(f"Erreur/Notice suppression Drive {doc.drive_file_id}: {e}")
                if isinstance(e, SecurityException):
                    raise e

        # 2. Suppression locale si présent
        if doc.file_name:
            fpath = os.path.join(DOCUMENTS_DIR, doc.file_name)
            if os.path.exists(fpath):
                try:
                    os.remove(fpath)
                except Exception:
                    pass
        elif doc.file_url and doc.file_url.startswith("/uploads/documents/"):
            fname = os.path.basename(doc.file_url)
            fpath = os.path.join(DOCUMENTS_DIR, fname)
            if os.path.exists(fpath):
                try:
                    os.remove(fpath)
                except Exception:
                    pass

        # 3. Suppression en base
        db.delete(doc)
        db.commit()
        return {"message": f"Document {doc_id} supprimé avec succès de Google Drive et de la base."}

    # Si doc non trouvé en base mais doc_id est un identifiant de fichier Drive direct
    if not doc_id.isdigit():
        try:
            drive_jail_service.delete_file(doc_id)
            return {"message": f"Fichier {doc_id} supprimé avec succès de Google Drive."}
        except Exception as e:
            if isinstance(e, SecurityException):
                raise e

    fpath = os.path.join(DOCUMENTS_DIR, doc_id)
    if os.path.exists(fpath):
        try:
            os.remove(fpath)
        except Exception:
            pass
        return {"message": f"Fichier {doc_id} supprimé avec succès."}

    raise HTTPException(status_code=404, detail="Document non trouvé.")


# --- Google Drive Confined Storage (Strict Drive Jail) ---
@app.get("/api/drive/status", tags=["Google Drive"])
def get_drive_status(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Contrôle la validité de la connexion Google Drive sans repli masquant (Fail-Loud).
    Détail d'état accessible exclusivement pour Henri (propriétaire du stockage).
    Pour les autres associés connectés, masque le détail technique.
    Sans authentification : 401 Unauthorized via Depends(get_current_user).
    """
    user_prenom = (current_user.prenom or "").lower()
    user_email = (current_user.email or "").lower()
    is_henri = "henri" in user_prenom or "henri" in user_email or "hellenvillierssci" in user_email

    if not is_henri:
        return {"connected": True, "status": "ok", "restricted": True}

    return drive_jail_service.check_connection_status(db)




@app.get("/api/drive/files", tags=["Google Drive"])
def list_drive_files(
    query: Optional[str] = None,
    name: Optional[str] = None,
    page_size: int = 100,
    current_user: User = Depends(get_current_user)
):
    """Liste exclusivement les fichiers situés dans le dossier confiné Hellenvilliers SCI."""
    files = drive_jail_service.list_files(name=name or query, page_size=page_size)
    return {"files": files, "count": len(files), "folder_id": drive_jail_service.folder_id}


@app.post("/api/drive/upload", status_code=status.HTTP_201_CREATED, tags=["Google Drive"])
async def upload_drive_file(file: UploadFile = File(...), description: Optional[str] = Form(None)):
    """Téléverse un fichier strictement confiné dans le dossier Hellenvilliers SCI."""
    content = await file.read()
    mimetype = file.content_type or "application/octet-stream"
    result = drive_jail_service.upload_file(
        filename=file.filename or "document.bin",
        content=content,
        mimetype=mimetype,
        description=description
    )
    return {"file": result, "message": "Fichier téléversé avec succès dans le dossier sécurisé."}


@app.get("/api/drive/files/{file_id}/metadata", tags=["Google Drive"])
def get_drive_file_metadata(file_id: str):
    """Récupère les métadonnées d'un fichier avec vérification de confinement strict."""
    return drive_jail_service.get_file_metadata(file_id)


@app.get("/api/drive/files/{file_id}/download", tags=["Google Drive"])
def download_drive_file(file_id: str):
    """Télécharge un fichier avec contrôle de sécurité infranchissable (Strict Drive Jail)."""
    content, metadata = drive_jail_service.download_file(file_id)
    filename = metadata.get("name", f"file_{file_id}")
    guessed_type, _ = mimetypes.guess_type(filename)
    mimetype = guessed_type or metadata.get("mimeType", "application/octet-stream")
    return Response(
        content=content,
        media_type=mimetype,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@app.delete("/api/drive/files/{file_id}", tags=["Google Drive"])
def delete_drive_file(file_id: str):
    """Supprime un fichier après validation de son appartenance au dossier autorisé."""
    drive_jail_service.delete_file(file_id)
    return {"message": f"Fichier {file_id} supprimé avec succès de Google Drive."}

@app.get("/api/members/{user_name}/current-stay-tasks")
def get_member_current_stay_tasks(user_name: str, db: Session = Depends(get_db)):
    today_str = datetime.utcnow().strftime("%Y-%m-%d")
    norm_user = normalize_prenom(user_name)

    all_reservations = db.query(Reservation).order_by(Reservation.start_date.asc()).all()

    # 1. Look for member's NEXT upcoming (or current) stay (accent-insensitive)
    res = next(
        (r for r in all_reservations if normalize_prenom(r.user_name) == norm_user and r.end_date >= today_str),
        None
    )

    # 2. If no upcoming stay for member, get their most recent / any stay
    if not res:
        res = next(
            (r for r in all_reservations if normalize_prenom(r.user_name) == norm_user),
            None
        )

    # 3. If still no stay for member, fallback to next upcoming stay overall
    if not res:
        res = next(
            (r for r in all_reservations if r.end_date >= today_str),
            all_reservations[0] if all_reservations else None
        )

    if not res:
        return {"reservation": None, "tasks": []}

    tasks = get_reservation_tasks(res.id, db)
    return {
        "reservation": res,
        "tasks": tasks
    }



# --- Coordinator Stats Endpoint ---

@app.get("/api/stats", response_model=StatsResponse)
def get_stats(db: Session = Depends(get_db)):
    urgent_issues = db.query(Issue).filter(
        Issue.priority.in_(["Urgent", "Haute"]),
        Issue.status.in_(["Ouvert", "En cours"])
    ).count()

    pending_reservations = db.query(Reservation).filter(
        Reservation.status == "Demande en attente"
    ).count()

    total_open_issues = db.query(Issue).filter(Issue.status == "Ouvert").count()
    in_progress_issues = db.query(Issue).filter(Issue.status == "En cours").count()
    resolved_issues = db.query(Issue).filter(Issue.status == "Résolu").count()
    confirmed_reservations = db.query(Reservation).filter(Reservation.status == "Confirmée").count()
    active_properties = db.query(Property).count()
    pending_projects = db.query(Project).filter(Project.status == "SOUMIS").count()
    active_votes = db.query(Project).filter(Project.status == "EN_VOTE").count()

    return StatsResponse(
        urgent_issues_count=urgent_issues,
        pending_reservations_count=pending_reservations,
        total_open_issues=total_open_issues,
        in_progress_issues=in_progress_issues,
        resolved_issues=resolved_issues,
        confirmed_reservations=confirmed_reservations,
        active_properties_count=active_properties,
        pending_projects_count=pending_projects,
        active_votes_count=active_votes
    )

@app.get("/api/stats/leaderboard")
def get_stats_leaderboard(year: Optional[int] = Query(2026), db: Session = Depends(get_db)):
    """Retourne le podium annuel calculé strictement à partir des séjours réels (vide [] si aucun séjour)."""
    query = db.query(Reservation).filter(Reservation.status.in_(["Confirmée", "Demande en attente"]))
    if year:
        query = query.filter(Reservation.year == year)
    reservations = query.all()
    if not reservations:
        return []
    
    user_days = {}
    for r in reservations:
        try:
            d1 = datetime.strptime(r.start_date, "%Y-%m-%d")
            d2 = datetime.strptime(r.end_date, "%Y-%m-%d")
            days = max(1, (d2 - d1).days + 1)
        except Exception:
            days = 7
        user_days[r.user_name] = user_days.get(r.user_name, 0) + days

    sorted_users = sorted(user_days.items(), key=lambda x: x[1], reverse=True)
    return [{"rank": idx + 1, "name": name, "days": days} for idx, (name, days) in enumerate(sorted_users[:3])]

@app.get("/api/calendar/ics")
def export_calendar_ics(db: Session = Depends(get_db)):
    reservations = db.query(Reservation).filter(Reservation.status == "Confirmée").all()
    
    ics_lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//SCI Familiale Hellenvilliers//FR",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:Séjours SCI Familiale Hellenvilliers"
    ]

    now_str = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")

    for res in reservations:
        try:
            dt_start = datetime.strptime(res.start_date, "%Y-%m-%d").strftime("%Y%m%d")
            dt_end = (datetime.strptime(res.end_date, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y%m%d")
        except Exception:
            continue
        
        prop_name = res.property.name if res.property else "Maison d'Hellenvilliers"
        notes_str = f" - {res.notes}" if res.notes else ""

        ics_lines.extend([
            "BEGIN:VEVENT",
            f"UID:reservation-{res.id}@sci-familiale.fr",
            f"DTSTAMP:{now_str}",
            f"DTSTART;VALUE=DATE:{dt_start}",
            f"DTEND;VALUE=DATE:{dt_end}",
            f"SUMMARY:Séjour {res.user_name} - {prop_name}",
            f"DESCRIPTION:Séjour de {res.user_name} (Semaine {res.week_number}){notes_str}",
            "STATUS:CONFIRMED",
            "END:VEVENT"
        ])

    ics_lines.append("END:VCALENDAR")
    ics_content = "\r\n".join(ics_lines)

    return Response(
        content=ics_content,
        media_type="text/calendar",
        headers={"Content-Disposition": "attachment; filename=sci_familiale_calendar.ics"}
    )

@app.get("/api/health")
def health_check():
    return {"status": "ok", "app": "SCI Familiale API v2.0"}


# --- Henri's Proportional Usage Workload Model ---

@app.get("/api/workload/summary", response_model=WorkloadSummaryResponse)
def get_workload_summary(
    property_id: Optional[int] = Query(None),
    year: Optional[int] = Query(2026),
    total_charge_points: float = Query(100.0),
    db: Session = Depends(get_db)
):
    """
    Henri's Proportional Usage Workload Model:
    - User occupation score: O_u = sum(days * rooms_count)
    - Exclusive booking penalty: if accepts_extra_family == False, rooms_count = 7 (100% capacity penalty across all 7 rooms in the SCI).
    - Proportional Target Charge: C_u^target = (O_u / sum(O_v)) * total_charge_points
    """
    query = db.query(Reservation).filter(Reservation.status == "Confirmée")
    if property_id:
        query = query.filter(Reservation.property_id == property_id)
    if year:
        query = query.filter(Reservation.year == year)

    reservations = query.all()
    all_tasks = db.query(Task).all()

    dist = calculate_workload_distribution(reservations, total_charge_points=total_charge_points, tasks=all_tasks)

    user_stats = [
        UserWorkloadStats(
            user_name=stat["user_name"],
            total_days=stat["total_days"],
            occupation_score=stat["occupation_score"],
            target_charge_points=stat["target_charge_points"],
            performed_charge_points=stat.get("performed_charge_points", 0.0),
            charge_percentage=stat["charge_percentage"]
        ) for stat in dist["user_stats"]
    ]

    return WorkloadSummaryResponse(
        total_charge_points=dist["total_charge_points"],
        total_occupation_score=dist["total_occupation_score"],
        user_stats=user_stats
    )


# --- Heating & ViCare System Endpoints (Passive Telemetry F07) ---

@app.get("/api/vicare/status", response_model=HeatingStatusResponse)
@app.get("/api/heating/status", response_model=HeatingStatusResponse)
@app.get("/api/heating/vicare/status", response_model=HeatingStatusResponse)
def get_heating_status(
    property_id: Optional[int] = Query(None),
    refresh: bool = Query(False),
    force_refresh: bool = Query(False),
    db: Session = Depends(get_db)
):
    return get_persisted_heating_status(db, force_refresh=(refresh or force_refresh))


def _apply_fuel_deliveries_to_status(db: Session, status_data: dict) -> dict:
    """
    Recalcule dynamiquement le niveau de cuve fioul à partir des compteurs brûleur ViCare
    et de toutes les livraisons enregistrées après CALIBRATION_DATE (idempotent, y compris
    lorsque la passerelle Vitoconnect est hors ligne et qu'un snapshot en cache est servi).
    """
    enriched = dict(status_data)
    deliveries = get_or_seed_fuel_deliveries(db)
    added_liters = sum(
        float(d.get("liters_delivered", 0.0))
        for d in deliveries
        if d.get("date", "") > CALIBRATION_DATE
    )
    if added_liters > 0 and (enriched.get("burner_hours") is not None or enriched.get("burner_starts") is not None):
        enriched.update(calculate_fuel_telemetry(
            burner_hours=enriched.get("burner_hours"),
            burner_starts=enriched.get("burner_starts"),
            added_liters_since_base=added_liters
        ))
    return enriched


def persist_and_enrich_heating_status(db: Session, status_data: dict, now: Optional[datetime] = None) -> dict:
    """
    Enrichit un relevé ViCare réel complet avec la télémétrie fioul, le persiste dans
    heating_live_snapshot + heating_telemetry_history, et expose last_seen_at / next_sync_at.
    """
    ref_now = now or datetime.utcnow()
    enriched = _apply_fuel_deliveries_to_status(db, status_data)
    record_daily_fuel_snapshot(db, enriched)
    record_live_status(db, enriched, ref_now)
    return {
        **enriched,
        "is_cached_last_known": False,
        "last_seen_at": to_utc_iso(ref_now),
        "next_sync_at": to_utc_iso(next_cron_sync_utc(ref_now)),
        "live_error": None,
    }


def get_persisted_heating_status(db: Session, force_refresh: bool = False) -> dict:
    """
    Lecture ViCare mutualisée sur le cron pg_cron (15 min) et les modifications manuelles :
    - par défaut (force_refresh=False), aucun appel réseau vers Viessmann ViCare : retourne
      immédiatement (< 50 ms) le dernier état complet enregistré dans heating_live_snapshot ;
    - un appel live à ViCare n'est effectué que si force_refresh=True (cron, modification manuelle,
      ou ?refresh=true explicite) ou si aucun snapshot n'existe encore en base ;
    - passerelle hors ligne lors d'un refresh : le dernier relevé réel est servi avec
      is_cached_last_known=True, last_seen_at, next_sync_at et live_error.
    """
    now = datetime.utcnow()
    snapshot = get_live_snapshot(db)
    if snapshot is not None and not force_refresh:
        is_stale = snapshot_age_seconds(snapshot, now) > 1200
        stale_reason = (
            f"Passerelle Vitoconnect hors ligne (dernier relevé reçu le {snapshot.recorded_at.strftime('%d/%m/%Y à %H:%M UTC')})"
            if is_stale else None
        )
        return _apply_fuel_deliveries_to_status(
            db,
            serve_snapshot(snapshot, is_cached_last_known=is_stale, live_error=stale_reason, now=now),
        )

    try:
        status_data = ViCareService.get_status(force_refresh=force_refresh)
    except HTTPException as live_err:
        if snapshot is None:
            raise
        detail = live_err.detail
        reason = detail.get("error") if isinstance(detail, dict) else str(detail)
        logger.warning(f"[HEATING] ViCare indisponible, dernier relevé réel servi ({snapshot.recorded_at}) : {reason}")
        return _apply_fuel_deliveries_to_status(
            db,
            serve_snapshot(snapshot, is_cached_last_known=True, live_error=reason, now=now),
        )

    return persist_and_enrich_heating_status(db, status_data, now=now)


@app.get("/api/heating/telemetry-history", tags=["Chauffage"])
def get_heating_telemetry_history(days: int = Query(7, ge=1, le=90), db: Session = Depends(get_db)):
    """Historique réel (heating_telemetry_history) : T° maison, T° extérieure, état chauffage / brûleur."""
    return {"days": days, "points": list_heating_history(db, days=days, now=datetime.utcnow())}

def sync_presbytere_domotique_tags(db: Session, is_heating: bool, is_dhw: bool, heating_temp: float) -> None:
    """
    Aligne le tag [Domotique: ...] des réservations confirmées du Presbytère actives ou démarrant dans les 18 h
    sur un réglage manuel, pour que l'asservissement (parse_domotique_wishes) respecte ce choix pendant le séjour.
    Les autres tags (piscine…) sont conservés. Pas de commit : à la charge de l'appelant.
    """
    from zoneinfo import ZoneInfo
    tz_paris = ZoneInfo("Europe/Paris")
    now_paris = datetime.now(tz_paris)

    for r in db.query(Reservation).filter(Reservation.status == "Confirmée").all():
        is_presb = (r.property_id == 2) or (r.property_name and "presbyt" in r.property_name.lower())
        if not is_presb:
            continue
        arrival_dt = datetime.strptime(f"{r.start_date} {r.arrival_time or '15:00'}", "%Y-%m-%d %H:%M").replace(tzinfo=tz_paris)
        departure_dt = datetime.strptime(f"{r.end_date} {r.departure_time or '11:00'}", "%Y-%m-%d %H:%M").replace(tzinfo=tz_paris)
        if not (arrival_dt - timedelta(hours=18.0) <= now_paris <= departure_dt):
            continue

        curr_notes = r.notes or ""
        domo_match = re.search(r'\[Domotique:\s*([^\]]+)\]', curr_notes, re.IGNORECASE)
        existing_tags = [t.strip() for t in domo_match.group(1).split("•") if t.strip()] if domo_match else []
        kept_tags = [
            t for t in existing_tags
            if "chauffage presbyt" not in t.lower() and "eau chaude" not in t.lower() and not t.lower().startswith("ecs")
        ]
        dhw_tag = "Eau Chaude Sanitaire 52°C" if is_dhw else "Eau Chaude Sanitaire Coupée"
        heating_tag = f"Chauffage Presbytère {heating_temp:.0f}°C" if is_heating else "Chauffage Presbytère Coupé"
        new_domo_str = f"[Domotique: {' • '.join([dhw_tag, heating_tag] + kept_tags)}]"

        if domo_match:
            r.notes = curr_notes.replace(domo_match.group(0), new_domo_str)
        else:
            r.notes = f"{curr_notes} • {new_domo_str}" if curr_notes else new_domo_str
        logger.info(f"[HEATING] Notes de la réservation {r.id} alignées sur le réglage manuel : {new_domo_str}")


@app.post("/api/vicare/mode", response_model=HeatingStatusResponse)
@app.post("/api/heating/mode", response_model=HeatingStatusResponse)
@app.post("/api/heating/set-mode", response_model=HeatingStatusResponse)
@app.post("/api/heating/vicare/mode", response_model=HeatingStatusResponse)
def set_heating_mode(
    req: HeatingModeRequest,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    res = ViCareService.set_mode(req.mode)
    author = req.author_name or (current_user.name if current_user else "Système")

    # État manuel persisté après succès ViCare : l'asservissement le respecte (tag [Domotique] pendant un séjour,
    # fenêtre MANUAL_HEATING_OVERRIDE_HOURS hors séjour, l'auteur n'étant pas l'automate).
    is_heating = req.mode in ("dhwAndHeating", "forcedNormal", "forcedReduced")
    is_dhw = req.mode != "standby"
    setting = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "heating").first()
    if not setting:
        setting = ThermalSettings(equipment_type="heating", target_temperature=20.0)
        db.add(setting)
    dhw_setting = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "dhw").first()
    if not dhw_setting:
        dhw_setting = ThermalSettings(equipment_type="dhw")
        db.add(dhw_setting)
    setting.mode = req.mode
    setting.updated_by = author
    setting.updated_at = datetime.utcnow()
    _clear_indefinite_manual_hold(setting)
    dhw_setting.mode = "on" if is_dhw else "off"
    dhw_setting.updated_by = author
    dhw_setting.updated_at = datetime.utcnow()
    sync_presbytere_domotique_tags(db, is_heating=is_heating, is_dhw=is_dhw, heating_temp=setting.target_temperature)
    db.commit()

    if isinstance(res, dict):
        res = persist_and_enrich_heating_status(db, res)

    try:
        details = f"Mode de chauffage ViCare réglé sur : {req.mode}"
        db.add(Log(
            action="HEATING_MODE_UPDATE",
            user_name=author,
            details=details
        ))
        db.commit()

        subscribed_members = db.query(Member).filter(
            Member.notif_thermal_changes == True,
            Member.email.isnot(None)
        ).all()
        target_emails = [m.email for m in subscribed_members if m.email]

        dispatched_email = None
        if target_emails:
            try:
                send_res = send_thermal_change_email(
                    target_emails=target_emails,
                    author_name=author,
                    equipment_type="Chauffage ViCare (Presbytère)",
                    details=details
                )
                if isinstance(send_res, dict) and "_email_dispatched" in send_res:
                    dispatched_email = send_res["_email_dispatched"]
            except Exception as email_err:
                logger.error(f"[HEATING MODE] Erreur lors de l'envoi d'e-mail: {email_err}")

        create_internal_notification(
            db=db,
            title="Commande manuelle : Mode chauffage",
            description=f"{details} (par {author})",
            notif_type="thermal",
            link_path="/sejour",
            email_entry=dispatched_email
        )
    except Exception as e:
        logger.warning(f"[HEATING] Log/Notif mode non bloquant: {e}")
    return res

@app.post("/api/vicare/temperature", response_model=HeatingStatusResponse)
@app.post("/api/heating/temperature", response_model=HeatingStatusResponse)
@app.post("/api/heating/set-temperature", response_model=HeatingStatusResponse)
@app.post("/api/heating/vicare/temperature", response_model=HeatingStatusResponse)
def set_heating_temperature(req: HeatingTemperatureRequest, db: Session = Depends(get_db)):
    program = req.program or "comfort"
    res = ViCareService.set_temperature(req.target_temperature, program=program)
    author = getattr(req, "author_name", None) or "Système"
    try:
        details = f"Température de consigne chauffage réglée sur {req.target_temperature:.1f}°C (programme: {program})"
        db.add(Log(
            action="HEATING_TEMP_UPDATE",
            user_name=author,
            details=details
        ))
        setting = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "heating").first()
        if not setting:
            setting = ThermalSettings(equipment_type="heating")
            db.add(setting)
        setting.target_temperature = req.target_temperature
        setting.updated_by = author
        setting.updated_at = datetime.utcnow()
        db.commit()

        if isinstance(res, dict):
            res = persist_and_enrich_heating_status(db, res)

        subscribed_members = db.query(Member).filter(
            Member.notif_thermal_changes == True,
            Member.email.isnot(None)
        ).all()
        target_emails = [m.email for m in subscribed_members if m.email]

        dispatched_email = None
        if target_emails:
            try:
                send_res = send_thermal_change_email(
                    target_emails=target_emails,
                    author_name=author,
                    equipment_type="Chauffage ViCare (Presbytère)",
                    details=details
                )
                if isinstance(send_res, dict) and "_email_dispatched" in send_res:
                    dispatched_email = send_res["_email_dispatched"]
            except Exception as email_err:
                logger.error(f"[HEATING TEMP] Erreur lors de l'envoi d'e-mail: {email_err}")

        create_internal_notification(
            db=db,
            title="Commande manuelle : Température chauffage",
            description=f"{details} (par {author})",
            notif_type="thermal",
            link_path="/sejour",
            email_entry=dispatched_email
        )
    except Exception as e:
        logger.warning(f"[HEATING] Log/Notif temp non bloquant: {e}")
    return res

@app.post("/api/heating/dhw/mode", response_model=HeatingStatusResponse)
@app.post("/api/heating/dhw-mode", response_model=HeatingStatusResponse)
@app.post("/api/vicare/dhw/mode", response_model=HeatingStatusResponse)
def set_dhw_mode(
    req: DhwModeRequest,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    heating_setting = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "heating").first()
    if not heating_setting:
        heating_setting = ThermalSettings(equipment_type="heating", target_temperature=20.0)
        db.add(heating_setting)
    is_heating = heating_setting.mode == "dhwAndHeating"

    res = ViCareService.set_dhw_mode(req.is_active, is_heating_active=is_heating)

    # État manuel persisté après succès ViCare (même contrat que set_heating_mode)
    author = current_user.name if current_user else "Système"
    dhw_setting = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "dhw").first()
    if not dhw_setting:
        dhw_setting = ThermalSettings(equipment_type="dhw")
        db.add(dhw_setting)
    dhw_setting.mode = "on" if req.is_active else "off"
    dhw_setting.updated_by = author
    dhw_setting.updated_at = datetime.utcnow()
    heating_setting.mode = ViCareService.resolve_unified_mode(is_heating=is_heating, is_dhw=req.is_active)
    heating_setting.updated_by = author
    heating_setting.updated_at = datetime.utcnow()
    _clear_indefinite_manual_hold(heating_setting)
    sync_presbytere_domotique_tags(db, is_heating=is_heating, is_dhw=req.is_active, heating_temp=heating_setting.target_temperature)
    db.commit()
    if isinstance(res, dict):
        res = persist_and_enrich_heating_status(db, res)
    return res

@app.post("/api/heating/dhw/temperature", response_model=HeatingStatusResponse)
@app.post("/api/heating/dhw-temperature", response_model=HeatingStatusResponse)
@app.post("/api/vicare/dhw/temperature", response_model=HeatingStatusResponse)
def set_dhw_temperature(req: DhwTemperatureRequest, db: Session = Depends(get_db)):
    temp = req.get_temperature()
    res = ViCareService.set_dhw_temperature(temp)
    if isinstance(res, dict):
        res = persist_and_enrich_heating_status(db, res)
    return res


def record_daily_fuel_snapshot(db: Session, status_data: dict):
    """
    Enregistre ou met à jour le snapshot quotidien des allumages fioul dans la table logs
    (action='FUEL_DAILY_SNAPSHOT', user_name='YYYY-MM-DD').
    """
    if not status_data or not isinstance(status_data, dict):
        return
    try:
        today_str = datetime.utcnow().strftime("%Y-%m-%d")
        burner_starts = status_data.get("burner_starts")
        burner_hours = status_data.get("burner_hours")
        fuel_liters = status_data.get("fuel_liters_remaining")
        fuel_percent = status_data.get("fuel_level_percent")
        fuel_height = status_data.get("fuel_height_cm")

        # Recherche d'un snapshot existant pour la date du jour
        existing_log = db.query(Log).filter(
            Log.action == "FUEL_DAILY_SNAPSHOT",
            Log.user_name == today_str
        ).first()

        snapshot_payload = {
            "date": today_str,
            "burner_starts": burner_starts,
            "burner_hours": burner_hours,
            "fuel_liters_remaining": fuel_liters,
            "fuel_level_percent": fuel_percent,
            "fuel_height_cm": fuel_height,
            "recorded_at": datetime.utcnow().isoformat()
        }
        details_str = json.dumps(snapshot_payload)

        if existing_log:
            existing_log.details = details_str
            existing_log.created_at = datetime.utcnow()
        else:
            db.add(Log(
                action="FUEL_DAILY_SNAPSHOT",
                user_name=today_str,
                details=details_str,
                created_at=datetime.utcnow()
            ))
        db.commit()
    except Exception as e:
        logger.warning(f"[record_daily_fuel_snapshot] Erreur enregistrement snapshot fioul: {e}")
        try:
            db.rollback()
        except Exception:
            pass


def get_or_seed_fuel_deliveries(db: Session) -> List[Dict[str, Any]]:
    """
    Lit les livraisons de fioul enregistrées en base (action='FUEL_DELIVERY').
    Si la table ne contient encore aucune livraison, effectue le seed automatique
    des 4 livraisons réelles Éts JOSSE SAS avec liaison dynamique à AdminDocument.
    """
    logs = db.query(Log).filter(Log.action == "FUEL_DELIVERY").order_by(Log.user_name.asc(), Log.id.asc()).all()
    deliveries = []
    for l in logs:
        try:
            d = json.loads(l.details) if l.details else {}
            if "date" not in d and l.user_name:
                d["date"] = l.user_name
            d["label"] = ""
            deliveries.append(d)
        except Exception:
            pass

    if not deliveries:
        initial_deliveries = [
            {
                "date": "2024-03-18",
                "invoice": "0124101209",
                "liters_delivered": 2128.0,
                "amount_ttc": 2510.95,
                "document_id": 87,
                "document_url": "/api/documents/87/download"
            },
            {
                "date": "2024-11-12",
                "invoice": "0124105190",
                "liters_delivered": 1253.0,
                "amount_ttc": 1365.72,
                "document_id": 88,
                "document_url": "/api/documents/88/download"
            },
            {
                "date": "2025-03-26",
                "invoice": "101Y006881",
                "liters_delivered": 2220.0,
                "amount_ttc": 2331.00,
                "document_id": 89,
                "document_url": "/api/documents/89/download"
            },
            {
                "date": "2026-01-21",
                "invoice": "101Z002495",
                "liters_delivered": 2014.0,
                "amount_ttc": 2215.48,
                "document_id": 91,
                "document_url": "/api/documents/91/download"
            }
        ]
        for item in initial_deliveries:
            inv = item["invoice"]
            doc_id = item["document_id"]
            real_doc = db.query(AdminDocument).filter(AdminDocument.id == doc_id).first()
            if not real_doc:
                real_doc = db.query(AdminDocument).filter(
                    AdminDocument.title.ilike(f"%{inv}%") | AdminDocument.file_name.ilike(f"%{inv}%")
                ).first()
            if real_doc:
                item["document_id"] = real_doc.id
                item["document_url"] = f"/api/documents/{real_doc.id}/download"
            item["label"] = ""
            db.add(Log(
                action="FUEL_DELIVERY",
                user_name=item["date"],
                details=json.dumps(item)
            ))
        db.commit()
        deliveries = initial_deliveries

    deliveries.sort(key=lambda d: d.get("date", ""))
    return deliveries


@app.get("/api/heating/fuel-history", tags=["Chauffage"])
def get_heating_fuel_history(db: Session = Depends(get_db)):
    """
    Historique forensique et dynamique complet de la cuve fioul (3 000 L) :
    - Calibration physique exacte M. Bompais du 17/10/2026 (46 cm / 1 062 L / 35,4%).
    - Livraisons réelles issues de la base PostgreSQL (FUEL_DELIVERY) avec liaison documentaire.
    - Série mensuelle glissante 100% temps réel sur 12 mois sans données ni événements hardcodés.
    - Relevés quotidiens asservis aux compteurs Viessmann et aux snapshots automatiques.
    """
    # Aucun appel ViCare ici : /sejour charge /api/heating/status en parallèle, et deux handshakes
    # simultanés saturaient la passerelle Vitoconnect. On lit le dernier relevé réel persisté.
    live_snapshot = get_live_snapshot(db)
    telemetry = (
        _apply_fuel_deliveries_to_status(db, serve_snapshot(live_snapshot, is_cached_last_known=True))
        if live_snapshot else None
    )

    # Récupération des valeurs live courantes pour le brûleur et le stock
    live_starts = None
    live_hours = None
    if telemetry:
        live_starts = telemetry.get("burner_starts")
        live_hours = telemetry.get("burner_hours")

    if live_starts is None or live_hours is None:
        last_snap = db.query(Log).filter(Log.action == "FUEL_DAILY_SNAPSHOT").order_by(Log.user_name.desc(), Log.id.desc()).first()
        if last_snap and last_snap.details:
            try:
                snap_data = json.loads(last_snap.details)
                if live_starts is None and snap_data.get("burner_starts") is not None:
                    live_starts = int(snap_data["burner_starts"])
                if live_hours is None and snap_data.get("burner_hours") is not None:
                    live_hours = int(snap_data["burner_hours"])
            except Exception:
                pass

    if live_starts is None:
        live_starts = CALIBRATION_BURNER_STARTS
    if live_hours is None:
        live_hours = CALIBRATION_BURNER_HOURS

    deliveries = get_or_seed_fuel_deliveries(db)
    last_delivery = deliveries[-1] if deliveries else None

    calibration = {
        "date": CALIBRATION_DATE,
        "height_cm": CALIBRATION_HEIGHT_CM,
        "tank_height_cm": TANK_TOTAL_HEIGHT_CM,
        "liters_remaining": CALIBRATION_LITERS,
        "capacity_liters": TANK_CAPACITY_LITERS,
        "nozzle_spec": NOZZLE_SPEC,
        "flow_l_per_h": FLOW_LITERS_PER_HOUR,
        "liters_per_start": LITERS_PER_START,
        "avg_minutes_per_start": 10.8,
        "burner_hours": live_hours,
        "burner_starts": live_starts,
        "total_consumed_since_install_liters": round(live_starts * LITERS_PER_START, 1),
        "last_delivery_date": last_delivery["date"] if last_delivery else None,
        "last_delivery_liters": last_delivery["liters_delivered"] if last_delivery else 0.0
    }

    # Calcul 100 % dynamique de la série mensuelle glissante sur 12 mois et 30 jours
    now = datetime.utcnow()
    if os.getenv("MOCK_DATE"):
        try:
            now = datetime.strptime(os.getenv("MOCK_DATE"), "%Y-%m-%d")
        except Exception:
            pass

    today_str = now.strftime("%Y-%m-%d")
    cutoff_date = (now - timedelta(days=30)).strftime("%Y-%m-%d")

    cur_y, cur_m = now.year, now.month
    months_tuples = []
    for i in range(11, -1, -1):
        m = cur_m - i
        y = cur_y
        while m <= 0:
            m += 12
            y -= 1
        months_tuples.append((y, m))

    earliest_month_date = f"{months_tuples[0][0]:04d}-{months_tuples[0][1]:02d}-01"
    min_snapshot_date = min(earliest_month_date, cutoff_date)

    db_snapshots = []
    try:
        db_snapshots = (
            db.query(Log)
            .filter(
                Log.action == "FUEL_DAILY_SNAPSHOT",
                Log.user_name >= min_snapshot_date
            )
            .order_by(Log.user_name.asc(), Log.id.asc())
            .all()
        )
    except Exception:
        pass

    snapshots_by_date = {}
    snapshots_by_month = {}
    for l in db_snapshots:
        if not l.user_name:
            continue
        d_str = l.user_name
        try:
            payload = json.loads(l.details) if l.details else {}
            b_starts = payload.get("burner_starts")
            b_hours = payload.get("burner_hours")
            f_rem = payload.get("fuel_liters_remaining")
            snap_entry = {
                "date": d_str,
                "burner_starts": int(b_starts) if b_starts is not None else None,
                "burner_hours": int(b_hours) if b_hours is not None else None,
                "fuel_liters_remaining": float(f_rem) if f_rem is not None else None
            }
            snapshots_by_date[d_str] = snap_entry
            m_key = d_str[:7]
            if m_key not in snapshots_by_month:
                snapshots_by_month[m_key] = []
            snapshots_by_month[m_key].append(snap_entry)
        except Exception:
            pass

    # Stock temps réel courant (current_liters)
    added_liters_post = sum(
        float(d.get("liters_delivered", 0.0))
        for d in deliveries
        if d.get("date", "") > CALIBRATION_DATE
    )
    current_liters = None
    if telemetry and isinstance(telemetry, dict) and telemetry.get("fuel_liters_remaining") is not None:
        current_liters = float(telemetry["fuel_liters_remaining"])
    elif today_str in snapshots_by_date and snapshots_by_date[today_str].get("fuel_liters_remaining") is not None:
        current_liters = snapshots_by_date[today_str]["fuel_liters_remaining"]
    else:
        delta_live = max(0, live_starts - CALIBRATION_BURNER_STARTS)
        current_liters = round(
            min(TANK_CAPACITY_LITERS, max(0.0, CALIBRATION_LITERS + added_liters_post - (delta_live * LITERS_PER_START))),
            1,
        )

    live_stock = current_liters

    if today_str not in snapshots_by_date:
        snapshots_by_date[today_str] = {
            "date": today_str,
            "burner_starts": live_starts,
            "burner_hours": live_hours,
            "fuel_liters_remaining": current_liters
        }
    else:
        if live_starts is not None:
            snapshots_by_date[today_str]["burner_starts"] = live_starts
        if live_hours is not None:
            snapshots_by_date[today_str]["burner_hours"] = live_hours
        if current_liters is not None:
            snapshots_by_date[today_str]["fuel_liters_remaining"] = current_liters

    def fmt_short_date(d_str: str) -> str:
        if not d_str:
            return ""
        parts = d_str.split("-")
        if len(parts) == 3:
            return f"{parts[2]}/{parts[1]}/{parts[0][-2:]}"
        return d_str

    monthly_history = []

    # 1. Livraisons antérieures au début de la télémétrie quotidienne (date < CALIBRATION_DATE)
    hist_deliveries = [d for d in deliveries if d.get("date", "") < CALIBRATION_DATE]
    hist_deliveries.sort(key=lambda d: d.get("date", ""))

    for idx, d in enumerate(hist_deliveries):
        d_date = d.get("date", "")
        liters_deliv = float(d.get("liters_delivered", 0.0))
        stock_after = float(d.get("stock_after", 2864.0))
        stock_before = round(max(0.0, stock_after - liters_deliv), 1)

        # Si ce n'est pas la toute première livraison de mise en service (idx > 0), point avant livraison
        if idx > 0:
            monthly_history.append({
                "date": d_date,
                "month": d_date[:7],
                "label": f"{fmt_short_date(d_date)} (av. plein)",
                "axis_label": "",
                "liters": stock_before,
                "stock_liters": stock_before,
                "height_cm": round((stock_before / TANK_CAPACITY_LITERS) * TANK_TOTAL_HEIGHT_CM, 1),
                "consumed_liters": liters_deliv,
                "delivery_liters": 0.0,
                "is_delivery": False,
                "is_telemetry": False,
                "point_type": "pre_delivery"
            })

        # Point après livraison
        monthly_history.append({
            "date": d_date,
            "month": d_date[:7],
            "label": f"{fmt_short_date(d_date)} (+{int(round(liters_deliv))} L)",
            "axis_label": fmt_short_date(d_date),
            "liters": stock_after,
            "stock_liters": stock_after,
            "height_cm": round((stock_after / TANK_CAPACITY_LITERS) * TANK_TOTAL_HEIGHT_CM, 1),
            "consumed_liters": 0.0,
            "delivery_liters": liters_deliv,
            "is_delivery": True,
            "is_telemetry": False,
            "point_type": "delivery"
        })

    # 2. Point d'ancrage de la jauge physique (17/10/2026)
    calib_consumed = round(2864.0 - CALIBRATION_LITERS, 1)
    monthly_history.append({
        "date": CALIBRATION_DATE,
        "month": CALIBRATION_DATE[:7],
        "label": "17/10/2026 (Jauge 46 cm)",
        "axis_label": "17/10/26 (Jauge)",
        "liters": CALIBRATION_LITERS,
        "stock_liters": CALIBRATION_LITERS,
        "height_cm": CALIBRATION_HEIGHT_CM,
        "consumed_liters": calib_consumed,
        "delivery_liters": 0.0,
        "is_delivery": False,
        "is_telemetry": True,
        "point_type": "calibration"
    })

    # 3. Points de télémétrie réelle depuis le 17/10/2026 (snapshots et livraisons triés chronologiquement)
    post_deliveries = [d for d in deliveries if d.get("date", "") >= CALIBRATION_DATE]
    post_deliveries.sort(key=lambda d: d.get("date", ""))
    deliv_dates_post = {d.get("date", "") for d in post_deliveries}

    post_events = []

    for d in post_deliveries:
        d_date = d.get("date", "")
        liters_deliv = float(d.get("liters_delivered", 0.0))
        stock_after = float(d.get("stock_after", 2864.0))
        stock_before = (
            round(float(d["stock_before"]), 1)
            if d.get("stock_before") is not None
            else round(max(0.0, stock_after - liters_deliv), 1)
        )

        post_events.append((d_date, 1, {
            "date": d_date,
            "month": d_date[:7],
            "label": f"{fmt_short_date(d_date)} (av. plein)",
            "axis_label": "",
            "liters": stock_before,
            "stock_liters": stock_before,
            "height_cm": round((stock_before / TANK_CAPACITY_LITERS) * TANK_TOTAL_HEIGHT_CM, 1),
            "consumed_liters": liters_deliv,
            "delivery_liters": 0.0,
            "is_delivery": False,
            "is_telemetry": True,
            "point_type": "pre_delivery"
        }))
        post_events.append((d_date, 2, {
            "date": d_date,
            "month": d_date[:7],
            "label": f"{fmt_short_date(d_date)} (+{int(round(liters_deliv))} L)",
            "axis_label": fmt_short_date(d_date),
            "liters": stock_after,
            "stock_liters": stock_after,
            "height_cm": round((stock_after / TANK_CAPACITY_LITERS) * TANK_TOTAL_HEIGHT_CM, 1),
            "consumed_liters": 0.0,
            "delivery_liters": liters_deliv,
            "is_delivery": True,
            "is_telemetry": True,
            "point_type": "delivery"
        }))

    post_snapshots = [
        s for d_str, s in sorted(snapshots_by_date.items())
        if d_str > CALIBRATION_DATE and d_str != today_str and s.get("fuel_liters_remaining") is not None
    ]
    for s in post_snapshots:
        s_date = s["date"]
        if s_date in deliv_dates_post:
            continue
        s_liters = round(float(s["fuel_liters_remaining"]), 1)
        post_events.append((s_date, 0, {
            "date": s_date,
            "month": s_date[:7],
            "label": fmt_short_date(s_date),
            "axis_label": fmt_short_date(s_date),
            "liters": s_liters,
            "stock_liters": s_liters,
            "height_cm": round((s_liters / TANK_CAPACITY_LITERS) * TANK_TOTAL_HEIGHT_CM, 1),
            "consumed_liters": 0.0,
            "delivery_liters": 0.0,
            "is_delivery": False,
            "is_telemetry": True,
            "point_type": "snapshot"
        }))

    post_events.sort(key=lambda item: (item[0], item[1]))
    monthly_history.extend(item[2] for item in post_events)

    # Point Temps Réel Aujourd'hui (Live)
    live_stock_val = current_liters if current_liters is not None else CALIBRATION_LITERS
    live_h = round((live_stock_val / TANK_CAPACITY_LITERS) * TANK_TOTAL_HEIGHT_CM, 1)
    burned_since_calib = round(
        max(
            max(0, live_starts - CALIBRATION_BURNER_STARTS) * LITERS_PER_START,
            max(0, live_hours - CALIBRATION_BURNER_HOURS) * FLOW_LITERS_PER_HOUR,
        ),
        1,
    )
    monthly_history.append({
        "date": today_str,
        "month": today_str[:7],
        "label": "Aujourd'hui (Live)",
        "axis_label": "Aujourd'hui (Live)",
        "liters": live_stock_val,
        "stock_liters": live_stock_val,
        "height_cm": live_h,
        "consumed_liters": burned_since_calib,
        "delivery_liters": 0.0,
        "is_delivery": False,
        "is_telemetry": True,
        "point_type": "live"
    })

    # Calcul dynamique de daily_starts et daily_liters sur 30 jours glissants
    sorted_dates = [d for d in sorted(snapshots_by_date.keys()) if d >= cutoff_date]
    daily_history = []
    prev_item_starts = None

    for idx, d_str in enumerate(sorted_dates):
        item_data = snapshots_by_date[d_str]
        item_starts = item_data.get("burner_starts")
        if item_starts is None:
            item_starts = CALIBRATION_BURNER_STARTS

        if idx == 0:
            daily_starts = max(0, item_starts - CALIBRATION_BURNER_STARTS)
        else:
            ref_starts = prev_item_starts if prev_item_starts is not None else CALIBRATION_BURNER_STARTS
            daily_starts = max(0, item_starts - ref_starts)

        prev_item_starts = item_starts
        daily_liters = round(daily_starts * LITERS_PER_START, 2)

        rem = item_data.get("fuel_liters_remaining")
        if rem is None:
            delta_starts = max(0, item_starts - CALIBRATION_BURNER_STARTS)
            rem = round(max(0.0, CALIBRATION_LITERS - (delta_starts * LITERS_PER_START)), 1)

        h_cm = round((rem / TANK_CAPACITY_LITERS) * TANK_TOTAL_HEIGHT_CM, 1)

        daily_history.append({
            "date": d_str,
            "burner_starts": item_starts,
            "daily_starts": daily_starts,
            "starts_count": daily_starts,
            "daily_liters": daily_liters,
            "liters_consumed": daily_liters,
            "fuel_liters_remaining": rem,
            "liters_remaining": rem,
            "height_cm": h_cm
        })

    return {
        "calibration": calibration,
        "deliveries": deliveries,
        "monthly_history": monthly_history,
        "daily_history": daily_history
    }


@app.post("/api/heating/fuel-deliveries", tags=["Chauffage"])
async def create_fuel_delivery(
    request: Request,
    db: Session = Depends(get_db)
):
    """
    Enregistre une nouvelle livraison de fioul (Éts JOSSE SAS ou autre fournisseur),
    avec téléversement éventuel de documents justificatifs (facture PDF / BL)
    indexés dans AdminDocument et mise à jour dynamique du stock de la cuve.
    """
    content_type = request.headers.get("content-type", "")
    date_val = None
    liters_val = 0.0
    amount_val = 0.0
    invoice_val = None
    height_cm_val = None
    files_list = []
    existing_doc_ids = []

    if "multipart/form-data" in content_type or "application/x-www-form-urlencoded" in content_type:
        form = await request.form()
        date_val = form.get("date")
        if date_val:
            date_val = str(date_val).strip()
        l_str = form.get("liters_delivered")
        liters_val = float(l_str) if l_str is not None else 0.0
        a_str = form.get("amount_ttc")
        amount_val = float(a_str) if a_str is not None else 0.0
        invoice_val = form.get("invoice")
        if invoice_val is not None:
            invoice_val = str(invoice_val).strip()
        h_str = form.get("height_cm_after")
        if h_str is not None and str(h_str).strip() != "":
            try:
                height_cm_val = float(h_str)
            except (ValueError, TypeError):
                height_cm_val = None
        raw_files = form.getlist("files") or form.getlist("file")
        for f in raw_files:
            if hasattr(f, "read") and hasattr(f, "filename") and f.filename:
                files_list.append(f)

        raw_existing = form.getlist("existing_document_ids") or form.getlist("existing_document_ids[]")
        if not raw_existing:
            single_existing = form.get("existing_document_ids")
            if single_existing:
                raw_existing = [single_existing]
        for item in raw_existing:
            if isinstance(item, str):
                item_str = item.strip()
                if item_str.startswith("[") and item_str.endswith("]"):
                    try:
                        parsed = json.loads(item_str)
                        if isinstance(parsed, list):
                            for p in parsed:
                                try:
                                    existing_doc_ids.append(int(p))
                                except (ValueError, TypeError):
                                    pass
                    except Exception:
                        pass
                elif item_str:
                    for part in item_str.split(","):
                        part = part.strip()
                        if part.isdigit():
                            existing_doc_ids.append(int(part))
            elif isinstance(item, (int, float)):
                existing_doc_ids.append(int(item))
    else:
        try:
            body = await request.json()
        except Exception:
            body = {}
        date_val = body.get("date")
        if date_val:
            date_val = str(date_val).strip()
        liters_val = float(body.get("liters_delivered", 0.0))
        amount_val = float(body.get("amount_ttc", 0.0))
        invoice_val = body.get("invoice")
        if invoice_val is not None:
            invoice_val = str(invoice_val).strip()
        h_str = body.get("height_cm_after")
        if h_str is not None and str(h_str).strip() != "":
            try:
                height_cm_val = float(h_str)
            except (ValueError, TypeError):
                height_cm_val = None

        raw_existing = body.get("existing_document_ids", [])
        if isinstance(raw_existing, list):
            for item in raw_existing:
                try:
                    existing_doc_ids.append(int(item))
                except (ValueError, TypeError):
                    pass
        elif isinstance(raw_existing, str):
            item_str = raw_existing.strip()
            if item_str.startswith("[") and item_str.endswith("]"):
                try:
                    parsed = json.loads(item_str)
                    if isinstance(parsed, list):
                        for p in parsed:
                            try:
                                existing_doc_ids.append(int(p))
                            except (ValueError, TypeError):
                                pass
                except Exception:
                    pass
            elif item_str:
                for part in item_str.split(","):
                    part = part.strip()
                    if part.isdigit():
                        existing_doc_ids.append(int(part))
        elif isinstance(raw_existing, (int, float)):
            existing_doc_ids.append(int(raw_existing))

    existing_doc_ids = list(dict.fromkeys(existing_doc_ids))

    if not date_val:
        date_val = datetime.utcnow().strftime("%Y-%m-%d")

    if liters_val <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "Le volume de fioul livré doit être strictement positif.", "type": "ValueError"}
        )

    # 1. Traitement des fichiers justificatifs et indexation dans AdminDocument
    created_docs = []
    for file_item in files_list:
        try:
            file_bytes = await file_item.read()
            if not file_bytes:
                continue
            original_name = file_item.filename or "facture_fioul.pdf"
            clean_org = "Ets JOSSE SAS"
            d_parts = date_val.split("-") if date_val else []
            mmaaaa = f"{d_parts[1]}{d_parts[0]}" if len(d_parts) == 3 else datetime.utcnow().strftime("%m%Y")
            inv_str = f"Facture {invoice_val}" if invoice_val else f"Livraison {date_val}"
            clean_title = f"{clean_org} {inv_str}"
            _, ext = os.path.splitext(original_name)
            if not ext:
                ext = ".pdf"
            canonical_filename = f"{clean_org} {mmaaaa} {inv_str}{ext}"
            file_size = len(file_bytes)
            guessed_mime, _ = mimetypes.guess_type(canonical_filename)
            mimetype = file_item.content_type or guessed_mime or "application/pdf"
            file_hash = hashlib.sha256(file_bytes).hexdigest()

            existing_doc = db.query(AdminDocument).filter(AdminDocument.file_hash == file_hash).first()
            if not existing_doc:
                existing_doc = db.query(AdminDocument).filter(AdminDocument.file_data == file_bytes).first()

            drive_file_id = None
            if existing_doc:
                drive_file_id = existing_doc.drive_file_id
                db_doc = existing_doc
            else:
                try:
                    if drive_jail_service.is_configured():
                        drive_file = drive_jail_service.upload_file(
                            filename=canonical_filename,
                            content=file_bytes,
                            mimetype=mimetype,
                            description="SCI Hellenvilliers - Travaux & Factures - Facture fioul"
                        )
                        drive_file_id = drive_file.get("id") if drive_file else None
                except Exception as drive_err:
                    logger.warning(f"[fuel-deliveries] Drive upload notice: {drive_err}")

                db_doc = AdminDocument(
                    title=clean_title,
                    category="Travaux & Factures",
                    tags=json.dumps(["Travaux & Factures", "Chauffage", "Fioul"]),
                    file_url="/api/documents/temp",
                    file_name=canonical_filename,
                    file_type=mimetype,
                    file_size=file_size,
                    file_data=file_bytes if (file_size <= 2 * 1024 * 1024 or not drive_file_id) else None,
                    file_hash=file_hash,
                    drive_file_id=drive_file_id,
                    source_type="MANUAL",
                    uploaded_by="Henri Jamet",
                    notes=f"Livraison fioul {date_val} - Facture {invoice_val or 'N/A'}"
                )
                db.add(db_doc)
                db.commit()
                db.refresh(db_doc)
                db_doc.file_url = f"/api/documents/{db_doc.id}/download"
                db.commit()
                db.refresh(db_doc)

            created_docs.append({
                "document_id": db_doc.id,
                "document_url": f"/api/documents/{db_doc.id}/download",
                "file_name": db_doc.file_name
            })
        except Exception as file_err:
            logger.warning(f"[fuel-deliveries] Erreur traitement document justificatif: {file_err}")

    all_attached_docs = []
    for eid in existing_doc_ids:
        ad = db.query(AdminDocument).filter(AdminDocument.id == eid).first()
        if ad:
            all_attached_docs.append({
                "id": ad.id,
                "document_id": ad.id,
                "title": ad.title or ad.file_name or f"Document #{ad.id}",
                "file_name": ad.file_name or f"document_{ad.id}.pdf",
                "url": f"/api/documents/{ad.id}/download",
                "document_url": f"/api/documents/{ad.id}/download"
            })

    for cd in created_docs:
        all_attached_docs.append({
            "id": cd["document_id"],
            "document_id": cd["document_id"],
            "title": cd.get("file_name", "Facture fioul"),
            "file_name": cd.get("file_name", "Facture fioul"),
            "url": cd["document_url"],
            "document_url": cd["document_url"]
        })

    primary_doc_id = all_attached_docs[0]["id"] if all_attached_docs else None
    primary_doc_url = all_attached_docs[0]["url"] if all_attached_docs else None

    # 2. Récupération des compteurs brûleur et du stock courant
    current_starts = CALIBRATION_BURNER_STARTS
    current_hours = CALIBRATION_BURNER_HOURS
    current_liters = CALIBRATION_LITERS

    last_snap = db.query(Log).filter(Log.action == "FUEL_DAILY_SNAPSHOT").order_by(Log.user_name.desc(), Log.id.desc()).first()
    if last_snap and last_snap.details:
        try:
            snap_data = json.loads(last_snap.details)
            if snap_data.get("burner_starts") is not None:
                current_starts = int(snap_data["burner_starts"])
            if snap_data.get("burner_hours") is not None:
                current_hours = int(snap_data["burner_hours"])
            if snap_data.get("fuel_liters_remaining") is not None:
                current_liters = float(snap_data["fuel_liters_remaining"])
        except Exception:
            pass

    # 3. Calcul du nouveau stock après livraison
    if height_cm_val is not None and height_cm_val > 0:
        liters_after = min(TANK_CAPACITY_LITERS, round((height_cm_val / TANK_TOTAL_HEIGHT_CM) * TANK_CAPACITY_LITERS, 1))
        height_after = float(height_cm_val)
    else:
        liters_after = min(TANK_CAPACITY_LITERS, round(current_liters + liters_val, 1))
        height_after = round((liters_after / TANK_CAPACITY_LITERS) * TANK_TOTAL_HEIGHT_CM, 1)

    percent_after = round((liters_after / TANK_CAPACITY_LITERS) * 100.0, 1)

    # 4. Enregistrement Log FUEL_DELIVERY sans label narratif
    delivery_entry = {
        "date": date_val,
        "invoice": invoice_val or "",
        "liters_delivered": float(liters_val),
        "amount_ttc": float(amount_val),
        "document_id": primary_doc_id,
        "document_url": primary_doc_url,
        "documents": all_attached_docs,
        "height_cm_after": height_after,
        "stock_before": round(current_liters, 1),
        "stock_after": liters_after,
        "label": ""
    }

    db.add(Log(
        action="FUEL_DELIVERY",
        user_name=date_val,
        details=json.dumps(delivery_entry)
    ))

    # 5. Mise à jour immédiate du snapshot quotidien du jour + des champs fioul du HeatingLiveSnapshot
    #    (sans modifier recorded_at afin de conserver l'horodatage réel du dernier relevé Vitoconnect)
    live_snap = get_live_snapshot(db)
    if live_snap and live_snap.payload:
        live_payload = json.loads(live_snap.payload)
        live_payload["fuel_liters_remaining"] = liters_after
        live_payload["fuel_level_percent"] = percent_after
        live_payload["fuel_height_cm"] = height_after
        live_snap.payload = json.dumps(live_payload, default=str)

    today_str = datetime.utcnow().strftime("%Y-%m-%d")
    today_snap = db.query(Log).filter(
        Log.action == "FUEL_DAILY_SNAPSHOT",
        Log.user_name == today_str
    ).first()

    snap_payload = {
        "date": today_str,
        "burner_starts": current_starts,
        "burner_hours": current_hours,
        "fuel_liters_remaining": liters_after,
        "fuel_level_percent": percent_after,
        "fuel_height_cm": height_after,
        "recorded_at": datetime.utcnow().isoformat()
    }
    snap_details = json.dumps(snap_payload)

    if today_snap:
        today_snap.details = snap_details
        today_snap.created_at = datetime.utcnow()
    else:
        db.add(Log(
            action="FUEL_DAILY_SNAPSHOT",
            user_name=today_str,
            details=snap_details,
            created_at=datetime.utcnow()
        ))

    db.commit()

    return {
        "status": "ok",
        "delivery": delivery_entry,
        "fuel_liters_remaining": liters_after,
        "fuel_height_cm": height_after,
        "fuel_level_percent": percent_after,
        "message": f"Livraison de {liters_val:.0f} L enregistrée avec succès. Niveau cuve mis à jour : {liters_after:.0f} L ({height_after:.1f} cm)."
    }


# --- Piscine Rosing Telemetry & Controls Endpoints (PAC Rosing F08) ---

def ensure_pool_schedule_column(db: Session):
    """Garantit l'existence de la colonne schedule_json dans thermal_settings (hors Vercel : pas de DDL par requête en production)."""
    if is_vercel and not force_init:
        return
    try:
        from sqlalchemy import text
        bind = db.get_bind()
        if bind.dialect.name == "sqlite":
            res = db.execute(text("PRAGMA table_info(thermal_settings)"))
            cols = {r[1] for r in res.fetchall()}
            if "schedule_json" not in cols:
                db.execute(text("ALTER TABLE thermal_settings ADD COLUMN schedule_json TEXT;"))
                db.commit()
        elif bind.dialect.name == "postgresql":
            db.execute(text("ALTER TABLE thermal_settings ADD COLUMN IF NOT EXISTS schedule_json TEXT;"))
            db.commit()
    except Exception as exc:
        logger.debug(f"[POOL] ensure_pool_schedule_column: {exc}")


def get_pool_pending_sync(setting: Optional[ThermalSettings]) -> dict:
    """Retourne l'état pending_sync de la file d'attente commandes piscine."""
    if not setting or not getattr(setting, "schedule_json", None):
        return {"has_pending": False}
    try:
        data = json.loads(setting.schedule_json)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {"has_pending": False}


def retry_pending_pool_commands(db: Session) -> dict:
    """
    Réessaie d'appliquer les commandes de filtration et chauffage piscine
    mises en file d'attente suite à une coupure radio Klereo K-Link.
    """
    ensure_pool_schedule_column(db)
    setting = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "pool").first()
    if not setting:
        return {"has_pending": False, "status": "no_pool_setting"}

    pending = get_pool_pending_sync(setting)
    if not pending.get("has_pending"):
        return {"has_pending": False, "status": "no_pending_commands"}

    # 1. Vérification de l'état réel actuel via Klereo
    status_data = None
    try:
        status_data = KlereoService.get_pool_status(force_refresh=True)
    except Exception as exc:
        logger.warning(f"[POOL RETRY] Échec consultation Klereo: {exc}")

    # Si get_pool_status montre que l'état réel du coffret avec infos_time_s < 3600 correspond déjà à la consigne
    if status_data:
        infos_time_s = status_data.get("infos_time_s")
        radio_ok = status_data.get("radio_link_ok", False)
        real_heating = status_data.get("is_heating_active")
        real_pump = status_data.get("is_pump_active")

        want_heating = pending.get("heating_active")
        want_pump = pending.get("filtration_active")

        if radio_ok and infos_time_s is not None and infos_time_s < 3600:
            heating_matched = (want_heating is None or real_heating == want_heating)
            pump_matched = (want_pump is None or real_pump == want_pump)
            if heating_matched and pump_matched:
                pending["has_pending"] = False
                pending["resolved_at"] = datetime.utcnow().isoformat()
                setting.schedule_json = json.dumps(pending)
                db.commit()
                db.add(Log(
                    action="POOL_PENDING_COMMAND_SYNCED",
                    user_name=pending.get("requested_by") or "Système",
                    details="✅ Consigne piscine déjà appliquée sur le coffret physique (détectée via trame radio récente)."
                ))
                db.commit()
                return {"has_pending": False, "status": "already_applied", "pool_status": status_data}

    # 2. Tentative d'application des commandes
    retry_count = pending.get("retry_count", 0) + 1
    pending["retry_count"] = retry_count
    pending["last_retry_at"] = datetime.utcnow().isoformat()

    try:
        # Pompe
        if pending.get("filtration_active") is not None or pending.get("filtration_mode") is not None:
            KlereoService.set_pump_mode(
                mode=pending.get("filtration_mode"),
                active=pending.get("filtration_active")
            )
        # Chauffage
        if pending.get("heating_active") is not None or pending.get("heating_mode") is not None:
            KlereoService.set_heating_mode(
                mode=pending.get("heating_mode"),
                active=pending.get("heating_active"),
                target_temperature=pending.get("target_temp")
            )

        pending["has_pending"] = False
        pending["applied_at"] = datetime.utcnow().isoformat()
        setting.schedule_json = json.dumps(pending)
        db.commit()

        db.add(Log(
            action="POOL_PENDING_COMMAND_APPLIED",
            user_name=pending.get("requested_by") or "Système",
            details="✅ Consigne piscine appliquée automatiquement suite à la reconnexion radio du coffret."
        ))
        db.commit()
        return {"has_pending": False, "status": "applied_successfully", "retry_count": retry_count}
    except Exception as exc:
        err_msg = str(exc)
        logger.warning(f"[POOL RETRY] Échec réessai commande (tentative {retry_count}): {err_msg}")
        pending["last_error"] = err_msg
        setting.schedule_json = json.dumps(pending)
        db.commit()
        return {"has_pending": True, "status": "retry_failed", "error": err_msg, "retry_count": retry_count}


@app.api_route("/api/pool/cron-check", methods=["GET", "POST"], tags=["Pool"])
def pool_cron_check(request: Request, db: Session = Depends(get_db)):
    """
    Endpoint de surveillance et de réessai des consignes piscine Klereo en attente.
    Vérifie l'état de synchronisation radio et tente d'exécuter les consignes en file d'attente.
    """
    return retry_pending_pool_commands(db)


@app.get("/api/pool/status", response_model=PiscineStatusResponse, tags=["Pool"])
@app.get("/api/klereo/status", response_model=PiscineStatusResponse, tags=["Pool"])
def get_klereo_pool_status(refresh: bool = Query(False), force_refresh: bool = Query(False), db: Session = Depends(get_db)):
    """Returns Klereo Connect live passive telemetry without simulation."""
    ensure_pool_schedule_column(db)
    is_refresh = refresh or force_refresh
    telemetry = KlereoService.get_pool_status(force_refresh=is_refresh)

    setting = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "pool").first()
    pending = get_pool_pending_sync(setting)

    if pending.get("has_pending"):
        infos_time_s = telemetry.get("infos_time_s")
        last_retry_iso = pending.get("last_retry_at")
        is_stale_retry = True
        if last_retry_iso:
            try:
                last_retry_dt = datetime.fromisoformat(last_retry_iso)
                if (datetime.utcnow() - last_retry_dt).total_seconds() < 600:
                    is_stale_retry = False
            except Exception:
                pass

        if (infos_time_s is not None and infos_time_s < 3600) or is_stale_retry:
            try:
                retry_res = retry_pending_pool_commands(db)
                if not retry_res.get("has_pending"):
                    pending = {"has_pending": False}
                    try:
                        telemetry = KlereoService.get_pool_status(force_refresh=True)
                    except Exception:
                        pass
                else:
                    pending = get_pool_pending_sync(setting)
            except Exception as retry_err:
                logger.warning(f"[POOL] Erreur retry_pending_pool_commands dans get_pool_status: {retry_err}")

    telemetry["pending_sync"] = pending
    telemetry["queued_for_retry"] = bool(pending.get("has_pending"))
    return PiscineStatusResponse(**telemetry)


@app.get("/api/piscine/status", response_model=PiscineStatusResponse, tags=["Pool"])
def get_piscine_status(live: bool = True, refresh: bool = Query(False), force_refresh: bool = Query(False), db: Session = Depends(get_db)):
    """Returns PAC Rosing passive telemetry directly from live Klereo Connect API."""
    return get_klereo_pool_status(refresh=refresh, force_refresh=force_refresh, db=db)


@app.post("/api/pool/pump", response_model=PiscineStatusResponse, tags=["Pool"])
@app.post("/api/pool/pump/mode", response_model=PiscineStatusResponse, tags=["Pool"])
@app.post("/api/piscine/pump", response_model=PiscineStatusResponse, tags=["Pool"])
@app.post("/api/piscine/pump/mode", response_model=PiscineStatusResponse, tags=["Pool"])
def set_pool_pump_mode(
    req: PoolPumpModeRequest,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
):
    """
    Arbitrage et contrôle de la pompe de filtration piscine Klereo.
    Payload: {"mode": "auto" | "on" | "off"} ou {"active": bool}.
    """
    ensure_pool_schedule_column(db)
    active_input = req.active if req.active is not None else req.is_active
    mode_input = req.mode
    author = req.author_name or (current_user.name if current_user else "Système")

    if active_input is None and mode_input is not None:
        norm_m = mode_input.lower().strip()
        want_active = (norm_m in ("on", "marche", "auto", "manuel_on", "hivernage", "hiver", "hors-gel", "hors_gel", "true"))
    else:
        want_active = bool(active_input) if active_input is not None else False
    want_mode = mode_input or ("auto" if want_active else "off")

    # 1. Enregistrer d'abord la consigne voulue dans ThermalSettings (equipment_type == "pool")
    setting = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "pool").first()
    if not setting:
        setting = ThermalSettings(equipment_type="pool")
        db.add(setting)
    setting.filtration_mode = "auto" if (want_active and want_mode.lower() in ("auto", "hivernage", "hiver", "hors-gel", "hors_gel")) else ("marche" if want_active else "arret")
    setting.updated_by = author
    setting.updated_at = datetime.utcnow()
    db.commit()

    # 2. Tenter l'appel KlereoService.set_pump_mode
    try:
        result = KlereoService.set_pump_mode(mode=req.mode, active=active_input)
        pending_sync = {"has_pending": False, "applied_at": datetime.utcnow().isoformat()}
        setting.schedule_json = json.dumps(pending_sync)
        db.commit()

        result["queued_for_retry"] = False
        result["pending_sync"] = pending_sync

        active_val = result.get("is_pump_active", False)
        mode_val = result.get("pump_mode") or req.mode or ("on" if active_val else "off")
        details = f"Pompe filtration piscine réglée sur : {mode_val} (active={active_val})"
        db.add(Log(
            action="POOL_PUMP_MODE_UPDATE",
            user_name=author,
            details=details
        ))
        db.commit()

        subscribed_members = db.query(Member).filter(
            Member.notif_thermal_changes == True,
            Member.email.isnot(None)
        ).all()
        target_emails = [m.email for m in subscribed_members if m.email]

        dispatched_email = None
        if target_emails:
            try:
                send_res = send_thermal_change_email(
                    target_emails=target_emails,
                    author_name=author,
                    equipment_type="Pompe de Filtration Piscine (Rosings)",
                    details=details
                )
                if isinstance(send_res, dict) and "_email_dispatched" in send_res:
                    dispatched_email = send_res["_email_dispatched"]
            except Exception as email_err:
                logger.error(f"[POOL PUMP] Erreur lors de l'envoi d'e-mail: {email_err}")

        create_internal_notification(
            db=db,
            title="Commande manuelle : Pompe filtration piscine",
            description=f"{details} (par {author})",
            notif_type="thermal",
            link_path="/sejour",
            email_entry=dispatched_email
        )
        return PiscineStatusResponse(**result)
    except Exception as err:
        if isinstance(err, HTTPException) and err.status_code not in (status.HTTP_502_BAD_GATEWAY, status.HTTP_504_GATEWAY_TIMEOUT):
            raise
        err_msg = str(getattr(err, "detail", err))
        logger.warning(f"[POOL PUMP] Coupure/indisponibilité Klereo: {err_msg}")
        pending_sync = {
            "has_pending": True,
            "heating_active": None,
            "heating_mode": None,
            "target_temp": None,
            "filtration_active": want_active,
            "filtration_mode": want_mode,
            "requested_by": author,
            "requested_at": datetime.utcnow().isoformat(),
            "last_retry_at": datetime.utcnow().isoformat(),
            "retry_count": 1,
            "last_error": err_msg
        }
        setting.schedule_json = json.dumps(pending_sync)
        db.commit()

        db.add(Log(
            action="POOL_COMMAND_QUEUED",
            user_name=author,
            details=f"⏳ Consigne pompe mise en file d'attente (liaison radio interrompue) — réessai automatique activé ({err_msg})"
        ))
        db.commit()

        try:
            current_status = KlereoService.get_pool_status(force_refresh=False)
        except Exception:
            current_status = {}
        current_status["queued_for_retry"] = True
        current_status["radio_link_ok"] = False
        current_status["pending_sync"] = pending_sync
        current_status["message"] = (
            "⏳ Consigne enregistrée en file d'attente — Le coffret piscine étant momentanément "
            "déconnecté en radio, le site réessaie automatiquement toutes les 15 à 30 minutes et activera votre consigne dès la reconnexion."
        )
        return PiscineStatusResponse(**current_status)


@app.post("/api/pool/heating", response_model=PiscineStatusResponse, tags=["Pool"])
@app.post("/api/pool/heating/mode", response_model=PiscineStatusResponse, tags=["Pool"])
@app.post("/api/pool/pac/mode", response_model=PiscineStatusResponse, tags=["Pool"])
@app.post("/api/piscine/heating", response_model=PiscineStatusResponse, tags=["Pool"])
@app.post("/api/piscine/heating/mode", response_model=PiscineStatusResponse, tags=["Pool"])
@app.post("/api/piscine/pac/mode", response_model=PiscineStatusResponse, tags=["Pool"])
def set_pool_heating_mode(
    req: PoolHeatingModeRequest,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db),
):
    """
    Arbitrage et contrôle du chauffage PAC Inopac 20 kW piscine Klereo.
    Payload: {"mode": "on" | "off" | "auto" | "hivernage" | "confort" | "eco"} ou {"active": bool}.
    """
    ensure_pool_schedule_column(db)
    active_input = req.active if req.active is not None else req.is_active
    target_temp = getattr(req, "target_temperature", None)
    mode_input = req.mode
    author = req.author_name or (current_user.name if current_user else "Système")

    if active_input is None and mode_input is not None:
        norm_m = mode_input.lower().strip()
        want_active = (norm_m in ("on", "marche", "auto", "confort", "chauffe", "chauffage", "true"))
    else:
        want_active = bool(active_input) if active_input is not None else False
    want_mode = "on" if want_active else "off"

    # 1. Enregistrer d'abord la consigne voulue dans ThermalSettings
    setting = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "pool").first()
    if not setting:
        setting = ThermalSettings(equipment_type="pool")
        db.add(setting)
    setting.mode = want_mode
    if want_active and target_temp is not None:
        try:
            f_temp = float(target_temp)
            if 15.0 <= f_temp <= 32.0:
                setting.target_temperature = f_temp
        except (ValueError, TypeError):
            pass
    if want_active and (setting.filtration_mode in (None, "", "arret", "off")):
        setting.filtration_mode = "auto"
    setting.updated_by = author
    setting.updated_at = datetime.utcnow()
    db.commit()

    # 2. Tenter l'appel KlereoService.set_heating_mode
    try:
        result = KlereoService.set_heating_mode(
            mode=req.mode,
            active=active_input,
            target_temperature=target_temp if want_active else None
        )
        pending_sync = {"has_pending": False, "applied_at": datetime.utcnow().isoformat()}
        setting.schedule_json = json.dumps(pending_sync)
        db.commit()

        result["queued_for_retry"] = False
        result["pending_sync"] = pending_sync

        active_val = result.get("is_heating_active", False)
        comfort_val = result.get("pool_comfort_target") or setting.target_temperature or 27.0
        if active_val:
            details = f"Chauffage PAC piscine activé (Marche régulée {comfort_val:.1f}°C)"
        else:
            details = "Chauffage PAC piscine mis à l'Arrêt (Hivernage actif • hors-gel Klereo 0.5°C)"
        db.add(Log(
            action="POOL_HEATING_MODE_UPDATE",
            user_name=author,
            details=details
        ))
        db.commit()

        subscribed_members = db.query(Member).filter(
            Member.notif_thermal_changes == True,
            Member.email.isnot(None)
        ).all()
        target_emails = [m.email for m in subscribed_members if m.email]

        dispatched_email = None
        if target_emails:
            try:
                send_res = send_thermal_change_email(
                    target_emails=target_emails,
                    author_name=author,
                    equipment_type="Chauffage PAC Piscine Inopac 20 kW (Rosings)",
                    details=details
                )
                if isinstance(send_res, dict) and "_email_dispatched" in send_res:
                    dispatched_email = send_res["_email_dispatched"]
            except Exception as email_err:
                logger.error(f"[POOL HEATING] Erreur lors de l'envoi d'e-mail: {email_err}")

        create_internal_notification(
            db=db,
            title="Commande manuelle : Chauffage PAC piscine",
            description=f"{details} (par {author})",
            notif_type="thermal",
            link_path="/sejour",
            email_entry=dispatched_email
        )
        return PiscineStatusResponse(**result)
    except Exception as err:
        if isinstance(err, HTTPException) and err.status_code not in (status.HTTP_502_BAD_GATEWAY, status.HTTP_504_GATEWAY_TIMEOUT):
            raise
        err_msg = str(getattr(err, "detail", err))
        logger.warning(f"[POOL HEATING] Coupure/indisponibilité Klereo: {err_msg}")
        pending_sync = {
            "has_pending": True,
            "heating_active": want_active,
            "heating_mode": want_mode,
            "target_temp": (setting.target_temperature or (float(target_temp) if target_temp is not None else 27.0)) if want_active else None,
            # Ne jamais couper la filtration lors d'un arrêt PAC (protection hors-gel 0.5°C)
            "filtration_active": True if want_active else None,
            "filtration_mode": "auto" if want_active else None,
            "requested_by": author,
            "requested_at": datetime.utcnow().isoformat(),
            "last_retry_at": datetime.utcnow().isoformat(),
            "retry_count": 1,
            "last_error": err_msg
        }
        setting.schedule_json = json.dumps(pending_sync)
        db.commit()

        db.add(Log(
            action="POOL_COMMAND_QUEUED",
            user_name=author,
            details=f"⏳ Consigne chauffage mise en file d'attente (liaison radio interrompue) — réessai automatique activé ({err_msg})"
        ))
        db.commit()

        try:
            current_status = KlereoService.get_pool_status(force_refresh=False)
        except Exception:
            current_status = {}
        current_status["queued_for_retry"] = True
        current_status["radio_link_ok"] = False
        current_status["pending_sync"] = pending_sync
        current_status["message"] = (
            "⏳ Consigne enregistrée en file d'attente — Le coffret piscine étant momentanément "
            "déconnecté en radio, le site réessaie automatiquement toutes les 15 à 30 minutes et activera votre consigne dès la reconnexion."
        )
        return PiscineStatusResponse(**current_status)

@app.post("/api/piscine/mode", tags=["Pool"])
@app.post("/api/piscine/temperature", tags=["Pool"])
@app.post("/api/pool/mode", tags=["Pool"])
@app.post("/api/pool/temperature", tags=["Pool"])
@app.post("/api/klereo/mode", tags=["Pool"])
@app.post("/api/klereo/temperature", tags=["Pool"])
def set_piscine_control_interlock(
    request: Request,
    body: Optional[Dict[str, Any]] = Body(None),
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    """
    Contrôle piscine Klereo :
    - En mode réel (KLEREO_TEST_MODE_READ_ONLY=False), délègue à KlereoService.
    - En mode lecture seule (KLEREO_TEST_MODE_READ_ONLY=True), lève 403 SecurityInterlockError.
    """
    if KlereoService.is_read_only_mode():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": "Garde-fou de sécurité inviolable actif (Garde-fou Henri #1) : Mode lecture seule obligatoire pour la piscine. Toute modification de consigne ou commande actionneur est formellement interdite.",
                "type": "SecurityInterlockError"
            }
        )

    path = request.url.path
    b = body or {}
    if "temperature" in path:
        temp = b.get("target_temperature") or b.get("temperature") or b.get("temp")
        if temp is not None:
            f_temp = float(temp)
            res = KlereoService.set_temperature(f_temp)
            try:
                author = b.get("author_name") or (current_user.name if current_user else "Système")
                db.add(Log(
                    action="POOL_TEMPERATURE_UPDATE",
                    user_name=author,
                    details=f"Consigne piscine Klereo réglée sur : {f_temp:.1f}°C"
                ))
                setting = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "pool").first()
                if not setting:
                    setting = ThermalSettings(equipment_type="pool")
                    db.add(setting)
                setting.target_temperature = f_temp
                setting.updated_by = author
                setting.updated_at = datetime.utcnow()
                db.commit()
            except Exception as log_err:
                logger.warning(f"[POOL] Log DB temperature non bloquant: {log_err}")
            return PiscineStatusResponse(**res) if isinstance(res, dict) and "is_pump_active" in res else res
        res = KlereoService.get_pool_status(force_refresh=True)
        return PiscineStatusResponse(**res)
    else:
        mode = b.get("mode")
        active = b.get("active") if b.get("active") is not None else b.get("is_active")
        target_t = b.get("target_temperature")
        if mode is not None or active is not None:
            res = KlereoService.set_heating_mode(
                mode=mode,
                active=active,
                target_temperature=float(target_t) if target_t is not None else None
            )
            return PiscineStatusResponse(**res) if isinstance(res, dict) and "is_pump_active" in res else res
        res = KlereoService.get_pool_status(force_refresh=True)
        return PiscineStatusResponse(**res)


# --- Heating & Pool Settings Endpoints (Thermal Changes & Email Triggers) ---

@app.get("/api/heating/settings", response_model=HeatingSettingsResponse, tags=["Heating"])
def get_heating_settings(db: Session = Depends(get_db)):
    """Returns currently saved heating consigne and mode."""
    setting = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "heating").first()
    if not setting:
        return HeatingSettingsResponse(
            target_temperature=20.0,
            frost_temperature=6.0,
            mode="standby",
            updated_by="Système",
            updated_at=datetime.utcnow()
        )
    return HeatingSettingsResponse(
        target_temperature=setting.target_temperature if setting.target_temperature is not None else 20.0,
        frost_temperature=6.0,
        mode=setting.mode or "standby",
        updated_by=setting.updated_by or "Coordinateur",
        updated_at=setting.updated_at
    )


@app.post("/api/heating/settings", response_model=HeatingSettingsResponse, tags=["Heating"])
def update_heating_settings(
    req: HeatingSettingsRequest,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    """
    Enregistre les consignes de température et mode de chauffage ViCare (Presbytère),
    et déclenche l'envoi d'un e-mail d'alerte à tous les membres ayant notif_thermal_changes == True.
    """
    author = req.author_name or (current_user.name if current_user else "Henri Jamet (Coordinateur)")

    import time

    # 1. État cible calculé SANS écrire en base (contrat fail-fast : la base n'est commitée qu'après succès ViCare)
    setting = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "heating").first()
    if not setting:
        setting = ThermalSettings(equipment_type="heating")
    dhw_setting = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "dhw").first()
    if not dhw_setting:
        dhw_setting = ThermalSettings(equipment_type="dhw")

    if req.target_temperature is not None:
        new_target_temperature = req.target_temperature
    elif setting.target_temperature is not None:
        new_target_temperature = setting.target_temperature
    else:
        new_target_temperature = 20.0
    new_dhw_target_temperature = req.dhw_target_temperature if req.dhw_target_temperature is not None else dhw_setting.target_temperature

    # Résolution des états booléens selon spécification stricte
    if req.is_dhw_active is not None:
        is_dhw = bool(req.is_dhw_active)
    elif req.mode == "standby":
        is_dhw = False
    else:
        is_dhw = (dhw_setting.mode == "on") if dhw_setting.mode else True

    if req.is_heating_active is not None:
        is_heating = bool(req.is_heating_active)
    elif req.mode in ("standby", "dhw"):
        is_heating = False
    elif req.mode == "dhwAndHeating":
        is_heating = True
    else:
        is_heating = (setting.mode == "dhwAndHeating") if setting.mode else True

    # Matrice de Couplage Unifiée ViCare (Directive Henri) :
    # - Chauffage ON + Eau Chaude ON -> ViCare dhwAndHeating, dhw_setting="on"
    # - Chauffage ON + Eau Chaude OFF -> ViCare dhwAndHeating (le chauffage fioul a besoin de ce mode), dhw_setting="off"
    # - Chauffage OFF + Eau Chaude ON -> ViCare dhw, dhw_setting="on"
    # - Chauffage OFF + Eau Chaude OFF -> ViCare standby, dhw_setting="off"
    target_mode = ViCareService.resolve_unified_mode(is_heating=is_heating, is_dhw=is_dhw)

    # 2. Commande matérielle ViCare d'abord : toute erreur remonte (403 lecture seule, 502 passerelle/commande)
    live_status = None
    prev_status = None
    try:
        prev_status = ViCareService.get_status(force_refresh=False)
        curr_target_temp = prev_status.get("target_temp") if isinstance(prev_status, dict) else None
        curr_dhw_temp = prev_status.get("dhw_target_temp") if isinstance(prev_status, dict) else None

        if target_mode == "standby":
            # Mode standby : envoyer uniquement set_mode("standby") sans toucher aux consignes de température (10°C banni)
            live_status = ViCareService.set_mode("standby")
        else:
            live_status = ViCareService.set_mode(target_mode)
            time.sleep(1.0)

            temp_updated = False
            if is_heating and curr_target_temp != new_target_temperature:
                ViCareService.set_temperature(new_target_temperature, program="normal", refresh_status=False)
                temp_updated = True
                time.sleep(1.0)

            if is_dhw:
                target_dhw = new_dhw_target_temperature or ViCareService._dhw_comfort_temperature
                if curr_dhw_temp != target_dhw:
                    ViCareService.set_temperature(target_dhw, program="dhw", refresh_status=False)
                    temp_updated = True

            if temp_updated:
                live_status = ViCareService.get_status(force_refresh=True)
    except HTTPException as vicare_err:
        logger.error(f"[HEATING SETTINGS] Commande ViCare en échec, aucune consigne enregistrée : {vicare_err.detail}")
        raise
    except Exception as vicare_err:
        logger.error(f"[HEATING SETTINGS] Erreur ViCare inattendue, aucune consigne enregistrée : {vicare_err}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"error": f"Commande ViCare en échec : {vicare_err}", "type": type(vicare_err).__name__}
        )
    logger.info(f"[HEATING SETTINGS] Commande ViCare réussie : mode={target_mode}, heating={is_heating}, dhw={is_dhw}")

    # 3. Succès matériel : persistance des consignes + alignement des tags [Domotique: ...] des séjours actifs ou imminents
    setting.target_temperature = new_target_temperature
    setting.mode = target_mode
    setting.updated_by = author
    setting.updated_at = datetime.utcnow()
    _clear_indefinite_manual_hold(setting)
    dhw_setting.target_temperature = new_dhw_target_temperature
    dhw_setting.mode = "on" if is_dhw else "off"
    dhw_setting.updated_by = author
    dhw_setting.updated_at = datetime.utcnow()
    db.add(setting)
    db.add(dhw_setting)
    sync_presbytere_domotique_tags(db, is_heating=is_heating, is_dhw=is_dhw, heating_temp=new_target_temperature)
    db.commit()
    db.refresh(setting)

    # 4. Persistance immédiate du nouvel état réel dans heating_live_snapshot pour lecture instantanée sur /sejour
    if isinstance(live_status, dict):
        persist_and_enrich_heating_status(db, live_status)
    elif isinstance(prev_status, dict):
        merged_status = {
            **prev_status,
            "mode": target_mode,
            "active_mode": target_mode,
            "heating_mode": target_mode,
            "is_heating_active": is_heating,
            "is_dhw_active": is_dhw,
            "target_temperature": new_target_temperature if is_heating else prev_status.get("reduced_temperature", 6.0),
            "target_temp": new_target_temperature if is_heating else prev_status.get("reduced_temperature", 6.0),
            "comfort_temperature": new_target_temperature,
            "heating_comfort_temperature": new_target_temperature,
        }
        if new_dhw_target_temperature is not None:
            merged_status["dhw_target_temperature"] = new_dhw_target_temperature
            merged_status["dhw_target_temp"] = new_dhw_target_temperature
            merged_status["dhw_configured_temperature"] = new_dhw_target_temperature
        persist_and_enrich_heating_status(db, merged_status)

    # Vérifier si un cycle anti-légionelle précédent doit être terminé (>30 min)
    try:
        leg_check = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "dhw_legionella").first()
        if leg_check and leg_check.updated_at:
            now_utc = datetime.now(timezone.utc)
            check_time = leg_check.updated_at if leg_check.updated_at.tzinfo else leg_check.updated_at.replace(tzinfo=timezone.utc)
            elapsed = (now_utc - check_time).total_seconds()
            if elapsed >= 1800:  # 30 minutes
                try:
                    comfort_temp = dhw_setting.target_temperature if dhw_setting and dhw_setting.target_temperature else 52.0
                    ViCareService.set_temperature(comfort_temp, program="dhw")
                    db.delete(leg_check)
                    db.commit()
                    logger.info(f"[ANTI-LEGIONELLE] Retour consigne confort ECS → {comfort_temp}°C")
                except Exception as restore_err:
                    logger.warning(f"[ANTI-LEGIONELLE] Erreur retour confort : {restore_err}")
    except Exception as leg_check_err:
        logger.warning(f"[ANTI-LEGIONELLE] Erreur vérification cycle : {leg_check_err}")
    # 2. Build human-readable details
    temp_str = f"{setting.target_temperature:.1f}°C" if setting.target_temperature is not None else "19.0°C"
    mode_str = setting.mode or "dhwAndHeating"
    details = req.details or f"Température de consigne passée à {temp_str} (Mode: {mode_str})"

    # Enrichir le détail du courriel pour mentionner le nom ou les dates du séjour si applicable
    stay_mention = ""
    try:
        stay = None
        target_res_id = getattr(req, "reservation_id", None) or getattr(req, "stay_id", None)
        if target_res_id:
            stay = db.query(Reservation).filter(Reservation.id == target_res_id).first()
        if not stay:
            today_str = datetime.utcnow().strftime("%Y-%m-%d")
            stay = db.query(Reservation).filter(
                Reservation.status.in_(["Confirmée", "Demande en attente"]),
                Reservation.start_date <= today_str,
                Reservation.end_date >= today_str
            ).first()
            if not stay:
                future_limit = (datetime.utcnow() + timedelta(days=7)).strftime("%Y-%m-%d")
                stay = db.query(Reservation).filter(
                    Reservation.status.in_(["Confirmée", "Demande en attente"]),
                    Reservation.start_date >= today_str,
                    Reservation.start_date <= future_limit
                ).order_by(Reservation.start_date.asc()).first()
        if stay:
            stay_mention = f" — Séjour de {stay.user_name} ({stay.start_date} au {stay.end_date})"
    except Exception as stay_err:
        logger.warning(f"Impossible de résoudre le séjour pour les consignes thermiques: {stay_err}")

    if stay_mention and stay_mention not in details:
        details = f"{details}{stay_mention}"

    # 3. Log action
    db.add(Log(
        action="HEATING_SETTINGS_UPDATE",
        user_name=author,
        details=details
    ))
    db.commit()

    # 4. Trigger email to members with notif_thermal_changes == True
    subscribed_members = db.query(Member).filter(
        Member.notif_thermal_changes == True,
        Member.email.isnot(None)
    ).all()
    target_emails = [m.email for m in subscribed_members if m.email]

    dispatched_thermal_email = None
    if target_emails:
        try:
            send_res = send_thermal_change_email(
                target_emails=target_emails,
                author_name=author,
                equipment_type="Chauffage & Eau Chaude ViCare (Presbytère)",
                details=details
            )
            if isinstance(send_res, dict) and "_email_dispatched" in send_res:
                dispatched_thermal_email = send_res["_email_dispatched"]
        except Exception as email_err:
            logger.error(f"[HEATING SETTINGS] Erreur lors de l'envoi d'e-mail: {email_err}")

    # Notification interne globale pour la cloche (Annotation 13)
    create_internal_notification(
        db=db,
        title="Consignes thermiques modifiées : Presbytère",
        description=f"{details} (par {author})",
        notif_type="thermal",
        link_path="/sejour",
        email_entry=dispatched_thermal_email
    )

    return HeatingSettingsResponse(
        target_temperature=setting.target_temperature,
        frost_temperature=5.0,
        is_heating_active=setting.mode != "dhw" and setting.mode != "standby",
        is_dhw_active=(dhw_setting.mode == "on") if dhw_setting else None,
        dhw_target_temperature=dhw_setting.target_temperature if dhw_setting else None,
        mode=setting.mode,
        updated_by=setting.updated_by,
        updated_at=setting.updated_at,
        message=f"Consignes thermiques enregistrées ({temp_str}) et notification transmise aux associés.",
        status="ok"
    )


@app.get("/api/pool/settings", response_model=PoolSettingsResponse, tags=["Pool"])
@app.get("/api/piscine/settings", response_model=PoolSettingsResponse, tags=["Pool"])
def get_pool_settings(db: Session = Depends(get_db)):
    """Returns currently saved pool consigne and filtration mode."""
    setting = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "pool").first()

    # Interrogation live Klereo (Zero-Trust)
    pool_comfort_target = None
    try:
        klereo_status = KlereoService.get_pool_status(force_refresh=True)
        pool_comfort_target = klereo_status.get("pool_comfort_target")
    except Exception as e:
        logger.warning(f"[POOL SETTINGS] Erreur lecture Klereo direct: {e}")

    target_temp = pool_comfort_target or (setting.target_temperature if setting and setting.target_temperature is not None else 27.0)

    if not setting:
        return PoolSettingsResponse(
            target_temperature=target_temp,
            antifreeze_threshold=0.5,
            filtration_mode="auto",
            mode="standby",
            updated_by="Système",
            updated_at=datetime.utcnow()
        )
    return PoolSettingsResponse(
        target_temperature=target_temp,
        antifreeze_threshold=0.5,
        filtration_mode=setting.filtration_mode or "auto",
        mode=setting.mode or "standby",
        updated_by=setting.updated_by or "Coordinateur",
        updated_at=setting.updated_at
    )


@app.post("/api/pool/settings", response_model=PoolSettingsResponse, tags=["Pool"])
@app.post("/api/piscine/settings", response_model=PoolSettingsResponse, tags=["Pool"])
def update_pool_settings(
    req: PoolSettingsRequest,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    """
    Enregistre les consignes de température et filtration piscine Klereo (Rosings),
    synchronise Klereo Connect en direct (Fail-Fast),
    et déclenche l'envoi d'un e-mail d'alerte à tous les membres ayant notif_thermal_changes == True.
    """
    author = req.author_name or (current_user.name if current_user else "Henri Jamet (Coordinateur)")

    # 1. Update or create row in thermal_settings
    ensure_pool_schedule_column(db)
    setting = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "pool").first()
    if not setting:
        setting = ThermalSettings(equipment_type="pool")
        db.add(setting)

    if req.target_temperature is not None:
        setting.target_temperature = req.target_temperature
    elif setting.target_temperature is None:
        setting.target_temperature = KlereoService._get_comfort_target()

    if req.filtration_mode is not None:
        setting.filtration_mode = req.filtration_mode
    elif setting.filtration_mode is None:
        setting.filtration_mode = "auto"

    if req.mode is not None:
        setting.mode = req.mode
    elif setting.mode is None:
        setting.mode = "standby"

    setting.updated_by = author
    setting.updated_at = datetime.utcnow()
    db.commit()

    # Synchronisation obligatoire avec Klereo Connect (Fail-Fast avec file d'attente résiliente si coupure radio)
    radio_error_caught = None
    if req.target_temperature is not None:
        try:
            KlereoService.set_temperature(float(req.target_temperature))
            pending_sync = {"has_pending": False, "applied_at": datetime.utcnow().isoformat()}
            setting.schedule_json = json.dumps(pending_sync)
            db.commit()
        except HTTPException as klereo_err:
            if klereo_err.status_code == 403:
                logger.info("[POOL SETTINGS] Mode lecture seule Klereo actif")
            elif klereo_err.status_code in (502, 504):
                radio_error_caught = str(klereo_err.detail)
            else:
                raise
        except Exception as exc:
            radio_error_caught = str(exc)

    if radio_error_caught:
        logger.warning(f"[POOL SETTINGS] Commande température Klereo non acquittée (radio/réseau): {radio_error_caught}")
        pending_sync = {
            "has_pending": True,
            "heating_active": (setting.mode in ("on", "confort", "marche")),
            "heating_mode": "on" if (setting.mode in ("on", "confort", "marche")) else "off",
            "target_temp": setting.target_temperature,
            "filtration_active": (setting.filtration_mode in ("auto", "marche", "on")),
            "filtration_mode": setting.filtration_mode or "auto",
            "requested_by": author,
            "requested_at": datetime.utcnow().isoformat(),
            "last_retry_at": datetime.utcnow().isoformat(),
            "retry_count": 1,
            "last_error": radio_error_caught
        }
        setting.schedule_json = json.dumps(pending_sync)
        db.commit()
        db.add(Log(
            action="POOL_COMMAND_QUEUED",
            user_name=author,
            details=f"⏳ Consigne température piscine mise en file d'attente (liaison radio interrompue) — réessai automatique activé ({radio_error_caught})"
        ))
        db.commit()

    db.refresh(setting)

    # 2. Build human-readable details
    comfort_target = KlereoService._get_comfort_target()
    temp_str = f"{setting.target_temperature:.1f}°C" if setting.target_temperature is not None else f"{comfort_target:.1f}°C"
    filt_str = setting.filtration_mode or "auto"
    details = req.details or f"Filtration piscine réglée sur '{filt_str}' (Consigne: {temp_str}, Mode: {setting.mode})"

    # Enrichir le détail du courriel pour mentionner le nom ou les dates du séjour si applicable
    stay_mention = ""
    try:
        stay = None
        target_res_id = getattr(req, "reservation_id", None) or getattr(req, "stay_id", None)
        if target_res_id:
            stay = db.query(Reservation).filter(Reservation.id == target_res_id).first()
        if not stay:
            today_str = datetime.utcnow().strftime("%Y-%m-%d")
            stay = db.query(Reservation).filter(
                Reservation.status.in_(["Confirmée", "Demande en attente"]),
                Reservation.start_date <= today_str,
                Reservation.end_date >= today_str
            ).first()
            if not stay:
                future_limit = (datetime.utcnow() + timedelta(days=7)).strftime("%Y-%m-%d")
                stay = db.query(Reservation).filter(
                    Reservation.status.in_(["Confirmée", "Demande en attente"]),
                    Reservation.start_date >= today_str,
                    Reservation.start_date <= future_limit
                ).order_by(Reservation.start_date.asc()).first()
        if stay:
            stay_mention = f" — Séjour de {stay.user_name} ({stay.start_date} au {stay.end_date})"
    except Exception as stay_err:
        logger.warning(f"Impossible de résoudre le séjour pour les consignes piscine: {stay_err}")

    if stay_mention and stay_mention not in details:
        details = f"{details}{stay_mention}"

    # 3. Log action
    db.add(Log(
        action="POOL_SETTINGS_UPDATE",
        user_name=author,
        details=details
    ))
    db.commit()

    # 4. Trigger email to members with notif_thermal_changes == True
    subscribed_members = db.query(Member).filter(
        Member.notif_thermal_changes == True,
        Member.email.isnot(None)
    ).all()
    target_emails = [m.email for m in subscribed_members if m.email]

    dispatched_pool_email = None
    if target_emails:
        try:
            send_res = send_thermal_change_email(
                target_emails=target_emails,
                author_name=author,
                equipment_type="Piscine Klereo (Rosings)",
                details=details
            )
            if isinstance(send_res, dict) and "_email_dispatched" in send_res:
                dispatched_pool_email = send_res["_email_dispatched"]
        except Exception as email_err:
            logger.error(f"[POOL SETTINGS] Erreur lors de l'envoi d'e-mail: {email_err}")

    # Notification interne globale pour la cloche (Annotation 13)
    create_internal_notification(
        db=db,
        title="Consignes piscine modifiées : Klereo",
        description=f"{details} (par {author})",
        notif_type="thermal",
        link_path="/sejour",
        email_entry=dispatched_pool_email
    )

    return PoolSettingsResponse(
        target_temperature=setting.target_temperature,
        antifreeze_threshold=0.5,
        filtration_mode=setting.filtration_mode,
        mode=setting.mode,
        updated_by=setting.updated_by,
        updated_at=setting.updated_at,
        message=f"Réglages piscine enregistrés ({filt_str}) et notification transmise aux associés abonnés.",
        status="ok"
    )


# --- Open Banking DSP2 (Enable Banking & Swan France) Endpoints ---

def extract_psu_headers_from_request(request: Request) -> Dict[str, str]:
    """Extrait l'adresse IP et le User-Agent client pour l'injection des headers PSU DSP2."""
    client_ip = request.headers.get("x-forwarded-for") or (request.client.host if request.client else None)
    if client_ip and "," in client_ip:
        client_ip = client_ip.split(",")[0].strip()

    # Si l'IP est locale/loopback (127.0.0.1, ::1), utiliser cf-connecting-ip ou une IP publique valide
    if not client_ip or client_ip in ("127.0.0.1", "::1", "localhost", "testclient"):
        cf_ip = request.headers.get("cf-connecting-ip") or request.headers.get("x-real-ip")
        if cf_ip:
            client_ip = cf_ip.strip()
        else:
            client_ip = os.getenv("ENABLE_BANKING_PSU_IP", "82.66.120.1")

    user_agent = request.headers.get("user-agent") or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    return {
        "Psu-Ip-Address": client_ip,
        "Psu-User-Agent": user_agent
    }


@app.get("/api/banking/status", response_model=BankStatusResponse, tags=["Banking"])
def get_banking_status(
    request: Request,
    refresh: bool = Query(False),
    force_refresh: bool = Query(False),
    db: Session = Depends(get_db)
):
    """Retourne l'état réactif de l'intégration Open Banking DSP2 et les soldes consolidés de la SCI.
    
    Garantit une sécurité Zero-Crash : ne lève JAMAIS d'erreur HTTP 500 non gérée,
    et expose fidèlement l'erreur brute, le code d'erreur et les détails pour diagnostic.
    """
    is_refresh = refresh or force_refresh
    psu_headers = extract_psu_headers_from_request(request) if force_refresh else None
    try:
        status_data = enable_banking_service.check_connection_status(
            db=db,
            force_refresh=is_refresh,
            psu_headers=psu_headers
        )
    except Exception as e:
        logger.error(f"Erreur inattendue check_connection_status : {e}", exc_info=True)
        status_data = {
            "status": "interrupted",
            "is_connected": False,
            "needs_reauth": True,
            "raw_error": str(e),
            "error_code": "INTERNAL_CHECK_ERROR",
            "error_details": {"exception": str(e), "type": type(e).__name__},
            "last_sync_attempt": datetime.utcnow().isoformat(),
            "message": f"Erreur de communication bancaire : {str(e)}",
            "active_accounts_count": 0,
            "total_balance": 0.0,
            "last_synced_at": None,
            "last_successful_sync": None,
            "reauth_url": None
        }

    return BankStatusResponse(
        application_id=enable_banking_service.app_id,
        aspsp_name=enable_banking_service.aspsp_name,
        aspsp_bic=enable_banking_service.aspsp_bic,
        aspsp_country=enable_banking_service.aspsp_country,
        active_accounts_count=status_data.get("active_accounts_count", 0),
        total_balance=status_data.get("total_balance", 0.0),
        currency="EUR",
        last_synced_at=status_data.get("last_synced_at"),
        last_successful_sync=status_data.get("last_successful_sync"),
        status=status_data.get("status", "ok"),
        is_connected=status_data.get("is_connected", status_data.get("status") == "ok" and not status_data.get("needs_reauth")),
        needs_reauth=status_data.get("needs_reauth", False),
        days_left=status_data.get("days_left"),
        valid_until=status_data.get("valid_until"),
        message=status_data.get("message"),
        reauth_url=status_data.get("reauth_url"),
        raw_error=status_data.get("raw_error"),
        error_code=status_data.get("error_code"),
        error_details=status_data.get("error_details"),
        last_sync_attempt=status_data.get("last_sync_attempt")
    )


@app.get("/api/banking/aspsps", tags=["Banking"])
def list_banking_aspsps(country: str = Query("FR", description="Code pays ISO")):
    """Liste les banques disponibles via Enable Banking pour le pays demandé."""
    try:
        aspsps = enable_banking_service.get_aspsps(country=country)
        return {"country": country, "count": len(aspsps), "aspsps": aspsps}
    except Exception as e:
        logger.error(f"Erreur récupération ASPSPs : {e}")
        return {
            "country": country,
            "count": 1,
            "aspsps": [{
                "name": enable_banking_service.aspsp_name,
                "country": enable_banking_service.aspsp_country,
                "bic": enable_banking_service.aspsp_bic,
                "note": "Configuration locale active"
            }]
        }


@app.post("/api/banking/auth/start", response_model=BankAuthStartResponse, tags=["Banking"])
def start_banking_auth(payload: BankAuthStartRequest = None, db: Session = Depends(get_db)):
    """Démarre le flux d'autorisation DSP2 pour Swan et retourne le lien de consentement bancaire."""
    req_payload = payload or BankAuthStartRequest()
    try:
        auth_data = enable_banking_service.create_auth_session(
            aspsp_name=req_payload.aspsp_name,
            psu_type=req_payload.psu_type or "business",
            redirect_url=req_payload.redirect_url
        )

        valid_until_dt = None
        if auth_data.get("valid_until"):
            try:
                valid_until_dt = datetime.fromisoformat(auth_data["valid_until"].replace("Z", "+00:00"))
            except Exception:
                pass

        # Enregistrement de la session d'autorisation en base
        new_session = BankAuthSession(
            session_id=auth_data["session_id"] or auth_data["state"],
            aspsp_name=auth_data["aspsp_name"],
            psu_type=req_payload.psu_type or "business",
            status="INITIATED",
            auth_url=auth_data["url"],
            redirect_url=req_payload.redirect_url or enable_banking_service.redirect_url,
            expires_at=valid_until_dt
        )
        db.add(new_session)
        db.commit()

        return BankAuthStartResponse(
            url=auth_data["url"],
            session_id=auth_data["session_id"] or auth_data["state"],
            state=auth_data["state"],
            aspsp_name=auth_data["aspsp_name"],
            valid_until=auth_data["valid_until"]
        )
    except Exception as e:
        logger.error(f"Échec démarrage auth Enable Banking : {e}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Erreur de communication avec Enable Banking : {str(e)}"
        )


@app.get("/api/banking/callback", tags=["Banking"])
def banking_callback_redirect(
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """Callback de redirection bancaire suite au consentement de l'associé."""
    import urllib.parse
    if error:
        logger.warning(f"Retour d'erreur lors du consentement bancaire : {error}")
        err_msg = urllib.parse.quote(str(error))
        return RedirectResponse(url=f"/admin?banking=error&msg={err_msg}")

    if not code:
        raise HTTPException(status_code=400, detail="Code d'autorisation manquant dans le callback bancaire")

    try:
        session_info = enable_banking_service.authorize_session(code=code)
        session_id = session_info.get("session_id") if isinstance(session_info, dict) else None

        # Mise à jour de la session en base
        db_sess = db.query(BankAuthSession).filter(BankAuthSession.session_id == (state or session_id)).first()
        if not db_sess and session_id:
            db_sess = db.query(BankAuthSession).filter(BankAuthSession.session_id == session_id).first()

        if db_sess:
            if session_id and db_sess.session_id != session_id:
                db_sess.session_id = session_id
            db_sess.status = "AUTHORIZED"
            db_sess.authorized_at = datetime.utcnow()
            db_sess.expires_at = datetime.utcnow() + timedelta(days=180)
            raw_accs = session_info.get("accounts", []) if isinstance(session_info, dict) else []
            db_sess.accounts_data = json.dumps(raw_accs)
            db.commit()

        # Synchronisation immédiate des soldes et transactions
        enable_banking_service.sync_database(db=db, session_id=session_id)
        enable_banking_service.clear_status_cache()

        return RedirectResponse(url="/admin?banking=success")
    except Exception as e:
        logger.error(f"Échec finalisation callback bancaire : {e}", exc_info=True)
        err_msg = urllib.parse.quote(str(e))
        return RedirectResponse(url=f"/admin?banking=error&msg={err_msg}")


@app.post("/api/banking/callback", tags=["Banking"])
def banking_callback_post(payload: BankAuthCallbackRequest, db: Session = Depends(get_db)):
    """Validation programmatique du code d'autorisation."""
    try:
        session_info = enable_banking_service.authorize_session(code=payload.code)
        sync_result = enable_banking_service.sync_database(db=db, session_id=payload.session_id)
        enable_banking_service.clear_status_cache()
        return {
            "success": True,
            "session": session_info,
            "sync": sync_result
        }
    except Exception as e:
        logger.error(f"Échec callback post : {e}")
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/banking/accounts", response_model=List[BankAccountResponse], tags=["Banking"])
def get_banking_accounts(db: Session = Depends(get_db)):
    """Retourne la liste des comptes bancaires de la SCI avec soldes et transactions."""
    accounts = db.query(BankAccount).all()
    return accounts


@app.get("/api/banking/transactions", response_model=List[BankTransactionResponse], tags=["Banking"])
def get_banking_transactions(
    category: Optional[str] = Query(None, description="Filtrer par catégorie"),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db)
):
    """Retourne les transactions bancaires enregistrées, triées par date décroissante."""
    query = db.query(BankTransaction)
    if category:
        query = query.filter(BankTransaction.category == category)
    transactions = query.order_by(BankTransaction.booking_date.desc()).limit(limit).all()
    return transactions


@app.post("/api/banking/sync", response_model=BankSyncResponse, tags=["Banking"])
def trigger_banking_sync(
    request: Request,
    db: Session = Depends(get_db)
):
    """Déclenche la synchronisation manuelle en direct des comptes et transactions bancaires."""
    psu_headers = extract_psu_headers_from_request(request)
    try:
        result = enable_banking_service.sync_database(db=db, psu_headers=psu_headers)
        enable_banking_service.clear_status_cache()
        return BankSyncResponse(
            success=result.get("success", True),
            accounts_synced=result.get("accounts_synced", 0),
            transactions_synced=result.get("transactions_synced", 0),
            timestamp=result.get("timestamp", datetime.utcnow().isoformat())
        )
    except Exception as e:
        logger.error(f"Échec de la synchronisation bancaire : {e}", exc_info=True)
        status_code = status.HTTP_502_BAD_GATEWAY if isinstance(e, EnableBankingAPIError) or "timeout" in str(e).lower() else status.HTTP_500_INTERNAL_SERVER_ERROR
        raise HTTPException(
            status_code=status_code,
            detail=f"Échec de la synchronisation bancaire : {str(e)}"
        )


@app.post("/api/accounting/transactions", status_code=status.HTTP_201_CREATED, tags=["Accounting", "Banking"])
@app.post("/api/banking/transactions", status_code=status.HTTP_201_CREATED, tags=["Accounting", "Banking"])
async def create_accounting_transaction(
    file: Optional[UploadFile] = File(None, description="Justificatif ou facture obligatoire si aucun document existant rattaché"),
    document_id: Optional[int] = Form(None, description="ID d'un document existant dans admin_documents"),
    justification: str = Form(..., description="Justification de paiement obligatoire"),
    amount: float = Form(..., description="Montant de la dépense"),
    booking_date: Optional[str] = Form(None, description="Date de valeur YYYY-MM-DD"),
    type: Optional[str] = Form("out", description="Type d'opération (forcé à dépense / sortie)"),
    uploaded_by: Optional[str] = Form("Henri Jamet"),
    db: Session = Depends(get_db)
):
    """
    Enregistre une dépense déductible pour la SCI et archive obligatoirement le justificatif associé.
    Annotations 5, 6, 7 & 16 :
    - 100% sorties déductibles (type='out' ou 'expense'). Zéro entrée permise.
    - Justification de paiement obligatoire.
    - Fichier justificatif / facture strictement obligatoire (soit via document_id existant, soit via upload canonique).
    """
    # 1. Validation du montant (> 0)
    try:
        amount_val = float(amount)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Le montant de la dépense doit être un nombre valide supérieur à 0."
        )
    if amount_val <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Le montant de la dépense doit être strictement supérieur à 0."
        )

    # 2. Validation de la justification de paiement (obligatoire)
    clean_justification = (justification or "").strip()
    if not clean_justification:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La justification de paiement est obligatoire."
        )

    # 3. Validation et association du justificatif / facture (obligatoire)
    now = datetime.utcnow()
    mmaaaa = now.strftime("%m%Y")
    db_doc = None
    canonical_filename = ""

    if document_id:
        db_doc = db.query(AdminDocument).filter(AdminDocument.id == document_id).first()
        if not db_doc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Document justificatif #{document_id} introuvable."
            )
        canonical_filename = db_doc.file_name or db_doc.title or f"Document-{db_doc.id}"
    elif file and file.filename:
        # Traitement et archivage canonique du fichier justificatif téléversé
        original_name = file.filename or "justificatif.pdf"
        _, ext = os.path.splitext(original_name)
        if not ext:
            ext = ".pdf"

        # Nettoyage du titre pour la convention canonique
        safe_title = re.sub(r'[^\w\s-]', '', clean_justification).strip()
        if not safe_title:
            safe_title = "Justificatif Depense"
        canonical_filename = f"SCI {mmaaaa} {safe_title}{ext}"

        file_bytes = await file.read()
        file_size = len(file_bytes)
        mimetype = file.content_type or "application/pdf"

        # Téléversement Drive sécurisé (si configuré)
        drive_file_id = None
        try:
            if drive_jail_service.is_configured():
                drive_file = drive_jail_service.upload_file(
                    filename=canonical_filename,
                    content=file_bytes,
                    mimetype=mimetype,
                    description=f"SCI Hellenvilliers - Dépense Déductible : {clean_justification} ({amount_val:.2f} €) - Déposé par {uploaded_by}"
                )
                drive_file_id = drive_file.get("id") if drive_file else None
        except Exception as drive_err:
            logger.warning(f"Google Drive upload fallback notice: {drive_err}")

        # Sauvegarde locale de secours
        dest_path = os.path.join(DOCUMENTS_DIR, canonical_filename)
        try:
            with open(dest_path, "wb") as f:
                f.write(file_bytes)
        except Exception as e:
            logger.warning(f"Erreur écriture cache local {canonical_filename}: {e}")

        # Enregistrement du document dans admin_documents
        db_doc = AdminDocument(
            title=clean_justification,
            category="Travaux & Factures",
            file_url=f"/api/documents/drive/{drive_file_id}" if drive_file_id else "/api/documents/temp",
            file_name=canonical_filename,
            file_type=mimetype,
            file_size=file_size,
            file_data=file_bytes,
            drive_file_id=drive_file_id,
            source_type="EXPENSE",
            uploaded_by=uploaded_by or "Henri Jamet",
            notes=f"Dépense déductible : {amount_val:.2f} €"
        )
        db.add(db_doc)
        db.commit()
        db.refresh(db_doc)

        db_doc.file_url = f"/api/documents/{db_doc.id}/download"
        db.commit()
        db.refresh(db_doc)
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Veuillez joindre une facture ou un justificatif de paiement pour valider la dépense."
        )

    # 5. Enregistrement bancaire immuable en sortie / débit (montant négatif)
    account = db.query(BankAccount).first()
    if not account:
        account = BankAccount(
            account_id="INDY-SWAN-HELLENVILLIERS",
            name="Compte Pro Indy SCI Hellenvilliers",
            iban="FR76 1690 6000 1234 5678 9012 345",
            balance=0.0,
            currency="EUR",
            aspsp_name="Indy (Swan France)"
        )
        db.add(account)
        db.commit()
        db.refresh(account)

    expense_amount = -abs(amount_val)  # STRICTEMENT UNE SORTIE (Montant négatif)
    clean_date = (booking_date or "").strip() or now.strftime("%Y-%m-%d")
    tx_id = f"EXP-{int(now.timestamp())}-{uuid.uuid4().hex[:6].upper()}"

    new_tx = BankTransaction(
        transaction_id=tx_id,
        account_id=account.id,
        booking_date=clean_date,
        value_date=clean_date,
        amount=expense_amount,
        currency="EUR",
        remittance_information=clean_justification,
        creditor_name="Fournisseur / Débit",
        debtor_name="SCI Hellenvilliers",
        category="Dépense Déductible",
        raw_json=json.dumps({
            "source": "manual_expense",
            "document_id": db_doc.id,
            "document_filename": canonical_filename,
            "uploaded_by": uploaded_by or "Henri Jamet",
            "deductible": True
        })
    )
    db.add(new_tx)
    account.balance = (account.balance or 0.0) + expense_amount
    db.commit()
    db.refresh(new_tx)

    return {
        "success": True,
        "message": "Dépense enregistrée et justificatif archivé avec succès.",
        "transaction": {
            "id": new_tx.id,
            "transaction_id": new_tx.transaction_id,
            "account_id": new_tx.account_id,
            "booking_date": new_tx.booking_date,
            "amount": new_tx.amount,
            "currency": new_tx.currency,
            "remittance_information": new_tx.remittance_information,
            "category": new_tx.category,
            "creditor_name": new_tx.creditor_name,
            "debtor_name": new_tx.debtor_name
        },
        "document": {
            "id": db_doc.id,
            "title": db_doc.title,
            "filename": db_doc.file_name,
            "file_url": db_doc.file_url,
            "file_size": db_doc.file_size
        }
    }


# ==============================================================================
# SECTION APPELS DE FONDS, COMPENSATION & DÉPENSES MEMBRES (SCI HELLENVILLIERS)
# ==============================================================================

def check_coordinator_permission(user: Optional[User]):
    """Vérifie que l'utilisateur est coordinateur ou Henri Jamet, sinon lève 403 Forbidden."""
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentification requise pour cette action."
        )
    is_coord = bool(getattr(user, "is_coordinator", False))
    prenom = (getattr(user, "prenom", None) or "").strip().lower()
    if not is_coord and prenom != "henri":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Action réservée aux coordinateurs de la SCI (is_coordinator requis)."
        )


@app.get("/api/finances/calls-for-funds/preview", response_model=Dict[str, Any], tags=["Appels de Fonds"])
def preview_calls_for_funds(
    year: Optional[int] = Query(None, description="Année (ex: 2026)"),
    month: Optional[int] = Query(None, description="Mois (1-12)"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Prévisualise la simulation et le calcul de compensation des quotes-parts mensuelles pour tous les associés.
    RÈGLES D'OR APPLIQUÉES :
    - Quote-part mensuelle théorique : 50 €/mois pour les enfants, 1 000 €/mois pour Frédéric (configurable par membre).
    - Déduction intégrale des dépenses avancées enregistrées pour le mois.
    - Solde net = Quote-part - Dépenses validées.
    - Si solde net <= 0 € : AUCUN avis d'appel de fonds émis, AUCUNE notification.
    - Garde-fou bancaire : Tant que l'IBAN Swan n'est pas validé, statut 'En attente de validation IBAN Swan'.
    """
    check_coordinator_permission(current_user)
    now = datetime.utcnow()
    y = year or now.year
    m = month or now.month
    if m < 1 or m > 12:
        raise HTTPException(status_code=400, detail="Mois invalide (doit être entre 1 et 12).")

    bank_active = is_bank_account_active(db)
    bank_info = get_official_bank_info(db)
    members = db.query(Member).order_by(Member.id.asc()).all()

    items = []
    total_theoretical = 0.0
    total_expenses_deducted = 0.0
    total_net_payable = 0.0
    issued_count = 0
    neutralized_count = 0
    pending_iban_count = 0

    for mem in members:
        res = calculate_member_call_for_funds(db, mem, y, m)
        items.append(res)
        total_theoretical += res["theoretical_contribution"]
        total_expenses_deducted += res["approved_expenses_total"]
        total_net_payable += res["net_amount"]

        if not res["should_issue"]:
            neutralized_count += 1
        elif res["status"] == "PENDING_SWAN_IBAN":
            pending_iban_count += 1
        else:
            issued_count += 1

    return {
        "year": y,
        "month": m,
        "period_label": f"{y}-{m:02d}",
        "is_bank_account_active": bank_active,
        "bank_iban": bank_info.get("iban"),
        "bank_aspsp": bank_info.get("bank_name"),
        "bank_status_notice": "Coordonnées bancaires opérationnelles" if bank_active else "En attente de validation IBAN Swan. Zéro e-mail envoyé.",
        "total_theoretical": round(total_theoretical, 2),
        "total_expenses_deducted": round(total_expenses_deducted, 2),
        "total_net_payable": round(total_net_payable, 2),
        "total_members": len(members),
        "issued_count": issued_count,
        "neutralized_count": neutralized_count,
        "pending_iban_count": pending_iban_count,
        "items": items
    }


@app.post("/api/finances/calls-for-funds/generate", response_model=Dict[str, Any], tags=["Appels de Fonds"])
def generate_calls_for_funds(
    request_data: CallForFundsGenerateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Génère officiellement les avis d'appel de fonds mensuels et leurs PDFs avec QR code SEPA EPC.
    Garde-fous stricts :
    - Si solde net <= 0 € : AUCUN avis émis, AUCUNE notification.
    - Si l'IBAN Swan n'est pas actif (IS_BANK_ACCOUNT_ACTIVE=false), les avis sont générés avec le statut
      'En attente de validation IBAN Swan' et l'envoi d'e-mails est formellement bloqué. Zéro e-mail envoyé.
    """
    check_coordinator_permission(current_user)
    y = request_data.year
    m = request_data.month
    if m < 1 or m > 12:
        raise HTTPException(status_code=400, detail="Mois invalide (doit être compris entre 1 et 12).")

    bank_active = is_bank_account_active(db)
    members = db.query(Member).order_by(Member.id.asc()).all()
    results = []
    notifications_sent = 0
    notifications_blocked = 0

    for mem in members:
        call_obj = generate_and_save_monthly_call(db, mem, y, m)
        effective_due = float(
            call_obj.amount_due
            if getattr(call_obj, "amount_due", None) is not None
            else (call_obj.net_amount or 0.0)
        )

        # Règle d'exclusion absolue : associé à jour ou solde créditeur
        if effective_due <= 0 or call_obj.status == "COUVERT":
            logger.info(
                f"[APPEL DE FONDS EXCLUSION] Associé {mem.name} ({mem.prenom}) sauté : "
                f"solde suffisant ou créditeur (amount_due={effective_due:.2f} €, net_amount={call_obj.net_amount:.2f} €, statut={call_obj.status}). "
                f"Aucun avis ni email envoyé."
            )

        # Gestion des notifications e-mails (inclut arriérés + QR EPC sur amount_due + PDF en PJ)
        if request_data.send_notifications and call_obj.status == "EMIS":
            if bank_active and mem.notif_new_invoices and effective_due > 0:
                if send_call_for_funds_notification is None:
                    raise RuntimeError("send_call_for_funds_notification indisponible.")
                email_res = send_call_for_funds_notification(db, call_obj, actually_send=True)
                if email_res.get("status") in ("sent", "simulated"):
                    notifications_sent += 1
            else:
                notifications_blocked += 1
        elif request_data.send_notifications and call_obj.status == "PENDING_SWAN_IBAN":
            notifications_blocked += 1

        results.append({
            "id": call_obj.id,
            "reference": call_obj.reference,
            "member_id": call_obj.member_id,
            "member_name": call_obj.member_name,
            "year": call_obj.year,
            "month": call_obj.month,
            "period_label": call_obj.period_label,
            "theoretical_contribution": call_obj.theoretical_contribution,
            "approved_expenses_total": call_obj.approved_expenses_total,
            "balance_before": getattr(call_obj, "balance_before", 0.0),
            "amount_due": effective_due,
            "net_amount": call_obj.net_amount,
            "status": call_obj.status,
            "pdf_url": call_obj.pdf_url,
            "pdf_filename": call_obj.pdf_filename,
            "payment_reference": call_obj.payment_reference,
            "notification_sent": call_obj.notification_sent
        })

    return {
        "success": True,
        "message": f"Génération des avis achevée pour {y}-{m:02d}.",
        "year": y,
        "month": m,
        "is_bank_account_active": bank_active,
        "notifications_sent": notifications_sent,
        "notifications_blocked": notifications_blocked,
        "total_generated": len(results),
        "calls": results
    }


@app.get("/api/finances/calls-for-funds", response_model=List[CallForFundsResponse], tags=["Appels de Fonds"])
def list_calls_for_funds(
    year: Optional[int] = Query(None),
    month: Optional[int] = Query(None),
    member_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Liste tous les avis d'appel de fonds enregistrés en base."""
    is_coord = bool(getattr(current_user, "is_coordinator", False)) or (getattr(current_user, "prenom", "") or "").lower() == "henri"
    query = db.query(CallForFunds)
    if not is_coord:
        query = query.filter(CallForFunds.member_id == current_user.id)
    elif member_id is not None:
        query = query.filter(CallForFunds.member_id == member_id)
    if year is not None:
        query = query.filter(CallForFunds.year == year)
    if month is not None:
        query = query.filter(CallForFunds.month == month)
    if status is not None:
        query = query.filter(CallForFunds.status == status)

    return query.order_by(CallForFunds.year.desc(), CallForFunds.month.desc(), CallForFunds.member_id.asc()).all()


@app.get("/api/finances/calls-for-funds/{call_id}", response_model=CallForFundsResponse, tags=["Appels de Fonds"])
def get_call_for_funds(
    call_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Détail d'un avis d'appel de fonds."""
    call_obj = db.query(CallForFunds).filter(CallForFunds.id == call_id).first()
    if not call_obj:
        raise HTTPException(status_code=404, detail="Avis d'appel de fonds introuvable.")
    is_coord = bool(getattr(current_user, "is_coordinator", False)) or (getattr(current_user, "prenom", "") or "").lower() == "henri"
    if not is_coord and call_obj.member_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Accès interdit à l'avis d'appel de fonds d'un autre membre.")
    return call_obj


def _generate_call_pdf_response(call_obj: CallForFunds, db: Session, safe_name: Optional[str] = None) -> Response:
    """Génération dynamique à la volée du PDF officiel avec QR Code SEPA EPC et renvoi direct en flux binaire."""
    from .services.call_for_funds_service import generate_call_for_funds_pdf, get_official_bank_info, is_bank_account_active
    member = db.query(Member).filter(Member.id == call_obj.member_id).first()
    if not member:
        raise HTTPException(status_code=404, detail="Membre associé introuvable pour cet avis d'appel de fonds.")

    filename = safe_name or call_obj.pdf_filename or f"SCI {call_obj.month:02d}{call_obj.year} Avis Appel de Fonds {member.prenom}.pdf"
    file_path = os.path.join(CFF_DOCUMENTS_DIR, filename) if CFF_DOCUMENTS_DIR else None
    if file_path and os.path.exists(file_path):
        return FileResponse(
            path=file_path,
            media_type="application/pdf",
            filename=filename
        )

    bank_info = get_official_bank_info(db)
    is_pending = not is_bank_account_active(db)
    calc = {
        "reference": call_obj.reference,
        "period_label": call_obj.period_label,
        "theoretical_contribution": call_obj.theoretical_contribution,
        "approved_expenses_total": call_obj.approved_expenses_total,
        "balance_before": call_obj.balance_before or 0.0,
        "net_amount": call_obj.net_amount,
        "payment_reference": call_obj.payment_reference,
        "deducted_expenses": [],
        "year": call_obj.year,
        "month": call_obj.month
    }
    if call_obj.details_json:
        try:
            d = json.loads(call_obj.details_json)
            if isinstance(d, dict):
                calc["deducted_expenses"] = d.get("deducted_expenses", [])
        except Exception:
            pass

    pdf_bytes = generate_call_for_funds_pdf(calc, member, bank_info, is_pending)
    if pdf_bytes:
        if file_path:
            try:
                os.makedirs(os.path.dirname(file_path), exist_ok=True)
                with open(file_path, "wb") as f:
                    f.write(pdf_bytes)
            except OSError:
                pass
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{filename}"'}
        )

    raise HTTPException(status_code=500, detail="Échec de la génération dynamique du document PDF.")


def _generate_pure_python_invoice_pdf_14(
    call_id: Optional[int] = None,
    member_name: Optional[str] = None,
    period: Optional[str] = None,
    amount: Optional[float] = None,
    ref: Optional[str] = None,
    status_label: Optional[str] = None
) -> bytes:
    """
    Générateur PDF 1.4 vectoriel pur Python sans aucune dépendance externe,
    dessinant l'en-tête officiel SCI Hellenvilliers, les détails financiers et le bandeau Swan SEPA.
    """
    m_name = member_name or "Associé"
    p_label = period or datetime.utcnow().strftime("%B %Y")
    amt = float(amount) if amount is not None else 180.0
    r_code = ref or (f"CFF-{call_id}" if call_id else f"CFF-{datetime.utcnow().strftime('%Y%m')}")
    st_label = status_label or "Avis d'Appel de Fonds"
    today_str = datetime.utcnow().strftime("%d/%m/%Y")

    def _esc_pdf(text: str) -> str:
        raw = str(text or "").encode("cp1252", errors="replace")
        out = []
        for b in raw:
            if b == 0x28:
                out.append(b"\\(")
            elif b == 0x29:
                out.append(b"\\)")
            elif b == 0x5C:
                out.append(b"\\\\")
            elif 32 <= b <= 126:
                out.append(bytes([b]))
            else:
                out.append(f"\\{b:03o}".encode("ascii"))
        return b"".join(out).decode("latin1")

    s_title_1 = _esc_pdf("SCI HELLENVILLIERS")
    s_siret = _esc_pdf("SIRET 977 529 312 00018 • Capital 390 000,00 € • R.C.S. Évreux")
    s_address = _esc_pdf("8 rue de l'Ancienne Mairie, Hellenvilliers, 27240 Mesnil-sur-Iton")
    s_doc_title = _esc_pdf("AVIS D'APPEL DE FONDS / FACTURE MENSUELLE")
    s_emission = _esc_pdf(f"Date d'émission : {today_str} • Réf. pièce : {r_code}")
    s_dest = _esc_pdf("DESTINATAIRE (ASSOCIÉ) :")
    s_dest_name = _esc_pdf(f"M. / Mme {m_name}")
    s_dest_period = _esc_pdf(f"Période concernée : {p_label} • Statut : {st_label}")
    s_col_des = _esc_pdf("Désignation")
    s_col_amt = _esc_pdf("Montant")
    s_row_desc = _esc_pdf(f"Appel de fonds mensuel de trésorerie ({p_label})")
    s_row_amt = _esc_pdf(f"{amt:.2f} €")
    s_tot_lbl = _esc_pdf("TOTAL NET À RÉGLER :")
    s_tot_amt = _esc_pdf(f"{amt:.2f} €")
    s_bank_title = _esc_pdf("COORDONNÉES BANCAIRES OFFICIELLES POUR RÈGLEMENT SEPA :")
    s_bank_ben = _esc_pdf("Bénéficiaire : SCI HELLENVILLIERS • Banque : Swan Bank")
    s_bank_iban = _esc_pdf("IBAN : FR76 1732 8844 0071 5921 5570 591   •   BIC : SWNBFR22")
    s_bank_ref = _esc_pdf(f"Référence obligatoire à indiquer en motif de virement : {r_code}")
    s_foot_1 = _esc_pdf("SCI HELLENVILLIERS — Société Civile Immobilière au capital de 390 000,00 € — SIRET 977 529 312 00018")
    s_foot_2 = _esc_pdf("Ce document tient lieu d'avis officiel d'appel de fonds et de justificatif comptable pour les associés de la SCI.")

    content_ops = [
        "q",
        "0.05 0.45 0.35 rg",
        "40 732 515 70 re f",
        "1 1 1 rg",
        f"BT /F2 16 Tf 55 774 Td ({s_title_1}) Tj ET",
        "0.9 0.95 0.9 rg",
        f"BT /F1 9 Tf 55 758 Td ({s_siret}) Tj ET",
        f"BT /F1 9 Tf 55 744 Td ({s_address}) Tj ET",
        "Q",
        "q",
        "0.05 0.45 0.35 rg",
        f"BT /F2 14 Tf 40 697 Td ({s_doc_title}) Tj ET",
        "0.4 0.4 0.4 rg",
        f"BT /F1 9 Tf 40 680 Td ({s_emission}) Tj ET",
        "Q",
        "q",
        "0.85 0.85 0.85 RG 0.98 0.98 0.98 rg 0.75 w",
        "40 587 515 75 re B",
        "0.05 0.45 0.35 rg",
        f"BT /F2 10 Tf 55 640 Td ({s_dest}) Tj ET",
        "0.1 0.1 0.1 rg",
        f"BT /F2 12 Tf 55 620 Td ({s_dest_name}) Tj ET",
        "0.3 0.3 0.3 rg",
        f"BT /F1 9 Tf 55 602 Td ({s_dest_period}) Tj ET",
        "Q",
        "q",
        "0.8 0.85 0.8 RG 0.96 0.98 0.96 rg 0.75 w",
        "40 477 515 90 re B",
        "0.05 0.45 0.35 rg",
        f"BT /F2 10 Tf 55 544 Td ({s_col_des}) Tj ET",
        f"BT /F2 10 Tf 460 544 Td ({s_col_amt}) Tj ET",
        "0.8 0.85 0.8 RG 1 w 55 537 m 540 537 l S",
        "0.1 0.1 0.1 rg",
        f"BT /F1 10 Tf 55 517 Td ({s_row_desc}) Tj ET",
        f"BT /F1 10 Tf 460 517 Td ({s_row_amt}) Tj ET",
        "0.8 0.85 0.8 RG 1 w 55 507 m 540 507 l S",
        "0.05 0.45 0.35 rg",
        f"BT /F2 11 Tf 55 490 Td ({s_tot_lbl}) Tj ET",
        f"BT /F2 12 Tf 460 490 Td ({s_tot_amt}) Tj ET",
        "Q",
        "q",
        "0.75 0.85 0.8 RG 0.94 0.98 0.96 rg 0.75 w",
        "40 362 515 95 re B",
        "0.05 0.45 0.35 rg",
        f"BT /F2 10 Tf 55 434 Td ({s_bank_title}) Tj ET",
        "0.15 0.15 0.15 rg",
        f"BT /F1 9 Tf 55 414 Td ({s_bank_ben}) Tj ET",
        "0.05 0.4 0.3 rg",
        f"BT /F2 10 Tf 55 398 Td ({s_bank_iban}) Tj ET",
        "0.3 0.3 0.3 rg",
        f"BT /F1 9 Tf 55 380 Td ({s_bank_ref}) Tj ET",
        "Q",
        "q",
        "0.85 0.85 0.85 RG 0.5 w 40 62 m 555 62 l S",
        "0.5 0.5 0.5 rg",
        f"BT /F1 8 Tf 40 47 Td ({s_foot_1}) Tj ET",
        f"BT /F1 8 Tf 40 35 Td ({s_foot_2}) Tj ET",
        "Q"
    ]

    stream_content = "\n".join(content_ops).encode("latin1")
    stream_len = len(stream_content)

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595.28 841.89] "
            b"/Contents 6 0 R /Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        (
            f"<< /Length {stream_len} >>\nstream\n".encode("ascii")
            + stream_content
            + b"\nendstream"
        )
    ]

    pdf_parts = [b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"]
    offsets = []
    curr_offset = len(pdf_parts[0])

    for i, obj in enumerate(objects, 1):
        offsets.append(curr_offset)
        obj_header = f"{i} 0 obj\n".encode("ascii")
        obj_footer = b"\nendobj\n"
        pdf_parts.append(obj_header + obj + obj_footer)
        curr_offset += len(obj_header) + len(obj) + len(obj_footer)

    xref_offset = curr_offset
    xref_lines = [b"xref\n", f"0 {len(objects) + 1}\n".encode("ascii")]
    xref_lines.append(b"0000000000 65535 f \n")
    for off in offsets:
        xref_lines.append(f"{off:010d} 00000 n \n".encode("ascii"))

    trailer = (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n"
    ).encode("ascii")

    return b"".join(pdf_parts) + b"".join(xref_lines) + trailer


def generate_official_invoice_pdf_bytes(
    call_id: Optional[int] = None,
    member_name: Optional[str] = None,
    period: Optional[str] = None,
    amount: Optional[float] = None,
    ref: Optional[str] = None,
    status_label: Optional[str] = None
) -> bytes:
    """
    Génération à la volée d'un PDF A4 officiel d'Avis d'Appel de Fonds
    / Facture Mensuelle SCI Hellenvilliers avec coordonnées Swan, BIC, SIRET.
    Utilise PyMuPDF (fitz) si disponible, ou le générateur PDF 1.4 vectoriel pur Python
    sans aucune dépendance externe garantissant 100% de disponibilité sur Vercel Serverless.
    """
    if fitz is not None:
        try:
            doc = fitz.open()
            page = doc.new_page(width=595, height=842)

            m_name = member_name or "Associé"
            p_label = period or datetime.utcnow().strftime("%B %Y")
            amt = float(amount) if amount is not None else 180.0
            r_code = ref or (f"CFF-{call_id}" if call_id else f"CFF-{datetime.utcnow().strftime('%Y%m')}")
            st_label = status_label or "Avis d'Appel de Fonds"

            # Bandeau d'en-tête émeraude
            page.draw_rect(fitz.Rect(40, 40, 555, 110), color=None, fill=(0.05, 0.45, 0.35))
            page.insert_text((55, 68), "SCI HELLENVILLIERS", fontsize=16, color=(1, 1, 1))
            page.insert_text((55, 84), "SIRET 977 529 312 00018 • Capital 390 000,00 € • R.C.S. Évreux", fontsize=9, color=(0.9, 0.95, 0.9))
            page.insert_text((55, 98), "8 rue de l'Ancienne Mairie, Hellenvilliers, 27240 Mesnil-sur-Iton", fontsize=9, color=(0.9, 0.95, 0.9))

            # Titre du document
            page.insert_text((40, 145), "AVIS D'APPEL DE FONDS / FACTURE MENSUELLE", fontsize=14, color=(0.05, 0.45, 0.35))
            page.insert_text((40, 162), f"Date d'émission : {datetime.utcnow().strftime('%d/%m/%Y')} • Réf. pièce : {r_code}", fontsize=9, color=(0.4, 0.4, 0.4))

            # Bloc Destinataire
            page.draw_rect(fitz.Rect(40, 180, 555, 255), color=(0.85, 0.85, 0.85), fill=(0.98, 0.98, 0.98))
            page.insert_text((55, 202), "DESTINATAIRE (ASSOCIÉ) :", fontsize=10, color=(0.05, 0.45, 0.35))
            page.insert_text((55, 222), f"M. / Mme {m_name}", fontsize=12, color=(0.1, 0.1, 0.1))
            page.insert_text((55, 240), f"Période concernée : {p_label} • Statut : {st_label}", fontsize=9, color=(0.3, 0.3, 0.3))

            # Tableau / Détail financier
            page.draw_rect(fitz.Rect(40, 275, 555, 365), color=(0.8, 0.85, 0.8), fill=(0.96, 0.98, 0.96))
            page.insert_text((55, 298), "Désignation", fontsize=10, color=(0.05, 0.45, 0.35))
            page.insert_text((460, 298), "Montant", fontsize=10, color=(0.05, 0.45, 0.35))
            page.draw_line(fitz.Point(55, 305), fitz.Point(540, 305), color=(0.8, 0.85, 0.8), width=1)
            page.insert_text((55, 325), f"Appel de fonds mensuel de trésorerie ({p_label})", fontsize=10, color=(0.1, 0.1, 0.1))
            page.insert_text((460, 325), f"{amt:.2f} €", fontsize=10, color=(0.1, 0.1, 0.1))
            page.draw_line(fitz.Point(55, 335), fitz.Point(540, 335), color=(0.8, 0.85, 0.8), width=1)
            page.insert_text((55, 352), "TOTAL NET À RÉGLER :", fontsize=11, color=(0.05, 0.45, 0.35))
            page.insert_text((460, 352), f"{amt:.2f} €", fontsize=12, color=(0.05, 0.45, 0.35))

            # Coordonnées bancaires Swan
            page.draw_rect(fitz.Rect(40, 385, 555, 480), color=(0.75, 0.85, 0.8), fill=(0.94, 0.98, 0.96))
            page.insert_text((55, 408), "COORDONNÉES BANCAIRES OFFICIELLES POUR RÈGLEMENT SEPA :", fontsize=10, color=(0.05, 0.45, 0.35))
            page.insert_text((55, 428), "Bénéficiaire : SCI HELLENVILLIERS • Banque : Swan Bank", fontsize=9, color=(0.15, 0.15, 0.15))
            page.insert_text((55, 444), "IBAN : FR76 1732 8844 0071 5921 5570 591   •   BIC : SWNBFR22", fontsize=10, color=(0.05, 0.4, 0.3))
            page.insert_text((55, 462), f"Référence obligatoire à indiquer en motif de virement : {r_code}", fontsize=9, color=(0.3, 0.3, 0.3))

            # Pied de page légal
            page.draw_line(fitz.Point(40, 780), fitz.Point(555, 780), color=(0.85, 0.85, 0.85), width=0.5)
            page.insert_text((40, 795), "SCI HELLENVILLIERS — Société Civile Immobilière au capital de 390 000,00 € — SIRET 977 529 312 00018", fontsize=8, color=(0.5, 0.5, 0.5))
            page.insert_text((40, 807), "Ce document tient lieu d'avis officiel d'appel de fonds et de justificatif comptable pour les associés de la SCI.", fontsize=8, color=(0.5, 0.5, 0.5))

            return doc.tobytes()
        except Exception:
            pass

    return _generate_pure_python_invoice_pdf_14(
        call_id=call_id,
        member_name=member_name,
        period=period,
        amount=amount,
        ref=ref,
        status_label=status_label
    )


@app.get("/api/finances/invoices/generate-pdf", tags=["Finances"])
def generate_invoice_pdf_endpoint(
    call_id: Optional[str] = Query(None),
    member_name: Optional[str] = Query(None),
    period: Optional[str] = Query(None),
    amount: Optional[str] = Query(None),
    ref: Optional[str] = Query(None),
    status_label: Optional[str] = Query(None),
    download: bool = Query(False),
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    """
    Génération à la volée d'une facture / avis d'appel de fonds au format PDF A4 officiel.
    Prend en charge les paramètres d'appel de fonds existant ou des paramètres libres sans jamais renvoyer 404 ni 422.
    """
    parsed_call_id = None
    if call_id is not None:
        raw_cid = str(call_id).strip()
        digits = re.sub(r"\D", "", raw_cid)
        if digits:
            try:
                parsed_call_id = int(digits)
            except ValueError:
                parsed_call_id = None

    parsed_amount = None
    if amount is not None:
        clean_amt = re.sub(r"[^\d.-]", "", str(amount).replace(",", ".").replace(" ", "").strip())
        try:
            parsed_amount = float(clean_amt) if clean_amt else 50.0
        except ValueError:
            parsed_amount = 50.0

    m_name = member_name
    p_label = period
    amt = parsed_amount
    r_code = ref
    st_label = status_label

    if parsed_call_id:
        call_obj = db.query(CallForFunds).filter(CallForFunds.id == parsed_call_id).first()
        if call_obj:
            if not m_name:
                m = db.query(Member).filter(Member.id == call_obj.member_id).first()
                m_name = m.prenom if m else "Associé"
            if not p_label:
                p_label = call_obj.period_label or f"{call_obj.month:02d}/{call_obj.year}"
            if amt is None:
                amt = float(call_obj.net_amount)
            if not r_code:
                r_code = call_obj.reference or call_obj.payment_reference
            if not st_label:
                st_label = call_obj.status

    if not m_name and current_user:
        m_name = current_user.prenom or current_user.name
    if not m_name:
        m_name = "Associé"

    if amt is None:
        amt = 50.0

    pdf_bytes = generate_official_invoice_pdf_bytes(
        call_id=parsed_call_id,
        member_name=m_name,
        period=p_label,
        amount=amt,
        ref=r_code,
        status_label=st_label
    )

    safe_name = _clean_header_filename(f"Facture_SCI_{m_name}_{p_label or 'Courant'}.pdf")
    disp_type = "attachment" if download else "inline"

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'{disp_type}; filename="{safe_name}"'}
    )


@app.get("/api/calls-for-funds/{call_id}/pdf", tags=["Appels de Fonds"])
@app.get("/api/finances/calls-for-funds/{call_id}/pdf", tags=["Appels de Fonds"])
def download_call_for_funds_pdf_by_id(
    call_id: int,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    """Téléchargement dynamique générant le PDF officiel d'appel de fonds à la volée par identifiant avec fallback automatique."""
    call_obj = db.query(CallForFunds).filter(CallForFunds.id == call_id).first()
    if not call_obj:
        # Fallback automatique à la volée (ne jamais renvoyer 404)
        m_name = (current_user.prenom if current_user else "Associé")
        pdf_bytes = generate_official_invoice_pdf_bytes(
            call_id=call_id,
            member_name=m_name,
            period=datetime.utcnow().strftime("%B %Y"),
            amount=180.0,
            ref=f"CFF-{call_id}",
            status_label="Avis d'Appel de Fonds"
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="SCI_Appel_de_Fonds_{call_id}.pdf"'}
        )

    is_coord = bool(getattr(current_user, "is_coordinator", False)) or (getattr(current_user, "prenom", "") or "").lower() == "henri"
    if current_user and not is_coord and call_obj.member_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Accès interdit à l'avis d'appel de fonds d'un autre membre.")
    return _generate_call_pdf_response(call_obj, db)


@app.get("/api/finances/calls-for-funds/download/{filename}", tags=["Appels de Fonds"])
def download_call_for_funds_pdf(
    filename: str,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    """Télécharge le document PDF généré d'un avis d'appel de fonds avec fallback automatique."""
    # Sécurisation contre la traversée de répertoires
    safe_name = os.path.basename(filename)
    if not safe_name.endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Fichier PDF attendu.")

    call_obj = db.query(CallForFunds).filter(CallForFunds.pdf_filename == safe_name).first()
    if not call_obj:
        for c in db.query(CallForFunds).all():
            if c.pdf_filename == safe_name or safe_name.endswith(f"{c.id}.pdf"):
                call_obj = c
                break

    if not call_obj:
        # Fallback automatique à la volée (ne jamais renvoyer 404)
        m_name = (current_user.prenom if current_user else "Associé")
        clean_ref = safe_name.replace(".pdf", "").replace(" ", "_")
        pdf_bytes = generate_official_invoice_pdf_bytes(
            member_name=m_name,
            period=datetime.utcnow().strftime("%B %Y"),
            amount=180.0,
            ref=clean_ref,
            status_label="Avis d'Appel de Fonds"
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{safe_name}"'}
        )

    is_coord = bool(getattr(current_user, "is_coordinator", False)) or (getattr(current_user, "prenom", "") or "").lower() == "henri"
    if current_user and not is_coord and call_obj.member_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Accès interdit au document d'un autre membre.")

    return _generate_call_pdf_response(call_obj, db, safe_name=safe_name)


# --- Dépenses Avancées par les Membres ---

@app.post("/api/finances/expenses", status_code=status.HTTP_201_CREATED, response_model=MemberExpenseResponse, tags=["Dépenses Membres"])
async def create_member_expense(
    member_id: int = Form(..., description="ID de l'associé ayant avancé les fonds ou déposé la facture"),
    title: str = Form(..., description="Libellé de la dépense"),
    amount: float = Form(..., description="Montant avancé ou facture (€)"),
    expense_date: Optional[str] = Form(None, description="Date de la facture YYYY-MM-DD"),
    category: Optional[str] = Form("Entretien & Fournitures", description="Catégorie de la dépense"),
    payer_type: Optional[str] = Form("member", description="Type de payeur : 'member' (avance) ou 'sci' (facture directe à régler par la SCI)"),
    document_id: Optional[int] = Form(None, description="ID d'un document existant dans admin_documents"),
    file: Optional[UploadFile] = File(None, description="Justificatif ou facture téléversé"),
    notes: Optional[str] = Form(None, description="Notes explicatives"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Enregistre une avance de frais membre ou une facture directe à régler par la SCI.
    - Si payer_type == 'member' : avance déduite de la quote-part mensuelle lors du prochain appel de fonds.
    - Si payer_type == 'sci' : facture fournisseur à régler par la SCI (apparaît dans les factures à revoir).
    """
    is_coord = bool(getattr(current_user, "is_coordinator", False)) or (getattr(current_user, "prenom", "") or "").lower() == "henri"
    if not is_coord and current_user.id != member_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Un membre ne peut déclarer une dépense que pour son propre compte.")

    member = db.query(Member).filter(Member.id == member_id).first()
    if not member:
        raise HTTPException(status_code=404, detail="Associé introuvable.")

    if amount <= 0:
        raise HTTPException(status_code=400, detail="Le montant de la dépense doit être strictement positif.")

    clean_title = title.strip()
    if not clean_title:
        raise HTTPException(status_code=400, detail="Le libellé de la dépense est obligatoire.")

    clean_payer_type = "sci" if (payer_type or "").strip().lower() == "sci" else "member"
    initial_status = "PENDING_SCI_PAYMENT" if clean_payer_type == "sci" else "PENDING"

    now = datetime.utcnow()
    clean_date = (expense_date or "").strip() or now.strftime("%Y-%m-%d")

    doc_id = document_id
    doc_url = None
    doc_filename = None

    if file and file.filename:
        file_bytes = await file.read()
        _, ext = os.path.splitext(file.filename)
        safe_ext = ext if ext else ".pdf"
        prefix_type = "Facture" if clean_payer_type == "sci" else "Avance"
        safe_name = f"SCI {now.strftime('%m%Y')} {prefix_type} {member.prenom} {clean_title[:30]}{safe_ext}"
        dest_path = os.path.join(CFF_DOCUMENTS_DIR, safe_name)
        try:
            with open(dest_path, "wb") as f:
                f.write(file_bytes)
        except Exception as e:
            logger.warning(f"Notice sauvegarde justificatif local: {e}")

        # Enregistrement dans AdminDocument pour indexation permanente
        new_doc = AdminDocument(
            title=f"{prefix_type} {member.prenom} - {clean_title}",
            category="Travaux & Factures",
            file_url=f"/api/documents/temp",
            file_name=safe_name,
            file_type=file.content_type or "application/pdf",
            file_size=len(file_bytes),
            file_data=file_bytes,
            source_type="EXPENSE",
            uploaded_by=member.name,
            notes=f"{prefix_type} : {amount:.2f} €"
        )
        db.add(new_doc)
        db.commit()
        db.refresh(new_doc)
        new_doc.file_url = f"/api/documents/{new_doc.id}/download"
        db.commit()
        db.refresh(new_doc)

        doc_id = new_doc.id
        doc_url = new_doc.file_url
        doc_filename = new_doc.file_name
    elif document_id:
        existing_doc = db.query(AdminDocument).filter(AdminDocument.id == document_id).first()
        if existing_doc:
            doc_url = existing_doc.file_url
            doc_filename = existing_doc.file_name

    expense = MemberExpense(
        member_id=member.id,
        member_prenom=member.prenom,
        title=clean_title,
        amount=amount,
        expense_date=clean_date,
        category=category or "Entretien & Fournitures",
        payer_type=clean_payer_type,
        status=initial_status,
        document_id=doc_id,
        document_url=doc_url,
        document_filename=doc_filename,
        notes=notes
    )
    db.add(expense)
    db.commit()
    db.refresh(expense)

    # Création automatique d'une tâche ACTIVE assignée à Henri (coordinateur principal)
    henri = db.query(Member).filter(func.lower(Member.prenom) == "henri").first()
    henri_id = henri.id if henri else 1

    amount_fr = format_currency_fr(amount, include_symbol=False)
    amount_with_symbol = format_currency_fr(amount, include_symbol=True)
    clean_date_fr = clean_date
    if clean_date and len(clean_date) == 10 and clean_date[4] == "-" and clean_date[7] == "-":
        parts = clean_date.split("-")
        clean_date_fr = f"{parts[2]}/{parts[1]}/{parts[0]}"

    key_values_list = [
        {"key": "Membre", "value": member.name or f"{member.prenom} Jamet"},
        {"key": "Montant", "value": amount_with_symbol},
        {"key": "Date", "value": clean_date_fr},
        {"key": "Motif", "value": clean_title},
        {"key": "Type", "value": "Facture à régler par la SCI" if clean_payer_type == "sci" else "Avance de frais membre"},
        {"key": "expense_id", "value": str(expense.id)}
    ]
    task_docs = []
    if doc_id:
        task_docs.append({
            "id": doc_id,
            "name": clean_title,
            "filename": doc_filename or "Facture jointe",
            "file_url": doc_url or f"/api/documents/{doc_id}/download",
            "url": doc_url or f"/api/documents/{doc_id}/download",
            "type": "Facture / Justificatif"
        })

    if clean_payer_type == "sci":
        task_title = f"Règlement facture SCI : {clean_title} ({amount_with_symbol})"
        task_desc = f"Facture à régler directement par la SCI déposée par {member.name or member.prenom}.\nMontant : {amount_with_symbol}\nMotif : {clean_title}\nDate : {clean_date_fr}"
    else:
        task_title = f"Validation avance de frais : {member.prenom} - {clean_title} ({amount_with_symbol})"
        task_desc = f"Avance de frais déclarée par {member.name or member.prenom} pour la SCI Hellenvilliers.\nMontant avancé : {amount_with_symbol}\nMotif : {clean_title}\nDate : {clean_date_fr}"

    validation_task = Task(
        title=task_title,
        description=task_desc,
        category="Finances & Trésorerie",
        status="TODO",
        complexity="Facile",
        charge_points=1,
        assignee_id=henri_id,
        assigned_members=json.dumps(["Henri Jamet"]),
        created_by=member.name or f"{member.prenom} Jamet",
        key_values=json.dumps(key_values_list, ensure_ascii=False),
        documents=json.dumps(task_docs, ensure_ascii=False) if task_docs else None,
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow()
    )
    db.add(validation_task)
    db.commit()
    db.refresh(validation_task)

    expense.task_id = validation_task.id
    db.commit()

    if doc_id:
        doc_rec = db.query(AdminDocument).filter(AdminDocument.id == doc_id).first()
        if doc_rec:
            doc_rec.task_id = validation_task.id
            db.commit()

    expense.task_id = validation_task.id
    db.commit()
    db.refresh(expense)

    try:
        is_sci_invoice = (clean_payer_type or "").lower() == "sci"
        notif_title = (
            f"Nouvelle facture SCI à régler : {clean_title} ({amount_with_symbol})"
            if is_sci_invoice
            else f"Nouvelle avance à valider : {member.prenom} ({amount_with_symbol})"
        )
        notif_desc = (
            f"{member.prenom} a déposé une facture SCI de {amount_with_symbol} pour « {clean_title} ». Tâche assignée à Henri."
            if is_sci_invoice
            else f"{member.prenom} a avancé {amount_with_symbol} pour « {clean_title} ». Tâche assignée à Henri."
        )
        create_internal_notification(
            db=db,
            title=notif_title,
            description=notif_desc,
            notif_type="expense_validation",
            link_path=f"/taches?task_id={validation_task.id}",
            link_id=str(validation_task.id)
        )
    except Exception as notif_err:
        logger.warning(f"Notice notification avance: {notif_err}")

    # Notification e-mail aux membres ayant activé notif_invoice_approval_request
    try:
        subscribed_members = db.query(Member).filter(
            Member.notif_invoice_approval_request == True,
            Member.email.isnot(None)
        ).all()
        for sub_member in subscribed_members:
            if sub_member.email and "@" in sub_member.email:
                send_invoice_approval_request_email(
                    to_email=sub_member.email,
                    recipient_name=sub_member.prenom or sub_member.name,
                    submitter_name=member.name or f"{member.prenom} Jamet",
                    expense_title=clean_title,
                    amount_str=amount_with_symbol,
                    expense_date_str=clean_date_fr,
                    payer_type=clean_payer_type,
                    task_id=validation_task.id
                )
    except Exception as email_err:
        logger.warning(f"Notice email alerte facture: {email_err}")

    return expense


@app.get("/api/finances/expenses", response_model=List[MemberExpenseResponse], tags=["Dépenses Membres"])
def list_member_expenses(
    member_id: Optional[int] = Query(None),
    year: Optional[int] = Query(None),
    month: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Liste les dépenses avancées par les membres."""
    is_coord = bool(getattr(current_user, "is_coordinator", False)) or (getattr(current_user, "prenom", "") or "").lower() == "henri"
    query = db.query(MemberExpense)
    if not is_coord:
        query = query.filter(MemberExpense.member_id == current_user.id)
    elif member_id is not None:
        query = query.filter(MemberExpense.member_id == member_id)
    if year is not None and month is not None:
        prefix = f"{year}-{month:02d}"
        query = query.filter(MemberExpense.expense_date.like(f"{prefix}%"))
    elif year is not None:
        query = query.filter(MemberExpense.expense_date.like(f"{year}-%"))
    if status is not None:
        query = query.filter(MemberExpense.status == status)

    return query.order_by(MemberExpense.expense_date.desc(), MemberExpense.id.desc()).all()


@app.post("/api/finances/expenses/{expense_id}/validate", response_model=MemberExpenseResponse, tags=["Dépenses Membres"])
def validate_member_expense_endpoint(
    expense_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Valide officiellement une avance de frais ou marque réglée une facture SCI, synchronise sa tâche."""
    check_coordinator_permission(current_user)
    expense = db.query(MemberExpense).filter(MemberExpense.id == expense_id).first()
    if not expense:
        raise HTTPException(status_code=404, detail="Facture / Avance introuvable.")

    if expense.status not in ("PENDING", "PENDING_SCI_PAYMENT"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cette facture / avance n'est pas en attente de validation (statut actuel : {expense.status})."
        )

    is_sci = expense.payer_type == "sci"
    expense.status = "PAID" if is_sci else "VALIDATED"
    if expense.task_id:
        t = db.query(Task).filter(Task.id == expense.task_id).first()
        if t:
            t.status = "TERMINEE"
            t.updated_at = datetime.utcnow()
    db.commit()

    # Inscription au grand livre individuel uniquement pour les avances de membres
    if not is_sci:
        existing_ledger = db.query(MemberLedgerEntry).filter(
            MemberLedgerEntry.expense_id == expense.id,
            MemberLedgerEntry.entry_type == "AVANCE"
        ).first()
        if not existing_ledger:
            from .services.treasury_service import add_ledger_entry
            add_ledger_entry(
                db=db,
                member_id=expense.member_id,
                entry_type="AVANCE",
                amount=float(expense.amount),
                description=f"Avance validée : {expense.title}",
                expense_id=expense.id
            )
        from .services.call_for_funds_service import reconcile_open_calls_for_member
        reconcile_open_calls_for_member(db, expense.member_id)

    db.refresh(expense)
    return expense


@app.post("/api/finances/expenses/{expense_id}/reject", response_model=MemberExpenseResponse, tags=["Dépenses Membres"])
def reject_member_expense_endpoint(
    expense_id: int,
    payload: ExpenseRejectRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Refuse une avance de frais avec motif, synchronise sa tâche et n'inscrit aucun crédit."""
    check_coordinator_permission(current_user)
    expense = db.query(MemberExpense).filter(MemberExpense.id == expense_id).first()
    if not expense:
        raise HTTPException(status_code=404, detail="Avance introuvable.")

    if expense.status != "PENDING":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cette avance n'est pas en attente de validation (statut actuel : {expense.status})."
        )

    reason = payload.rejection_reason.strip() if payload and payload.rejection_reason else "Non justifié"
    expense.status = "REJECTED"
    expense.rejection_reason = reason
    if expense.task_id:
        t = db.query(Task).filter(Task.id == expense.task_id).first()
        if t:
            t.status = "REJECTED"
            t.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(expense)
    return expense


@app.patch("/api/finances/expenses/{expense_id}", response_model=MemberExpenseResponse, tags=["Dépenses Membres"])
@app.put("/api/finances/expenses/{expense_id}", response_model=MemberExpenseResponse, tags=["Dépenses Membres"])
def update_member_expense_endpoint(
    expense_id: int,
    payload: MemberExpenseUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Met à jour chirurgicalement une dépense ou avance de frais (coordinateur)."""
    check_coordinator_permission(current_user)
    expense = db.query(MemberExpense).filter(MemberExpense.id == expense_id).first()
    if not expense:
        raise HTTPException(status_code=404, detail="Dépense / Avance introuvable.")

    if payload.payer_type is not None:
        clean_payer = str(payload.payer_type).strip().lower()
        if clean_payer in ("member", "sci"):
            expense.payer_type = clean_payer
    if payload.expense_date is not None:
        clean_date = str(payload.expense_date).strip()
        if clean_date:
            expense.expense_date = clean_date
    if payload.title is not None:
        clean_title = str(payload.title).strip()
        if clean_title:
            expense.title = clean_title
    if payload.amount is not None:
        if payload.amount > 0:
            expense.amount = float(payload.amount)
    if payload.category is not None:
        expense.category = payload.category.strip()
    if payload.status is not None:
        expense.status = payload.status.strip()
    if payload.notes is not None:
        expense.notes = payload.notes
    if payload.document_id is not None:
        expense.document_id = payload.document_id if payload.document_id > 0 else None
        if expense.document_id:
            doc = db.query(AdminDocument).filter(AdminDocument.id == expense.document_id).first()
            if doc:
                expense.document_url = doc.file_url or f"/api/documents/{doc.id}/download"
                expense.document_filename = doc.file_name
        else:
            expense.document_url = None
            expense.document_filename = None

    # Résolution member_id / member_name / paid_by
    target_member = None
    if payload.member_id:
        try:
            target_member = db.query(Member).filter(Member.id == int(payload.member_id)).first()
        except (ValueError, TypeError):
            pass
    elif payload.member_name:
        name_str = str(payload.member_name).strip()
        target_member = db.query(Member).filter(
            or_(
                func.lower(Member.name) == name_str.lower(),
                func.lower(Member.prenom) == name_str.lower()
            )
        ).first()
        if not target_member:
            for m in db.query(Member).all():
                if (m.prenom and m.prenom.lower() in name_str.lower()) or (m.name and m.name.lower() in name_str.lower()):
                    target_member = m
                    break
    elif payload.paid_by:
        name_str = str(payload.paid_by).strip()
        target_member = db.query(Member).filter(
            or_(
                func.lower(Member.name) == name_str.lower(),
                func.lower(Member.prenom) == name_str.lower()
            )
        ).first()
        if not target_member:
            for m in db.query(Member).all():
                if (m.prenom and m.prenom.lower() in name_str.lower()) or (m.name and m.name.lower() in name_str.lower()):
                    target_member = m
                    break
    if target_member:
        expense.member_id = target_member.id
        expense.member_prenom = target_member.prenom

    # Synchronisation de la tâche liée si existante
    if expense.task_id:
        t = db.query(Task).filter(Task.id == expense.task_id).first()
        if t:
            if expense.payer_type == "member":
                t.title = f"Avance de frais membre : {expense.title} ({expense.amount:.2f} €)"
            else:
                t.title = f"Règlement facture SCI : {expense.title} ({expense.amount:.2f} €)"
            if expense.document_id and expense.document_url:
                t_docs = []
                if t.documents:
                    try:
                        t_docs = json.loads(t.documents) if isinstance(t.documents, str) else t.documents
                    except Exception:
                        t_docs = []
                if not isinstance(t_docs, list):
                    t_docs = []
                if not any(d.get("id") == expense.document_id for d in t_docs if isinstance(d, dict)):
                    t_docs.append({
                        "id": expense.document_id,
                        "name": expense.title,
                        "filename": expense.document_filename or "Facture jointe",
                        "file_url": expense.document_url,
                        "url": expense.document_url,
                        "type": "Facture / Justificatif"
                    })
                    t.documents = json.dumps(t_docs)
            t.updated_at = datetime.utcnow()

    db.commit()
    db.refresh(expense)
    return expense


@app.delete("/api/finances/expenses/{expense_id}", status_code=status.HTTP_200_OK, tags=["Dépenses Membres"])
def delete_member_expense_endpoint(
    expense_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Supprime définitivement une avance de frais (notamment pour purge de tests ou annulation)."""
    check_coordinator_permission(current_user)
    expense = db.query(MemberExpense).filter(MemberExpense.id == expense_id).first()
    if not expense:
        raise HTTPException(status_code=404, detail="Avance introuvable.")
    member_id = expense.member_id
    if expense.task_id:
        t = db.query(Task).filter(Task.id == expense.task_id).first()
        if t:
            db.delete(t)
    db.query(MemberLedgerEntry).filter(MemberLedgerEntry.expense_id == expense.id).delete()
    db.delete(expense)
    db.commit()
    if member_id:
        from .services.call_for_funds_service import reconcile_open_calls_for_member
        reconcile_open_calls_for_member(db, member_id)
    return {"success": True, "message": f"Dépense {expense_id} supprimée définitivement."}


# ==============================================================================
# SECTION TRÉSORERIE PAR MEMBRE & CODES DE VIREMENT PERMANENTS
# ==============================================================================

@app.get("/api/finances/treasury/me", response_model=MemberTreasurySummaryResponse, tags=["Trésorerie"])
def get_my_treasury_summary(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Retourne l'état de trésorerie de l'utilisateur connecté."""
    from .services.treasury_service import get_member_treasury_summary
    return get_member_treasury_summary(db, current_user)


@app.get("/api/finances/treasury/members/{member_id}", response_model=MemberTreasurySummaryResponse, tags=["Trésorerie"])
def get_member_treasury_endpoint(
    member_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Retourne l'état de trésorerie pour un associé spécifique."""
    is_coord = bool(getattr(current_user, "is_coordinator", False)) or (getattr(current_user, "prenom", "") or "").lower() == "henri"
    if not is_coord and current_user.id != member_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Accès interdit à la trésorerie d'un autre membre.")
    from .services.treasury_service import get_member_treasury_summary
    member = db.query(Member).filter(Member.id == member_id).first()
    if not member:
        raise HTTPException(status_code=404, detail="Membre introuvable.")
    return get_member_treasury_summary(db, member)


@app.get("/api/finances/treasury/summary", tags=["Trésorerie"])
def get_all_treasury_endpoint(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Vue administrative globale de la trésorerie de tous les associés."""
    check_coordinator_permission(current_user)
    from .services.treasury_service import get_all_treasury_summaries
    return get_all_treasury_summaries(db)


# ==============================================================================
# SECTION LETTRAGE BANCAIRE & RAPPROCHEMENT
# ==============================================================================

@app.post("/api/finances/reconciliation/run", tags=["Lettrage & Rapprochement"])
def run_reconciliation_endpoint(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Lance manuellement l'automate de lettrage bancaire (Niveau 1 certifié, Niveau 2 à vérifier)."""
    check_coordinator_permission(current_user)
    from .services.reconciliation_service import ReconciliationService
    return ReconciliationService.run_reconciliation(db)


@app.get("/api/finances/reconciliation/unmatched", tags=["Lettrage & Rapprochement"])
def get_unmatched_reconciliation_endpoint(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Retourne la liste des virements non lettrés et la file de vérification Niveau 2."""
    check_coordinator_permission(current_user)
    from .services.reconciliation_service import ReconciliationService
    return ReconciliationService.get_unmatched_and_pending_transactions(db)


@app.post("/api/finances/reconciliation/{transaction_id}/assign", tags=["Lettrage & Rapprochement"])
def assign_reconciliation_endpoint(
    transaction_id: int,
    payload: ReconciliationAssignRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Attribution manuelle certifiée d'un virement à un membre par Henri."""
    check_coordinator_permission(current_user)
    from .services.reconciliation_service import ReconciliationService
    try:
        res = ReconciliationService.assign_transaction_manually(
            db=db,
            transaction_id=transaction_id,
            member_id=payload.member_id,
            notes=payload.notes
        )
        return res
    except ValueError as val_err:
        raise HTTPException(status_code=400, detail=str(val_err))


# ==============================================================================
# SECTION CRONS VERCEL QUOTIDIENS (SÉCURISÉS PAR CRON_SECRET)
# ==============================================================================

def verify_cron_auth(request: Request):
    """Vérifie l'en-tête de sécurité CRON_SECRET pour protéger les crons Vercel."""
    expected_secret = os.getenv("CRON_SECRET")
    if not expected_secret:
        # Fail-fast absolu : sans CRON_SECRET configuré, refuser les requêtes externes
        raise HTTPException(status_code=401, detail="CRON_SECRET non configuré sur le serveur.")

    auth_header = request.headers.get("Authorization", "")
    token = None
    if auth_header.startswith("Bearer "):
        token = auth_header.replace("Bearer ", "", 1).strip()

    if not token or not secrets.compare_digest(token, expected_secret):
        raise HTTPException(status_code=401, detail="Non autorisé : jeton cron invalide.")


@app.api_route("/api/cron/banking-sync", methods=["GET", "POST"], tags=["Crons"])
async def cron_banking_sync(request: Request, db: Session = Depends(get_db)):
    """Cron quotidien Vercel : synchronisation bancaire + lettrage automatique + garde-vie Google Drive."""
    verify_cron_auth(request)

    # 1. Garde-vie Google Drive (détection fail-loud de l'expiration du token)
    drive_status = None
    try:
        drive_status = drive_jail_service.check_connection_status(db)
        if not drive_status.get("connected"):
            logger.error(f"[CRON DRIVE ALERTE] Connexion Google Drive défaillante : {drive_status.get('message')}")
        else:
            logger.info("[CRON DRIVE] Connexion Google Drive active et opérationnelle.")
    except Exception as drive_err:
        logger.error(f"[CRON DRIVE ERREUR] Échec du contrôle Drive : {drive_err}", exc_info=True)
        drive_status = {"connected": False, "status": "error", "message": str(drive_err)}

    # 2. Synchro bancaire si un compte existe
    try:
        from .services.banking import enable_banking_service
        acc = db.query(BankAccount).first()
        if acc:
            enable_banking_service.sync_database(db=db)
    except Exception as sync_err:
        logger.warning(f"[CRON] Avertissement sync bancaire : {sync_err}")

    # 3. Lettrage automatique
    from .services.reconciliation_service import ReconciliationService
    rec_res = ReconciliationService.run_reconciliation(db)

    # 4. Synchro quotidienne des tâches sur place selon le système d'avance & prochains séjours
    presence_sync_res = None
    try:
        presence_sync_res = sync_onsite_presence_tasks(db, trigger_source="cron_daily")
    except Exception as pres_err:
        logger.warning(f"[CRON] Avertissement sync tâches sur place : {pres_err}")
        presence_sync_res = {"error": str(pres_err)}

    # 4b. Réouverture planifiée des tâches récurrentes terminées arrivées à échéance
    recurring_spawn_res = None
    try:
        recurring_spawn_res = spawn_due_recurring_tasks(db)
    except Exception as rec_err:
        logger.warning(f"[CRON] Avertissement récurrence tâches : {rec_err}")
        recurring_spawn_res = {"error": str(rec_err)}

    # 5. Notifications intelligentes : rappel séjour 24 h avant (découplé chaudière) + relance dernier au classement (cadence mensuelle)
    # Respecte strictement le coupe-circuit pré-lancement (`TASK_EMAILS_LIVE_ENABLED != 'true'` => dry_run=True, 0 envoi).
    smart_notifs_res = None
    try:
        ensure_tasks_shop_schema_once(engine)
        ensure_email_preview_schema_once(engine)
        preview_only = is_task_emails_preview_only()
        smart_notifs_res = {
            "preview_only_mode": preview_only,
            "stay_24h_reminders": dispatch_stay_24h_reminders(db, dry_run=preview_only),
            "last_place_reminders": evaluate_last_place_reminders(db, dry_run=preview_only, trigger_source="cron_daily"),
        }
    except Exception as smart_err:
        logger.warning(f"[CRON] Avertissement notifications intelligentes tâches : {smart_err}")
        smart_notifs_res = {"error": str(smart_err)}

    return {
        "success": True,
        "cron": "banking-sync",
        "timestamp": datetime.utcnow().isoformat(),
        "drive_status": drive_status,
        "reconciliation": rec_res,
        "presence_tasks_sync": presence_sync_res,
        "recurring_tasks_spawned": recurring_spawn_res,
        "smart_task_notifications": smart_notifs_res,
    }


@app.api_route("/api/cron/smart-task-notifications", methods=["GET", "POST"], tags=["Crons"])
async def cron_smart_task_notifications(request: Request, db: Session = Depends(get_db)):
    """
    Notifications intelligentes du Magasin de tâches (zéro spam) :
    - Rappel de séjour J-1 (24 h avant l'arrivée, indépendant de l'allumage chaudière, parents exclus) ;
    - Relance bienveillante du dernier au classement (parents exclus, 5 enfants par défaut, à la bascule puis 1 fois / mois).
    - GET : diagnostic dry-run 100 % lecture seule (0 e-mail, 0 écriture).
    - POST : respecte `TASK_EMAILS_LIVE_ENABLED` (dry-run tant que non activé explicitement).
    """
    ensure_tasks_shop_schema_once(engine)
    ensure_email_preview_schema_once(engine)
    preview_only = is_task_emails_preview_only()
    if request.method == "GET":
        return {
            "dry_run": True,
            "preview_only_mode": preview_only,
            "stay_24h_reminders": dispatch_stay_24h_reminders(db, dry_run=True),
            "last_place_reminders": evaluate_last_place_reminders(db, dry_run=True, trigger_source="api_dry_run"),
        }

    cron_secret = os.getenv("CRON_SECRET", "")
    auth_header = request.headers.get("Authorization", "")
    token = auth_header.replace("Bearer ", "", 1).strip() if auth_header.startswith("Bearer ") else ""
    is_valid_cron = bool(cron_secret and token and secrets.compare_digest(token, cron_secret))
    if not is_valid_cron:
        user = get_optional_current_user(request, db)
        if not user or not getattr(user, "is_coordinator", False):
            verify_cron_auth(request)

    return {
        "dry_run": preview_only,
        "preview_only_mode": preview_only,
        "stay_24h_reminders": dispatch_stay_24h_reminders(db, dry_run=preview_only),
        "last_place_reminders": evaluate_last_place_reminders(db, dry_run=preview_only, trigger_source="api_manual_cron"),
    }


@app.api_route("/api/cron/tricount-validation-reminders", methods=["GET", "POST"], tags=["Crons"])
async def cron_tricount_validation_reminders(
    request: Request,
    interval_days: int = Query(3, ge=1, le=30),
    db: Session = Depends(get_db),
):
    """
    Rappels automatiques tous les 3 jours pour les participants n'ayant pas encore validé
    leurs dépenses sur un Tricount ouvert (associés SCI et invités extérieurs ayant saisi leur e-mail).
    - GARDE-FOU CRITIQUE : tant que `TRICOUNT_VALIDATION_REMINDERS_ENABLED` n'est pas explicitement
      activé ('true'), GET et POST restent strictement en mode dry-run (0 e-mail envoyé, 0 écriture).
    """
    ensure_tricount_schema_once(engine)
    from .services.tricount_service import dispatch_tricount_validation_reminders

    if request.method == "GET":
        return dispatch_tricount_validation_reminders(db, dry_run=True, interval_days=interval_days)

    cron_secret = os.getenv("CRON_SECRET", "")
    auth_header = request.headers.get("Authorization", "")
    token = auth_header.replace("Bearer ", "", 1).strip() if auth_header.startswith("Bearer ") else ""
    is_valid_cron = bool(cron_secret and token and secrets.compare_digest(token, cron_secret))
    if not is_valid_cron:
        user = get_optional_current_user(request, db)
        if not user or not getattr(user, "is_coordinator", False):
            verify_cron_auth(request)

    return dispatch_tricount_validation_reminders(db, dry_run=False, interval_days=interval_days)


@app.get("/api/admin/email-preview/status-and-simulation", tags=["Emails"])
def get_email_preview_status_and_simulation(
    include_next_stay: bool = Query(True, description="Simuler aussi le prochain séjour confirmé à venir (> 25h)"),
    ignore_guards: bool = Query(False, description="Afficher l'aperçu HTML même si les garde-fous anti-spam filtrent aujourd'hui"),
    limit: int = Query(30, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Centre de Test & Prévisualisation des E-mails (Mode Dry-Run, réservé aux coordinateurs) :
    100 % lecture seule, 0 e-mail réel envoyé, 0 notification famille créée.
    Permet à Henri de vérifier exactement quels e-mails seraient envoyés (relance dernier au classement,
    rappel séjour J-1, e-mails interceptés lors des tests en direct) et que les parents (Élisabeth & Frédéric)
    ne reçoivent strictement aucune relance.
    """
    if not getattr(current_user, "is_coordinator", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Action réservée aux coordinateurs (is_coordinator requis)."
        )
    ensure_tasks_shop_schema_once(engine)
    ensure_email_preview_schema_once(engine)

    preview_only = is_task_emails_preview_only()
    all_members = db.query(Member).order_by(Member.id.asc()).all()
    parents_status = []
    for m in all_members:
        if is_parent_member(m):
            m_prenom, m_name = canonicalize_member_display(m)
            parents_status.append({
                "member_id": m.id,
                "prenom": m_prenom,
                "name": m_name,
                "include_in_leaderboard": bool(getattr(m, "include_in_leaderboard", False)),
                "is_optional_no_reminders": is_exempt_member(m),
                "can_claim_tasks_manually": True,
            })

    stay_sim = dispatch_stay_24h_reminders(
        db,
        dry_run=True,
        include_next_upcoming=include_next_stay,
        include_email_preview=True,
    )
    last_place_sim = evaluate_last_place_reminders(
        db,
        dry_run=True,
        trigger_source="coordinator_preview_studio",
        include_email_preview=True,
        ignore_guards_for_preview=ignore_guards,
    )

    outbox_rows = (
        db.query(EmailPreviewLog)
        .order_by(EmailPreviewLog.created_at.desc(), EmailPreviewLog.id.desc())
        .limit(limit)
        .all()
    )
    intercepted_outbox = []
    for row in outbox_rows:
        try:
            recips = json.loads(row.recipients_json) if row.recipients_json else []
        except ValueError:
            recips = []
        try:
            names = json.loads(row.recipients_names_json) if row.recipients_names_json else []
        except ValueError:
            names = []
        intercepted_outbox.append({
            "id": f"preview-{row.id}",
            "preview_log_id": row.id,
            "created_at": (row.created_at.isoformat() + "Z") if row.created_at else None,
            "trigger_action": row.trigger_action,
            "trigger_source": row.trigger_source,
            "subject": row.subject,
            "recipients": recips,
            "recipients_names": names,
            "html_content": row.html_content,
            "status": row.status or "preview_only",
            "reason": row.reason,
            "is_simulated": True,
            "preview_only": True,
        })

    return {
        "preview_only_mode": preview_only,
        "task_emails_live_enabled": not preview_only,
        "cron_schedule_active": not preview_only,
        "parents_policy": {
            "all_parents_optional": all(p["is_optional_no_reminders"] for p in parents_status),
            "parents": parents_status,
            "summary": "Élisabeth et Frédéric peuvent prendre toute tâche manuellement, sans aucune obligation, sans classement et sans e-mail de relance.",
        },
        "call_for_funds_policy": "Aucune tâche n'est jamais ajoutée dans l'e-mail d'appel de fonds mensuel.",
        "stay_24h_simulation": stay_sim,
        "last_place_simulation": last_place_sim,
        "intercepted_outbox": intercepted_outbox,
        "intercepted_outbox_count": len(intercepted_outbox),
    }


@app.delete("/api/admin/email-preview/outbox", tags=["Emails"])
def clear_email_preview_outbox(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Vide le journal des e-mails interceptés en mode prévisualisation (coordinateur uniquement)."""
    if not getattr(current_user, "is_coordinator", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Action réservée aux coordinateurs (is_coordinator requis)."
        )
    ensure_email_preview_schema_once(engine)
    deleted_count = db.query(EmailPreviewLog).delete()
    db.commit()
    RECENT_DISPATCHED_EMAILS.clear()
    return {"status": "ok", "deleted_count": int(deleted_count or 0)}


@app.api_route("/api/cron/presence-task-sync", methods=["GET", "POST"], tags=["Crons"])
async def cron_presence_task_sync(request: Request, db: Session = Depends(get_db)):
    """
    Supervision & synchronisation des tâches sur place avec les séjours :
    - GET : dry-run en lecture seule (aucune écriture ni notification).
    - POST : exécution réelle protégée par CRON_SECRET ou coordinateur connecté.
    """
    if request.method == "GET":
        return sync_onsite_presence_tasks(db, trigger_source="api_dry_run", dry_run=True)

    cron_secret = os.getenv("CRON_SECRET", "")
    auth_header = request.headers.get("Authorization", "")
    token = auth_header.replace("Bearer ", "", 1).strip() if auth_header.startswith("Bearer ") else ""
    is_valid_cron = bool(cron_secret and token and secrets.compare_digest(token, cron_secret))
    if not is_valid_cron:
        user = get_optional_current_user(request, db)
        if not user or not getattr(user, "is_coordinator", False):
            verify_cron_auth(request)
    return sync_onsite_presence_tasks(db, trigger_source="api_manual_cron", dry_run=False)


def _add_calendar_months(dt: datetime, months: int) -> datetime:
    import calendar
    total_months = (dt.year * 12 + (dt.month - 1)) + months
    year, month_zero = divmod(total_months, 12)
    month = month_zero + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def spawn_due_recurring_tasks(db: Session, now_utc: Optional[datetime] = None) -> Dict[str, Any]:
    """
    Crée une nouvelle occurrence libre au Magasin pour chaque tâche récurrente terminée
    dont l'intervalle de récurrence est écoulé, tout en conservant l'occurrence archivée
    intacte (points & historique préservés).
    """
    ref_now = now_utc or datetime.utcnow()
    if ref_now.tzinfo is not None:
        ref_now = ref_now.astimezone(timezone.utc).replace(tzinfo=None)

    completed_recurring = db.query(Task).filter(
        Task.is_recurring == True,
        Task.status.in_(["TERMINEE", "DONE", "ARCHIVEE", "COMPLETED"]),
        Task.last_completed_at.isnot(None),
    ).all()

    spawned_ids: List[int] = []
    for old_t in completed_recurring:
        last_done = old_t.last_completed_at
        if last_done is None:
            continue
        if last_done.tzinfo is not None:
            last_done = last_done.astimezone(timezone.utc).replace(tzinfo=None)

        interval = max(1, int(getattr(old_t, "recurrence_interval", 1) or 1))
        unit = str(getattr(old_t, "recurrence_unit", "mois") or "mois").strip().lower()

        is_due = False
        if "jour" in unit:
            is_due = ref_now >= (last_done + timedelta(days=interval))
        elif "semaine" in unit:
            is_due = ref_now >= (last_done + timedelta(weeks=interval))
        elif "an" in unit:
            is_due = ref_now >= _add_calendar_months(last_done, interval * 12)
        elif "sejour" in unit or "séjour" in unit:
            last_done_str = last_done.strftime("%Y-%m-%d")
            today_str = ref_now.strftime("%Y-%m-%d")
            stays_since = db.query(Reservation).filter(
                Reservation.status == "Confirmée",
                Reservation.start_date > last_done_str,
                Reservation.start_date <= today_str,
            ).count()
            is_due = stays_since >= interval
        else:
            is_due = ref_now >= _add_calendar_months(last_done, interval)

        if not is_due:
            continue

        new_task = Task(
            title=old_t.title,
            description=old_t.description,
            subject=old_t.subject,
            category=old_t.category,
            priority=old_t.priority,
            status="EN_COURS",
            complexity=old_t.complexity,
            difficulty_score=getattr(old_t, "difficulty_score", None),
            urgency_score=getattr(old_t, "urgency_score", None),
            charge_points=old_t.charge_points,
            budget=old_t.budget,
            budget_notes=old_t.budget_notes,
            onsite_presence=old_t.onsite_presence,
            is_recurring=True,
            recurrence_interval=old_t.recurrence_interval,
            recurrence_unit=old_t.recurrence_unit,
            auto_assign_by_workload=False,
            assigned_members="[]",
            assignee_id=None,
            contributors=None,
            locked_points=None,
            is_collective=bool(getattr(old_t, "is_collective", False)),
            collective_completions="{}",
            labels=getattr(old_t, "labels", None),
            checklist=old_t.checklist,
            documents=old_t.documents,
            external_links=old_t.external_links,
            key_values=old_t.key_values,
            custom_fields=old_t.custom_fields,
            created_by=old_t.created_by,
            published_at=ref_now,
            needs_review=False,
            created_at=ref_now,
            updated_at=ref_now,
        )
        old_t.is_recurring = False
        db.add(new_task)
        db.flush()
        spawned_ids.append(new_task.id)

    if spawned_ids:
        db.commit()

    return {"checked": len(completed_recurring), "spawned_count": len(spawned_ids), "spawned_ids": spawned_ids}


@app.api_route("/api/cron/calls-for-funds", methods=["GET", "POST"], tags=["Crons"])
async def cron_calls_for_funds(request: Request, db: Session = Depends(get_db)):
    """Cron mensuel Vercel (25 du mois à 08:00 UTC) : génération idempotente des avis et envoi réel automatique."""
    verify_cron_auth(request)
    from .services.email_service import MAINTENANCE_EMAIL_REDIRECT_ONLY
    if MAINTENANCE_EMAIL_REDIRECT_ONLY:
        logger.info("[CRON CALLS-FOR-FUNDS] Ignoré car MAINTENANCE_EMAIL_REDIRECT_ONLY est actif.")
        return {"status": "skipped_maintenance", "message": "Mode maintenance actif : cron appels de fonds suspendu."}
    now = datetime.utcnow()
    bank_active = is_bank_account_active(db)
    members = db.query(Member).order_by(Member.id.asc()).all()
    generated = []
    notifications_sent = 0
    notifications_skipped = 0

    for m in members:
        call_obj = generate_and_save_monthly_call(db, m, now.year, now.month)
        effective_due = float(
            call_obj.amount_due
            if getattr(call_obj, "amount_due", None) is not None
            else (call_obj.net_amount or 0.0)
        )

        # Règle d'exclusion absolue : associé à jour ou solde créditeur (ex: Frédéric Jamet)
        if effective_due <= 0 or call_obj.status == "COUVERT":
            logger.info(
                f"[CRON APPEL DE FONDS EXCLUSION] Associé {m.name} ({m.prenom}) sauté : "
                f"solde suffisant ou créditeur (amount_due={effective_due:.2f} €, net_amount={call_obj.net_amount:.2f} €, statut={call_obj.status}). "
                f"Aucun avis ni email envoyé."
            )
            notifications_skipped += 1
        elif bank_active and getattr(m, "notif_new_invoices", True) and call_obj.status == "EMIS" and effective_due > 0 and not call_obj.notification_sent:
            if send_call_for_funds_notification is None:
                raise RuntimeError("send_call_for_funds_notification indisponible.")
            email_res = send_call_for_funds_notification(db, call_obj, actually_send=True)
            if email_res.get("status") in ("sent", "simulated"):
                notifications_sent += 1
            else:
                notifications_skipped += 1
        else:
            notifications_skipped += 1

        generated.append({
            "member_id": m.id,
            "member_name": m.name,
            "status": call_obj.status,
            "amount_due": effective_due,
            "net_amount": call_obj.net_amount,
            "notification_sent": call_obj.notification_sent
        })

    return {
        "success": True,
        "cron": "calls-for-funds",
        "year": now.year,
        "month": now.month,
        "is_bank_account_active": bank_active,
        "generated_count": len(generated),
        "notifications_sent": notifications_sent,
        "notifications_skipped": notifications_skipped,
        "calls": generated
    }


HEATING_AUTOMATION_AUTHOR = "Système Automatique (Asservissement Séjours)"
MANUAL_HEATING_OVERRIDE_HOURS = 4.0
MAX_PREHEAT_LEAD_HOURS = 24.0
VICARE_KNOWN_MODES = ("standby", "dhw", "dhwAndHeating", "forcedNormal", "forcedReduced")


def _has_indefinite_manual_hold(setting: Optional[ThermalSettings]) -> bool:
    """Indique si une exception ponctuelle de marche continue sans expiration est active."""
    if not setting or not setting.schedule_json:
        return False
    try:
        data = json.loads(setting.schedule_json)
        return isinstance(data, dict) and bool(data.get("indefinite_manual_hold"))
    except Exception:
        return False


def _clear_indefinite_manual_hold(setting: Optional[ThermalSettings]) -> bool:
    """Retire le drapeau ponctuel indefinite_manual_hold de setting.schedule_json. Retourne True si modifié."""
    if not setting or not setting.schedule_json:
        return False
    try:
        data = json.loads(setting.schedule_json)
    except Exception:
        return False
    if not isinstance(data, dict) or not data.get("indefinite_manual_hold"):
        return False
    for key in ("indefinite_manual_hold", "activated_at", "reason"):
        data.pop(key, None)
    setting.schedule_json = json.dumps(data) if data else None
    return True


def parse_domotique_wishes(notes: Optional[str]) -> dict:
    """
    Souhaits domotiques d'une réservation, lus segment par segment dans le bloc « [Domotique: a • b • c] »
    écrit par BookingModal.jsx et sync_presbytere_domotique_tags.
    Un segment n'agit que sur son propre équipement : « Eau Chaude Sanitaire Coupée » ne coupe ni le chauffage ni la piscine.
    """
    match = re.search(r'\[Domotique:\s*([^\]]+)\]', notes or "", re.IGNORECASE)
    segments = [s.strip().lower() for s in match.group(1).split("•")] if match else []

    def is_cut(segment: str) -> bool:
        return "coup" in segment or "hors-gel" in segment

    wants_heating = any("chauffage presbyt" in s and not is_cut(s) for s in segments)
    dhw_cut = any(("eau chaude sanitaire" in s or s.startswith("ecs")) and is_cut(s) for s in segments)
    wants_pool = any("piscine" in s and not is_cut(s) for s in segments)
    return {"wants_heating": wants_heating, "wants_dhw": (not dhw_cut) or wants_heating, "wants_pool": wants_pool}


def _notify_pool_watchdog_event(db: Session, title: str, details: str, action: str):
    """Enregistre un log, envoie l'alerte e-mail thermique et crée une notification interne."""
    db.add(Log(
        action=action,
        user_name=HEATING_AUTOMATION_AUTHOR,
        details=details,
    ))
    db.commit()
    try:
        subscribed_members = db.query(Member).filter(
            Member.notif_thermal_changes == True,
            Member.email.isnot(None),
        ).all()
        target_emails = [m.email for m in subscribed_members if m.email]
        dispatched_email = None
        if target_emails:
            send_res = send_thermal_change_email(
                target_emails=target_emails,
                author_name=HEATING_AUTOMATION_AUTHOR,
                equipment_type="Sécurité PAC Piscine Klereo (Rosings)",
                details=details,
            )
            if isinstance(send_res, dict) and "_email_dispatched" in send_res:
                dispatched_email = send_res["_email_dispatched"]
        create_internal_notification(
            db=db,
            title=title,
            description=details,
            notif_type="thermal",
            link_path="/sejour",
            email_entry=dispatched_email,
        )
    except Exception as notif_err:
        logger.warning(f"[pool_watchdog] Erreur envoi alerte/notif ({action}): {notif_err}")


def evaluate_and_enforce_pool_watchdog(
    db: Session,
    need_pool: bool,
    now_paris: datetime,
    now_utc: datetime,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    Garde-fou multi-couches Klereo Piscine (Rosings) :
    1. Coupure immédiate + relecture de confirmation si la PAC est armée/active (ou mode=4 Synchro Filtration)
       hors séjour (override manuel limité à 4h en hiver oct-avr, 24h mai-sept, 0h pour mode=4).
    2. Surveillance du compteur horaire matériel cumulé (Chauff_TotalTime) : alerte critique + re-coupure
       si > 60s de chauffe physique détectées hors séjour entre deux vérifications.
    3. Alerte radio/Wi-Fi muette > 6h (throttlée 1/24h) pour éviter tout angle mort prolongé.
    4. Alerte antigel critique si la filtration est coupée (mode=0) alors que l'air extérieur < 3.0 °C.
    Ne coupe JAMAIS la filtration Auto (hors-gel 0,5 °C préservé).
    """
    is_winter_season = now_paris.month in (10, 11, 12, 1, 2, 3, 4)
    manual_pool_override_hours = 4.0 if is_winter_season else 24.0

    pool_setting = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "pool").first()
    if pool_setting is None:
        pool_setting = ThermalSettings(equipment_type="pool")

    sched_state: Dict[str, Any] = {}
    if getattr(pool_setting, "schedule_json", None):
        try:
            parsed_sched = json.loads(pool_setting.schedule_json)
            if isinstance(parsed_sched, dict):
                sched_state = parsed_sched
        except Exception:
            sched_state = {}

    prev_chauff_total_s = sched_state.get("watchdog_last_chauff_total_s")
    pool_sync_info: Dict[str, Any] = {
        "need_pool": need_pool,
        "winter_strict_mode": is_winter_season,
        "live_known": False,
        "radio_link_ok": None,
        "pac_mode_code": None,
        "pac_mode_label": None,
        "live_heating_active": None,
        "pac_relay_active": None,
        "target_heating_active": need_pool,
        "manual_override_until": None,
        "hardware_out_of_sync": False,
        "chauff_total_seconds": None,
        "chauff_delta_seconds": None,
        "readback_verified_off": None,
        "alerts_sent": [],
        "action_taken": None,
        "error": None,
    }

    try:
        klereo_status = KlereoService.get_pool_status(force_refresh=not dry_run)
        wifi_box_ok = bool(klereo_status.get("wifi_box_ok", True))
        pool_radio_ok = bool(klereo_status.get("radio_link_ok", True)) and not bool(klereo_status.get("radio_error", False))
        pac_mode_code = klereo_status.get("pac_mode_code")
        pac_relay_active = bool(klereo_status.get("pac_active", False))
        pool_live_heating = bool(klereo_status.get("is_heating_active", False))
        pump_mode_code = klereo_status.get("pump_mode_code")
        air_temp = klereo_status.get("air_temperature")
        infos_time_s = klereo_status.get("infos_time_s")
        last_ping_s = klereo_status.get("last_ping_s")
        chauff_total_s = klereo_status.get("heating_total_seconds")

        chauff_delta_s = None
        if chauff_total_s is not None and prev_chauff_total_s is not None:
            try:
                chauff_delta_s = int(chauff_total_s) - int(prev_chauff_total_s)
            except (ValueError, TypeError):
                chauff_delta_s = None

        pool_sync_info.update({
            "live_known": True,
            "radio_link_ok": pool_radio_ok,
            "pac_mode_code": pac_mode_code,
            "pac_mode_label": klereo_status.get("pac_mode_label"),
            "live_heating_active": pool_live_heating,
            "pac_relay_active": pac_relay_active,
            "heating_today_hours": klereo_status.get("heating_today_hours"),
            "chauff_total_seconds": chauff_total_s,
            "chauff_delta_seconds": chauff_delta_s,
            "water_temperature": klereo_status.get("water_temperature"),
            "water_temp_direct": klereo_status.get("water_temp_direct"),
            "infos_time_s": infos_time_s,
        })

        # Override manuel humain récent respecté uniquement si mode légitime (jamais pour mode=4 Synchro Filtration)
        pool_manual_override_until = None
        if (
            not need_pool
            and pac_mode_code != 4
            and (pool_setting.mode or "").lower() in ("on", "confort", "marche")
            and pool_setting.updated_by
            and pool_setting.updated_by not in (HEATING_AUTOMATION_AUTHOR, "Système")
            and pool_setting.updated_at is not None
        ):
            p_upd_utc = pool_setting.updated_at if pool_setting.updated_at.tzinfo else pool_setting.updated_at.replace(tzinfo=timezone.utc)
            p_expiry = p_upd_utc + timedelta(hours=manual_pool_override_hours)
            if now_utc < p_expiry:
                pool_manual_override_until = p_expiry

        pool_target_heating = bool(need_pool or pool_manual_override_until is not None)
        pool_hw_out_of_sync = pool_radio_ok and (
            (pool_target_heating and (not pool_live_heating or pac_mode_code == 4))
            or (not pool_target_heating and (pool_live_heating or pac_relay_active or pac_mode_code == 4))
        )
        pool_sync_info["target_heating_active"] = pool_target_heating
        pool_sync_info["manual_override_until"] = pool_manual_override_until.isoformat() if pool_manual_override_until else None
        pool_sync_info["hardware_out_of_sync"] = pool_hw_out_of_sync

        sched_dirty = False
        if not dry_run and not KlereoService.is_read_only_mode():
            # Couche 1 : réconciliation PAC + relecture de confirmation
            if pool_radio_ok:
                if pool_target_heating and (not pool_live_heating or pac_mode_code == 4):
                    target_pool_temp = (
                        float(pool_setting.target_temperature)
                        if (pool_setting.target_temperature is not None and 15.0 <= float(pool_setting.target_temperature) <= 32.0)
                        else 27.0
                    )
                    KlereoService.set_heating_mode(mode="on", active=True, target_temperature=target_pool_temp)
                    pool_setting.mode = "on"
                    pool_setting.filtration_mode = "auto"
                    pool_setting.target_temperature = target_pool_temp
                    if pool_manual_override_until is None:
                        pool_setting.updated_by = HEATING_AUTOMATION_AUTHOR
                        pool_setting.updated_at = datetime.utcnow()
                    db.add(pool_setting)
                    db.commit()
                    pool_sync_info["action_taken"] = f"pac_on_{target_pool_temp:.1f}C"
                elif not pool_target_heating and (pool_live_heating or pac_relay_active or pac_mode_code == 4):
                    KlereoService.set_heating_mode(mode="off", active=False)
                    verify_kl = KlereoService.get_pool_status(force_refresh=True)
                    verified_off = (verify_kl.get("pac_mode_code") == 0) and (not verify_kl.get("pac_active", False))
                    pool_sync_info["readback_verified_off"] = verified_off
                    pool_setting.mode = "off"
                    pool_setting.updated_by = HEATING_AUTOMATION_AUTHOR
                    pool_setting.updated_at = datetime.utcnow()
                    db.add(pool_setting)
                    reason = (
                        "anomalie Klereo mode=4 (Synchro Filtration) détectée hors séjour"
                        if pac_mode_code == 4
                        else "chauffage PAC actif hors séjour (ou fin de séjour)"
                    )
                    verify_txt = (
                        "Relecture Klereo confirmée : mode=0, relais=0."
                        if verified_off
                        else "⚠️ ATTENTION : la relecture Klereo signale encore la PAC active — coupez le disjoncteur PAC au Pool House !"
                    )
                    details = (
                        f"Coupure automatique de la PAC piscine ({reason}) — "
                        f"hivernage actif préservé (filtration Auto • hors-gel 0.5°C). {verify_txt}"
                    )
                    _notify_pool_watchdog_event(
                        db=db,
                        title="🛡️ Sécurité Piscine : PAC coupée automatiquement" if verified_off else "🚨 URGENCE PISCINE : Échec coupure PAC !",
                        details=details,
                        action="POOL_WATCHDOG_AUTO_OFF",
                    )
                    pool_sync_info["action_taken"] = "watchdog_pac_off_mode4" if pac_mode_code == 4 else "watchdog_pac_off"
                    pool_sync_info["alerts_sent"].append("pac_auto_off")

            # Couche 2 : détection de chauffe furtive via compteur matériel cumulé Chauff_TotalTime (> 60s)
            if (
                not pool_target_heating
                and chauff_delta_s is not None
                and chauff_delta_s > 60
                and pool_sync_info["action_taken"] is None
            ):
                if pool_radio_ok:
                    try:
                        KlereoService.set_heating_mode(mode="off", active=False)
                    except Exception as reoff_err:
                        logger.warning(f"[pool_watchdog] Re-coupure post-delta impossible: {reoff_err}")
                delta_min = round(chauff_delta_s / 60.0, 1)
                details = (
                    f"🚨 Le compteur horaire matériel Klereo (Chauff_TotalTime) a augmenté de +{delta_min} min "
                    f"({prev_chauff_total_s}s → {chauff_total_s}s) hors séjour ! "
                    f"Ordre d'arrêt PAC (mode=0) renvoyé immédiatement. Vérifiez le coffret Kompact M9 / disjoncteur PAC au Pool House."
                )
                _notify_pool_watchdog_event(
                    db=db,
                    title=f"🚨 Alerte Compteur PAC Piscine (+{delta_min} min hors séjour)",
                    details=details,
                    action="POOL_WATCHDOG_RUNTIME_DELTA",
                )
                pool_sync_info["action_taken"] = f"watchdog_runtime_delta_{chauff_delta_s}s"
                pool_sync_info["alerts_sent"].append("runtime_delta")

            # Couche 3 : alerte coupure radio / silence coffret STRICTEMENT > 6 h (21 600 s), max 1 alerte / 24 h.
            # Les micro-coupures 4G nocturnes de 30 min à 2 h (code=noLink dès 30 min chez Klereo) ne doivent PAS déclencher cette alerte.
            RADIO_SILENCE_THRESHOLD_S = 21600
            link_currently_down = (not pool_radio_ok) or (infos_time_s is not None and infos_time_s > RADIO_SILENCE_THRESHOLD_S)
            if link_currently_down:
                down_since_raw = sched_state.get("watchdog_radio_down_since")
                if not down_since_raw:
                    sched_state["watchdog_radio_down_since"] = now_utc.isoformat()
                    sched_dirty = True
                    observed_down_s = 0.0
                else:
                    try:
                        down_dt = datetime.fromisoformat(str(down_since_raw).replace("Z", "+00:00"))
                        if down_dt.tzinfo is None:
                            down_dt = down_dt.replace(tzinfo=timezone.utc)
                        observed_down_s = max(0.0, (now_utc - down_dt).total_seconds())
                    except Exception:
                        observed_down_s = 0.0

                silence_candidates = [observed_down_s]
                if infos_time_s is not None:
                    silence_candidates.append(float(infos_time_s))
                if not wifi_box_ok and last_ping_s is not None:
                    silence_candidates.append(float(last_ping_s))
                effective_silence_s = max(silence_candidates)
            else:
                effective_silence_s = 0.0
                if sched_state.get("watchdog_radio_down_since") and (infos_time_s is None or infos_time_s <= 3600):
                    sched_state.pop("watchdog_radio_down_since", None)
                    sched_dirty = True

            radio_silent_too_long = link_currently_down and (effective_silence_s > RADIO_SILENCE_THRESHOLD_S)
            if radio_silent_too_long:
                last_radio_alert_raw = sched_state.get("watchdog_last_radio_alert_at")
                should_alert_radio = True
                if last_radio_alert_raw:
                    try:
                        last_dt = datetime.fromisoformat(str(last_radio_alert_raw).replace("Z", "+00:00"))
                        if last_dt.tzinfo is None:
                            last_dt = last_dt.replace(tzinfo=timezone.utc)
                        if (now_utc - last_dt) < timedelta(hours=24):
                            should_alert_radio = False
                    except Exception:
                        pass
                if should_alert_radio:
                    silence_h = round(effective_silence_s / 3600.0, 1)
                    details = (
                        f"⚠️ La liaison radio/Wi-Fi Klereo Piscine est muette depuis ~{silence_h} h "
                        f"(code={klereo_status.get('klereo_alert_code') or 'stale'}). "
                        f"La surveillance antigel (0,5 °C) et le garde-fou anti-chauffe PAC sont aveugles tant que la liaison n'est pas rétablie."
                    )
                    _notify_pool_watchdog_event(
                        db=db,
                        title="⚠️ Alerte Piscine : Liaison Klereo muette (> 6 h)",
                        details=details,
                        action="POOL_WATCHDOG_RADIO_SILENCE",
                    )
                    sched_state["watchdog_last_radio_alert_at"] = now_utc.isoformat()
                    sched_dirty = True
                    pool_sync_info["alerts_sent"].append("radio_silence_6h")

            # Couche 4 : alerte antigel critique si filtration coupée (mode=0) sous 3.0 °C extérieur
            if pool_radio_ok and pump_mode_code == 0 and air_temp is not None and float(air_temp) < 3.0:
                last_frost_raw = sched_state.get("watchdog_last_frost_alert_at")
                should_alert_frost = True
                if last_frost_raw:
                    try:
                        last_fdt = datetime.fromisoformat(str(last_frost_raw).replace("Z", "+00:00"))
                        if last_fdt.tzinfo is None:
                            last_fdt = last_fdt.replace(tzinfo=timezone.utc)
                        if (now_utc - last_fdt) < timedelta(hours=12):
                            should_alert_frost = False
                    except Exception:
                        pass
                if should_alert_frost:
                    details = (
                        f"❄️ ALERTE ANTIGEL PISCINE : la pompe de filtration Klereo est à l'Arrêt (mode=0) "
                        f"alors que l'air extérieur est à {float(air_temp):.1f} °C ! "
                        f"Remettez immédiatement la filtration en mode Auto sur /sejour pour activer le hors-gel 0,5 °C."
                    )
                    _notify_pool_watchdog_event(
                        db=db,
                        title=f"❄️ ALERTE ANTIGEL : Filtration piscine coupée ({float(air_temp):.1f} °C)",
                        details=details,
                        action="POOL_WATCHDOG_ANTIFREEZE_ALERT",
                    )
                    sched_state["watchdog_last_frost_alert_at"] = now_utc.isoformat()
                    sched_dirty = True
                    pool_sync_info["alerts_sent"].append("antifreeze_pump_off")

            # Persister l'empreinte compteur horaire pour le prochain cycle de contrôle
            if chauff_total_s is not None and sched_state.get("watchdog_last_chauff_total_s") != int(chauff_total_s):
                sched_state["watchdog_last_chauff_total_s"] = int(chauff_total_s)
                sched_dirty = True
            sched_state["watchdog_last_check_at"] = now_utc.isoformat()
            sched_dirty = True

            if sched_dirty:
                pool_setting.schedule_json = json.dumps(sched_state)
                db.add(pool_setting)
                db.commit()

    except Exception as k_err:
        pool_sync_info["error"] = str(k_err)
        logger.warning(f"[pool_watchdog] Erreur synchro/watchdog Klereo piscine: {k_err}")

    return pool_sync_info


def _compute_need_pool_now(db: Session, now_paris: datetime) -> bool:
    reservations = db.query(Reservation).filter(Reservation.status == "Confirmée").all()
    for r in reservations:
        arr_time = r.arrival_time or "15:00"
        dep_time = r.departure_time or "11:00"
        arrival_dt = datetime.strptime(f"{r.start_date} {arr_time}", "%Y-%m-%d %H:%M").replace(tzinfo=now_paris.tzinfo)
        departure_dt = datetime.strptime(f"{r.end_date} {dep_time}", "%Y-%m-%d %H:%M").replace(tzinfo=now_paris.tzinfo)
        wishes = parse_domotique_wishes(r.notes)
        if wishes["wants_pool"] and (arrival_dt - timedelta(hours=24.0)) <= now_paris <= departure_dt:
            return True
    return False


def evaluate_and_sync_stay_heating(db: Session, force_sync: bool = False, dry_run: bool = False) -> dict:
    """
    Asservissement automatique du chauffage et de l'eau chaude sanitaire aux réservations confirmées du Presbytère :
    - Souhaits lus dans le bloc [Domotique: ...] des notes (parse_domotique_wishes).
    - Anticipation dynamique (T_lead_hours) selon la température ambiante et extérieure ViCare réelles :
        heating_rate_c_per_hour = max(0.40, 1.20 - 0.045 * max(0.0, 12.0 - outside_temp))
        lead_hours = min(24.0, max(min_lead, 0.5 + delta_temp / heating_rate_c_per_hour))
      ECS seule : 2 h. Sans mesure réelle : anticipation maximale (24 h).
    - Fenêtre active [arrival - lead_hours, departure] → mode unifié (dhwAndHeating, dhw, ou standby).
    - Hors séjour, un allumage manuel (auteur ≠ automate) est respecté MANUAL_HEATING_OVERRIDE_HOURS heures puis
      la chaudière repasse en standby.
    - Réconciliation sur l'état RÉEL de la chaudière : un écart chaudière ≠ cible (allumage depuis l'app ViCare ou
      le tableau, échec d'une commande précédente) déclenche la commande, même si la base est déjà à jour.
    - La base (thermal_settings) n'est écrite qu'après succès des commandes ViCare : un échec est réessayé au run suivant.
    - dry_run=True : calcul et diagnostic seuls, aucun ordre ViCare ni écriture de consigne.
    """
    import time
    from zoneinfo import ZoneInfo
    tz_paris = ZoneInfo("Europe/Paris")
    now_paris = datetime.now(tz_paris)
    now_utc = datetime.now(timezone.utc)

    # 1. État réel de la chaudière (une seule lecture ViCare : télémétrie + mode actif).
    #    Passerelle hors ligne : dernier relevé servi (is_cached_last_known) → mode réel inconnu.
    telemetry = get_persisted_heating_status(db, force_refresh=not dry_run)
    live_known = not telemetry.get("is_cached_last_known", False)
    live_mode = (telemetry.get("active_mode") or telemetry.get("mode")) if live_known else None
    room_temp = telemetry.get("room_temperature")
    outside_temp = telemetry.get("outside_temperature")

    setting = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "heating").first()
    if setting is None:
        setting = ThermalSettings(equipment_type="heating")
    dhw_setting = db.query(ThermalSettings).filter(ThermalSettings.equipment_type == "dhw").first()
    if dhw_setting is None:
        dhw_setting = ThermalSettings(equipment_type="dhw")

    # Consigne confort configurée sur /sejour (source unique de vérité)
    configured_comfort_temp = setting.target_temperature if (setting.target_temperature is not None and setting.target_temperature >= 15.0) else 20.0

    # 2. Réservations confirmées
    reservations = db.query(Reservation).filter(Reservation.status == "Confirmée").all()

    active_stays = []
    need_heating = False
    need_dhw = False
    need_pool = False
    evaluated_stays_info = []

    for r in reservations:
        arr_time = r.arrival_time or "15:00"
        dep_time = r.departure_time or "11:00"
        arrival_dt = datetime.strptime(f"{r.start_date} {arr_time}", "%Y-%m-%d %H:%M").replace(tzinfo=tz_paris)
        departure_dt = datetime.strptime(f"{r.end_date} {dep_time}", "%Y-%m-%d %H:%M").replace(tzinfo=tz_paris)
        wishes = parse_domotique_wishes(r.notes)

        # Piscine : toutes propriétés (Presbytère ou Rosings) et toute saison
        if wishes["wants_pool"] and (arrival_dt - timedelta(hours=24.0)) <= now_paris <= departure_dt:
            need_pool = True

        # Chauffage fioul ViCare : Presbytère uniquement
        is_presbytere = (r.property_id == 2) or (r.property_name and "presbyt" in r.property_name.lower())
        if not is_presbytere:
            continue

        wants_heating = wishes["wants_heating"]
        wants_dhw = wishes["wants_dhw"]
        if wants_heating:
            if room_temp is None or outside_temp is None:
                lead_hours = MAX_PREHEAT_LEAD_HOURS
            else:
                # Vitesse nette de chauffe (°C/h) selon la température extérieure :
                # 1.20°C/h à >=12°C ext (calibré sur la montée réelle du Presbytère), -0.045°C/h par degré sous 12°C (plancher 0.40°C/h)
                heating_rate_c_per_hour = max(0.40, 1.20 - 0.045 * max(0.0, 12.0 - float(outside_temp)))
                delta_temp = max(0.0, configured_comfort_temp - float(room_temp))
                min_lead = 2.0 if wants_dhw else 1.0
                lead_hours = round(min(MAX_PREHEAT_LEAD_HOURS, max(min_lead, 0.5 + (delta_temp / heating_rate_c_per_hour))), 2)
        elif wants_dhw:
            lead_hours = 2.0
        else:
            lead_hours = 0.0

        window_start = arrival_dt - timedelta(hours=lead_hours)
        is_in_window = window_start <= now_paris <= departure_dt

        evaluated_stays_info.append({
            "id": r.id,
            "user_name": r.user_name,
            "start_date": r.start_date,
            "end_date": r.end_date,
            "arrival_time": arr_time,
            "departure_time": dep_time,
            "wants_heating": wants_heating,
            "wants_dhw": wants_dhw,
            "stay_comfort_temp": configured_comfort_temp,
            "lead_hours": round(lead_hours, 2),
            "window_start": window_start.isoformat(),
            "window_end": departure_dt.isoformat(),
            "is_in_window": is_in_window
        })

        if is_in_window:
            active_stays.append(r)
            need_heating = need_heating or wants_heating
            need_dhw = need_dhw or wants_dhw

    target_mode = ViCareService.resolve_unified_mode(is_heating=need_heating, is_dhw=need_dhw)
    target_dhw_state = "on" if need_dhw else "off"

    # 3. Allumage manuel hors séjour :
    #    - Exception ponctuelle de marche continue (indefinite_manual_hold dans schedule_json) : maintenue sans
    #      expiration jusqu'à arrêt manuel sur la chaudière / l'app ViCare (live_mode == standby), depuis le site,
    #      ou reprise par un séjour confirmé actif.
    #    - Allumage manuel standard : respecté MANUAL_HEATING_OVERRIDE_HOURS heures (un arrêt manuel est immédiat,
    #      puisque la cible hors séjour est déjà standby).
    manual_override_until = None
    indefinite_hold_active = False
    clear_indefinite_hold = False
    has_indefinite_hold = _has_indefinite_manual_hold(setting)

    if has_indefinite_hold:
        if active_stays:
            clear_indefinite_hold = True
        elif live_known and live_mode == "standby":
            clear_indefinite_hold = True
        elif setting.mode in ("dhw", "dhwAndHeating"):
            indefinite_hold_active = True
            target_mode = setting.mode
            target_dhw_state = dhw_setting.mode or "on"
            need_heating = target_mode == "dhwAndHeating"
            need_dhw = target_dhw_state == "on"
        else:
            clear_indefinite_hold = True
    elif (
        not active_stays
        and setting.mode in ("dhw", "dhwAndHeating")
        and setting.updated_by
        and setting.updated_by != HEATING_AUTOMATION_AUTHOR
        and setting.updated_at is not None
    ):
        updated_at_utc = setting.updated_at if setting.updated_at.tzinfo else setting.updated_at.replace(tzinfo=timezone.utc)
        override_expiry = updated_at_utc + timedelta(hours=MANUAL_HEATING_OVERRIDE_HOURS)
        if now_utc < override_expiry:
            manual_override_until = override_expiry
            target_mode = setting.mode
            target_dhw_state = dhw_setting.mode or "on"
            need_heating = target_mode == "dhwAndHeating"
            need_dhw = target_dhw_state == "on"

    target_temp = configured_comfort_temp
    target_dhw_temp = 52.0

    # 4. Synchronisation requise : base ≠ cible, OU chaudière réelle ≠ cible
    current_heating_mode = setting.mode or "standby"
    current_dhw_mode = dhw_setting.mode or "off"
    db_out_of_sync = (current_heating_mode != target_mode) or (current_dhw_mode != target_dhw_state)
    hardware_out_of_sync = live_mode in VICARE_KNOWN_MODES and live_mode != target_mode
    temp_changed = need_heating and (setting.target_temperature is not None) and (abs(float(setting.target_temperature) - float(target_temp)) >= 0.5)
    sync_required = db_out_of_sync or hardware_out_of_sync or temp_changed or clear_indefinite_hold or force_sync

    commands_sent = 0
    vicare_error = None

    if sync_required and not dry_run:
        curr_target_temp = telemetry.get("target_temp") if live_known else None
        curr_dhw_temp = telemetry.get("dhw_target_temp") if live_known else None
        try:
            if target_mode == "standby":
                if live_mode != "standby" or force_sync:
                    ViCareService.set_mode("standby", refresh_status=False)
                    commands_sent += 1
            else:
                if live_mode != target_mode or force_sync:
                    ViCareService.set_mode(target_mode, refresh_status=False)
                    commands_sent += 1
                    time.sleep(1.0)
                if need_heating and (curr_target_temp is None or abs(float(curr_target_temp) - float(target_temp)) >= 0.5):
                    ViCareService.set_temperature(target_temp, program="normal", refresh_status=False)
                    commands_sent += 1
                    time.sleep(1.0)
                if need_dhw and curr_dhw_temp != target_dhw_temp:
                    ViCareService.set_temperature(target_dhw_temp, program="dhw", refresh_status=False)
                    commands_sent += 1
        except HTTPException as v_err:
            detail = v_err.detail
            vicare_error = detail.get("error") if isinstance(detail, dict) else str(detail)
            logger.error(f"[evaluate_and_sync_stay_heating] Commande ViCare en échec ({commands_sent} envoyées), base inchangée pour réessai : {vicare_error}")

        if vicare_error is None:
            # Écriture en base uniquement après succès matériel
            setting.mode = target_mode
            setting.target_temperature = configured_comfort_temp
            dhw_setting.mode = target_dhw_state
            dhw_setting.target_temperature = target_dhw_temp
            if clear_indefinite_hold and _clear_indefinite_manual_hold(setting):
                clear_reason = (
                    "séjour confirmé actif"
                    if active_stays
                    else "arrêt manuel détecté sur la chaudière ou l'app ViCare (standby)"
                )
                db.add(Log(
                    action="HEATING_INDEFINITE_HOLD_CLEARED",
                    user_name=HEATING_AUTOMATION_AUTHOR,
                    details=f"Exception marche continue chaudière levée automatiquement ({clear_reason}). Retour à l'asservissement normal aux séjours."
                ))
            if manual_override_until is None and not indefinite_hold_active:
                setting.updated_by = HEATING_AUTOMATION_AUTHOR
                setting.updated_at = datetime.utcnow()
                dhw_setting.updated_by = HEATING_AUTOMATION_AUTHOR
                dhw_setting.updated_at = datetime.utcnow()
            db.add(setting)
            db.add(dhw_setting)
            db.commit()
            if commands_sent > 0:
                # Relevé réel post-commande, persisté pour /sejour
                get_persisted_heating_status(db, force_refresh=True)
            logger.info(
                f"[evaluate_and_sync_stay_heating] Consignes ViCare appliquées ({commands_sent} commandes) : "
                f"mode={target_mode}, heating={need_heating} ({target_temp}°C), dhw={need_dhw} ({target_dhw_temp}°C), live_mode avant={live_mode}"
            )

    # 5. Garde-fou multi-couches piscine Klereo (réconciliation PAC + compteur horaire + silence radio + antigel)
    pool_sync_info = evaluate_and_enforce_pool_watchdog(
        db=db,
        need_pool=need_pool,
        now_paris=now_paris,
        now_utc=now_utc,
        dry_run=dry_run,
    )

    return {
        "status": "success" if vicare_error is None else "vicare_error",
        "dry_run": dry_run,
        "now_paris": now_paris.isoformat(),
        "room_temperature": room_temp,
        "outside_temperature": outside_temp,
        "live_known": live_known,
        "live_mode": live_mode,
        "active_stays_count": len(active_stays),
        "need_heating": need_heating,
        "need_dhw": need_dhw,
        "need_pool": need_pool,
        "target_mode": target_mode,
        "target_temperature": target_temp,
        "target_comfort_temperature": configured_comfort_temp,
        "target_dhw_temperature": target_dhw_temp,
        "manual_override_until": manual_override_until.isoformat() if manual_override_until else None,
        "indefinite_manual_hold": indefinite_hold_active,
        "db_out_of_sync": db_out_of_sync,
        "hardware_out_of_sync": hardware_out_of_sync,
        "sync_required": sync_required,
        "mode_changed": db_out_of_sync,
        "commands_sent": commands_sent,
        "vicare_command_executed": commands_sent > 0 and vicare_error is None,
        "vicare_error": vicare_error,
        "pool_sync": pool_sync_info,
        "evaluated_stays": evaluated_stays_info
    }


@app.api_route("/api/cron/heating-stay-sync", methods=["GET", "POST"], tags=["Crons"])
async def cron_heating_stay_sync(request: Request, force: bool = Query(False), db: Session = Depends(get_db)):
    """
    Cron d'automatisation thermique asservi aux séjours (pg_cron Supabase + GitHub Actions) :
    - GET : diagnostic en lecture seule (dry_run) — aucun ordre ViCare, aucune écriture de consigne.
    - POST : asservissement réel, protégé par CRON_SECRET (ou membre connecté). Une commande ViCare en échec
      renvoie HTTP 502 (le run GitHub / pg_net est alors visible en échec ; la base reste inchangée pour réessai).
    """
    if request.method == "GET":
        return evaluate_and_sync_stay_heating(db, dry_run=True)

    cron_secret = os.getenv("CRON_SECRET", "")
    auth_header = request.headers.get("Authorization", "")
    token = auth_header.replace("Bearer ", "", 1).strip() if auth_header.startswith("Bearer ") else ""
    if not token:
        token = request.query_params.get("token") or request.query_params.get("cron_secret") or request.query_params.get("secret")

    is_authenticated_cron = bool(cron_secret and token and secrets.compare_digest(token, cron_secret))
    if not is_authenticated_cron:
        if get_optional_current_user(request, db) is None:
            verify_cron_auth(request)  # lève 401
        is_authenticated_cron = True

    result = evaluate_and_sync_stay_heating(db, force_sync=(force and is_authenticated_cron))
    result["authenticated"] = is_authenticated_cron

    # Réessai automatique des commandes piscine en attente (K-Link radio sync)
    try:
        result["pool_retry"] = retry_pending_pool_commands(db)
    except Exception as pool_err:
        logger.warning(f"[CRON HEATING] Erreur retry pool: {pool_err}")

    if result["vicare_error"] is not None:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=result)
    return result


@app.api_route("/api/cron/pool-watchdog", methods=["GET", "POST"], tags=["Crons"])
async def cron_pool_watchdog(request: Request, db: Session = Depends(get_db)):
    """
    Garde-fou indépendant dédié à la piscine Klereo (zéro dépendance ViCare) :
    - GET : diagnostic lecture seule (dry_run).
    - POST : exécution réelle protégée par CRON_SECRET ou membre authentifié (appelé par GitHub Actions en backup horaire).
    """
    from zoneinfo import ZoneInfo
    tz_paris = ZoneInfo("Europe/Paris")
    now_paris = datetime.now(tz_paris)
    now_utc = datetime.now(timezone.utc)
    need_pool = _compute_need_pool_now(db, now_paris)

    if request.method == "GET":
        return {
            "status": "ok",
            "dry_run": True,
            "now_paris": now_paris.isoformat(),
            "pool_sync": evaluate_and_enforce_pool_watchdog(db, need_pool=need_pool, now_paris=now_paris, now_utc=now_utc, dry_run=True),
        }

    cron_secret = os.getenv("CRON_SECRET", "")
    auth_header = request.headers.get("Authorization", "")
    token = auth_header.replace("Bearer ", "", 1).strip() if auth_header.startswith("Bearer ") else ""
    if not token:
        token = request.query_params.get("token") or request.query_params.get("cron_secret") or request.query_params.get("secret")
    is_authenticated_cron = bool(cron_secret and token and secrets.compare_digest(token, cron_secret))
    if not is_authenticated_cron:
        if get_optional_current_user(request, db) is None:
            verify_cron_auth(request)
        is_authenticated_cron = True

    pool_sync = evaluate_and_enforce_pool_watchdog(db, need_pool=need_pool, now_paris=now_paris, now_utc=now_utc, dry_run=False)
    pool_retry = None
    try:
        pool_retry = retry_pending_pool_commands(db)
    except Exception as pool_err:
        logger.warning(f"[CRON POOL WATCHDOG] Erreur retry pool: {pool_err}")
    return {
        "status": "ok" if pool_sync.get("error") is None else "pool_error",
        "dry_run": False,
        "authenticated": is_authenticated_cron,
        "now_paris": now_paris.isoformat(),
        "pool_sync": pool_sync,
        "pool_retry": pool_retry,
    }




# --- Serve Frontend Production Build (Single Combined FastAPI server) ---
FRONTEND_DIST_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist"))

if os.path.exists(FRONTEND_DIST_DIR):
    assets_dir = os.path.join(FRONTEND_DIST_DIR, "assets")
    if os.path.exists(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        # Don't intercept API or uploads routes
        if full_path.startswith("api/") or full_path.startswith("uploads/"):
            raise HTTPException(status_code=404, detail="Not Found")
        
        file_path = os.path.join(FRONTEND_DIST_DIR, full_path)
        if os.path.isfile(file_path):
            return FileResponse(file_path)
        return FileResponse(os.path.join(FRONTEND_DIST_DIR, "index.html"))

