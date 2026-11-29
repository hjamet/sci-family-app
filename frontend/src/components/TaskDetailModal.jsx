import React, { useState, useEffect, useRef, useCallback } from 'react';
import { createPortal } from 'react-dom';
import {
  fetchTaskById,
  fetchTasks,
  updateTask,
  createTask,
  createProject,
  closeTask,
  deleteTask,
  validateTask,
  invalidateTask,
  acceptTask,
  rejectTask,
  requestTaskValidation,
  fetchTaskComments,
  addTaskComment,
  reactToTaskComment,
  uploadTaskDocuments,
  deleteDocument,
  invalidateCache,
  invalidateApiCache,
  fetchTaskRecommendations,
  claimTask,
  claimTaskOnsite,
  validateMemberExpense,
  rejectMemberExpense,
} from '../api';
import {
  URGENCY_OPTIONS,
  DIFFICULTY_OPTIONS,
  DIFFICULTY_LEVELS,
  DEFAULT_COLLECTIVE_MEMBERS,
  TASK_DOMAIN_LABELS,
  normalizeUrgency,
  normalizeDifficulty,
  getUrgencyMeta,
  getDifficultyMeta,
  getDifficultyPoints,
  isTaskOnsite,
  isTaskInMarket,
  isTaskInOnsitePool,
  getTaskPointsMeta,
  getTaskPointsShare,
  formatPointsFr,
  getCollectiveProgress,
  hasUserDoneCollectivePart,
} from '../utils/taskTaxonomy';
import {
  isTaskPendingValidation,
  isTaskProposed,
  getTaskColorCategory,
  getTaskStatusMeta,
  isTaskAssignedToUser,
  isTaskOpen,
  resolveUserMeta,
  resolveMemberDisplayName,
} from '../utils/taskAssignment';
import CustomSelect from './CustomSelect';
import DocumentViewerModal from './DocumentViewerModal';
import UploadDocumentModal from './UploadDocumentModal';
import SelectExistingDocumentModal from './SelectExistingDocumentModal';
import FamilyChat from './common/FamilyChat';
import { MarkdownContent } from './common/RichTextEditor';
import KeyValueAttachmentList, { parseKeyValues } from './common/KeyValueAttachmentList';
import { parseTaskMarkdown } from '../utils/taskMarkdownParser';
import DiscardChangesModal from './common/DiscardChangesModal';
import TaskEquityAssignmentSelector from './common/TaskEquityAssignmentSelector';
import { KeyValuesEditor, ExternalLinksEditor } from './common/ModalSharedEditors';

const SUBJECTS = [
  'Presbytère',
  'Rosings',
  'Piscine',
  'Jardin & Espaces Verts',
  'Petites cabanes',
  'Hangar à meuble',
  'SCI & Administratif',
];

export const CHARGES = DIFFICULTY_LEVELS;
export const COMPLEXITIES = CHARGES;

const ALL_MEMBERS = [
  'Henri Jamet',
  'Joséphine Jamet',
  'Hortense Jamet',
  'Marguerite Jamet',
  'Eugénie Jamet',
  'Frédéric Jamet',
  'Élisabeth Jamet',
];

function parseChecklistItems(raw) {
  if (Array.isArray(raw)) return raw;
  if (typeof raw === 'string' && raw.trim()) {
    try {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) return parsed;
    } catch (_) {}
  }
  return [];
}

function parseTaskDocuments(raw) {
  if (Array.isArray(raw)) return raw;
  if (typeof raw === 'string' && raw.trim()) {
    try {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) return parsed;
      if (typeof parsed === 'object' && parsed !== null) return [parsed];
    } catch (_) {
      return raw.split(',').map((s) => s.trim()).filter(Boolean).map((name) => ({ filename: name, name }));
    }
  }
  return [];
}

function normalizeDocItem(docItem, idx = 0) {
  if (!docItem) return null;
  if (typeof docItem === 'string') {
    const isUploadOrHttp = docItem.startsWith('/uploads/') || docItem.startsWith('http') || docItem.startsWith('/api/');
    const url = isUploadOrHttp ? docItem : `/api/documents/${encodeURIComponent(docItem)}/download`;
    const cleanBasename = docItem.split('/').pop().replace(/^[a-f0-9]{32}_/, '') || docItem;
    const isImg = Boolean(cleanBasename.match(/\.(png|jpe?g|webp|gif|svg|bmp|ico)$/i));
    const isText = Boolean(cleanBasename.match(/\.(txt|log|md|json)$/i));
    const properFilename = isImg || isText || cleanBasename.includes('.') ? cleanBasename : `${cleanBasename}.pdf`;
    return {
      id: docItem,
      name: cleanBasename,
      filename: properFilename,
      file_url: url,
      url: url,
      type: isImg ? 'Image' : (isText ? 'Text' : 'PDF'),
      file_type: isImg ? 'image/jpeg' : (isText ? 'text/plain' : 'application/pdf'),
      size: '',
    };
  }
  const url = docItem.file_url || docItem.url || (docItem.id ? `/api/documents/${docItem.id}/download` : (docItem.filename?.startsWith('/uploads/') ? docItem.filename : ''));
  const rawName = docItem.name || docItem.filename || docItem.title || (url ? url.split('/').pop() : `Document_${idx + 1}`);
  const cleanName = String(rawName).replace(/^[a-f0-9]{32}_/, '');

  const mime = String(
    docItem.mimeType ||
    docItem.mime_type ||
    docItem.mimetype ||
    docItem.file_type ||
    docItem.contentType ||
    docItem.content_type ||
    ''
  ).toLowerCase();

  const isImgMime = mime.startsWith('image/');
  const isTextMime = mime.startsWith('text/') || mime === 'application/json';
  const isPdfMime = mime === 'application/pdf';

  const checkImg = (s) => Boolean(String(s || '').match(/\.(png|jpe?g|webp|gif|svg|bmp|ico)$/i));
  const checkText = (s) => Boolean(String(s || '').match(/\.(txt|log|md|json)$/i));
  const checkPdf = (s) => Boolean(String(s || '').match(/\.pdf$/i));

  const isImg = isImgMime || checkImg(cleanName) || checkImg(rawName) || checkImg(docItem.filename) || checkImg(url) || docItem.type === 'Image' || docItem.type === 'image';
  const isText = !isImg && (isTextMime || checkText(cleanName) || checkText(rawName) || checkText(docItem.filename) || docItem.type === 'Text' || docItem.type === 'text');
  const isPdf = !isImg && !isText && (isPdfMime || checkPdf(cleanName) || checkPdf(rawName) || checkPdf(docItem.filename) || docItem.type === 'PDF' || docItem.type === 'pdf');

  const detectedType = isImg ? 'Image' : (isText ? 'Text' : 'PDF');
  const properFilename = isImg || isText || isPdf || cleanName.includes('.') ? cleanName : `${cleanName}.pdf`;

  return {
    ...docItem,
    id: docItem.id || url || `doc-${idx}`,
    name: cleanName,
    filename: properFilename,
    file_url: url,
    url: url,
    type: detectedType,
    file_type: isImg ? (docItem.file_type || docItem.mime_type || docItem.mimeType || 'image/jpeg') : (isText ? 'text/plain' : (docItem.file_type || 'application/pdf')),
    size: docItem.size || '',
  };
}

