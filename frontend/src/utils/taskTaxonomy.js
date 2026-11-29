/**
 * Taxonomie canonique orthogonale des tâches SCI Hellenvilliers (DRY) :
 * - URGENCE    : à quel point faut-il agir vite ? (pilote uniquement le système d'avance & le tri par urgence)
 * - DIFFICULTÉ : à quel point la tâche est pesante pour celui qui s'en charge ? (pilote uniquement les points 1/2/3/5/8)
 * - PRÉSENCE   : sur place (domaine) vs à distance
 */

function stripAccentsLower(val) {
  return String(val || '')
    .trim()
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '');
}

export const URGENCY_OPTIONS = [
  {
    value: 'Immédiate',
    label: 'Immédiate — Action au plus vite',
    shortLabel: 'Immédiate',
    badgeLabel: 'Urgence : Immédiate',
    hint: 'Attribuée dès la prochaine venue confirmée (ou sur place maintenant)',
    icon: 'local_fire_department',
    badgeClass: 'bg-rose-100 text-rose-900 border border-rose-300 dark:bg-rose-950/60 dark:text-rose-200 dark:border-rose-800',
    dotClass: 'bg-rose-600',
    rank: 4,
  },
  {
    value: 'Rapide',
    label: 'Rapide — Dans les prochaines semaines',
    shortLabel: 'Rapide',
    badgeLabel: 'Urgence : Rapide',
    hint: 'Attribuée si une venue confirmée a lieu sous 30 jours',
    icon: 'bolt',
    badgeClass: 'bg-amber-100 text-amber-950 border border-amber-300 dark:bg-amber-950/60 dark:text-amber-200 dark:border-amber-800',
    dotClass: 'bg-amber-600',
    rank: 3,
  },
  {
    value: 'Normale',
    label: 'Normale — Sans précipitation',
    shortLabel: 'Normale',
    badgeLabel: 'Urgence : Normale',
    hint: 'Attribuée uniquement si une venue a lieu sous 14 jours, sinon vivier sur place',
    icon: 'schedule',
    badgeClass: 'bg-sage-soft text-forest-deep border border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-200 dark:border-emerald-800',
    dotClass: 'bg-secondary',
    rank: 2,
  },
  {
    value: 'Sans urgence',
    label: "Sans urgence — Quand l'occasion se présente",
    shortLabel: 'Sans urgence',
    badgeLabel: 'Sans urgence',
    hint: "Vivier volontaire pur sur /sejour (jamais forcée tant que l'échéance est lointaine)",
    icon: 'event_available',
    badgeClass: 'bg-slate-100 text-slate-700 border border-slate-300 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700',
    dotClass: 'bg-slate-400',
    rank: 1,
  },
];

export const URGENCY_LEVELS = URGENCY_OPTIONS.map((u) => u.value);

export const DIFFICULTY_OPTIONS = [
  {
    value: 'Très facile',
    label: 'Très facile (1 pt)',
    shortLabel: 'Très facile',
    points: 1,
    hint: 'Quelques minutes, geste rapide ou simple coup de fil',
    badgeClass: 'bg-slate-100 text-slate-700 border border-slate-200 dark:bg-slate-800 dark:text-slate-200 dark:border-slate-700',
  },
  {
    value: 'Facile',
    label: 'Facile (2 pts)',
    shortLabel: 'Facile',
    points: 2,
    hint: 'Petite intervention simple ou démarche courte',
    badgeClass: 'bg-sky-50 text-sky-900 border border-sky-200 dark:bg-sky-950/50 dark:text-sky-200 dark:border-sky-800',
  },
  {
    value: 'Moyenne',
    label: 'Moyenne (3 pts)',
    shortLabel: 'Moyenne',
    points: 3,
    hint: 'Mission standard, coordination ou petit bricolage',
    badgeClass: 'bg-indigo-50 text-indigo-900 border border-indigo-200 dark:bg-indigo-950/50 dark:text-indigo-200 dark:border-indigo-800',
  },
  {
    value: 'Difficile',
    label: 'Difficile (5 pts)',
    shortLabel: 'Difficile',
    points: 5,
    hint: 'Chantier conséquent, plusieurs échanges ou suivi technique',
    badgeClass: 'bg-purple-50 text-purple-900 border border-purple-200 dark:bg-purple-950/50 dark:text-purple-200 dark:border-purple-800',
  },
  {
    value: 'Très difficile',
    label: 'Très difficile (8 pts)',
    shortLabel: 'Très difficile',
    points: 8,
    hint: 'Gros dossier lourd, complexe ou très exigeant',
    badgeClass: 'bg-fuchsia-50 text-fuchsia-950 border border-fuchsia-300 dark:bg-fuchsia-950/50 dark:text-fuchsia-200 dark:border-fuchsia-800',
  },
];

