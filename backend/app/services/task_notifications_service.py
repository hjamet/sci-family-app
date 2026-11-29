"""
Service dédié aux notifications intelligentes du Magasin de tâches (zéro spam) :
1. Rappel de séjour 24 h à l'avance (indépendant de l'allumage de la chaudière) :
   rappelle le séjour du lendemain, liste les tâches sur place déjà prises par l'associé
   et propose des tâches sur place libres au Magasin.
   Les associés en participation facultative (parents Élisabeth & Frédéric par défaut,
   `include_in_leaderboard=False`) sont STRICTEMENT exclus : aucun e-mail de relance pour eux.
2. Relance bienveillante du dernier au classement (indésactivable pour les 5 enfants inclus, rythmée sans spam) :
   - Déclenchée au moment où un associé inclus dans le classement devient dernier,
     puis rappel mensuel (30 jours) tant qu'il reste dernier.
   - Garde-fous de bon sens :
     (a) au moins 1 tâche libre dans le Magasin ;
     (b) l'associé n'a pas déjà de tâche individuelle active en cours ;
     (c) écart non négligeable (>= 1,5 pt par rapport à la moyenne familiale / 2e dernier) ;
     (d) parents Élisabeth & Frédéric purement facultatifs (exclus du classement et des relances).
3. Jamais aucune tâche n'est ajoutée dans l'e-mail d'appel de fonds.
4. Mode prévisualisation / dry-run par défaut (`TASK_EMAILS_LIVE_ENABLED != 'true'`) :
   zéro e-mail envoyé, zéro cloche de spam famille, zéro mutation d'état — avec rendu HTML complet
   disponible dans le Centre de test e-mails d'Henri.
"""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
import json
import logging
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from ..models import Member, Notification, Reservation, Task
from .email_service import (
    MAINTENANCE_EMAIL_REDIRECT_ONLY,
    is_task_emails_preview_only,
    send_last_place_reminder_email,
    send_stay_24h_reminder_email,
)
from .workload_balancer import (
    ACTIVE_STATUSES,
    CANCELLED_STAY_STATUSES,
    _member_matches_key,
    canonicalize_member_display,
    canonicalize_member_token,
    compute_collective_progress,
    compute_task_market_value,
    compute_task_similarity_suggestions,
    is_exempt_member,
    is_member_assigned_to_task,
    normalize_status,
    _reservation_involves_member,
)

logger = logging.getLogger("sci_api.task_notifications")

LAST_PLACE_MONTHLY_INTERVAL_DAYS = 30
LAST_PLACE_MIN_GAP_POINTS = 1.5
# Fenêtre [1 h, 25 h] avant l'arrivée : couplée au cron horaire GitHub Actions (smart-task-notifications-cron.yml),
# elle déclenche le rappel précisément ~24 h avant l'arrivée quelle que soit l'heure (15h, 18h, 20h...)
# tout en couvrant les réservations de dernière minute (strictement 1 envoi via stay_reminder_24h_sent_at).
STAY_REMINDER_MIN_HOURS_AHEAD = 1.0
STAY_REMINDER_MAX_HOURS_AHEAD = 25.0


def _create_bell_notification(
    db: Session,
    member_id: int,
    title: str,
    description: str,
    notif_type: str,
    link_path: str,
    link_id: Optional[str] = None,
    email_entry: Optional[Dict[str, Any]] = None,
) -> Notification:
    notif = Notification(
        member_id=member_id,
        title=title,
        description=description,
        type=notif_type,
        link_path=link_path,
        link_id=link_id,
        email_entry=json.dumps(email_entry, ensure_ascii=False) if email_entry else None,
        is_read=False,
    )
    db.add(notif)
    return notif


