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

export const MIN_SCALE_SCORE = 1;
export const MAX_SCALE_SCORE = 10;
export const DEFAULT_SCALE_SCORE = 5;
export const TASK_MICRO_ACTION_POINTS = MIN_SCALE_SCORE / 2;

export function clampScaleScore(raw, fallback = DEFAULT_SCALE_SCORE) {
  if (raw === null || raw === undefined || typeof raw === 'boolean' || raw === '') return fallback;
  const num = Number(String(raw).replace(',', '.'));
  if (!Number.isFinite(num)) return fallback;
  return Math.max(MIN_SCALE_SCORE, Math.min(MAX_SCALE_SCORE, Math.round(num)));
}

export function difficultyScoreToLabel(score) {
  const s = clampScaleScore(score);
  if (s <= 2) return 'Très facile';
  if (s <= 4) return 'Facile';
  if (s <= 6) return 'Moyenne';
  if (s <= 8) return 'Difficile';
  return 'Très difficile';
}

export function urgencyScoreToLabel(score) {
  const s = clampScaleScore(score);
  if (s >= 9) return 'Immédiate';
  if (s >= 6) return 'Rapide';
  if (s >= 3) return 'Normale';
  return 'Sans urgence';
}

export function getTaskDifficultyScore(task) {
  if (!task) return DEFAULT_SCALE_SCORE;
  if (typeof task === 'number') return clampScaleScore(task);
  const direct = task.difficulty_score ?? task.charge_points ?? task.base_points;
  if (direct !== null && direct !== undefined && Number(direct) > 0) {
    return clampScaleScore(direct);
  }
  const lbl = normalizeDifficulty(task.difficulty || task.complexity);
  const map = { 'Très facile': 1, 'Facile': 3, 'Moyenne': 5, 'Difficile': 7, 'Très difficile': 9 };
  return map[lbl] || DEFAULT_SCALE_SCORE;
}

export function getTaskUrgencyScore(task) {
  if (!task) return DEFAULT_SCALE_SCORE;
  if (typeof task === 'number') return clampScaleScore(task);
  if (task.urgency_score !== null && task.urgency_score !== undefined && Number(task.urgency_score) > 0) {
    return clampScaleScore(task.urgency_score);
  }
  const lbl = normalizeUrgency(task.urgency || task.priority);
  const map = { 'Sans urgence': 2, 'Normale': 5, 'Rapide': 7, 'Immédiate': 9 };
  return map[lbl] || DEFAULT_SCALE_SCORE;
}

/**
 * Interpolation chromatique continue 1..10 (palette botanique Carnet de Domaine) :
 * 1..2 sauge douce -> 3..4 vert prairie -> 5..6 ocre/laiton -> 7..8 terre cuite -> 9..10 brique soutenu.
 */
const SCALE_COLOR_STOPS = [
  { hex: '#2B7A5B', softBg: '#E6F2EC', border: '#A8CEBA', text: '#164635' }, // 1
  { hex: '#358458', softBg: '#E8F3EB', border: '#AED2BC', text: '#1B4B34' }, // 2
  { hex: '#498D50', softBg: '#ECF4E9', border: '#B9D7B6', text: '#24522D' }, // 3
  { hex: '#689343', softBg: '#F1F5E7', border: '#C7DAA9', text: '#355421' }, // 4
  { hex: '#8F8B32', softBg: '#F6F3E3', border: '#DAD2A2', text: '#4F4B18' }, // 5
  { hex: '#B17D26', softBg: '#F8EFE0', border: '#E4CA98', text: '#694711' }, // 6
  { hex: '#C46825', softBg: '#F9EAE0', border: '#E8B796', text: '#7A3B12' }, // 7
  { hex: '#C45328', softBg: '#F9E6DF', border: '#E5A894', text: '#802D13' }, // 8
  { hex: '#B43E2B', softBg: '#F8E2DE', border: '#DF9B90', text: '#7B2318' }, // 9
  { hex: '#9D2C28', softBg: '#F6DDDC', border: '#D98E8C', text: '#6D1A18' }, // 10
];

export function getScaleColor(score) {
  const s = clampScaleScore(score);
  return SCALE_COLOR_STOPS[s - 1] || SCALE_COLOR_STOPS[4];
}

/**
 * Teinte élégante de carte tâche (« Carnet de Domaine ») selon l'urgence (1..10)
 * et la difficulté/points (1..10) — plus de vie et de couleur sans jamais être criard.
 */
