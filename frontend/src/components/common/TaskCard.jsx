import React from 'react';
import {
  getTaskStatusMeta,
  isTaskAssignedToUser,
} from '../../utils/taskAssignment';
import {
  getUrgencyMeta,
  isTaskOnsite,
  isTaskInMarket,
  getTaskPointsMeta,
  getTaskPointsShare,
  formatPointsFr,
  getCollectiveProgress,
  hasUserDoneCollectivePart,
  isUserCollectiveParticipant,
} from '../../utils/taskTaxonomy';

export default function TaskCard({
  task,
  currentUser,
  onOpen,
  onClaim = null,
  claiming = false,
  extraFooterContent = null,
  className = '',
}) {
  if (!task) return null;

  const statusMeta = getTaskStatusMeta(task);
  const isProposed = statusMeta.status === 'PROPOSED';
  const isValidationTask = statusMeta.status === 'PENDING_VALIDATION';
  const isDone = statusMeta.status === 'DONE';
  const isInProgress = statusMeta.status === 'EN_COURS';

  const isCoordinator = Boolean(
    currentUser?.is_coordinator === true ||
    currentUser?.is_coordinator === 'true' ||
    currentUser?.is_coordinator === 1 ||
    (typeof currentUser === 'object' && ['henri', 'josephine', 'joséphine'].includes((currentUser?.prenom || '').toLowerCase())) ||
    (typeof currentUser === 'string' && (currentUser.toLowerCase().includes('henri') || currentUser.toLowerCase().includes('josephine') || currentUser.toLowerCase().includes('joséphine')))
  );

  const isAssigned = isTaskAssignedToUser(task, currentUser);
  const urgencyMeta = getUrgencyMeta(task.urgency || task.priority);
  const onsite = isTaskOnsite(task);
  const inMarket = isTaskInMarket(task);
  const pointsMeta = getTaskPointsMeta(task);
  const pointsShare = getTaskPointsShare(task);
  const collective = getCollectiveProgress(task);
  const userInCollective = isUserCollectiveParticipant(task, currentUser);
  const userDoneCollective = hasUserDoneCollectivePart(task, currentUser);
  const labelsList = Array.isArray(task.labels) ? task.labels.filter(Boolean) : [];
  const suggestions = Array.isArray(task.suggested_members) ? task.suggested_members : [];
  const curUserToken = String(
    typeof currentUser === 'string' ? currentUser : (currentUser?.prenom || currentUser?.name || '')
  )
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .split(/\s+/)[0];
  const suggestedForMe = Boolean(
    inMarket &&
    curUserToken &&
    suggestions.some((s) =>
      String(s?.prenom || s?.name || '')
        .toLowerCase()
        .normalize('NFD')
        .replace(/[\u0300-\u036f]/g, '')
        .includes(curUserToken)
    )
  );
  const lastComment =
    task.last_comment ||
    (Array.isArray(task.comments) && task.comments.length > 0 ? task.comments[task.comments.length - 1] : null);
  const commentsCount = Number(task.comments_count ?? (Array.isArray(task.comments) ? task.comments.length : 0));

  const isImmediate = urgencyMeta.value === 'Immédiate';
  const isRapid = urgencyMeta.value === 'Rapide';
  const subject = task.subject || task.location || task.domaine || task.property_name || 'SCI';

  let assigneeName = '';
  const assignedCount = Array.isArray(task.assigned_members) ? task.assigned_members.filter(Boolean).length : 0;
  if (assignedCount > 0) {
    const first = task.assigned_members[0];
    assigneeName = typeof first === 'object' ? (first.name || first.prenom) : String(first);
    if (assignedCount > 1) {
      assigneeName = `${assigneeName.split(' ')[0]} +${assignedCount - 1}`;
    }
  } else if (task.assignee) {
    assigneeName = String(task.assignee);
  } else if (task.assigned_to) {
    assigneeName = String(task.assigned_to);
  } else if (task.responsible) {
    assigneeName = String(task.responsible);
  }
  const isTakenByOthers = Boolean(!inMarket && !collective.isCollective && isInProgress && !isAssigned && assigneeName);

  const initials = assigneeName
    ? assigneeName.split(' ').filter(Boolean).map((n) => n[0]).join('').slice(0, 2).toUpperCase()
    : '·';

  // Checklist progress
  const parseItems = (raw) => {
    if (Array.isArray(raw) && raw.length > 0) return raw;
    if (typeof raw === 'string' && raw.trim()) {
      try {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed) && parsed.length > 0) return parsed;
      } catch (_) {}
    }
    return [];
  };
  const checklistItems = parseItems(task.checklist).length > 0 ? parseItems(task.checklist) : parseItems(task.subtasks);
  const hasChecklist = checklistItems.length > 0;
  const completedSteps = hasChecklist
    ? checklistItems.filter((item) => Boolean(item && (item.done || item.completed || item.status === 'done' || item.status === 'completed'))).length
    : 0;
  const checklistPct = hasChecklist ? Math.round((completedSteps / checklistItems.length) * 100) : 0;

  // Contextual single primary CTA
  const canDirectClaim = Boolean(onClaim && inMarket && isInProgress);
  const canDirectJoin = Boolean(onClaim && isTakenByOthers);
  const canDirectCollectiveCheck = Boolean(onClaim && collective.isCollective && isInProgress && userInCollective && !userDoneCollective);

  let actionLabel = 'Ouvrir';
  let actionIcon = 'arrow_forward';
  let actionClass = 'bg-slate-50 hover:bg-slate-100 text-slate-700 border-slate-200';
  let onActionClick = () => onOpen && onOpen(task);

  if (canDirectClaim) {
    actionLabel = 'Je prends !';
    actionIcon = 'add_shopping_cart';
    actionClass = 'bg-emerald-700 hover:bg-emerald-800 text-white border-emerald-700 font-bold shadow-xs';
    onActionClick = () => onClaim(task, 'claim');
  } else if (canDirectCollectiveCheck) {
    actionLabel = 'Ma part est faite';
    actionIcon = 'check_circle';
    actionClass = 'bg-indigo-600 hover:bg-indigo-700 text-white border-indigo-600 font-bold shadow-xs';
    onActionClick = () => onClaim(task, 'complete_part');
  } else if (isCoordinator && isProposed) {
    actionLabel = 'Arbitrer';
    actionIcon = 'gavel';
    actionClass = 'bg-amber-100 hover:bg-amber-200 text-amber-950 border-amber-300 font-bold';
  } else if (isCoordinator && isValidationTask) {
    actionLabel = 'Clôturer';
    actionIcon = 'verified';
    actionClass = 'bg-emerald-100 hover:bg-emerald-200 text-emerald-950 border-emerald-300 font-bold';
  } else if (isAssigned && isInProgress && !collective.isCollective) {
    actionLabel = 'Terminer';
    actionIcon = 'check_circle';
    actionClass = 'bg-emerald-600 hover:bg-emerald-700 text-white border-emerald-600 font-bold';
  } else if (canDirectJoin) {
    actionLabel = 'Rejoindre';
    actionIcon = 'group_add';
    actionClass = 'bg-white hover:bg-emerald-50 text-emerald-900 border-emerald-200 font-semibold';
    onActionClick = () => onClaim(task, 'join');
  }

  return (
    <article
      onClick={() => onOpen && onOpen(task)}
      className={`rounded-2xl p-4 sm:p-5 transition-all flex flex-col justify-between gap-3 group cursor-pointer min-w-0 ${
        isProposed
          ? 'bg-amber-50/50 dark:bg-amber-950/20 border border-amber-300/80 hover:border-amber-400'
          : isValidationTask
          ? 'bg-emerald-50/50 dark:bg-emerald-950/20 border border-emerald-300/80 hover:border-emerald-400'
          : inMarket
          ? 'bg-white dark:bg-slate-900 border border-emerald-200/90 hover:border-emerald-400 shadow-2xs hover:shadow-md'
          : isTakenByOthers
          ? 'bg-slate-50/75 dark:bg-slate-900/70 border border-slate-200/80 dark:border-slate-800 hover:border-slate-300'
          : 'bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 hover:border-slate-300 shadow-2xs hover:shadow-md'
      } ${className}`}
    >
      <div className="space-y-2.5 min-w-0">
        {/* 3 high-signal pills max */}
        <div className="flex flex-wrap items-center gap-1.5">
          {/* 1. Dynamic Points Badge */}
          <span
            className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-bold border ${
              pointsMeta.bonusPoints > 0
                ? 'bg-amber-50 text-amber-900 border-amber-300'
                : 'bg-emerald-50 text-emerald-800 border-emerald-200'
            }`}
            title={
              pointsMeta.bonusPoints > 0
                ? `Base ${pointsMeta.basePoints} pts + ${pointsMeta.bonusPoints} bonus d'attente au Magasin`
                : `Valeur : ${pointsMeta.effectivePoints} pt${pointsMeta.effectivePoints > 1 ? 's' : ''}`
            }
          >
            <span className="material-symbols-outlined text-[13px]">
              {pointsMeta.bonusPoints > 0 ? 'trending_up' : 'stars'}
            </span>
            <span>
              +{formatPointsFr(pointsMeta.effectivePoints)} pt{pointsMeta.effectivePoints > 1 ? 's' : ''}
              {pointsMeta.bonusPoints > 0 ? ` (+${formatPointsFr(pointsMeta.bonusPoints)})` : ''}
              {!collective.isCollective && pointsShare.participantCount > 1
                ? ` · ${formatPointsFr(pointsShare.perMemberShare)}/pers.`
                : ''}
            </span>
          </span>

          {/* 2. Mode + Lieu */}
          <span
            className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold border ${
              onsite
                ? 'bg-teal-50/80 text-teal-900 border-teal-200/80'
                : 'bg-indigo-50/80 text-indigo-800 border-indigo-200/80'
            }`}
          >
            <span className="material-symbols-outlined text-[13px]">{onsite ? 'location_on' : 'laptop_mac'}</span>
            <span className="truncate max-w-[160px]">{onsite ? 'Sur place' : 'À distance'} · {subject}</span>
          </span>

          {/* 3. Contextual signal ONLY when notable */}
          {isProposed ? (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-amber-100 text-amber-900 border border-amber-300">
              À arbitrer
            </span>
          ) : isValidationTask ? (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-emerald-100 text-emerald-900 border border-emerald-300">
              À clôturer
            </span>
          ) : isDone ? (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-slate-100 text-slate-600 border border-slate-200">
              Archivée
            </span>
          ) : collective.isCollective ? (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-indigo-100 text-indigo-900 border border-indigo-200">
              Collectif {collective.doneCount}/{collective.totalCount}
            </span>
          ) : isImmediate ? (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-rose-100 text-rose-900 border border-rose-200">
              <span className="material-symbols-outlined text-[12px]">local_fire_department</span>
              Immédiate
            </span>
          ) : isRapid ? (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-amber-50 text-amber-900 border border-amber-200">
              Rapide
            </span>
          ) : null}

          {Number(task.budget) > 0 && (
            <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium bg-slate-50 text-slate-600 border border-slate-200">
              ~{Number(task.budget).toLocaleString('fr-FR')} €
            </span>
          )}
        </div>

        {/* Title & 2-line preview */}
        <h3
          className={`text-sm sm:text-[15px] font-bold leading-snug break-words transition-colors ${
            isDone
              ? 'line-through text-slate-400'
              : 'text-slate-900 dark:text-slate-100 group-hover:text-emerald-800'
          }`}
        >
          {task.title}
        </h3>

        {task.description && (
          <p className="text-xs text-slate-500 dark:text-slate-400 leading-relaxed line-clamp-2 break-words">
            {task.description}
          </p>
        )}

        {/* Labels de domaine & suggestion discrète selon l'historique */}
        {(labelsList.length > 0 || suggestedForMe || (inMarket && suggestions.length > 0)) && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            {labelsList.slice(0, 2).map((lbl) => (
              <span
                key={lbl}
                className="px-2 py-0.5 rounded-md bg-slate-100/90 dark:bg-slate-800 text-slate-600 dark:text-slate-300 font-medium"
              >
                {lbl}
              </span>
            ))}
            {suggestedForMe ? (
              <span
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-800 border border-emerald-200/70 font-semibold"
                title={suggestions[0]?.reason || 'Basé sur vos tâches similaires passées'}
              >
                <span className="material-symbols-outlined text-[12px]">auto_awesome</span>
                Suggérée pour vous
              </span>
            ) : inMarket && suggestions.length > 0 ? (
              <span
                className="text-[11px] text-slate-400 truncate"
                title={suggestions[0]?.reason}
              >
                Pertinent : {suggestions.map((s) => s.prenom).join(', ')}
              </span>
            ) : null}
          </div>
        )}

        {/* Aperçu rapide de la discussion familiale */}
        {lastComment && (
          <div className="flex items-start gap-1.5 px-2.5 py-1.5 rounded-xl bg-slate-50/90 dark:bg-slate-800/60 border border-slate-100 dark:border-slate-800 text-[11px] text-slate-600 dark:text-slate-300 min-w-0">
            <span className="material-symbols-outlined text-[14px] text-slate-400 shrink-0 mt-0.5">forum</span>
            <p className="line-clamp-1 break-words flex-1 min-w-0">
              <span className="font-semibold text-slate-700 dark:text-slate-200">
                {String(lastComment.author_name || lastComment.author || '').split(' ')[0]} :
              </span>{' '}
              {lastComment.content}
            </p>
            {commentsCount > 1 && (
              <span className="text-[10px] font-semibold text-slate-400 shrink-0">
                {commentsCount}
              </span>
            )}
          </div>
        )}

        {/* Compact progress bar (Collective OR Checklist) */}
        {collective.isCollective ? (
          <div className="space-y-1 pt-0.5">
            <div className="flex items-center justify-between text-[11px] text-indigo-900 font-semibold">
              <span>{collective.doneCount}/{collective.totalCount} parts terminées</span>
              <span>{collective.percent}%</span>
            </div>
            <div className="w-full h-1.5 bg-indigo-100 rounded-full overflow-hidden">
              <div className="h-full bg-indigo-600 rounded-full transition-all duration-300" style={{ width: `${collective.percent}%` }} />
            </div>
          </div>
        ) : hasChecklist ? (
          <div className="space-y-1 pt-0.5">
            <div className="flex items-center justify-between text-[11px] text-slate-500 font-medium">
              <span>{completedSteps}/{checklistItems.length} étapes</span>
              <span>{checklistPct}%</span>
            </div>
            <div className="w-full h-1.5 bg-slate-100 rounded-full overflow-hidden">
              <div className="h-full bg-emerald-600 rounded-full transition-all duration-300" style={{ width: `${checklistPct}%` }} />
            </div>
          </div>
        ) : null}
      </div>

      {/* Crisp Footer */}
      <div className="pt-2.5 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between gap-2 min-w-0">
        <div className="flex items-center gap-2 min-w-0">
          {inMarket ? (
            <div className="flex items-center gap-1.5 min-w-0">
              <span className="w-7 h-7 rounded-full bg-emerald-100 text-emerald-800 flex items-center justify-center shrink-0">
                <span className="material-symbols-outlined text-[15px]">storefront</span>
              </span>
              <div className="min-w-0">
                <span className="text-xs font-semibold text-emerald-900 block truncate">Libre au Magasin</span>
                {pointsMeta.nextIncreaseInDays != null && (
                  <span className="text-[10.5px] text-slate-500 block truncate">
                    +1 pt dans {pointsMeta.nextIncreaseInDays} j
                  </span>
                )}
              </div>
            </div>
          ) : collective.isCollective ? (
            <div className="flex items-center gap-1.5 min-w-0">
              <span className="w-7 h-7 rounded-full bg-indigo-100 text-indigo-800 flex items-center justify-center shrink-0">
                <span className="material-symbols-outlined text-[15px]">groups</span>
              </span>
              <span className="text-xs font-medium text-slate-700 truncate">
                {userDoneCollective ? 'Votre part est faite ✓' : 'Chacun fait sa part'}
              </span>
            </div>
          ) : (
            <div className="flex items-center gap-2 min-w-0">
              <div
                className={`w-7 h-7 rounded-full text-[11px] font-bold flex items-center justify-center shrink-0 ${
                  isProposed
                    ? 'bg-amber-100 text-amber-900'
                    : isValidationTask
                    ? 'bg-emerald-100 text-emerald-900'
                    : 'bg-slate-100 text-slate-700'
                }`}
              >
                {initials}
              </div>
              <div className="min-w-0">
                <span className="text-xs font-semibold text-slate-800 dark:text-slate-200 block truncate">
                  {isProposed
                    ? (task.created_by ? `Par ${task.created_by}` : 'Proposition')
                    : (assigneeName || 'Non assignée')}
                </span>
                {task.deadline && (
                  <span className="text-[10.5px] text-slate-400 block truncate">
                    Éch. {String(task.deadline).slice(0, 10)}
                  </span>
                )}
              </div>
            </div>
          )}
        </div>

        <button
          type="button"
          disabled={claiming}
          onClick={(e) => {
            e.stopPropagation();
            onActionClick();
          }}
          className={`h-8 px-3 rounded-xl border text-xs transition-all inline-flex items-center gap-1 shrink-0 cursor-pointer disabled:opacity-50 ${actionClass}`}
        >
          <span className="material-symbols-outlined text-[15px]">{actionIcon}</span>
          <span>{claiming ? '...' : actionLabel}</span>
        </button>
      </div>

      {extraFooterContent && (
        <div
          onClick={(e) => e.stopPropagation()}
          className="pt-2.5 border-t border-slate-100 dark:border-slate-800"
        >
          {extraFooterContent}
        </div>
      )}
    </article>
  );
}