def dispatch_stay_24h_reminders(
    db: Session,
    now_paris: Optional[datetime] = None,
    dry_run: bool = False,
    include_next_upcoming: bool = False,
    include_email_preview: bool = False,
) -> Dict[str, Any]:
    """
    Envoie (ou simule) le rappel de séjour 24 h avant l'arrivée (fenêtre [1 h, 25 h] avant arrival_dt,
    totalement découplé du préchauffage chaudière) avec :
    - rappel du séjour de demain ;
    - tâches sur place déjà prises par la personne ;
    - top 5 des tâches sur place libres dans le Magasin pour faire avancer son quota de points.
    Les membres facultatifs / exemptés (Élisabeth & Frédéric par défaut) ne reçoivent JAMAIS
    ce rappel de tâches.
    En mode prévisualisation (`TASK_EMAILS_LIVE_ENABLED != 'true'`), bascule automatiquement en
    `dry_run=True` (zéro envoi réel, zéro notification cloche, zéro écriture DB).
    """
    preview_only_guard = is_task_emails_preview_only()
    effective_dry_run = bool(dry_run or preview_only_guard)

    tz_paris = ZoneInfo("Europe/Paris")
    ref_paris = now_paris or datetime.now(tz_paris)
    if ref_paris.tzinfo is None:
        ref_paris = ref_paris.replace(tzinfo=tz_paris)

    all_members = db.query(Member).order_by(Member.id.asc()).all()
    all_tasks = db.query(Task).all()
    if include_next_upcoming:
        reservations = db.query(Reservation).order_by(Reservation.start_date.asc()).all()
    else:
        reservations = db.query(Reservation).filter(
            Reservation.stay_reminder_24h_sent_at.is_(None)
        ).order_by(Reservation.start_date.asc()).all()

    # Tâches sur place disponibles dans le Magasin (triées par valeur décroissante)
    available_onsite: List[Dict[str, Any]] = []
    active_onsite_tasks: List[Task] = []
    for t in all_tasks:
        st_norm = normalize_status(t.status)
        if st_norm not in ACTIVE_STATUSES:
            continue
        if not bool(getattr(t, "onsite_presence", True)):
            continue
        active_onsite_tasks.append(t)
        mv = compute_task_market_value(t)
        if mv["is_in_market"]:
            available_onsite.append({
                "id": t.id,
                "title": t.title,
                "subject": t.subject or "Domaine",
                "base_points": mv["base_points"],
                "bonus_points": mv["bonus_points"],
                "effective_points": mv["effective_points"],
                "onsite_presence": True,
            })
    available_onsite.sort(key=lambda x: (-float(x["effective_points"]), x["id"]))

    sent_items: List[Dict[str, Any]] = []
    skipped_items: List[Dict[str, Any]] = []
    future_candidates: List[tuple] = []

    def _process_reservation(res: Reservation, hours_until: float, scenario: str):
        arr_time = (res.arrival_time or "15:00").strip()[:5]
        involved_members = [m for m in all_members if _reservation_involves_member(res, m)]
        if not involved_members:
            skipped_items.append({
                "reservation_id": res.id,
                "start_date": res.start_date,
                "scenario": scenario,
                "reason": "no_matching_member",
            })
            return False

        prop_name = res.property_name or (res.property.name if res.property else "Domaine d'Hellenvilliers")
        res_notified_any = False

        for member in involved_members:
            m_prenom, m_name = canonicalize_member_display(member)
            # Règle absolue : les associés facultatifs / parents (Élisabeth & Frédéric) ne reçoivent AUCUN mail de relance tâches
            if is_exempt_member(member):
                skipped_items.append({
                    "reservation_id": res.id,
                    "member_id": member.id,
                    "member_name": m_name,
                    "property_name": prop_name,
                    "start_date": res.start_date,
                    "scenario": scenario,
                    "reason": "optional_member_no_task_reminder",
                    "reason_label": "Participation facultative (parents) — aucun e-mail de relance tâches",
                })
                continue

            assigned_for_member: List[Dict[str, Any]] = []
            for t in active_onsite_tasks:
                is_coll_t = bool(getattr(t, "is_collective", False))
                if is_coll_t:
                    coll = compute_collective_progress(t)
                    is_pending_for_me = any(
                        _member_matches_key(m_name, pm) or _member_matches_key(m_prenom, pm)
                        for pm in coll["pending_members"]
                    )
                    if not is_pending_for_me:
                        continue
                    mv = compute_task_market_value(t)
                    assigned_for_member.append({
                        "id": t.id,
                        "title": f"{t.title} (votre part collective)",
                        "subject": t.subject or "Domaine",
                        "base_points": mv["base_points"],
                        "effective_points": mv["base_points"],
                    })
                elif is_member_assigned_to_task(member, t):
                    mv = compute_task_market_value(t)
                    assigned_for_member.append({
                        "id": t.id,
                        "title": t.title,
                        "subject": t.subject or "Domaine",
                        "base_points": mv["base_points"],
                        "effective_points": mv["effective_points"],
                    })

            pref_enabled = bool(getattr(member, "notif_stay_reminder", True))
            allow_email = bool(
                pref_enabled
                and member.email
                and not MAINTENANCE_EMAIL_REDIRECT_ONLY
            )

            entry_info: Dict[str, Any] = {
                "reservation_id": res.id,
                "member_id": member.id,
                "member_name": m_name,
                "member_email": member.email or "",
                "property_name": prop_name,
                "start_date": res.start_date,
                "end_date": res.end_date,
                "arrival_time": arr_time,
                "hours_until_arrival": round(hours_until, 1),
                "assigned_onsite_count": len(assigned_for_member),
                "available_onsite_count": len(available_onsite),
                "would_send_email": allow_email,
                "scenario": scenario,
                "already_sent_at": res.stay_reminder_24h_sent_at.isoformat() if res.stay_reminder_24h_sent_at else None,
            }

            if effective_dry_run or scenario != "within_24h_window":
                if include_email_preview:
                    prev_res = send_stay_24h_reminder_email(
                        to_email=member.email or f"{m_prenom.lower()}@sci-familiale.fr",
                        recipient_name=m_prenom,
                        property_name=prop_name,
                        start_date=res.start_date,
                        end_date=res.end_date,
                        arrival_time=arr_time,
                        assigned_onsite_tasks=assigned_for_member,
                        available_onsite_tasks=available_onsite[:5],
                        actually_send=False,
                        persist_preview=False,
                    )
                    entry_info["email_preview"] = prev_res.get("_email_dispatched") if isinstance(prev_res, dict) else None
                entry_info["email_status"] = "preview_only" if preview_only_guard else "dry_run"
                sent_items.append(entry_info)
                continue

            mail_res = send_stay_24h_reminder_email(
                to_email=member.email or f"{m_prenom.lower()}@sci-familiale.fr",
                recipient_name=m_prenom,
                property_name=prop_name,
                start_date=res.start_date,
                end_date=res.end_date,
                arrival_time=arr_time,
                assigned_onsite_tasks=assigned_for_member,
                available_onsite_tasks=available_onsite[:5],
                actually_send=allow_email,
            )
            email_entry = mail_res.get("_email_dispatched") if isinstance(mail_res, dict) else None
            _create_bell_notification(
                db=db,
                member_id=member.id,
                title=f"Rappel séjour demain : {prop_name}",
                description=(
                    f"Votre séjour commence demain ({res.start_date} à {arr_time}). "
                    f"{len(assigned_for_member)} tâche(s) sur place prise(s) · {len(available_onsite)} libre(s) au Magasin."
                ),
                notif_type="sejour",
                link_path="/sejour",
                link_id=str(res.id),
                email_entry=email_entry,
            )
            entry_info["email_status"] = mail_res.get("status") if isinstance(mail_res, dict) else "unknown"
            if include_email_preview:
                entry_info["email_preview"] = email_entry
            sent_items.append(entry_info)
            res_notified_any = True

        return res_notified_any

    for res in reservations:
        if normalize_status(res.status) in CANCELLED_STAY_STATUSES:
            continue
        if normalize_status(res.status) != "CONFIRMEE":
            continue
        arr_time = (res.arrival_time or "15:00").strip()[:5]
        try:
            arrival_dt = datetime.strptime(f"{str(res.start_date)[:10]} {arr_time}", "%Y-%m-%d %H:%M").replace(tzinfo=tz_paris)
        except ValueError:
            continue

        hours_until = (arrival_dt - ref_paris).total_seconds() / 3600.0
        if STAY_REMINDER_MIN_HOURS_AHEAD <= hours_until <= STAY_REMINDER_MAX_HOURS_AHEAD:
            if res.stay_reminder_24h_sent_at is not None and not include_next_upcoming:
                continue
            res_notified_any = _process_reservation(res, hours_until, "within_24h_window")
            if not effective_dry_run and res_notified_any:
                res.stay_reminder_24h_sent_at = datetime.utcnow()
        elif include_next_upcoming and hours_until > STAY_REMINDER_MAX_HOURS_AHEAD:
            future_candidates.append((hours_until, res))

    # Option de test pour Henri : simuler le prochain séjour à venir (max 2 prochains séjours) même s'il est à > 25 h
    if include_next_upcoming and future_candidates:
        future_candidates.sort(key=lambda pair: pair[0])
        for hrs, fut_res in future_candidates[:2]:
            _process_reservation(fut_res, hrs, "next_upcoming_stay")

    if not effective_dry_run and sent_items:
        db.commit()

    return {
        "dry_run": effective_dry_run,
        "preview_only_guard": preview_only_guard,
        "evaluated_at": ref_paris.isoformat(),
        "available_onsite_count": len(available_onsite),
        "reminders_count": len(sent_items),
        "reminders": sent_items,
        "skipped": skipped_items,
    }


