import React from 'react';
import {
  getTaskStatusMeta,
  isTaskAssignedToUser,
  isTaskNeedsReview,
} from '../../utils/taskAssignment';
import {
  getTaskUrgencyScore,
  getTaskCardVisualTone,
  isTaskOnsite,
  isTaskInMarket,
  getTaskPointsMeta,
  getTaskPointsShare,
  formatPointsFr,
  getCollectiveProgress,
  hasUserDoneCollectivePart,
  isUserCollectiveParticipant,
  TASK_MICRO_ACTION_POINTS,
} from '../../utils/taskTaxonomy';

export default function TaskCard({
  task,
  currentUser,
  onOpen,
  onClaim = null,
  onReview = null,
  onReject = null,
  claiming = false,
  compact = false,
  showSecondaryActions = false,
  extraFooterContent = null,
  className = '',
}) {
  if (!task) return null;

  const statusMeta = getTaskStatusMeta(task);
  const isDone = statusMeta.status === 'DONE';
  const isInProgress = !isDone;
  const needsReview = isTaskNeedsReview(task);

  const isCoordinator = Boolean(
    currentUser?.is_coordinator === true ||
    currentUser?.is_coordinator === 'true' ||
    currentUser?.is_coordinator === 1 ||
    (typeof currentUser === 'object' && ['henri', 'josephine', 'joséphine'].includes((currentUser?.prenom || '').toLowerCase())) ||
    (typeof currentUser === 'string' && (currentUser.toLowerCase().includes('henri') || currentUser.toLowerCase().includes('josephine') || currentUser.toLowerCase().includes('joséphine')))
  );

  const isAssigned = isTaskAssignedToUser(task, currentUser);
  const urgencyScore = getTaskUrgencyScore(task);
  const visualTone = getTaskCardVisualTone(task);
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

  // Contextual primary CTA (validation immédiate : terminer crédite immédiatement les points)
  const canDirectClaim = Boolean(onClaim && inMarket && isInProgress);
  const canDirectJoin = Boolean(onClaim && isTakenByOthers);
  const canDirectComplete = Boolean(onClaim && isAssigned && isInProgress && !collective.isCollective);
  const canDirectCollectiveCheck = Boolean(onClaim && collective.isCollective && isInProgress && userInCollective && !userDoneCollective);
  const canCoordinatorReview = Boolean(onReview && isCoordinator && needsReview);

  let actionLabel = 'Ouvrir';
  let actionIcon = 'arrow_forward';
  let actionClass = 'bg-[#FAF8F2] hover:bg-[#EFEAE0] text-[#1C2420] border-[#CFC6B4]';
  let onActionClick = () => onOpen && onOpen(task);

  if (canDirectClaim) {
    actionLabel = 'Je prends !';
    actionIcon = 'add_task';
    actionClass = 'bg-primary hover:bg-forest-deep text-[#FAF8F2] border-primary font-bold shadow-2xs';
    onActionClick = () => onClaim(task, 'claim');
  } else if (canDirectCollectiveCheck) {
    actionLabel = 'Ma part est faite';
    actionIcon = 'check_circle';
    actionClass = 'bg-[#35586C] hover:bg-[#274354] text-[#FAF8F2] border-[#35586C] font-bold shadow-2xs';
    onActionClick = () => onClaim(task, 'complete_part');
  } else if (canDirectComplete) {
    actionLabel = 'Terminée';
    actionIcon = 'task_alt';
    actionClass = 'bg-primary hover:bg-forest-deep text-[#FAF8F2] border-primary font-bold shadow-2xs';
    onActionClick = () => onClaim(task, 'complete');
  } else if (canCoordinatorReview) {
    actionLabel = `Revue (+${formatPointsFr(TASK_MICRO_ACTION_POINTS)})`;
    actionIcon = 'verified';
    actionClass = 'bg-[#F4E8CD] hover:bg-[#EBDAAD] text-[#694711] border-[#D9BC82] font-bold';
    onActionClick = () => onReview(task);
  } else if (canDirectJoin) {
    actionLabel = 'Rejoindre';
    actionIcon = 'group_add';
    actionClass = 'bg-[#FAF8F2] hover:bg-sage-soft text-forest-deep border-sage-border font-semibold';
    onActionClick = () => onClaim(task, 'join');
  }

  return (
    <article
      onClick={() => onOpen && onOpen(task)}
      style={{
        backgroundColor: visualTone.cardBg,
        borderColor: visualTone.borderColor,
        borderLeftColor: visualTone.railColor,
      }}
      className={`rounded-[10px] border border-l-[4px] ${
        compact ? 'p-3.5 gap-2.5' : 'p-4 sm:p-5 gap-3'
      } transition-all duration-200 flex flex-col justify-between group cursor-pointer min-w-0 hover:-translate-y-0.5 hover:shadow-[0_12px_26px_-12px_rgba(27,77,62,0.28)] hover:brightness-[0.985] active:translate-y-0 ${className}`}
    >
      <div className="space-y-2 min-w-0">
        {/* Bandeau de métadonnées sobres (Points, Urgence 1–10, Mode + Lieu) */}
        <div className="flex flex-wrap items-center gap-1.5">
          {/* 1. Jeton Points */}
          <span
            style={{
              backgroundColor: visualTone.pillBg,
              color: visualTone.pillText,
              borderColor: visualTone.pillBorder,
            }}
            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] font-tabular text-[11.5px] font-bold border"
            title={
              pointsMeta.bonusPoints > 0
                ? `Base ${pointsMeta.basePoints} pts + ${pointsMeta.bonusPoints} bonus d'attente au Magasin`
                : `Difficulté : ${pointsMeta.effectivePoints} pt${pointsMeta.effectivePoints > 1 ? 's' : ''}`
            }
          >
            <span className="material-symbols-outlined text-[13px]">
              {pointsMeta.bonusPoints > 0 ? 'trending_up' : 'stars'}
            </span>
            <span>
              +{formatPointsFr(pointsMeta.effectivePoints)} pt{pointsMeta.effectivePoints > 1 ? 's' : ''}
              {pointsMeta.bonusPoints > 0 ? ` (+${formatPointsFr(pointsMeta.bonusPoints)})` : ''}
              {!collective.isCollective && pointsShare.participantCount > 1
                ? ` · ${formatPointsFr(pointsShare.perMemberShare)}/p`
                : ''}
            </span>
          </span>

          {/* 2. Score Urgence 1–10 coloré */}
          {!isDone && (
            <span
              style={{
                backgroundColor: visualTone.urgencyColor.softBg,
                color: visualTone.urgencyColor.text,
                borderColor: visualTone.urgencyColor.border,
              }}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] font-tabular text-[11px] font-bold border"
              title={`Urgence : ${urgencyScore}/10`}
            >
              <span
                className="w-1.5 h-1.5 rounded-full shrink-0"
                style={{ backgroundColor: visualTone.urgencyColor.hex }}
              />
              <span>Urg. {urgencyScore}/10</span>
            </span>
          )}

          {/* 3. Mode + Emplacement */}
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] text-[11px] font-semibold bg-[#FAF8F2]/85 text-[#35443D] border border-[#D4CCB9]">
            <span className="material-symbols-outlined text-[13px] text-primary">{onsite ? 'location_on' : 'laptop_mac'}</span>
            <span className="truncate max-w-[145px]">{onsite ? 'Sur place' : 'À distance'} · {subject}</span>
          </span>

          {/* Indicateur discret si terminé, collectif ou à revoir (coordinateur) */}
          {isDone && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] text-[10.5px] font-semibold bg-[#E4E0D4] text-[#4D5750] border border-[#CEC5B3]">
              Terminée
            </span>
          )}
          {collective.isCollective && !isDone && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] font-tabular text-[10.5px] font-bold bg-[#E3ECF1] text-[#28485A] border border-[#B8CEDB]">
              Collectif {collective.doneCount}/{collective.totalCount}
            </span>
          )}
          {isCoordinator && needsReview && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[6px] text-[10.5px] font-bold bg-[#F6EBD2] text-[#7A5415] border border-[#DFC48D]">
              À revoir
            </span>
          )}
          {Number(task.budget) > 0 && (
            <span className="inline-flex items-center px-2 py-0.5 rounded-[6px] font-tabular text-[10.5px] font-medium bg-[#FAF8F2]/80 text-[#4D5750] border border-[#D6CEBE]">
              ~{Number(task.budget).toLocaleString('fr-FR')} €
            </span>
          )}
        </div>

        {/* Titre éditorial Fraunces */}
        <h3
          className={`font-serif ${compact ? 'text-[14px]' : 'text-[15px] sm:text-[16px]'} font-semibold leading-snug break-words transition-colors ${
            isDone
              ? 'line-through text-[#7A827B]'
              : 'text-[#18231E] group-hover:text-primary'
          }`}
        >
          {task.title}
        </h3>

        {task.description && (
          <p className={`text-xs text-[#4D5750] leading-relaxed ${compact ? 'line-clamp-2' : 'line-clamp-2'} break-words`}>
            {task.description}
          </p>
        )}

        {/* Labels de domaine & suggestion discrète */}
        {!compact && (labelsList.length > 0 || suggestedForMe || (inMarket && suggestions.length > 0)) && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            {labelsList.slice(0, 2).map((lbl) => (
              <span
                key={lbl}
                className="px-2 py-0.5 rounded-[5px] bg-[#FAF8F2]/85 text-[#46524B] border border-[#D9D1C0] font-medium"
              >
                {lbl}
              </span>
            ))}
            {suggestedForMe ? (
              <span
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-[5px] bg-sage-soft text-forest-deep border border-sage-border font-semibold"
                title={suggestions[0]?.reason || 'Basé sur vos tâches similaires passées'}
              >
                <span className="material-symbols-outlined text-[12px]">auto_awesome</span>
                Suggérée pour vous
              </span>
            ) : inMarket && suggestions.length > 0 ? (
              <span className="text-[11px] text-[#6A746D] truncate" title={suggestions[0]?.reason}>
                Pertinent : {suggestions.map((s) => s.prenom).join(', ')}
              </span>
            ) : null}
          </div>
        )}

        {/* Aperçu rapide de la discussion familiale */}
        {!compact && lastComment && (
          <div className="flex items-start gap-1.5 px-2.5 py-1.5 rounded-[6px] bg-[#FAF8F2]/75 border border-[#DFD8C8] text-[11px] text-[#4D5750] min-w-0">
            <span className="material-symbols-outlined text-[14px] text-[#7A827B] shrink-0 mt-0.5">forum</span>
            <p className="line-clamp-1 break-words flex-1 min-w-0">
              <span className="font-semibold text-[#1C2420]">
                {String(lastComment.author_name || lastComment.author || '').split(' ')[0]} :
              </span>{' '}
              {lastComment.content}
            </p>
            {commentsCount > 1 && (
              <span className="font-tabular text-[10px] font-semibold text-[#747D76] shrink-0">
                {commentsCount}
              </span>
            )}
          </div>
        )}

        {/* Barre de progression compacte (Collectif OU Checklist) */}
        {collective.isCollective ? (
          <div className="space-y-1 pt-0.5">
            <div className="flex items-center justify-between text-[11px] text-[#28485A] font-semibold">
              <span>{collective.doneCount}/{collective.totalCount} parts terminées</span>
              <span className="font-tabular">{collective.percent}%</span>
            </div>
            <div className="w-full h-1.5 bg-[#D4E2EA] rounded-full overflow-hidden">
              <div className="h-full bg-[#35586C] rounded-full transition-all duration-300" style={{ width: `${collective.percent}%` }} />
            </div>
          </div>
        ) : hasChecklist ? (
          <div className="space-y-1 pt-0.5">
            <div className="flex items-center justify-between text-[11px] text-[#556058] font-medium">
              <span>{completedSteps}/{checklistItems.length} étapes</span>
              <span className="font-tabular">{checklistPct}%</span>
            </div>
            <div className="w-full h-1.5 bg-[#DFD8C8] rounded-full overflow-hidden">
              <div className="h-full bg-primary rounded-full transition-all duration-300" style={{ width: `${checklistPct}%` }} />
            </div>
          </div>
        ) : null}
      </div>

      {/* Pied de carte sobre avec bouton d'action direct */}
      <div className="pt-2.5 border-t border-black/[0.07] flex items-center justify-between gap-2 min-w-0 flex-wrap">
        <div className="flex items-center gap-2 min-w-0">
          {inMarket ? (
            <div className="flex items-center gap-1.5 min-w-0">
              <span className="w-6 h-6 rounded-full bg-sage-soft text-primary flex items-center justify-center shrink-0 border border-sage-border">
                <span className="material-symbols-outlined text-[14px]">storefront</span>
              </span>
              <div className="min-w-0">
                <span className="text-xs font-semibold text-forest-deep block truncate">Libre au Magasin</span>
                {pointsMeta.nextIncreaseInDays != null && (
                  <span className="text-[10.5px] font-tabular text-[#606B63] block truncate">
                    +1 pt dans {pointsMeta.nextIncreaseInDays} j
                  </span>
                )}
              </div>
            </div>
          ) : collective.isCollective ? (
            <div className="flex items-center gap-1.5 min-w-0">
              <span className="w-6 h-6 rounded-full bg-[#E3ECF1] text-[#35586C] flex items-center justify-center shrink-0">
                <span className="material-symbols-outlined text-[14px]">groups</span>
              </span>
              <span className="text-xs font-medium text-[#2C3A34] truncate">
                {userDoneCollective ? 'Votre part est faite' : 'Chacun fait sa part'}
              </span>
            </div>
          ) : (
            <div className="flex items-center gap-2 min-w-0">
              <div className="w-6 h-6 rounded-full text-[10.5px] font-bold flex items-center justify-center shrink-0 bg-[#FAF8F2] text-forest-deep border border-[#CFC6B4]">
                {initials}
              </div>
              <span className="text-xs font-semibold text-[#1C2420] truncate">
                {assigneeName || 'Libre au Magasin'}
              </span>
            </div>
          )}
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          {/* Bouton revue coordinateur rapide si disponible en plus de l'action principale */}
          {canCoordinatorReview && (canDirectClaim || canDirectComplete || canDirectCollectiveCheck) && (
            <button
              type="button"
              disabled={claiming}
              onClick={(e) => {
                e.stopPropagation();
                onReview(task);
              }}
              title="Valider la revue coordinateur (+0,5 pt)"
              className="h-8 px-2.5 rounded-[7px] border text-[11px] font-bold bg-[#F4E8CD] hover:bg-[#EBDAAD] text-[#694711] border-[#D9BC82] inline-flex items-center gap-1 cursor-pointer transition-colors disabled:opacity-50"
            >
              <span className="material-symbols-outlined text-[14px]">verified</span>
              <span>Revue</span>
            </button>
          )}

          {/* Boutons secondaires optionnels (ex: dans Mr. Collins : Terminer / Remettre / Refuser) */}
          {showSecondaryActions && onClaim && isAssigned && isInProgress && !collective.isCollective && (
            <button
              type="button"
              disabled={claiming}
              onClick={(e) => {
                e.stopPropagation();
                onClaim(task, 'release');
              }}
              title="Remettre au Magasin"
              className="h-8 px-2 rounded-[7px] border text-[11px] font-semibold bg-[#FAF8F2] hover:bg-[#EFEAE0] text-[#4D5750] border-[#D4CCB9] inline-flex items-center gap-1 cursor-pointer transition-colors disabled:opacity-50"
            >
              <span className="material-symbols-outlined text-[14px]">undo</span>
            </button>
          )}

          {showSecondaryActions && onReject && isCoordinator && isInProgress && (
            <button
              type="button"
              disabled={claiming}
              onClick={(e) => {
                e.stopPropagation();
                onReject(task);
              }}
              title="Refuser / classer sans suite"
              className="h-8 px-2 rounded-[7px] border text-[11px] font-semibold bg-[#F8E5E0] hover:bg-[#F2D5CD] text-[#8E351F] border-[#E0B1A4] inline-flex items-center gap-1 cursor-pointer transition-colors disabled:opacity-50"
            >
              <span className="material-symbols-outlined text-[14px]">close</span>
            </button>
          )}

          <button
            type="button"
            disabled={claiming}
            onClick={(e) => {
              e.stopPropagation();
              onActionClick();
            }}
            className={`h-8 px-3 rounded-[7px] border text-xs transition-all inline-flex items-center gap-1 shrink-0 cursor-pointer disabled:opacity-50 ${actionClass}`}
          >
            <span className="material-symbols-outlined text-[15px]">{actionIcon}</span>
            <span>{claiming ? '...' : actionLabel}</span>
          </button>
        </div>
      </div>

      {extraFooterContent && (
        <div
          onClick={(e) => e.stopPropagation()}
          className="pt-2.5 border-t border-black/[0.07]"
        >
          {extraFooterContent}
        </div>
      )}
    </article>
  );
}
