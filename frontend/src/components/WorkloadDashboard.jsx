import React, { useState, useEffect, useMemo } from 'react';
import { createPortal } from 'react-dom';
import {
  Gauge,
  RefreshCw,
  AlertTriangle,
  CheckCircle2,
  Trophy,
  TrendingUp,
  Calendar,
  Sparkles,
  Info,
  Award,
  CheckSquare,
  ChevronRight,
  X
} from 'lucide-react';
import TaskDetailModal from './TaskDetailModal';
import { fetchTasks, fetchReservations, fetchMembersList } from '../api';
import { resolveUserMeta, isTaskAssignedToUser } from '../utils/taskAssignment';
import { hasUserDoneCollectivePart, getTaskPointsMeta, getTaskPointsShare, formatPointsFr, TASK_MICRO_ACTION_POINTS } from '../utils/taskTaxonomy';
import ErrorBoundary from './common/ErrorBoundary';

const ALL_7_MEMBERS = [
  { id: 1, prenom: 'Henri', fullName: 'Henri Jamet', role: 'Coordinateur Général', color: 'from-cyan-500 to-blue-600', badgeColor: 'bg-cyan-50 text-cyan-700 border-cyan-200' },
  { id: 2, prenom: 'Marguerite', fullName: 'Marguerite Jamet', role: 'Membre Associé', color: 'from-purple-500 to-indigo-600', badgeColor: 'bg-purple-50 text-purple-700 border-purple-200' },
  { id: 3, prenom: 'Hortense', fullName: 'Hortense Jamet', role: 'Membre Associé', color: 'from-rose-500 to-pink-600', badgeColor: 'bg-rose-50 text-rose-700 border-rose-200' },
  { id: 4, prenom: 'Joséphine', fullName: 'Joséphine Jamet', role: 'Coordinatrice Adjointe', color: 'from-emerald-500 to-teal-600', badgeColor: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  { id: 5, prenom: 'Eugénie', fullName: 'Eugénie Jamet', role: 'Membre Associé', color: 'from-amber-500 to-orange-600', badgeColor: 'bg-amber-50 text-amber-700 border-amber-200' },
  { id: 6, prenom: 'Frédéric', fullName: 'Frédéric Jamet', role: 'Membre Associé', isExempt: true, color: 'from-blue-500 to-indigo-600', badgeColor: 'bg-blue-50 text-blue-700 border-blue-200' },
  { id: 7, prenom: 'Élisabeth', aliases: ['Maman', 'Elisabeth', 'Elizabeth'], fullName: 'Élisabeth Jamet', role: 'Membre Associé', isExempt: true, color: 'from-teal-500 to-emerald-600', badgeColor: 'bg-teal-50 text-teal-700 border-teal-200' },
];

function isTaskCompleted(task) {
  if (!task) return false;
  const raw = (task.status || '').trim().toUpperCase();
  const normalized = raw.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[_\s-]+/g, '_');
  const completedStatuses = [
    'TERMINE',
    'TERMINEE',
    'VALIDE',
    'VALIDEE',
    'CLOS',
    'CLOTURE',
    'CLOTUREE',
    'COMPLETED',
    'ARCHIVEE',
    'ARCHIVE',
  ];
  return completedStatuses.includes(normalized);
}

function isTaskApprovedBySupervisor(task) {
  if (!task) return false;
  const rawStatus = String(task?.status || '').trim().toUpperCase();
  const normalized = rawStatus.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[_\s-]+/g, '_');
  return normalized !== '' && !['PROPOSED', 'PROPOSEE', 'REJECTED', 'REJETEE', 'BROUILLON', 'DRAFT'].includes(normalized);
}