export default function TaskDetailModal({
  isOpen,
  task: initialTask,
  onClose,
  currentUser = 'Henri Jamet',
  onTaskUpdated,
  onTaskDeleted,
  onProjectCreated,
  onTaskCreated,
  initialMode = 'view',
  isEditing = false,
  isBugReport = false,
  tempUploadedDocIds = [],
}) {
  const isVoteInitiative = !!(initialTask?.isVoteInitiative || initialTask?.isVote || initialTask?.is_project);
  const isBugReportEffective = Boolean(isBugReport || initialTask?.isBugReport);
  const isNewTask = !initialTask || !initialTask.id;
  const startInEditMode = isNewTask || isEditing || initialMode === 'edit';

  const currentUserName = typeof currentUser === 'object'
    ? (currentUser?.name || currentUser?.prenom || '')
    : (currentUser || '');
  let resolvedUserName = currentUserName;
  if (!resolvedUserName) {
    try {
      resolvedUserName = localStorage.getItem('sci_user') || '';
    } catch (_) {}
  }
  const isCoordinator = Boolean(
    currentUser?.is_coordinator === true ||
    currentUser?.is_coordinator === 'true' ||
    currentUser?.is_coordinator === 1 ||
    resolvedUserName.toLowerCase().includes('henri') ||
    resolvedUserName.toLowerCase().includes('joséphine') ||
    resolvedUserName.toLowerCase().includes('josephine')
  );

  // Détection infaillible d'Henri Jamet (Annotation 3)
  const isHenri = Boolean(
    currentUser?.prenom === 'Henri' ||
    currentUser?.id === 1 ||
    (currentUser?.name && currentUser.name.toLowerCase().includes('henri')) ||
    (typeof currentUser === 'string' && currentUser.toLowerCase().includes('henri')) ||
    resolvedUserName.toLowerCase().includes('henri') ||
    currentUser?.is_coordinator
  );

  const userMeta = resolveUserMeta(currentUser);
  const currentUserId = currentUser?.id ?? userMeta?.id;

  // --- STATE HOOKS (Déclarés en tête absolue pour immunité totale contre la Temporal Dead Zone) ---
  const [task, setTask] = useState(initialTask || {});
  const [mode, setMode] = useState(startInEditMode ? 'edit' : (initialMode || 'view')); // 'view' | 'edit'
  const [isArbitratingExpense, setIsArbitratingExpense] = useState(false);
  const [isMobileChatOpen, setIsMobileChatOpen] = useState(false);

  // Edit Mode Form State
  const [editTitle, setEditTitle] = useState('');
  const [editDescription, setEditDescription] = useState('');
  const [editSubject, setEditSubject] = useState('Presbytère');
  const [editComplexity, setEditComplexity] = useState('Modérée');
  const [editPriority, setEditPriority] = useState(initialTask?.priority || 'Normale');
  const [editDeadline, setEditDeadline] = useState(initialTask?.deadline ? initialTask.deadline.slice(0, 10) : '');
  const [editStatus, setEditStatus] = useState(initialTask?.status || 'A_FAIRE');
  const [editMembers, setEditMembers] = useState([]);
  const [editChecklist, setEditChecklist] = useState([]);
  const [editVoteOptions, setEditVoteOptions] = useState([]);
  const [editDocuments, setEditDocuments] = useState([]);
  const [editExternalLinks, setEditExternalLinks] = useState([]);
  const [editKeyValues, setEditKeyValues] = useState([]);
  const [editOnsitePresence, setEditOnsitePresence] = useState(isBugReportEffective ? false : (initialTask?.onsite_presence !== undefined ? initialTask.onsite_presence !== false : true));
  const [editIsRecurring, setEditIsRecurring] = useState(false);
  const [editRecurrenceInterval, setEditRecurrenceInterval] = useState(1);
  const [editRecurrenceUnit, setEditRecurrenceUnit] = useState('semaines');
  const [editAutoAssignByWorkload, setEditAutoAssignByWorkload] = useState(false);
  const [editIsCollective, setEditIsCollective] = useState(Boolean(initialTask?.is_collective));
  const [editLabels, setEditLabels] = useState(() => (Array.isArray(initialTask?.labels) ? initialTask.labels : []));
  const [customLabelInput, setCustomLabelInput] = useState('');

  // Modale de Co-Validation (seul(e) ou avec aide + partage uniforme décimal des points)
  const [coValOpen, setCoValOpen] = useState(false);
  const [coValActionSource, setCoValActionSource] = useState('submit'); // 'submit' | 'claim_complete'
  const [coValMode, setCoValMode] = useState('solo'); // 'solo' | 'shared'
  const [coValContributors, setCoValContributors] = useState([]);
  const [coValNotes, setCoValNotes] = useState('');
  const [coValSubmitting, setCoValSubmitting] = useState(false);
  const [editPublishToMarket, setEditPublishToMarket] = useState(() => {
    if (isBugReportEffective || isVoteInitiative) return false;
    if (isNewTask) return true;
    return isTaskInMarket(initialTask);
  });
  const [editBudget, setEditBudget] = useState(
    initialTask?.budget && Number(initialTask.budget) > 0 ? String(initialTask.budget) : ''
  );
  const [savingEdit, setSavingEdit] = useState(false);

  // Attribution directe en mode consultation (Annotation 1)
  const [isEditingAssignment, setIsEditingAssignment] = useState(false);
  const [viewAssignedMembers, setViewAssignedMembers] = useState(() => {
    if (Array.isArray(initialTask?.assigned_members) && initialTask.assigned_members.length > 0) {
      return initialTask.assigned_members;
    }
    if (initialTask?.assignee) return [initialTask.assignee];
    return [];
  });
  const [viewAutoAssign, setViewAutoAssign] = useState(Boolean(initialTask?.auto_assign_by_workload));
  const [isSavingDirectAssignment, setIsSavingDirectAssignment] = useState(false);
  const [allTasksList, setAllTasksList] = useState([]);
  const [showDiscardModal, setShowDiscardModal] = useState(false);

  // Import Markdown (Annotation 3 : Réservé à Henri Jamet)
  const [isMarkdownImportOpen, setIsMarkdownImportOpen] = useState(false);
  const [markdownImportText, setMarkdownImportText] = useState('');
  const [markdownImportError, setMarkdownImportError] = useState('');
  const [importSuccessBanner, setImportSuccessBanner] = useState('');

  // Commentaires (avec message d'accueil si nouvelle création, ou task.comments si existant)
  const [comments, setComments] = useState(() => {
    if (initialTask?.comments && Array.isArray(initialTask.comments) && initialTask.comments.length > 0) {
      return initialTask.comments;
    }
    if (isNewTask) {
      return [
        {
          id: 'welcome-1',
          author_name: 'Coordination SCI',
          content: isVoteInitiative 
            ? "Fil de concertation ouvert pour cette initiative. Vous pouvez échanger avec les associés avant et pendant le vote."
            : "Fil de discussion ouvert pour la préparation et le suivi de cette mission.",
          created_at: new Date().toISOString(),
          reactions: {},
        }
      ];
    }
    return [];
  });

  // Visionneuse universelle intégrée (Annotation 9)
  const [viewerDoc, setViewerDoc] = useState(null);
  const [isViewerOpen, setIsViewerOpen] = useState(false);

  // Recommandations d'équité, présence & expertise dynamiques
  const [recommendations, setRecommendations] = useState([]);
  const [presenceDecision, setPresenceDecision] = useState(null);
  const [leaveInOnsitePool, setLeaveInOnsitePool] = useState(false);
  const [viewOnsitePool, setViewOnsitePool] = useState(false);
  const [claimingOnsite, setClaimingOnsite] = useState(false);
  const [loadingRecs, setLoadingRecs] = useState(false);
  const [selectedValidationMembers, setSelectedValidationMembers] = useState([]);

  // Upload modal et drag & drop
  const [isUploadDocModalOpen, setIsUploadDocModalOpen] = useState(false);
  const [isSelectExistingDocModalOpen, setIsSelectExistingDocModalOpen] = useState(false);
  const [droppedFileForUpload, setDroppedFileForUpload] = useState(null);
  const [uploadingDoc, setUploadingDoc] = useState(false);
  const [dragOver, setDragOver] = useState(false);

  // Close Protocol Modal State
  const [isClosingModalOpen, setIsClosingModalOpen] = useState(false);
  const [closeNotes, setCloseNotes] = useState('');
  const [closingSubmitting, setClosingSubmitting] = useState(false);

  // --- REFS ---
  const isSavedRef = useRef(false);
  const isDeletedRef = useRef(false);
  const tempDocIdsRef = useRef(tempUploadedDocIds || initialTask?.tempUploadedDocIds || []);
  const descriptionTextareaRef = useRef(null);
  const fileUploadRef = useRef(null);
  const fileUploadEditRef = useRef(null);
  const validationSectionRef = useRef(null);
  const hasPrefilledNewAssigneeRef = useRef(false);

  // --- VARIABLES DÉPENDANTES DU STATE / PROPS ---
  const isAssignedToCurrentUser = Boolean(
    (currentUserId != null && (
      Number(task?.assigned_to) === Number(currentUserId) ||
      Number(task?.assigned_to_id) === Number(currentUserId) ||
      Number(task?.assigned_member_id) === Number(currentUserId) ||
      Number(task?.assignee_id) === Number(currentUserId)
    )) ||
    isTaskAssignedToUser(task, currentUser)
  );
  const isPendingValidation = isTaskPendingValidation(task);
  const isProposed = isTaskProposed(task);
  const isOpenTask = isTaskOpen(task);

  const taskCreator = String(task?.created_by || task?.submitted_by || task?.author || '').trim().toLowerCase();
  const currentUserNameClean = resolvedUserName.trim().toLowerCase();
  const currentUserFirstClean = (resolvedUserName.trim().split(' ')[0] || '').toLowerCase();
  const isAuthor = Boolean(
    taskCreator && (
      taskCreator === currentUserNameClean ||
      (currentUserFirstClean && (taskCreator.includes(currentUserFirstClean) || currentUserNameClean.includes(taskCreator))) ||
      (task?.created_by_id && currentUser?.id && Number(task.created_by_id) === Number(currentUser.id))
    )
  );
  const canDeleteTask = isCoordinator || isAuthor;

  // --- FONCTIONS HOISTÉES (Déclarées avec function pour immunité TDZ totale) ---
  function adjustDescriptionHeight(el) {
    if (!el) return;
    el.style.height = 'auto';
    const targetHeight = Math.min(Math.max(el.scrollHeight, 140), 1500);
    el.style.height = `${targetHeight}px`;
  }

  async function purgeTempDocuments() {
    if (!isSavedRef.current && tempDocIdsRef.current && tempDocIdsRef.current.length > 0) {
      const idsToPurge = [...tempDocIdsRef.current];
      tempDocIdsRef.current = [];
      for (const docId of idsToPurge) {
        try {
          await deleteDocument(docId);
        } catch (purgeErr) {
          console.warn(`[Purge Zero-Leak] Erreur suppression document temporaire #${docId}:`, purgeErr);
        }
      }
    }
  }

  function hasUnsavedChanges() {
    if (mode !== 'edit') return false;
    const origTitle = (task?.title || '').trim();
    const origDesc = (task?.description || '').trim();
    const origSub = (task?.subject || (isVoteInitiative ? 'Presbytère' : 'Presbytère')).trim();
    const origComp = normalizeDifficulty(task?.difficulty || task?.complexity || (isVoteInitiative ? 'Difficile' : 'Moyenne'));
    const origPriority = normalizeUrgency(task?.urgency || task?.priority || 'Normale');
    const origOnsite = isTaskOnsite(task);
    const origDeadline = task?.deadline ? task.deadline.slice(0, 10) : '';
    const origStatus = (task?.status || 'A_FAIRE').trim();
    const origMembers = (Array.isArray(task?.assigned_members)
      ? task.assigned_members
      : (task?.assignee ? [task.assignee] : []))
      .map((m) => resolveMemberDisplayName(m) || m)
      .sort()
      .join(',');
    const currentMembers = (Array.isArray(editMembers) ? editMembers : [])
      .map((m) => resolveMemberDisplayName(m) || m)
      .sort()
      .join(',');

    if (editTitle.trim() !== origTitle) return true;
    if (editDescription.trim() !== origDesc) return true;
    if (editSubject.trim() !== origSub) return true;
    if (!isVoteInitiative && normalizeDifficulty(editComplexity) !== origComp) return true;
    if (!isVoteInitiative && normalizeUrgency(editPriority) !== origPriority) return true;
    if (!isVoteInitiative && Boolean(editOnsitePresence) !== Boolean(origOnsite)) return true;
    if (!isVoteInitiative && editDeadline !== origDeadline) return true;
    if (!isNewTask && isCoordinator && editStatus.trim() !== origStatus) return true;
    if (!isVoteInitiative && currentMembers !== origMembers) return true;
    if (editChecklist.length !== parseChecklistItems(task?.checklist).length) return true;
    if (editDocuments.length !== parseTaskDocuments(task?.documents || task?.completion_docs).length) return true;
    if (editExternalLinks.length !== (Array.isArray(task?.external_links) ? task.external_links.length : 0)) return true;
    if (JSON.stringify(editKeyValues) !== JSON.stringify(parseKeyValues(task?.key_values))) return true;
    const origBudget = task?.budget && Number(task.budget) > 0 ? String(task.budget) : '';
    if (editBudget.trim() !== origBudget.trim()) return true;
    return false;
  }

  async function handleSafeClose() {
    if (hasUnsavedChanges()) {
      setShowDiscardModal(true);
      return;
    }
    await purgeTempDocuments();
    onClose();
  }

  async function handleConfirmDiscard() {
    setShowDiscardModal(false);
    await purgeTempDocuments();
    onClose();
  }

  function handleViewDocument(docItem) {
    const norm = normalizeDocItem(docItem);
    if (norm) {
      setViewerDoc(norm);
      setIsViewerOpen(true);
    }
  }

  function handleDownloadDoc(docItem) {
    const norm = normalizeDocItem(docItem);
    const targetUrl = norm?.file_url || norm?.url;
    const targetName = norm?.filename || norm?.name || 'document.pdf';
    if (targetUrl) {
      const a = document.createElement('a');
      a.href = targetUrl;
      a.download = targetName;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
    } else {
      const blob = new Blob([`SCI HELLENVILLIERS\n\nDocument : ${targetName}\nTâche : ${task?.title || 'Mission SCI'}\nStatut : Certifié conforme.\n`], { type: 'text/plain;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = targetName.replace('.pdf', '.txt');
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    }
  }

  function handleToggleValidationMember(memberName) {
    setSelectedValidationMembers((prev) => {
      if (prev.includes(memberName)) {
        return prev.filter((m) => m !== memberName);
      } else {
        return [...prev, memberName];
      }
    });
  }

  function syncEditFields(t, isNew = false) {
    if (!t) return;
    setEditTitle(t.title || '');
    setEditDescription(t.description || '');
    setEditSubject(t.subject || 'Presbytère');
    setEditComplexity(normalizeDifficulty(t.difficulty || t.complexity || (isVoteInitiative ? 'Difficile' : 'Moyenne')));
    setEditPriority(normalizeUrgency(t.urgency || t.priority || 'Normale'));
    setEditDeadline(t.deadline ? t.deadline.slice(0, 10) : '');
    setEditStatus(t.status || 'A_FAIRE');
    const normMembers = (arr) => arr.map((m) => resolveMemberDisplayName(m) || m).filter(Boolean);
    const rawAssigned = Array.isArray(t.assigned_members) && t.assigned_members.length > 0
      ? t.assigned_members
      : (t.assignee ? [t.assignee] : []);
    const canonAssigned = normMembers(rawAssigned);
    setEditMembers(isVoteInitiative ? [currentUserName || 'Henri Jamet'] : canonAssigned);
    setViewAssignedMembers(canonAssigned);
    setViewAutoAssign(Boolean(t.auto_assign_by_workload));
    setViewOnsitePool(isTaskInMarket(t));
    setLeaveInOnsitePool(isNew ? true : (isTaskInMarket(t) || canonAssigned.length === 0));
    setEditIsCollective(Boolean(t.is_collective));
    setEditLabels(Array.isArray(t.labels) ? t.labels.filter(Boolean) : []);
    setCustomLabelInput('');
    setEditPublishToMarket(
      isBugReportEffective || isVoteInitiative
        ? false
        : (isNew ? true : isTaskInMarket(t))
    );
    setEditChecklist(isNew ? [] : parseChecklistItems(t.checklist));
    setEditDocuments(parseTaskDocuments(t.documents || t.completion_docs || t.document_urls));
    setEditExternalLinks(Array.isArray(t.external_links) ? t.external_links : []);
    setEditKeyValues(parseKeyValues(t.key_values || t.custom_fields));
    setEditOnsitePresence(isBugReportEffective ? false : (t.onsite_presence !== undefined ? t.onsite_presence !== false : true));
    setEditIsRecurring(Boolean(t.is_recurring));
    setEditRecurrenceInterval(t.recurrence_interval || 1);
    setEditRecurrenceUnit(t.recurrence_unit || 'semaines');
    setEditAutoAssignByWorkload(Boolean(t.auto_assign_by_workload));
    setEditBudget(t.budget && Number(t.budget) > 0 ? String(t.budget) : '');

    let parsedOptions = [];
    if (Array.isArray(t.options)) {
      parsedOptions = t.options;
    } else if (typeof t.options === 'string' && t.options.trim()) {
      try {
        const parsed = JSON.parse(t.options);
        if (Array.isArray(parsed)) parsedOptions = parsed;
      } catch (_) {
        parsedOptions = t.options.split(',').map((s) => s.trim()).filter(Boolean);
      }
    }
    if (parsedOptions.length === 0 && isVoteInitiative) {
      parsedOptions = ['Approuver le projet', 'Rejeter le projet'];
    }
    setEditVoteOptions(parsedOptions);
  }

  const handleApplyMarkdownImport = () => {
    if (!markdownImportText || !markdownImportText.trim()) {
      setMarkdownImportError("Veuillez coller un texte Markdown ou charger un fichier .md.");
      return;
    }

    try {
      const parsed = parseTaskMarkdown(markdownImportText);

      if (!parsed.title && !parsed.description && (!parsed.checklist || parsed.checklist.length === 0) && (!parsed.keyValues || parsed.keyValues.length === 0)) {
        setMarkdownImportError("Aucune information exploitable n'a été trouvée dans le texte Markdown.");
        return;
      }

      if (parsed.title) {
        setEditTitle(parsed.title);
      }
      if (parsed.description) {
        setEditDescription(parsed.description);
      }
      if (parsed.subject) {
        setEditSubject(parsed.subject);
      }
      if (Array.isArray(parsed.checklist) && parsed.checklist.length > 0) {
        setEditChecklist(parsed.checklist);
      }
      if (Array.isArray(parsed.keyValues) && parsed.keyValues.length > 0) {
        setEditKeyValues(parsed.keyValues);
      }
      if (Array.isArray(parsed.documents) && parsed.documents.length > 0) {
        setEditDocuments((prev) => {
          const existingNames = new Set(prev.map((d) => d.name || d.filename));
          const newDocs = parsed.documents.filter((d) => !existingNames.has(d.name || d.filename));
          return [...prev, ...newDocs];
        });
      }
      if (Array.isArray(parsed.externalLinks) && parsed.externalLinks.length > 0) {
        setEditExternalLinks((prev) => {
          const existingUrls = new Set(prev.map((l) => l.url || l));
          const newLinks = parsed.externalLinks.filter((l) => !existingUrls.has(l.url));
          return [...prev, ...newLinks];
        });
      }
      if (parsed.isRecurring) {
        setEditIsRecurring(true);
        if (parsed.recurrenceInterval) setEditRecurrenceInterval(parsed.recurrenceInterval);
        if (parsed.recurrenceUnit) setEditRecurrenceUnit(parsed.recurrenceUnit);
      }
      if (parsed.budget !== undefined && parsed.budget !== null) {
        setEditBudget(String(parsed.budget));
      }

      setIsMarkdownImportOpen(false);
      setMarkdownImportText('');
      setMarkdownImportError('');
      setImportSuccessBanner("Tâche pré-remplie avec succès depuis l'artefact Markdown !");
      setTimeout(() => {
        setImportSuccessBanner('');
      }, 6000);
    } catch (err) {
      setMarkdownImportError(`Erreur lors de l'analyse Markdown : ${err.message || 'Erreur inattendue'}`);
    }
  };

  async function handleAttachExistingDocs(attachedDocs) {
    if (!Array.isArray(attachedDocs) || attachedDocs.length === 0) return;
    const newItems = attachedDocs.map((doc) => ({
      id: doc.id,
      name: doc.title || doc.name || doc.filename,
      title: doc.title || doc.name || doc.filename,
      filename: doc.filename || doc.file_name || doc.title,
      file_url: doc.file_url || doc.url || `/api/documents/${doc.id}/download`,
      url: doc.file_url || doc.url || `/api/documents/${doc.id}/download`,
      type: doc.type || ((doc.filename || doc.file_name || '').toLowerCase().endsWith('.pdf') ? 'PDF' : (doc.filename?.match(/\.(png|jpe?g|webp|gif|svg)$/i) ? 'Image' : 'Document')),
      size: doc.file_size ? `${Math.round(doc.file_size / 1024)} Ko` : (doc.size || ''),
      category: doc.category,
      uploaded_at: doc.created_at || new Date().toISOString()
    }));

    setEditDocuments((prev) => [...prev, ...newItems]);
    const currentTaskDocs = parseTaskDocuments(task?.documents || task?.completion_docs);
    const mergedTaskDocs = [...currentTaskDocs, ...newItems];
    setTask((prev) => ({ ...prev, documents: mergedTaskDocs }));
    if (onTaskUpdated) onTaskUpdated();

    // Notification automatique dans le fil de discussion de la tâche
    if (task?.id) {
      try {
        const docNames = newItems.map((d) => `[${d.title}](${d.file_url})`).join(', ');
        const currentSender = typeof currentUser === 'string'
          ? currentUser
          : (currentUser?.name || currentUser?.prenom || 'Henri Jamet');
        await addTaskComment(task.id, {
          content: `📎 Documents associés depuis la bibliothèque SCI : ${docNames}`,
          author_name: currentSender,
          author_role: 'Associé'
        });
        const updatedComments = await fetchTaskComments(task.id);
        if (Array.isArray(updatedComments)) {
          setComments(updatedComments);
        }
      } catch (chatErr) {
        console.warn('Erreur post chat association documents:', chatErr);
      }
    }
  }

  async function handleUniversalUploadSuccess(newDoc) {
    const docItem = {
      id: newDoc.id,
      name: newDoc.title || newDoc.name,
      title: newDoc.title || newDoc.name,
      filename: newDoc.filename || newDoc.file_name,
      file_url: newDoc.file_url || newDoc.url,
      url: newDoc.file_url || newDoc.url,
      type: newDoc.type || (newDoc.filename?.toLowerCase().endsWith('.pdf') ? 'PDF' : (newDoc.filename?.match(/\.(png|jpe?g|webp|gif|svg)$/i) ? 'Image' : 'Document')),
      size: newDoc.size || '',
      category: newDoc.category,
      uploaded_at: new Date().toISOString()
    };

    setEditDocuments((prev) => [...prev, docItem]);

    const currentTaskDocs = parseTaskDocuments(task?.documents || task?.completion_docs);
    const mergedTaskDocs = [...currentTaskDocs, docItem];
    setTask((prev) => ({ ...prev, documents: mergedTaskDocs }));

    if (onTaskUpdated) onTaskUpdated();

    if (task?.id) {
      try {
        const linkMsg = `📎 [${newDoc.title || newDoc.name} - ${newDoc.filename || newDoc.name}](${newDoc.file_url || newDoc.url})`;
        const currentSender = typeof currentUser === 'string'
          ? currentUser
          : (currentUser?.name || currentUser?.prenom || 'Henri Jamet');
        await addTaskComment(task.id, {
          content: linkMsg,
          author_name: currentSender,
          author_role: 'Associé'
        });
        const updatedComments = await fetchTaskComments(task.id);
        if (Array.isArray(updatedComments)) {
          setComments(updatedComments);
        }
      } catch (chatErr) {
        console.warn('Erreur post automatique dans le chat:', chatErr);
      }
    }
  }

  async function handleUploadFiles(files) {
    if (!files || files.length === 0) return;
    try {
      setUploadingDoc(true);
      const fileList = Array.from(files);
      const res = await uploadTaskDocuments(fileList);
      const uploadedUrls = res?.document_urls || [];

      const newDocItems = uploadedUrls.map((url) => {
        const cleanName = url.split('/').pop().replace(/^[a-f0-9]{32}_/, '');
        return {
          name: cleanName,
          filename: cleanName,
          file_url: url,
          url: url,
          type: url.toLowerCase().endsWith('.pdf') ? 'PDF' : (url.match(/\.(png|jpe?g|webp|gif|svg)$/i) ? 'Image' : 'Document'),
          uploaded_at: new Date().toISOString(),
        };
      });

      const updatedEditDocs = [...editDocuments, ...newDocItems];
      setEditDocuments(updatedEditDocs);

      const currentTaskDocs = parseTaskDocuments(task?.documents || task?.completion_docs);
      const mergedTaskDocs = [...currentTaskDocs, ...newDocItems];
      setTask((prev) => ({ ...prev, documents: mergedTaskDocs }));

      if (task?.id) {
        await updateTask(task.id, { documents: mergedTaskDocs });
        if (onTaskUpdated) onTaskUpdated();
      }
    } catch (err) {
      console.error('Erreur téléversement document:', err);
      alert(err.message || 'Erreur lors du téléversement du document.');
    } finally {
      setUploadingDoc(false);
      if (fileUploadRef.current) fileUploadRef.current.value = '';
      if (fileUploadEditRef.current) fileUploadEditRef.current.value = '';
    }
  }

  async function handleRemoveDocument(indexToRemove) {
    const currentDocs = mode === 'edit' ? editDocuments : parseTaskDocuments(task?.documents || task?.completion_docs);
    const updatedDocs = currentDocs.filter((_, idx) => idx !== indexToRemove);

    setEditDocuments(updatedDocs);
    setTask((prev) => ({ ...prev, documents: updatedDocs }));

    if (task?.id) {
      try {
        await updateTask(task.id, { documents: updatedDocs });
        if (onTaskUpdated) onTaskUpdated();
      } catch (err) {
        console.error('Erreur détachement document:', err);
        alert('Erreur lors de la suppression du document.');
      }
    }
  }

  function formatFrenchCurrency(val) {
    if (val === null || val === undefined || val === '') return '';
    if (typeof val === 'number') {
      return val.toLocaleString('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €';
    }
    const str = String(val).trim();
    const cleanStr = str.replace(/[€\sEUR]/gi, '').replace(',', '.');
    const num = parseFloat(cleanStr);
    if (!isNaN(num)) {
      return num.toLocaleString('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €';
    }
    return str;
  }

  function formatFrenchDate(val) {
    if (!val) return '';
    const str = String(val).trim();
    if (/^\d{4}-\d{2}-\d{2}/.test(str)) {
      const [year, month, day] = str.slice(0, 10).split('-');
      return `${day}/${month}/${year}`;
    }
    return str;
  }

  // --- USEMEMOS ---
  const sortedAssociatesByEquity = React.useMemo(() => {
    const isExemptMember = (name) => {
      if (!name) return false;
      const clean = name.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
      return clean.includes('frederic') || clean.includes('elisabeth') || clean.includes('elizabeth') || clean.includes('maman');
    };

    const recList = Array.isArray(recommendations) ? recommendations : [];
    const ordered = [];
    const seen = new Set();

    recList.forEach((rec) => {
      const recName = rec.name || rec.member_name || rec.prenom || '';
      const match = ALL_MEMBERS.find((m) => m.toLowerCase().includes(recName.toLowerCase()) || recName.toLowerCase().includes(m.toLowerCase()));
      const finalName = match || recName;
      if (finalName && !isExemptMember(finalName) && !seen.has(finalName)) {
        seen.add(finalName);
        ordered.push({
          name: finalName,
          rank: ordered.length + 1,
          reason: rec.reason || (ordered.length === 0 ? "Charge la plus équitable" : "Disponible"),
          score_usage: rec.score_usage,
          ratio: rec.ratio,
        });
      }
    });

    ALL_MEMBERS.forEach((m) => {
      if (!isExemptMember(m) && !seen.has(m)) {
        seen.add(m);
        ordered.push({
          name: m,
          rank: ordered.length + 1,
          reason: "",
        });
      }
    });

    return ordered;
  }, [recommendations]);

  const categoryOptions = React.useMemo(() => [
    { value: 'Presbytère', label: '🏡 Presbytère' },
    { value: 'Rosings', label: '🏠 Rosings' },
    { value: 'Piscine', label: '🏊 Piscine' },
    { value: 'Jardin & Espaces Verts', label: '🌳 Jardin & Espaces Verts' },
    { value: 'Petites cabanes', label: '🛖 Petites cabanes' },
    { value: 'Hangar à meuble', label: '📦 Hangar à meuble' },
    { value: 'SCI & Administratif', label: '🏛️ SCI & Administratif' },
  ], []);

  // --- USEEFFECTS ---
  useEffect(() => {
    isSavedRef.current = false;
    isDeletedRef.current = false;
    hasPrefilledNewAssigneeRef.current = false;
    tempDocIdsRef.current = Array.isArray(tempUploadedDocIds) && tempUploadedDocIds.length > 0
      ? tempUploadedDocIds
      : (initialTask?.tempUploadedDocIds || []);
  }, [isOpen, tempUploadedDocIds, initialTask]);

  useEffect(() => {
    if (!isOpen) return;
    const originalOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';

    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        handleSafeClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      document.body.style.overflow = originalOverflow || 'unset';
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [isOpen]);

  useEffect(() => {
    if (mode === 'edit' && descriptionTextareaRef.current) {
      adjustDescriptionHeight(descriptionTextareaRef.current);
    }
  }, [mode, editDescription]);

  useEffect(() => {
    if (!isOpen) return;
    const taskMembers = Array.isArray(task?.assigned_members) && task.assigned_members.length > 0
      ? task.assigned_members
      : (task?.assignee ? [task.assignee] : []);
    if (taskMembers.length > 0) {
      setSelectedValidationMembers(taskMembers);
      setViewAssignedMembers(taskMembers);
    } else if (sortedAssociatesByEquity.length > 0) {
      const top1Name = sortedAssociatesByEquity[0].name;
      setSelectedValidationMembers([top1Name]);
      setViewAssignedMembers([top1Name]);
    }
    setViewAutoAssign(Boolean(task?.auto_assign_by_workload));
  }, [isOpen, task?.id, task?.assigned_members, task?.assignee, sortedAssociatesByEquity, task?.auto_assign_by_workload]);

  useEffect(() => {
    if (!isOpen) return;
    let isMounted = true;
    fetchTasks().then((res) => {
      if (!isMounted) return;
      if (Array.isArray(res)) setAllTasksList(res);
      else if (res && Array.isArray(res.tasks)) setAllTasksList(res.tasks);
    }).catch(() => {});
    return () => {
      isMounted = false;
    };
  }, [isOpen]);

  const handleSaveDirectAssignment = async (newMembers, isAuto) => {
    if (!task?.id) return;
    setIsSavingDirectAssignment(true);
    try {
      const targetMembers = viewOnsitePool ? [] : (newMembers || []);
      const payload = {
        assigned_members: targetMembers,
        assignee: targetMembers.length > 0 ? targetMembers[0] : '',
        auto_assign_by_workload: Boolean(isAuto && !viewOnsitePool),
        publish_to_market: Boolean(viewOnsitePool || (!isAuto && targetMembers.length === 0)),
      };
      const updated = await updateTask(task.id, payload);
      const refreshed = updated && updated.id ? updated : { ...task, ...payload };
      setTask(refreshed);
      syncEditFields(refreshed);
      setIsEditingAssignment(false);
      invalidateApiCache('tasks');
      invalidateApiCache('/api/tasks');
      invalidateApiCache(`tasks/${task.id}`);
      if (onTaskUpdated) onTaskUpdated(refreshed);
    } catch (err) {
      console.error("Erreur mise à jour de l'attribution :", err);
      throw err;
    } finally {
      setIsSavingDirectAssignment(false);
    }
  };

  const handleMarketAction = async (actionMode = 'claim') => {
    if (!task?.id || claimingOnsite) return;
    const ptsMeta = getTaskPointsMeta(task);
    const pts = ptsMeta.effectivePoints;
    const hasOtherOwner =
      !isTaskInMarket(task) &&
      !task.is_collective &&
      !isAssignedToCurrentUser &&
      ((Array.isArray(task.assigned_members) && task.assigned_members.length > 0) || Boolean(task.assignee));

    let completionNotes = '';
    if (actionMode === 'complete') {
      openCoValidationModal('claim_complete');
      return;
    } else if (actionMode === 'claim' && hasOtherOwner) {
      const ok = window.confirm(
        `Reprendre seul(e) la tâche « ${task.title} » (+${formatPointsFr(pts)} pts) ?\nL'ancien titulaire en sera déchargé et prévenu.`
      );
      if (!ok) return;
    } else if (actionMode === 'release') {
      const assignedLen = Array.isArray(task?.assigned_members) ? task.assigned_members.length : 0;
      const ok = window.confirm(
        assignedLen > 1
          ? `Vous retirer de « ${task.title} » ? Les autres participants conserveront la tâche.`
          : `Remettre « ${task.title} » dans le Magasin libre-service pour qu'un autre associé puisse la prendre ?`
      );
      if (!ok) return;
    }

    setClaimingOnsite(true);
    try {
      const updated = await claimTask(task.id, {
        mode: actionMode,
        completion_notes: completionNotes || undefined,
      });
      if (updated && updated.id) {
        setTask(updated);
        syncEditFields(updated);
        if (Array.isArray(updated.comments)) setComments(updated.comments);
        if (onTaskUpdated) onTaskUpdated(updated);
      }
    } catch (err) {
      console.error('Erreur action Magasin de tâches:', err);
      alert(err.message || 'Erreur lors de la mise à jour de la tâche.');
    } finally {
      setClaimingOnsite(false);
    }
  };

  useEffect(() => {
    if (!isOpen) return;
    let isMounted = true;
    const currentDomain = (mode === 'edit' ? editSubject : (task?.subject || task?.category)) || 'Presbytère';
    const currentComplexity = normalizeDifficulty((mode === 'edit' ? editComplexity : (task?.difficulty || task?.complexity)) || 'Moyenne');
    const currentUrgency = normalizeUrgency((mode === 'edit' ? editPriority : (task?.urgency || task?.priority)) || 'Normale');
    const currentDeadline = (mode === 'edit' ? editDeadline : task?.deadline) || '';
    const currentOnsite = mode === 'edit' ? Boolean(editOnsitePresence) : isTaskOnsite(task);

    async function loadRecommendations() {
      try {
        setLoadingRecs(true);
        const res = await fetchTaskRecommendations({
          subject: currentDomain,
          category: currentDomain,
          difficulty: currentComplexity,
          urgency: currentUrgency,
          deadline: currentDeadline || undefined,
          onsite_presence: currentOnsite,
          taskId: task?.id,
          limit: 7
        });
        if (isMounted && res) {
          setPresenceDecision(res.presence_decision || null);
        }
        if (isMounted && res && Array.isArray(res.recommendations) && res.recommendations.length > 0) {
          setRecommendations(res.recommendations);
          const currentTaskMembers = Array.isArray(task?.assigned_members) && task.assigned_members.length > 0
            ? task.assigned_members
            : (task?.assignee ? [task.assignee] : []);
          const shouldSuggestPool = Boolean(currentOnsite && res.presence_decision?.keep_in_pool);

          if (shouldSuggestPool && currentTaskMembers.length === 0) {
            setLeaveInOnsitePool(true);
            setSelectedValidationMembers([]);
            return;
          }

          const top1Name = res.recommendations[0]?.name || res.recommendations[0]?.member_name;
          if (top1Name) {
            setSelectedValidationMembers((prev) => {
              if (currentTaskMembers.length === 0 && (!prev || prev.length === 0)) {
                return [top1Name];
              }
              return prev;
            });
            if (isNewTask && isCoordinator && !hasPrefilledNewAssigneeRef.current) {
              hasPrefilledNewAssigneeRef.current = true;
              setEditMembers((prev) => {
                if (!prev || prev.length === 0) {
                  return [top1Name];
                }
                return prev;
              });
            }
          }
        }
      } catch (err) {
        console.warn('Erreur chargement recommandations d\'équité:', err);
      } finally {
        if (isMounted) setLoadingRecs(false);
      }
    }
    loadRecommendations();
    return () => {
      isMounted = false;
    };
  }, [isOpen, editSubject, editComplexity, editPriority, editDeadline, editOnsitePresence, task?.id, task?.subject, task?.category, task?.complexity, task?.priority, task?.deadline, task?.onsite_presence, mode]);

  // --- DÉRIVATIONS EXPENSES & JUSTIFICATIFS ---
  const keyValuesList = parseKeyValues(task?.key_values);
  const expenseIdKv = keyValuesList.find((kv) =>
    ['expense_id', 'expenseid', 'id_expense', 'depense_id', 'id_depense'].includes((kv.key || '').toLowerCase())
  );
  const expenseAmountKv = keyValuesList.find((kv) =>
    ['montant', 'amount', 'expense_amount', 'montant avance', 'montant_avance', 'somme', 'total'].includes((kv.key || '').toLowerCase())
  );
  const expenseMemberKv = keyValuesList.find((kv) =>
    ['membre', 'member', 'demandeur', 'claimant', 'member_name', 'created_by', 'auteur'].includes((kv.key || '').toLowerCase())
  );
  const expenseDateKv = keyValuesList.find((kv) =>
    ['date', 'expense_date', 'date de facture', 'date_facture'].includes((kv.key || '').toLowerCase())
  );
  const expenseMotifKv = keyValuesList.find((kv) =>
    ['motif', 'title', 'libelle', 'libellé', 'description'].includes((kv.key || '').toLowerCase())
  );

  const expenseId = task?.expense_id || task?.expenseId || (expenseIdKv ? parseInt(expenseIdKv.value, 10) : null);

  const titleAmountMatch = task?.title ? task.title.match(/\((\d+[.,]?\d*)\s*€\)/) : null;
  const descAmountMatch = task?.description ? task.description.match(/Montant avancé\s*:\s*(\d+[.,]?\d*)/i) : null;
  const rawAmount = expenseAmountKv?.value ?? (titleAmountMatch ? titleAmountMatch[1] : null) ?? (descAmountMatch ? descAmountMatch[1] : null) ?? (task?.budget && task.budget > 0 ? task.budget : null);
  const expenseAmount = formatFrenchCurrency(rawAmount);

  const titleMemberMatch = task?.title ? task.title.match(/Validation avance(?: de frais)?\s*:\s*([A-Za-zÀ-ÿ]+)/i) : null;
  const rawMember = expenseMemberKv?.value || (titleMemberMatch ? titleMemberMatch[1] : null) || task?.created_by;
  const expenseMemberName = resolveMemberDisplayName(rawMember) || 'Henri Jamet';

  const rawExpenseDate = expenseDateKv ? expenseDateKv.value : null;
  const expenseDate = formatFrenchDate(rawExpenseDate);
  const expenseMotif = expenseMotifKv ? expenseMotifKv.value : null;
  const isExpenseValidationTask = Boolean(expenseId);

  const allAttachedDocs = parseTaskDocuments(task?.documents || task?.completion_docs || task?.document_urls);
  const docUrlKv = keyValuesList.find((kv) =>
    ['document_url', 'file_url', 'justificatif_url', 'justificatif', 'url'].includes((kv.key || '').toLowerCase())
  );
  if (docUrlKv && !allAttachedDocs.some((d) => (d.file_url === docUrlKv.value || d.url === docUrlKv.value))) {
    allAttachedDocs.push({
      name: 'Facture / Justificatif',
      filename: 'Justificatif.pdf',
      file_url: docUrlKv.value,
      url: docUrlKv.value,
      type: 'PDF'
    });
  }
  const expenseDocs = allAttachedDocs;

  // --- CHARGEMENT DES DONNÉES DE LA TÂCHE ---
  useEffect(() => {
    if (!isOpen) return;
    setIsMobileChatOpen(false);
    const isNew = !initialTask || !initialTask.id;
    const startInEdit = isNew || isEditing || initialMode === 'edit';
    const taskObj = initialTask && initialTask.id ? initialTask : {
      title: initialTask?.title || '',
      description: initialTask?.description || '',
      subject: initialTask?.subject || 'Presbytère',
      complexity: initialTask?.complexity || (isVoteInitiative ? 'Élevée' : 'Modérée'),
      assigned_members: initialTask?.assigned_members || (isVoteInitiative ? [currentUserName || 'Henri Jamet'] : []),
      status: initialTask?.status || (isVoteInitiative ? 'EN_VOTE' : 'PROPOSED'),
      checklist: isNew ? [] : parseChecklistItems(initialTask?.checklist),
      options: initialTask?.options || (isVoteInitiative ? ['Approuver le projet', 'Rejeter le projet'] : []),
      documents: parseTaskDocuments(initialTask?.documents || initialTask?.completion_docs || initialTask?.document_urls),
      onsite_presence: isBugReportEffective ? false : (initialTask?.onsite_presence !== undefined ? initialTask.onsite_presence !== false : true),
      is_recurring: initialTask?.is_recurring || false,
      recurrence_interval: initialTask?.recurrence_interval || 1,
      recurrence_unit: initialTask?.recurrence_unit || 'semaines',
      auto_assign_by_workload: initialTask?.auto_assign_by_workload || false,
    };

    setTask(taskObj);
    syncEditFields(taskObj, isNew);
    setMode(startInEdit ? 'edit' : (initialMode || 'view'));

    if (initialTask?.comments && Array.isArray(initialTask.comments) && initialTask.comments.length > 0) {
      setComments(initialTask.comments);
    }

    let isMounted = true;
    async function loadData() {
      try {
        if (!isNew && initialTask?.id) {
          if (isDeletedRef.current) return;
          const [updatedTask, taskComments] = await Promise.all([
            fetchTaskById(initialTask.id).catch(() => null),
            fetchTaskComments(initialTask.id).catch(() => []),
          ]);
          if (isDeletedRef.current || !isMounted) return;
          if (updatedTask) {
            setTask(updatedTask);
            syncEditFields(updatedTask, false);
            if (Array.isArray(taskComments) && taskComments.length > 0) {
              setComments(taskComments);
            } else if (Array.isArray(updatedTask?.comments) && updatedTask.comments.length > 0) {
              setComments(updatedTask.comments);
            }
          }
        }
      } catch (err) {
        console.error('Erreur chargement détails tâche:', err);
      }
    }
    loadData();

    return () => {
      isMounted = false;
    };
  }, [isOpen, initialTask, initialMode, isEditing, isVoteInitiative, isBugReportEffective]);

  if (!isOpen || !task) return null;

  // Toggle checklist item in view mode
  const handleToggleChecklist = async (index) => {
    const baseList = parseChecklistItems(task.checklist || editChecklist);
    const updatedChecklist = [...baseList];
    const isDone = Boolean(updatedChecklist[index]?.done || updatedChecklist[index]?.completed || updatedChecklist[index]?.status === 'done');
    updatedChecklist[index] = {
      ...updatedChecklist[index],
      done: !isDone,
      completed: !isDone,
    };

    setTask({ ...task, checklist: updatedChecklist });
    setEditChecklist(updatedChecklist);

    try {
      if (task.id) {
        await updateTask(task.id, { checklist: updatedChecklist });
        if (onTaskUpdated) onTaskUpdated();
      }
    } catch (err) {
      console.error('Erreur mise à jour sous-tâche:', err);
    }
  };

  // Save changes in Edit Mode (ou Création de nouvelle tâche / vote unifié - Annotation 2 & 16)
  const handleSaveEdit = async () => {
    try {
      if (!editTitle.trim()) {
        alert(isVoteInitiative ? "Veuillez renseigner un titre pour l'initiative au vote." : "Veuillez renseigner un titre pour la tâche.");
        return;
      }

      setSavingEdit(true);
      const cleanOptions = editVoteOptions.map((o) => (typeof o === 'string' ? o.trim() : '')).filter(Boolean);
      const isMarketPublish = !isVoteInitiative && !isBugReportEffective && !editIsCollective && editPublishToMarket;
      const effectiveEditMembers = isVoteInitiative
        ? [currentUserName || 'Henri Jamet']
        : isMarketPublish
          ? []
          : editIsCollective
            ? (editMembers && editMembers.length > 0 ? editMembers : DEFAULT_COLLECTIVE_MEMBERS)
            : (editMembers && editMembers.length > 0 ? editMembers : []);
      const computedStatus = isVoteInitiative
        ? 'PROPOSED'
        : !isNewTask && isCoordinator
          ? editStatus
          : isNewTask && isCoordinator && (isMarketPublish || editIsCollective || effectiveEditMembers.length > 0)
            ? 'EN_COURS'
            : (task?.id ? (task?.status || 'PROPOSED') : 'PROPOSED');

      const payload = {
        title: editTitle.trim(),
        description: editDescription.trim(),
        checklist: editChecklist,
        options: cleanOptions,
        documents: editDocuments,
        external_links: editExternalLinks,
        key_values: editKeyValues,
        custom_fields: editKeyValues,
        onsite_presence: editOnsitePresence,
        subject: editSubject,
        category: editSubject,
        labels: editLabels,
        difficulty: isVoteInitiative ? 'Moyenne' : normalizeDifficulty(editComplexity),
        complexity: isVoteInitiative ? 'Moyenne' : normalizeDifficulty(editComplexity),
        charge_points: isVoteInitiative ? 3 : getDifficultyPoints(editComplexity),
        urgency: normalizeUrgency(editPriority),
        priority: normalizeUrgency(editPriority),
        deadline: editDeadline ? editDeadline : null,
        budget: editBudget !== '' && !isNaN(parseFloat(String(editBudget).replace(',', '.')))
          ? Math.max(0, parseFloat(String(editBudget).replace(',', '.')))
          : 0,
        assigned_members: effectiveEditMembers,
        assignee: isVoteInitiative
          ? (currentUserName || 'Henri Jamet')
          : (!editIsCollective && effectiveEditMembers.length > 0 ? effectiveEditMembers[0] : null),
        is_collective: !isVoteInitiative && !isBugReportEffective && Boolean(editIsCollective),
        publish_to_market: isMarketPublish,
        assignment_mode: isMarketPublish ? 'market' : (editAutoAssignByWorkload ? 'auto' : 'manual'),
        is_recurring: editIsRecurring,
        recurrence_interval: editRecurrenceInterval,
        recurrence_unit: editRecurrenceUnit,
        auto_assign_by_workload: isMarketPublish || editIsCollective ? false : editAutoAssignByWorkload,
        created_by: currentUserName || 'Henri Jamet',
        status: computedStatus,
        progress: 0,
      };

      // Sauvegarde réussie : sécurisation Zero-Leak (les pièces jointes sont conservées)
      isSavedRef.current = true;
      tempDocIdsRef.current = [];

      if (task?.id) {
        const updated = await updateTask(task.id, payload);
        setTask(updated);
        setMode('view');
        if (onTaskUpdated) onTaskUpdated();
      } else {
        // Création unifiée (Tâche standard ou Initiative de vote - Annotation 2 & 4)
        try {
          if (isVoteInitiative) {
            const created = await createProject({
              title: editTitle.trim(),
              description: editDescription.trim(),
              category: editSubject,
              property_id: 1,
              budget: editBudget !== '' && !isNaN(parseFloat(String(editBudget).replace(',', '.')))
                ? Math.max(0, parseFloat(String(editBudget).replace(',', '.')))
                : 0,
              submitted_by: currentUserName || 'Henri Jamet',
              status: 'PROPOSED',
              checklist: editChecklist,
              options: cleanOptions,
              document_urls: editDocuments.map((d) => d.file_url || d.url || d.filename),
              linked_documents: editDocuments.map((d) => d.name || d.filename).join(', '),
              external_links: editExternalLinks,
              key_values: editKeyValues,
              custom_fields: editKeyValues,
            });
            invalidateApiCache('projects');
            invalidateApiCache('/api/projects');
            invalidateApiCache('/api/projects/pending');
            if (typeof onProjectCreated === 'function') {
              onProjectCreated(created);
            } else if (typeof onTaskUpdated === 'function') {
              onTaskUpdated(created);
            }
          } else {
            const createdTaskObj = await createTask(payload);
            invalidateApiCache('tasks');
            invalidateApiCache('/api/tasks');
            if (typeof onTaskCreated === 'function') {
              onTaskCreated(createdTaskObj);
            } else if (typeof onTaskUpdated === 'function') {
              onTaskUpdated(createdTaskObj);
            }
          }
        } catch (apiErr) {
          console.warn('API create notice, fallback local:', apiErr);
          if (typeof onTaskUpdated === 'function') onTaskUpdated();
        }
        onClose();
      }
    } catch (err) {
      console.error('Erreur sauvegarde:', err);
      alert(err.message || 'Erreur lors de la sauvegarde des modifications.');
    } finally {
      setSavingEdit(false);
    }
  };

  // Delete Task (Annotation 18 & 19 : Réservé aux coordinateurs ou à la personne ayant proposé la tâche)
  const handleDeleteTask = async () => {
    if (!canDeleteTask) {
      alert("Seuls les coordinateurs ou la personne ayant proposé cette tâche peuvent la supprimer.");
      return;
    }
    if (!window.confirm("Êtes-vous certain de vouloir supprimer cette tâche ?")) return;

    const taskIdToDelete = task?.id;
    if (!taskIdToDelete) {
      onClose();
      return;
    }

    isDeletedRef.current = true;

    // Purge SWR immédiate
    invalidateCache('/api/tasks');
    invalidateCache('tasks');
    invalidateCache(`tasks/${taskIdToDelete}`);

    // Retrait immédiat du state React TasksPage via callback (Annotation 19)
    if (onTaskDeleted) {
      onTaskDeleted(taskIdToDelete);
    } else if (onTaskUpdated) {
      onTaskUpdated({ id: taskIdToDelete, deleted: true });
    }

    // Fermeture instantanée de la modal
    onClose();

    try {
      await deleteTask(taskIdToDelete);
    } catch (err) {
      console.error('Erreur suppression tâche backend:', err);
    }
  };

  // Close task protocol
  const handleConfirmCloseTask = async () => {
    if (!isCoordinator) {
      alert('Seul un gérant ou coordinateur (Henri Jamet, Joséphine Jamet) peut clôturer une tâche.');
      return;
    }
    if (!closeNotes.trim()) {
      alert('Le commentaire de synthèse est obligatoire pour clôturer la tâche.');
      return;
    }

    try {
      setClosingSubmitting(true);
      let updatedClosed = null;
      if (task.id) {
        updatedClosed = await closeTask(task.id, {
          completion_notes: closeNotes.trim(),
          completion_docs: [],
        });
      }
      setIsClosingModalOpen(false);
      onClose();
      if (onTaskUpdated) onTaskUpdated(updatedClosed || { ...task, status: 'DONE' });
    } catch (err) {
      console.error('Erreur clôture tâche:', err);
      alert(err.message || 'Erreur lors de la clôture.');
    } finally {
      setClosingSubmitting(false);
    }
  };

  // Ouvre la modale de Co-Validation (seul(e) ou avec aide + partage uniforme décimal)
  const COVAL_ALL_MEMBERS = [
    'Henri Jamet',
    'Joséphine Jamet',
    'Hortense Jamet',
    'Marguerite Jamet',
    'Eugénie Jamet',
    'Élisabeth Jamet',
    'Frédéric Jamet',
  ];

  const openCoValidationModal = (source = 'submit') => {
    const meFull = resolveMemberDisplayName(currentUserName) || currentUserName || 'Henri Jamet';
    const declaredContribs = Array.isArray(task?.contributors) && task.contributors.length > 0
      ? task.contributors.map((m) => resolveMemberDisplayName(m) || m).filter(Boolean)
      : [];
    const existing = Array.isArray(task?.assigned_members)
      ? task.assigned_members.map((m) => resolveMemberDisplayName(m) || m).filter(Boolean)
      : [];
    const baseList = source === 'validate'
      ? (declaredContribs.length > 0 ? declaredContribs : (existing.length > 0 ? existing : [meFull]))
      : [meFull, ...existing];
    const merged = Array.from(new Set(baseList));
    setCoValActionSource(source);
    setCoValMode(merged.length > 1 ? 'shared' : 'solo');
    setCoValContributors(merged);
    setCoValNotes(source === 'validate' ? (task?.completion_notes || '') : '');
    setCoValOpen(true);
  };

  const handleConfirmCoValidation = async () => {
    if (!task?.id || coValSubmitting) return;
    const meFull = resolveMemberDisplayName(currentUserName) || currentUserName || 'Henri Jamet';
    const soloFallback = coValActionSource === 'validate' && coValContributors.length > 0
      ? coValContributors[0]
      : meFull;
    const finalContributors = coValMode === 'solo'
      ? [soloFallback]
      : (coValContributors.length > 0 ? Array.from(new Set(coValContributors)) : [soloFallback]);
    const noteClean = coValNotes.trim();
    const defaultNote = finalContributors.length > 1
      ? `Co-validée par ${finalContributors.map((n) => n.split(' ')[0]).join(', ')} (partage uniforme des points).`
      : `Mission validée par ${soloFallback.split(' ')[0]}.`;

    setCoValSubmitting(true);
    try {
      let updatedTask = null;
      if (coValActionSource === 'validate') {
        updatedTask = await validateTask(task.id, {
          contributors: finalContributors,
          ...(noteClean ? { completion_notes: noteClean } : {}),
        });
        const refreshed = (updatedTask && updatedTask.id) ? updatedTask : { ...task, status: 'TERMINEE', contributors: finalContributors, assigned_members: finalContributors };
        setTask(refreshed);
        if (onTaskUpdated) onTaskUpdated(refreshed);
        setCoValOpen(false);
        onClose();
        return;
      } else if (coValActionSource === 'claim_complete') {
        updatedTask = await claimTask(task.id, {
          mode: 'complete',
          contributors: finalContributors,
          completion_notes: noteClean || defaultNote,
        });
      } else {
        await requestTaskValidation(task.id, {
          contributors: finalContributors,
          completion_notes: noteClean || defaultNote,
        });
        const refreshed = await fetchTaskById(task.id);
        updatedTask = (refreshed && refreshed.id) ? refreshed : { ...task, status: 'PENDING_VALIDATION', contributors: finalContributors, assigned_members: finalContributors };
      }
      if (updatedTask && updatedTask.id) {
        setTask(updatedTask);
        syncEditFields(updatedTask);
        if (Array.isArray(updatedTask.comments)) setComments(updatedTask.comments);
        if (onTaskUpdated) onTaskUpdated(updatedTask);
      }
      setCoValOpen(false);
    } catch (err) {
      console.error('Erreur co-validation mission:', err);
      alert(err.message || 'Erreur lors de la validation de la mission.');
    } finally {
      setCoValSubmitting(false);
    }
  };

  // Validation de la mission par l'associé en charge (Annotation 12 -> Co-Validation)
  const handleRequestValidation = () => {
    openCoValidationModal('submit');
  };

  // Validation / Invalidation directes depuis la modale (Annotation 8 & 6)
  const handleValidateModalTask = async () => {
    if (!task?.is_collective && !isExpenseValidationTask) {
      openCoValidationModal('validate');
      return;
    }
    try {
      let validated = null;
      if (task?.id) {
        validated = await validateTask(task.id);
      }
      const refreshed = (validated && validated.id) ? validated : { ...task, status: 'DONE' };
      setTask(refreshed);
      if (onTaskUpdated) onTaskUpdated(refreshed);
      onClose();
    } catch (err) {
      console.error('Erreur validation tâche:', err);
      alert(err.message || 'Erreur lors de la validation de la tâche.');
    }
  };

  const handleInvalidateModalTask = async () => {
    const reason = window.prompt("Motif d'invalidation (optionnel) :", "");
    if (reason === null) return;
    try {
      let invalidated = null;
      if (task?.id) {
        invalidated = await invalidateTask(task.id, reason);
      }
      const refreshed = (invalidated && invalidated.id) ? invalidated : { ...task, status: 'A_FAIRE' };
      setTask(refreshed);
      if (onTaskUpdated) onTaskUpdated(refreshed);
      onClose();
    } catch (err) {
      console.error('Erreur invalidation tâche:', err);
      alert(err.message || "Erreur lors de l'invalidation de la tâche.");
    }
  };

  // Arbitrage Proposition Coordinateur (Accepter / Refuser) - Magasin libre-service unifié, Collectif ou Assignation directe
  const handleAcceptModalTask = async (forceMode = null) => {
    const taskIsOnsite = isTaskOnsite(task);
    const publishMarket =
      forceMode === 'market' ||
      (forceMode !== 'manual' && !editIsCollective && (leaveInOnsitePool || selectedValidationMembers.length === 0));
    const isCollectiveAccept = forceMode === 'collective' || (!publishMarket && Boolean(editIsCollective || task?.is_collective));

    const currentMembers = publishMarket
      ? []
      : isCollectiveAccept
        ? (selectedValidationMembers.length > 0 ? selectedValidationMembers : DEFAULT_COLLECTIVE_MEMBERS)
        : (selectedValidationMembers && selectedValidationMembers.length > 0
            ? selectedValidationMembers
            : (Array.isArray(task?.assigned_members) && task.assigned_members.length > 0
                ? task.assigned_members
                : (task?.assignee ? [task.assignee] : [])));

    try {
      let refreshed = null;
      invalidateApiCache('tasks');
      invalidateApiCache('/api/tasks');
      if (task?.id) invalidateApiCache(`tasks/${task.id}`);

      if (task?.id) {
        const accepted = await acceptTask(task.id, {
          assigned_members: currentMembers,
          auto_assign_by_workload: false,
          publish_to_market: publishMarket,
          is_collective: isCollectiveAccept,
          assignment_mode: publishMarket ? 'market' : 'manual',
          onsite_presence: taskIsOnsite,
          urgency: normalizeUrgency(task?.urgency || task?.priority || editPriority),
          difficulty: normalizeDifficulty(task?.difficulty || task?.complexity || editComplexity),
          status: 'EN_COURS'
        });
        const fetched = (accepted && accepted.id)
          ? accepted
          : await fetchTaskById(task.id).catch(() => ({ ...task, status: 'EN_COURS', assigned_members: currentMembers }));
        refreshed = {
          ...fetched,
          status: 'EN_COURS',
        };
        setTask(refreshed);
        syncEditFields(refreshed);
      } else {
        refreshed = { ...task, status: 'EN_COURS', assigned_members: currentMembers };
        setTask(refreshed);
      }

      invalidateApiCache('tasks');
      invalidateApiCache('/api/tasks');
      if (task?.id) invalidateApiCache(`tasks/${task.id}`);

      if (onTaskUpdated) onTaskUpdated(refreshed);
      onClose();
    } catch (err) {
      console.error('Erreur acceptation tâche:', err);
      alert(err.message || "Erreur lors de l'acceptation de la tâche.");
    }
  };

  const handleRejectModalTask = async () => {
    const reason = window.prompt("Motif du refus de la proposition (optionnel) :", "");
    if (reason === null) return;
    try {
      let rejected = null;
      if (task?.id) {
        rejected = await rejectTask(task.id, reason);
      }
      const refreshed = (rejected && rejected.id) ? rejected : { ...task, status: 'REJECTED' };
      setTask(refreshed);
      if (onTaskUpdated) onTaskUpdated(refreshed);
      onClose();
    } catch (err) {
      console.error('Erreur refus tâche:', err);
      alert(err.message || "Erreur lors du refus de la tâche.");
    }
  };

  const handleValidateExpenseAction = async () => {
    if (!expenseId) {
      await handleValidateModalTask();
      return;
    }
    setIsArbitratingExpense(true);
    try {
      await validateMemberExpense(expenseId);
      const refreshed = { ...task, status: 'DONE' };
      setTask(refreshed);
      invalidateApiCache('tasks');
      invalidateApiCache('/api/tasks');
      invalidateApiCache('/api/finances/expenses');
      invalidateApiCache('/api/finances/treasury');
      if (onTaskUpdated) onTaskUpdated(refreshed);
      onClose();
    } catch (err) {
      console.error('Erreur validation avance:', err);
      alert(err.message || "Erreur lors de la validation de l'avance.");
    } finally {
      setIsArbitratingExpense(false);
    }
  };

  const handleRejectExpenseAction = async () => {
    if (!expenseId) {
      await handleInvalidateModalTask();
      return;
    }
    const reason = window.prompt("Motif de refus de l'avance :", "Justificatif non conforme");
    if (reason === null) return;
    setIsArbitratingExpense(true);
    try {
      await rejectMemberExpense(expenseId, reason);
      const refreshed = { ...task, status: 'REJECTED' };
      setTask(refreshed);
      invalidateApiCache('tasks');
      invalidateApiCache('/api/tasks');
      invalidateApiCache('/api/finances/expenses');
      if (onTaskUpdated) onTaskUpdated(refreshed);
      onClose();
    } catch (err) {
      console.error('Erreur refus avance:', err);
      alert(err.message || "Erreur lors du refus de l'avance.");
    } finally {
      setIsArbitratingExpense(false);
    }
  };

  const sendCommentToServer = async (tempId, textToSend, authorName) => {
    const targetTaskId = task?.id || initialTask?.id;
    try {
      let confirmedComment;
      if (targetTaskId) {
        confirmedComment = await addTaskComment(targetTaskId, {
          content: textToSend,
          author_name: authorName,
        });
      } else {
        // En mode création préalable, conservation locale fluide
        confirmedComment = {
          id: Date.now(),
          author_name: authorName,
          content: textToSend,
          reactions: {},
          created_at: new Date().toISOString(),
        };
      }

      setComments((prev) =>
        prev.map((c) =>
          c.id === tempId
            ? { ...confirmedComment, isOptimistic: false, isError: false }
            : c
        )
      );

      // Revalidation synchrone et persistance immédiate dans task.comments
      if (targetTaskId) {
        try {
          const freshComments = await fetchTaskComments(targetTaskId);
          if (Array.isArray(freshComments) && freshComments.length > 0) {
            setComments(freshComments);
            setTask((prev) => ({
              ...prev,
              comments: freshComments,
              comments_count: freshComments.length
            }));
          }
        } catch (fetchErr) {
          console.warn('Revalidation commentaires après post notice:', fetchErr);
        }

        if (typeof onTaskUpdated === 'function') {
          onTaskUpdated();
        }
      }
    } catch (err) {
      console.error('Erreur envoi message chat:', err);
      if (targetTaskId) {
        window.dispatchEvent(
          new CustomEvent('app-error', {
            detail: {
              message: "Échec de l'envoi du message : " + (err.message || 'Erreur réseau'),
              status: 500,
            },
          })
        );
      }
      setComments((prev) =>
        prev.map((c) =>
          c.id === tempId
            ? {
                ...c,
                isOptimistic: false,
                isError: true,
                errorMessage: err.message || 'Erreur de transmission',
              }
            : c
        )
      );
    }
  };

  // Add Comment (Optimistic UI - Instantané)
  const handleSendCommentText = (text) => {
    if (!text || !text.trim()) return;

    const tempId = `temp-${Date.now()}`;
    const authorName = currentUserName || (typeof currentUser === 'string' ? currentUser : currentUser?.name) || 'Henri Jamet';

    const tempMessage = {
      id: tempId,
      content: text.trim(),
      author_name: authorName,
      created_at: new Date().toISOString(),
      reactions: {},
      isOptimistic: true,
      isError: false,
    };

    setComments((prev) => [...prev, tempMessage]);
    sendCommentToServer(tempId, text.trim(), authorName);
  };

  // Retry sending failed comment
  const handleRetryComment = (comment) => {
    setComments((prev) =>
      prev.map((c) =>
        c.id === comment.id
          ? { ...c, isOptimistic: true, isError: false }
          : c
      )
    );
    sendCommentToServer(comment.id, comment.content, comment.author_name);
  };

  // Emoji Reactions
  const handleEmojiReact = async (commentId, emoji) => {
    try {
      const userName = typeof currentUser === 'object' && currentUser !== null
        ? (currentUser.name || currentUser.prenom || 'Henri')
        : (currentUser || 'Henri');

      if (task?.id) {
        const updated = await reactToTaskComment(task.id, commentId, emoji, userName);
        setComments(comments.map((c) => (c.id === commentId ? (updated || c) : c)));
      } else {
        setComments(
          comments.map((c) => {
            if (c.id === commentId) {
              const currentCount = c.reactions?.[emoji] || 0;
              return {
                ...c,
                reactions: { ...c.reactions, [emoji]: currentCount + 1 },
              };
            }
            return c;
          })
        );
      }
    } catch (err) {
      console.error('Erreur réaction:', err);
    }
  };

  // Checklist helper for edit mode
  const addChecklistItem = () => {
    setEditChecklist([...editChecklist, { text: '', done: false }]);
  };

  const removeChecklistItem = (index) => {
    setEditChecklist(editChecklist.filter((_, i) => i !== index));
  };

  const updateChecklistText = (index, text) => {
    const updated = [...editChecklist];
    updated[index] = { ...updated[index], text };
    setEditChecklist(updated);
  };

  // Checklist stats
  const activeChecklist = parseChecklistItems(task.checklist || editChecklist);
  const completedCount = activeChecklist.filter((i) => Boolean(i && (i.done || i.completed || i.status === 'done' || i.status === 'completed'))).length;
  const totalCount = activeChecklist.length;
  const pointsMeta = getTaskPointsMeta(task);
  const collectiveProgress = getCollectiveProgress(task);
  const inMarket = isTaskInMarket(task);
  const userDoneCollective = hasUserDoneCollectivePart(task, currentUser);

  const modalContent = (
    <div
      aria-labelledby="modal-task-title"
      aria-modal="true"
      role="dialog"
      onClick={(e) => {
        // Annotation 9 : Désactiver la fermeture au clic en dehors (backdrop click désactivé)
        e.stopPropagation();
      }}
      className="fixed inset-0 z-[90] bg-slate-950/60 backdrop-blur-xs flex items-end sm:items-center justify-center p-0 sm:p-6 overflow-hidden"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-full sm:max-w-5xl h-[92dvh] sm:h-auto sm:max-h-[88dvh] min-w-0 bg-surface-container-lowest rounded-t-3xl sm:rounded-3xl shadow-2xl flex flex-col overflow-hidden border border-border-subtle animate-in fade-in duration-200"
      >
        
        {/* ========================================== */}
        {/* 1. MODAL HEADER (Mobile-first, zero overflow) */}
        {/* ========================================== */}
        <header className="bg-surface-container-low/90 px-3.5 sm:px-6 py-3 flex items-center justify-between gap-2 shrink-0 border-b border-border-subtle min-w-0">
          <div className="flex items-center gap-2 min-w-0 flex-wrap">
            <div className={`inline-flex items-center gap-1.5 px-2.5 sm:px-3 py-1 rounded-full text-xs font-semibold max-w-full ${
              isVoteInitiative
                ? 'bg-sage-soft text-forest-deep'
                : inMarket
                  ? 'bg-emerald-50 text-emerald-800 border border-emerald-200'
                  : 'bg-slate-100 text-slate-800 border border-slate-200'
            }`}>
              <span className="material-symbols-outlined text-[16px] shrink-0">
                {isVoteInitiative ? 'how_to_vote' : (isNewTask ? 'add_task' : (inMarket ? 'storefront' : 'task_alt'))}
              </span>
              <span className="truncate">
                {isNewTask
                  ? (isVoteInitiative ? 'Nouveau vote' : 'Nouvelle tâche')
                  : (isVoteInitiative
                    ? `Scrutin · ${task.status || 'En cours'}`
                    : inMarket
                      ? 'Magasin libre'
                      : getTaskStatusMeta(task).label)}
              </span>
            </div>

            {!isNewTask && !isVoteInitiative && (
              <span
                className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-bold border ${
                  pointsMeta.bonusPoints > 0
                    ? 'bg-amber-50 text-amber-900 border-amber-300'
                    : 'bg-emerald-50 text-emerald-800 border-emerald-200'
                }`}
                title={pointsMeta.bonusPoints > 0 ? `Base ${pointsMeta.basePoints} pts + ${pointsMeta.bonusPoints} bonus d'attente` : `${pointsMeta.basePoints} points d'équité`}
              >
                <span className="material-symbols-outlined text-[14px]">
                  {pointsMeta.bonusPoints > 0 ? 'trending_up' : 'stars'}
                </span>
                <span>+{pointsMeta.effectivePoints} pt{pointsMeta.effectivePoints > 1 ? 's' : ''}</span>
              </span>
            )}
          </div>

          <div className="flex items-center gap-1.5 sm:gap-2 shrink-0 flex-wrap justify-end">
            {!isNewTask && (
              <button
                type="button"
                onClick={() => setMode(mode === 'view' ? 'edit' : 'view')}
                className="bg-white border border-slate-300 text-slate-800 font-semibold px-2.5 sm:px-3.5 h-9 rounded-xl inline-flex items-center gap-1.5 hover:bg-slate-50 transition-colors cursor-pointer text-xs"
                title={mode === 'view' ? 'Modifier cette tâche' : 'Revenir en lecture'}
              >
                <span className="material-symbols-outlined text-[17px] text-emerald-700">
                  {mode === 'view' ? 'edit' : 'visibility'}
                </span>
                <span className="hidden sm:inline">{mode === 'view' ? 'Éditer' : 'Consulter'}</span>
              </button>
            )}

            {!isNewTask && isPendingValidation && isCoordinator && (
              <>
                <button
                  type="button"
                  onClick={handleValidateModalTask}
                  title="Confirmer la réalisation et clôturer"
                  className="inline-flex items-center gap-1 h-9 px-2.5 sm:px-3.5 rounded-xl font-bold text-xs bg-emerald-700 hover:bg-emerald-800 text-white transition-colors cursor-pointer"
                >
                  <span className="material-symbols-outlined text-[16px]">check_circle</span>
                  <span>Clôturer</span>
                </button>
                <button
                  type="button"
                  onClick={handleInvalidateModalTask}
                  title="Renvoyer en cours pour corrections"
                  className="inline-flex items-center gap-1 h-9 px-2.5 rounded-xl border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-900 font-semibold text-xs transition-colors cursor-pointer"
                >
                  <span className="material-symbols-outlined text-[16px]">undo</span>
                  <span className="hidden sm:inline">Renvoyer</span>
                </button>
              </>
            )}

            {!isNewTask && !isProposed && !isPendingValidation && isOpenTask && isAssignedToCurrentUser && !task.is_collective && !isExpenseValidationTask && (
              <button
                type="button"
                onClick={handleRequestValidation}
                title="Déclarer cette mission terminée"
                className="inline-flex items-center gap-1 h-9 px-2.5 sm:px-3.5 rounded-xl font-bold text-xs bg-emerald-600 hover:bg-emerald-700 text-white transition-colors cursor-pointer"
              >
                <span className="material-symbols-outlined text-[16px]">check_circle</span>
                <span>Terminée</span>
              </button>
            )}

            {!isNewTask && canDeleteTask && (
              <button
                type="button"
                onClick={handleDeleteTask}
                className="h-9 px-2.5 rounded-xl border border-rose-200 bg-rose-50 hover:bg-rose-100 text-rose-700 text-xs font-semibold inline-flex items-center gap-1 transition-colors cursor-pointer"
                title="Supprimer la tâche"
              >
                <span className="material-symbols-outlined text-[17px]">delete</span>
                <span className="hidden md:inline">Supprimer</span>
              </button>
            )}

            <button
              type="button"
              onClick={handleSafeClose}
              className="w-9 h-9 flex items-center justify-center rounded-full bg-white text-slate-600 hover:bg-slate-100 transition-colors cursor-pointer border border-slate-200 shrink-0"
              title="Fermer la fenêtre"
              aria-label="Fermer la fenêtre"
            >
              <span className="material-symbols-outlined text-[20px]">close</span>
            </button>
          </div>
        </header>

        {/* ========================================== */}
        {/* 2. MAIN 2-COLUMN BODY (SCROLLABLE & UNIFIÉ) */}
        {/* ========================================== */}
        <div className="flex flex-col lg:grid lg:grid-cols-12 gap-0 overflow-y-auto overflow-x-hidden lg:overflow-hidden flex-1 divide-y lg:divide-y-0 lg:divide-x divide-border-subtle min-h-0 min-w-0">
          
          {/* ========================================== */}
          {/* COLONNE GAUCHE (7 cols) : TÂCHE & ÉDITION  */}
          {/* ========================================== */}
          <section className="w-full min-w-0 lg:col-span-7 p-4 sm:p-6 flex flex-col gap-5 bg-surface-container-lowest shrink-0 lg:shrink lg:overflow-y-auto overflow-x-hidden">
            
            {/* MODE CONSULTATION */}
            {mode === 'view' && (
              <div className="space-y-5 min-w-0 animate-in fade-in duration-150">
                
                {/* Title & Clean High-Signal Meta */}
                <div className="space-y-2 min-w-0">
                  <div className="flex flex-wrap items-center gap-1.5">
                    {!isVoteInitiative ? (() => {
                      const uMeta = getUrgencyMeta(task.urgency || task.priority);
                      const onsiteFlag = isTaskOnsite(task);
                      const placeLabel = task.subject || task.category || 'SCI';
                      return (
                        <>
                          <span className={`px-2.5 py-0.5 text-xs rounded-full inline-flex items-center gap-1 font-semibold border ${
                            onsiteFlag
                              ? 'bg-teal-50 text-teal-900 border-teal-200'
                              : 'bg-indigo-50 text-indigo-800 border-indigo-200'
                          }`}>
                            <span className="material-symbols-outlined text-[14px]">{onsiteFlag ? 'location_on' : 'laptop_mac'}</span>
                            {onsiteFlag ? `Sur place · ${placeLabel}` : `À distance · ${placeLabel}`}
                          </span>
                          {(uMeta.value === 'Immédiate' || uMeta.value === 'Rapide') && (
                            <span className={`px-2.5 py-0.5 text-xs rounded-full inline-flex items-center gap-1 font-semibold ${uMeta.badgeClass}`}>
                              <span className="material-symbols-outlined text-[13px]">{uMeta.icon}</span>
                              {uMeta.shortLabel}
                            </span>
                          )}
                          {task.is_collective && (
                            <span className="px-2.5 py-0.5 bg-indigo-50 text-indigo-900 border border-indigo-200 text-xs rounded-full inline-flex items-center gap-1 font-semibold">
                              <span className="material-symbols-outlined text-[14px]">groups</span>
                              Collectif · {collectiveProgress.doneCount}/{collectiveProgress.totalCount}
                            </span>
                          )}
                          {task.deadline && (
                            <span className="px-2.5 py-0.5 bg-amber-50 text-amber-900 border border-amber-200 text-xs rounded-full inline-flex items-center gap-1 font-semibold">
                              <span className="material-symbols-outlined text-[13px]">event</span>
                              {formatFrenchDate(task.deadline)}
                            </span>
                          )}
                          {Number(task.budget) > 0 && (
                            <span className="px-2.5 py-0.5 bg-slate-50 text-slate-700 border border-slate-200 text-xs rounded-full inline-flex items-center gap-1 font-semibold">
                              ~{Number(task.budget).toLocaleString('fr-FR')} €
                            </span>
                          )}
                        </>
                      );
                    })() : (
                      <span className="px-2.5 py-0.5 bg-surface-container text-on-surface text-xs rounded-full font-semibold">
                        {task.subject || task.category || 'Projet & Scrutin SCI'}
                      </span>
                    )}
                    {task.is_recurring && (
                      <span className="px-2.5 py-0.5 bg-slate-50 text-slate-700 border border-slate-200 text-xs rounded-full inline-flex items-center gap-1 font-medium">
                        <span className="material-symbols-outlined text-[13px]">update</span>
                        /{task.recurrence_interval || 1} {task.recurrence_unit || 'sem.'}
                      </span>
                    )}
                  </div>

                  <h1
                    id="modal-task-title"
                    className="font-headline-lg text-lg sm:text-2xl text-forest-deep tracking-tight font-bold break-words"
                  >
                    {task.title || (isVoteInitiative ? "Nouvelle initiative au vote" : "Nouvelle tâche")}
                  </h1>
                  <p className="font-body-md text-xs text-on-surface-variant">
                    #{task.id || task.ref || '—'} · Difficulté {getDifficultyMeta(task.difficulty || task.complexity, task.charge_points).shortLabel} ({formatPointsFr(pointsMeta.basePoints)} pt{pointsMeta.basePoints > 1 ? 's' : ''})
                    {pointsMeta.bonusPoints > 0 ? ` + ${formatPointsFr(pointsMeta.bonusPoints)} pt${pointsMeta.bonusPoints > 1 ? 's' : ''} d'attente` : ''}
                    {!task.is_collective && getTaskPointsShare(task).participantCount > 1
                      ? ` · Partagé : ${formatPointsFr(getTaskPointsShare(task).perMemberShare)} pts/pers.`
                      : ''}
                  </p>
                  {Array.isArray(task.labels) && task.labels.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                      {task.labels.map((lbl) => (
                        <span key={lbl} className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 text-[11px] font-medium border border-slate-200/80">
                          {lbl}
                        </span>
                      ))}
                    </div>
                  )}
                  {inMarket && Array.isArray(task.suggested_members) && task.suggested_members.length > 0 && (
                    <p className="text-[11px] text-emerald-800/85 flex items-center gap-1 pt-0.5">
                      <span className="material-symbols-outlined text-[14px]">auto_awesome</span>
                      <span>
                        Suggestion discrète (libre à tous) :{' '}
                        <strong>{task.suggested_members.map((s) => s.prenom).join(', ')}</strong>
                        {task.suggested_members[0]?.reason ? ` — ${task.suggested_members[0].reason}` : ''}
                      </span>
                    </p>
                  )}
                </div>

                {/* ========================================================= */}
                {/* CARTE MAGASIN DE TÂCHES / COLLECTIF / ATTRIBUTION UNIFIÉE */}
                {/* ========================================================= */}
                {!isVoteInitiative && !isNewTask && !isExpenseValidationTask && (
                  <div className={`p-4 rounded-2xl border space-y-3 ${
                    inMarket
                      ? 'bg-emerald-50/50 border-emerald-200'
                      : task.is_collective
                        ? 'bg-indigo-50/40 border-indigo-200'
                        : 'bg-slate-50/80 border-slate-200'
                  }`}>
                    {/* Cas A : Tâche collective (chacun coche sa propre part) */}
                    {task.is_collective ? (
                      <div className="space-y-3">
                        <div className="flex items-center justify-between flex-wrap gap-2">
                          <div className="flex items-center gap-2">
                            <span className="material-symbols-outlined text-[20px] text-indigo-700">groups</span>
                            <div>
                              <h3 className="font-bold text-xs sm:text-sm text-slate-900">
                                Tâche collective · {collectiveProgress.doneCount}/{collectiveProgress.totalCount} associé{collectiveProgress.totalCount > 1 ? 's' : ''}
                              </h3>
                              <p className="text-[11px] text-slate-600">
                                Chacun valide sa propre part (+{pointsMeta.basePoints} pts) ; la tâche se clôture quand tout le monde a terminé.
                              </p>
                            </div>
                          </div>
                        </div>

                        <div className="w-full h-2 rounded-full bg-indigo-100 overflow-hidden">
                          <div
                            className="h-full bg-indigo-600 rounded-full transition-all duration-300"
                            style={{ width: `${collectiveProgress.percent}%` }}
                          />
                        </div>

                        <div className="flex flex-wrap gap-1.5">
                          {collectiveProgress.participants.map((p) => (
                            <span
                              key={p.name}
                              className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-semibold border ${
                                p.done
                                  ? 'bg-emerald-100 text-emerald-900 border-emerald-300'
                                  : 'bg-white text-slate-600 border-slate-200'
                              }`}
                            >
                              <span className="material-symbols-outlined text-[14px]">
                                {p.done ? 'check_circle' : 'radio_button_unchecked'}
                              </span>
                              <span>{p.prenom || p.name}</span>
                            </span>
                          ))}
                        </div>

                        {isOpenTask && !isProposed && !isPendingValidation && (
                          <div className="flex flex-wrap items-center gap-2 pt-1">
                            {!userDoneCollective ? (
                              <button
                                type="button"
                                disabled={claimingOnsite}
                                onClick={() => handleMarketAction('complete_part')}
                                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold shadow-xs transition-colors cursor-pointer disabled:opacity-50"
                              >
                                <span className="material-symbols-outlined text-[16px]">check_circle</span>
                                <span>J'ai fait ma part (+{pointsMeta.basePoints} pts)</span>
                              </button>
                            ) : (
                              <button
                                type="button"
                                disabled={claimingOnsite}
                                onClick={() => handleMarketAction('uncomplete_part')}
                                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-white hover:bg-slate-50 text-slate-700 border border-slate-300 text-xs font-semibold transition-colors cursor-pointer disabled:opacity-50"
                              >
                                <span className="material-symbols-outlined text-[15px]">undo</span>
                                <span>Annuler ma part</span>
                              </button>
                            )}
                          </div>
                        )}
                      </div>
                    ) : (
                      /* Cas B : Tâche standard (Magasin libre-service OU attribuée) */
                      <>
                        <div className="flex items-center justify-between flex-wrap gap-2">
                          <div className="flex items-center gap-2 min-w-0">
                            <span className={`material-symbols-outlined text-[20px] shrink-0 ${inMarket ? 'text-emerald-700' : 'text-slate-600'}`}>
                              {inMarket ? 'storefront' : 'person'}
                            </span>
                            <div className="min-w-0">
                              <h3 className="font-bold text-xs sm:text-sm text-slate-900">
                                {inMarket
                                  ? 'Disponible au Magasin de tâches'
                                  : isAssignedToCurrentUser
                                    ? 'Mission prise en charge par vous'
                                    : 'Associé en charge'}
                              </h3>
                              {inMarket && (
                                <p className="text-[11px] text-emerald-800/80">
                                  {pointsMeta.bonusPoints > 0
                                    ? `Valeur montée à ${pointsMeta.effectivePoints} pts (+${pointsMeta.bonusPoints} attente)`
                                    : `Valeur actuelle : ${pointsMeta.effectivePoints} pt${pointsMeta.effectivePoints > 1 ? 's' : ''}`}
                                  {pointsMeta.nextIncreaseInDays != null ? ` · +1 pt dans ${pointsMeta.nextIncreaseInDays} j sans preneur` : ''}
                                </p>
                              )}
                            </div>
                          </div>

                          {!isEditingAssignment && isCoordinator && (
                            <button
                              type="button"
                              onClick={() => {
                                setViewAssignedMembers(
                                  Array.isArray(task?.assigned_members) && task.assigned_members.length > 0
                                    ? task.assigned_members
                                    : (task?.assignee ? [task.assignee] : [])
                                );
                                setViewAutoAssign(Boolean(task?.auto_assign_by_workload));
                                setViewOnsitePool(inMarket);
                                setIsEditingAssignment(true);
                              }}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white border border-slate-300 text-slate-700 hover:bg-slate-50 text-xs font-semibold transition-colors cursor-pointer"
                            >
                              <span className="material-symbols-outlined text-[14px]">tune</span>
                              <span>Réattribuer</span>
                            </button>
                          )}
                        </div>

                        {!isEditingAssignment ? (
                          <div className="space-y-3">
                            {!inMarket && (
                              <div className="flex flex-wrap items-center gap-1.5">
                                {Array.isArray(task?.assigned_members) && task.assigned_members.length > 0 ? (
                                  task.assigned_members.map((m) => (
                                    <span key={m} className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-white text-slate-800 font-semibold text-xs border border-slate-200">
                                      <span className="w-2 h-2 rounded-full bg-emerald-600"></span>
                                      {m}
                                    </span>
                                  ))
                                ) : task?.assignee ? (
                                  <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-white text-slate-800 font-semibold text-xs border border-slate-200">
                                    <span className="w-2 h-2 rounded-full bg-emerald-600"></span>
                                    {task.assignee}
                                  </span>
                                ) : (
                                  <span className="text-xs text-slate-500 italic">
                                    Libre (sans titulaire)
                                  </span>
                                )}
                              </div>
                            )}

                            {/* Actions Magasin unifiées (fonctionne À DISTANCE ET SUR PLACE + multi-preneurs) */}
                            {isOpenTask && !isPendingValidation && !isProposed && (
                              <div className="flex flex-wrap items-center gap-2">
                                {!isAssignedToCurrentUser ? (
                                  <>
                                    {inMarket ? (
                                      <button
                                        type="button"
                                        disabled={claimingOnsite}
                                        onClick={() => handleMarketAction('claim')}
                                        className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-bold shadow-xs transition-all cursor-pointer disabled:opacity-50"
                                      >
                                        <span className="material-symbols-outlined text-[16px]">add_shopping_cart</span>
                                        <span>Je prends ! (+{formatPointsFr(pointsMeta.effectivePoints)} pt{pointsMeta.effectivePoints > 1 ? 's' : ''})</span>
                                      </button>
                                    ) : (
                                      <>
                                        <button
                                          type="button"
                                          disabled={claimingOnsite}
                                          onClick={() => handleMarketAction('join')}
                                          className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-bold shadow-xs transition-all cursor-pointer disabled:opacity-50"
                                        >
                                          <span className="material-symbols-outlined text-[16px]">group_add</span>
                                          <span>Rejoindre la tâche</span>
                                        </button>
                                        <button
                                          type="button"
                                          disabled={claimingOnsite}
                                          onClick={() => handleMarketAction('claim')}
                                          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-white hover:bg-slate-100 text-slate-700 border border-slate-300 text-xs font-semibold transition-all cursor-pointer disabled:opacity-50"
                                        >
                                          <span className="material-symbols-outlined text-[15px]">pan_tool</span>
                                          <span>Reprendre seul(e)</span>
                                        </button>
                                      </>
                                    )}
                                    <button
                                      type="button"
                                      disabled={claimingOnsite}
                                      onClick={() => handleMarketAction('complete')}
                                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-white hover:bg-emerald-50 text-emerald-900 border border-emerald-300 text-xs font-semibold transition-all cursor-pointer disabled:opacity-50"
                                    >
                                      <span className="material-symbols-outlined text-[16px]">task_alt</span>
                                      <span>C'est déjà fait !</span>
                                    </button>
                                  </>
                                ) : (
                                  <>
                                    <button
                                      type="button"
                                      onClick={handleRequestValidation}
                                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold shadow-xs transition-all cursor-pointer"
                                    >
                                      <span className="material-symbols-outlined text-[16px]">check_circle</span>
                                      <span>Marquer terminée (+{formatPointsFr(pointsMeta.effectivePoints)} pt{pointsMeta.effectivePoints > 1 ? 's' : ''})</span>
                                    </button>
                                    <button
                                      type="button"
                                      disabled={claimingOnsite}
                                      onClick={() => handleMarketAction('release')}
                                      className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-white hover:bg-slate-100 text-slate-600 border border-slate-200 text-xs font-semibold transition-all cursor-pointer disabled:opacity-50"
                                    >
                                      <span className="material-symbols-outlined text-[15px]">storefront</span>
                                      <span>{Array.isArray(task?.assigned_members) && task.assigned_members.length > 1 ? 'Me retirer' : 'Remettre au magasin'}</span>
                                    </button>
                                  </>
                                )}
                              </div>
                            )}
                          </div>
                        ) : (
                          <div className="space-y-2">
                            <div className="flex items-center justify-between pb-1">
                              <span className="text-xs text-on-surface-variant font-medium">
                                Remettre au Magasin libre ou désigner un associé :
                              </span>
                              <button
                                type="button"
                                onClick={() => setIsEditingAssignment(false)}
                                className="text-xs text-slate-500 hover:text-slate-800 underline cursor-pointer"
                              >
                                Annuler
                              </button>
                            </div>
                            <TaskEquityAssignmentSelector
                              selectedMembers={viewAssignedMembers}
                              onChangeMembers={setViewAssignedMembers}
                              autoAssign={viewAutoAssign}
                              onChangeAutoAssign={setViewAutoAssign}
                              onsitePresence={isTaskOnsite(task)}
                              presenceDecision={presenceDecision}
                              isOnsitePoolSelected={viewOnsitePool}
                              onSelectOnsitePool={setViewOnsitePool}
                              recommendations={recommendations}
                              allTasks={allTasksList}
                              currentTaskId={task?.id}
                              onSaveDirect={handleSaveDirectAssignment}
                              isSaving={isSavingDirectAssignment}
                            />
                          </div>
                        )}
                      </>
                    )}
                  </div>
                )}

                {/* Section Spécifique : Arbitrage d'Avance de Frais (Trésorerie SCI) */}
                {isExpenseValidationTask && !isNewTask && (
                  <div className="p-5 rounded-2xl border-2 border-emerald-400 bg-emerald-50/80 dark:bg-emerald-950/40 shadow-sm space-y-4">
                    <div className="flex items-center justify-between flex-wrap gap-2">
                      <div className="flex items-center gap-2">
                        <span className="material-symbols-outlined text-[24px] text-emerald-700 dark:text-emerald-400">
                          account_balance_wallet
                        </span>
                        <h3 className="font-headline-sm text-sm sm:text-base font-bold text-forest-deep dark:text-slate-100">
                          Arbitrage Avance de Frais — SCI Hellenvilliers
                        </h3>
                      </div>
                      <span className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-bold ${
                        task?.status === 'TERMINEE' || task?.status === 'DONE'
                          ? 'bg-emerald-200 text-emerald-900 border border-emerald-400'
                          : task?.status === 'REJECTED'
                          ? 'bg-rose-200 text-rose-900 border border-rose-400'
                          : 'bg-amber-100 text-amber-900 border border-amber-300'
                      }`}>
                        {task?.status === 'TERMINEE' || task?.status === 'DONE' ? 'Avance Validée' : task?.status === 'REJECTED' ? 'Avance Refusée' : 'En attente d\'arbitrage'}
                      </span>
                    </div>

                    <div className="bg-white/95 dark:bg-slate-900/90 rounded-xl p-4 border border-emerald-200 dark:border-emerald-800/60 space-y-3">
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs sm:text-sm">
                        <div>
                          <span className="text-slate-500 font-medium">Demandeur : </span>
                          <span className="font-bold text-slate-900 dark:text-slate-100">{expenseMemberName}</span>
                        </div>
                        <div>
                          <span className="text-slate-500 font-medium">Montant avancé : </span>
                          <span className="font-bold text-emerald-700 dark:text-emerald-400 text-base">{expenseAmount || 'Non précisé'}</span>
                        </div>
                        {expenseDate && (
                          <div>
                            <span className="text-slate-500 font-medium">Date de facture : </span>
                            <span className="font-semibold text-slate-800 dark:text-slate-200">{expenseDate}</span>
                          </div>
                        )}
                        {expenseMotif && (
                          <div>
                            <span className="text-slate-500 font-medium">Motif : </span>
                            <span className="font-semibold text-slate-800 dark:text-slate-200">{expenseMotif}</span>
                          </div>
                        )}
                      </div>

                      {expenseDocs && expenseDocs.length > 0 ? (
                        <div className="pt-3 border-t border-slate-100 dark:border-slate-800 space-y-2">
                          <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider block">
                            Justificatif / Facture jointe
                          </span>
                          <div className="flex flex-wrap items-center gap-3">
                            {expenseDocs.map((docItem, idx) => {
                              const norm = normalizeDocItem(docItem, idx);
                              const isImg = norm?.type === 'Image' || (norm?.file_type && norm.file_type.startsWith('image/')) || (norm?.url && norm.url.match(/\.(png|jpe?g|webp|gif|svg)$/i));
                              return (
                                <div key={norm?.id || idx} className="flex items-center gap-2 flex-wrap">
                                  {isImg && norm?.url && (
                                    <img
                                      src={norm.url}
                                      alt={norm.name || 'Justificatif'}
                                      onClick={() => handleViewDocument(norm)}
                                      className="w-12 h-12 object-cover rounded-lg border border-emerald-300 cursor-pointer hover:opacity-90 transition-opacity shadow-xs"
                                      title="Cliquer pour afficher dans la visionneuse"
                                    />
                                  )}
                                  <button
                                    type="button"
                                    onClick={() => handleViewDocument(norm)}
                                    className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold transition-colors shadow-xs cursor-pointer"
                                  >
                                    <span className="material-symbols-outlined text-[18px]">visibility</span>
                                    <span>Voir le justificatif</span>
                                    <span className="text-[11px] font-normal opacity-85 truncate max-w-[140px]">
                                      ({norm?.filename || norm?.name || 'Facture'})
                                    </span>
                                  </button>
                                  <a
                                    href={norm?.file_url || norm?.url}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="inline-flex items-center p-1.5 rounded-lg bg-emerald-50 hover:bg-emerald-100 text-emerald-800 border border-emerald-200 transition-colors"
                                    title="Ouvrir dans un nouvel onglet"
                                  >
                                    <span className="material-symbols-outlined text-[16px]">open_in_new</span>
                                  </a>
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      ) : (
                        <div className="pt-3 border-t border-slate-100 dark:border-slate-800 text-xs text-slate-400 italic">
                          Aucun justificatif joint à cette avance
                        </div>
                      )}
                    </div>

                    {isCoordinator && task?.status !== 'TERMINEE' && task?.status !== 'DONE' && task?.status !== 'REJECTED' && (
                      <div className="flex items-center gap-3 pt-1 flex-wrap">
                        <button
                          type="button"
                          onClick={handleValidateExpenseAction}
                          disabled={isArbitratingExpense}
                          className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-700 hover:bg-emerald-800 text-white font-bold text-xs sm:text-sm shadow-md transition-all cursor-pointer active:scale-95 disabled:opacity-50"
                        >
                          <span className="material-symbols-outlined text-[18px]">verified</span>
                          <span>Valider l'avance {expenseAmount ? `(${expenseAmount})` : ''}</span>
                        </button>
                        <button
                          type="button"
                          onClick={handleRejectExpenseAction}
                          disabled={isArbitratingExpense}
                          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-white hover:bg-rose-50 text-rose-700 border-2 border-rose-300 font-bold text-xs sm:text-sm shadow-sm transition-all cursor-pointer disabled:opacity-50"
                        >
                          <span className="material-symbols-outlined text-[18px]">close</span>
                          <span>Refuser l'avance</span>
                        </button>
                      </div>
                    )}
                  </div>
                )}

                {/* Description & Objectives */}
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <h2 className="font-headline-sm text-sm sm:text-base font-bold text-on-surface flex items-center gap-2">
                      <span className="material-symbols-outlined text-primary text-[20px]">description</span>
                      Description & Objectifs
                    </h2>
                  </div>

                  <div className="p-4 bg-canvas-slate rounded-2xl font-body-lg text-xs sm:text-sm text-on-surface leading-relaxed shadow-sm border border-slate-200/60">
                    <MarkdownContent content={task.description || (isVoteInitiative ? "Consultation des associés pour engagement de travaux." : "")} />
                  </div>
                </div>

                {/* Checklist & Plan d'Action */}
                <div className="space-y-2.5">
                  <div className="flex items-center justify-between">
                    <h2 className="font-headline-sm text-sm sm:text-base font-bold text-on-surface flex items-center gap-2">
                      <span className="material-symbols-outlined text-primary text-[20px]">fact_check</span>
                      Plan d'action &amp; Checklist
                    </h2>
                    {totalCount > 0 && (
                      <span className="px-3 py-0.5 rounded-full bg-sage-soft text-primary font-label-sm text-xs font-semibold">
                        {completedCount}/{totalCount} terminés
                      </span>
                    )}
                  </div>

                  {activeChecklist.length === 0 ? (
                    <p className="text-xs text-on-surface-variant italic py-2">
                      Aucune sous-tâche ni étape définie pour cette mission.
                    </p>
                  ) : (
                    <div className="flex flex-col gap-2">
                      {activeChecklist.map((item, idx) => {
                        const itemDone = Boolean(item && (item.done || item.completed || item.status === 'done' || item.status === 'completed'));
                        return (
                          <label
                            key={idx}
                            className={`flex items-center gap-3 p-3.5 rounded-xl cursor-pointer select-none border transition-all ${
                              itemDone
                                ? 'bg-canvas-slate/80 border-slate-200 text-on-surface/70'
                                : 'bg-white border-slate-200 text-on-surface hover:bg-sage-soft/30 shadow-xs'
                            }`}
                          >
                            <input
                              type="checkbox"
                              checked={itemDone}
                              onChange={() => handleToggleChecklist(idx)}
                              className="w-5 h-5 rounded text-primary accent-primary cursor-pointer shrink-0"
                            />
                            <span className={`text-xs sm:text-sm ${itemDone ? 'line-through opacity-70' : 'font-medium'}`}>
                              {item.text || item.title || item.label || ''}
                            </span>
                          </label>
                        );
                      })}
                    </div>
                  )}
                </div>

                {/* Documents & Justificatifs */}
                <div className="space-y-2.5 pt-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h2 className="font-headline-sm text-sm sm:text-base font-bold text-on-surface flex items-center gap-2">
                        <span className="material-symbols-outlined text-primary text-[20px]">folder_open</span>
                        Documents &amp; Justificatifs
                      </h2>
                      <p className="font-body-md text-xs text-on-surface-variant">
                        Pièces contractuelles, factures et photos
                      </p>
                    </div>

                    {/* Mode consultation étanche : boutons d'ajout réservés au mode édition */}
                  </div>

                  <div className="flex flex-col gap-2">
                    {parseTaskDocuments(task?.documents || task?.completion_docs).length === 0 && (!task?.external_links || task.external_links.length === 0) && (!task?.key_values || parseKeyValues(task.key_values).length === 0) ? (
                      <p className="text-xs text-on-surface-variant italic py-2">
                        Aucun document, lien web ou information clé joint pour cette mission.
                      </p>
                    ) : (
                      <>
                        {parseTaskDocuments(task?.documents || task?.completion_docs).map((docItem, idx) => {
                          const norm = normalizeDocItem(docItem, idx);
                          return (
                            <div key={norm.id || idx} className="p-3 bg-canvas-slate rounded-xl flex items-center justify-between gap-3 shadow-xs border border-slate-200">
                              <div className="flex items-center gap-3 min-w-0">
                                <div className={`w-10 h-10 rounded-xl flex items-center justify-center shrink-0 overflow-hidden ${
                                  norm.type === 'Image' ? 'bg-emerald-50 text-emerald-700 border border-emerald-200' : (norm.type === 'Text' ? 'bg-sky-50 text-sky-700 border border-sky-200' : 'bg-error-container/40 text-error')
                                }`}>
                                  {norm.type === 'Image' && (norm.url || norm.file_url) ? (
                                    <img
                                      src={norm.url || norm.file_url}
                                      alt={norm.name}
                                      className="w-full h-full object-cover rounded-xl"
                                      onError={(e) => {
                                        e.currentTarget.style.display = 'none';
                                        if (e.currentTarget.nextElementSibling) {
                                          e.currentTarget.nextElementSibling.classList.remove('hidden');
                                        }
                                      }}
                                    />
                                  ) : null}
                                  <span className={`material-symbols-outlined text-[20px] ${norm.type === 'Image' && (norm.url || norm.file_url) ? 'hidden' : ''}`}>
                                    {norm.type === 'Image' ? 'image' : (norm.type === 'Text' ? 'description' : 'picture_as_pdf')}
                                  </span>
                                </div>
                                <div className="min-w-0">
                                  <p className="font-label-md text-xs font-semibold text-on-surface break-words" title={norm.name}>
                                    {norm.name}
                                  </p>
                                  <p className="font-body-md text-[11px] text-outline">
                                    {norm.type || 'Document'} {norm.size ? `• ${norm.size}` : ''}
                                  </p>
                                </div>
                              </div>
                              <div className="flex items-center gap-1.5 shrink-0">
                                <button
                                  type="button"
                                  onClick={() => handleViewDocument(norm)}
                                  className="h-8 px-2 sm:px-2.5 rounded-lg bg-surface-container-lowest border border-primary text-primary text-xs font-semibold hover:bg-sage-soft transition-colors flex items-center gap-1 cursor-pointer"
                                  title="Consulter sans télécharger"
                                >
                                  <span className="material-symbols-outlined text-[15px]">visibility</span>
                                  <span className="hidden sm:inline">Consulter</span>
                                </button>
                                <button
                                  type="button"
                                  onClick={() => handleDownloadDoc(norm)}
                                  className="h-8 px-2 sm:px-2.5 rounded-lg bg-primary text-white text-xs font-semibold hover:bg-forest-deep transition-colors flex items-center gap-1 cursor-pointer shadow-xs"
                                  title="Télécharger une copie"
                                >
                                  <span className="material-symbols-outlined text-[15px]">download</span>
                                  <span className="hidden sm:inline">Télécharger</span>
                                </button>
                              </div>
                            </div>
                          );
                        })}

                        {/* Annotation 14 : Liens web fusionnés au sein des documents */}
                        {Array.isArray(task?.external_links) && task.external_links.map((linkItem, lIdx) => {
                          const linkUrl = typeof linkItem === 'string' ? linkItem : (linkItem?.url || '');
                          const linkTitle = (typeof linkItem === 'object' && linkItem?.title) ? linkItem.title : (linkUrl || 'Ressource web');
                          return (
                            <div key={`link-${lIdx}`} className="p-3 bg-canvas-slate rounded-xl flex items-center justify-between gap-3 shadow-xs border border-slate-200">
                              <div className="flex items-center gap-3 min-w-0">
                                <div className="w-10 h-10 rounded-xl bg-sky-100 text-sky-700 dark:bg-sky-950/60 dark:text-sky-300 flex items-center justify-center shrink-0 border border-sky-200 dark:border-sky-800/60">
                                  <span className="material-symbols-outlined text-[20px]">language</span>
                                </div>
                                <div className="min-w-0">
                                  <div className="flex items-center gap-2">
                                    <p className="font-label-md text-xs font-semibold text-on-surface break-words" title={linkTitle}>
                                      {linkTitle}
                                    </p>
                                    <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-sky-100 text-sky-800 dark:bg-sky-900/60 dark:text-sky-200 border border-sky-200 shrink-0">
                                      Lien web
                                    </span>
                                  </div>
                                  <a
                                    href={linkUrl}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="font-body-md text-[11px] text-primary hover:underline break-all block"
                                    title={linkUrl}
                                  >
                                    {linkUrl}
                                  </a>
                                </div>
                              </div>
                              <div className="flex items-center gap-1.5 shrink-0">
                                <a
                                  href={linkUrl}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="h-8 px-2.5 rounded-lg bg-surface-container-lowest border border-sky-400 text-sky-800 text-xs font-semibold hover:bg-sky-50 transition-colors flex items-center gap-1 cursor-pointer"
                                  title="Ouvrir dans un nouvel onglet"
                                >
                                  <span className="material-symbols-outlined text-[15px]">open_in_new</span>
                                  <span>Ouvrir</span>
                                </a>
                              </div>
                            </div>
                          );
                        })}

                        {/* Annotation 5 : Clés-valeurs rattachées (contacts, entreprises, emails, téléphones...) */}
                        <KeyValueAttachmentList
                          items={task?.key_values}
                          isEditing={false}
                          title="Informations clés & Coordonnées"
                        />
                      </>
                    )}
                  </div>
                </div>

                {/* Section Validation & Arbitrage de la Mission (#section-task-validation - Annotation 12 & 19) - Masquée pour les tâches d'avance de trésorerie */}
                {!isExpenseValidationTask && !isNewTask && (
                  (isOpenTask && !isPendingValidation && !isProposed && isAssignedToCurrentUser) ||
                  (isPendingValidation && (isCoordinator || isAssignedToCurrentUser)) ||
                  (isProposed && (isCoordinator || isAuthor))
                ) && (
                  <div
                    ref={validationSectionRef}
                    id="section-task-validation"
                    className={`p-5 rounded-2xl border-2 shadow-sm space-y-4 scroll-mt-6 ${
                      isProposed
                        ? 'border-amber-300 bg-amber-50/70 dark:bg-amber-950/30'
                        : isPendingValidation
                        ? 'border-emerald-300 bg-emerald-50/70 dark:bg-emerald-950/30'
                        : 'border-emerald-300/80 bg-emerald-50/60 dark:bg-emerald-950/20'
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <span className={`material-symbols-outlined text-[24px] ${
                          isProposed ? 'text-amber-700' : isPendingValidation ? 'text-emerald-700' : 'text-emerald-700'
                        }`}>
                          {isProposed ? 'pending_actions' : 'verified'}
                        </span>
                        <h3 className="font-headline-sm text-sm sm:text-base font-bold text-forest-deep dark:text-slate-100">
                          {isProposed
                            ? 'Arbitrage de la Proposition de Tâche'
                            : isPendingValidation
                            ? 'Arbitrage & Clôture de la Mission'
                            : 'Validation de la Mission'}
                        </h3>
                      </div>
                      {getTaskStatusMeta(task).status === 'PROPOSED' ? (
                        <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-bold bg-amber-100 text-amber-900 border border-amber-300">
                          <span className="w-2 h-2 rounded-full bg-amber-600 animate-pulse"></span>
                          En attente de validation
                        </span>
                      ) : getTaskStatusMeta(task).status === 'PENDING_VALIDATION' ? (
                        <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-bold bg-emerald-100 text-emerald-800 border border-emerald-300">
                          <span className="w-2 h-2 rounded-full bg-emerald-600 animate-pulse"></span>
                          En attente d'archivage
                        </span>
                      ) : getTaskStatusMeta(task).status === 'DONE' ? (
                        <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-bold bg-slate-100 text-slate-700 border border-slate-300">
                          <span className="w-2 h-2 rounded-full bg-slate-500"></span>
                          Archivée
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-bold bg-sky-100 text-sky-800 border border-sky-200">
                          <span className="w-2 h-2 rounded-full bg-sky-600"></span>
                          En cours
                        </span>
                      )}
                    </div>

                    <p className="text-xs text-on-surface-variant leading-relaxed">
                      {isProposed
                        ? "Cette tâche a été proposée par un associé. Les coordinateurs peuvent l'examiner, la compléter (documents, sous-tâches, assignés) puis l'accepter ou la refuser."
                        : isPendingValidation
                        ? "Le membre en charge a déclaré la réalisation des travaux. Les coordinateurs statutaires peuvent confirmer l'archivage ou renvoyer en cours pour corrections."
                        : "Vous êtes l'associé en charge de cette mission. Une fois vos travaux achevés et vos justificatifs joints, validez la mission pour la soumettre à l'arbitrage des coordinateurs."}
                    </p>

                    {/* Bloc d'attribution équitable, présence & vivier sur place */}
                    {isProposed && isCoordinator && (
                      <TaskEquityAssignmentSelector
                        selectedMembers={selectedValidationMembers}
                        onChangeMembers={setSelectedValidationMembers}
                        autoAssign={editAutoAssignByWorkload}
                        onChangeAutoAssign={setEditAutoAssignByWorkload}
                        onsitePresence={isTaskOnsite(task)}
                        presenceDecision={presenceDecision}
                        isOnsitePoolSelected={leaveInOnsitePool}
                        onSelectOnsitePool={setLeaveInOnsitePool}
                        recommendations={recommendations}
                        allTasks={allTasksList}
                        currentTaskId={task?.id}
                      />
                    )}

                    <div className="pt-2 flex flex-wrap items-center gap-3">
                      {/* Cas 1 : Tâche proposée (orange) - Arbitrage coordinateur vers Magasin libre, Collectif ou Assignation */}
                      {isProposed && isCoordinator && (
                        <>
                          <button
                            type="button"
                            onClick={() => handleAcceptModalTask('market')}
                            className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-emerald-700 hover:bg-emerald-800 text-white font-bold text-xs sm:text-sm shadow-xs transition-all cursor-pointer"
                          >
                            <span className="material-symbols-outlined text-[17px]">storefront</span>
                            <span>Publier au Magasin (libre)</span>
                          </button>
                          {selectedValidationMembers.length > 0 && (
                            <button
                              type="button"
                              onClick={() => handleAcceptModalTask('manual')}
                              className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-white hover:bg-emerald-50 text-emerald-900 border border-emerald-300 font-bold text-xs sm:text-sm transition-all cursor-pointer"
                            >
                              <span className="material-symbols-outlined text-[17px]">person_check</span>
                              <span>Assigner ({selectedValidationMembers.length})</span>
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => handleAcceptModalTask('collective')}
                            className="inline-flex items-center gap-1.5 px-3.5 py-2.5 rounded-xl bg-indigo-50 hover:bg-indigo-100 text-indigo-900 border border-indigo-200 font-semibold text-xs sm:text-sm transition-all cursor-pointer"
                            title="Chaque associé concerné cochera sa propre part"
                          >
                            <span className="material-symbols-outlined text-[17px]">groups</span>
                            <span>Collective</span>
                          </button>
                          <button
                            type="button"
                            onClick={handleRejectModalTask}
                            className="inline-flex items-center gap-1.5 px-3.5 py-2.5 rounded-xl bg-white hover:bg-rose-50 text-rose-700 border border-rose-200 font-semibold text-xs sm:text-sm transition-all cursor-pointer"
                          >
                            <span className="material-symbols-outlined text-[17px]">close</span>
                            <span>Rejeter</span>
                          </button>
                        </>
                      )}

                      {isProposed && !isCoordinator && (
                        <div className="text-xs font-semibold text-amber-900 bg-amber-100/70 p-3 rounded-xl border border-amber-300 w-full flex items-center gap-2">
                          <span className="material-symbols-outlined text-amber-700 text-[18px]">pending</span>
                          <span>Proposition à l'étude par les coordinateurs.</span>
                        </div>
                      )}

                      {/* Cas 2 : Tâche en cours (bleu) - Callout & Bouton 'Valider la mission' STRICTEMENT réservé à l'associé en charge (Annotation 12) */}
                      {isOpenTask && !isPendingValidation && !isProposed && isAssignedToCurrentUser && !task.is_collective && (
                        <button
                          type="button"
                          onClick={handleRequestValidation}
                          className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-xs sm:text-sm shadow-md transition-all cursor-pointer active:scale-95"
                        >
                          <span className="material-symbols-outlined text-[18px]">check_circle</span>
                          <span>Valider la mission</span>
                        </button>
                      )}

                      {/* Cas 3 : Tâche à valider (vert) - Validation finale coordinateur */}
                      {isPendingValidation && isCoordinator && (
                        <>
                          {!task.is_collective && getTaskPointsShare(task).participantCount > 0 && (
                            <div className="w-full text-xs text-emerald-950 bg-emerald-50/80 border border-emerald-200 rounded-xl px-3 py-2 flex flex-wrap items-center justify-between gap-2">
                              <span>
                                Répartition déclarée : <strong>{getTaskPointsShare(task).participants.map((p) => p.split(' ')[0]).join(', ')}</strong>
                              </span>
                              <span className="font-mono font-bold text-emerald-800">
                                {formatPointsFr(getTaskPointsShare(task).perMemberShare)} pt{getTaskPointsShare(task).perMemberShare > 1 ? 's' : ''}/pers.
                              </span>
                            </div>
                          )}
                          <button
                            type="button"
                            onClick={handleValidateModalTask}
                            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-700 hover:bg-emerald-800 text-white font-bold text-xs sm:text-sm shadow-md transition-all cursor-pointer"
                          >
                            <span className="material-symbols-outlined text-[18px]">check_circle</span>
                            <span>Confirmer la réalisation &amp; Clôturer</span>
                          </button>
                          <button
                            type="button"
                            onClick={handleInvalidateModalTask}
                            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-white hover:bg-amber-50 text-amber-900 border-2 border-amber-300 font-bold text-xs sm:text-sm shadow-sm transition-all cursor-pointer"
                          >
                            <span className="material-symbols-outlined text-[18px]">undo</span>
                            <span>Renvoyer en cours (corrections requises)</span>
                          </button>
                        </>
                      )}

                      {isPendingValidation && !isCoordinator && (
                        <div className="text-xs font-semibold text-emerald-900 bg-emerald-50 p-3 rounded-xl border border-emerald-200 w-full flex items-center gap-2">
                          <span className="material-symbols-outlined text-emerald-700 text-[18px]">hourglass_top</span>
                          <span>En attente d'arbitrage pour archivage par les coordinateurs.</span>
                        </div>
                      )}
                    </div>
                  </div>
                )}

              </div>
            )}

            {/* MODE ÉDITION */}
            {mode === 'edit' && (
              <div className="space-y-6 animate-in fade-in duration-150">
                {/* Callout d'Henri pour Bug Report */}
                {isBugReportEffective && (
                  <div className="bg-amber-50/90 dark:bg-amber-950/40 border-2 border-amber-400 dark:border-amber-600 rounded-2xl p-4 sm:p-5 shadow-sm space-y-3 animate-in fade-in duration-200">
                    <div className="flex items-center gap-2.5 text-amber-900 dark:text-amber-200">
                      <span className="material-symbols-outlined text-[24px] text-amber-700 dark:text-amber-400">
                        pest_control
                      </span>
                      <h4 className="font-headline-sm text-sm sm:text-base font-bold">
                        Message d'Henri Jamet — Traque aux bugs &amp; suggestions
                      </h4>
                    </div>
                    <div className="p-4 bg-white/90 dark:bg-slate-900/80 rounded-xl border border-amber-200 dark:border-amber-800/60 font-body-md text-xs sm:text-sm text-amber-950 dark:text-amber-100 leading-relaxed space-y-2">
                      <p>
                        Bien que j'ai fait tout mon possible pour rendre ce site aussi parfait que faire se peut, je crains qu'il n'y ait toujours d'ignobles bugs et de merveilleuses améliorations qui s'y cachent. Et j'ai besoin de vous pour les débusquer !!! Merci de préciser ci-dessous les comportements anormaux observés, les fonctionnalités rêvées, les optimisations à apporter etc.
                      </p>
                      <p className="font-bold">
                        Soyez franc.he.s, cruel.le.s, sans pitié.<br />
                        J'encaisserai.
                      </p>
                    </div>
                  </div>
                )}

                {/* Header d'édition (wrapping propre sur mobile) */}
                <div className="bg-canvas-slate/60 border border-slate-200 p-3 sm:p-3.5 rounded-xl flex flex-wrap items-center justify-between gap-2.5 shadow-2xs">
                  <div className="flex items-center gap-2 min-w-0 flex-1">
                    <span className="material-symbols-outlined text-primary text-[20px] shrink-0">
                      {isNewTask ? (isVoteInitiative ? 'how_to_vote' : 'add_task') : 'edit_document'}
                    </span>
                    <div className="min-w-0">
                      <span className="font-bold text-xs sm:text-sm text-forest-deep block truncate">
                        {isNewTask 
                          ? (isVoteInitiative ? 'Nouvelle initiative au vote' : 'Nouvelle tâche') 
                          : `Édition — #${task.ref || task.id}`}
                      </span>
                      <span className="text-[11px] text-on-surface-variant font-medium block truncate">
                        {isNewTask ? 'Remplissez puis validez en bas' : 'Modifiez puis enregistrez en bas'}
                      </span>
                    </div>
                  </div>

                  {/* Annotation 3 : Bouton d'import Markdown réservé à Henri Jamet */}
                  {isHenri && (
                    <button
                      type="button"
                      onClick={() => {
                        setMarkdownImportError('');
                        setIsMarkdownImportOpen(true);
                      }}
                      className="px-2.5 sm:px-3 py-1.5 rounded-lg bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-semibold flex items-center gap-1.5 transition-all shadow-2xs cursor-pointer shrink-0"
                      title="Importer les champs depuis un artefact Markdown (sci-task-creator)"
                    >
                      <span className="material-symbols-outlined text-[16px]">description</span>
                      <span className="sm:hidden whitespace-nowrap">Import .md</span>
                      <span className="hidden sm:inline whitespace-nowrap">Importer depuis Markdown</span>
                    </button>
                  )}
                </div>

                {/* Bannière de confirmation après import Markdown réussi */}
                {importSuccessBanner && (
                  <div className="p-3 bg-emerald-50 border border-emerald-300 dark:bg-emerald-950/40 dark:border-emerald-800 rounded-xl flex items-center justify-between gap-2 text-xs font-semibold text-emerald-900 dark:text-emerald-200 animate-in fade-in duration-200 shadow-2xs">
                    <div className="flex items-center gap-2">
                      <span className="material-symbols-outlined text-emerald-600 text-[18px]">check_circle</span>
                      <span>{importSuccessBanner}</span>
                    </div>
                    <button
                      type="button"
                      onClick={() => setImportSuccessBanner('')}
                      className="text-emerald-700 hover:text-emerald-900 cursor-pointer"
                      title="Fermer la notification"
                    >
                      <span className="material-symbols-outlined text-[16px]">close</span>
                    </button>
                  </div>
                )}

                {/* Section 1 : Gouvernance & Gestion technique (Réservée aux coordinateurs Henri & Joséphine, ou Initiative au vote) */}
                {(isCoordinator || isVoteInitiative) && (
                  <section className="bg-white border-2 border-emerald-600/30 rounded-2xl p-4 sm:p-5 shadow-xs flex flex-col gap-4">
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                      <div className="flex items-center gap-2">
                        <span className="material-symbols-outlined text-forest-deep text-[22px]">admin_panel_settings</span>
                        <h3 className="font-headline-sm text-sm sm:text-base font-bold text-forest-deep">
                          {isVoteInitiative ? 'Paramètres du Scrutin' : 'Gouvernance & Gestion technique'}
                        </h3>
                      </div>
                    </div>

                    <div className={`grid gap-4 ${isVoteInitiative ? 'grid-cols-1 sm:grid-cols-2' : 'grid-cols-1 sm:grid-cols-3'}`}>
                      <div className="flex flex-col gap-1">
                        <label className="font-label-md text-xs font-semibold text-on-surface">Sujet / Emplacement</label>
                        <CustomSelect
                          id="select-task-category"
                          value={editSubject}
                          onChange={(e) => setEditSubject(e.target.value)}
                          options={categoryOptions}
                          className="h-10 text-xs sm:text-sm"
                        />
                      </div>

                      {/* Difficulté / Pénibilité (pilote exclusivement les points d'équité 1 à 8 pts) */}
                      {!isVoteInitiative && (
                        <div className="flex flex-col gap-1">
                          <label className="font-label-md text-xs font-semibold text-on-surface flex items-center gap-1">
                            <span className="material-symbols-outlined text-[15px] text-indigo-700">fitness_center</span>
                            <span>Difficulté / Pénibilité (points d'équité)</span>
                          </label>
                          <CustomSelect
                            value={normalizeDifficulty(editComplexity)}
                            onChange={(e) => setEditComplexity(e.target.value)}
                            options={DIFFICULTY_OPTIONS.map((d) => ({ value: d.value, label: d.label }))}
                            className="h-10 text-xs sm:text-sm"
                          />
                          <span className="text-[11px] text-on-surface-variant">
                            À quel point c'est pesant pour celui qui s'en charge (indépendant de l'urgence).
                          </span>
                        </div>
                      )}

                      {/* Prix estimé / Devis (€) */}
                      <div className="flex flex-col gap-1">
                        <label htmlFor="input-task-budget" className="font-label-md text-xs font-semibold text-on-surface flex items-center gap-1">
                          <span className="material-symbols-outlined text-[16px] text-primary">payments</span>
                          <span>Prix estimé / Devis (€)</span>
                        </label>
                        <div className="relative flex items-center">
                          <input
                            type="number"
                            id="input-task-budget"
                            min="0"
                            step="0.01"
                            placeholder="Ex : 2049 (optionnel)"
                            value={editBudget}
                            onChange={(e) => setEditBudget(e.target.value)}
                            className="w-full h-10 px-3 pr-8 text-xs sm:text-sm bg-white border border-slate-300 rounded-xl focus:outline-none focus:ring-2 focus:ring-primary font-medium"
                          />
                          {editBudget !== '' && (
                            <button
                              type="button"
                              onClick={() => setEditBudget('')}
                              className="absolute right-2.5 text-slate-400 hover:text-slate-600 cursor-pointer p-0.5"
                              title="Effacer le montant"
                            >
                              <span className="material-symbols-outlined text-[16px]">close</span>
                            </button>
                          )}
                        </div>
                        <span className="text-[11px] text-on-surface-variant">
                          Affiché sous forme de badge « Devis : ~… € » sur la carte de la tâche
                        </span>
                      </div>
                    </div>

                    {/* Grille Urgence (rapidité d'action), Deadline & Statut */}
                    {!isVoteInitiative && (
                      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                        <div className="flex flex-col gap-1">
                          <label className="font-label-md text-xs font-semibold text-on-surface flex items-center gap-1">
                            <span className="material-symbols-outlined text-[15px] text-amber-700">schedule</span>
                            <span>Urgence (rapidité d'action)</span>
                          </label>
                          <CustomSelect
                            value={normalizeUrgency(editPriority)}
                            onChange={(e) => setEditPriority(e.target.value)}
                            options={URGENCY_OPTIONS.map((u) => ({ value: u.value, label: u.label }))}
                            className="h-10 text-xs sm:text-sm"
                          />
                          <span className="text-[11px] text-on-surface-variant">
                            Pilote le délai d'attribution avant séjour, sans changer les points.
                          </span>
                        </div>

                        <div className="flex flex-col gap-1">
                          <label className="font-label-md text-xs font-semibold text-on-surface">Date d'échéance (deadline)</label>
                          <input
                            type="date"
                            value={editDeadline}
                            onChange={(e) => setEditDeadline(e.target.value)}
                            className="w-full h-10 px-3 text-xs sm:text-sm bg-white border border-slate-300 rounded-xl focus:outline-none focus:ring-2 focus:ring-primary font-medium"
                          />
                        </div>

                        {!isNewTask && isCoordinator && (
                          <div className="flex flex-col gap-1">
                            <label className="font-label-md text-xs font-semibold text-on-surface">Statut de la tâche</label>
                            <CustomSelect
                              value={editStatus}
                              onChange={(e) => setEditStatus(e.target.value)}
                              options={[
                                { value: 'PROPOSED', label: 'Proposition' },
                                { value: 'A_FAIRE', label: 'À faire' },
                                { value: 'EN_COURS', label: 'En cours' },
                                { value: 'PENDING_VALIDATION', label: 'À valider' },
                                { value: 'DONE', label: 'Terminée' }
                              ]}
                              className="h-10 text-xs sm:text-sm"
                            />
                          </div>
                        )}
                      </div>
                    )}

                    {/* Presence on site required */}
                    <label className="flex items-center gap-3 p-3 bg-canvas-slate rounded-xl border border-slate-200 select-none cursor-pointer">
                      <input
                        type="checkbox"
                        checked={editOnsitePresence}
                        onChange={(e) => setEditOnsitePresence(e.target.checked)}
                        className="w-4 h-4 rounded text-primary accent-primary cursor-pointer"
                      />
                      <div className="text-xs">
                        <strong className="text-forest-deep block">Présence requise sur place (sur le domaine)</strong>
                        <span className="text-on-surface-variant">Sera inscrite sur la feuille de route du prochain séjour</span>
                      </div>
                    </label>

                    {/* Annotation 1 : Récurrence de la tâche */}
                    {!isVoteInitiative && (
                      <div className="p-3.5 bg-canvas-slate rounded-xl border border-slate-200 space-y-3">
                        <label className="flex items-center gap-3 select-none cursor-pointer">
                          <input
                            type="checkbox"
                            id="toggle-task-recurring"
                            checked={editIsRecurring}
                            onChange={(e) => setEditIsRecurring(e.target.checked)}
                            className="w-4 h-4 rounded text-primary accent-primary cursor-pointer"
                          />
                          <div className="text-xs">
                            <strong className="text-forest-deep flex items-center gap-1.5">
                              <span className="material-symbols-outlined text-[16px] text-primary">update</span>
                              Tâche récurrente (programmation périodique)
                            </strong>
                            <span className="text-on-surface-variant">Se reprogramme automatiquement selon l'intervalle configuré</span>
                          </div>
                        </label>

                        {editIsRecurring && (
                          <div className="pt-2 border-t border-slate-200/80 flex flex-wrap items-center gap-3 animate-in fade-in duration-150">
                            <span className="text-xs font-medium text-on-surface">Répéter tous les</span>
                            <input
                              type="number"
                              id="input-recurrence-interval"
                              min={1}
                              max={365}
                              value={editRecurrenceInterval}
                              onChange={(e) => setEditRecurrenceInterval(Math.max(1, parseInt(e.target.value, 10) || 1))}
                              className="w-16 h-9 px-2.5 text-xs text-center font-bold bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-primary"
                            />
                            <CustomSelect
                              id="select-recurrence-unit"
                              value={editRecurrenceUnit}
                              onChange={(e) => setEditRecurrenceUnit(e.target.value)}
                              options={[
                                { value: 'jours', label: 'Jour(s)' },
                                { value: 'semaines', label: 'Semaine(s)' },
                                { value: 'mois', label: 'Mois' },
                                { value: 'sejours', label: 'Séjour(s) sur le domaine' },
                              ]}
                              className="h-9 min-w-[150px] text-xs font-semibold"
                            />
                          </div>
                        )}
                      </div>
                    )}
                  </section>
                )}

                {/* Section 2 : Champs standards (accessibles aux membres) */}
                <section className="bg-white border border-slate-200 rounded-2xl p-4 sm:p-5 shadow-xs flex flex-col gap-4">
                  <div className="flex items-center justify-between border-b border-slate-100 pb-3">
                    <h3 className="font-headline-sm text-sm sm:text-base font-bold text-on-surface flex items-center gap-2">
                      <span className="material-symbols-outlined text-primary text-[20px]">assignment</span>
                      {isVoteInitiative ? "Détails de l'initiative soumise au vote" : "Champs standards"}
                    </h3>
                  </div>

                  <div className="flex flex-col gap-1">
                    <label className="font-label-md text-xs font-semibold text-on-surface">
                      {isVoteInitiative ? "Intitulé de l'initiative au vote" : "Titre de la tâche"}
                    </label>
                    <input
                      type="text"
                      value={editTitle}
                      onChange={(e) => setEditTitle(e.target.value)}
                      placeholder={isVoteInitiative ? "Ex: Rénovation Façade Est & Volets Presbytère" : "Titre de la tâche..."}
                      className="bg-white dark:bg-slate-800 rounded-lg px-3.5 py-2.5 text-xs sm:text-sm border border-slate-300 dark:border-slate-700 focus:outline-none focus:ring-2 focus:ring-primary font-medium"
                    />
                  </div>

                  <div className="flex flex-col gap-1">
                    <label className="font-label-md text-xs font-semibold text-on-surface">Description détaillée &amp; Justificatifs</label>
                    <textarea
                      ref={descriptionTextareaRef}
                      rows={6}
                      value={editDescription}
                      onChange={(e) => {
                        setEditDescription(e.target.value);
                        adjustDescriptionHeight(e.target);
                      }}
                      placeholder={isVoteInitiative ? "Expliquez l'urgence, le contexte, l'impact sur la propriété et l'intérêt pour la SCI..." : "Description..."}
                      className="bg-white dark:bg-slate-800 rounded-lg px-3.5 py-2.5 text-xs sm:text-sm border border-slate-300 dark:border-slate-700 focus:outline-none focus:ring-2 focus:ring-primary leading-relaxed resize-y min-h-[140px] max-h-[1500px] overflow-y-auto"
                    />
                  </div>

                  {/* Annotation 4 : Options de vote dynamiques et options statutaires obligatoires */}
                  {isVoteInitiative && (
                    <div className="space-y-3 pt-2 border-t border-slate-100">
                      <div className="flex items-center justify-between">
                        <div>
                          <label className="font-label-md text-xs font-semibold text-on-surface block">
                            Options de vote personnalisées
                          </label>
                          <span className="text-[11px] text-on-surface-variant font-medium">
                            Choix proposés aux associés pour ce scrutin
                          </span>
                        </div>
                        <button
                          type="button"
                          onClick={() => setEditVoteOptions([...editVoteOptions, `Option ${editVoteOptions.length + 1}`])}
                          className="text-xs font-semibold text-emerald-800 bg-white border border-emerald-600 hover:bg-emerald-50 px-2.5 py-1 rounded-full cursor-pointer transition-colors shadow-xs flex items-center gap-1"
                        >
                          <span className="material-symbols-outlined text-[14px]">add</span>
                          Ajouter une option
                        </button>
                      </div>

                      <div className="space-y-2">
                        {editVoteOptions.map((opt, idx) => (
                          <div key={idx} className="flex items-center gap-2 p-2 bg-canvas-slate rounded-xl border border-slate-200">
                            <span className="w-5 h-5 rounded-full bg-emerald-100 text-emerald-800 font-bold text-[11px] flex items-center justify-center shrink-0">
                              {idx + 1}
                            </span>
                            <input
                              type="text"
                              value={opt}
                              onChange={(e) => {
                                const updated = [...editVoteOptions];
                                updated[idx] = e.target.value;
                                setEditVoteOptions(updated);
                              }}
                              placeholder={`Libellé de l'option ${idx + 1}...`}
                              className="flex-1 bg-white border border-slate-300 rounded-lg px-2.5 py-1 text-xs text-on-surface focus:outline-none focus:border-emerald-600 font-medium"
                            />
                            <button
                              type="button"
                              onClick={() => setEditVoteOptions(editVoteOptions.filter((_, i) => i !== idx))}
                              className="w-7 h-7 flex items-center justify-center text-rose-600 hover:bg-rose-50 rounded-lg cursor-pointer transition-colors"
                              title="Supprimer cette option"
                            >
                              <span className="material-symbols-outlined text-[16px]">delete</span>
                            </button>
                          </div>
                        ))}
                        {editVoteOptions.length === 0 && (
                          <p className="text-xs text-on-surface-variant italic py-1">
                            Aucune option personnalisée définie. Cliquez sur « Ajouter une option ».
                          </p>
                        )}
                      </div>
                    </div>
                  )}

                  {/* Labels de domaine / compétences (suggère automatiquement les associés pertinents) */}
                  {!isVoteInitiative && (
                    <div className="space-y-2 pt-1">
                      <label className="font-label-md text-xs font-semibold text-on-surface block">
                        Labels de domaine (optionnel)
                      </label>
                      <div className="flex flex-wrap gap-1.5">
                        {TASK_DOMAIN_LABELS.map((lbl) => {
                          const active = editLabels.includes(lbl);
                          return (
                            <button
                              key={lbl}
                              type="button"
                              onClick={() =>
                                setEditLabels((prev) =>
                                  prev.includes(lbl) ? prev.filter((x) => x !== lbl) : [...prev, lbl]
                                )
                              }
                              className={`px-2.5 py-1 rounded-full text-xs font-semibold border transition-colors cursor-pointer ${
                                active
                                  ? 'bg-emerald-700 text-white border-emerald-700'
                                  : 'bg-white text-slate-600 border-slate-200 hover:border-emerald-300'
                              }`}
                            >
                              {lbl}
                            </button>
                          );
                        })}
                        {editLabels
                          .filter((l) => !TASK_DOMAIN_LABELS.includes(l))
                          .map((custom) => (
                            <button
                              key={custom}
                              type="button"
                              onClick={() => setEditLabels((prev) => prev.filter((x) => x !== custom))}
                              className="px-2.5 py-1 rounded-full text-xs font-semibold bg-emerald-700 text-white border border-emerald-700 inline-flex items-center gap-1 cursor-pointer"
                            >
                              <span>{custom}</span>
                              <span className="material-symbols-outlined text-[13px]">close</span>
                            </button>
                          ))}
                      </div>
                      <div className="flex items-center gap-2">
                        <input
                          type="text"
                          value={customLabelInput}
                          onChange={(e) => setCustomLabelInput(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') {
                              e.preventDefault();
                              const clean = customLabelInput.trim();
                              if (clean && !editLabels.includes(clean)) {
                                setEditLabels((prev) => [...prev, clean]);
                              }
                              setCustomLabelInput('');
                            }
                          }}
                          placeholder="Ajouter un label libre (Entrée)..."
                          className="flex-1 bg-white dark:bg-slate-800 rounded-lg px-3 py-1.5 text-xs border border-slate-300 dark:border-slate-700 focus:outline-none focus:ring-2 focus:ring-primary"
                        />
                        <button
                          type="button"
                          onClick={() => {
                            const clean = customLabelInput.trim();
                            if (clean && !editLabels.includes(clean)) {
                              setEditLabels((prev) => [...prev, clean]);
                            }
                            setCustomLabelInput('');
                          }}
                          className="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-semibold cursor-pointer"
                        >
                          Ajouter
                        </button>
                      </div>
                    </div>
                  )}

                  {/* Annotation 3 : Sous-tâches & Checklists */}
                  <div className="space-y-2 pt-1">
                    <div className="flex items-center justify-between">
                      <label className="font-label-md text-xs font-semibold text-on-surface">Sous-tâches &amp; Checklists</label>
                      <button
                        type="button"
                        onClick={addChecklistItem}
                        className="text-xs font-semibold text-emerald-800 bg-white border border-emerald-600 hover:bg-emerald-50 px-2.5 py-1 rounded-full cursor-pointer transition-colors shadow-xs flex items-center gap-1"
                      >
                        <span className="material-symbols-outlined text-[14px]">add</span>
                        Ajouter une sous-tâche
                      </button>
                    </div>

                    <div className="space-y-2">
                      {editChecklist.map((item, idx) => (
                        <div key={idx} className="flex items-center gap-2 p-2 bg-canvas-slate rounded-xl border border-slate-200">
                          <input
                            type="checkbox"
                            checked={item.done}
                            onChange={() => {
                              const updated = [...editChecklist];
                              updated[idx] = { ...updated[idx], done: !updated[idx].done };
                              setEditChecklist(updated);
                            }}
                            className="w-4 h-4 rounded text-primary accent-primary cursor-pointer shrink-0"
                          />
                          <input
                            type="text"
                            value={item.text}
                            onChange={(e) => updateChecklistText(idx, e.target.value)}
                            placeholder="Libellé de la sous-tâche..."
                            className="flex-1 bg-white border border-slate-300 rounded-lg px-2.5 py-1 text-xs text-on-surface focus:outline-none focus:border-emerald-600"
                          />
                          <button
                            type="button"
                            onClick={() => removeChecklistItem(idx)}
                            className="w-7 h-7 flex items-center justify-center text-error hover:bg-error-container/30 rounded-lg cursor-pointer"
                          >
                            <span className="material-symbols-outlined text-[16px]">close</span>
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>
                </section>

                {/* Section Attribution & Mode Magasin (Réservée aux coordinateurs : les créateurs décrivent uniquement la tâche) */}
                {!isVoteInitiative && isCoordinator && (
                  <section className="bg-white border border-slate-200 rounded-2xl p-4 sm:p-5 shadow-2xs flex flex-col gap-3">
                    <div className="flex items-center justify-between border-b border-slate-100 pb-2.5">
                      <h3 className="font-headline-sm text-sm sm:text-base font-bold text-forest-deep flex items-center gap-2">
                        <span className="material-symbols-outlined text-emerald-700 text-[20px]">storefront</span>
                        <span>Mode de prise en charge</span>
                      </h3>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          setEditPublishToMarket(true);
                          setEditIsCollective(false);
                          setEditMembers([]);
                          setEditAutoAssignByWorkload(false);
                        }}
                        className={`p-3 rounded-xl border text-left transition-all cursor-pointer ${
                          editPublishToMarket && !editIsCollective
                            ? 'bg-emerald-50 border-emerald-500 ring-1 ring-emerald-500/30'
                            : 'bg-slate-50/70 border-slate-200 hover:border-slate-300'
                        }`}
                      >
                        <div className="flex items-center gap-1.5 text-xs font-bold text-emerald-900">
                          <span className="material-symbols-outlined text-[16px]">storefront</span>
                          <span>Magasin libre</span>
                        </div>
                        <p className="text-[11px] text-slate-600 mt-0.5 leading-snug">
                          Tout le monde peut la prendre ; les points montent si elle attend.
                        </p>
                      </button>

                      <button
                        type="button"
                        onClick={() => {
                          setEditPublishToMarket(false);
                          setEditIsCollective(true);
                          setEditAutoAssignByWorkload(false);
                          if (!editMembers || editMembers.length === 0) {
                            setEditMembers(DEFAULT_COLLECTIVE_MEMBERS);
                          }
                        }}
                        className={`p-3 rounded-xl border text-left transition-all cursor-pointer ${
                          editIsCollective
                            ? 'bg-indigo-50 border-indigo-500 ring-1 ring-indigo-500/30'
                            : 'bg-slate-50/70 border-slate-200 hover:border-slate-300'
                        }`}
                      >
                        <div className="flex items-center gap-1.5 text-xs font-bold text-indigo-900">
                          <span className="material-symbols-outlined text-[16px]">groups</span>
                          <span>Tâche collective</span>
                        </div>
                        <p className="text-[11px] text-slate-600 mt-0.5 leading-snug">
                          Chacun coche sa propre part (ex. cartons, tri).
                        </p>
                      </button>

                      <button
                        type="button"
                        onClick={() => {
                          setEditPublishToMarket(false);
                          setEditIsCollective(false);
                        }}
                        className={`p-3 rounded-xl border text-left transition-all cursor-pointer ${
                          !editPublishToMarket && !editIsCollective
                            ? 'bg-slate-100 border-slate-500 ring-1 ring-slate-400/30'
                            : 'bg-slate-50/70 border-slate-200 hover:border-slate-300'
                        }`}
                      >
                        <div className="flex items-center gap-1.5 text-xs font-bold text-slate-900">
                          <span className="material-symbols-outlined text-[16px]">person_check</span>
                          <span>Assigner directement</span>
                        </div>
                        <p className="text-[11px] text-slate-600 mt-0.5 leading-snug">
                          Désigner un associé précis (notification ciblée).
                        </p>
                      </button>
                    </div>

                    {(!editPublishToMarket || editIsCollective) && (
                      <TaskEquityAssignmentSelector
                        selectedMembers={editMembers}
                        onChangeMembers={(next) => {
                          setEditMembers(next);
                          if (next.length > 0 && !editIsCollective) setEditPublishToMarket(false);
                        }}
                        autoAssign={editAutoAssignByWorkload}
                        onChangeAutoAssign={setEditAutoAssignByWorkload}
                        recommendations={recommendations}
                        allTasks={allTasksList}
                        currentTaskId={task?.id}
                        title={editIsCollective ? 'Associés concernés par cette tâche collective' : 'Associé(s) désigné(s)'}
                      />
                    )}
                  </section>
                )}

                {/* Section 3 : Documents & Pièces jointes (Annotations 12, 13 & 14) */}
                <section className="bg-white border border-slate-200 rounded-2xl p-4 sm:p-5 shadow-xs flex flex-col gap-4">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                    <div>
                      <h3 className="font-headline-sm text-sm sm:text-base font-bold text-on-surface flex items-center gap-2">
                        <span className="material-symbols-outlined text-primary text-[20px]">folder_open</span>
                        <span>Documents &amp; Pièces jointes</span>
                      </h3>
                      <p className="font-body-md text-xs text-on-surface-variant">
                        Plans, factures, justificatifs, photos ou liens web (PDF, PNG, JPG, URL)
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          setDroppedFileForUpload(null);
                          setIsUploadDocModalOpen(true);
                        }}
                        className="inline-flex items-center gap-1.5 h-9 px-3 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold shadow-xs transition-colors cursor-pointer"
                      >
                        <span className="material-symbols-outlined text-[16px]">upload_file</span>
                        <span>Ajouter un nouveau document</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => setIsSelectExistingDocModalOpen(true)}
                        className="inline-flex items-center gap-1.5 h-9 px-3 rounded-lg bg-white border border-slate-300 hover:border-emerald-600 hover:text-emerald-800 text-slate-700 text-xs font-semibold shadow-xs transition-colors cursor-pointer"
                      >
                        <span className="material-symbols-outlined text-[16px]">library_books</span>
                        <span>Sélectionner un document existant</span>
                      </button>
                    </div>
                  </div>

                  {/* Zone de téléversement Drag & Drop unifiée avec UploadDocumentModal */}
                  <div
                    onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
                    onDragLeave={() => setDragOver(false)}
                    onDrop={(e) => {
                      e.preventDefault();
                      setDragOver(false);
                      if (e.dataTransfer.files && e.dataTransfer.files[0]) {
                        setDroppedFileForUpload(e.dataTransfer.files[0]);
                        setIsUploadDocModalOpen(true);
                      }
                    }}
                    onClick={() => {
                      setDroppedFileForUpload(null);
                      setIsUploadDocModalOpen(true);
                    }}
                    className={`border-2 border-dashed rounded-xl p-4 text-center transition-all bg-canvas-slate/50 cursor-pointer ${
                      dragOver ? 'border-primary bg-sage-soft/30' : 'border-slate-300 hover:border-primary/60'
                    }`}
                  >
                    <div className="flex flex-col items-center justify-center gap-1.5 py-1 select-none">
                      <span className="material-symbols-outlined text-[26px] text-primary">cloud_upload</span>
                      <p className="text-xs font-bold text-on-surface">
                        Glissez-déposez vos fichiers ici ou <span className="text-primary underline">parcourez</span>
                      </p>
                      <p className="text-[11px] text-outline">
                        Supports acceptés : PDF, PNG, JPG, WEBP (indexation administrative officielle)
                      </p>
                    </div>
                  </div>

                  {/* Liste des documents attachés, liens web et clés-valeurs fusionnés (Annotations 14 & 5) */}
                  {(editDocuments.length > 0 || editExternalLinks.length > 0 || editKeyValues.length > 0) && (
                    <div className="flex flex-col gap-2 pt-1">
                      {editDocuments.map((docItem, idx) => {
                        const norm = normalizeDocItem(docItem, idx);
                        return (
                          <div
                            key={norm.id || idx}
                            className="p-3 bg-canvas-slate rounded-xl flex items-center justify-between gap-3 shadow-xs border border-slate-200"
                          >
                            <div className="flex items-center gap-3 min-w-0">
                              <div className={`w-10 h-10 rounded-xl flex items-center justify-center shrink-0 overflow-hidden ${
                                norm.type === 'Image' ? 'bg-emerald-50 text-emerald-700 border border-emerald-200' : (norm.type === 'Text' ? 'bg-sky-50 text-sky-700 border border-sky-200' : 'bg-error-container/40 text-error')
                              }`}>
                                {norm.type === 'Image' && (norm.url || norm.file_url) ? (
                                  <img
                                    src={norm.url || norm.file_url}
                                    alt={norm.name}
                                    className="w-full h-full object-cover rounded-xl"
                                    onError={(e) => {
                                      e.currentTarget.style.display = 'none';
                                      if (e.currentTarget.nextElementSibling) {
                                        e.currentTarget.nextElementSibling.classList.remove('hidden');
                                      }
                                    }}
                                  />
                                ) : null}
                                <span className={`material-symbols-outlined text-[20px] ${norm.type === 'Image' && (norm.url || norm.file_url) ? 'hidden' : ''}`}>
                                  {norm.type === 'Image' ? 'image' : (norm.type === 'Text' ? 'description' : 'picture_as_pdf')}
                                </span>
                              </div>
                              <div className="min-w-0">
                                <p className="font-label-md text-xs font-semibold text-on-surface break-words" title={norm.name}>
                                  {norm.name}
                                </p>
                                <p className="font-body-md text-[11px] text-outline">
                                  {norm.type || 'Document'} {norm.size ? `• ${norm.size}` : ''}
                                </p>
                              </div>
                            </div>
                            <div className="flex items-center gap-1.5 shrink-0">
                              <button
                                type="button"
                                onClick={() => handleViewDocument(norm)}
                                className="h-8 px-2.5 rounded-lg bg-surface-container-lowest border border-primary text-primary text-xs font-semibold hover:bg-sage-soft transition-colors flex items-center gap-1 cursor-pointer"
                                title="Consulter sans télécharger"
                              >
                                <span className="material-symbols-outlined text-[15px]">visibility</span>
                                <span className="hidden sm:inline">Consulter</span>
                              </button>
                              <button
                                type="button"
                                onClick={() => handleDownloadDoc(norm)}
                                className="h-8 px-2.5 rounded-lg bg-primary text-white text-xs font-semibold hover:bg-forest-deep transition-colors flex items-center gap-1 cursor-pointer shadow-xs"
                                title="Télécharger une copie"
                              >
                                <span className="material-symbols-outlined text-[15px]">download</span>
                                <span className="hidden sm:inline">Télécharger</span>
                              </button>
                              <button
                                type="button"
                                onClick={() => handleRemoveDocument(idx)}
                                className="h-8 w-8 rounded-lg bg-rose-50 border border-rose-300 text-rose-700 hover:bg-rose-100 transition-colors flex items-center justify-center cursor-pointer shadow-xs"
                                title="Détacher / Supprimer ce document"
                              >
                                <span className="material-symbols-outlined text-[16px]">delete</span>
                              </button>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {/* Liens web & ressources externes mutualisés */}
                  <ExternalLinksEditor
                    links={editExternalLinks}
                    onChange={setEditExternalLinks}
                    isEditing={true}
                  />

                  {/* Informations clés & Coordonnées mutualisées */}
                  <KeyValuesEditor
                    items={editKeyValues}
                    onChange={setEditKeyValues}
                    isEditing={true}
                  />
                </section>

                {/* Footer formulaire fixé / sticky en bas (aligné sur padding p-4 sm:p-6, zéro débordement mobile) */}
                <footer className="sticky bottom-0 z-20 pt-3.5 pb-3.5 px-4 sm:px-6 -mx-4 sm:-mx-6 -mb-4 sm:-mb-6 border-t border-slate-200 flex flex-wrap items-center justify-between gap-2.5 bg-surface-container-lowest/95 backdrop-blur-xs shadow-sm">
                  <p className="text-xs text-on-surface-variant font-medium">
                    {isNewTask ? "Veuillez vérifier l'ensemble des informations saisies avant de soumettre la tâche." : "Enregistrez pour valider les modifications apportées à la tâche."}
                  </p>
                  <div className="flex items-center gap-2.5 ml-auto">
                    <button
                      type="button"
                      onClick={() => (isNewTask ? handleSafeClose() : setMode('view'))}
                      className="px-4 py-2.5 rounded-xl bg-white border border-slate-300 text-slate-700 text-xs sm:text-sm font-semibold hover:bg-slate-100 transition-colors cursor-pointer shadow-xs"
                    >
                      Annuler
                    </button>
                    <button
                      type="button"
                      disabled={savingEdit}
                      onClick={handleSaveEdit}
                      className="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs sm:text-sm font-bold transition-all shadow-md flex items-center gap-2 cursor-pointer disabled:opacity-50"
                    >
                      <span className="material-symbols-outlined text-[18px]">
                        {isNewTask ? (isVoteInitiative ? 'how_to_vote' : 'add_circle') : 'check_circle'}
                      </span>
                      <span>
                        {isNewTask ? (isVoteInitiative ? "Soumettre l'initiative au vote" : "Créer la tâche") : "Enregistrer"}
                      </span>
                    </button>
                  </div>
                </footer>

              </div>
            )}

          </section>

          {/* ========================================================= */}
          {/* COLONNE DROITE (5 cols) : FIL DE DISCUSSION UNIFIÉ (CHAT)  */}
          {/* Toujours présent, même lors de la rédaction d'initiative  */}
          {/* ========================================================= */}
          <section className="w-full lg:col-span-5 bg-canvas-slate flex flex-col shrink-0 lg:shrink lg:h-full min-h-0">
            {/* Header accordéon sur mobile uniquement */}
            <button
              type="button"
              onClick={() => setIsMobileChatOpen((prev) => !prev)}
              className="lg:hidden w-full px-4 py-3 bg-surface-container-high flex items-center justify-between border-t border-b border-border-subtle text-xs font-bold text-on-surface cursor-pointer select-none"
            >
              <div className="flex items-center gap-2">
                <span className="material-symbols-outlined text-[18px] text-primary">forum</span>
                <span>Fil de discussion familial</span>
                {comments && comments.length > 0 && (
                  <span className="px-2 py-0.5 rounded-full text-[10px] bg-primary/10 text-primary font-bold">
                    {comments.length}
                  </span>
                )}
              </div>
              <span className="material-symbols-outlined text-[18px]">
                {isMobileChatOpen ? 'expand_less' : 'expand_more'}
              </span>
            </button>

            {/* Conteneur chat : replié par défaut sur mobile, toujours ouvert sur desktop */}
            <div className={`${isMobileChatOpen ? 'flex h-[420px]' : 'hidden'} lg:flex lg:h-full flex-col min-h-0`}>
              <FamilyChat
                messages={comments}
                onSendMessage={handleSendCommentText}
                onAddReaction={handleEmojiReact}
                currentUser={currentUser}
                title="Fil de discussion familial"
                placeholder="Votre message à la famille..."
                onRetryMessage={handleRetryComment}
                onAttachClick={() => {
                  setDroppedFileForUpload(null);
                  setIsUploadDocModalOpen(true);
                }}
                className="h-full"
              />
            </div>
          </section>

        </div>

      </div>

      {/* ========================================== */}
      {/* 3. CLOSING PROTOCOL MODAL (SYNTHÈSE REQUIS) */}
      {/* ========================================== */}
      {isClosingModalOpen && (
        <div
          aria-modal="true"
          role="dialog"
          className="fixed inset-0 z-60 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4"
        >
          <div className="bg-white rounded-3xl p-6 sm:p-7 max-w-lg w-full shadow-2xl border border-slate-200 space-y-4 animate-in zoom-in-95 duration-150">
            <div className="flex items-center gap-3 border-b border-slate-100 pb-3">
              <div className="w-10 h-10 rounded-xl bg-sage-soft text-primary flex items-center justify-center">
                <span className="material-symbols-outlined text-[24px]">task_alt</span>
              </div>
              <div>
                <h3 className="font-headline-sm text-base sm:text-lg font-bold text-forest-deep">
                  Protocole de clôture de tâche
                </h3>
                <p className="text-xs text-on-surface-variant">
                  Commentaire de synthèse obligatoire pour archivage
                </p>
              </div>
            </div>

            <div className="space-y-2">
              <label className="text-xs font-semibold text-on-surface block">
                Synthèse des travaux réalisés :
              </label>
              <textarea
                rows={4}
                value={closeNotes}
                onChange={(e) => setCloseNotes(e.target.value)}
                placeholder="Précisez le résultat final, la date d'achèvement et les éventuelles réserves..."
                className="w-full bg-canvas-slate rounded-xl p-3 text-xs sm:text-sm border border-slate-300 focus:outline-none focus:ring-2 focus:ring-primary"
              />
            </div>

            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                type="button"
                onClick={() => setIsClosingModalOpen(false)}
                className="px-4 py-2 rounded-xl bg-white border border-slate-300 text-slate-700 text-xs font-semibold hover:bg-slate-100 cursor-pointer"
              >
                Annuler
              </button>
              <button
                type="button"
                disabled={closingSubmitting || !closeNotes.trim() || !isCoordinator}
                onClick={handleConfirmCloseTask}
                className="px-5 py-2 rounded-xl bg-white border-2 border-emerald-600 text-emerald-800 hover:bg-emerald-50 text-xs font-bold transition-all shadow-xs flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
              >
                <span className="material-symbols-outlined text-[16px]">archive</span>
                Confirmer la clôture
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Visionneuse universelle intégrée pour les pièces jointes de la tâche (Annotation 9) */}
      <DocumentViewerModal
        isOpen={isViewerOpen}
        onClose={() => {
          setIsViewerOpen(false);
          setViewerDoc(null);
        }}
        document={viewerDoc}
        onDownload={handleDownloadDoc}
      />

      {/* Modale universelle d'upload administratif pour tâches (Annotation 10 & 11) */}
      <UploadDocumentModal
        isOpen={isUploadDocModalOpen}
        onClose={() => {
          setIsUploadDocModalOpen(false);
          setDroppedFileForUpload(null);
        }}
        targetTaskId={task?.id}
        defaultCategory="Travaux & Chantiers"
        currentUser={currentUser}
        initialFile={droppedFileForUpload}
        onUploadSuccess={handleUniversalUploadSuccess}
      />

      {/* Modale de sélection de documents déjà existants dans la SCI (Annotation 6) */}
      <SelectExistingDocumentModal
        isOpen={isSelectExistingDocModalOpen}
        onClose={() => setIsSelectExistingDocModalOpen(false)}
        targetTaskId={task?.id}
        alreadyAttachedDocIds={parseTaskDocuments(task?.documents || task?.completion_docs)}
        onAttachSuccess={handleAttachExistingDocs}
      />

      {/* Modale d'importation Markdown pour Henri Jamet (Annotation 3) */}
      {isMarkdownImportOpen && (
        <div
          className="fixed inset-0 z-50 bg-black/60 backdrop-blur-xs flex items-center justify-center p-4 animate-in fade-in duration-150"
          onClick={() => setIsMarkdownImportOpen(false)}
        >
          <div
            className="bg-white dark:bg-slate-900 rounded-2xl max-w-2xl w-full p-5 sm:p-6 shadow-2xl border border-slate-200 dark:border-slate-800 flex flex-col gap-4 max-h-[90vh] overflow-y-auto"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 pb-3">
              <div className="flex items-center gap-2">
                <span className="material-symbols-outlined text-emerald-700 text-[24px]">description</span>
                <h3 className="text-base font-bold text-on-surface">
                  Importer une tâche depuis Markdown
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setIsMarkdownImportOpen(false)}
                className="w-8 h-8 rounded-full hover:bg-slate-100 dark:hover:bg-slate-800 flex items-center justify-center text-slate-500 cursor-pointer"
                title="Fermer"
              >
                <span className="material-symbols-outlined text-[20px]">close</span>
              </button>
            </div>

            <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
              Glissez-déposez un fichier d'artefact <code className="bg-slate-100 dark:bg-slate-800 px-1 py-0.5 rounded text-[11px] font-mono">.md</code> (produit par <strong>sci-task-creator</strong>) ou collez son contenu ci-dessous. Le titre, la description, les étapes, les coordonnées clés-valeurs et les documents seront automatiquement extraits et insérés dans le formulaire.
            </p>

            {/* Zone de drag & drop pour fichier .md */}
            <div
              onDragOver={(e) => {
                e.preventDefault();
                e.stopPropagation();
              }}
              onDrop={(e) => {
                e.preventDefault();
                e.stopPropagation();
                if (e.dataTransfer?.files?.[0]) {
                  const file = e.dataTransfer.files[0];
                  const reader = new FileReader();
                  reader.onload = (event) => {
                    setMarkdownImportText(event.target?.result || '');
                    setMarkdownImportError('');
                  };
                  reader.readAsText(file);
                }
              }}
              className="border-2 border-dashed border-emerald-300 dark:border-emerald-700/60 rounded-xl p-4 bg-emerald-50/50 dark:bg-emerald-950/20 text-center flex flex-col items-center justify-center gap-1.5 cursor-pointer hover:bg-emerald-50 transition-colors"
              onClick={() => {
                const input = document.createElement('input');
                input.type = 'file';
                input.accept = '.md,.txt,text/markdown';
                input.onchange = (e) => {
                  if (e.target?.files?.[0]) {
                    const file = e.target.files[0];
                    const reader = new FileReader();
                    reader.onload = (event) => {
                      setMarkdownImportText(event.target?.result || '');
                      setMarkdownImportError('');
                    };
                    reader.readAsText(file);
                  }
                };
                input.click();
              }}
            >
              <span className="material-symbols-outlined text-emerald-700 text-[28px]">upload_file</span>
              <p className="text-xs font-semibold text-emerald-900 dark:text-emerald-200">
                Cliquez pour choisir un fichier <span className="font-mono">.md</span> ou glissez-le ici
              </p>
              <p className="text-[11px] text-slate-500">
                Prend en charge tous les fichiers générés par le skill sci-task-creator
              </p>
            </div>

            {/* Zone de saisie directe Markdown */}
            <div className="flex flex-col gap-1.5">
              <div className="flex items-center justify-between">
                <label className="text-xs font-bold text-on-surface">
                  Ou collez directement le texte Markdown :
                </label>
                {markdownImportText && (
                  <button
                    type="button"
                    onClick={() => setMarkdownImportText('')}
                    className="text-[11px] text-rose-600 hover:underline cursor-pointer"
                  >
                    Effacer le texte
                  </button>
                )}
              </div>
              <textarea
                value={markdownImportText}
                onChange={(e) => {
                  setMarkdownImportText(e.target.value);
                  if (markdownImportError) setMarkdownImportError('');
                }}
                rows={9}
                placeholder="### 1. Titre de la Tâche...&#10;### 2. Description Complète...&#10;### 3. To-Do List...&#10;### 4. Tableau des Informations Importantes..."
                className="w-full p-3 font-mono text-xs bg-slate-50 dark:bg-slate-950 border border-slate-300 dark:border-slate-700 rounded-xl focus:ring-2 focus:ring-emerald-500 focus:outline-none placeholder:text-slate-400"
              />
            </div>

            {markdownImportError && (
              <div className="p-2.5 bg-rose-50 border border-rose-200 text-rose-700 rounded-lg text-xs font-medium flex items-center gap-1.5">
                <span className="material-symbols-outlined text-[16px]">error</span>
                <span>{markdownImportError}</span>
              </div>
            )}

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100 dark:border-slate-800">
              <button
                type="button"
                onClick={() => setIsMarkdownImportOpen(false)}
                className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800 cursor-pointer"
              >
                Annuler
              </button>
              <button
                type="button"
                onClick={handleApplyMarkdownImport}
                disabled={!markdownImportText.trim()}
                className="px-4 py-2 rounded-xl text-xs font-bold bg-emerald-700 hover:bg-emerald-800 text-white flex items-center gap-1.5 transition-all shadow-xs cursor-pointer active:scale-95 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <span className="material-symbols-outlined text-[16px]">check</span>
                <span>Appliquer l'import</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modale de Co-Validation (Seul(e) ou Avec aide + Partage uniforme décimal des points) */}
      {coValOpen && (
        <div
          className="fixed inset-0 z-[10120] bg-slate-950/60 backdrop-blur-xs flex items-end sm:items-center justify-center p-0 sm:p-4"
          onClick={() => !coValSubmitting && setCoValOpen(false)}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="coval-modal-title"
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-md max-h-[90dvh] overflow-y-auto bg-white dark:bg-slate-900 rounded-t-3xl sm:rounded-2xl border border-slate-200 dark:border-slate-700 shadow-2xl p-5 space-y-4"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3 id="coval-modal-title" className="text-base font-bold text-slate-900 dark:text-white">
                  Valider « {task?.title} »
                </h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  Avez-vous travaillé seul(e) dessus ou d'autres personnes vous ont-elles aidé(e) ?
                </p>
              </div>
              <button
                type="button"
                onClick={() => !coValSubmitting && setCoValOpen(false)}
                className="w-8 h-8 rounded-full bg-slate-100 hover:bg-slate-200 text-slate-600 flex items-center justify-center shrink-0 cursor-pointer"
              >
                <span className="material-symbols-outlined text-[18px]">close</span>
              </button>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => setCoValMode('solo')}
                className={`p-3 rounded-xl border text-left transition-all cursor-pointer ${
                  coValMode === 'solo'
                    ? 'bg-emerald-50 border-emerald-500 text-emerald-950 ring-1 ring-emerald-500'
                    : 'bg-white border-slate-200 text-slate-700 hover:bg-slate-50'
                }`}
              >
                <div className="text-xs font-bold">Seul(e)</div>
                <div className="text-[11px] text-slate-500 mt-0.5">
                  +{formatPointsFr(pointsMeta.effectivePoints)} pt{pointsMeta.effectivePoints > 1 ? 's' : ''} pour vous
                </div>
              </button>
              <button
                type="button"
                onClick={() => setCoValMode('shared')}
                className={`p-3 rounded-xl border text-left transition-all cursor-pointer ${
                  coValMode === 'shared'
                    ? 'bg-emerald-50 border-emerald-500 text-emerald-950 ring-1 ring-emerald-500'
                    : 'bg-white border-slate-200 text-slate-700 hover:bg-slate-50'
                }`}
              >
                <div className="text-xs font-bold">Avec de l'aide</div>
                <div className="text-[11px] text-slate-500 mt-0.5">Partage uniforme décimal</div>
              </button>
            </div>

            {coValMode === 'shared' && (
              <div className="space-y-2.5">
                <div className="text-xs font-semibold text-slate-700 dark:text-slate-300">
                  Sélectionnez tous les participants ayant contribué :
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {COVAL_ALL_MEMBERS.map((memberName) => {
                    const selected = coValContributors.includes(memberName);
                    const hadClaimed = Array.isArray(task?.assigned_members) && task.assigned_members.some(
                      (a) => (resolveMemberDisplayName(a) || a) === memberName
                    );
                    return (
                      <button
                        key={memberName}
                        type="button"
                        onClick={() => {
                          setCoValContributors((prev) => {
                            if (prev.includes(memberName)) {
                              const next = prev.filter((x) => x !== memberName);
                              return next.length > 0 ? next : prev;
                            }
                            return [...prev, memberName];
                          });
                        }}
                        className={`inline-flex items-center gap-1 px-3 py-1.5 rounded-full text-xs font-semibold border transition-colors cursor-pointer ${
                          selected
                            ? 'bg-emerald-700 text-white border-emerald-700'
                            : 'bg-white text-slate-700 border-slate-200 hover:border-emerald-300'
                        }`}
                      >
                        <span>{memberName.split(' ')[0]}</span>
                        {hadClaimed && (
                          <span className={`text-[10px] ${selected ? 'text-emerald-200' : 'text-slate-400'}`}>
                            (inscrit)
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>

                {(() => {
                  const n = Math.max(1, coValContributors.length);
                  const each = Math.round((pointsMeta.effectivePoints / n) * 100) / 100;
                  return (
                    <div className="p-3 rounded-xl bg-amber-50/80 border border-amber-200 text-xs text-amber-950 flex items-center justify-between gap-2">
                      <span className="font-medium">
                        {formatPointsFr(pointsMeta.effectivePoints)} pts ÷ {n} participant{n > 1 ? 's' : ''}
                      </span>
                      <span className="font-mono font-bold text-amber-900">
                        {formatPointsFr(each)} pt{each > 1 ? 's' : ''} chacun
                      </span>
                    </div>
                  );
                })()}
              </div>
            )}

            <div className="space-y-1">
              <label className="text-xs font-semibold text-slate-700 dark:text-slate-300 block">
                Note de réalisation (optionnelle)
              </label>
              <textarea
                rows={2}
                value={coValNotes}
                onChange={(e) => setCoValNotes(e.target.value)}
                placeholder="Ex. : Facture ajoutée, réparation testée et validée..."
                className="w-full p-2.5 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs focus:outline-none focus:ring-2 focus:ring-emerald-500"
              />
            </div>

            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                disabled={coValSubmitting}
                onClick={() => setCoValOpen(false)}
                className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100 cursor-pointer"
              >
                Annuler
              </button>
              <button
                type="button"
                disabled={coValSubmitting}
                onClick={handleConfirmCoValidation}
                className="px-4 py-2 rounded-xl text-xs font-bold bg-emerald-700 hover:bg-emerald-800 text-white inline-flex items-center gap-1.5 shadow-xs cursor-pointer disabled:opacity-50"
              >
                <span className="material-symbols-outlined text-[16px]">check_circle</span>
                <span>{coValSubmitting ? 'Envoi...' : 'Confirmer la validation'}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modale de confirmation Quitter sans enregistrer */}
      <DiscardChangesModal
        isOpen={showDiscardModal}
        onCancel={() => setShowDiscardModal(false)}
        onConfirm={handleConfirmDiscard}
      />

    </div>
  );

  return typeof document !== 'undefined' ? createPortal(modalContent, document.body) : modalContent;
}
