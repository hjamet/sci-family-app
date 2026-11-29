import React, { useState, useEffect, useMemo } from 'react';
import { useNavigate, useLocation, useSearchParams } from 'react-router-dom';
import {
  fetchTasks,
  fetchTaskById,
  createTask,
  fetchProjects,
  validateTask,
  invalidateTask,
  acceptTask,
  rejectTask,
  claimTask,
  fetchTaskEquitySummary,
  deleteProject,
  getCachedData,
  invalidateApiCache,
  invalidateCache,
  mutate,
} from '../api';
import TaskDetailModal from './TaskDetailModal';
import VoteRoofModal from './VoteRoofModal';
import EmailDryRunTesterPanel from './EmailDryRunTesterPanel';
import { CardSkeleton, TasksContainerSkeleton, VoteCardSkeleton } from './SkeletonLoaders';
import CustomSelect from './CustomSelect';
import TaskCard from './common/TaskCard';
import WhatsAppPollView from './common/WhatsAppPollView';

const AUTHENTIC_ASSOCIATES = [
  { id: 'all', name: 'Tous les associés', shortName: 'Tous' },
  { id: 'henri', name: 'Henri Jamet', shortName: 'Henri' },
  { id: 'hortense', name: 'Hortense Jamet', shortName: 'Hortense' },
  { id: 'marguerite', name: 'Marguerite Jamet', shortName: 'Marguerite' },
  { id: 'eugenie', name: 'Eugénie Jamet', shortName: 'Eugénie' },
  { id: 'josephine', name: 'Joséphine Jamet', shortName: 'Joséphine' },
  { id: 'elisabeth', name: 'Élisabeth Jamet', shortName: 'Élisabeth' },
  { id: 'frederic', name: 'Frédéric Jamet', shortName: 'Frédéric' },
];

import {
  resolveUserMeta,
  isTaskOpen,
  isTaskPendingValidation,
  isTaskProposed,
  getTaskColorCategory,
  isTaskAssignedToUser,
} from '../utils/taskAssignment';
import {
  URGENCY_OPTIONS,
  DIFFICULTY_OPTIONS,
  TASK_DOMAIN_LABELS,
  normalizeUrgency,
  normalizeDifficulty,
  getUrgencyRank,
  getDifficultyPoints,
  isTaskOnsite,
  isTaskInMarket,
  isTaskInOnsitePool,
  getTaskPointsMeta,
  formatPointsFr,
  hasUserDoneCollectivePart,
  isUserCollectiveParticipant,
} from '../utils/taskTaxonomy';

export {
  resolveUserMeta,
  isTaskOpen,
  isTaskPendingValidation,
  isTaskProposed,
  getTaskColorCategory,
  isTaskAssignedToUser,
};

