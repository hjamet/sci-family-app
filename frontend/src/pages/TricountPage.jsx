import React, { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { createPortal } from 'react-dom';
import { useNavigate, useSearchParams } from 'react-router-dom';
import PageHeroBanner, { HeroActionButton } from '../components/common/PageHeroBanner';
import TricountGroupWorkspace from '../components/tricount/TricountGroupWorkspace';
import {
  TricountGuidedOnboarding,
  TricountFullscreenSummary,
} from '../components/tricount/TricountGuidedExperience';
import { saveTricountProfile } from '../utils/tricountProfileCookie';
import {
  fetchTricount,
  createTricountGroup,
  deleteTricountGroup,
  addTricountParticipant,
  removeTricountParticipant,
  createTricountExpense,
  createTricountSettlement,
  confirmTricountSettlement,
  disputeTricountSettlement,
  deleteTricountExpense,
  updateMyIban,
  updateTricountMemberProfile,
  validateTricountMember,
} from '../api';

function formatEuro(value) {
  const num = Number(value || 0);
  return (
    new Intl.NumberFormat('fr-FR', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(num) + ' €'
  );
}

function formatShortDate(isoDate) {
  if (!isoDate) return '';
  const str = String(isoDate).slice(0, 10);
  const parts = str.split('-').map(Number);
  if (parts.length !== 3 || parts.some(Number.isNaN)) return str;
  const dt = new Date(parts[0], parts[1] - 1, parts[2]);
  return dt.toLocaleDateString('fr-FR', { day: 'numeric', month: 'short' });
}

function todayIsoDate() {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

export default function TricountPage({ currentUser }) {
  const navigate = useNavigate();
  const detailsRef = useRef(null);
  const [searchParams, setSearchParams] = useSearchParams();
  const initialGroupParam = searchParams.get('group') ? Number(searchParams.get('group')) : null;

  const [data, setData] = useState(null);
  const [selectedGroupId, setSelectedGroupId] = useState(initialGroupParam);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [successBanner, setSuccessBanner] = useState(null);

  // Mon IBAN & Nom et prénom du titulaire
  const [isEditingIban, setIsEditingIban] = useState(false);
  const [ibanHolderInput, setIbanHolderInput] = useState('');
  const [ibanInput, setIbanInput] = useState('');
  const [ibanSaving, setIbanSaving] = useState(false);
  const [ibanError, setIbanError] = useState(null);

  // Copie (IBAN ou lien d'invitation unique)
  const [copiedKey, setCopiedKey] = useState(null);

  // Remboursements & suppressions
  const [settlingKey, setSettlingKey] = useState(null);
  const [confirmingId, setConfirmingId] = useState(null);
  const [disputingId, setDisputingId] = useState(null);
  const [undoingId, setUndoingId] = useState(null);
  const [deletingId, setDeletingId] = useState(null);
  const [confirmDeleteGroup, setConfirmDeleteGroup] = useState(false);
  const [deletingGroup, setDeletingGroup] = useState(false);

  // Ajout / retrait rapide d'un participant (associé SCI ou invité extérieur) avec rééquilibrage
  const [isAddParticipantOpen, setIsAddParticipantOpen] = useState(false);
  const [newGuestName, setNewGuestName] = useState('');
  const [includeInSharedOnAdd, setIncludeInSharedOnAdd] = useState(true);
  const [addingParticipant, setAddingParticipant] = useState(false);
  const [confirmRemoveParticipant, setConfirmRemoveParticipant] = useState(null);
  const [removingParticipantId, setRemovingParticipantId] = useState(null);

  // Tiroir : Nouveau pot commun
  const [isCreateGroupOpen, setIsCreateGroupOpen] = useState(false);
  const [groupStayId, setGroupStayId] = useState('');
  const [groupTitle, setGroupTitle] = useState('');
  const [groupMemberIds, setGroupMemberIds] = useState([]);
  const [groupExtGuests, setGroupExtGuests] = useState([]); // [{ name }]
  const [groupExtInput, setGroupExtInput] = useState('');
  const [groupInitAmount, setGroupInitAmount] = useState('');
  const [groupInitTitle, setGroupInitTitle] = useState('');
  const [groupSaving, setGroupSaving] = useState(false);
  const [groupError, setGroupError] = useState(null);

  // Tiroir Nouvelle dépense
  const [isExpenseDrawerOpen, setIsExpenseDrawerOpen] = useState(false);
  const [formTitle, setFormTitle] = useState('');
  const [formAmount, setFormAmount] = useState('');
  const [formDate, setFormDate] = useState(todayIsoDate);
  const [formPaidByPartId, setFormPaidByPartId] = useState(null);
  const [formParticipantIds, setFormParticipantIds] = useState([]);
  const [formSaving, setFormSaving] = useState(false);
  const [formError, setFormError] = useState(null);

  const loadData = useCallback(
    async (targetGroupId = selectedGroupId) => {
      try {
        setLoadError(null);
        const res = await fetchTricount(targetGroupId);
        setData(res);
        if (res?.active_group_id && res.active_group_id !== targetGroupId) {
          setSelectedGroupId(res.active_group_id);
        }
        if (!isEditingIban) {
          setIbanInput(res?.active_member?.iban || '');
          setIbanHolderInput(
            res?.active_member?.iban_holder_name || res?.active_member?.name || ''
          );
        }
      } catch (err) {
        setLoadError(err.message || 'Impossible de charger le Tricount.');
      } finally {
        setLoading(false);
      }
    },
    [selectedGroupId, isEditingIban]
  );

  useEffect(() => {
    loadData(selectedGroupId);
  }, [loadData, selectedGroupId]);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape') {
        setIsExpenseDrawerOpen(false);
        setIsCreateGroupOpen(false);
      }
    };
    if (isExpenseDrawerOpen || isCreateGroupOpen) {
      window.addEventListener('keydown', onKey);
      return () => window.removeEventListener('keydown', onKey);
    }
    return undefined;
  }, [isExpenseDrawerOpen, isCreateGroupOpen]);

  const members = useMemo(() => (Array.isArray(data?.members) ? data.members : []), [data]);
  const groups = useMemo(() => (Array.isArray(data?.groups) ? data.groups : []), [data]);
  const availableReservations = useMemo(
    () => (Array.isArray(data?.available_reservations) ? data.available_reservations : []),
    [data]
  );
  // 3 derniers séjours réels (passés ou en cours en priorité, triés du plus récent au plus ancien)
  const recentStays = useMemo(() => {
    const today = todayIsoDate();
    const pastOrCurrent = availableReservations
      .filter((r) => String(r.start_date || '').slice(0, 10) <= today)
      .sort((a, b) => {
        const endCmp = String(b.end_date || b.start_date || '').localeCompare(String(a.end_date || a.start_date || ''));
        if (endCmp !== 0) return endCmp;
        const startCmp = String(b.start_date || '').localeCompare(String(a.start_date || ''));
        if (startCmp !== 0) return startCmp;
        return Number(b.id || 0) - Number(a.id || 0);
      });
    if (pastOrCurrent.length >= 3) return pastOrCurrent.slice(0, 3);
    const upcoming = availableReservations
      .filter((r) => String(r.start_date || '').slice(0, 10) > today)
      .sort((a, b) => String(a.start_date || '').localeCompare(String(b.start_date || '')));
    return [...pastOrCurrent, ...upcoming].slice(0, 3);
  }, [availableReservations]);
  const activeMember = data?.active_member || null;
  const activeMemberId = activeMember?.id ?? currentUser?.id ?? null;

  const activeGroup = useMemo(() => {
    if (!groups.length) return null;
    if (selectedGroupId) {
      const found = groups.find((g) => Number(g.id) === Number(selectedGroupId));
      if (found) return found;
    }
    return data?.active_group || groups[0];
  }, [groups, selectedGroupId, data]);

  const participants = useMemo(
    () => (Array.isArray(activeGroup?.participants) ? activeGroup.participants : []),
    [activeGroup]
  );
  const externalGuests = useMemo(
    () => participants.filter((p) => p.is_external),
    [participants]
  );
  const missingAssociates = useMemo(() => {
    const presentMids = new Set(
      participants.filter((p) => !p.is_external && p.member_id != null).map((p) => Number(p.member_id))
    );
    return members.filter((m) => !presentMids.has(Number(m.id)));
  }, [members, participants]);
  const sharedInviteUrl = useMemo(() => {
    if (!activeGroup) return null;
    if (activeGroup.invite_url) return activeGroup.invite_url;
    if (activeGroup.invite_token && typeof window !== 'undefined') {
      return `${window.location.origin}/tricount/invite/${activeGroup.invite_token}`;
    }
    return null;
  }, [activeGroup]);
  const myParticipant = useMemo(
    () =>
      participants.find(
        (p) => !p.is_external && activeMemberId != null && Number(p.member_id) === Number(activeMemberId)
      ) || null,
    [participants, activeMemberId]
  );

  const handleSelectGroup = (gid) => {
    setSelectedGroupId(gid);
    setConfirmDeleteGroup(false);
    setIsAddParticipantOpen(false);
    setConfirmRemoveParticipant(null);
    const next = new URLSearchParams(searchParams);
    next.set('group', String(gid));
    setSearchParams(next, { replace: true });
  };

  // --- Copie presse-papiers ---
  const handleCopyText = async (text, key) => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      setTimeout(() => {
        setCopiedKey((prev) => (prev === key ? null : prev));
      }, 2200);
    } catch {
      setActionError('Impossible de copier dans le presse-papiers.');
    }
  };

  // --- Mon IBAN & Nom et prénom ---
  const handleSaveIban = async (e) => {
    e.preventDefault();
    setIbanError(null);
    try {
      setIbanSaving(true);
      const cleanHolder = ibanHolderInput.trim();
      const cleanIban = ibanInput.trim();
      const updated = await updateMyIban(cleanIban, activeGroup?.id || null, cleanHolder);
      const nextState = updated?.state || updated;
      setData(nextState);
      setIbanInput(nextState?.active_member?.iban || '');
      setIbanHolderInput(
        nextState?.active_member?.iban_holder_name || nextState?.active_member?.name || ''
      );
      if (activeMemberId) {
        saveTricountProfile({
          memberId: activeMemberId,
          email: nextState?.active_member?.email || activeMember?.email || '',
          holderName: cleanHolder,
          iban: cleanIban,
        });
      }
      setIsEditingIban(false);
    } catch (err) {
      setIbanError(err.message || 'IBAN invalide.');
    } finally {
      setIbanSaving(false);
    }
  };

  const handleScrollToDetails = () => {
    detailsRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const handleSaveMemberProfile = async (payload) => {
    if (!activeGroup) return null;
    const res = await updateTricountMemberProfile(activeGroup.id, payload);
    if (res?.state) setData(res.state);
    return res;
  };

  const handleValidateMember = async (payload = {}) => {
    if (!activeGroup) return null;
    const res = await validateTricountMember(activeGroup.id, payload);
    if (res?.state) {
      setData(res.state);
      if (res.state?.active_member) {
        setIbanInput(res.state.active_member.iban || '');
        setIbanHolderInput(
          res.state.active_member.iban_holder_name || res.state.active_member.name || ''
        );
      }
    }
    if (res?.validation?.all_validated && res?.validation?.email_sent) {
      setSuccessBanner(
        'Tous les participants ont validé leurs dépenses : l’e-mail récapitulatif général a été envoyé.'
      );
    }
    return res;
  };

  // --- Création d'un nouveau pot commun (création directe au clic sur « Créer ») ---
  const openCreateGroupDrawer = () => {
    setGroupStayId('');
    setGroupTitle('');
    setGroupMemberIds(activeMemberId ? [Number(activeMemberId)] : members.map((m) => m.id));
    setGroupExtGuests([]);
    setGroupExtInput('');
    setGroupInitAmount('');
    setGroupInitTitle('');
    setGroupError(null);
    setIsCreateGroupOpen(true);
  };

  const handlePickStayForGroup = (resIdStr) => {
    const strVal = resIdStr ? String(resIdStr) : '';
    setGroupError(null);
    // Cliquer à nouveau sur la suggestion sélectionnée revient à une saisie libre
    if (!strVal || strVal === String(groupStayId)) {
      setGroupStayId('');
      return;
    }
    setGroupStayId(strVal);
    const found = availableReservations.find((r) => String(r.id) === strVal);
    if (!found) return;
    const prettyRange =
      found.start_date && found.end_date && found.start_date !== found.end_date
        ? `${formatShortDate(found.start_date)} – ${formatShortDate(found.end_date)}`
        : formatShortDate(found.start_date);
    setGroupTitle(
      prettyRange
        ? `${found.property_name || 'Séjour'} (${prettyRange})`
        : found.suggested_title || found.label || ''
    );
    const mIds = Array.isArray(found.member_ids) && found.member_ids.length > 0
      ? found.member_ids.map(Number)
      : activeMemberId
        ? [Number(activeMemberId)]
        : [];
    setGroupMemberIds(mIds);
    const autoExt = Array.isArray(found.external_guests)
      ? found.external_guests.map((name) => ({ name }))
      : [];
    setGroupExtGuests(autoExt);
  };

  const toggleGroupMember = (mid) => {
    setGroupMemberIds((prev) =>
      prev.includes(mid) ? prev.filter((x) => x !== mid) : [...prev, mid]
    );
  };

  const handleAddDraftExtGuest = () => {
    const clean = groupExtInput.trim();
    if (!clean) return;
    if (groupExtGuests.some((g) => g.name.toLowerCase() === clean.toLowerCase())) {
      setGroupExtInput('');
      return;
    }
    setGroupExtGuests((prev) => [...prev, { name: clean }]);
    setGroupExtInput('');
  };

  const selectedGroupMemberObjs = useMemo(
    () => members.filter((m) => groupMemberIds.includes(m.id)),
    [members, groupMemberIds]
  );

  const membersToBeEmailed = useMemo(
    () =>
      selectedGroupMemberObjs.filter(
        (m) => Number(m.id) !== Number(activeMemberId) && Boolean(m.email)
      ),
    [selectedGroupMemberObjs, activeMemberId]
  );

  const parsedInitAmount = Number(String(groupInitAmount).replace(',', '.'));
  const hasValidInitAmount =
    groupInitAmount.trim() !== '' && Number.isFinite(parsedInitAmount) && parsedInitAmount > 0;
  const effectiveDraftMemberIds = useMemo(() => {
    if (
      hasValidInitAmount &&
      activeMemberId != null &&
      !groupMemberIds.includes(Number(activeMemberId))
    ) {
      return [Number(activeMemberId), ...groupMemberIds];
    }
    return groupMemberIds;
  }, [hasValidInitAmount, activeMemberId, groupMemberIds]);
  const draftParticipantsCount = effectiveDraftMemberIds.length + groupExtGuests.length;
  const initSharePerPerson =
    hasValidInitAmount && draftParticipantsCount > 0
      ? parsedInitAmount / draftParticipantsCount
      : null;

  const handleCreateGroup = async (e) => {
    e.preventDefault();
    setGroupError(null);
    const cleanTitle = groupTitle.trim();
    if (!cleanTitle) {
      setGroupError('Indiquez un nom pour ce pot commun (ex. Séjour de Pâques).');
      return;
    }
    if (groupMemberIds.length === 0 && groupExtGuests.length === 0) {
      setGroupError('Sélectionnez au moins un participant.');
      return;
    }
    let initialExpensePayload = null;
    if (groupInitAmount.trim() !== '') {
      if (!Number.isFinite(parsedInitAmount) || parsedInitAmount <= 0) {
        setGroupError('Indiquez un montant valide supérieur à 0 € pour votre première dépense.');
        return;
      }
      initialExpensePayload = {
        amount: Math.round(parsedInitAmount * 100) / 100,
        title: groupInitTitle.trim() || 'Première dépense',
      };
    }
    try {
      setGroupSaving(true);
      const res = await createTricountGroup({
        title: cleanTitle,
        reservation_id: groupStayId ? Number(groupStayId) : null,
        member_ids: effectiveDraftMemberIds,
        external_guests: groupExtGuests,
        notify_by_email: true,
        ...(initialExpensePayload ? { initial_expense: initialExpensePayload } : {}),
      });
      const nextState = res?.state;
      if (nextState) {
        setData(nextState);
      }
      if (res?.id) {
        handleSelectGroup(res.id);
      }
      setIsCreateGroupOpen(false);
      const emailed = res?.email_info?.sent ? res?.email_info?.recipients || [] : [];
      const initNote = initialExpensePayload
        ? ` avec votre dépense de ${formatEuro(initialExpensePayload.amount)}`
        : '';
      setSuccessBanner(
        emailed.length > 0
          ? `Pot commun « ${cleanTitle} » créé${initNote} — e-mail d'invitation envoyé à ${emailed.join(', ')}.`
          : `Pot commun « ${cleanTitle} » créé${initNote}.`
      );
    } catch (err) {
      setGroupError(err.message || 'Erreur lors de la création du pot commun.');
    } finally {
      setGroupSaving(false);
    }
  };

  const handleDeleteCurrentGroup = async () => {
    if (!activeGroup) return;
    setActionError(null);
    try {
      setDeletingGroup(true);
      const res = await deleteTricountGroup(activeGroup.id);
      setData(res?.state || null);
      setSelectedGroupId(res?.state?.active_group_id || null);
      setConfirmDeleteGroup(false);
    } catch (err) {
      setActionError(err.message || 'Impossible de supprimer ce pot commun.');
    } finally {
      setDeletingGroup(false);
    }
  };

  // --- Ajout / retrait de participants sur un pot commun existant (avec rééquilibrage auto) ---
  const handleAddExternalGuestToActive = async (e) => {
    e.preventDefault();
    if (!activeGroup || !newGuestName.trim()) return;
    setActionError(null);
    try {
      setAddingParticipant(true);
      const res = await addTricountParticipant(activeGroup.id, {
        name: newGuestName.trim(),
        include_in_shared_expenses: includeInSharedOnAdd,
      });
      if (res?.state) setData(res.state);
      setNewGuestName('');
      setIsAddParticipantOpen(false);
      const rebalNote =
        res?.rebalanced_expenses_count > 0
          ? ` (${res.rebalanced_expenses_count} dépense${res.rebalanced_expenses_count > 1 ? 's' : ''} rééquilibrée${res.rebalanced_expenses_count > 1 ? 's' : ''})`
          : '';
      setSuccessBanner(
        `${res.display_name} a été ajouté(e)${rebalNote}. Partagez le lien d'invitation unique ci-dessous pour qu'il/elle sélectionne son prénom.`
      );
    } catch (err) {
      setActionError(err.message || "Impossible d'ajouter cette personne extérieure.");
    } finally {
      setAddingParticipant(false);
    }
  };

  const handleAddAssociateToActive = async (memberObj) => {
    if (!activeGroup || !memberObj?.id) return;
    setActionError(null);
    try {
      setAddingParticipant(true);
      const res = await addTricountParticipant(activeGroup.id, {
        member_id: memberObj.id,
        include_in_shared_expenses: includeInSharedOnAdd,
      });
      if (res?.state) setData(res.state);
      const rebalNote =
        res?.rebalanced_expenses_count > 0
          ? ` et ${res.rebalanced_expenses_count} dépense${res.rebalanced_expenses_count > 1 ? 's' : ''} rééquilibrée${res.rebalanced_expenses_count > 1 ? 's' : ''}`
          : '';
      setSuccessBanner(`${res.display_name} a été ajouté(e) au pot commun${rebalNote}.`);
    } catch (err) {
      setActionError(err.message || "Impossible d'ajouter cet associé.");
    } finally {
      setAddingParticipant(false);
    }
  };

  const handleRemoveParticipantFromActive = async (participantObj) => {
    if (!activeGroup || !participantObj?.id) return;
    setActionError(null);
    try {
      setRemovingParticipantId(participantObj.id);
      const res = await removeTricountParticipant(activeGroup.id, participantObj.id);
      if (res?.state) setData(res.state);
      setConfirmRemoveParticipant(null);
      const rebalN = res?.removed?.rebalanced_expenses_count || 0;
      setSuccessBanner(
        rebalN > 0
          ? `${participantObj.prenom} a été retiré(e) du pot commun — ${rebalN} dépense${rebalN > 1 ? 's' : ''} rééquilibrée${rebalN > 1 ? 's' : ''} automatiquement.`
          : `${participantObj.prenom} a été retiré(e) du pot commun.`
      );
    } catch (err) {
      setActionError(err.message || 'Impossible de retirer ce participant.');
      setConfirmRemoveParticipant(null);
    } finally {
      setRemovingParticipantId(null);
    }
  };

  // --- Dépenses ---
  const openExpenseDrawer = (prefill = {}) => {
    if (!activeGroup) {
      openCreateGroupDrawer();
      return;
    }
    setFormTitle(typeof prefill?.title === 'string' ? prefill.title : '');
    setFormAmount(typeof prefill?.amount === 'string' ? prefill.amount : '');
    setFormDate(todayIsoDate());
    setFormPaidByPartId(myParticipant?.id || participants[0]?.id || null);
    setFormParticipantIds(participants.map((p) => p.id));
    setFormError(null);
    setIsExpenseDrawerOpen(true);
  };

  const handleQuickCreateExpense = async ({ title, amount }) => {
    if (!activeGroup || !myParticipant) {
      throw new Error('Impossible de déterminer votre participation sur ce pot commun.');
    }
    const updated = await createTricountExpense({
      group_id: activeGroup.id,
      title,
      amount,
      paid_by_participant_id: Number(myParticipant.id),
      participant_ids: participants.map((p) => Number(p.id)),
      expense_date: todayIsoDate(),
    });
    setData(updated?.state || updated);
  };

  const toggleExpenseParticipant = (pid) => {
    setFormParticipantIds((prev) =>
      prev.includes(pid) ? prev.filter((id) => id !== pid) : [...prev, pid]
    );
  };

  const handleToggleAllExpenseParticipants = () => {
    if (formParticipantIds.length === participants.length) {
      setFormParticipantIds(formPaidByPartId ? [formPaidByPartId] : []);
    } else {
      setFormParticipantIds(participants.map((p) => p.id));
    }
  };

  const parsedAmount = Number(String(formAmount).replace(',', '.'));
  const sharePerPerson =
    Number.isFinite(parsedAmount) && parsedAmount > 0 && formParticipantIds.length > 0
      ? parsedAmount / formParticipantIds.length
      : null;

  const handleCreateExpense = async (e) => {
    e.preventDefault();
    if (!activeGroup) return;
    setFormError(null);
    const cleanTitle = formTitle.trim();
    if (!cleanTitle) {
      setFormError('Indiquez un intitulé.');
      return;
    }
    if (!Number.isFinite(parsedAmount) || parsedAmount <= 0) {
      setFormError('Indiquez un montant valide.');
      return;
    }
    if (!formPaidByPartId) {
      setFormError('Sélectionnez qui a payé.');
      return;
    }
    if (formParticipantIds.length === 0) {
      setFormError('Sélectionnez au moins un participant.');
      return;
    }

    try {
      setFormSaving(true);
      const updated = await createTricountExpense({
        group_id: activeGroup.id,
        title: cleanTitle,
        amount: Math.round(parsedAmount * 100) / 100,
        paid_by_participant_id: Number(formPaidByPartId),
        participant_ids: formParticipantIds.map(Number),
        expense_date: formDate || todayIsoDate(),
      });
      setData(updated?.state || updated);
      setIsExpenseDrawerOpen(false);
    } catch (err) {
      setFormError(err.message || "Erreur lors de l'enregistrement.");
    } finally {
      setFormSaving(false);
    }
  };

  // --- Flux de double confirmation souple : « C'est fait », Confirmation & Contestation ---
  const handleMarkReimbursed = async (settlement, key) => {
    if (!activeGroup) return;
    setActionError(null);
    setSuccessBanner(null);
    try {
      setSettlingKey(key);
      const updated = await createTricountSettlement({
        group_id: activeGroup.id,
        from_participant_id: settlement.from_participant_id,
        to_participant_id: settlement.to_participant_id,
        amount: settlement.amount,
      });
      setData(updated?.state || updated);
    } catch (err) {
      setActionError(err.message || "Erreur lors de l'enregistrement du remboursement.");
    } finally {
      setSettlingKey(null);
    }
  };

  const handleConfirmSettlement = async (settlement) => {
    if (!settlement?.entry_id) return;
    setActionError(null);
    setSuccessBanner(null);
    try {
      setConfirmingId(settlement.entry_id);
      const updated = await confirmTricountSettlement(settlement.entry_id);
      setData(updated?.state || updated);
      setSuccessBanner('Remboursement confirmé par les deux parties.');
    } catch (err) {
      setActionError(err.message || 'Impossible de confirmer ce remboursement.');
    } finally {
      setConfirmingId(null);
    }
  };

  const handleDisputeSettlement = async (settlement) => {
    if (!settlement?.entry_id) return;
    setActionError(null);
    setSuccessBanner(null);
    try {
      setDisputingId(settlement.entry_id);
      const res = await disputeTricountSettlement(settlement.entry_id);
      setData(res?.state || res);
      setSuccessBanner(
        res?.email_sent
          ? `Le remboursement est réapparu pour ${res.from_prenom} et un e-mail de rappel lui a été envoyé.`
          : `Le remboursement est réapparu pour ${res?.from_prenom || settlement.from_prenom} (aucune adresse e-mail renseignée pour cet invité extérieur : pensez à le prévenir directement).`
      );
    } catch (err) {
      setActionError(err.message || 'Impossible de signaler ce remboursement comme non reçu.');
    } finally {
      setDisputingId(null);
    }
  };

  const handleMarkNotDoneYet = async (entryId) => {
    setActionError(null);
    setSuccessBanner(null);
    try {
      setUndoingId(entryId);
      const updated = await deleteTricountExpense(entryId);
      setData(updated?.state || updated);
    } catch (err) {
      setActionError(err.message || "Impossible d'annuler ce remboursement.");
    } finally {
      setUndoingId(null);
    }
  };

  const handleDeleteEntry = async (entryId) => {
    setActionError(null);
    try {
      setDeletingId(entryId);
      const updated = await deleteTricountExpense(entryId);
      setData(updated?.state || updated);
    } catch (err) {
      setActionError(err.message || 'Erreur lors de la suppression.');
    } finally {
      setDeletingId(null);
    }
  };

  const savedIban = activeMember?.iban || null;
  const savedHolderName = activeMember?.iban_holder_name || activeMember?.name || null;
  const showIbanForm = isEditingIban || !savedIban;
  const needsGuidedOnboarding = Boolean(
    !loading && activeGroup && myParticipant && !myParticipant.is_validated
  );
  const showFullscreenFinalView = Boolean(
    !loading && activeGroup && (!myParticipant || myParticipant.is_validated)
  );

  const discreetGroupSwitcher =
    groups.length > 1 ? (
      <div className="flex flex-wrap items-center gap-1.5">
        {groups.map((g) => {
          const isSelected = activeGroup && Number(g.id) === Number(activeGroup.id);
          return (
            <button
              key={g.id}
              type="button"
              onClick={() => handleSelectGroup(g.id)}
              className={`px-2.5 py-1 rounded-[6px] text-xs font-medium border transition-colors cursor-pointer ${
                isSelected
                  ? 'bg-[#1B4D3E] text-[#FAF8F2] border-[#1B4D3E]'
                  : 'bg-[#FAF8F2] text-[#535B55] border-[#D6CEBE] hover:text-[#153C30]'
              }`}
            >
              {g.title}
            </button>
          );
        })}
      </div>
    ) : null;

  const discreetNewGroupLink = (
    <button
      id="btn-new-tricount-group-discreet"
      type="button"
      onClick={openCreateGroupDrawer}
      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-[6px] text-xs font-medium text-[#535B55] hover:text-[#153C30] hover:bg-[#EFECE2] transition-colors cursor-pointer"
    >
      <span className="material-symbols-outlined text-[15px]">add</span>
      <span>Nouveau pot commun</span>
    </button>
  );

  return (
    <div className="flex flex-col w-full pb-16">
      {loadError && (
        <div className="mb-4 px-4 py-3 rounded-xl border border-[#A8382B]/40 bg-[#F8EAE5] text-sm text-[#6E2C22]">
          {loadError}
        </div>
      )}

      {/* ==================== 1. CHARGEMENT OU AUCUN POT COMMUN ==================== */}
      {loading ? (
        <div className="min-h-[60dvh] flex items-center justify-center text-sm text-[#6B655D]">
          Chargement des pots communs…
        </div>
      ) : groups.length === 0 ? (
        <div className="space-y-6">
          <PageHeroBanner
            tone="tricount"
            eyebrow="Domaine d’Hellenvilliers · Partage de frais"
            eyebrowIcon="account_balance_wallet"
            title="Tricount & Pots communs"
            subtitle="Créez un pot commun pour un séjour ou un événement (courses, repas, activités de groupe), invitez des personnes extérieures par lien unique et équilibrez vos comptes."
            actions={
              <>
                <HeroActionButton
                  id="btn-new-tricount-group"
                  icon="groups"
                  label="Nouveau pot commun"
                  sublabel="Courses & frais de groupe"
                  variant="sage"
                  onClick={openCreateGroupDrawer}
                />
                <HeroActionButton
                  id="btn-redirect-admin-invoice"
                  icon="receipt_long"
                  label="Facture ou dépense SCI"
                  sublabel="Travaux & matériel commun"
                  variant="terracotta"
                  onClick={() => navigate('/admin?action=deposit-invoice')}
                />
              </>
            }
          />
          <section className="rounded-xl bg-[#FAF8F2] border border-[#D6CEBE] p-8 sm:p-10 text-center space-y-4">
            <div className="w-12 h-12 mx-auto rounded-xl bg-[#E5EFE9] border border-[#C5D8CD] text-[#1B4D3E] flex items-center justify-center">
              <span className="material-symbols-outlined text-[26px]">groups</span>
            </div>
            <div className="space-y-1.5 max-w-md mx-auto">
              <h2 className="font-serif text-xl font-semibold text-[#153C30]">
                Aucun pot commun ouvert pour le moment
              </h2>
              <p className="text-sm text-[#535B55] leading-relaxed">
                Lancez un pot commun pour un séjour du calendrier (tous ses participants y sont ajoutés automatiquement) ou pour un événement ponctuel.
              </p>
            </div>
            <div className="flex flex-wrap items-center justify-center gap-3 pt-1">
              <HeroActionButton
                icon="groups"
                label="Créer un pot commun"
                variant="sage"
                onClick={openCreateGroupDrawer}
              />
            </div>
          </section>
        </div>
      ) : needsGuidedOnboarding ? (
        /* ==================== 2. PARCOURS GUIDÉ PREMIÈRE VISITE (ÉCRAN QUASI VIDE, MENU HAUT CONSERVÉ) ==================== */
        <TricountGuidedOnboarding
          group={activeGroup}
          myParticipant={myParticipant}
          isExternal={false}
          memberId={activeMemberId}
          onQuickCreateExpense={handleQuickCreateExpense}
          onOpenAdvancedExpense={openExpenseDrawer}
          onDeleteExpense={handleDeleteEntry}
          onSaveProfile={handleSaveMemberProfile}
          onValidate={handleValidateMember}
          topLeftAccessory={discreetGroupSwitcher}
          topRightAccessory={discreetNewGroupLink}
        />
      ) : (
        /* ==================== 3. VUE FINALE PLEIN ÉCRAN + DÉFILEMENT ANIMÉ VERS LE DÉTAIL COMPLET ==================== */
        <>
          {showFullscreenFinalView && (
            <TricountFullscreenSummary
              group={activeGroup}
              myParticipant={myParticipant}
              onScrollToDetails={handleScrollToDetails}
              onMarkReimbursed={handleMarkReimbursed}
              onConfirmSettlement={handleConfirmSettlement}
              onDisputeSettlement={handleDisputeSettlement}
              onMarkNotDoneYet={handleMarkNotDoneYet}
              onCopyText={handleCopyText}
              copiedKey={copiedKey}
              settlingKey={settlingKey}
              confirmingId={confirmingId}
              disputingId={disputingId}
              undoingId={undoingId}
              topLeftAccessory={discreetGroupSwitcher}
              topRightAccessory={discreetNewGroupLink}
            />
          )}

          {/* ==================== VUE DÉTAILLÉE EN DESSOUS (DÉFILEMENT ANIMÉ) ==================== */}
          <div
            id="tricount-details-section"
            ref={detailsRef}
            className="scroll-mt-6 pt-8 border-t border-[#D6CEBE] space-y-6"
          >
            <PageHeroBanner
              tone="tricount"
              eyebrow="Domaine d’Hellenvilliers · Détails & gestion"
              eyebrowIcon="account_balance_wallet"
              title="Tricount & Pots communs"
              subtitle="Modifiez vos dépenses, mettez à jour votre IBAN, gérez les participants ou consultez les dépenses de tout le groupe."
              actions={
                <>
                  <HeroActionButton
                    id="btn-new-tricount-group"
                    icon="groups"
                    label="Nouveau pot commun"
                    sublabel="Courses & frais de groupe"
                    variant="sage"
                    disabled={loading}
                    onClick={openCreateGroupDrawer}
                  />
                  <HeroActionButton
                    id="btn-redirect-admin-invoice"
                    icon="receipt_long"
                    label="Facture ou dépense SCI"
                    sublabel="Travaux & matériel commun"
                    variant="terracotta"
                    onClick={() => navigate('/admin?action=deposit-invoice')}
                  />
                </>
              }
            />

            {successBanner && (
              <div className="px-4 py-3 rounded-xl border border-[#BBD2C5] bg-[#E5EFE9] text-sm text-[#153C30] flex items-center justify-between gap-3">
                <div className="flex items-center gap-2">
                  <span className="material-symbols-outlined text-[19px] text-[#1B4D3E]">check_circle</span>
                  <span>{successBanner}</span>
                </div>
                <button
                  type="button"
                  onClick={() => setSuccessBanner(null)}
                  className="text-xs font-semibold underline cursor-pointer shrink-0"
                >
                  Fermer
                </button>
              </div>
            )}

            {actionError && (
              <div className="px-4 py-3 rounded-xl border border-[#A8382B]/40 bg-[#F8EAE5] text-sm text-[#6E2C22] flex items-center justify-between gap-3">
                <span>{actionError}</span>
                <button
                  type="button"
                  onClick={() => setActionError(null)}
                  className="text-xs font-semibold underline cursor-pointer shrink-0"
                >
                  Fermer
                </button>
              </div>
            )}

            {/* BARRE MON IBAN & TITULAIRE COMPACTE */}
            {activeMember && (
              <section className="rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] px-4 py-3">
                {!showIbanForm ? (
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 min-w-0">
                      <span className="text-xs font-medium uppercase tracking-wider text-[#6B655D]">
                        Mon IBAN personnel
                      </span>
                      {savedHolderName && (
                        <span className="text-sm font-medium text-[#1E1C1A]">
                          {savedHolderName}
                        </span>
                      )}
                      <span className="font-mono text-sm text-[#1E1C1A] tracking-wide select-all break-all">
                        {savedIban}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setIbanInput(savedIban || '');
                        setIbanHolderInput(savedHolderName || '');
                        setIbanError(null);
                        setIsEditingIban(true);
                      }}
                      className="text-xs font-semibold text-[#1B4D3E] hover:underline cursor-pointer shrink-0"
                    >
                      Modifier
                    </button>
                  </div>
                ) : (
                  <form onSubmit={handleSaveIban} className="space-y-2.5">
                    <div className="grid grid-cols-1 md:grid-cols-12 gap-2.5 items-end">
                      <div className="md:col-span-4">
                        <label
                          htmlFor="tricount-iban-holder-input"
                          className="block text-[11px] font-medium uppercase tracking-wider text-[#6B655D] mb-1"
                        >
                          Nom et prénom
                        </label>
                        <input
                          id="tricount-iban-holder-input"
                          type="text"
                          value={ibanHolderInput}
                          onChange={(e) => {
                            setIbanHolderInput(e.target.value);
                            if (ibanError) setIbanError(null);
                          }}
                          placeholder="Nom et prénom du titulaire"
                          className="w-full px-3 py-1.5 rounded-[6px] border border-[#D6CEBE] bg-white text-sm text-[#1E1C1A] placeholder:text-[#A39C91] focus:outline-none focus:border-[#1B4D3E]"
                        />
                      </div>
                      <div className="md:col-span-5">
                        <label
                          htmlFor="tricount-iban-input"
                          className="block text-[11px] font-medium uppercase tracking-wider text-[#6B655D] mb-1"
                        >
                          IBAN
                        </label>
                        <input
                          id="tricount-iban-input"
                          type="text"
                          value={ibanInput}
                          onChange={(e) => {
                            setIbanInput(e.target.value);
                            if (ibanError) setIbanError(null);
                          }}
                          placeholder="FR76 3000 6000 0112 3456 7890 189"
                          autoComplete="off"
                          className="w-full px-3 py-1.5 rounded-[6px] border border-[#D6CEBE] bg-white font-mono text-sm text-[#1E1C1A] placeholder:text-[#A39C91] focus:outline-none focus:border-[#1B4D3E]"
                        />
                      </div>
                      <div className="md:col-span-3 flex items-center gap-2">
                        <button
                          type="submit"
                          disabled={ibanSaving}
                          className="px-3.5 py-1.5 rounded-[6px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-xs font-medium transition-colors cursor-pointer disabled:opacity-50"
                        >
                          {ibanSaving ? 'Enregistrement…' : 'Enregistrer'}
                        </button>
                        {savedIban && (
                          <button
                            type="button"
                            onClick={() => {
                              setIbanInput(savedIban);
                              setIbanHolderInput(savedHolderName || '');
                              setIbanError(null);
                              setIsEditingIban(false);
                            }}
                            className="px-2.5 py-1.5 rounded-[6px] text-xs text-[#6B655D] hover:text-[#1E1C1A] cursor-pointer"
                          >
                            Annuler
                          </button>
                        )}
                      </div>
                    </div>
                    {ibanError && <p className="text-xs text-[#A8382B]">{ibanError}</p>}
                  </form>
                )}
              </section>
            )}

            {/* Sélecteur des pots communs */}
            <section className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium uppercase tracking-wider text-[#6B655D]">
                  Pots communs ({groups.length})
                </span>
              </div>
              <div className="flex flex-wrap gap-2.5">
                {groups.map((g) => {
                  const isSelected = activeGroup && Number(g.id) === Number(activeGroup.id);
                  const pendingCount =
                    g.pending_transfers_count != null
                      ? Number(g.pending_transfers_count)
                      : Array.isArray(g.settlements)
                        ? g.settlements.length
                        : 0;
                  return (
                    <button
                      key={g.id}
                      type="button"
                      onClick={() => handleSelectGroup(g.id)}
                      className={`rounded-xl px-4 py-2.5 text-left border transition-all cursor-pointer flex items-center gap-3 ${
                        isSelected
                          ? 'bg-[#1B4D3E] text-[#FAF8F2] border-[#1B4D3E] shadow-xs'
                          : 'bg-[#FAF8F2] text-[#1E1C1A] border-[#D6CEBE] hover:border-[#1B4D3E]/50 hover:bg-[#F2EFE7]'
                      }`}
                    >
                      <div className="min-w-0">
                        <div className="text-sm font-semibold leading-tight truncate max-w-[240px]">
                          {g.title}
                        </div>
                        <div
                          className={`text-[11px] mt-0.5 flex items-center gap-2 ${
                            isSelected ? 'text-[#DCECE3]' : 'text-[#6B655D]'
                          }`}
                        >
                          <span className="font-mono tabular-nums">{formatEuro(g.total_expenses)}</span>
                          <span>·</span>
                          <span>
                            {g.is_all_validated
                              ? pendingCount === 0
                                ? 'Équilibré'
                                : `${pendingCount} virement${pendingCount > 1 ? 's' : ''}`
                              : `${g.validated_count || 0}/${g.participants_count || 0} validés`}
                          </span>
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </section>

          {/* En-tête du pot commun actif + Participants & Liens uniques */}
          {activeGroup && (
            <section className="rounded-xl bg-[#FAF8F2] border border-[#D6CEBE] p-5 space-y-4">
              <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-[#E6DFD2] pb-4">
                <div className="space-y-1 min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="font-serif text-xl sm:text-2xl font-semibold text-[#153C30]">
                      {activeGroup.title}
                    </h2>
                    {activeGroup.reservation_label && (
                      <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-[#FBF4E4] border border-[#E5D09D] text-[#6E490D] text-xs font-medium">
                        <span className="material-symbols-outlined text-[14px]">calendar_month</span>
                        {activeGroup.reservation_label}
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-[#6B655D]">
                    Total dépensé :{' '}
                    <span className="font-mono font-semibold text-[#1E1C1A]">
                      {formatEuro(activeGroup.total_expenses)}
                    </span>{' '}
                    · {participants.length} participant{participants.length > 1 ? 's' : ''}
                    {activeGroup.email_notified_at ? ' · Associés notifiés par e-mail' : ''}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={() => {
                      setIsAddParticipantOpen((v) => !v);
                      setConfirmRemoveParticipant(null);
                    }}
                    className="inline-flex items-center gap-1.5 px-3 py-2 rounded-[6px] bg-[#EFECE2] hover:bg-[#E5DFD2] border border-[#D6CEBE] text-[#1E1C1A] text-xs font-medium transition-colors cursor-pointer"
                  >
                    <span className="material-symbols-outlined text-[17px] text-[#35586C]">person_add</span>
                    <span>Ajouter un participant</span>
                  </button>
                  {activeGroup.can_delete && (
                    !confirmDeleteGroup ? (
                      <button
                        type="button"
                        onClick={() => setConfirmDeleteGroup(true)}
                        className="p-2 rounded-[6px] text-[#8C857B] hover:text-[#A8382B] hover:bg-[#F8EAE5] transition-colors cursor-pointer"
                        title="Supprimer ce pot commun"
                      >
                        <span className="material-symbols-outlined text-[18px]">delete</span>
                      </button>
                    ) : (
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          disabled={deletingGroup}
                          onClick={handleDeleteCurrentGroup}
                          className="px-2.5 py-1.5 rounded-[6px] bg-[#A8382B] text-[#FAF8F2] text-xs font-medium cursor-pointer disabled:opacity-50"
                        >
                          {deletingGroup ? 'Suppression…' : 'Confirmer suppression'}
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteGroup(false)}
                          className="text-xs text-[#6B655D] hover:text-[#1E1C1A] cursor-pointer px-1"
                        >
                          Annuler
                        </button>
                      </div>
                    )
                  )}
                </div>
              </div>

              {/* Panneau inline d'ajout de participant (associé SCI ou invité extérieur) avec rééquilibrage */}
              {isAddParticipantOpen && (
                <div className="rounded-[8px] bg-[#EFECE2]/70 border border-[#D6CEBE] p-3.5 space-y-3">
                  {missingAssociates.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-xs font-medium text-[#535B55] mr-1">
                        Ajouter un associé SCI :
                      </span>
                      {missingAssociates.map((m) => (
                        <button
                          key={m.id}
                          type="button"
                          disabled={addingParticipant}
                          onClick={() => handleAddAssociateToActive(m)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-[6px] bg-white hover:bg-[#DCECE3] border border-[#D6CEBE] hover:border-[#1B4D3E]/50 text-xs font-medium text-[#153C30] transition-colors cursor-pointer disabled:opacity-50"
                        >
                          <span>+ {m.prenom}</span>
                        </button>
                      ))}
                    </div>
                  )}

                  <form
                    onSubmit={handleAddExternalGuestToActive}
                    className="flex flex-col sm:flex-row sm:items-center gap-2.5"
                  >
                    <span className="text-xs font-medium text-[#1E1C1A] shrink-0">
                      Ajouter un invité extérieur :
                    </span>
                    <input
                      type="text"
                      value={newGuestName}
                      onChange={(e) => setNewGuestName(e.target.value)}
                      placeholder="Prénom ou nom (ex. Alexandre, Julien…)"
                      required
                      className="flex-1 min-w-0 px-3 py-1.5 rounded-[6px] border border-[#D6CEBE] bg-white text-sm text-[#1E1C1A] focus:outline-none focus:border-[#1B4D3E]"
                    />
                    <div className="flex items-center gap-2 shrink-0">
                      <button
                        type="submit"
                        disabled={addingParticipant}
                        className="px-3.5 py-1.5 rounded-[6px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-xs font-medium cursor-pointer disabled:opacity-50"
                      >
                        {addingParticipant ? 'Ajout…' : 'Ajouter'}
                      </button>
                      <button
                        type="button"
                        onClick={() => setIsAddParticipantOpen(false)}
                        className="text-xs text-[#6B655D] hover:text-[#1E1C1A] cursor-pointer"
                      >
                        Fermer
                      </button>
                    </div>
                  </form>

                  {Number(activeGroup.expenses_count || 0) > 0 && (
                    <label className="inline-flex items-center gap-2 text-xs text-[#535B55] cursor-pointer select-none">
                      <input
                        type="checkbox"
                        checked={includeInSharedOnAdd}
                        onChange={(e) => setIncludeInSharedOnAdd(e.target.checked)}
                        className="rounded border-[#D6CEBE] accent-[#1B4D3E]"
                      />
                      <span>
                        Inclure automatiquement dans les dépenses « Pour tous » existantes pour rééquilibrer
                      </span>
                    </label>
                  )}
                </div>
              )}

              {/* Participants (avec suppression & rééquilibrage) + Unique lien d'invitation partagé pour extérieurs */}
              <div className="space-y-2.5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-xs font-medium uppercase tracking-wider text-[#6B655D] mr-1">
                    Participants :
                  </span>
                  {participants.map((p) => {
                    const isPendingRemove = confirmRemoveParticipant?.id === p.id;
                    return (
                      <span
                        key={p.id}
                        title={
                          p.is_validated
                            ? `${p.prenom} a validé ses dépenses`
                            : `${p.prenom} n'a pas encore validé ses dépenses`
                        }
                        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[6px] text-xs font-medium border transition-colors ${
                          isPendingRemove
                            ? 'bg-[#F8EAE5] text-[#6E2C22] border-[#DFC0B7]'
                            : p.is_external
                              ? 'bg-[#E8EFF3] text-[#1E3A4A] border-[#BFD1DD]'
                              : 'bg-[#F2EFE7] text-[#1E1C1A] border-[#DFD8C8]'
                        }`}
                      >
                        <span
                          className={`material-symbols-outlined text-[14px] ${
                            p.is_validated ? 'text-[#1B4D3E]' : 'text-[#9A6B19]'
                          }`}
                        >
                          {p.is_validated ? 'check_circle' : 'schedule'}
                        </span>
                        <span>{p.prenom}</span>
                        {p.is_external && <span className="text-[10px] opacity-75">(ext.)</span>}
                        {participants.length > 1 && (
                          <button
                            type="button"
                            onClick={() =>
                              setConfirmRemoveParticipant(isPendingRemove ? null : p)
                            }
                            aria-label={`Retirer ${p.prenom}`}
                            title={`Retirer ${p.prenom} et rééquilibrer les dépenses`}
                            className="ml-0.5 text-[13px] leading-none opacity-60 hover:opacity-100 hover:text-[#A8382B] cursor-pointer"
                          >
                            ×
                          </button>
                        )}
                      </span>
                    );
                  })}
                </div>

                {confirmRemoveParticipant && (
                  <div className="rounded-[8px] bg-[#F8EAE5] border border-[#DFC0B7] px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs text-[#6E2C22]">
                    <span>
                      Retirer <strong className="font-semibold">{confirmRemoveParticipant.prenom}</strong> du pot commun et rééquilibrer automatiquement les dépenses entre les {participants.length - 1} autres participants ?
                    </span>
                    <div className="flex items-center gap-2 shrink-0">
                      <button
                        type="button"
                        disabled={removingParticipantId === confirmRemoveParticipant.id}
                        onClick={() => handleRemoveParticipantFromActive(confirmRemoveParticipant)}
                        className="px-3 py-1 rounded-[6px] bg-[#A8382B] hover:bg-[#8E2E22] text-[#FAF8F2] font-semibold cursor-pointer disabled:opacity-50"
                      >
                        {removingParticipantId === confirmRemoveParticipant.id
                          ? 'Suppression…'
                          : 'Retirer'}
                      </button>
                      <button
                        type="button"
                        disabled={removingParticipantId === confirmRemoveParticipant.id}
                        onClick={() => setConfirmRemoveParticipant(null)}
                        className="text-[#6E2C22] hover:underline cursor-pointer"
                      >
                        Annuler
                      </button>
                    </div>
                  </div>
                )}

                {externalGuests.length > 0 && sharedInviteUrl && (
                  <div className="rounded-[8px] bg-[#F2F6F8] border border-[#C6D5DF] p-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div className="min-w-0 space-y-0.5">
                      <div className="text-xs font-semibold text-[#1E3A4A] flex items-center gap-1.5">
                        <span className="material-symbols-outlined text-[16px]">link</span>
                        <span>Lien d’invitation unique pour tous les invités</span>
                      </div>
                      <p className="text-[11px] text-[#4E6370]">
                        À partager à {externalGuests.map((g) => g.prenom).join(', ')} — chacun sélectionne son prénom à l’ouverture.
                      </p>
                      <span className="font-mono text-[11px] text-[#35586C] block truncate select-all">
                        {sharedInviteUrl}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleCopyText(sharedInviteUrl, `invite-group-${activeGroup.id}`)}
                      className="px-3.5 py-2 rounded-[6px] bg-[#E8EFF3] hover:bg-[#D7E4EC] border border-[#BFD1DD] text-xs font-semibold text-[#1E3A4A] shrink-0 transition-colors cursor-pointer"
                    >
                      {copiedKey === `invite-group-${activeGroup.id}` ? 'Lien copié' : 'Copier le lien'}
                    </button>
                  </div>
                )}
              </div>
            </section>
          )}

          {/* ==================== GRILLE 2 COLONNES : MES DÉPENSES + CE QUE JE DOIS / CE QU'ON ME DOIT ==================== */}
          {activeGroup && (
            <TricountGroupWorkspace
              group={activeGroup}
              myParticipantId={myParticipant?.id ?? null}
              myPrenom={activeMember?.prenom || myParticipant?.prenom || null}
              onQuickCreateExpense={handleQuickCreateExpense}
              onOpenAdvancedExpense={openExpenseDrawer}
              onMarkReimbursed={handleMarkReimbursed}
              onConfirmSettlement={handleConfirmSettlement}
              onDisputeSettlement={handleDisputeSettlement}
              onMarkNotDoneYet={handleMarkNotDoneYet}
              onDeleteExpense={handleDeleteEntry}
              onCopyText={handleCopyText}
              copiedKey={copiedKey}
              settlingKey={settlingKey}
              confirmingId={confirmingId}
              disputingId={disputingId}
              undoingId={undoingId}
              deletingId={deletingId}
            />
          )}
          </div>
        </>
      )}

      {/* ==================== TIROIR : NOUVEAU POT COMMUN (PORTAIL BODY) ==================== */}
      {isCreateGroupOpen &&
        createPortal(
          <div
            className="fixed inset-0 z-[70] flex justify-end bg-[#1E1C1A]/35 backdrop-blur-[1px]"
            onClick={(e) => {
              if (e.target === e.currentTarget) setIsCreateGroupOpen(false);
            }}
          >
            <div
              role="dialog"
              aria-modal="true"
              aria-label="Nouveau pot commun"
              className="w-full max-w-lg bg-[#FAF8F2] border-l border-[#D6CEBE] h-full flex flex-col shadow-2xl"
            >
              <div className="px-6 pt-5 pb-4 border-b border-[#E6DFD2] flex items-center justify-between">
                <h2 className="font-serif text-2xl font-semibold text-[#153C30]">
                  Nouveau pot commun
                </h2>
                <button
                  type="button"
                  onClick={() => setIsCreateGroupOpen(false)}
                  className="text-xs text-[#6B655D] hover:text-[#1E1C1A] cursor-pointer"
                >
                  Fermer · Échap
                </button>
              </div>

              <form
                onSubmit={handleCreateGroup}
                className="flex-1 overflow-y-auto px-6 py-5 space-y-5"
              >
                {/* Suggestions : 3 derniers séjours (cases cliquables, ou saisie manuelle libre) */}
                {recentStays.length > 0 && (
                  <div className="space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-medium uppercase tracking-wider text-[#6B655D]">
                        Suggestions · 3 derniers séjours
                      </span>
                      {groupStayId && (
                        <button
                          type="button"
                          onClick={() => handlePickStayForGroup('')}
                          className="text-[11px] font-medium text-[#6B655D] hover:text-[#153C30] underline cursor-pointer"
                        >
                          Saisie manuelle
                        </button>
                      )}
                    </div>
                    <p className="text-xs text-[#6B655D]">
                      Cliquez sur un séjour pour pré-remplir automatiquement ses participants, ou remplissez manuellement ci-dessous.
                    </p>
                    <div className="grid grid-cols-1 gap-2">
                      {recentStays.map((r) => {
                        const isSelected = String(groupStayId) === String(r.id);
                        const dateText =
                          r.start_date && r.end_date && r.start_date !== r.end_date
                            ? `${formatShortDate(r.start_date)} → ${formatShortDate(r.end_date)}`
                            : formatShortDate(r.start_date);
                        const memberList = Array.isArray(r.member_prenoms) ? r.member_prenoms : [];
                        const extList = Array.isArray(r.external_guests) ? r.external_guests : [];
                        return (
                          <button
                            key={r.id}
                            type="button"
                            onClick={() => handlePickStayForGroup(String(r.id))}
                            className={`w-full text-left rounded-xl border px-3.5 py-2.5 transition-all cursor-pointer flex items-start justify-between gap-3 ${
                              isSelected
                                ? 'bg-[#E5EFE9] border-[#1B4D3E] ring-1 ring-[#1B4D3E]'
                                : 'bg-white border-[#D6CEBE] hover:border-[#1B4D3E]/60 hover:bg-[#F5F1E7]'
                            }`}
                          >
                            <div className="min-w-0 space-y-0.5">
                              <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                                <span className={`text-sm font-semibold ${isSelected ? 'text-[#153C30]' : 'text-[#1E1C1A]'}`}>
                                  {r.property_name || 'Séjour'}
                                </span>
                                <span className="text-xs font-mono text-[#6B655D]">
                                  {dateText}
                                </span>
                              </div>
                              <div className="text-xs text-[#535B55] truncate">
                                {memberList.join(', ')}
                                {extList.length > 0 ? ` + ${extList.join(', ')}` : ''}
                              </div>
                            </div>
                            <span
                              className={`material-symbols-outlined text-[19px] shrink-0 mt-0.5 ${
                                isSelected ? 'text-[#1B4D3E]' : 'text-[#BFB7A8]'
                              }`}
                            >
                              {isSelected ? 'check_circle' : 'radio_button_unchecked'}
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}

                {/* Titre du pot commun */}
                <div>
                  <label
                    htmlFor="tricount-group-title"
                    className="block text-xs font-medium uppercase tracking-wider text-[#6B655D] mb-1.5"
                  >
                    Nom du pot commun
                  </label>
                  <input
                    id="tricount-group-title"
                    type="text"
                    required
                    value={groupTitle}
                    onChange={(e) => setGroupTitle(e.target.value)}
                    placeholder="Ex. Séjour de Noël, Week-end d'avril…"
                    className="w-full px-3 py-2 rounded-[6px] border border-[#D6CEBE] bg-white text-sm text-[#1E1C1A] placeholder:text-[#A39C91] focus:outline-none focus:border-[#1B4D3E]"
                  />
                </div>

                {/* Associés SCI participants */}
                <div>
                  <div className="flex items-center justify-between mb-2">
                    <span className="text-xs font-medium uppercase tracking-wider text-[#6B655D]">
                      Associés SCI participants
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        setGroupMemberIds(
                          groupMemberIds.length === members.length
                            ? activeMemberId
                              ? [Number(activeMemberId)]
                              : []
                            : members.map((m) => m.id)
                        )
                      }
                      className="text-xs font-medium text-[#1B4D3E] hover:underline cursor-pointer"
                    >
                      {groupMemberIds.length === members.length ? 'Moi seul' : 'Tous les 7'}
                    </button>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {members.map((m) => {
                      const checked = groupMemberIds.includes(m.id);
                      return (
                        <button
                          key={m.id}
                          type="button"
                          onClick={() => toggleGroupMember(m.id)}
                          className={`px-3 py-1.5 rounded-[6px] text-xs font-medium border transition-colors cursor-pointer ${
                            checked
                              ? 'bg-[#DCECE3] text-[#153C30] border-[#1B4D3E]/40'
                              : 'bg-white text-[#6B655D] border-[#D6CEBE] hover:border-[#1B4D3E]/40'
                          }`}
                        >
                          {m.prenom}
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* Personnes extérieures (un seul lien d'invitation partagé) */}
                <div className="space-y-2">
                  <label
                    htmlFor="tricount-ext-guest-input"
                    className="block text-xs font-medium uppercase tracking-wider text-[#6B655D]"
                  >
                    Personnes extérieures (un seul lien d’invitation pour tous les invités)
                  </label>
                  <div className="flex gap-2">
                    <input
                      id="tricount-ext-guest-input"
                      type="text"
                      value={groupExtInput}
                      onChange={(e) => setGroupExtInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          handleAddDraftExtGuest();
                        }
                      }}
                      placeholder="Prénom (ex. Annabelle, Alexandre…)"
                      className="flex-1 min-w-0 px-3 py-1.5 rounded-[6px] border border-[#D6CEBE] bg-white text-sm text-[#1E1C1A] focus:outline-none focus:border-[#1B4D3E]"
                    />
                    <button
                      type="button"
                      onClick={handleAddDraftExtGuest}
                      className="px-3 py-1.5 rounded-[6px] bg-[#E8EFF3] hover:bg-[#D7E4EC] border border-[#BFD1DD] text-xs font-semibold text-[#1E3A4A] cursor-pointer shrink-0"
                    >
                      Ajouter
                    </button>
                  </div>
                  {groupExtGuests.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {groupExtGuests.map((g, i) => (
                        <span
                          key={`${g.name}-${i}`}
                          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[6px] bg-[#E8EFF3] text-[#1E3A4A] border border-[#BFD1DD] text-xs font-medium"
                        >
                          <span>{g.name}</span>
                          <button
                            type="button"
                            onClick={() =>
                              setGroupExtGuests((prev) => prev.filter((_, idx) => idx !== i))
                            }
                            className="hover:text-[#A8382B] cursor-pointer leading-none"
                            aria-label={`Retirer ${g.name}`}
                          >
                            ×
                          </button>
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                {/* Première dépense facultative dès l'ouverture */}
                <div className="pt-4 border-t border-[#E6DFD2] space-y-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-medium uppercase tracking-wider text-[#6B655D]">
                      Ma première dépense (facultatif)
                    </span>
                    {initSharePerPerson != null && (
                      <span className="font-mono text-xs text-[#1B4D3E] tabular-nums">
                        {formatEuro(initSharePerPerson)} / pers.
                      </span>
                    )}
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-5 gap-2.5">
                    <div className="sm:col-span-2">
                      <label htmlFor="tricount-group-init-amount" className="sr-only">
                        Montant payé (€)
                      </label>
                      <input
                        id="tricount-group-init-amount"
                        type="number"
                        step="0.01"
                        min="0"
                        value={groupInitAmount}
                        onChange={(e) => setGroupInitAmount(e.target.value)}
                        placeholder="Montant (€)"
                        className="w-full px-3 py-2 rounded-[6px] border border-[#D6CEBE] bg-white font-mono text-sm text-[#1E1C1A] placeholder:text-[#A39C91] focus:outline-none focus:border-[#1B4D3E]"
                      />
                    </div>
                    <div className="sm:col-span-3">
                      <label htmlFor="tricount-group-init-title" className="sr-only">
                        Intitulé de la dépense
                      </label>
                      <input
                        id="tricount-group-init-title"
                        type="text"
                        value={groupInitTitle}
                        onChange={(e) => setGroupInitTitle(e.target.value)}
                        placeholder="Intitulé (ex. Courses, repas…)"
                        className="w-full px-3 py-2 rounded-[6px] border border-[#D6CEBE] bg-white text-sm text-[#1E1C1A] placeholder:text-[#A39C91] focus:outline-none focus:border-[#1B4D3E]"
                      />
                    </div>
                  </div>
                  {hasValidInitAmount && (
                    <p className="text-xs text-[#535B55]">
                      Payé par <span className="font-medium text-[#1E1C1A]">{activeMember?.prenom || 'moi'}</span> et partagé immédiatement entre les {draftParticipantsCount} participant{draftParticipantsCount > 1 ? 's' : ''}.
                    </p>
                  )}
                </div>

                {groupError && <p className="text-xs text-[#A8382B]">{groupError}</p>}

                <div className="pt-3 border-t border-[#E6DFD2] space-y-2.5">
                  {membersToBeEmailed.length > 0 && (
                    <p className="text-xs text-[#6B655D] leading-relaxed">
                      Un e-mail d’annonce sera envoyé à{' '}
                      <span className="font-medium text-[#1E1C1A]">
                        {membersToBeEmailed.map((m) => m.prenom).join(', ')}
                      </span>
                      .
                    </p>
                  )}
                  <button
                    id="btn-tricount-group-submit"
                    type="submit"
                    disabled={groupSaving}
                    className="w-full py-2.5 rounded-[6px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-sm font-medium transition-colors cursor-pointer disabled:opacity-50"
                  >
                    {groupSaving ? 'Création en cours…' : 'Créer'}
                  </button>
                </div>
              </form>
            </div>
          </div>,
          document.body
        )}

      {/* ==================== TIROIR LATÉRAL : NOUVELLE DÉPENSE (PORTAIL BODY) ==================== */}
      {isExpenseDrawerOpen &&
        activeGroup &&
        createPortal(
          <div
            className="fixed inset-0 z-[70] flex justify-end bg-[#1E1C1A]/35 backdrop-blur-[1px]"
            onClick={(e) => {
              if (e.target === e.currentTarget) setIsExpenseDrawerOpen(false);
            }}
          >
            <div
              role="dialog"
              aria-modal="true"
              aria-label="Nouvelle dépense"
              className="w-full max-w-md bg-[#FAF8F2] border-l border-[#D6CEBE] h-full flex flex-col shadow-2xl"
            >
            <div className="px-6 pt-5 pb-4 border-b border-[#E6DFD2] flex items-center justify-between">
              <div>
                <h2 className="font-serif text-2xl font-semibold text-[#153C30]">
                  Nouvelle dépense
                </h2>
                <p className="text-xs text-[#6B655D] mt-0.5 truncate max-w-[260px]">
                  {activeGroup.title}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setIsExpenseDrawerOpen(false)}
                className="text-xs text-[#6B655D] hover:text-[#1E1C1A] cursor-pointer"
              >
                Fermer · Échap
              </button>
            </div>

            <form
              onSubmit={handleCreateExpense}
              className="flex-1 overflow-y-auto px-6 py-5 space-y-5"
            >
              <div>
                <label
                  htmlFor="tricount-title"
                  className="block text-xs font-medium uppercase tracking-wider text-[#6B655D] mb-1.5"
                >
                  Intitulé
                </label>
                <input
                  id="tricount-title"
                  type="text"
                  autoFocus
                  required
                  value={formTitle}
                  onChange={(e) => setFormTitle(e.target.value)}
                  placeholder="Courses, boulangerie, restaurant…"
                  className="w-full px-3 py-2 rounded-[6px] border border-[#D6CEBE] bg-white text-sm text-[#1E1C1A] placeholder:text-[#A39C91] focus:outline-none focus:border-[#1B4D3E]"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label
                    htmlFor="tricount-amount"
                    className="block text-xs font-medium uppercase tracking-wider text-[#6B655D] mb-1.5"
                  >
                    Montant (€)
                  </label>
                  <input
                    id="tricount-amount"
                    type="number"
                    step="0.01"
                    min="0.01"
                    required
                    value={formAmount}
                    onChange={(e) => setFormAmount(e.target.value)}
                    placeholder="0,00"
                    className="w-full px-3 py-2 rounded-[6px] border border-[#D6CEBE] bg-white font-mono text-sm text-[#1E1C1A] placeholder:text-[#A39C91] focus:outline-none focus:border-[#1B4D3E]"
                  />
                </div>
                <div>
                  <label
                    htmlFor="tricount-date"
                    className="block text-xs font-medium uppercase tracking-wider text-[#6B655D] mb-1.5"
                  >
                    Date
                  </label>
                  <input
                    id="tricount-date"
                    type="date"
                    value={formDate}
                    onChange={(e) => setFormDate(e.target.value)}
                    className="w-full px-3 py-2 rounded-[6px] border border-[#D6CEBE] bg-white text-sm text-[#1E1C1A] focus:outline-none focus:border-[#1B4D3E]"
                  />
                </div>
              </div>

              <div>
                <span className="block text-xs font-medium uppercase tracking-wider text-[#6B655D] mb-2">
                  Payé par
                </span>
                <div className="flex flex-wrap gap-1.5">
                  {participants.map((p) => {
                    const selected = Number(formPaidByPartId) === Number(p.id);
                    return (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() => setFormPaidByPartId(p.id)}
                        className={`px-3 py-1.5 rounded-[6px] text-xs font-medium border transition-colors cursor-pointer ${
                          selected
                            ? 'bg-[#1B4D3E] text-[#FAF8F2] border-[#1B4D3E]'
                            : 'bg-[#EFECE2] text-[#1E1C1A] border-[#D6CEBE] hover:border-[#1B4D3E]/50'
                        }`}
                      >
                        {p.prenom}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div>
                <div className="flex items-center justify-between mb-2">
                  <span className="text-xs font-medium uppercase tracking-wider text-[#6B655D]">
                    Partagé entre
                  </span>
                  <div className="flex items-center gap-3">
                    {sharePerPerson != null && (
                      <span className="font-mono text-xs text-[#6B655D] tabular-nums">
                        {formatEuro(sharePerPerson)} / pers.
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={handleToggleAllExpenseParticipants}
                      className="text-xs font-medium text-[#1B4D3E] hover:underline cursor-pointer"
                    >
                      {formParticipantIds.length === participants.length ? 'Payeur seul' : 'Tous'}
                    </button>
                  </div>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {participants.map((p) => {
                    const checked = formParticipantIds.includes(p.id);
                    return (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() => toggleExpenseParticipant(p.id)}
                        className={`px-3 py-1.5 rounded-[6px] text-xs font-medium border transition-colors cursor-pointer ${
                          checked
                            ? 'bg-[#DCECE3] text-[#153C30] border-[#1B4D3E]/40'
                            : 'bg-[#FAF8F2] text-[#6B655D] border-[#D6CEBE] hover:border-[#1B4D3E]/40'
                        }`}
                      >
                        {p.prenom}
                      </button>
                    );
                  })}
                </div>
              </div>

              {formError && <p className="text-xs text-[#A8382B]">{formError}</p>}

              <div className="pt-3 border-t border-[#E6DFD2]">
                <button
                  type="submit"
                  disabled={formSaving}
                  className="w-full py-2.5 rounded-[6px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-sm font-medium transition-colors cursor-pointer disabled:opacity-50"
                >
                  {formSaving ? 'Enregistrement…' : 'Enregistrer la dépense'}
                </button>
              </div>
            </form>
          </div>
        </div>,
        document.body
      )}
    </div>
  );
}