export const DIFFICULTY_LEVELS = DIFFICULTY_OPTIONS.map((d) => d.value);

export function normalizeUrgency(raw) {
  const clean = stripAccentsLower(raw);
  if (!clean) return 'Normale';
  if (['immediate', 'critique', 'urgent', 'urgente', 'tres urgente'].includes(clean)) {
    return 'Immédiate';
  }
  if (['rapide', 'haute', 'high', 'elevee', 'importante', 'prioritaire'].includes(clean)) {
    return 'Rapide';
  }
  if (['sans urgence', 'planifie', 'planifiee', 'basse', 'low', 'faible', 'aucune'].includes(clean)) {
    return 'Sans urgence';
  }
  return 'Normale';
}

export function getUrgencyMeta(raw) {
  const canonical = normalizeUrgency(raw);
  return URGENCY_OPTIONS.find((u) => u.value === canonical) || URGENCY_OPTIONS[2];
}

export function getUrgencyRank(raw) {
  return getUrgencyMeta(raw).rank;
}

export function normalizeDifficulty(raw) {
  const clean = stripAccentsLower(raw);
  if (!clean) return 'Moyenne';
  if (clean.includes('tres facile') || clean.includes('neglig') || clean === '1') {
    return 'Très facile';
  }
  if (clean.includes('tres difficile') || clean.includes('tres elev') || clean === '8') {
    return 'Très difficile';
  }
  if (clean.includes('facile') || clean.includes('faible') || clean === '2') {
    return 'Facile';
  }
  if (clean.includes('difficile') || clean.includes('elev') || clean.includes('expertise') || clean === '5') {
    return 'Difficile';
  }
  return 'Moyenne';
}

export function getDifficultyPoints(raw, explicitPoints = null) {
  if (explicitPoints !== null && explicitPoints !== undefined && !Number.isNaN(Number(explicitPoints)) && Number(explicitPoints) > 0) {
    return Number(explicitPoints);
  }
  const canonical = normalizeDifficulty(raw);
  const found = DIFFICULTY_OPTIONS.find((d) => d.value === canonical);
  return found ? found.points : 3;
}

export function getDifficultyMeta(raw, explicitPoints = null) {
  const canonical = normalizeDifficulty(raw);
  let found = DIFFICULTY_OPTIONS.find((d) => d.value === canonical) || DIFFICULTY_OPTIONS[2];
  const points = getDifficultyPoints(canonical, explicitPoints);
  if (explicitPoints !== null && explicitPoints !== undefined && points !== found.points) {
    const byPts = DIFFICULTY_OPTIONS.find((d) => d.points === points);
    if (byPts) found = byPts;
  }
  return {
    ...found,
    points,
    badgeLabel: `${found.shortLabel} · ${points} pt${points > 1 ? 's' : ''}`,
  };
}

export function isTaskOnsite(task) {
  if (!task) return true;
  if (task.onsite_presence === false || task.onsite_presence === 0 || task.onsite_presence === 'false') {
    return false;
  }
  return true;
}

export const DEFAULT_COLLECTIVE_MEMBERS = [
  'Henri Jamet',
  'Joséphine Jamet',
  'Hortense Jamet',
  'Marguerite Jamet',
  'Eugénie Jamet',
];

export const TASK_DOMAIN_LABELS = [
  'Artisan & Devis',
  'Bricolage',
  'Administratif',
  'Factures & Banque',
  'Domotique',
  'Jardin & Extérieurs',
  'Piscine',
  'Rangement & Tri',
  'Saisonnier',
];

export function formatPointsFr(val) {
  const num = Number(val);
  if (!Number.isFinite(num)) return '0';
  const rounded = Math.round(num * 100) / 100;
  if (Math.abs(rounded - Math.round(rounded)) < 1e-6) {
    return String(Math.round(rounded));
  }
  return rounded.toFixed(2).replace(/\.?0+$/, '').replace('.', ',');
}

