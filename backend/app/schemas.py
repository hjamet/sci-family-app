import json
from datetime import datetime
from enum import Enum
from typing import List, Optional, Dict, Any, Union
from pydantic import BaseModel, field_validator, Field

class VoteEnum(str, Enum):
    OUI = "OUI"
    NON = "NON"
    ABSTENTION = "ABSTENTION"
    REPORT_PROCHAINE_AG = "REPORT_PROCHAINE_AG"
    POUR = "POUR"
    CONTRE = "CONTRE"

class ClassificationEnum(str, Enum):
    SIGNALEMENT = "SIGNALEMENT"
    INITIATIVE = "INITIATIVE"

class TaskWeightEnum(str, Enum):
    MINEUR = "MINEUR"
    MOYEN = "MOYEN"
    MAJEUR = "MAJEUR"
    CRITIQUE = "CRITIQUE"

# Auth Schemas
class LoginRequest(BaseModel):
    prenom: Optional[str] = None
    email: Optional[str] = None
    name: Optional[str] = None
    username: Optional[str] = None
    identifier: Optional[str] = None
    password: str

class ForgotPasswordRequest(BaseModel):
    prenom: Optional[str] = None
    member_id: Optional[int] = None

class MemberBase(BaseModel):
    prenom: str
    name: str
    email: Optional[str] = None
    role: str = "Membre Associé"
    is_coordinator: bool = False
    avatar_color: str = "cyan"
    notif_task_assigned: bool = True
    notif_vote_needed: bool = True
    notif_vote_closed: bool = True
    notif_stay_booked: bool = True
    notif_thermal_changes: bool = False
    notify_mentions: bool = True
    notif_chat_mentions: Optional[bool] = None
    notif_task_chat_activity: bool = False
    notif_vote_chat_activity: bool = False
    notify_task_creation: bool = False
    notify_vote_creation: bool = False
    notify_vote_arbitration: bool = False
    notify_mention_all: bool = True
    notif_new_invoices: bool = True
    notif_calls_for_funds: Optional[bool] = None
    notif_invoice_approval_request: bool = False
    monthly_contribution: float = 50.0
    iban: Optional[str] = None
    include_in_leaderboard: Optional[bool] = True

class MemberCreate(MemberBase):
    password: str = "pass123"

class MemberUpdate(BaseModel):
    prenom: Optional[str] = None
    name: Optional[str] = None
    email: Optional[str] = None
    role: Optional[str] = None
    is_coordinator: Optional[bool] = None
    avatar_color: Optional[str] = None
    password: Optional[str] = None
    notif_task_assigned: Optional[bool] = None
    notif_vote_needed: Optional[bool] = None
    notif_vote_closed: Optional[bool] = None
    notif_stay_booked: Optional[bool] = None
    notif_thermal_changes: Optional[bool] = None
    notify_mentions: Optional[bool] = None
    notif_chat_mentions: Optional[bool] = None
    notif_task_chat_activity: Optional[bool] = None
    notif_vote_chat_activity: Optional[bool] = None
    notify_task_creation: Optional[bool] = None
    notify_vote_creation: Optional[bool] = None
    notify_vote_arbitration: Optional[bool] = None
    notify_mention_all: Optional[bool] = None
    notif_new_invoices: Optional[bool] = None
    notif_calls_for_funds: Optional[bool] = None
    notif_invoice_approval_request: Optional[bool] = None
    monthly_contribution: Optional[float] = None
    iban: Optional[str] = None
    include_in_leaderboard: Optional[bool] = None

class MemberResponse(MemberBase):
    id: int
    created_at: Optional[datetime] = None
    class Config:
        from_attributes = True

UserBase = MemberBase
UserCreate = MemberCreate
UserResponse = MemberResponse

class MemberSettingsResponse(BaseModel):
    id: int
    prenom: str
    name: str
    email: Optional[str] = None
    notif_task_assigned: bool = True
    notif_task_completed: bool = True
    notif_vote_needed: bool = True
    notif_vote_required: bool = True
    notif_vote_closed: bool = True
    notif_stay_booked: bool = True
    notif_stay_reminder: bool = True
    notif_heating_start: bool = True
    notif_heating_stop: bool = True
    notif_thermal_changes: bool = False
    notify_mentions: bool = True
    notif_chat_mentions: bool = True
    notif_task_chat_activity: bool = False
    notif_vote_chat_activity: bool = False
    notify_task_creation: bool = False
    notify_vote_creation: bool = False
    notify_vote_arbitration: bool = False
    notify_mention_all: bool = True
    notif_new_invoices: bool = True
    notif_calls_for_funds: Optional[bool] = None
    notif_invoice_approval_request: bool = False
    monthly_contribution: Optional[float] = 50.0
    iban: Optional[str] = None
    is_coordinator: Optional[bool] = False
    include_in_leaderboard: Optional[bool] = True

    class Config:
        from_attributes = True

class MemberSettingsUpdate(BaseModel):
    email: Optional[str] = None
    notif_task_assigned: Optional[bool] = None
    notif_task_completed: Optional[bool] = None
    notif_vote_needed: Optional[bool] = None
    notif_vote_required: Optional[bool] = None
    notif_vote_closed: Optional[bool] = None
    notif_stay_booked: Optional[bool] = None
    notif_stay_reminder: Optional[bool] = None
    notif_heating_start: Optional[bool] = None
    notif_heating_stop: Optional[bool] = None
    notif_thermal_changes: Optional[bool] = None
    notify_mentions: Optional[bool] = None
    notif_chat_mentions: Optional[bool] = None
    notif_task_chat_activity: Optional[bool] = None
    notif_vote_chat_activity: Optional[bool] = None
    notify_task_creation: Optional[bool] = None
    notify_vote_creation: Optional[bool] = None
    notify_vote_arbitration: Optional[bool] = None
    notify_mention_all: Optional[bool] = None
    notif_new_invoices: Optional[bool] = None
    notif_calls_for_funds: Optional[bool] = None
    notif_invoice_approval_request: Optional[bool] = None
    monthly_contribution: Optional[float] = None
    iban: Optional[str] = None
    include_in_leaderboard: Optional[bool] = None

class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse
    id: Optional[int] = None
    prenom: Optional[str] = None
    name: Optional[str] = None
    email: Optional[str] = None
    role: Optional[str] = None
    is_coordinator: Optional[bool] = False
    avatar_color: Optional[str] = None
    notif_task_assigned: Optional[bool] = None
    notif_vote_needed: Optional[bool] = None
    notif_vote_closed: Optional[bool] = None
    notif_stay_booked: Optional[bool] = None
    notif_thermal_changes: Optional[bool] = None
    notify_mentions: Optional[bool] = None
    notif_chat_mentions: Optional[bool] = None
    notif_task_chat_activity: Optional[bool] = None
    notif_vote_chat_activity: Optional[bool] = None
    notify_task_creation: Optional[bool] = None