export function getTaskCardVisualTone(task) {
  const urgency = getTaskUrgencyScore(task);
  const ptsMeta = getTaskPointsMeta(task);
  const pointsNorm = Math.min(10, Math.max(1, Number(ptsMeta.effectivePoints || getTaskDifficultyScore(task))));
  const st = String(task?.status || '').toUpperCase().trim();
  const isClosed = ['DONE', 'TERMINEE', 'TERMINE', 'ARCHIVEE', 'ARCHIVE', 'COMPLETED', 'REJECTED'].includes(st);

  if (isClosed) {
    return {
      cardBg: '#F1EDE4',
      cardHoverBg: '#ECE6DA',
      borderColor: '#D6CEBE',
      railColor: '#7A8D82',
      pillBg: '#E6E1D5',
      pillText: '#4D5750',
      pillBorder: '#CFC6B4',
      urgencyColor: getScaleColor(urgency),
      difficultyColor: getScaleColor(Math.min(10, Math.round(pointsNorm))),
      intensity: 0,
    };
  }

  // Score combiné pondéré : urgence compte pour 55 %, difficulté/points pour 45 %
  const composite = clampScaleScore(Math.round(urgency * 0.55 + pointsNorm * 0.45));
  const uCol = getScaleColor(urgency);
  const dCol = getScaleColor(Math.min(10, Math.round(pointsNorm)));

  if (urgency >= 9 || composite >= 9) {
    return {
      cardBg: '#FBF0EC',
      cardHoverBg: '#F7E5DF',
      borderColor: '#E1B0A2',
      railColor: '#B43E2B',
      pillBg: '#F6DDD7',
      pillText: '#7B2318',
      pillBorder: '#DFA395',
      urgencyColor: uCol,
      difficultyColor: dCol,
      intensity: 4,
    };
  }
  if (urgency >= 7 || composite >= 7) {
    return {
      cardBg: '#FAF2E6',
      cardHoverBg: '#F5E8D5',
      borderColor: '#E0C097',
      railColor: '#C46825',
      pillBg: '#F5E4CB',
      pillText: '#753D12',
      pillBorder: '#DDB784',
      urgencyColor: uCol,
      difficultyColor: dCol,
      intensity: 3,
    };
  }
  if (composite >= 5 || pointsNorm >= 5) {
    return {
      cardBg: '#F2F6EE',
      cardHoverBg: '#E8F0E2',
      borderColor: '#B7CEB6',
      railColor: '#3B7A57',
      pillBg: '#E2EEE0',
      pillText: '#1E4D37',
      pillBorder: '#A9C7A8',
      urgencyColor: uCol,
      difficultyColor: dCol,
      intensity: 2,
    };
  }
  return {
    cardBg: '#EDF5F0',
    cardHoverBg: '#E2EFE7',
    borderColor: '#A9CBB9',
    railColor: '#1B4D3E',
    pillBg: '#DCECE3',
    pillText: '#133A2E',
    pillBorder: '#9EC6B1',
    urgencyColor: uCol,
    difficultyColor: dCol,
    intensity: 1,
  };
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
  const basePoints = Number(task.base_points || task.difficulty_score || getDifficultyPoints(task.difficulty || task.complexity, task.charge_points));
  const urgencyScore = getTaskUrgencyScore(task);
  const inMarket = isTaskInMarket(task);
  const computedStepDays = urgencyScore <= 2 ? 0 : Math.max(2, Math.round(20 / urgencyScore));
  if (typeof task.effective_points === 'number' && task.effective_points > 0) {
    return {
      basePoints,
      urgencyScore,
      bonusPoints: Math.max(0, Number(task.bonus_points ?? (task.effective_points - basePoints))),
      effectivePoints: Number(task.effective_points),
      daysWaiting: Number(task.days_waiting || 0),
      nextIncreaseInDays: task.next_increase_in_days ?? null,
      stepDays: task.step_days !== undefined && task.step_days !== null ? Number(task.step_days) : computedStepDays,
      isInMarket: inMarket,
    };
  }
  if (typeof task.locked_points === 'number' && task.locked_points > 0 && !inMarket) {
    const eff = Math.max(basePoints, Number(task.locked_points));
    return {
      basePoints,
      urgencyScore,
      bonusPoints: Math.max(0, eff - basePoints),
      effectivePoints: eff,
      daysWaiting: 0,
      nextIncreaseInDays: null,
      stepDays: computedStepDays,
      isInMarket: false,
    };
  }
  if (inMarket) {
    const refStr = task.published_at || task.created_at;
    const refTime = refStr ? new Date(refStr).getTime() : NaN;
    const daysWaiting = Number.isFinite(refTime) ? Math.max(0, Math.floor((Date.now() - refTime) / 86400000)) : 0;
    const stepDays = computedStepDays;
    const maxBonus = Math.min(basePoints * 2, MAX_SCALE_SCORE);
    const bonusPoints = stepDays > 0 ? Math.min(maxBonus, Math.floor(daysWaiting / stepDays)) : 0;
    return {
      basePoints,
      urgencyScore,
      bonusPoints,
      effectivePoints: basePoints + bonusPoints,
      daysWaiting,
      nextIncreaseInDays: stepDays > 0 && bonusPoints < maxBonus ? stepDays - (daysWaiting % stepDays) : null,
      stepDays,
      isInMarket: true,
    };
  }
  return {
    basePoints,
    urgencyScore,
    bonusPoints: 0,
    effectivePoints: basePoints,
    daysWaiting: 0,
    nextIncreaseInDays: null,
    stepDays: computedStepDays,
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