def evaluate_last_place_reminders(
    db: Session,
    now_utc: Optional[datetime] = None,
    dry_run: bool = False,
    trigger_source: str = "cron",
    include_email_preview: bool = False,
    ignore_guards_for_preview: bool = False,
    log_intercepted: bool = False,
) -> Dict[str, Any]:
    """
    Évalue le classement des associés inclus (`include_in_leaderboard == True`, soit les 5 enfants par défaut ;
    les parents Élisabeth & Frédéric sont purement facultatifs et exclus des relances) et envoie (ou simule)
    une relance bienveillante :
    - Au moment où un associé devient dernier du classement ;
    - Puis 1 rappel mensuel (30 jours) tant qu'il reste dernier.
    Garde-fous anti-spam :
    - Zéro envoi s'il n'y a aucune tâche libre dans le Magasin ;
    - Zéro envoi si l'écart par rapport à la moyenne familiale ET au 2e dernier est < 1,5 pt ;
    - Zéro envoi si la personne dernière a déjà au moins 1 tâche individuelle active en cours ;
    - En mode prévisualisation (`TASK_EMAILS_LIVE_ENABLED != 'true'`), 0 envoi réel, 0 spam cloche, 0 mutation DB.
    """
    preview_only_guard = is_task_emails_preview_only()
    effective_dry_run = bool(dry_run or preview_only_guard)

    ref_utc = now_utc or datetime.utcnow()
    if ref_utc.tzinfo is not None:
        ref_utc = ref_utc.astimezone(timezone.utc).replace(tzinfo=None)

    from .toaster_service import compute_family_leaderboard

    all_members = db.query(Member).order_by(Member.id.asc()).all()
    members_by_id = {m.id: m for m in all_members}
    all_tasks = db.query(Task).all()

    # Tâches libres du Magasin (triées par valeur décroissante)
    free_market_tasks: List[Task] = []
    for t in all_tasks:
        mv = compute_task_market_value(t)
        if mv["is_in_market"]:
            free_market_tasks.append(t)
    free_market_tasks.sort(key=lambda x: (-float(compute_task_market_value(x)["effective_points"]), x.id))

    lb = compute_family_leaderboard(db, period="all")
    lb_entries = lb.get("members", [])

    # Séparer les associés participant au classement (5 enfants par défaut) des associés facultatifs (parents Élisabeth & Frédéric)
    eligible_entries: List[Dict[str, Any]] = []
    excluded_optional: List[Dict[str, Any]] = []
    for entry in lb_entries:
        m_obj = members_by_id.get(entry.get("member_id"))
        if not m_obj:
            continue
        m_prenom, m_name = canonicalize_member_display(m_obj)
        if is_exempt_member(m_obj):
            excluded_optional.append({
                "member_id": m_obj.id,
                "member_name": m_name,
                "member_email": m_obj.email or "",
                "member_points": float(entry.get("charge_points_completed", 0.0)),
                "reason": "optional_member_no_task_reminder",
                "reason_label": "Participation facultative — aucune obligation ni e-mail de relance",
            })
            continue
        eligible_entries.append(entry)

    if len(eligible_entries) < 2:
        return {
            "dry_run": effective_dry_run,
            "preview_only_guard": preview_only_guard,
            "trigger_source": trigger_source,
            "evaluated_at": ref_utc.isoformat() + "Z",
            "free_tasks_count": len(free_market_tasks),
            "family_avg_points": 0.0,
            "sent_count": 0,
            "sent": [],
            "skipped": [{"reason": "not_enough_eligible_members"}],
            "excluded_optional": excluded_optional,
            "leaderboard_snapshot": [],
        }

    # Classement par points de charge réalisés croissants (le dernier = moins de points réalisés, tie-break score_taches puis ratio)
    ordered_asc = sorted(
        eligible_entries,
        key=lambda e: (
            float(e.get("charge_points_completed", 0.0)),
            float(e.get("score_taches", 0.0)),
            float(e.get("ratio", 0.0)),
        ),
    )

    min_pts = float(ordered_asc[0].get("charge_points_completed", 0.0))
    family_avg = round(
        sum(float(e.get("charge_points_completed", 0.0)) for e in eligible_entries) / float(len(eligible_entries)),
        2,
    )
    second_lowest_pts = float(ordered_asc[1].get("charge_points_completed", 0.0))

    # Identifier strictement le(s) dernier(s) ex-aequo
    last_member_ids = {
        int(e["member_id"])
        for e in ordered_asc
        if abs(float(e.get("charge_points_completed", 0.0)) - min_pts) < 1e-6
    }
    # Si tout le monde est à égalité (ex. tous à 0 pt) => personne n'est "en retard"
    all_tied = len(last_member_ids) >= len(eligible_entries)

    sent_list: List[Dict[str, Any]] = []
    skipped_list: List[Dict[str, Any]] = []
    leaderboard_snapshot: List[Dict[str, Any]] = []
    state_changed = False

    def _build_enriched_free(m_name_val: str) -> List[Dict[str, Any]]:
        m_tok = canonicalize_member_token(m_name_val)
        enriched: List[Dict[str, Any]] = []
        for ft in free_market_tasks:
            mv = compute_task_market_value(ft)
            sugg = compute_task_similarity_suggestions(ft, all_members, all_tasks, max_suggestions=2)
            is_sugg = any(canonicalize_member_token(s["name"]) == m_tok for s in sugg)
            enriched.append({
                "id": ft.id,
                "title": ft.title,
                "subject": ft.subject or "Domaine",
                "onsite_presence": bool(getattr(ft, "onsite_presence", True)),
                "base_points": mv["base_points"],
                "effective_points": mv["effective_points"],
                "suggested_for_recipient": is_sugg,
            })
        enriched.sort(key=lambda x: (0 if x["suggested_for_recipient"] else 1, -float(x["effective_points"]), x["id"]))
        return enriched

    for entry in ordered_asc:
        m_id = int(entry["member_id"])
        member = members_by_id[m_id]
        m_prenom, m_name = canonicalize_member_display(member)
        m_pts = float(entry.get("charge_points_completed", 0.0))
        is_last = (m_id in last_member_ids) and not all_tied

        individual_active_cnt = sum(
            1
            for t_act in all_tasks
            if not bool(getattr(t_act, "is_collective", False))
            and normalize_status(getattr(t_act, "status", "")) in ACTIVE_STATUSES
            and is_member_assigned_to_task(member, t_act)
        )

        snap_row: Dict[str, Any] = {
            "member_id": m_id,
            "member_name": m_name,
            "member_email": member.email or "",
            "points": m_pts,
            "active_tasks_count": individual_active_cnt,
            "is_last": is_last,
            "decision": "not_last",
            "reason": "Pas dernier au classement",
        }

        if not is_last:
            if all_tied:
                snap_row["decision"] = "skipped"
                snap_row["reason"] = "Égalité parfaite entre tous les associés classés"
            if getattr(member, "was_last_in_leaderboard", False):
                if not effective_dry_run:
                    member.was_last_in_leaderboard = False
                    state_changed = True
            leaderboard_snapshot.append(snap_row)
            continue

        guard_block_reason = None
        guard_block_label = None

        # Garde-fou 1 : aucune tâche libre dans le Magasin
        if len(free_market_tasks) == 0:
            guard_block_reason = "no_free_tasks_in_market"
            guard_block_label = "Aucune tâche libre disponible dans le Magasin"

        # Garde-fou 2 : écart négligeable par rapport à la moyenne familiale ET au 2e dernier
        gap_vs_avg = max(0.0, family_avg - min_pts)
        gap_vs_second = max(0.0, second_lowest_pts - min_pts)
        if not guard_block_reason and gap_vs_avg < LAST_PLACE_MIN_GAP_POINTS and gap_vs_second < LAST_PLACE_MIN_GAP_POINTS:
            guard_block_reason = f"negligible_gap (points={min_pts}, avg={family_avg})"
            guard_block_label = f"Écart négligeable ({min_pts:g} pts vs moyenne {family_avg:g} pts, seuil {LAST_PLACE_MIN_GAP_POINTS:g} pts)"

        # Garde-fou 3 : l'associé a déjà au moins une tâche individuelle active en cours
        if not guard_block_reason and individual_active_cnt >= 1:
            guard_block_reason = f"already_has_active_task (active={individual_active_cnt})"
            guard_block_label = f"A déjà {individual_active_cnt} tâche(s) individuelle(s) active(s) en cours"

        was_last = bool(getattr(member, "was_last_in_leaderboard", False))
        last_sent_at = getattr(member, "last_rank_reminder_at", None)
        if last_sent_at is not None and last_sent_at.tzinfo is not None:
            last_sent_at = last_sent_at.astimezone(timezone.utc).replace(tzinfo=None)

        should_trigger = False
        is_monthly = False
        if not was_last:
            if last_sent_at is None or (ref_utc - last_sent_at) >= timedelta(hours=24):
                should_trigger = True
                is_monthly = False
        else:
            if last_sent_at is None or (ref_utc - last_sent_at) >= timedelta(days=LAST_PLACE_MONTHLY_INTERVAL_DAYS):
                should_trigger = True
                is_monthly = True

        if not guard_block_reason and not should_trigger:
            days_since = round((ref_utc - last_sent_at).total_seconds() / 86400.0, 1) if last_sent_at else 0.0
            guard_block_reason = f"monthly_cooldown_active ({days_since}d / {LAST_PLACE_MONTHLY_INTERVAL_DAYS}d)"
            guard_block_label = f"Délai mensuel anti-spam actif ({days_since} j / {LAST_PLACE_MONTHLY_INTERVAL_DAYS} j)"

        if guard_block_reason and not (effective_dry_run and ignore_guards_for_preview):
            skipped_list.append({
                "member_id": m_id,
                "member_name": m_name,
                "reason": guard_block_reason,
                "reason_label": guard_block_label,
            })
            snap_row["decision"] = "skipped"
            snap_row["reason"] = guard_block_label or guard_block_reason
            leaderboard_snapshot.append(snap_row)
            continue

        enriched_free = _build_enriched_free(m_name)
        allow_email = bool(member.email and not MAINTENANCE_EMAIL_REDIRECT_ONLY)
        info: Dict[str, Any] = {
            "member_id": m_id,
            "member_name": m_name,
            "member_email": member.email or "",
            "member_points": min_pts,
            "family_avg_points": family_avg,
            "is_monthly_followup": is_monthly,
            "free_tasks_suggested": len(enriched_free[:5]),
            "would_send_email": allow_email,
            "simulated_without_guards": bool(guard_block_reason),
            "bypassed_guard_reason": guard_block_label if guard_block_reason else None,
        }

        if effective_dry_run:
            if include_email_preview or log_intercepted:
                prev_res = send_last_place_reminder_email(
                    to_email=member.email or f"{m_prenom.lower()}@sci-familiale.fr",
                    recipient_name=m_prenom,
                    member_points=min_pts,
                    family_avg_points=family_avg,
                    free_tasks=enriched_free[:5],
                    is_monthly_followup=is_monthly,
                    actually_send=False,
                    persist_preview=bool(log_intercepted and not guard_block_reason),
                    trigger_source=trigger_source,
                    preview_reason=(
                        f"Relance dernier au classement interceptée en mode prévisualisation ({trigger_source}) — 0 e-mail réel envoyé."
                    ),
                )
                if include_email_preview:
                    info["email_preview"] = prev_res.get("_email_dispatched") if isinstance(prev_res, dict) else None
            info["email_status"] = "preview_only" if preview_only_guard else "dry_run"
            sent_list.append(info)
            snap_row["decision"] = "would_send_forced_preview" if guard_block_reason else "would_send"
            snap_row["reason"] = (
                f"Aperçu forcé (normalement ignoré : {guard_block_label})"
                if guard_block_reason
                else ("Relance mensuelle prévue (dernier au classement)" if is_monthly else "Relance immédiate prévue (passage dernier au classement)")
            )
            leaderboard_snapshot.append(snap_row)
            continue

        mail_res = send_last_place_reminder_email(
            to_email=member.email or f"{m_prenom.lower()}@sci-familiale.fr",
            recipient_name=m_prenom,
            member_points=min_pts,
            family_avg_points=family_avg,
            free_tasks=enriched_free[:5],
            is_monthly_followup=is_monthly,
            actually_send=allow_email,
            trigger_source=trigger_source,
        )
        email_entry = mail_res.get("_email_dispatched") if isinstance(mail_res, dict) else None
        _create_bell_notification(
            db=db,
            member_id=m_id,
            title="Des tâches libres vous attendent au Magasin",
            description=(
                f"Vous êtes actuellement à {min_pts:g} pts (moyenne familiale : {family_avg:g} pts). "
                f"{len(free_market_tasks)} tâche(s) libre(s) disponible(s) dans le Magasin."
            ),
            notif_type="task",
            link_path="/taches?tab=magasin",
            email_entry=email_entry,
        )
        member.was_last_in_leaderboard = True
        member.last_rank_reminder_at = ref_utc
        state_changed = True
        info["email_status"] = mail_res.get("status") if isinstance(mail_res, dict) else "unknown"
        if include_email_preview:
            info["email_preview"] = email_entry
        sent_list.append(info)
        snap_row["decision"] = "sent"
        snap_row["reason"] = "E-mail envoyé"
        leaderboard_snapshot.append(snap_row)

    # Si ignore_guards_for_preview=True et tout le monde était à égalité, offrir quand même un aperçu HTML sur le 1er membre de ordered_asc
    if effective_dry_run and ignore_guards_for_preview and include_email_preview and not sent_list and ordered_asc:
        sample_entry = ordered_asc[0]
        sample_member = members_by_id[int(sample_entry["member_id"])]
        s_prenom, s_name = canonicalize_member_display(sample_member)
        enriched_free = _build_enriched_free(s_name)
        prev_res = send_last_place_reminder_email(
            to_email=sample_member.email or f"{s_prenom.lower()}@sci-familiale.fr",
            recipient_name=s_prenom,
            member_points=float(sample_entry.get("charge_points_completed", 0.0)),
            family_avg_points=family_avg,
            free_tasks=enriched_free[:5],
            is_monthly_followup=False,
            actually_send=False,
            persist_preview=False,
        )
        sent_list.append({
            "member_id": sample_member.id,
            "member_name": s_name,
            "member_email": sample_member.email or "",
            "member_points": float(sample_entry.get("charge_points_completed", 0.0)),
            "family_avg_points": family_avg,
            "is_monthly_followup": False,
            "free_tasks_suggested": len(enriched_free[:5]),
            "would_send_email": False,
            "simulated_without_guards": True,
            "bypassed_guard_reason": "Égalité parfaite au classement — aperçu de démonstration uniquement",
            "email_status": "preview_only",
            "email_preview": prev_res.get("_email_dispatched") if isinstance(prev_res, dict) else None,
        })

    if not effective_dry_run and state_changed:
        db.commit()

    return {
        "dry_run": effective_dry_run,
        "preview_only_guard": preview_only_guard,
        "trigger_source": trigger_source,
        "evaluated_at": ref_utc.isoformat() + "Z",
        "free_tasks_count": len(free_market_tasks),
        "family_avg_points": family_avg,
        "sent_count": len(sent_list),
        "sent": sent_list,
        "skipped": skipped_list,
        "excluded_optional": excluded_optional,
        "leaderboard_snapshot": leaderboard_snapshot,
    }