# Property Schemas
class PropertyBase(BaseModel):
    name: str
    address: str
    description: Optional[str] = None
    photo_url: Optional[str] = None
    total_chambers: Optional[int] = 5

class PropertyCreate(PropertyBase):
    pass

class PropertyResponse(PropertyBase):
    id: int
    total_chambers: int = 5
    class Config:
        from_attributes = True

# Comment Schemas
class CommentCreate(BaseModel):
    author_name: str
    content: str

class CommentResponse(BaseModel):
    id: int
    issue_id: int
    author_name: str
    content: str
    created_at: datetime
    class Config:
        from_attributes = True

class IssueCommentCreate(BaseModel):
    author_id: Optional[int] = None
    author_name: str
    comment_text: str
    is_vote_comment: Optional[bool] = False

class IssueCommentResponse(BaseModel):
    id: int
    issue_id: int
    author_id: Optional[int] = None
    author_name: str
    comment_text: str
    is_vote_comment: Optional[bool] = False
    created_at: datetime
    class Config:
        from_attributes = True
# Admin Document Schemas
class AdminDocumentCreate(BaseModel):
    title: str
    category: str = "Documents de Fin de Tâche / Réparation"
    tags: Optional[Union[List[str], str]] = None
    file_url: str
    file_name: Optional[str] = None
    file_type: Optional[str] = None
    file_size: Optional[int] = None
    file_hash: Optional[str] = None
    drive_file_id: Optional[str] = None
    source_type: Optional[str] = "TASK"
    source_id: Optional[int] = None
    uploaded_by: Optional[str] = None
    notes: Optional[str] = None

class AdminDocumentUpdate(BaseModel):
    title: Optional[str] = None
    name: Optional[str] = None
    category: Optional[str] = None
    tags: Optional[Union[List[str], str]] = None
    notes: Optional[str] = None

class AdminDocumentResponse(BaseModel):
    id: int
    title: str
    category: str
    tags: Optional[Union[List[str], str]] = None
    file_url: str
    file_name: Optional[str] = None
    file_type: Optional[str] = None
    file_size: Optional[int] = None
    file_hash: Optional[str] = None
    reused: Optional[bool] = False
    drive_file_id: Optional[str] = None
    source_type: Optional[str] = None
    source_id: Optional[int] = None
    uploaded_by: Optional[str] = None
    notes: Optional[str] = None
    created_at: datetime
    name: Optional[str] = None
    mime_type: Optional[str] = None
    size: Optional[int] = None

    class Config:
        from_attributes = True

class DocumentAttachRequest(BaseModel):
    document_ids: List[int]

# Document Category Schemas
class DocumentCategoryBase(BaseModel):
    name: str
    emoji: Optional[str] = "📁"
    color: Optional[str] = "slate"

class DocumentCategoryCreate(DocumentCategoryBase):
    pass

class DocumentCategoryUpdate(BaseModel):
    name: Optional[str] = None
    emoji: Optional[str] = None
    color: Optional[str] = None

class DocumentCategoryResponse(DocumentCategoryBase):
    id: int
    created_at: Optional[datetime] = None
    class Config:
        from_attributes = True

# Project Comment Schemas
class ProjectCommentCreate(BaseModel):
    author_name: str
    content: str

class ProjectCommentResponse(BaseModel):
    id: int
    project_id: int
    author_name: str
    content: str
    created_at: datetime
    class Config:
        from_attributes = True

# Issue Schemas
class IssueCreate(BaseModel):
    property_id: int
    title: str
    description: str
    category: Optional[str] = "🐛 Corrections / Réparations"
    priority: str = "Moyenne"
    classification: Optional[str] = "SIGNALEMENT"  # SIGNALEMENT vs INITIATIVE
    charge: Optional[int] = 1
    add_to_ag_agenda: Optional[bool] = False
    linked_documents: Optional[str] = None
    supplier_info: Optional[str] = None
    created_by: str
    photo_url: Optional[str] = None
    photo_urls: Optional[List[str]] = []

class IssueUpdate(BaseModel):
    status: Optional[str] = None
    priority: Optional[str] = None
    assigned_to: Optional[str] = None
    category: Optional[str] = None
    classification: Optional[str] = None  # SIGNALEMENT vs INITIATIVE
    charge: Optional[int] = None
    add_to_ag_agenda: Optional[bool] = None
    linked_documents: Optional[str] = None
    supplier_info: Optional[str] = None
    estimated_cost: Optional[float] = None
    completion_notes: Optional[str] = None
    completion_docs: Optional[List[str]] = None

class IssueResponse(BaseModel):
    id: int
    property_id: int
    title: str
    description: str
    category: str
    priority: str
    status: str
    classification: Optional[str] = "SIGNALEMENT"
    charge: Optional[int] = 1
    add_to_ag_agenda: Optional[bool] = False
    linked_documents: Optional[str] = None
    supplier_info: Optional[str] = None
    created_by: str
    assigned_to: Optional[str] = None
    estimated_cost: Optional[float] = 0.0
    photo_url: Optional[str] = None
    photo_urls: Optional[List[str]] = []
    completion_notes: Optional[str] = None
    completion_docs: Optional[List[str]] = []
    created_at: datetime
    updated_at: datetime
    property: Optional[PropertyResponse] = None
    comments: List[CommentResponse] = []
    issue_comments: List[IssueCommentResponse] = []

    @field_validator("completion_docs", mode="before")
    @classmethod
    def parse_completion_docs(cls, v):
        if isinstance(v, str):
            try:
                return json.loads(v)
            except Exception:
                return [s.strip() for s in v.split(",") if s.strip()]
        return v

    class Config:
        from_attributes = True

# Reservation Schemas
class ReservationBase(BaseModel):
    property_id: Optional[int] = 1
    property_name: Optional[str] = None
    properties: Optional[List[str]] = None
    user_name: str
    year: int
    week_number: int
    start_date: str
    end_date: str
    arrival_time: Optional[str] = "15:00"
    departure_time: Optional[str] = "11:00"
    guest_count: Optional[int] = 1
    chambers_used: Optional[int] = None
    selected_rooms: Optional[List[str]] = None
    rooms_count: Optional[int] = None
    accepts_extra_family: Optional[bool] = True
    cohabitation_type: Optional[str] = "total"
    notes: Optional[str] = None

class ReservationCreate(ReservationBase):
    pass