export default function TasksPage({ currentUser = 'Henri Jamet' }) {
  const navigate = useNavigate();

  // Tasks & Projects state initialisés instantanément depuis le cache SWR (< 1ms)
  const [tasks, setTasks] = useState(() => getCachedData('tasks') || []);
  const [projects, setProjects] = useState(() => getCachedData('projects') || []);
  const [loading, setLoading] = useState(() => !getCachedData('tasks') && !getCachedData('projects'));

  // Search & Filter state
  const [searchTerm, setSearchTerm] = useState('');
  const [sortBy, setSortBy] = useState('points_desc');
  const [selectedAssignee, setSelectedAssignee] = useState('all');
  const [selectedSubject, setSelectedSubject] = useState('all');
  const [selectedCategory, setSelectedCategory] = useState('all');
  const [selectedLabel, setSelectedLabel] = useState('all');
  const [selectedPriority, setSelectedPriority] = useState('Toutes');
  const [selectedDifficulty, setSelectedDifficulty] = useState('Toutes');
  const [selectedPresence, setSelectedPresence] = useState('all'); // 'all' | 'onsite' | 'remote' | 'onsite_pool'
  const [workflowFilter, setWorkflowFilter] = useState(() => {
    const tabParam = typeof window !== 'undefined' ? new URLSearchParams(window.location.search).get('tab') : null;
    if (tabParam === 'magasin' || tabParam === 'market') return 'MARKET';
    if (tabParam === 'mine' || tabParam === 'mes-taches') return 'MINE';
    return 'ALL';
  }); // 'ALL' | 'MARKET' | 'MINE' | 'REVIEW' | 'ARCHIVED'
  const [voteFilter, setVoteFilter] = useState('OPEN'); // 'ALL' | 'PROPOSED' | 'OPEN' | 'PENDING_VALIDATION' | 'ARCHIVED'
  const [showAdvancedFilters, setShowAdvancedFilters] = useState(false);
  const [votesExpanded, setVotesExpanded] = useState(false);
  const [equityMembers, setEquityMembers] = useState([]);
  const [claimingTaskId, setClaimingTaskId] = useState(null);

  // Voting Spotlight Carrousel State
  const [activeVoteIndex, setActiveVoteIndex] = useState(0);

  // Modal states unifiées (Annotation 2 & 16)
  const [inspectingTask, setInspectingTask] = useState(null);
  const [isTaskModalOpen, setIsTaskModalOpen] = useState(false);
  const [isTaskEditingDirect, setIsTaskEditingDirect] = useState(false);
  const [isRoofVoteModalOpen, setIsRoofVoteModalOpen] = useState(false);
  const [selectedVoteForModal, setSelectedVoteForModal] = useState(null);
  const [isVoteModalInitialEditing, setIsVoteModalInitialEditing] = useState(false);
  const [previewOnlyMode, setPreviewOnlyMode] = useState(true);
  const [isEmailDryRunOpen, setIsEmailDryRunOpen] = useState(false);

  // Ouverture automatique de modale si URL contient task_id ou project_id (Annotation 6)
  const location = useLocation();
  const [searchParams] = useSearchParams();

  useEffect(() => {
    const qTaskId = searchParams.get('task_id') || searchParams.get('id');
    const qProjectId = searchParams.get('project_id');

    if (qTaskId) {
      // Annotation 2 : Persistance du masquage/lecture de la notification de cette tâche au rafraîchissement
      try {
        const toAdd = [String(qTaskId), `dyn-task-${qTaskId}`];
        const userSlug = String(currentUser?.prenom || currentUser || 'user').toLowerCase().replace(/\s+/g, '_');
        const keys = ['sci_read_notifications', `sci_read_notifications_${userSlug}`];
        for (const k of keys) {
          const raw = localStorage.getItem(k);
          const current = raw ? JSON.parse(raw) : [];
          const updated = Array.from(new Set([...current, ...toAdd]));
          localStorage.setItem(k, JSON.stringify(updated));
        }
      } catch (_) {}

      const foundTask = tasks.find((t) => String(t.id) === String(qTaskId) || String(t.ref) === String(qTaskId));
      if (foundTask) {
        setInspectingTask(foundTask);
        setIsTaskModalOpen(true);
      } else {
        fetchTaskById(qTaskId)
          .then((t) => {
            if (t) {
              setInspectingTask(t);
              setIsTaskModalOpen(true);
            }
          })
          .catch((err) => console.warn('Erreur chargement tâche URL:', err));
      }
    } else if (qProjectId) {
      try {
        const toAdd = [String(qProjectId), `dyn-vote-${qProjectId}`];
        const userSlug = String(currentUser?.prenom || currentUser || 'user').toLowerCase().replace(/\s+/g, '_');
        const keys = ['sci_read_notifications', `sci_read_notifications_${userSlug}`];
        for (const k of keys) {
          const raw = localStorage.getItem(k);
          const current = raw ? JSON.parse(raw) : [];
          const updated = Array.from(new Set([...current, ...toAdd]));
          localStorage.setItem(k, JSON.stringify(updated));
        }
      } catch (_) {}

      const foundProject = projects.find((p) => String(p.id) === String(qProjectId));
      if (foundProject) {
        setSelectedVoteForModal(foundProject);
        setIsRoofVoteModalOpen(true);
      }
    }
  }, [location.search, tasks, projects]);

  const handleOpenCreateTask = () => {
    setInspectingTask({
      title: '',
      description: '',
      subject: 'Presbytère',
      complexity: 'Modérée',
      budget: 0,
      assigned_members: [],
      assignee: null,
      status: 'PROPOSED',
      checklist: []
    });
    setIsTaskEditingDirect(true);
    setIsTaskModalOpen(true);
  };

  // ANNOTATION 9 : Câblage direct de « Proposer un vote » sur la modale unifiée VoteRoofModal
  const handleOpenCreateVote = () => {
    setSelectedVoteForModal({
      isNew: true,
      title: '',
      description: '',
      category: 'Presbytère',
      options: ['Approuver le projet', 'Rejeter le projet'],
      allow_multiple_choices: false,
    });
    setIsVoteModalInitialEditing(true);
    setIsRoofVoteModalOpen(true);
  };

  const handleOpenInspectTask = (t) => {
    setInspectingTask(t);
    setIsTaskEditingDirect(false);
    setIsTaskModalOpen(true);
  };

  // Dynamic filter options based on authentic members and active tasks count
  const memberFilterOptions = useMemo(() => {
    return AUTHENTIC_ASSOCIATES.map((m) => {
      if (m.id === 'all') {
        return { id: 'all', label: `Tous les associés (${tasks.length})` };
      }
      const memberMeta = resolveUserMeta({ prenom: m.shortName, name: m.name, id: m.id });
      const count = tasks.filter((t) => isTaskAssignedToUser(t, memberMeta)).length;
      return { id: m.id, label: `${m.name} (${count})`, name: m.name };
    });
  }, [tasks]);

  // Helpers de classification des délibérations / scrutins (Annotations 8, 10, 11)
  const isVoteArchived = (p) => {
    if (!p) return false;
    const st = String(p.status || '').toUpperCase().trim();
    return ['ARCHIVE', 'ARCHIVEE', 'ARCHIVED', 'CLOS', 'CLOSED', 'TERMINE', 'ADOPTE', 'APPROUVE', 'REJETE', 'REFUSE'].includes(st);
  };

  const isVoteProposed = (p) => {
    if (!p || isVoteArchived(p)) return false;
    const st = String(p.status || '').toUpperCase().trim();
    return ['SOUMIS', 'SOUMISE', 'PROPOSE', 'PROPOSEE', 'PROPOSED'].includes(st);
  };

  const isVotePendingValidation = (p) => {
    if (!p || isVoteArchived(p)) return false;
    const st = String(p.status || '').toUpperCase().trim();
    return ['EN_ATTENTE_VALIDATION', 'PENDING_VALIDATION', 'ARBITRAGE', 'REPORT_AG', 'A_ARBITRER'].includes(st);
  };

  const isVoteOpen = (p) => {
    if (!p || isVoteArchived(p) || isVoteProposed(p) || isVotePendingValidation(p)) return false;
    return true;
  };

  const voteCounts = useMemo(() => {
    const list = Array.isArray(projects) ? projects.filter(Boolean) : [];
    return {
      ALL: list.length,
      OPEN: list.filter((p) => isVoteOpen(p)).length,
      PROPOSED: list.filter((p) => isVoteProposed(p)).length,
      PENDING_VALIDATION: list.filter((p) => isVotePendingValidation(p)).length,
      ARCHIVED: list.filter((p) => isVoteArchived(p)).length,
    };
  }, [projects]);

  // Liste des scrutins pour le carrousel filtrée selon voteFilter (Annotations 8, 10, 11)
  const votesList = useMemo(() => {
    if (!projects || projects.length === 0) {
      return [];
    }
    const filteredProjects = projects.filter((p) => {
      if (!p) return false;
      if (voteFilter === 'ALL') return true;
      if (voteFilter === 'PROPOSED') return isVoteProposed(p);
      if (voteFilter === 'OPEN') return isVoteOpen(p) || isVoteProposed(p) || isVotePendingValidation(p);
      if (voteFilter === 'PENDING_VALIDATION') return isVotePendingValidation(p);
      if (voteFilter === 'ARCHIVED') return isVoteArchived(p);
      return true;
    });

    return filteredProjects.map((p, idx) => {
      const votes = Array.isArray(p.votes) ? p.votes : [];
      const pourVotes = votes.filter(v => v && ['OUI', 'POUR'].includes(String(v.vote || v.choice || '').toUpperCase()));
      const absVotes = votes.filter(v => v && String(v.vote || v.choice || '').toUpperCase() === 'ABSTENTION');
      const contreVotes = votes.filter(v => v && ['NON', 'CONTRE'].includes(String(v.vote || v.choice || '').toUpperCase()));
      const reportAgVotes = votes.filter(v => {
        if (!v) return false;
        const voteStr = String(v.vote || v.choice || '').toUpperCase();
        return voteStr === 'REPORT_AG' || voteStr === 'DEMANDE_AG' || voteStr === 'REPORT_PROCHAINE_AG' || voteStr === 'REPORT AG';
      });
      const pourCount = pourVotes.length;
      const totalCast = pourCount + absVotes.length + contreVotes.length + reportAgVotes.length;
      const pourPct = Math.round((pourCount / 7) * 100);
      const absPct = Math.round((absVotes.length / 7) * 100);
      const reportAgPct = Math.round((reportAgVotes.length / 7) * 100);
      const contrePct = Math.round((contreVotes.length / 7) * 100);
      const attentePct = Math.max(0, 100 - pourPct - absPct - reportAgPct - contrePct);
      const isRoof = p.title && String(p.title).toLowerCase().includes('toiture');

      return {
        ...p,
        id: p.id,
        number: `${idx + 1} sur ${filteredProjects.length}`,
        badgeStatus: p.status === 'EN_COURS' ? 'Vote formel en cours' : (p.status || 'Consultation'),
        budgetText: `Enveloppe budgétaire : ${(p.estimated_cost || 0).toLocaleString('fr-FR')} € TTC`,
        title: p.title,
        description: p.description || '',
        votes: votes,
        documents: p.documents || p.files || p.document_urls || [],
        participationText: `Participation : ${totalCast}/7 voix exprimées (${Math.round((totalCast / 7) * 100)}%)`,
        quorumText: reportAgVotes.length > 0 ? 'Débat en AG sollicité' : (pourCount >= 4 ? 'Majorité qualifiée acquise' : 'En cours d\'instruction'),
        pourWidth: `${pourPct}%`,
        abstentionWidth: `${absPct}%`,
        reportAgWidth: `${reportAgPct}%`,
        contreWidth: `${contrePct}%`,
        attenteWidth: `${attentePct}%`,
        pourLabel: `${pourCount} Pour`,
        hasContre: contreVotes.length > 0,
        contreLabel: `${contreVotes.length} Contre`,
        abstentionLabel: `${absVotes.length} Abstention`,
        reportAgLabel: `${reportAgVotes.length} Report AG`,
        attenteLabel: `${Math.max(0, 7 - totalCast)} en attente`,
        deadline: 'Consultation active',
        reporter: {
          name: p.submitted_by || 'Henri Jamet',
          initials: String(p.submitted_by || 'Henri Jamet').split(' ').map(n => n[0]).join('').slice(0, 2).toUpperCase(),
          role: p.submitted_by === 'Henri Jamet' ? 'Rapporteur du dossier' : 'Porteur du projet',
        },
        isRoofVote: isRoof,
      };
    });
  }, [projects, voteFilter]);

  const currentVote = votesList.length > 0 ? (votesList[activeVoteIndex] || votesList[0]) : null;

  const loadTasks = async (options = {}) => {
    try {
      if ((!tasks || tasks.length === 0) && (!projects || projects.length === 0)) setLoading(true);
      const [taskResult, projResult, equityResult] = await Promise.allSettled([
        fetchTasks({}, options),
        fetchProjects({}, options),
        fetchTaskEquitySummary('all'),
      ]);
      if (taskResult.status === 'fulfilled' && Array.isArray(taskResult.value)) {
        setTasks(taskResult.value);
      }
      if (projResult.status === 'fulfilled' && Array.isArray(projResult.value)) {
        setProjects(projResult.value);
      }
      if (equityResult.status === 'fulfilled' && Array.isArray(equityResult.value?.members)) {
        setEquityMembers(equityResult.value.members.filter((m) => !m.is_exempt));
        if (typeof equityResult.value.preview_only_mode === 'boolean') {
          setPreviewOnlyMode(equityResult.value.preview_only_mode);
        }
      }
    } catch (err) {
      console.warn('API loadTasks notice:', err);
    } finally {
      setLoading(false);
    }
  };

  const handleQuickClaim = async (taskObj, claimMode = 'claim') => {
    if (!taskObj?.id || claimingTaskId) return;
    setClaimingTaskId(taskObj.id);
    try {
      const updated = await claimTask(taskObj.id, { mode: claimMode });
      if (updated && updated.id) {
        setTasks((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
      }
      await loadTasks({ forceRefresh: true });
    } catch (err) {
      console.error('Erreur action rapide Magasin:', err);
      alert(err.message || 'Erreur lors de la prise en charge de la tâche.');
    } finally {
      setClaimingTaskId(null);
    }
  };

  useEffect(() => {
    loadTasks();
  }, []);

  const handleTaskCreated = async (createdTask) => {
    if (createdTask) {
      setTasks((prev) => {
        if (prev.some((t) => t.id === createdTask.id || (createdTask.ref && t.ref === createdTask.ref))) {
          return prev;
        }
        return [createdTask, ...prev];
      });
    }
    await loadTasks({ forceRefresh: true });
  };

  const handleTaskDeleted = (deletedTaskId) => {
    if (!deletedTaskId) return;
    setTasks((prev) => prev.filter((t) => t.id !== deletedTaskId));
    if (inspectingTask?.id === deletedTaskId) {
      setInspectingTask(null);
      setIsTaskModalOpen(false);
    }
    invalidateCache('/api/tasks');
    invalidateCache('tasks');
    invalidateCache(`tasks/${deletedTaskId}`);
  };

  const handleTaskUpdated = async (updatedTask) => {
    if (updatedTask && updatedTask.id) {
      if (updatedTask.deleted) {
        handleTaskDeleted(updatedTask.id);
        return;
      }
      // Bascule automatique sur l'onglet OPEN si la tâche passe en statut actif (Annotation 14)
      const st = String(updatedTask.status || '').toUpperCase();
      if (['EN_COURS', 'TODO', 'OPEN', 'A_FAIRE'].includes(st)) {
        setWorkflowFilter('OPEN');
      }
      setTasks((prev) => {
        const exists = prev.some((t) => t.id === updatedTask.id || (updatedTask.ref && t.ref === updatedTask.ref));
        if (exists) {
          return prev.map((t) => (t.id === updatedTask.id || (updatedTask.ref && t.ref === updatedTask.ref)) ? { ...t, ...updatedTask } : t);
        }
        return [updatedTask, ...prev];
      });
    }
    invalidateApiCache('tasks');
    invalidateApiCache('/api/tasks');
    await loadTasks({ forceRefresh: true });
  };

  const handleVoteRoofSubmit = async (updatedProject) => {
    if (updatedProject?.deleted) {
      const delId = updatedProject.projectId || updatedProject.id;
      setProjects(prev => prev.filter(p => p.id !== delId));
      invalidateApiCache('projects');
      invalidateApiCache('/api/projects');
      invalidateApiCache('/api/projects/pending');
      mutate('projects');
      await loadTasks({ forceRefresh: true });
      setProjects(prev => prev.filter(p => p.id !== delId));
      return;
    } else if (updatedProject?.id) {
      setProjects(prev => {
        const idx = prev.findIndex(p => p.id === updatedProject.id);
        if (idx >= 0) {
          return prev.map(p => p.id === updatedProject.id ? { ...p, ...updatedProject } : p);
        }
        return [updatedProject, ...prev];
      });
      if (isVoteProposed(updatedProject)) {
        setVoteFilter('PROPOSED');
        setActiveVoteIndex(0);
      } else if (isVotePendingValidation(updatedProject) || updatedProject?.status === 'REPORT_AG') {
        setVoteFilter('PENDING_VALIDATION');
        setActiveVoteIndex(0);
      }
    }
    invalidateApiCache('projects');
    invalidateApiCache('/api/projects');
    invalidateApiCache('/api/projects/pending');
    mutate('projects');
    await loadTasks({ forceRefresh: true });
  };

  const handleVoteDeleted = (deletedId) => {
    // Annotation 11 : Disparition synchrone immédiate du vote supprimé du state React
    setProjects(prev => prev.filter(p => p.id !== deletedId));
    setActiveVoteIndex(0);
    setIsRoofVoteModalOpen(false);
    setSelectedVoteForModal(null);
    invalidateApiCache('projects');
    invalidateApiCache('/api/projects');
    invalidateApiCache('/api/projects/pending');
    mutate('projects');
    loadTasks({ forceRefresh: true }).then(() => {
      setProjects(prev => prev.filter(p => p.id !== deletedId));
    });
  };

  const handleProjectCreated = (createdProject) => {
    if (!createdProject?.id) return;
    setProjects(prev => [createdProject, ...prev.filter(p => p.id !== createdProject.id)]);
    setVoteFilter('PROPOSED'); // Bascule automatique et immédiate sur l'onglet En attente de création !
    setActiveVoteIndex(0);
    setIsRoofVoteModalOpen(false);
    setSelectedVoteForModal(null);
    invalidateApiCache('projects');
    invalidateApiCache('/api/projects');
    invalidateApiCache('/api/projects/pending');
    mutate('projects');
    loadTasks({ forceRefresh: true });
  };

  const userMeta = useMemo(() => resolveUserMeta(currentUser), [currentUser]);

  const isCoordinator = Boolean(
    currentUser?.is_coordinator === true ||
    currentUser?.is_coordinator === 'true' ||
    currentUser?.is_coordinator === 1 ||
    userMeta?.lowerPrenom === 'henri' ||
    userMeta?.lowerPrenom === 'josephine' ||
    String(currentUser?.name || currentUser?.prenom || currentUser || '').toLowerCase().includes('henri') ||
    String(currentUser?.name || currentUser?.prenom || currentUser || '').toLowerCase().includes('josephine') ||
    String(currentUser?.name || currentUser?.prenom || currentUser || '').toLowerCase().includes('joséphine')
  );

  const currentUserName = typeof currentUser === 'object'
    ? (currentUser?.name || currentUser?.prenom || '')
    : (currentUser || '');
  const currentUserLower = currentUserName.toLowerCase();

  const canManageCurrentVote = Boolean(
    currentVote && (
      isCoordinator ||
      currentUserLower === 'henri jamet' ||
      (currentVote.submitted_by && currentUserLower.includes(String(currentVote.submitted_by).toLowerCase().split(' ')[0])) ||
      (currentVote.created_by && (String(currentVote.created_by).toLowerCase() === currentUserLower || currentUserLower.includes(String(currentVote.created_by).toLowerCase())))
    )
  );

  const handleEditVote = (vote) => {
    setSelectedVoteForModal(vote);
    setIsVoteModalInitialEditing(true);
    setIsRoofVoteModalOpen(true);
  };

  const handleDeleteVote = async (vote) => {
    if (!vote?.id) return;
    const ok = window.confirm(`Êtes-vous sûr de vouloir supprimer définitivement le scrutin « ${vote.title} » ? Cette action est irréversible.`);
    if (!ok) return;

    const voteId = vote.id;
    // Annotation 11 : Retrait immédiat et synchrone de l'état React
    setProjects(prev => prev.filter(p => p.id !== voteId));
    invalidateApiCache('projects');
    invalidateApiCache('/api/projects');
    invalidateApiCache('/api/projects/pending');
    mutate('projects');

    try {
      await deleteProject(voteId);
      invalidateApiCache('projects');
      invalidateApiCache('/api/projects');
      invalidateApiCache('/api/projects/pending');
      mutate('projects');
      await loadTasks({ forceRefresh: true });
      setProjects(prev => prev.filter(p => p.id !== voteId));
    } catch (err) {
      alert(`Erreur lors de la suppression du scrutin : ${err.message}`);
      await loadTasks({ forceRefresh: true });
      setProjects(prev => prev.filter(p => p.id !== voteId));
    }
  };

  const isVoteAuthor = (vote) => {
    if (!vote) return false;
    const authorStr = String(vote.submitted_by || vote.created_by || vote.author || vote.reporter?.name || '').toLowerCase();
    if (!authorStr) return false;
    if (userMeta?.lowerPrenom && authorStr.includes(userMeta.lowerPrenom)) return true;
    if (userMeta?.lowerName && authorStr.includes(userMeta.lowerName)) return true;
    if (currentUserLower && (authorStr.includes(currentUserLower) || currentUserLower.includes(authorStr))) return true;
    return false;
  };

  const renderVoteActionButton = (vote) => {
    if (!vote) return null;
    const isAuthor = isVoteAuthor(vote);

    if (isVoteOpen(vote)) {
      return (
        <button
          onClick={(e) => {
            e.stopPropagation();
            setSelectedVoteForModal(vote);
            setIsVoteModalInitialEditing(false);
            setIsRoofVoteModalOpen(true);
          }}
          className="h-[44px] px-5 rounded-DEFAULT bg-emerald-600 hover:bg-emerald-700 text-white border-2 border-emerald-600 font-label-md text-label-md transition-all flex items-center gap-2 font-bold cursor-pointer shadow-sm"
          type="button"
        >
          <span className="material-symbols-outlined text-[18px]">how_to_vote</span>
          <span>Participer au vote</span>
        </button>
      );
    }

    if (isVoteProposed(vote)) {
      if (isCoordinator) {
        return (
          <button
            onClick={(e) => {
              e.stopPropagation();
              setSelectedVoteForModal(vote);
              setIsVoteModalInitialEditing(false);
              setIsRoofVoteModalOpen(true);
            }}
            className="h-[44px] px-5 rounded-DEFAULT bg-amber-500 hover:bg-amber-600 text-white border-2 border-amber-500 font-label-md text-label-md transition-all flex items-center gap-2 font-bold cursor-pointer shadow-sm"
            type="button"
          >
            <span className="material-symbols-outlined text-[18px]">gavel</span>
            <span>Arbitrer la création</span>
          </button>
        );
      }
      if (isAuthor) {
        return (
          <button
            onClick={(e) => {
              e.stopPropagation();
              handleEditVote(vote);
            }}
            className="h-[44px] px-5 rounded-DEFAULT bg-slate-700 hover:bg-slate-800 text-white border-2 border-slate-700 font-label-md text-label-md transition-all flex items-center gap-2 font-bold cursor-pointer shadow-sm"
            type="button"
          >
            <span className="material-symbols-outlined text-[18px]">edit</span>
            <span>Éditer</span>
          </button>
        );
      }
      return (
        <button
          onClick={(e) => {
            e.stopPropagation();
            setSelectedVoteForModal(vote);
            setIsVoteModalInitialEditing(false);
            setIsRoofVoteModalOpen(true);
          }}
          className="h-[44px] px-5 rounded-DEFAULT bg-surface-container-lowest border-2 border-outline-variant text-on-surface hover:bg-canvas-slate font-label-md text-label-md transition-all flex items-center gap-2 font-semibold cursor-pointer"
          type="button"
        >
          <span className="material-symbols-outlined text-[18px]">visibility</span>
          <span>Consulter la proposition</span>
        </button>
      );
    }

    if (isVotePendingValidation(vote)) {
      if (isCoordinator) {
        return (
          <button
            onClick={(e) => {
              e.stopPropagation();
              setSelectedVoteForModal(vote);
              setIsVoteModalInitialEditing(false);
              setIsRoofVoteModalOpen(true);
            }}
            className="h-[44px] px-5 rounded-DEFAULT bg-emerald-600 hover:bg-emerald-700 text-white border-2 border-emerald-600 font-label-md text-label-md transition-all flex items-center gap-2 font-bold cursor-pointer shadow-sm"
            type="button"
          >
            <span className="material-symbols-outlined text-[18px]">verified</span>
            <span>Arbitrer l'archivage</span>
          </button>
        );
      }
      if (isAuthor) {
        return (
          <button
            onClick={(e) => {
              e.stopPropagation();
              handleEditVote(vote);
            }}
            className="h-[44px] px-5 rounded-DEFAULT bg-slate-700 hover:bg-slate-800 text-white border-2 border-slate-700 font-label-md text-label-md transition-all flex items-center gap-2 font-bold cursor-pointer shadow-sm"
            type="button"
          >
            <span className="material-symbols-outlined text-[18px]">edit</span>
            <span>Éditer</span>
          </button>
        );
      }
      return (
        <button
          onClick={(e) => {
            e.stopPropagation();
            setSelectedVoteForModal(vote);
            setIsVoteModalInitialEditing(false);
            setIsRoofVoteModalOpen(true);
          }}
          className="h-[44px] px-5 rounded-DEFAULT bg-surface-container-lowest border-2 border-outline-variant text-on-surface hover:bg-canvas-slate font-label-md text-label-md transition-all flex items-center gap-2 font-semibold cursor-pointer"
          type="button"
        >
          <span className="material-symbols-outlined text-[18px]">visibility</span>
          <span>Consulter le résultat</span>
        </button>
      );
    }

    // Archivé ou par défaut
    return (
      <button
        onClick={(e) => {
          e.stopPropagation();
          setSelectedVoteForModal(vote);
          setIsVoteModalInitialEditing(false);
          setIsRoofVoteModalOpen(true);
        }}
        className="h-[44px] px-5 rounded-DEFAULT bg-surface-container-lowest border-2 border-slate-300 dark:border-slate-700 text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 font-label-md text-label-md transition-all flex items-center gap-2 font-semibold cursor-pointer"
        type="button"
      >
        <span className="material-symbols-outlined text-[18px]">inventory_2</span>
        <span>Consulter les résultats</span>
      </button>
    );
  };

  const handleValidateTask = async (taskId) => {
    try {
      setTasks(prev => prev.map(t => (t.id === taskId || t.ref === taskId) ? { ...t, status: 'DONE' } : t));
      await validateTask(taskId);
      await loadTasks({ forceRefresh: true });
    } catch (err) {
      console.error('Erreur validation tâche:', err);
      alert(err.message || 'Erreur lors de la validation');
      await loadTasks({ forceRefresh: true });
    }
  };

  const handleInvalidateTask = async (taskId) => {
    const reason = window.prompt("Motif de l'invalidation / demande de révision (optionnel) :", "");
    if (reason === null) return;
    try {
      setTasks(prev => prev.map(t => (t.id === taskId || t.ref === taskId) ? { ...t, status: 'PROPOSED' } : t));
      await invalidateTask(taskId, reason);
      await loadTasks({ forceRefresh: true });
    } catch (err) {
      console.error('Erreur invalidation tâche:', err);
      alert(err.message || "Erreur lors de l'invalidation");
      await loadTasks({ forceRefresh: true });
    }
  };

  const handleAcceptTask = async (taskToAccept) => {
    const isAutoAssign = Boolean(
      taskToAccept?.auto_assign_by_workload ||
      taskToAccept?.is_auto_assign ||
      taskToAccept?.assignment_mode === 'auto'
    );

    let currentMembers = Array.isArray(taskToAccept?.assigned_members) && taskToAccept.assigned_members.length > 0
      ? taskToAccept.assigned_members
      : (taskToAccept?.assignee ? [taskToAccept.assignee] : []);

    // Annotation 4 : Si la tâche est en auto-attribution, ne pas bloquer !
    if (currentMembers.length === 0 && !isAutoAssign) {
      alert("Impossible d'accepter la tâche : aucun membre n'est assigné. Veuillez ouvrir la tâche et désigner au moins un responsable avant de l'accepter.");
      handleOpenInspectTask(taskToAccept);
      return;
    }

    try {
      const payload = {
        status: 'EN_COURS',
        auto_assign_by_workload: isAutoAssign
      };
      if (currentMembers.length > 0) {
        payload.assigned_members = currentMembers;
      }
      setTasks(prev => prev.map(t => (t.id === taskToAccept.id || t.ref === taskToAccept.ref) ? { ...t, status: 'EN_COURS' } : t));
      // Bascule automatique et immédiate sur l'onglet "En cours" (Annotation 14)
      setWorkflowFilter('OPEN');
      invalidateApiCache('tasks');
      invalidateApiCache('/api/tasks');
      if (taskToAccept?.id) invalidateApiCache(`tasks/${taskToAccept.id}`);
      const res = await acceptTask(taskToAccept.id, payload);
      if (res && res.assigned_members) {
        setTasks(prev => prev.map(t => (t.id === taskToAccept.id || t.ref === taskToAccept.ref) ? { ...t, ...res, status: 'EN_COURS' } : t));
      }
      invalidateApiCache('tasks');
      invalidateApiCache('/api/tasks');
      if (taskToAccept?.id) invalidateApiCache(`tasks/${taskToAccept.id}`);
      await loadTasks({ forceRefresh: true });
    } catch (err) {
      console.error('Erreur acceptation tâche:', err);
      alert(err.message || "Erreur lors de l'acceptation de la tâche");
      await loadTasks({ forceRefresh: true });
    }
  };

  const handleRejectTask = async (taskToReject) => {
    const reason = window.prompt("Motif du refus de la proposition (optionnel) :", "");
    if (reason === null) return;
    try {
      setTasks(prev => prev.map(t => (t.id === taskToReject.id || t.ref === taskToReject.ref) ? { ...t, status: 'REJECTED' } : t));
      await rejectTask(taskToReject.id, reason);
      await loadTasks({ forceRefresh: true });
    } catch (err) {
      console.error('Erreur refus tâche:', err);
      alert(err.message || "Erreur lors du refus de la tâche");
      await loadTasks({ forceRefresh: true });
    }
  };

  // Tâches archivées vs actives (Annotation 1 & 4)
  const isArchivedTask = (t) => !isTaskOpen(t) || t?.status === 'DONE' || t?.status === 'ARCHIVEE' || t?.status === 'TERMINEE';

  const archivedTasks = useMemo(() => tasks.filter(t => isArchivedTask(t)), [tasks]);
  const activeTasks = useMemo(() => tasks.filter(t => !isArchivedTask(t)), [tasks]);
  const nbArchived = archivedTasks.length;
  const nbActive = activeTasks.length;

  // Compteurs dynamiques des onglets unifiés du Magasin de tâches
  const countMarket = useMemo(() => activeTasks.filter((t) => isTaskInMarket(t)).length, [activeTasks]);
  const countMine = useMemo(
    () =>
      activeTasks.filter((t) => {
        if (t.is_collective && isUserCollectiveParticipant(t, currentUser) && !hasUserDoneCollectivePart(t, currentUser)) return true;
        return isTaskAssignedToUser(t, userMeta) && !isTaskProposed(t) && !isTaskPendingValidation(t);
      }).length,
    [activeTasks, userMeta, currentUser]
  );
  const countProposed = useMemo(() => activeTasks.filter((t) => isTaskProposed(t)).length, [activeTasks]);
  const countInProgress = useMemo(() => activeTasks.filter((t) => !isTaskProposed(t) && !isTaskPendingValidation(t)).length, [activeTasks]);
  const countPendingValidation = useMemo(() => activeTasks.filter((t) => isTaskPendingValidation(t)).length, [activeTasks]);
  const countReview = countProposed + countPendingValidation;

  // Filtrage des tâches selon les onglets unifiés (Magasin / Mes tâches / Toutes / À arbitrer / Archivées)
  const filteredTasks = tasks.filter((t) => {
    const archived = isArchivedTask(t);
    if (workflowFilter === 'ARCHIVED') {
      if (!archived) return false;
    } else if (workflowFilter === 'MARKET') {
      if (archived || !isTaskInMarket(t)) return false;
    } else if (workflowFilter === 'MINE') {
      if (archived) return false;
      const isCollectivePendingForMe = Boolean(t.is_collective && isUserCollectiveParticipant(t, currentUser) && !hasUserDoneCollectivePart(t, currentUser));
      const isMyAssigned = isTaskAssignedToUser(t, userMeta) && !isTaskProposed(t) && !isTaskPendingValidation(t);
      if (!isCollectivePendingForMe && !isMyAssigned) return false;
    } else if (workflowFilter === 'REVIEW') {
      if (archived || (!isTaskProposed(t) && !isTaskPendingValidation(t))) return false;
    } else if (workflowFilter === 'PROPOSED') {
      if (archived || !isTaskProposed(t)) return false;
    } else if (workflowFilter === 'OPEN') {
      if (archived || isTaskProposed(t) || isTaskPendingValidation(t)) return false;
    } else if (workflowFilter === 'PENDING_VALIDATION') {
      if (archived || !isTaskPendingValidation(t)) return false;
    } else if (workflowFilter === 'ALL') {
      if (archived) return false;
    }

    // Recherche textuelle
    if (searchTerm) {
      const q = searchTerm.toLowerCase();
      const match =
        t.title?.toLowerCase().includes(q) ||
        t.description?.toLowerCase().includes(q) ||
        t.subject?.toLowerCase().includes(q) ||
        t.assignee?.toLowerCase().includes(q) ||
        t.ref?.toLowerCase().includes(q) ||
        t.category?.toLowerCase().includes(q);
      if (!match) return false;
    }

    // Filtre Urgence (normalisée : Immédiate / Rapide / Normale / Sans urgence)
    if (selectedPriority !== 'Toutes') {
      if (normalizeUrgency(t.urgency || t.priority) !== selectedPriority) return false;
    }

    // Filtre Difficulté (indépendant de l'urgence)
    if (selectedDifficulty !== 'Toutes') {
      if (normalizeDifficulty(t.difficulty || t.complexity) !== selectedDifficulty) return false;
    }

    // Filtre Lieu d'exécution (Sur place vs À distance vs Vivier sur place)
    if (selectedPresence === 'onsite') {
      if (!isTaskOnsite(t)) return false;
    } else if (selectedPresence === 'remote') {
      if (isTaskOnsite(t)) return false;
    } else if (selectedPresence === 'onsite_pool') {
      if (!isTaskInOnsitePool(t)) return false;
    }

    // Filtre Assigné
    if (selectedAssignee !== 'all') {
      const assoc = AUTHENTIC_ASSOCIATES.find(a => a.id === selectedAssignee);
      const targetMeta = resolveUserMeta(assoc ? { prenom: assoc.shortName, name: assoc.name, id: assoc.id } : selectedAssignee);
      
      const isTargetCurrentUser = targetMeta && userMeta && (
        (targetMeta.id && userMeta.id && Number(targetMeta.id) === Number(userMeta.id)) ||
        (targetMeta.lowerPrenom && userMeta.lowerPrenom && targetMeta.lowerPrenom === userMeta.lowerPrenom)
      );

      const isPendingVal = isTaskPendingValidation(t);
      const isProposedVal = isTaskProposed(t);
      if (isCoordinator && isTargetCurrentUser && (isPendingVal || isProposedVal)) {
        // Tâche à valider ou proposée incluse dans "Mes tâches" pour le coordinateur
      } else if (!isTaskAssignedToUser(t, targetMeta)) {
        return false;
      }
    }

    // Filtre Sujet (Annotation 12)
    if (selectedSubject !== 'all') {
      const normSub = (t.subject || '').toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
      const selSub = selectedSubject.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
      if (!normSub.includes(selSub) && !selSub.includes(normSub)) return false;
    }

    // Filtre Domaine / Catégorie
    if (selectedCategory !== 'all') {
      const cat = selectedCategory.toLowerCase();
      const taskCat = (t.category || '').toLowerCase();
      if (!taskCat.includes(cat)) return false;
    }

    // Filtre Label de domaine / compétence
    if (selectedLabel !== 'all') {
      const targetLbl = selectedLabel.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
      const taskLbls = Array.isArray(t.labels) ? t.labels : [];
      const hasMatch = taskLbls.some((l) =>
        String(l || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').includes(targetLbl)
      );
      if (!hasMatch) return false;
    }

    return true;
  });

  // Tri des tâches (Points Magasin dynamiques : tâches libres & collectives les plus valorisées en tête, puis déjà prises)
  const sortedTasks = [...filteredTasks].sort((a, b) => {
    if (sortBy === 'points_desc') {
      if (workflowFilter === 'ALL') {
        const aFree = isTaskInMarket(a) || Boolean(a.is_collective);
        const bFree = isTaskInMarket(b) || Boolean(b.is_collective);
        if (aFree !== bFree) return aFree ? -1 : 1;
      }
      const diffPts = getTaskPointsMeta(b).effectivePoints - getTaskPointsMeta(a).effectivePoints;
      if (diffPts !== 0) return diffPts;
      return getUrgencyRank(b.urgency || b.priority) - getUrgencyRank(a.urgency || a.priority);
    }
    if (sortBy === 'urgency') {
      const diff = getUrgencyRank(b.urgency || b.priority) - getUrgencyRank(a.urgency || a.priority);
      if (diff !== 0) return diff;
      const da = a.deadline ? String(a.deadline).slice(0, 10) : '9999-12-31';
      const db = b.deadline ? String(b.deadline).slice(0, 10) : '9999-12-31';
      return da.localeCompare(db);
    }
    if (sortBy === 'difficulty_desc') {
      return getTaskPointsMeta(b).effectivePoints - getTaskPointsMeta(a).effectivePoints;
    }
    if (sortBy === 'budget_desc') {
      return (b.budget || 0) - (a.budget || 0);
    }
    if (sortBy === 'deadline') {
      const da = a.deadline ? String(a.deadline).slice(0, 10) : '9999-12-31';
      const db = b.deadline ? String(b.deadline).slice(0, 10) : '9999-12-31';
      if (da !== db) return da.localeCompare(db);
      return getUrgencyRank(b.urgency || b.priority) - getUrgencyRank(a.urgency || a.priority);
    }
    if (sortBy === 'updated') {
      const ta = a.updated_at ? new Date(a.updated_at).getTime() : 0;
      const tb = b.updated_at ? new Date(b.updated_at).getTime() : 0;
      return tb - ta;
    }
    return 0;
  });

  const activeAdvancedFiltersCount = [
    selectedPriority !== 'Toutes',
    selectedDifficulty !== 'Toutes',
    selectedSubject !== 'all',
    selectedAssignee !== 'all',
    selectedLabel !== 'all',
  ].filter(Boolean).length;

  const handleResetFilters = () => {
    setSearchTerm('');
    setSelectedPriority('Toutes');
    setSelectedDifficulty('Toutes');
    setSelectedPresence('all');
    setSelectedSubject('all');
    setSelectedAssignee('all');
    setSelectedCategory('all');
    setSelectedLabel('all');
  };

  // Comptages dynamiques pour les pilules d'Urgence (alignés sur l'onglet actif)
  const currentViewTasks = workflowFilter === 'ARCHIVED'
    ? archivedTasks
    : activeTasks;
  const countsByPriority = {
    Toutes: currentViewTasks.length,
    'Immédiate': currentViewTasks.filter(t => normalizeUrgency(t.urgency || t.priority) === 'Immédiate').length,
    'Rapide': currentViewTasks.filter(t => normalizeUrgency(t.urgency || t.priority) === 'Rapide').length,
    'Normale': currentViewTasks.filter(t => normalizeUrgency(t.urgency || t.priority) === 'Normale').length,
    'Sans urgence': currentViewTasks.filter(t => normalizeUrgency(t.urgency || t.priority) === 'Sans urgence').length,
  };

  // 1. Calculs des Tâches (Annotation 9 : robustesse filtre et calcul tâches ouvertes)
  const completedTasksCount = nbArchived;
  const totalTasks = tasks.length;
  const totalOpenTasksCount = nbActive;

  // Mes tâches parmi les tâches ouvertes (inclus les tâches à valider ou proposées pour le coordinateur)
  const myOpenTasksCount = useMemo(() => {
    return tasks.filter(t => {
      if (!isTaskOpen(t)) return false;
      if (isCoordinator && (isTaskPendingValidation(t) || isTaskProposed(t))) return true;
      return isTaskAssignedToUser(t, userMeta);
    }).length;
  }, [tasks, userMeta, isCoordinator]);

  // Section conditionnelle "Mes Missions" attribuées à l'utilisateur connecté (Annotation 7)
  const myAssignedTasks = useMemo(() => {
    return tasks.filter(t => (isTaskOpen(t) || isTaskPendingValidation(t) || isTaskProposed(t)) && isTaskAssignedToUser(t, userMeta));
  }, [tasks, userMeta]);

  // Avancement global
  const avgProgress = totalTasks === 0 || totalOpenTasksCount === 0
    ? 100
    : Math.round((completedTasksCount / totalTasks) * 100);

  // 2. Calculs des Votes (Annotation 5 : Compteur dynamique aligné sur la base de données)
  const openVotes = useMemo(() => {
    if (!projects || !Array.isArray(projects)) return [];
    return projects.filter(p => {
      if (!p) return false;
      const st = String(p.status || '').toUpperCase().trim();
      return !['ARCHIVE', 'ARCHIVEE', 'CLOS', 'TERMINE', 'ADOPTE', 'REJETE'].includes(st);
    });
  }, [projects]);

  const totalOpenVotesCount = openVotes.length;

  const myPendingVotesCount = useMemo(() => {
    return openVotes.filter(p => {
      const votes = Array.isArray(p.votes) ? p.votes : [];
      const hasVoted = votes.some(v => {
        const voter = (typeof v?.user_name === 'string'
          ? v.user_name
          : (typeof v?.author === 'string'
            ? v.author
            : (typeof v?.name === 'string'
              ? v.name
              : (typeof v?.user === 'string'
                ? v.user
                : (v?.user?.name || v?.user?.prenom || ''))))).toLowerCase();
        return (
          (userMeta.lowerName && voter.includes(userMeta.lowerName)) ||
          (userMeta.lowerPrenom && voter.includes(userMeta.lowerPrenom)) ||
          (userMeta.id != null && (v.user_id === userMeta.id || v.member_id === userMeta.id))
        );
      });
      return !hasVoted;
    }).length;
  }, [openVotes, userMeta]);

  const isVotesOpen = votesExpanded || myPendingVotesCount > 0;

  return (
    <div className="flex flex-col w-full pb-16 space-y-5 min-w-0">

      {/* ========================================================================= */}
      {/* 1. EN-TÊTE ÉPURÉ & MODERNE                                                */}
      {/* ========================================================================= */}
      <header className="flex flex-col sm:flex-row sm:items-end justify-between gap-4 pb-2 border-b border-slate-200/70 dark:border-slate-800">
        <div className="space-y-1 min-w-0">
          <h1 className="font-display-lg text-2xl sm:text-3xl text-forest-deep dark:text-slate-100 tracking-tight font-bold">
            Magasin de tâches &amp; Votes
          </h1>
          <p className="text-xs sm:text-sm text-slate-500 dark:text-slate-400">
            Prenez librement une tâche (à distance ou sur place) : sa valeur en points grimpe tant qu'elle attend.
          </p>
        </div>

        <div className="flex items-center gap-2 shrink-0 flex-wrap">
          <button
            onClick={handleOpenCreateTask}
            className="inline-flex items-center gap-1.5 h-10 px-4 rounded-xl bg-emerald-700 hover:bg-emerald-800 text-white text-xs sm:text-sm font-bold shadow-xs transition-colors cursor-pointer whitespace-nowrap"
            type="button"
          >
            <span className="material-symbols-outlined text-[18px]">add</span>
            <span>Nouvelle tâche</span>
          </button>

          <button
            onClick={handleOpenCreateVote}
            className="inline-flex items-center gap-1.5 h-10 px-3.5 rounded-xl bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 text-slate-800 dark:text-slate-200 hover:bg-slate-50 text-xs sm:text-sm font-semibold transition-colors cursor-pointer whitespace-nowrap"
            type="button"
          >
            <span className="material-symbols-outlined text-[18px] text-emerald-700">how_to_vote</span>
            <span>Proposer un vote</span>
          </button>

          {isCoordinator && (
            <button
              onClick={() => setIsEmailDryRunOpen(true)}
              className="inline-flex items-center gap-1.5 h-10 px-3.5 rounded-xl bg-[#F6EFE0] hover:bg-[#EFE3C8] border border-[#DFCCA3] text-[#7A5416] text-xs sm:text-sm font-semibold transition-colors cursor-pointer whitespace-nowrap"
              type="button"
              title="Vérifier quels e-mails seraient envoyés sans rien envoyer à la famille"
            >
              <span className="material-symbols-outlined text-[18px]">mark_email_read</span>
              <span>{previewOnlyMode ? 'Aperçu e-mails (0 envoi)' : 'Simulateur e-mails'}</span>
            </button>
          )}

          <button
            onClick={() => window.print()}
            className="inline-flex items-center justify-center w-10 h-10 rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 text-slate-500 hover:text-slate-800 hover:bg-slate-50 transition-colors cursor-pointer"
            type="button"
            title="Imprimer / Exporter en PDF"
            aria-label="Exporter PDF"
          >
            <span className="material-symbols-outlined text-[19px]">print</span>
          </button>
        </div>
      </header>

      {/* ========================================================================= */}
      {/* 2. BANDEAU COMPACT ÉQUILIBRE DES POINTS (LIVE, ZERO DUMMY DATA)           */}
      {/* ========================================================================= */}
      {equityMembers.length > 0 && (
        <section className="flex items-center gap-2 overflow-x-auto pb-1 scrollbar-none">
          <span className="inline-flex items-center gap-1 text-[11px] font-bold uppercase tracking-wider text-slate-400 shrink-0 pr-1">
            <span className="material-symbols-outlined text-[15px] text-emerald-700">leaderboard</span>
            Points :
          </span>
          {equityMembers.map((m) => (
            <button
              key={m.member_id || m.prenom}
              type="button"
              onClick={() => {
                const slug = String(m.prenom || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
                setSelectedAssignee((prev) => (prev === slug ? 'all' : slug));
                setWorkflowFilter('ALL');
              }}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs border transition-colors shrink-0 cursor-pointer ${
                selectedAssignee === String(m.prenom || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
                  ? 'bg-emerald-700 text-white border-emerald-700 font-bold'
                  : 'bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 border-slate-200 dark:border-slate-700 hover:border-emerald-300'
              }`}
              title={`${m.name} : ${formatPointsFr(m.charge_points_completed || 0)} pts réalisés · ${m.active_tasks_count || 0} en cours`}
            >
              <span className="font-semibold">{m.prenom}</span>
              <span className={`font-bold ${
                selectedAssignee === String(m.prenom || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
                  ? 'text-emerald-100'
                  : 'text-emerald-700'
              }`}>
                {formatPointsFr(m.charge_points_completed || 0)} pt{Number(m.charge_points_completed || 0) > 1 ? 's' : ''}
              </span>
            </button>
          ))}
        </section>
      )}

      {/* ========================================================================= */}
      {/* 3. SCRUTINS & DÉLIBÉRATIONS (Compact & dépliable — 100% fonctionnalités)   */}
      {/* ========================================================================= */}
      <section className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/80 dark:border-slate-800 shadow-2xs overflow-hidden">
        <div
          role="button"
          tabIndex={0}
          onClick={() => setVotesExpanded((prev) => !prev)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault();
              setVotesExpanded((prev) => !prev);
            }
          }}
          className="px-4 sm:px-5 py-3.5 flex items-center justify-between gap-3 cursor-pointer hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors"
        >
          <div className="flex items-center gap-2.5 min-w-0 flex-wrap">
            <span className="w-8 h-8 rounded-xl bg-sage-soft text-primary flex items-center justify-center shrink-0">
              <span className="material-symbols-outlined text-[19px]">how_to_vote</span>
            </span>
            <h2 className="text-sm sm:text-base font-bold text-forest-deep dark:text-slate-100">
              Scrutins &amp; Délibérations
            </h2>
            {myPendingVotesCount > 0 ? (
              <span className="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-amber-100 text-amber-900 border border-amber-300">
                {myPendingVotesCount} vote{myPendingVotesCount > 1 ? 's' : ''} attendu{myPendingVotesCount > 1 ? 's' : ''}
              </span>
            ) : (
              <span className="text-xs text-slate-500">
                {totalOpenVotesCount > 0 ? `${totalOpenVotesCount} en cours` : `${voteCounts.ARCHIVED} archivé${voteCounts.ARCHIVED > 1 ? 's' : ''}`}
              </span>
            )}
          </div>

          <span className="material-symbols-outlined text-slate-400 text-[20px] shrink-0">
            {isVotesOpen ? 'expand_less' : 'expand_more'}
          </span>
        </div>

        {isVotesOpen && (
          <div className="px-4 sm:px-5 pb-4 pt-2 border-t border-slate-100 dark:border-slate-800 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="inline-flex items-center rounded-xl bg-slate-100 dark:bg-slate-800 p-1">
                <button
                  type="button"
                  onClick={() => {
                    setVoteFilter('OPEN');
                    setActiveVoteIndex(0);
                  }}
                  className={`px-3 py-1 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
                    voteFilter !== 'ARCHIVED'
                      ? 'bg-white dark:bg-slate-700 text-slate-900 dark:text-white shadow-2xs font-bold'
                      : 'text-slate-500 hover:text-slate-800'
                  }`}
                >
                  Actifs ({voteCounts.OPEN + voteCounts.PROPOSED + voteCounts.PENDING_VALIDATION})
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setVoteFilter('ARCHIVED');
                    setActiveVoteIndex(0);
                  }}
                  className={`px-3 py-1 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
                    voteFilter === 'ARCHIVED'
                      ? 'bg-white dark:bg-slate-700 text-slate-900 dark:text-white shadow-2xs font-bold'
                      : 'text-slate-500 hover:text-slate-800'
                  }`}
                >
                  Historique ({voteCounts.ARCHIVED})
                </button>
              </div>

              <div className="flex items-center gap-2">
                {votesList.length > 1 && (
                  <div className="flex items-center gap-1">
                    <span className="text-xs text-slate-500 mr-1">{currentVote?.number}</span>
                    <button
                      onClick={() => setActiveVoteIndex((prev) => (prev > 0 ? prev - 1 : votesList.length - 1))}
                      className="w-8 h-8 rounded-lg border border-slate-200 text-slate-600 flex items-center justify-center hover:bg-slate-50 cursor-pointer"
                      title="Précédent"
                      type="button"
                    >
                      <span className="material-symbols-outlined text-[18px]">chevron_left</span>
                    </button>
                    <button
                      onClick={() => setActiveVoteIndex((prev) => (prev < votesList.length - 1 ? prev + 1 : 0))}
                      className="w-8 h-8 rounded-lg border border-slate-200 text-slate-600 flex items-center justify-center hover:bg-slate-50 cursor-pointer"
                      title="Suivant"
                      type="button"
                    >
                      <span className="material-symbols-outlined text-[18px]">chevron_right</span>
                    </button>
                  </div>
                )}
              </div>
            </div>

            {loading && (!projects || projects.length === 0) ? (
              <VoteCardSkeleton />
            ) : currentVote ? (
              <div
                onClick={() => {
                  setSelectedVoteForModal(currentVote);
                  setIsRoofVoteModalOpen(true);
                }}
                className="bg-slate-50/70 dark:bg-slate-800/40 rounded-xl p-4 border border-slate-200/80 hover:border-emerald-300 transition-all cursor-pointer group flex flex-col gap-3"
              >
                <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-2">
                  <div className="space-y-1 min-w-0">
                    <h3 className="text-sm sm:text-base text-forest-deep font-bold group-hover:text-primary transition-colors">
                      {currentVote.title}
                    </h3>
                    {currentVote.description && (
                      <p className="text-xs text-slate-600 line-clamp-2">{currentVote.description}</p>
                    )}
                  </div>
                  <span className="text-xs font-semibold text-slate-600 shrink-0">{currentVote.participationText}</span>
                </div>

                <WhatsAppPollView
                  project={currentVote}
                  currentUser={currentUser}
                  compact={true}
                  readOnly={true}
                  onCastVote={null}
                  showPendingVoters={true}
                  showQuorumNotice={false}
                />

                <div className="pt-2 border-t border-slate-200/60 flex items-center justify-between gap-2 flex-wrap">
                  <span className="text-xs text-slate-500">Par {currentVote.reporter.name}</span>
                  {renderVoteActionButton(currentVote)}
                </div>
              </div>
            ) : (
              <div className="text-center py-6 text-xs text-slate-500">
                Aucun scrutin dans cette vue.
              </div>
            )}
          </div>
        )}
      </section>

      {/* ========================================================================= */}
      {/* 4. ONGLETS UNIFIÉS + BARRE DE RECHERCHE & FILTRES COMPACTE                */}
      {/* ========================================================================= */}
      <section className="space-y-3 min-w-0">
        {/* Onglets horizontaux fluides sur mobile */}
        <div className="flex items-center gap-1.5 overflow-x-auto pb-1 scrollbar-none">
          {[
            { id: 'ALL', label: 'Toutes', count: nbActive, icon: 'apps', activeCls: 'bg-slate-900 text-white' },
            { id: 'MARKET', label: 'Magasin libre', count: countMarket, icon: 'storefront', activeCls: 'bg-emerald-700 text-white' },
            { id: 'MINE', label: 'Mes tâches', count: countMine, icon: 'person', activeCls: 'bg-sky-700 text-white' },
            { id: 'REVIEW', label: 'À arbitrer', count: countReview, icon: 'gavel', activeCls: 'bg-amber-600 text-white' },
            { id: 'ARCHIVED', label: 'Archivées', count: nbArchived, icon: 'inventory_2', activeCls: 'bg-slate-600 text-white' },
          ].map((tab) => {
            const active = workflowFilter === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setWorkflowFilter(tab.id)}
                className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs sm:text-sm font-semibold transition-all cursor-pointer shrink-0 whitespace-nowrap border ${
                  active
                    ? `${tab.activeCls} border-transparent shadow-xs font-bold`
                    : 'bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-800 hover:bg-slate-50'
                }`}
              >
                <span className="material-symbols-outlined text-[16px]">{tab.icon}</span>
                <span>{tab.label}</span>
                <span
                  className={`text-[11px] px-1.5 py-0.5 rounded-full font-bold ${
                    active ? 'bg-white/20 text-white' : 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300'
                  }`}
                >
                  {tab.count}
                </span>
              </button>
            );
          })}
        </div>

        {/* Barre compacte : Recherche + Sur place/Distance + Tri + Bouton Filtres dépliable */}
        <div className="flex flex-col md:flex-row items-stretch md:items-center gap-2.5 min-w-0">
          <div className="relative flex-1 min-w-0">
            <span className="material-symbols-outlined absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400 text-[19px]">
              search
            </span>
            <input
              id="taskSearchInput"
              type="text"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              placeholder="Rechercher une tâche..."
              className="w-full h-10 pl-10 pr-3.5 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-xl text-xs sm:text-sm text-on-surface focus:outline-none focus:ring-2 focus:ring-emerald-500/40 focus:border-emerald-500"
            />
          </div>

          <div className="flex items-center gap-2 flex-wrap sm:flex-nowrap shrink-0">
            {/* Segmented Sur place / À distance */}
            <div className="inline-flex items-center rounded-xl bg-slate-100 dark:bg-slate-800 p-1 shrink-0">
              {[
                { val: 'all', label: 'Tout' },
                { val: 'onsite', label: 'Sur place' },
                { val: 'remote', label: 'Distance' },
              ].map((opt) => (
                <button
                  key={opt.val}
                  type="button"
                  onClick={() => setSelectedPresence(opt.val)}
                  className={`px-2.5 py-1 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
                    selectedPresence === opt.val
                      ? 'bg-white dark:bg-slate-700 text-slate-900 dark:text-white shadow-2xs font-bold'
                      : 'text-slate-500 hover:text-slate-800'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            {/* Tri compact + Bouton Filtres côte à côte sur mobile */}
            <div className="flex items-center gap-2 w-full sm:w-auto min-w-0">
              <div className="flex-1 sm:flex-initial sm:w-44 min-w-0">
                <CustomSelect
                  value={sortBy}
                  onChange={(e) => setSortBy(e.target.value)}
                  options={[
                    { value: 'points_desc', label: 'Points (valeur ↓)', icon: 'stars' },
                    { value: 'urgency', label: 'Urgence ↓', icon: 'schedule' },
                    { value: 'deadline', label: 'Échéance ↑', icon: 'event' },
                    { value: 'updated', label: 'Récents', icon: 'update' },
                    { value: 'budget_desc', label: 'Budget ↓', icon: 'euro' },
                  ]}
                  className="h-10 text-xs"
                />
              </div>

              {/* Bouton Filtres avancés */}
              <button
                type="button"
                onClick={() => setShowAdvancedFilters((prev) => !prev)}
                className={`h-10 px-3 rounded-xl border text-xs font-semibold inline-flex items-center gap-1.5 transition-colors cursor-pointer shrink-0 ${
                  showAdvancedFilters || activeAdvancedFiltersCount > 0
                    ? 'bg-emerald-50 border-emerald-300 text-emerald-900 font-bold'
                    : 'bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-700 text-slate-700 hover:bg-slate-50'
                }`}
              >
                <span className="material-symbols-outlined text-[17px]">tune</span>
                <span>Filtres</span>
                {activeAdvancedFiltersCount > 0 && (
                  <span className="px-1.5 py-0.5 rounded-full bg-emerald-700 text-white text-[10px] font-bold">
                    {activeAdvancedFiltersCount}
                  </span>
                )}
              </button>
            </div>
          </div>
        </div>

        {/* Panneau Filtres avancés (masqué par défaut pour alléger l'écran, 100% filtres préservés) */}
        {showAdvancedFilters && (
          <div className="p-4 bg-white dark:bg-slate-900 rounded-2xl border border-slate-200/90 dark:border-slate-800 space-y-3 animate-in fade-in duration-150">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              <div className="flex flex-col gap-1">
                <label className="text-[11px] font-bold uppercase tracking-wider text-slate-500" htmlFor="urgencyFilter">
                  Urgence
                </label>
                <CustomSelect
                  id="urgencyFilter"
                  value={selectedPriority}
                  onChange={(e) => setSelectedPriority(e.target.value)}
                  options={[
                    { value: 'Toutes', label: `Toutes (${countsByPriority.Toutes || 0})` },
                    ...URGENCY_OPTIONS.map((u) => ({ value: u.value, label: `${u.shortLabel} (${countsByPriority[u.value] || 0})` })),
                  ]}
                  className="h-10 text-xs"
                />
              </div>

              <div className="flex flex-col gap-1">
                <label className="text-[11px] font-bold uppercase tracking-wider text-slate-500" htmlFor="difficultyFilter">
                  Difficulté
                </label>
                <CustomSelect
                  id="difficultyFilter"
                  value={selectedDifficulty}
                  onChange={(e) => setSelectedDifficulty(e.target.value)}
                  options={[
                    { value: 'Toutes', label: 'Toutes les difficultés' },
                    ...DIFFICULTY_OPTIONS.map((d) => ({ value: d.value, label: d.label })),
                  ]}
                  className="h-10 text-xs"
                />
              </div>

              <div className="flex flex-col gap-1">
                <label className="text-[11px] font-bold uppercase tracking-wider text-slate-500" htmlFor="subjectFilter">
                  Lieu / Sujet
                </label>
                <CustomSelect
                  id="subjectFilter"
                  value={selectedSubject}
                  onChange={(e) => setSelectedSubject(e.target.value)}
                  options={[
                    { value: 'all', label: 'Tous les sujets' },
                    { value: 'Presbytère', label: 'Presbytère' },
                    { value: 'Rosings', label: 'Rosings' },
                    { value: 'Piscine', label: 'Piscine' },
                    { value: 'Jardin & Espaces Verts', label: 'Jardin & Espaces Verts' },
                    { value: 'Petites cabanes', label: 'Petites cabanes' },
                    { value: 'Hangar à meuble', label: 'Hangar à meuble' },
                    { value: 'SCI & Administratif', label: 'SCI & Administratif' },
                  ]}
                  className="h-10 text-xs"
                />
              </div>

              <div className="flex flex-col gap-1">
                <label className="text-[11px] font-bold uppercase tracking-wider text-slate-500" htmlFor="assigneeFilter">
                  Associé
                </label>
                <CustomSelect
                  id="assigneeFilter"
                  value={selectedAssignee}
                  onChange={(e) => setSelectedAssignee(e.target.value)}
                  options={memberFilterOptions.map((m) => ({ value: m.id, label: m.label }))}
                  className="h-10 text-xs"
                />
              </div>

              <div className="flex flex-col gap-1 sm:col-span-2 lg:col-span-4">
                <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                  Labels de domaine
                </span>
                <div className="flex flex-wrap gap-1.5">
                  <button
                    type="button"
                    onClick={() => setSelectedLabel('all')}
                    className={`px-2.5 py-1 rounded-full text-xs font-semibold border transition-colors cursor-pointer ${
                      selectedLabel === 'all'
                        ? 'bg-emerald-700 text-white border-emerald-700'
                        : 'bg-white text-slate-600 border-slate-200 hover:border-emerald-300'
                    }`}
                  >
                    Tous les labels
                  </button>
                  {TASK_DOMAIN_LABELS.map((lbl) => (
                    <button
                      key={lbl}
                      type="button"
                      onClick={() => setSelectedLabel((prev) => (prev === lbl ? 'all' : lbl))}
                      className={`px-2.5 py-1 rounded-full text-xs font-semibold border transition-colors cursor-pointer ${
                        selectedLabel === lbl
                          ? 'bg-emerald-700 text-white border-emerald-700'
                          : 'bg-white text-slate-600 border-slate-200 hover:border-emerald-300'
                      }`}
                    >
                      {lbl}
                    </button>
                  ))}
                </div>
              </div>
            </div>

            {(activeAdvancedFiltersCount > 0 || searchTerm || selectedPresence !== 'all') && (
              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={handleResetFilters}
                  className="text-xs font-semibold text-emerald-700 hover:underline cursor-pointer"
                >
                  Réinitialiser les filtres
                </button>
              </div>
            )}
          </div>
        )}
      </section>

      {/* ========================================================================= */}
      {/* 5. GRILLE DES TÂCHES                                                      */}
      {/* ========================================================================= */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3.5 sm:gap-4" id="tasksContainer">
        {loading && (!tasks || tasks.length === 0) ? (
          <TasksContainerSkeleton count={4} />
        ) : sortedTasks.length === 0 ? (
          <div className="col-span-full bg-white dark:bg-slate-900 border border-slate-200/80 rounded-2xl p-8 flex flex-col items-center justify-center text-center py-12 space-y-3">
            <div className="w-12 h-12 rounded-2xl bg-slate-100 flex items-center justify-center text-slate-500">
              <span className="material-symbols-outlined text-[24px]">
                {workflowFilter === 'MARKET' ? 'storefront' : workflowFilter === 'ARCHIVED' ? 'inventory_2' : 'task_alt'}
              </span>
            </div>
            <div className="space-y-1">
              <h3 className="text-sm sm:text-base font-bold text-slate-900 dark:text-slate-100">
                {workflowFilter === 'MARKET'
                  ? 'Le Magasin libre est vide pour le moment'
                  : workflowFilter === 'MINE'
                  ? 'Aucune tâche active à votre nom'
                  : workflowFilter === 'REVIEW'
                  ? 'Aucune tâche en attente d’arbitrage'
                  : workflowFilter === 'ARCHIVED'
                  ? 'Aucune tâche archivée'
                  : 'Aucune tâche ne correspond à ces filtres'}
              </h3>
              <p className="text-xs text-slate-500 max-w-sm">
                {workflowFilter === 'MARKET'
                  ? 'Toutes les tâches actives ont déjà trouvé preneur, ou attendent d’être publiées au Magasin.'
                  : 'Proposez une nouvelle tâche ou ajustez vos filtres pour explorer le reste.'}
              </p>
            </div>
            {workflowFilter !== 'ARCHIVED' && (
              <div className="flex items-center gap-2 flex-wrap justify-center pt-1">
                {activeAdvancedFiltersCount > 0 || searchTerm || selectedPresence !== 'all' ? (
                  <button
                    type="button"
                    onClick={handleResetFilters}
                    className="h-9 px-4 rounded-xl border border-slate-300 text-slate-700 hover:bg-slate-50 text-xs font-semibold cursor-pointer"
                  >
                    Effacer les filtres
                  </button>
                ) : null}
                <button
                  type="button"
                  onClick={handleOpenCreateTask}
                  className="h-9 px-4 rounded-xl bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-bold inline-flex items-center gap-1.5 cursor-pointer"
                >
                  <span className="material-symbols-outlined text-[16px]">add</span>
                  <span>Nouvelle tâche</span>
                </button>
              </div>
            )}
          </div>
        ) : (
          sortedTasks.map((t) => (
            <TaskCard
              key={t.id}
              task={t}
              currentUser={currentUser}
              onOpen={(taskToOpen) => handleOpenInspectTask(taskToOpen)}
              onClaim={handleQuickClaim}
              claiming={claimingTaskId === t.id}
            />
          ))
        )}
      </div>

      {/* ========================================================================= */}
      {/* 7. MODALES CONNECTÉES                                                     */}
      {/* ========================================================================= */}

      {/* Modale de Vote Unifiée avec Projet Dynamique & ErrorBoundary (Annotations 1 & 9) */}
      <VoteRoofModal
        isOpen={isRoofVoteModalOpen}
        onClose={() => {
          setIsRoofVoteModalOpen(false);
          setSelectedVoteForModal(null);
          setIsVoteModalInitialEditing(false);
        }}
        currentUser={currentUser}
        initialEditing={isVoteModalInitialEditing}
        project={selectedVoteForModal || currentVote}
        onVoteSubmit={handleVoteRoofSubmit}
        onVoteDeleted={handleVoteDeleted}
        onProjectCreated={handleProjectCreated}
      />

      {/* Modale de Consultation et Édition Détaillée de Tâche Unifiée (Annotation 16) */}
      {isTaskModalOpen && (
        <TaskDetailModal
          isOpen={isTaskModalOpen}
          task={inspectingTask}
          isEditing={isTaskEditingDirect}
          initialMode={isTaskEditingDirect ? 'edit' : 'view'}
          onClose={() => {
            setIsTaskModalOpen(false);
            setInspectingTask(null);
            setIsTaskEditingDirect(false);
          }}
          currentUser={currentUser}
          onTaskUpdated={handleTaskUpdated}
          onTaskDeleted={handleTaskDeleted}
          onProjectCreated={handleProjectCreated}
          onTaskCreated={handleTaskCreated}
        />
      )}

      {/* Tiroir Latéral Coordinateur : Centre de test & prévisualisation des e-mails (Mode Dry-Run) */}
      {isCoordinator && isEmailDryRunOpen && (
        <div
          className="fixed inset-0 z-[80] bg-slate-950/60 backdrop-blur-xs flex justify-end animate-in fade-in duration-150"
          role="dialog"
          aria-modal="true"
          aria-label="Centre de test et prévisualisation des e-mails"
          onClick={() => setIsEmailDryRunOpen(false)}
        >
          <div
            className="w-full max-w-3xl h-full bg-[#F6F2EA] border-l border-[#DDD5C7] shadow-2xl flex flex-col overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-5 py-3.5 border-b border-[#DDD5C7] bg-[#FCFBF8] flex items-center justify-between gap-3 shrink-0">
              <div className="text-xs font-semibold text-[#535B55] uppercase tracking-wider">
                Coordination · Mode Test E-mails (Dry-Run)
              </div>
              <button
                type="button"
                onClick={() => setIsEmailDryRunOpen(false)}
                className="inline-flex items-center gap-1 text-xs font-semibold text-[#535B55] hover:text-[#1C2320] px-2.5 py-1 rounded-[6px] hover:bg-[#EDE7DB] transition-colors cursor-pointer"
              >
                <span>Fermer</span>
                <span className="material-symbols-outlined text-[16px]">close</span>
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-4 sm:p-6">
              <EmailDryRunTesterPanel compact />
            </div>
          </div>
        </div>
      )}

    </div>
  );
}