export function getTaskPointsShare(task) {
  const ptsMeta = getTaskPointsMeta(task);
  if (task?.points_share && typeof task.points_share === 'object') {
    return {
      totalPoints: Number(task.points_share.total_points ?? ptsMeta.effectivePoints),
      participantCount: Number(task.points_share.participant_count ?? 0),
      participants: Array.isArray(task.points_share.participants) ? task.points_share.participants : [],
      perMemberShare: Number(task.points_share.per_member_share ?? ptsMeta.effectivePoints),
      shares: task.points_share.shares || {},
    };
  }
  const list = Array.isArray(task?.contributors) && task.contributors.length > 0
    ? task.contributors
    : (Array.isArray(task?.assigned_members) ? task.assigned_members.filter(Boolean) : []);
  const count = list.length;
  const total = ptsMeta.effectivePoints;
  const perMemberShare = count > 0 ? Math.round((total / count) * 100) / 100 : total;
  return {
    totalPoints: total,
    participantCount: count,
    participants: list,
    perMemberShare,
    shares: {},
  };
}

const MARKET_STEP_DAYS = {
  'Immédiate': 2,
  'Rapide': 4,
  'Normale': 7,
  'Sans urgence': 14,
};

/**
 * Retourne true si la tâche est disponible en libre-service dans le Magasin unifié
 * (fonctionne uniformément pour les tâches À DISTANCE et SUR PLACE).
 */
export function isTaskInMarket(task) {
  if (!task) return false;
  if (task.is_in_market === true) return true;
  if (task.is_in_market === false) return false;
  if (task.is_collective) return false;
  const st = String(task.status || '').toUpperCase().trim();
  if (!['EN_COURS', 'A_FAIRE', 'TODO'].includes(st)) return false;
  const hasMembers = Array.isArray(task.assigned_members) && task.assigned_members.filter(Boolean).length > 0;
  return !hasMembers && !task.assignee_id && !task.assignee;
}

export function isTaskInOnsitePool(task) {
  return Boolean(task && isTaskOnsite(task) && isTaskInMarket(task));
}

/**
 * Calcule (ou lit depuis le backend) les points dynamiques d'une tâche du Magasin :
 * - basePoints : points de base selon difficulté (1, 2, 3, 5, 8)
 * - bonusPoints : majoration accumulée pendant l'attente sans preneur (ou figée dans locked_points)
 * - effectivePoints : valeur totale attribuée à l'associé qui réalise la tâche
 */
export function getTaskPointsMeta(task) {
  if (!task) {
    return {
      basePoints: 3,
      bonusPoints: 0,
      effectivePoints: 3,
      daysWaiting: 0,
      nextIncreaseInDays: null,
      stepDays: 7,
      isInMarket: false,
    };
  }
  const basePoints = Number(task.base_points || getDifficultyPoints(task.difficulty || task.complexity, task.charge_points));
  const inMarket = isTaskInMarket(task);
  if (typeof task.effective_points === 'number' && task.effective_points > 0) {
    return {
      basePoints,
      bonusPoints: Math.max(0, Number(task.bonus_points ?? (task.effective_points - basePoints))),
      effectivePoints: Number(task.effective_points),
      daysWaiting: Number(task.days_waiting || 0),
      nextIncreaseInDays: task.next_increase_in_days ?? null,
      stepDays: Number(task.step_days || MARKET_STEP_DAYS[normalizeUrgency(task.urgency || task.priority)] || 7),
      isInMarket: inMarket,
    };
  }
  if (typeof task.locked_points === 'number' && task.locked_points > 0 && !inMarket) {
    const eff = Math.max(basePoints, Number(task.locked_points));
    return {
      basePoints,
      bonusPoints: Math.max(0, eff - basePoints),
      effectivePoints: eff,
      daysWaiting: 0,
      nextIncreaseInDays: null,
      stepDays: MARKET_STEP_DAYS[normalizeUrgency(task.urgency || task.priority)] || 7,
      isInMarket: false,
    };
  }
  if (inMarket) {
    const refStr = task.published_at || task.created_at;
    const refTime = refStr ? new Date(refStr).getTime() : NaN;
    const daysWaiting = Number.isFinite(refTime) ? Math.max(0, Math.floor((Date.now() - refTime) / 86400000)) : 0;
    const stepDays = MARKET_STEP_DAYS[normalizeUrgency(task.urgency || task.priority)] || 7;
    const maxBonus = Math.max(2, basePoints * 2);
    const bonusPoints = Math.min(maxBonus, Math.floor(daysWaiting / stepDays));
    return {
      basePoints,
      bonusPoints,
      effectivePoints: basePoints + bonusPoints,
      daysWaiting,
      nextIncreaseInDays: bonusPoints < maxBonus ? stepDays - (daysWaiting % stepDays) : null,
      stepDays,
      isInMarket: true,
    };
  }
  return {
    basePoints,
    bonusPoints: 0,
    effectivePoints: basePoints,
    daysWaiting: 0,
    nextIncreaseInDays: null,
    stepDays: MARKET_STEP_DAYS[normalizeUrgency(task.urgency || task.priority)] || 7,
    isInMarket: false,
  };
}