class ReservationUpdate(BaseModel):
    status: Optional[str] = None  # Demande en attente, Confirmée, Refusée
    property_id: Optional[int] = None
    property_name: Optional[str] = None
    user_name: Optional[str] = None
    year: Optional[int] = None
    week_number: Optional[int] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    arrival_time: Optional[str] = None
    departure_time: Optional[str] = None
    guest_count: Optional[int] = None
    chambers_used: Optional[int] = None
    selected_rooms: Optional[List[str]] = None
    rooms_count: Optional[int] = None
    accepts_extra_family: Optional[bool] = None
    cohabitation_type: Optional[str] = None
    notes: Optional[str] = None

class ReservationResponse(BaseModel):
    id: int
    property_id: Optional[int] = 1
    property_name: Optional[str] = None
    user_name: str
    year: int
    week_number: int
    start_date: str
    end_date: str
    arrival_time: Optional[str] = "15:00"
    departure_time: Optional[str] = "11:00"
    status: str
    guest_count: Optional[int] = 1
    chambers_used: Optional[int] = 0
    selected_rooms: Optional[List[str]] = None
    rooms_count: Optional[int] = 0
    accepts_extra_family: Optional[bool] = True
    cohabitation_type: Optional[str] = "total"
    notes: Optional[str] = None
    created_at: datetime
    property: Optional[PropertyResponse] = None
    _email_dispatched: Optional[Dict[str, Any]] = None
    email_dispatched: Optional[Dict[str, Any]] = None

    @field_validator("selected_rooms", mode="before")
    @classmethod
    def parse_selected_rooms(cls, v):
        if isinstance(v, str):
            try:
                return json.loads(v)
            except Exception:
                return [s.strip() for s in v.split(",") if s.strip()]
        return v

    class Config:
        from_attributes = True

# Project Schemas
class ProjectCreate(BaseModel):
    property_id: int
    title: str
    description: str
    estimated_cost: Optional[float] = 0.0
    category: Optional[str] = "Non classé"
    priority: Optional[str] = "MOYENNE"
    classification: Optional[str] = "SIGNALEMENT"  # SIGNALEMENT vs INITIATIVE
    task_weight: Optional[str] = "MOYEN"  # MINEUR, MOYEN, MAJEUR, CRITIQUE
    charge: Optional[int] = 1
    add_to_ag_agenda: Optional[bool] = False
    linked_documents: Optional[str] = None
    document_urls: Optional[List[Union[str, Dict[str, Any]]]] = []
    supplier_info: Optional[str] = None
    submitted_by: str
    responsible: Optional[str] = None
    photo_url: Optional[str] = None
    photo_urls: Optional[List[str]] = []
    decision_mode: Optional[str] = None
    status: Optional[str] = None
    options: Optional[List[str]] = []
    allow_multiple_choices: Optional[bool] = False
    external_links: Optional[List[Any]] = []
    key_values: Optional[List[Any]] = []
    custom_fields: Optional[List[Any]] = []

class ProjectApprove(BaseModel):
    estimated_cost: Optional[float] = 0.0
    coordinator_notes: Optional[str] = None
    document_urls: Optional[List[Union[str, Dict[str, Any]]]] = []
    classification: Optional[ClassificationEnum] = ClassificationEnum.SIGNALEMENT
    task_weight: Optional[TaskWeightEnum] = TaskWeightEnum.MOYEN
    status: Optional[str] = "APPROUVE"
    decision_mode: Optional[str] = None
    responsible: Optional[str] = None