function isTaskCreatedByUser(task, member) {
  if (!task || !member) return false;
  const creatorRaw = String(task.created_by || task.proposer_name || task.author || task.submitted_by || '').trim();
  if (!creatorRaw) return false;

  const creatorNorm = creatorRaw.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  const prenomNorm = (member.prenom || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  const fullNameNorm = (member.fullName || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');

  if (creatorNorm === prenomNorm || creatorNorm === fullNameNorm) return true;
  if (prenomNorm && creatorNorm.includes(prenomNorm)) return true;

  if (Array.isArray(member.aliases)) {
    for (const alias of member.aliases) {
      const aliasNorm = alias.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
      if (creatorNorm.includes(aliasNorm)) return true;
    }
  }

  return false;
}

const PERIOD_OPTIONS = [
  { id: 'all', label: 'Tout' },
  { id: '1_year', label: 'Dernière année' },
  { id: '3_months', label: 'Derniers 3 mois' },
];

function WorkloadDashboardInner({ currentUser, period: propPeriod = 'all' }) {
  const [realTasks, setRealTasks] = useState([]);
  const [reservations, setReservations] = useState([]);
  const [membersMeta, setMembersMeta] = useState([]);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState(null);
  const [selectedTask, setSelectedTask] = useState(null);
  const [activityModal, setActivityModal] = useState(null); // { memberPrenom: string, tab: 'assigned' | 'created' }
  const [selectedPeriod, setSelectedPeriod] = useState(propPeriod);

  const selectedPeriodOption = PERIOD_OPTIONS.find((opt) => opt.id === selectedPeriod) || PERIOD_OPTIONS[0];
  const selectedPeriodLabel = selectedPeriodOption.label;

  // Synchronisation avec la prop period si elle change
  useEffect(() => {
    if (propPeriod) {
      setSelectedPeriod(propPeriod);
    }
  }, [propPeriod]);

  const loadData = async () => {
    try {
      setLoading(true);
      setErrorMsg(null);

      const [tasksRes, resDataRes, membersRes] = await Promise.allSettled([
        fetchTasks(),
        fetchReservations({ include_past: true }),
        fetchMembersList(),
      ]);

      if (tasksRes.status === 'fulfilled' && Array.isArray(tasksRes.value)) {
        setRealTasks(tasksRes.value);
      } else if (tasksRes.status === 'rejected') {
        throw tasksRes.reason || new Error('Erreur de chargement des tâches');
      }

      if (resDataRes.status === 'fulfilled' && Array.isArray(resDataRes.value)) {
        setReservations(resDataRes.value);
      }
      if (membersRes.status === 'fulfilled' && Array.isArray(membersRes.value)) {
        setMembersMeta(membersRes.value);
      }
    } catch (err) {
      console.error('Workload API error:', err);
      setErrorMsg(err.message || String(err) || 'Impossible de charger les données statistiques');
      setRealTasks([]);
      setReservations([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  useEffect(() => {
    if (!activityModal) return;
    const handleEsc = (e) => {
      if (e.key === 'Escape' && !selectedTask) {
        setActivityModal(null);
      }
    };
    window.addEventListener('keydown', handleEsc);
    return () => window.removeEventListener('keydown', handleEsc);
  }, [activityModal, selectedTask]);

  // Calcul dynamique 100% réel des scores et du ratio gamifié d'implication selon la période sélectionnée
  const processedMembers = useMemo(() => {
    const daysByMember = {};
    ALL_7_MEMBERS.forEach((m) => {
      daysByMember[m.prenom] = 0;
    });

    const now = new Date();
    const oneYearAgo = new Date(now.getTime() - 365 * 24 * 60 * 60 * 1000);
    const threeMonthsAgo = new Date(now.getTime() - 90 * 24 * 60 * 60 * 1000);

    const filteredRes = (reservations || []).filter((r) => {
      const st = (r.status || '').toLowerCase();
      if (!['confirmée', 'confirmee', 'demande en attente'].includes(st)) {
        return false;
      }
      if (!r.start_date) return false;
      if (selectedPeriod === 'all') return true;
      const startDate = new Date(r.start_date);
      const endDate = r.end_date ? new Date(r.end_date) : startDate;
      if (selectedPeriod === '1_year') return endDate >= oneYearAgo;
      if (selectedPeriod === '3_months') return endDate >= threeMonthsAgo;
      return true;
    });

    filteredRes.forEach((r) => {
      const d1 = new Date(r.start_date);
      const d2 = new Date(r.end_date || r.start_date);
      const diffDays = Math.max(1, Math.round((d2 - d1) / (1000 * 60 * 60 * 24)) + 1);
      const rUser = (r.user_name || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
      const notesRaw = String(r.notes || '');
      const membersMatch = notesRaw.match(/\[Membres\s*:\s*([^\]]+)\]/i);
      const rMembersBlob = membersMatch
        ? membersMatch[1].toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
        : '';
      const combined = `${rUser} ${rMembersBlob}`;
      ALL_7_MEMBERS.forEach((m) => {
        const pNorm = m.prenom.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
        if (combined.includes(pNorm) || (m.aliases && m.aliases.some((al) => combined.includes(al.toLowerCase())))) {
          daysByMember[m.prenom] += diffDays;
        }
      });
    });

    const list = ALL_7_MEMBERS.map((member) => {
      const userMeta = resolveUserMeta({
        id: member.id,
        prenom: member.prenom,
        name: member.fullName,
      });

      const normToken = (str) =>
        String(str || '')
          .toLowerCase()
          .normalize('NFD')
          .replace(/[\u0300-\u036f]/g, '')
          .trim();
      const targetTokens = [
        normToken(member.prenom),
        ...(Array.isArray(member.aliases) ? member.aliases.map(normToken) : []),
      ].filter(Boolean);
      const dbMember = membersMeta.find((dbm) => {
        const dbPrenom = normToken(dbm.prenom);
        const dbName = normToken(dbm.name);
        return targetTokens.some(
          (tok) => dbPrenom === tok || dbName === tok || (tok.length >= 4 && (dbPrenom.includes(tok) || dbName.includes(tok)))
        );
      });
      const dynamicIsExempt = dbMember && dbMember.include_in_leaderboard !== undefined && dbMember.include_in_leaderboard !== null
        ? !Boolean(dbMember.include_in_leaderboard)
        : Boolean(member.isExempt);

      // Tâches réelles associées
      const memberTasks = realTasks.filter((t) => isTaskAssignedToUser(t, userMeta));

      // Tâches réelles complétées / validées (individuelles terminées + parts collectives validées)
      const completedIndividualTasks = realTasks.filter((t) => {
        if (t.is_collective || !isTaskCompleted(t)) return false;
        const contribs = Array.isArray(t.contributors) && t.contributors.length > 0 ? t.contributors : null;
        if (contribs) {
          return isTaskAssignedToUser({ ...t, assigned_members: contribs, assignee: null, assignee_id: null }, userMeta);
        }
        return isTaskAssignedToUser(t, userMeta);
      });
      const completedCollectiveTasks = realTasks.filter(
        (t) => Boolean(t.is_collective) && hasUserDoneCollectivePart(t, userMeta)
      );
      const completedTasks = [...completedIndividualTasks, ...completedCollectiveTasks];

      // Tâches réelles créées par le membre + revues coordinateur (même barème TASK_MICRO_ACTION_POINTS = 0,5 pt)
      const createdApprovedTasks = realTasks.filter(
        (t) => isTaskCreatedByUser(t, member) && isTaskApprovedBySupervisor(t)
      );
      const reviewedTasks = realTasks.filter((t) => {
        const reviewer = String(t.reviewed_by || '').trim().toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
        if (!reviewer) return false;
        const pNorm = normToken(member.prenom);
        return reviewer === pNorm || reviewer.includes(pNorm);
      });

      // Points décimaux réels réalisés (tâches complétées + 0,5 pt/création + 0,5 pt/revue coordinateur)
      const indivPts = completedIndividualTasks.reduce((acc, t) => acc + Number(getTaskPointsShare(t).perMemberShare || 0), 0);
      const collPts = completedCollectiveTasks.reduce((acc, t) => acc + Number(getTaskPointsMeta(t).basePoints || 0), 0);
      const createdPts = createdApprovedTasks.length * TASK_MICRO_ACTION_POINTS;
      const reviewedPts = reviewedTasks.length * TASK_MICRO_ACTION_POINTS;
      const charge_points_completed = Math.round((indivPts + collPts + createdPts + reviewedPts) * 100) / 100;

      // 1. Score d'utilisation / occupation (jours réels passés au domaine)
      const score_usage = daysByMember[member.prenom] || 0;

      // 2. Score de missions / tâches encaissées (aligné sur les points réels)
      const created_bonus_count = createdApprovedTasks.length;
      const reviewed_bonus_count = reviewedTasks.length;
      const score_taches = charge_points_completed;

      // 3. Algorithme d'équilibre participatif :
      // ratio = (score_taches + 0.5) / (score_usage + 0.5)
      // Robustesse sans division par zéro.
      const ratio = (score_taches + 0.5) / (score_usage + 0.5);

      return {
        ...member,
        isExempt: dynamicIsExempt,
        score_usage,
        score_taches,
        charge_points_completed,
        ratio,
        memberTasks,
        completedTasks,
        createdApprovedTasks,
        created_bonus_count,
        reviewed_bonus_count,
      };
    });

    // Séparer les 5 enfants actifs par défaut des parents en participation facultative (Élisabeth & Frédéric)
    const activeList = list.filter((m) => !m.isExempt);
    const exemptList = list.filter((m) => m.isExempt);

    // Détection d'égalité globale parmi les participants actifs
    const allEqual = activeList.length > 0 && activeList.every(
      (m) => Math.abs(m.ratio - activeList[0].ratio) < 0.001 &&
             m.score_taches === activeList[0].score_taches &&
             m.score_usage === activeList[0].score_usage
    );

    if (allEqual) {
      activeList.sort((a, b) => a.prenom.localeCompare(b.prenom));
    } else {
      activeList.sort((a, b) => {
        if (Math.abs(b.ratio - a.ratio) > 0.001) {
          return b.ratio - a.ratio;
        }
        if (b.score_taches !== a.score_taches) {
          return b.score_taches - a.score_taches;
        }
        if (a.score_usage !== b.score_usage) {
          return a.score_usage - b.score_usage;
        }
        return a.prenom.localeCompare(b.prenom);
      });
    }

    return [
      ...activeList.map((m, idx) => ({ ...m, activeRank: allEqual ? null : idx + 1 })),
      ...exemptList.map((m) => ({ ...m, activeRank: null })),
    ];
  }, [selectedPeriod, reservations, realTasks, membersMeta]);

  // Échelles max pour les barres de progression
  const maxUsage = useMemo(() => {
    const max = Math.max(...processedMembers.map((m) => m.score_usage), 0);
    return max > 0 ? max : 14;
  }, [processedMembers]);

  const maxTasks = useMemo(() => {
    const max = Math.max(...processedMembers.map((m) => m.score_taches), 0);
    return max > 0 ? max : 5;
  }, [processedMembers]);

  return (
    <div className="bg-white border border-slate-200 rounded-3xl p-6 sm:p-8 shadow-sm space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-slate-100 pb-4">
        <div className="flex items-center space-x-3">
          <div className="p-3 rounded-2xl bg-indigo-50 text-indigo-600 border border-indigo-200">
            <Trophy className="h-6 w-6 text-amber-500" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-lg font-extrabold text-slate-900">
                Équilibre &amp; Participation des Associés
              </h2>
            </div>
            <p className="text-xs text-slate-500">
              Indicateur d'entraide : équilibre des missions accomplies et de la présence au domaine
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2 self-start sm:self-auto">
          {/* Période moderne (Annotation 9) */}
          <div className="flex items-center bg-slate-100 p-1 rounded-xl border border-slate-200 text-xs font-semibold text-slate-700">
            {PERIOD_OPTIONS.map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => setSelectedPeriod(opt.id)}
                className={`px-2.5 py-1 rounded-lg transition-all cursor-pointer ${
                  selectedPeriod === opt.id
                    ? 'bg-white text-indigo-700 font-black shadow-xs'
                    : 'text-slate-500 hover:text-slate-900'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <button
            onClick={loadData}
            className="flex items-center space-x-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold bg-slate-100 hover:bg-slate-200 text-slate-700 transition shrink-0 cursor-pointer"
            title="Rafraîchir les jauges et le classement"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span className="hidden sm:inline">Actualiser</span>
          </button>
        </div>
      </div>

      {/* Explanatory Rule Banner */}
      <div className="p-3.5 sm:p-4 rounded-2xl bg-gradient-to-r from-amber-50/80 via-indigo-50/50 to-emerald-50/80 border border-amber-200/70 text-slate-700 text-xs flex items-start gap-3 shadow-2xs">
        <Sparkles className="w-5 h-5 text-amber-600 shrink-0 mt-0.5" />
        <div className="leading-relaxed flex-1">
          <strong className="text-slate-900 font-bold">Équilibre de participation :</strong>{' '}
          Plus vous accomplissez de missions ou préparez des tâches validées par rapport à vos séjours, plus votre indice est élevé. Cet indicateur valorise les contributions de chacun dans un esprit d'entraide familiale.
          <details className="mt-1.5 text-[11px] text-slate-500 cursor-pointer group">
            <summary className="inline-flex items-center gap-1 font-semibold text-indigo-700 hover:text-indigo-900 select-none">
              <Info className="w-3.5 h-3.5 inline shrink-0" />
              Comment est-ce calculé ?
            </summary>
            <p className="mt-1 pl-4 border-l-2 border-indigo-200 text-slate-600">
              Formule de calcul : <span className="font-mono font-semibold text-indigo-900">(points des missions réalisées + bonus créations &amp; revues + 0,5) / (jours de présence + 0,5)</span>. Chaque tâche terminée crédite sa valeur en points (partagée uniformément en cas de co-validation), et chaque tâche créée validée ou revue coordinateur donne un bonus de +{formatPointsFr(TASK_MICRO_ACTION_POINTS)} pt. L&apos;ajout de 0,5 garantit un départ équitable sans division par zéro.
            </p>
          </details>
        </div>
      </div>

      {/* Prominent Red Alert Card on API Failure */}
      {errorMsg ? (
        <div className="p-6 rounded-3xl bg-rose-50 border-2 border-rose-500 text-rose-900 shadow-md animate-in fade-in duration-200">
          <div className="flex items-start space-x-4">
            <div className="p-3 bg-rose-600 text-white rounded-2xl shrink-0">
              <AlertTriangle className="h-7 w-7" />
            </div>
            <div className="flex-1">
              <h3 className="text-lg font-black text-rose-950 flex items-center gap-2">
                <span>⚠️ Erreur de lecture des statistiques en base</span>
              </h3>
              <p className="text-xs text-rose-700 font-bold mt-1">
                Échec de connexion ou de calcul des réservations / tâches réelles. Zéro donnée factice inventée.
              </p>
              <div className="mt-3 p-3 bg-rose-100/90 border border-rose-300 rounded-xl font-mono text-xs text-rose-950 break-all">
                <strong>Raw error trace :</strong> {errorMsg}
              </div>
              <div className="mt-4 flex items-center space-x-3">
                <button
                  onClick={loadData}
                  disabled={loading}
                  className="px-5 py-2.5 bg-rose-600 hover:bg-rose-700 text-white font-extrabold text-xs rounded-xl shadow transition flex items-center space-x-2 cursor-pointer"
                >
                  <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
                  <span>Réessayer la synchronisation</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : (
        <>
          {/* Members List sorted descending by implication ratio */}
          <div className="space-y-4 pt-1">
            {(() => {
              const activeOnly = processedMembers.filter((m) => !m.isExempt);
              const allEqual = activeOnly.length > 0 && activeOnly.every(
                (m) => Math.abs(m.ratio - activeOnly[0].ratio) < 0.001 &&
                       m.score_taches === activeOnly[0].score_taches &&
                       m.score_usage === activeOnly[0].score_usage
              );

              return processedMembers.map((member) => {
                const isExempt = Boolean(member.isExempt);
                const rankNum = member.activeRank;
                const isFirst = !isExempt && !allEqual && rankNum === 1;
                const isSecond = !isExempt && !allEqual && rankNum === 2;
                const isThird = !isExempt && !allEqual && rankNum === 3;

                const medal = isExempt || allEqual ? null : isFirst ? '🥇' : isSecond ? '🥈' : isThird ? '🥉' : null;
                const rankLabel = isExempt
                  ? 'Facultatif · sans relance'
                  : allEqual
                  ? 'Ex-æquo'
                  : isFirst
                  ? '#1 Premier contributeur'
                  : isSecond
                  ? '#2'
                  : isThird
                  ? '#3'
                  : `#${rankNum}`;

                const pctUsage = member.score_usage > 0
                  ? Math.min(100, Math.round((member.score_usage / maxUsage) * 100))
                  : 0;

                const pctTasks = member.score_taches > 0
                  ? Math.min(100, Math.round((member.score_taches / maxTasks) * 100))
                  : 0;

                return (
                  <div
                    key={member.prenom}
                    className={`p-4 sm:p-5 rounded-2xl border transition-all shadow-xs ${
                      isFirst
                        ? 'bg-gradient-to-r from-amber-50/70 via-white to-amber-50/30 border-amber-300 ring-2 ring-amber-400/20 shadow-sm'
                        : 'bg-slate-50/80 border-slate-200/80 hover:border-indigo-300'
                    }`}
                  >
                    {/* Member Card Header */}
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-slate-200/60">
                      <div className="flex items-center space-x-3">
                        <div className="relative shrink-0">
                          <div
                            className={`w-11 h-11 rounded-2xl bg-gradient-to-br ${member.color} text-white flex items-center justify-center font-black text-sm shadow-sm`}
                          >
                            {member.prenom[0]}
                          </div>
                          {medal && (
                            <span
                              className="absolute -top-1.5 -right-1.5 text-base drop-shadow-xs"
                              title={`Podium ${rankLabel}`}
                            >
                              {medal}
                            </span>
                          )}
                        </div>

                        <div>
                          <div className="flex items-center gap-2">
                            <h4 className="text-sm font-extrabold text-slate-900">{member.fullName}</h4>
                            <span
                              className={`text-[10px] font-black px-2 py-0.5 rounded-full border ${
                                isFirst
                                  ? 'bg-amber-100 text-amber-900 border-amber-300'
                                  : 'bg-slate-200 text-slate-700 border-slate-300'
                              }`}
                            >
                              {rankLabel}
                            </span>
                          </div>
                          <p className="text-[11px] text-slate-500 font-medium">
                            {member.role}
                          </p>
                        </div>
                      </div>

                      {/* Implication Ratio Badge */}
                      <div className="flex items-center gap-2 self-start sm:self-auto">
                        <div className="text-right">
                          <div className="flex items-center gap-1.5 justify-end flex-wrap">
                            <span className="text-xs font-mono font-bold px-2 py-0.5 rounded-xl bg-amber-50 text-amber-900 border border-amber-200">
                              {formatPointsFr(member.charge_points_completed || 0)} pt{Number(member.charge_points_completed || 0) > 1 ? 's' : ''}
                            </span>
                            <span className="text-[11px] font-bold text-slate-500 uppercase tracking-wider">
                              Indice :
                            </span>
                            <span
                              className={`text-sm sm:text-base font-black px-2 py-0.5 rounded-xl border ${
                                member.ratio >= 2.0
                                  ? 'bg-emerald-100 text-emerald-900 border-emerald-300'
                                  : member.ratio >= 1.0
                                  ? 'bg-indigo-100 text-indigo-900 border-indigo-300'
                                  : 'bg-slate-100 text-slate-800 border-slate-200'
                              }`}
                              title={`Indice calculé : (${member.score_taches} + 0,5) / (${member.score_usage} + 0,5) selon les missions et séjours`}
                            >
                              {member.ratio.toFixed(2)}
                            </span>
                          </div>
                          {isFirst && (
                            <span className="text-[10px] font-extrabold text-amber-700 block">
                              ✨ Première contribution
                            </span>
                          )}
                        </div>
                      </div>
                    </div>

                  {/* DOUBLE BARRES DISTINCTES ET ÉLÉGANTES (Annotation 10) */}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-3">
                    {/* BARRE 1 : SCORE D'UTILISATION / OCCUPATION */}
                    <div className="p-3 bg-white rounded-xl border border-slate-200/80 space-y-1.5 shadow-2xs">
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-bold text-slate-600 flex items-center gap-1.5">
                          <Calendar className="w-3.5 h-3.5 text-indigo-500" />
                          <span>1. Présence au domaine :</span>
                        </span>
                        <span className="font-black text-indigo-950 font-mono">
                          {member.score_usage} {member.score_usage > 1 ? 'jours' : 'jour'}
                        </span>
                      </div>

                      <div className="w-full h-2.5 rounded-full bg-slate-100 overflow-hidden shadow-inner">
                        <div
                          style={{ width: `${pctUsage}%` }}
                          className="h-full bg-gradient-to-r from-indigo-500 to-blue-600 transition-all duration-500 rounded-full"
                          title={`${member.score_usage} jours d'occupation (${pctUsage}% du max)`}
                        ></div>
                      </div>

                      <div className="flex justify-between items-center text-[10px] text-slate-400">
                        <span>Présence au domaine ({selectedPeriodLabel})</span>
                        <span>{pctUsage}% du max</span>
                      </div>
                    </div>

                    {/* BARRE 2 : SCORE DE MISSIONS / TÂCHES ENCAISSÉES */}
                    <div className="p-3 bg-white rounded-xl border border-slate-200/80 space-y-1.5 shadow-2xs">
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-bold text-slate-600 flex items-center gap-1.5">
                          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                          <span>2. Missions &amp; Tâches encaissées :</span>
                        </span>
                        <span className="font-black text-emerald-900 font-mono">
                          {formatPointsFr(member.score_taches)} {Number(member.score_taches) > 1 ? 'pts' : 'pt'}
                        </span>
                      </div>

                      <div className="w-full h-2.5 rounded-full bg-slate-100 overflow-hidden shadow-inner">
                        <div
                          style={{ width: `${pctTasks}%` }}
                          className="h-full bg-gradient-to-r from-emerald-500 to-teal-500 transition-all duration-500 rounded-full"
                          title={`${formatPointsFr(member.score_taches)} pts cumulés (${pctTasks}% du max)`}
                        ></div>
                      </div>

                      <div className="flex justify-between items-center text-[10px] text-slate-400">
                        <span>
                          {member.completedTasks.length} réalisée{member.completedTasks.length > 1 ? 's' : ''}
                          {member.createdApprovedTasks?.length > 0 && (
                            <strong className="text-emerald-700 ml-1">
                              + {member.createdApprovedTasks.length} créée{member.createdApprovedTasks.length > 1 ? 's' : ''} &amp; validée{member.createdApprovedTasks.length > 1 ? 's' : ''}
                            </strong>
                          )}
                        </span>
                        <span>{pctTasks}% du max</span>
                      </div>
                    </div>
                  </div>

                  {/* Aperçus compacts cliquables (détail complet dans une modale dédiée) */}
                  {(() => {
                    const assignedPreview = member.memberTasks.slice(0, 2);
                    const assignedMore = Math.max(0, member.memberTasks.length - assignedPreview.length);
                    const createdList = member.createdApprovedTasks || [];
                    const createdPreview = createdList.slice(0, 2);
                    const createdMore = Math.max(0, createdList.length - createdPreview.length);
                    const createdBonusPts = Math.round(createdList.length * TASK_MICRO_ACTION_POINTS * 100) / 100;

                    return (
                      <div className="pt-3 mt-1 border-t border-slate-200/70 grid grid-cols-1 md:grid-cols-2 gap-2.5">
                        {/* Aperçu Missions assignées */}
                        <button
                          type="button"
                          onClick={() => setActivityModal({ memberPrenom: member.prenom, tab: 'assigned' })}
                          className="group text-left p-3 rounded-[10px] bg-[#FCFBF8] hover:bg-[#F6F2EA] border border-[#DDD5C7] hover:border-[#B9AD98] transition-colors cursor-pointer flex flex-col gap-1.5"
                          title={`Consulter les ${member.memberTasks.length} mission(s) assignée(s) à ${member.prenom}`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-[11px] font-bold text-[#1C2320] uppercase tracking-wider flex items-center gap-1.5">
                              <CheckSquare className="w-3.5 h-3.5 text-[#35586C]" />
                              <span>Missions assignées ({member.memberTasks.length})</span>
                            </span>
                            <span className="inline-flex items-center gap-0.5 text-[11px] font-semibold text-[#1E4D3E] group-hover:underline shrink-0">
                              <span>{member.memberTasks.length > 0 ? 'Consulter' : 'Détail'}</span>
                              <ChevronRight className="w-3.5 h-3.5" />
                            </span>
                          </div>

                          {assignedPreview.length === 0 ? (
                            <span className="text-[11px] text-[#7A827B] italic">
                              Aucune mission assignée
                            </span>
                          ) : (
                            <div className="flex flex-wrap items-center gap-1.5 min-w-0">
                              {assignedPreview.map((task) => {
                                const completed = isTaskCompleted(task);
                                return (
                                  <span
                                    key={task.id}
                                    className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-[6px] text-[11px] font-medium bg-white border border-[#DDD5C7] text-[#1C2320] max-w-full"
                                  >
                                    <span
                                      className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                                        completed ? 'bg-[#1E4D3E]' : 'bg-[#35586C]'
                                      }`}
                                    />
                                    <span className="truncate max-w-[180px] sm:max-w-[210px]">{task.title}</span>
                                  </span>
                                );
                              })}
                              {assignedMore > 0 && (
                                <span className="text-[11px] font-mono font-semibold text-[#535B55] px-1.5 py-0.5 rounded-[6px] bg-[#EDE7DB]">
                                  +{assignedMore} autre{assignedMore > 1 ? 's' : ''}
                                </span>
                              )}
                            </div>
                          )}
                        </button>

                        {/* Aperçu Créées & validées */}
                        <button
                          type="button"
                          onClick={() => setActivityModal({ memberPrenom: member.prenom, tab: 'created' })}
                          className="group text-left p-3 rounded-[10px] bg-[#FCFBF8] hover:bg-[#F6F2EA] border border-[#DDD5C7] hover:border-[#B9AD98] transition-colors cursor-pointer flex flex-col gap-1.5"
                          title={`Consulter les ${createdList.length} tâche(s) créée(s) & validée(s) par ${member.prenom}`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-[11px] font-bold text-[#1E4D3E] uppercase tracking-wider flex items-center gap-1.5">
                              <Sparkles className="w-3.5 h-3.5 text-[#9A7026]" />
                              <span>
                                Créées &amp; validées ({createdList.length}
                                {createdBonusPts > 0 ? ` · +${formatPointsFr(createdBonusPts)} pt${createdBonusPts > 1 ? 's' : ''}` : ''})
                              </span>
                            </span>
                            <span className="inline-flex items-center gap-0.5 text-[11px] font-semibold text-[#1E4D3E] group-hover:underline shrink-0">
                              <span>{createdList.length > 0 ? 'Consulter' : 'Détail'}</span>
                              <ChevronRight className="w-3.5 h-3.5" />
                            </span>
                          </div>

                          {createdPreview.length === 0 ? (
                            <span className="text-[11px] text-[#7A827B] italic">
                              Aucune tâche créée
                            </span>
                          ) : (
                            <div className="flex flex-wrap items-center gap-1.5 min-w-0">
                              {createdPreview.map((task) => {
                                const completed = isTaskCompleted(task);
                                return (
                                  <span
                                    key={`prev-created-${task.id}`}
                                    className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-[6px] text-[11px] font-medium bg-[#E6EFEA]/70 border border-[#C6DCD0] text-[#1C2320] max-w-full"
                                  >
                                    <span
                                      className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                                        completed ? 'bg-[#1E4D3E]' : 'bg-[#9A7026]'
                                      }`}
                                    />
                                    <span className="truncate max-w-[180px] sm:max-w-[210px]">{task.title}</span>
                                  </span>
                                );
                              })}
                              {createdMore > 0 && (
                                <span className="text-[11px] font-mono font-semibold text-[#1E4D3E] px-1.5 py-0.5 rounded-[6px] bg-[#E6EFEA]">
                                  +{createdMore} autre{createdMore > 1 ? 's' : ''}
                                </span>
                              )}
                            </div>
                          )}
                        </button>
                      </div>
                    );
                  })()}
                </div>
              );
            });
          })()}
          </div>
        </>
      )}

      {/* Modale / Tiroir consultable au clic pour les missions assignées & tâches créées d'un associé */}
      {activityModal && (() => {
        const activeMember = processedMembers.find((m) => m.prenom === activityModal.memberPrenom);
        if (!activeMember) return null;
        const activeTab = activityModal.tab || 'assigned';
        const assignedList = activeMember.memberTasks || [];
        const createdList = activeMember.createdApprovedTasks || [];
        const itemsToDisplay = activeTab === 'created' ? createdList : assignedList;

        const modalNode = (
          <div
            className="fixed inset-0 z-[75] bg-[#14201B]/45 backdrop-blur-[2px] flex items-end sm:items-center justify-center p-0 sm:p-4"
            onClick={() => setActivityModal(null)}
          >
            <div
              role="dialog"
              aria-modal="true"
              aria-labelledby="member-activity-modal-title"
              onClick={(e) => e.stopPropagation()}
              className="w-full max-w-2xl max-h-[85vh] bg-[#FCFBF8] border border-[#DDD5C7] rounded-t-[14px] sm:rounded-[10px] shadow-xl flex flex-col overflow-hidden"
            >
              {/* En-tête éditorial sobre */}
              <div className="px-5 py-4 border-b border-[#DDD5C7] flex items-start justify-between gap-3 bg-[#F6F2EA]/70">
                <div className="min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <h3
                      id="member-activity-modal-title"
                      className="font-serif text-lg font-semibold text-[#1C2320] leading-tight"
                    >
                      Activité de {activeMember.fullName}
                    </h3>
                    <span className="text-xs font-mono font-semibold px-2 py-0.5 rounded-[6px] bg-[#F6EFE0] text-[#9A7026] border border-[#E5D3AB]">
                      {formatPointsFr(activeMember.charge_points_completed || 0)} pt{Number(activeMember.charge_points_completed || 0) > 1 ? 's' : ''}
                    </span>
                  </div>
                  <p className="text-xs text-[#535B55] mt-0.5">
                    Cliquez sur une tâche pour ouvrir sa fiche détaillée.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setActivityModal(null)}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-[6px] text-xs font-medium text-[#535B55] hover:text-[#1C2320] hover:bg-[#EDE7DB] transition-colors cursor-pointer shrink-0"
                  title="Fermer (Échap)"
                >
                  <X className="w-4 h-4" />
                  <span className="hidden sm:inline">Fermer</span>
                </button>
              </div>

              {/* Onglets Missions assignées / Créées & validées */}
              <div className="px-5 pt-3 border-b border-[#DDD5C7] flex items-center gap-2 bg-[#FCFBF8]">
                <button
                  type="button"
                  onClick={() => setActivityModal({ memberPrenom: activeMember.prenom, tab: 'assigned' })}
                  className={`pb-2.5 px-1 text-xs font-semibold border-b-2 transition-colors cursor-pointer flex items-center gap-1.5 ${
                    activeTab === 'assigned'
                      ? 'border-[#1E4D3E] text-[#1E4D3E]'
                      : 'border-transparent text-[#535B55] hover:text-[#1C2320]'
                  }`}
                >
                  <CheckSquare className="w-3.5 h-3.5" />
                  <span>Missions assignées ({assignedList.length})</span>
                </button>
                <button
                  type="button"
                  onClick={() => setActivityModal({ memberPrenom: activeMember.prenom, tab: 'created' })}
                  className={`pb-2.5 px-1 text-xs font-semibold border-b-2 transition-colors cursor-pointer flex items-center gap-1.5 ${
                    activeTab === 'created'
                      ? 'border-[#1E4D3E] text-[#1E4D3E]'
                      : 'border-transparent text-[#535B55] hover:text-[#1C2320]'
                  }`}
                >
                  <Sparkles className="w-3.5 h-3.5" />
                  <span>Créées &amp; validées ({createdList.length})</span>
                </button>
              </div>

              {/* Liste défilante des tâches */}
              <div className="p-4 sm:p-5 overflow-y-auto flex-1 space-y-2">
                {itemsToDisplay.length === 0 ? (
                  <div className="py-10 text-center text-xs text-[#7A827B] italic">
                    {activeTab === 'created'
                      ? `${activeMember.prenom} n'a pas encore créé de tâche validée.`
                      : `Aucune mission assignée à ${activeMember.prenom}.`}
                  </div>
                ) : (
                  itemsToDisplay.map((task) => {
                    const completed = isTaskCompleted(task);
                    const ptsShare = getTaskPointsShare(task);
                    const ptsDisplay = activeTab === 'created'
                      ? `+${formatPointsFr(TASK_MICRO_ACTION_POINTS)} pt création`
                      : `${formatPointsFr(ptsShare.perMemberShare || getTaskPointsMeta(task).effectivePoints || 0)} pt${Number(ptsShare.perMemberShare || getTaskPointsMeta(task).effectivePoints || 0) > 1 ? 's' : ''}`;
                    return (
                      <button
                        key={`${activeTab}-${task.id}`}
                        type="button"
                        onClick={() => setSelectedTask(task)}
                        className="w-full text-left p-3 rounded-[8px] bg-white hover:bg-[#F6F2EA] border border-[#DDD5C7] hover:border-[#B9AD98] transition-colors cursor-pointer flex items-center justify-between gap-3"
                      >
                        <div className="min-w-0 flex-1 space-y-1">
                          <div className="flex items-center gap-2 flex-wrap">
                            <span
                              className={`w-2 h-2 rounded-full shrink-0 ${
                                completed
                                  ? 'bg-[#1E4D3E]'
                                  : task.status === 'EN_VOTE'
                                  ? 'bg-[#9A7026]'
                                  : 'bg-[#35586C]'
                              }`}
                            />
                            <span className="text-xs sm:text-sm font-semibold text-[#1C2320] break-words">
                              {task.title}
                            </span>
                          </div>
                          <div className="flex items-center gap-2 flex-wrap text-[11px] text-[#535B55] pl-4">
                            <span>{completed ? 'Terminée' : (task.status === 'EN_VOTE' ? 'En vote' : 'En cours')}</span>
                            {task.subject && (
                              <>
                                <span>·</span>
                                <span>{task.subject}</span>
                              </>
                            )}
                            {Number(task.budget) > 0 && (
                              <>
                                <span>·</span>
                                <span className="font-mono font-medium">~{Number(task.budget).toLocaleString('fr-FR')} €</span>
                              </>
                            )}
                          </div>
                        </div>

                        <div className="flex items-center gap-2 shrink-0">
                          <span className="text-[11px] font-mono font-semibold px-2 py-0.5 rounded-[6px] bg-[#F6EFE0] text-[#9A7026] border border-[#E5D3AB]">
                            {ptsDisplay}
                          </span>
                          <ChevronRight className="w-4 h-4 text-[#7A827B]" />
                        </div>
                      </button>
                    );
                  })
                )}
              </div>
            </div>
          </div>
        );

        return typeof document !== 'undefined' ? createPortal(modalNode, document.body) : modalNode;
      })()}

      {/* Unique Standard TaskDetailModal (DRY Radical) */}
      {selectedTask && (
        <TaskDetailModal
          isOpen={Boolean(selectedTask)}
          task={selectedTask}
          onClose={() => setSelectedTask(null)}
          currentUser={currentUser || 'Henri Jamet'}
          onTaskUpdated={loadData}
        />
      )}
    </div>
  );
}

export default function WorkloadDashboard(props) {
  return (
    <ErrorBoundary
      title="Jauge d'Équilibre &amp; Participation indisponible"
      description="Une anomalie s'est produite lors de l'évaluation des statistiques de participation. L'affichage du reste de la page reste opérationnel."
    >
      <WorkloadDashboardInner {...props} />
    </ErrorBoundary>
  );
}