function canonicalFirstToken(val) {
  const clean = stripAccentsLower(val);
  if (!clean) return '';
  const tokens = clean.split(/[^a-z0-9]+/).filter(Boolean);
  for (const tok of tokens) {
    if (tok === 'maman' || tok === 'elizabeth' || tok === 'elisabeth') return 'elisabeth';
    if (tok === 'papa' || tok === 'frederic') return 'frederic';
  }
  return tokens[0] || '';
}

export function getCollectiveProgress(task) {
  if (!task || !task.is_collective) {
    return { isCollective: false, doneCount: 0, totalCount: 0, percent: 0, participants: [], completedMembers: [], pendingMembers: [] };
  }
  if (task.collective_progress && typeof task.collective_progress === 'object') {
    const cp = task.collective_progress;
    return {
      isCollective: true,
      doneCount: Number(cp.done_count || 0),
      totalCount: Number(cp.total_count || 0),
      percent: Number(cp.percent || 0),
      participants: Array.isArray(cp.participants) ? cp.participants : [],
      completedMembers: Array.isArray(cp.completed_members) ? cp.completed_members : [],
      pendingMembers: Array.isArray(cp.pending_members) ? cp.pending_members : [],
    };
  }
  const members = Array.isArray(task.assigned_members) && task.assigned_members.length > 0
    ? task.assigned_members
    : DEFAULT_COLLECTIVE_MEMBERS;
  const completions = (task.collective_completions && typeof task.collective_completions === 'object')
    ? task.collective_completions
    : {};
  const keys = Object.keys(completions);
  const participants = members.map((name) => {
    const first = canonicalFirstToken(name);
    const matchKey = keys.find((k) => {
      const kf = canonicalFirstToken(k);
      return stripAccentsLower(k) === stripAccentsLower(name) || (first.length >= 3 && kf === first);
    });
    return {
      name,
      prenom: String(name).split(' ')[0],
      done: Boolean(matchKey),
      completed_at: matchKey ? completions[matchKey] : null,
    };
  });
  const completedMembers = participants.filter((p) => p.done).map((p) => p.name);
  const pendingMembers = participants.filter((p) => !p.done).map((p) => p.name);
  const totalCount = participants.length;
  const doneCount = completedMembers.length;
  return {
    isCollective: true,
    doneCount,
    totalCount,
    percent: totalCount > 0 ? Math.round((doneCount / totalCount) * 100) : 0,
    participants,
    completedMembers,
    pendingMembers,
  };
}

export function isUserCollectiveParticipant(task, currentUser) {
  if (!task || !task.is_collective || !currentUser) return false;
  const prog = getCollectiveProgress(task);
  const uName = typeof currentUser === 'string'
    ? currentUser
    : (currentUser.prenom || currentUser.name || '');
  const uFirst = canonicalFirstToken(uName);
  if (!uFirst) return false;
  return prog.participants.some((p) => {
    const pFirst = canonicalFirstToken(p.name);
    return pFirst === uFirst || stripAccentsLower(p.name).includes(uFirst);
  });
}

export function hasUserDoneCollectivePart(task, currentUser) {
  if (!task || !task.is_collective || !currentUser) return false;
  const prog = getCollectiveProgress(task);
  const uName = typeof currentUser === 'string'
    ? currentUser
    : (currentUser.prenom || currentUser.name || '');
  const uFirst = canonicalFirstToken(uName);
  if (!uFirst) return false;
  return prog.participants.some((p) => {
    const pFirst = canonicalFirstToken(p.name);
    return p.done && (pFirst === uFirst || stripAccentsLower(p.name).includes(uFirst));
  });
}