class ProjectReview(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None  # EN_VOTE, APPROUVE, REFUSE, EN_COURS, TERMINE, REPORT_AG, EN_ATTENTE_VALIDATION, ARCHIVEE
    decision_mode: Optional[str] = None  # VALIDER_DIRECTEMENT ou SOUMETTRE_AU_VOTE
    classification: Optional[str] = None  # SIGNALEMENT vs INITIATIVE
    task_weight: Optional[str] = None  # MINEUR, MOYEN, MAJEUR, CRITIQUE
    charge: Optional[int] = None
    add_to_ag_agenda: Optional[bool] = None  # Single-Veto AG Rule
    linked_documents: Optional[str] = None
    document_urls: Optional[List[Any]] = None
    document_ids: Optional[List[Any]] = None
    documents: Optional[List[Any]] = None
    external_links: Optional[List[Any]] = None
    key_values: Optional[List[Any]] = None
    custom_fields: Optional[List[Any]] = None
    supplier_info: Optional[str] = None
    coordinator_notes: Optional[str] = None
    estimated_cost: Optional[float] = None
    category: Optional[str] = None
    priority: Optional[str] = None
    responsible: Optional[str] = None
    completion_notes: Optional[str] = None
    completion_docs: Optional[List[str]] = None
    options: Optional[List[str]] = None
    allow_multiple_choices: Optional[bool] = None

class ProjectVoteCreate(BaseModel):
    user_name: str
    vote: Union[str, List[str]]  # OUI, NON, ABSTENTION, BLANC, REPORT_PROCHAINE_AG, POUR, CONTRE, custom option text, or list of options
    comment: Optional[str] = None

class ProjectVoteResponse(BaseModel):
    id: int
    project_id: int
    user_name: str
    vote: str
    comment: Optional[str] = None
    voted_at: datetime
    class Config:
        from_attributes = True

class ProjectResponse(BaseModel):
    id: int
    property_id: int
    title: str
    description: str
    estimated_cost: float
    category: str
    priority: str = "MOYENNE"
    classification: Optional[str] = "SIGNALEMENT"
    task_weight: Optional[str] = "MOYEN"
    charge: Optional[int] = 1
    linked_documents: Optional[str] = None
    document_urls: Optional[List[Union[str, Dict[str, Any]]]] = []
    supplier_info: Optional[str] = None
    submitted_by: str
    responsible: Optional[str] = None
    photo_url: Optional[str] = None
    photo_urls: Optional[List[str]] = []
    status: str
    decision_mode: Optional[str] = None
    add_to_ag_agenda: Optional[bool] = False
    coordinator_notes: Optional[str] = None
    completion_notes: Optional[str] = None
    completion_docs: Optional[List[str]] = []
    options: Optional[List[str]] = []
    allow_multiple_choices: Optional[bool] = False
    external_links: Optional[List[Dict[str, Any]]] = None
    key_values: Optional[List[Dict[str, Any]]] = None
    custom_fields: Optional[List[Dict[str, Any]]] = None
    created_at: datetime
    updated_at: datetime
    property: Optional[PropertyResponse] = None
    votes: List[ProjectVoteResponse] = []
    comments: List[ProjectCommentResponse] = []
    vote_summary: Optional[Dict] = None
    _email_dispatched: Optional[Dict[str, Any]] = None
    email_dispatched: Optional[Dict[str, Any]] = None

    @field_validator("document_urls", "completion_docs", "external_links", "key_values", "custom_fields", mode="before")
    @classmethod
    def parse_json_lists(cls, v):
        if isinstance(v, str):
            try:
                parsed = json.loads(v)
                return parsed if isinstance(parsed, list) else [parsed]
            except Exception:
                return [s.strip() for s in v.split(",") if s.strip()]
        return v

    class Config:
        from_attributes = True

# Member Availability Schemas (Crossed Calendar)
class AvailabilitySet(BaseModel):
    property_id: int
    year: int
    week_number: int
    user_name: str
    status: str  # PRESENT, OPTIONNEL, IMPOSSIBLE
    notes: Optional[str] = None

class WeekAvailabilityItem(BaseModel):
    week_number: int
    status: str
    notes: Optional[str] = None

class AvailabilityBatchCreate(BaseModel):
    property_id: int
    year: int
    user_name: str
    availabilities: List[WeekAvailabilityItem]

class AvailabilityResponse(BaseModel):
    id: int
    property_id: int
    year: int
    week_number: int
    user_name: str
    status: str
    notes: Optional[str] = None
    updated_at: datetime
    class Config:
        from_attributes = True

class SmartMatchItem(BaseModel):
    year: int
    week_number: int
    start_date: str
    end_date: str
    score: float
    total_present: int
    total_optionnel: int
    total_impossible: int
    present_members: List[str]
    optionnel_members: List[str]
    impossible_members: List[str]

# Vademecum Schemas
class VademecumItemCreate(BaseModel):
    property_id: int
    category: str
    title: str
    content: str
    code_to_copy: Optional[str] = None
    importance: Optional[str] = "INFO"

class VademecumItemUpdate(BaseModel):
    category: Optional[str] = None
    title: Optional[str] = None
    content: Optional[str] = None
    code_to_copy: Optional[str] = None
    importance: Optional[str] = None

class VademecumItemResponse(BaseModel):
    id: int
    property_id: int
    category: str
    title: str
    content: str
    code_to_copy: Optional[str] = None
    importance: str
    updated_at: datetime
    class Config:
        from_attributes = True

# Dashboard Stats Schema
class StatsResponse(BaseModel):
    urgent_issues_count: int
    pending_reservations_count: int
    total_open_issues: int
    in_progress_issues: int
    resolved_issues: int
    confirmed_reservations: int
    active_properties_count: int
    pending_projects_count: int
    active_votes_count: int

# Maintenance Task Schemas
class MaintenanceTaskCreate(BaseModel):
    property_id: int
    title: str
    category: str  # Arrivée, Pendant le séjour, Départ
    frequency: str = "Chaque séjour"
    description: Optional[str] = None

class MaintenanceTaskResponse(BaseModel):
    id: int
    property_id: int
    title: str
    category: str
    frequency: str
    description: Optional[str] = None
    created_at: datetime
    class Config:
        from_attributes = True

class TaskCompletionSubmit(BaseModel):
    completion_notes: Optional[str] = None
    completion_docs: Optional[List[str]] = []

class StayTaskAssignmentResponse(BaseModel):
    id: int
    reservation_id: int
    task_id: Optional[int] = None
    title: str
    category: str
    frequency: Optional[str] = None
    description: Optional[str] = None
    completed: int
    completed_at: Optional[datetime] = None
    notes: Optional[str] = None
    status: Optional[str] = "A_FAIRE"
    completion_notes: Optional[str] = None
    completion_docs: Optional[List[str]] = []

    @field_validator("completion_docs", mode="before")
    @classmethod
    def parse_completion_docs(cls, v):
        if isinstance(v, str):
            try:
                return json.loads(v)
            except Exception:
                return [s.strip() for s in v.split(",") if s.strip()]
        return v

    class Config:
        from_attributes = True

# Workload & Proportional Charge Schemas (Henri's Proportional Usage Workload Model)
class UserWorkloadStats(BaseModel):
    user_name: str
    total_days: int
    occupation_score: float  # O_u = sum(days * chambers_used)
    target_charge_points: float  # C_u^target = (O_u / sum(O_v)) * total_charge_points
    charge_percentage: float  # (O_u / sum(O_v)) * 100
    performed_charge_points: Optional[float] = 0.0  # Points de charge réalisés ou assignés

class WorkloadSummaryResponse(BaseModel):
    total_charge_points: float
    total_occupation_score: float
    user_stats: List[UserWorkloadStats]

# ViCare / Heating Schemas
class HeatingStatusResponse(BaseModel):
    room_temperature: Optional[float] = None
    target_temperature: Optional[float] = None
    comfort_temperature: Optional[float] = 20.0
    reduced_temperature: Optional[float] = 6.0
    heating_comfort_temperature: Optional[float] = 20.0
    heating_reduced_temperature: Optional[float] = 6.0
    outside_temperature: Optional[float] = None
    supply_temperature: Optional[float] = None
    boiler_temperature: Optional[float] = None
    dhw_temperature: Optional[float] = None
    dhw_configured_temperature: Optional[float] = None
    dhw_target_temperature: Optional[float] = None
    dhw_comfort_temperature: Optional[float] = None
    is_heating_active: bool = False
    is_heating_burning: bool = False
    heating_status_state: str = "off"
    heating_status_label: Optional[str] = None
    heating_status_subtext: Optional[str] = None
    is_dhw_active: bool = False
    dhw_charging_active: bool = False
    is_dhw_heating: bool = False
    dhw_status_state: str = "off"
    dhw_status_label: Optional[str] = None
    dhw_status_subtext: Optional[str] = None
    frost_protection_active: bool = False  # Défaut prudent, valeur réelle depuis l'API
    eco_mode_active: bool = False
    burner_active: bool = False
    burner_starts: Optional[int] = None
    burner_hours: Optional[int] = None
    has_burner_error: bool = False
    burner_error_code: Optional[int] = None
    burner_error_details: Optional[str] = None
    burner_error_timestamp: Optional[str] = None
    mode: Optional[str] = None
    active_mode: Optional[str] = None
    active_program: Optional[str] = None
    fuel_level_percent: Optional[float] = None
    fuel_liters_remaining: Optional[float] = None
    fuel_capacity_liters: Optional[float] = None
    fuel_height_cm: Optional[float] = None
    fuel_tank_height_cm: Optional[float] = None
    fuel_liters_per_start: Optional[float] = None
    fuel_liters_per_hour: Optional[float] = None
    fuel_nozzle_spec: Optional[str] = None
    fuel_calibration_info: Optional[str] = None
    fuel_supplier: Optional[str] = None
    test_mode_read_only: Optional[bool] = None
    message: Optional[str] = None
    # Fraîcheur du relevé : True = passerelle injoignable, dernier relevé réel servi depuis la base
    is_cached_last_known: bool = False
    last_seen_at: Optional[str] = None
    next_sync_at: Optional[str] = None
    live_error: Optional[str] = None
    class Config:
        from_attributes = True

class HeatingModeRequest(BaseModel):
    mode: str
    program: Optional[str] = None
    author_name: Optional[str] = None

class HeatingTemperatureRequest(BaseModel):
    target_temperature: float
    program: Optional[str] = "comfort"
    author_name: Optional[str] = None

class DhwModeRequest(BaseModel):
    is_active: bool

class DhwTemperatureRequest(BaseModel):
    temperature: Optional[float] = None
    target_temperature: Optional[float] = None

    def get_temperature(self) -> float:
        if self.temperature is not None:
            return float(self.temperature)
        if self.target_temperature is not None:
            return float(self.target_temperature)
        raise ValueError("Le paramètre 'temperature' ou 'target_temperature' est requis.")


# --- Piscine Schemas ---
class PoolPumpModeRequest(BaseModel):
    mode: Optional[str] = None  # "auto" | "on" | "off"
    active: Optional[bool] = None
    is_active: Optional[bool] = None
    author_name: Optional[str] = None

class PoolHeatingModeRequest(BaseModel):
    mode: Optional[str] = None  # "auto" | "on" | "off"
    active: Optional[bool] = None
    is_active: Optional[bool] = None
    target_temperature: Optional[float] = None
    author_name: Optional[str] = None

class PiscineStatusResponse(BaseModel):
    water_temperature: Optional[float] = None
    water_temp_direct: Optional[float] = None
    water_temp_filtered_age_s: Optional[int] = None
    water_temp_direct_age_s: Optional[int] = None
    water_temp_frozen_between_cycles: bool = False
    air_temperature: Optional[float] = None
    ph_value: Optional[float] = None
    redox_value: Optional[float] = None
    filter_pressure: Optional[float] = None
    frost_protection_target: Optional[float] = 0.5
    target_temperature: Optional[float] = None
    antifreeze_threshold: float = 0.5  # SeuilHorsGel réel Klereo
    frost_protection_threshold: float = 0.5  # SeuilHorsGel réel Klereo
    pool_comfort_target: Optional[float] = None
    pool_frost_target: float = 0.5
    is_pump_active: bool = False
    is_heating_active: bool = False
    pac_active: bool = False
    pac_mode_code: Optional[int] = None
    pac_mode_label: Optional[str] = None
    heating_today_hours: Optional[float] = None
    heating_today_seconds: Optional[int] = None
    heating_total_hours: Optional[float] = None
    heating_total_seconds: Optional[int] = None
    pump_mode_code: Optional[int] = None
    pump_relay_active: bool = False
    pump_mode: Optional[str] = "auto"
    heating_mode: Optional[str] = "off"
    pac_state: Optional[str] = None
    pac_status_label: Optional[str] = "Hors-gel actif (seuil sécurité 0.5°C)"
    pac_status_subtext: Optional[str] = "Chauffage coupé • Surveillance antigel active (circulation de sauvegarde sous 0.5°C)"
    pac_power: Optional[str] = "20 kW"
    cover_state: Optional[str] = "Verrouillée & tendue"
    filtration_state: Optional[str] = None
    filtration_cycle: Optional[str] = None
    hivernage_status: Optional[str] = None
    sensor_location: Optional[str] = "Sonde Kompact skimmer"
    winter_warning: Optional[str] = "Chauffage du bassin déconseillé & formellement proscrit en octobre-mars. Surcoût électrique estimé à plus de 450 €/semaine ! Le bassin est placé en protocole DECLERCQ PISCINES."
    frederic_jamet_agreement: Optional[str] = "Prise en charge contrat DECLERCQ à 100% jusqu’au 31/12/2026."
    agreement_status: Optional[str] = "Actif (100% pris en charge par Frédéric Jamet)"
    contract_provider: Optional[str] = "DECLERCQ PISCINES"
    wifi_box_ok: Optional[bool] = True
    radio_link_ok: bool = True
    klereo_alert_code: Optional[str] = None
    radio_status: Optional[str] = "Liaison radio K-Link active"
    radio_alert: Optional[str] = None
    radio_error: bool = False
    last_sync_label: Optional[str] = None
    infos_time_s: Optional[int] = None
    water_temp_age_s: Optional[int] = None
    air_temp_age_s: Optional[int] = None
    pac_state_age_s: Optional[int] = None
    pump_state_age_s: Optional[int] = None
    rf_sent: Optional[int] = None
    rf_err: Optional[int] = None
    telemetry_stale: bool = False
    pending_sync: Optional[Dict[str, Any]] = None
    queued_for_retry: bool = False
    test_mode_read_only: bool = False
    message: Optional[str] = "Télémétrie Klereo Connect en direct."
    pool_nickname: Optional[str] = "Ma piscine"
    system_id: Optional[int] = None
    last_update: Optional[str] = None
    alerts: List[str] = Field(default_factory=list)
    class Config:
        from_attributes = True


# --- Stay Balance Schemas ---
class StayBalanceMember(BaseModel):
    prenom: str
    name: Optional[str] = None
    role: Optional[str] = None
    avatar_color: Optional[str] = "cyan"
    days: int = 0
    stays_count: int = 0
    percentage: int = 0

class StayBalanceResponse(BaseModel):
    year: int
    total_days: int
    max_days: int
    members: List[StayBalanceMember]


# --- Unified Task Schemas (Stitch Screens) ---

class TaskBase(BaseModel):
    title: str
    description: str
    subject: Optional[str] = "SCI"
    category: Optional[str] = None
    priority: Optional[str] = "Normale"
    urgency: Optional[str] = None
    urgency_score: Optional[int] = 5
    status: Optional[str] = "EN_COURS"
    needs_review: Optional[bool] = False
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    onsite_presence: Optional[bool] = True
    assigned_reservation_id: Optional[int] = None
    taken_over_from_id: Optional[int] = None
    is_in_onsite_pool: Optional[bool] = False
    is_recurring: Optional[bool] = False
    recurrence_interval: Optional[int] = 1
    recurrence_unit: Optional[str] = "semaines"
    auto_assign_by_workload: Optional[bool] = False
    last_completed_at: Optional[datetime] = None
    complexity: Optional[str] = "Moyenne"
    difficulty: Optional[str] = None
    difficulty_score: Optional[int] = None
    charge_points: Optional[int] = 5
    budget: Optional[float] = None
    budget_notes: Optional[str] = None
    assignee_id: Optional[int] = None
    assigned_members: Optional[List[str]] = []
    contributors: Optional[List[str]] = None
    labels: Optional[Union[List[str], str]] = []
    is_collective: Optional[bool] = False
    deadline: Optional[str] = None
    checklist: Optional[List[Dict]] = []
    documents: Optional[List[Dict]] = []
    document_ids: Optional[List[int]] = None
    attachments: Optional[List[Any]] = None
    external_links: Optional[List[Any]] = []
    key_values: Optional[List[Any]] = []
    custom_fields: Optional[List[Any]] = []
    completion_notes: Optional[str] = None
    completion_docs: Optional[List[str]] = []
    created_by: Optional[str] = "Henri"
    expense_id: Optional[int] = None


class TaskCreate(TaskBase):
    ref: Optional[str] = None


class TaskUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    subject: Optional[str] = None
    category: Optional[str] = None
    priority: Optional[str] = None
    urgency: Optional[str] = None
    urgency_score: Optional[int] = None
    status: Optional[str] = None
    needs_review: Optional[bool] = None
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    onsite_presence: Optional[bool] = None
    assigned_reservation_id: Optional[int] = None
    taken_over_from_id: Optional[int] = None
    is_recurring: Optional[bool] = None
    recurrence_interval: Optional[int] = None
    recurrence_unit: Optional[str] = None
    auto_assign_by_workload: Optional[bool] = None
    last_completed_at: Optional[datetime] = None
    complexity: Optional[str] = None
    difficulty: Optional[str] = None
    difficulty_score: Optional[int] = None
    charge_points: Optional[int] = None
    budget: Optional[float] = None
    budget_notes: Optional[str] = None
    assignee_id: Optional[int] = None
    assigned_members: Optional[List[str]] = None
    contributors: Optional[List[str]] = None
    labels: Optional[Union[List[str], str]] = None
    is_collective: Optional[bool] = None
    deadline: Optional[str] = None
    checklist: Optional[List[Dict]] = None
    documents: Optional[List[Dict]] = None
    document_ids: Optional[List[int]] = None
    attachments: Optional[List[Any]] = None
    external_links: Optional[List[Any]] = None
    key_values: Optional[List[Any]] = None
    custom_fields: Optional[List[Any]] = None
    completion_notes: Optional[str] = None
    completion_docs: Optional[List[str]] = None


class TaskCloseRequest(BaseModel):
    completion_notes: str
    completion_docs: Optional[List[str]] = []
    contributors: Optional[List[str]] = None


class TaskInvalidateRequest(BaseModel):
    explanation: Optional[str] = None
    message: Optional[str] = None


class TaskCommentBase(BaseModel):
    content: str
    author_name: Optional[str] = None
    author_role: Optional[str] = None
    author_id: Optional[int] = None


class TaskCommentCreate(TaskCommentBase):
    pass


ALLOWED_REACTION_EMOJIS = [
    '👍', '❤️', '🎉', '👏', '🔥', '🤔',
    '🚀', '💡', '😂', '🏠', '🌿', '🏊',
    '❄️', '✅', '⚠️', '☕', '🙏', '🤝',
    '🌸'
]


class TaskCommentReactRequest(BaseModel):
    emoji: str
    user_name: Optional[Any] = None

    @field_validator("user_name", mode="before")
    @classmethod
    def parse_user_name(cls, v):
        if isinstance(v, dict):
            return v.get("name") or v.get("prenom") or "Henri Jamet"
        return str(v) if v is not None else "Henri Jamet"


class TaskCommentResponse(BaseModel):
    id: int
    task_id: int
    author_id: Optional[int] = None
    author_name: str
    author_role: Optional[str] = None
    content: str
    reactions: Dict[str, int] = {}
    created_at: Optional[datetime] = None

    @field_validator("reactions", mode="before")
    @classmethod
    def parse_reactions(cls, v):
        if isinstance(v, str):
            try:
                v = json.loads(v)
            except Exception:
                return {}
        if isinstance(v, dict):
            res = {}
            for k, val in v.items():
                if isinstance(val, list):
                    res[k] = len(val)
                elif isinstance(val, int):
                    res[k] = val
                else:
                    try:
                        res[k] = int(val)
                    except Exception:
                        res[k] = 1
            return res
        return v or {}

    class Config:
        from_attributes = True


class TaskResponse(TaskBase):
    id: int
    ref: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    comments_count: Optional[int] = 0
    comments: Optional[List[TaskCommentResponse]] = []
    progress_percent: Optional[int] = 0
    completed_steps: Optional[int] = 0
    total_steps: Optional[int] = 0
    _email_dispatched: Optional[Dict[str, Any]] = None
    email_dispatched: Optional[Dict[str, Any]] = None

    @field_validator("assigned_members", "checklist", "documents", "completion_docs", "external_links", "key_values", "custom_fields", mode="before")
    @classmethod
    def parse_task_json_fields(cls, v):
        if isinstance(v, str):
            try:
                return json.loads(v)
            except Exception:
                return [s.strip() for s in v.split(",") if s.strip()]
        return v or []

    class Config:
        from_attributes = True


# --- Log & Audit Schemas ---

class LogCreate(BaseModel):
    action: str
    user_name: Optional[str] = None
    details: Optional[str] = None
    ip_address: Optional[str] = None


class LogResponse(BaseModel):
    id: int
    action: str
    user_name: Optional[str] = None
    details: Optional[str] = None
    ip_address: Optional[str] = None
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


# --- Open Banking DSP2 (Enable Banking) Schemas ---

class BankAuthStartRequest(BaseModel):
    aspsp_name: Optional[str] = "Swan"
    psu_type: Optional[str] = "business"
    redirect_url: Optional[str] = None


class BankAuthStartResponse(BaseModel):
    url: str
    session_id: str
    state: str
    aspsp_name: str
    valid_until: str


class BankAuthCallbackRequest(BaseModel):
    code: str
    session_id: Optional[str] = None


class BankTransactionResponse(BaseModel):
    id: int
    transaction_id: str
    account_id: int
    booking_date: str
    value_date: Optional[str] = None
    amount: float
    currency: str = "EUR"
    remittance_information: Optional[str] = None
    creditor_name: Optional[str] = None
    debtor_name: Optional[str] = None
    category: Optional[str] = None
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class BankAccountResponse(BaseModel):
    id: int
    account_id: str
    name: str
    iban: Optional[str] = None
    balance: float = 0.0
    balance_type: Optional[str] = "interimAvailable"
    currency: str = "EUR"
    last_synced_at: Optional[datetime] = None
    aspsp_name: Optional[str] = "Swan"
    transactions: List[BankTransactionResponse] = []

    class Config:
        from_attributes = True


class BankSyncResponse(BaseModel):
    success: bool
    accounts_synced: int
    transactions_synced: int
    timestamp: str


class BankStatusResponse(BaseModel):
    application_id: str
    aspsp_name: str
    aspsp_bic: str
    aspsp_country: str
    active_accounts_count: int
    total_balance: float
    currency: str = "EUR"
    last_synced_at: Optional[datetime] = None
    last_successful_sync: Optional[datetime] = None
    status: str = "ok"  # "ok" | "expired" | "error" | "interrupted"
    is_connected: bool = True
    needs_reauth: bool = False
    days_left: Optional[int] = None
    valid_until: Optional[str] = None
    message: Optional[str] = None
    reauth_url: Optional[str] = None
    raw_error: Optional[str] = None
    error_code: Optional[Any] = None
    error_details: Optional[Any] = None
    last_sync_attempt: Optional[str] = None



class ProfileUpdateRequest(BaseModel):
    email: Optional[str] = None
    name: Optional[str] = None
    iban: Optional[str] = None
    notif_task_assigned: Optional[bool] = None
    notif_task_completed: Optional[bool] = None
    notif_vote_needed: Optional[bool] = None
    notif_vote_required: Optional[bool] = None
    notif_vote_closed: Optional[bool] = None
    notif_stay_booked: Optional[bool] = None
    notif_stay_reminder: Optional[bool] = None
    notif_heating_start: Optional[bool] = None
    notif_heating_stop: Optional[bool] = None
    notif_thermal_changes: Optional[bool] = None
    notify_new_task: Optional[bool] = None
    notify_pending_vote: Optional[bool] = None
    notify_final_decision: Optional[bool] = None
    notify_new_stay: Optional[bool] = None
    notify_thermal_changes: Optional[bool] = None
    notify_mentions: Optional[bool] = None
    notif_chat_mentions: Optional[bool] = None
    notif_task_chat_activity: Optional[bool] = None
    notif_vote_chat_activity: Optional[bool] = None
    notify_task_creation: Optional[bool] = None
    notify_vote_creation: Optional[bool] = None
    notify_vote_arbitration: Optional[bool] = None
    notify_mention_all: Optional[bool] = None


class ChangePasswordRequest(BaseModel):
    old_password: Optional[str] = None
    current_password: Optional[str] = None
    new_password: str
    confirm_password: Optional[str] = None


class MemberSettingsResponse(BaseModel):
    id: Optional[int] = None
    member_id: Optional[int] = None
    prenom: Optional[str] = None
    name: Optional[str] = None
    email: Optional[str] = None
    notif_task_assigned: bool = True
    notif_task_completed: bool = True
    notif_vote_needed: bool = True
    notif_vote_required: bool = True
    notif_vote_closed: bool = True
    notif_stay_booked: bool = True
    notif_stay_reminder: bool = True
    notif_heating_start: bool = True
    notif_heating_stop: bool = True
    notif_thermal_changes: bool = False
    notify_mentions: bool = True
    notif_chat_mentions: bool = True
    notif_task_chat_activity: bool = False
    notif_vote_chat_activity: bool = False
    notify_task_creation: bool = False
    notify_vote_creation: bool = False
    notify_vote_arbitration: bool = False
    notify_mention_all: bool = True
    notif_new_invoices: bool = True
    notif_calls_for_funds: Optional[bool] = None
    notif_invoice_approval_request: bool = False
    monthly_contribution: Optional[float] = 50.0
    iban: Optional[str] = None
    is_coordinator: Optional[bool] = False
    # Aliases for legacy compatibility
    notify_new_task: bool = True
    notify_pending_vote: bool = True
    notify_final_decision: bool = True
    notify_new_stay: bool = True
    notify_thermal_changes: bool = False

    class Config:
        from_attributes = True


class MemberSettingsUpdate(BaseModel):
    email: Optional[str] = None
    notif_task_assigned: Optional[bool] = None
    notif_task_completed: Optional[bool] = None
    notif_vote_needed: Optional[bool] = None
    notif_vote_required: Optional[bool] = None
    notif_vote_closed: Optional[bool] = None
    notif_stay_booked: Optional[bool] = None
    notif_stay_reminder: Optional[bool] = None
    notif_heating_start: Optional[bool] = None
    notif_heating_stop: Optional[bool] = None
    notif_thermal_changes: Optional[bool] = None
    notify_mentions: Optional[bool] = None
    notif_chat_mentions: Optional[bool] = None
    notif_task_chat_activity: Optional[bool] = None
    notif_vote_chat_activity: Optional[bool] = None
    notify_task_creation: Optional[bool] = None
    notify_vote_creation: Optional[bool] = None
    notify_vote_arbitration: Optional[bool] = None
    notify_mention_all: Optional[bool] = None
    notify_new_task: Optional[bool] = None
    notify_pending_vote: Optional[bool] = None
    notify_final_decision: Optional[bool] = None
    notify_new_stay: Optional[bool] = None
    notify_thermal_changes: Optional[bool] = None
    notif_new_invoices: Optional[bool] = None
    notif_calls_for_funds: Optional[bool] = None
    notif_invoice_approval_request: Optional[bool] = None
    monthly_contribution: Optional[float] = None


class HeatingSettingsRequest(BaseModel):
    target_temperature: Optional[float] = None
    frost_temperature: Optional[float] = None
    is_heating_active: Optional[bool] = None
    is_dhw_active: Optional[bool] = None
    dhw_target_temperature: Optional[float] = None
    dhw_comfort_temperature: Optional[float] = None
    mode: Optional[str] = None
    author_name: Optional[str] = None
    details: Optional[str] = None
    reservation_id: Optional[int] = None
    stay_id: Optional[int] = None


class HeatingSettingsResponse(BaseModel):
    target_temperature: Optional[float] = 20.0
    frost_temperature: Optional[float] = 6.0
    is_heating_active: Optional[bool] = None
    is_dhw_active: Optional[bool] = None
    dhw_target_temperature: Optional[float] = None
    dhw_comfort_temperature: Optional[float] = 52.0
    mode: Optional[str] = "dhwAndHeating"
    updated_by: Optional[str] = None
    updated_at: Optional[datetime] = None
    message: Optional[str] = "Réglages thermiques enregistrés avec succès."
    status: str = "ok"


class PoolSettingsRequest(BaseModel):
    target_temperature: Optional[float] = None
    filtration_mode: Optional[str] = None
    mode: Optional[str] = None
    author_name: Optional[str] = None
    details: Optional[str] = None
    reservation_id: Optional[int] = None
    stay_id: Optional[int] = None


class PoolSettingsResponse(BaseModel):
    target_temperature: Optional[float] = None
    antifreeze_threshold: float = 0.5
    filtration_mode: Optional[str] = "auto"
    mode: Optional[str] = "standby"
    updated_by: Optional[str] = None
    updated_at: Optional[datetime] = None
    message: Optional[str] = "Réglages piscine enregistrés avec succès."
    status: str = "ok"


class VoteSubmissionRequest(BaseModel):
    project_id: int
    user_name: str
    vote: str
    comment: Optional[str] = None


class NotificationResponse(BaseModel):
    id: int
    member_id: Optional[int] = None
    title: str
    description: Optional[str] = None
    type: str = "info"
    link_path: Optional[str] = None
    link_id: Optional[str] = None
    task_id: Optional[str] = None
    project_id: Optional[str] = None
    email_entry: Optional[Dict[str, Any]] = None
    email: Optional[Dict[str, Any]] = None
    is_read: bool = False
    created_at: Optional[datetime] = None

class OnboardingReleaseInfo(BaseModel):
    id: int
    version: str
    title: str
    is_active: bool
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class OnboardingAcknowledgeRequest(BaseModel):
    version: Optional[str] = None


class OnboardingResponse(BaseModel):
    release: Optional[OnboardingReleaseInfo] = None
    pages: List[Dict[str, Any]] = []
    has_seen: bool = False
    needs_display: bool = False


class OnboardingHistoryItem(BaseModel):
    id: int
    version: str
    title: str
    is_active: bool
    created_at: Optional[datetime] = None
    pages_json: Optional[str] = None

    class Config:
        from_attributes = True


# --- Appels de Fonds & Dépenses Membres ---

class MemberExpenseCreate(BaseModel):
    member_id: int
    title: str
    amount: float
    expense_date: Optional[str] = None  # YYYY-MM-DD
    category: Optional[str] = "Entretien & Fournitures"
    payer_type: Optional[str] = "member"
    document_id: Optional[int] = None
    notes: Optional[str] = None


class MemberExpenseResponse(BaseModel):
    id: int
    member_id: int
    member_prenom: str
    title: str
    amount: float
    expense_date: str
    category: str
    payer_type: Optional[str] = "member"
    status: str
    task_id: Optional[int] = None
    rejection_reason: Optional[str] = None
    document_id: Optional[int] = None
    document_url: Optional[str] = None
    document_filename: Optional[str] = None
    call_for_funds_id: Optional[int] = None
    notes: Optional[str] = None
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class MemberExpenseUpdate(BaseModel):
    title: Optional[str] = None
    amount: Optional[float] = None
    expense_date: Optional[str] = None
    category: Optional[str] = None
    payer_type: Optional[str] = None
    status: Optional[str] = None
    document_id: Optional[int] = None
    notes: Optional[str] = None
    member_id: Optional[int] = None
    paid_by: Optional[str] = None
    member_name: Optional[str] = None


class CallForFundsResponse(BaseModel):
    id: int
    reference: str
    member_id: int
    member_name: str
    year: int
    month: int
    period_label: str
    theoretical_contribution: float
    approved_expenses_total: float
    balance_before: Optional[float] = 0.0
    amount_due: Optional[float] = 50.0
    net_amount: float
    status: str
    iban: Optional[str] = None
    bic: Optional[str] = None
    payment_reference: str
    pdf_filename: Optional[str] = None
    pdf_url: Optional[str] = None
    bank_transaction_id: Optional[int] = None
    paid_at: Optional[datetime] = None
    details_json: Optional[str] = None
    notification_sent: bool = False
    notification_sent_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class MemberLedgerEntryResponse(BaseModel):
    id: int
    member_id: int
    entry_type: str
    amount: float
    balance_after: Optional[float] = None
    entry_date: Optional[datetime] = None
    description: Optional[str] = None
    expense_id: Optional[int] = None
    bank_transaction_id: Optional[int] = None
    call_for_funds_id: Optional[int] = None

    class Config:
        from_attributes = True


class MemberTreasurySummaryResponse(BaseModel):
    member_id: int
    member_name: str
    prenom: str
    balance: float
    monthly_contribution: float
    covered_months: int
    payment_reference: str
    is_bank_active: bool
    bank_status_notice: str
    iban: Optional[str] = None
    bic: Optional[str] = None
    beneficiary: str
    recent_entries: List[Dict[str, Any]] = []


class ExpenseRejectRequest(BaseModel):
    rejection_reason: str


class ReconciliationAssignRequest(BaseModel):
    member_id: int
    notes: Optional[str] = None



class CallForFundsCalculationResult(BaseModel):
    member_id: int
    member_name: str
    prenom: str
    year: int
    month: int
    period_label: str
    theoretical_contribution: float
    approved_expenses_total: float
    net_amount: float
    should_issue: bool
    status: str
    status_label: str
    deducted_expenses: List[Dict[str, Any]] = []
    reason: Optional[str] = None


class CallForFundsGenerateRequest(BaseModel):
    year: int
    month: int
    send_notifications: Optional[bool] = False


class CallForFundsSummaryResponse(BaseModel):
    year: int
    month: int
    period_label: str
    is_bank_account_active: bool
    bank_iban: Optional[str] = None
    bank_aspsp: Optional[str] = None
    total_theoretical: float
    total_expenses_deducted: float
    total_net_payable: float
    calls_count: int
    issued_count: int
    items: List[CallForFundsResponse] = []


class ResumableUploadInitRequest(BaseModel):
    filename: str
    total_size: int
    mimetype: Optional[str] = "application/pdf"
    organisme: Optional[str] = "SCI"
    title: Optional[str] = "Document"
    category: Optional[str] = None
    tags: Optional[Union[str, List[str]]] = None
    task_id: Optional[int] = None
    project_id: Optional[int] = None
    uploaded_by: Optional[str] = "Henri Jamet"


class ResumableUploadCompleteRequest(BaseModel):
    drive_file_id: str
    filename: str
    file_size: int
    mimetype: Optional[str] = "application/pdf"
    organisme: Optional[str] = "SCI"
    title: Optional[str] = "Document"
    category: Optional[str] = None
    tags: Optional[Union[str, List[str]]] = None
    task_id: Optional[int] = None
    project_id: Optional[int] = None
    uploaded_by: Optional[str] = "Henri Jamet"


