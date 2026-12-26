import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { createPortal } from 'react-dom';
import { useNavigate, useSearchParams } from 'react-router-dom';
import PageHeroBanner, { HeroActionButton } from '../components/common/PageHeroBanner';
import {
  fetchTricount,
  createTricountGroup,
  deleteTricountGroup,
  addTricountExternalGuest,
  createTricountExpense,
  createTricountSettlement,
  deleteTricountExpense,
  updateMyIban,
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
  const [searchParams, setSearchParams] = useSearchParams();
  const initialGroupParam = searchParams.get('group') ? Number(searchParams.get('group')) : null;

  const [data, setData] = useState(null);
  const [selectedGroupId, setSelectedGroupId] = useState(initialGroupParam);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [successBanner, setSuccessBanner] = useState(null);

  // Mon IBAN
  const [isEditingIban, setIsEditingIban] = useState(false);
  const [ibanInput, setIbanInput] = useState('');
  const [ibanSaving, setIbanSaving] = useState(false);
  const [ibanError, setIbanError] = useState(null);

  // Copie (IBAN ou lien d'invitation unique)
  const [copiedKey, setCopiedKey] = useState(null);

  // Remboursements & suppressions
  const [settlingKey, setSettlingKey] = useState(null);
  const [undoingId, setUndoingId] = useState(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState(null);
  const [deletingId, setDeletingId] = useState(null);
  const [confirmDeleteGroup, setConfirmDeleteGroup] = useState(false);
  const [deletingGroup, setDeletingGroup] = useState(false);

  // Ajout rapide d'une personne extérieure sur le pot commun actif
  const [isAddGuestOpen, setIsAddGuestOpen] = useState(false);
  const [newGuestName, setNewGuestName] = useState('');
  const [addingGuest, setAddingGuest] = useState(false);

  // Tiroir 2 étapes : Nouveau pot commun (avec confirmation obligatoire avant e-mail)
  const [isCreateGroupOpen, setIsCreateGroupOpen] = useState(false);
  const [createGroupStep, setCreateGroupStep] = useState(1); // 1 = config, 2 = confirmation avant envoi e-mail
  const [groupStayId, setGroupStayId] = useState('');
  const [groupTitle, setGroupTitle] = useState('');
  const [groupMemberIds, setGroupMemberIds] = useState([]);
  const [groupExtGuests, setGroupExtGuests] = useState([]); // [{ name }]
  const [groupExtInput, setGroupExtInput] = useState('');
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
  const settlements = useMemo(
    () => (Array.isArray(activeGroup?.settlements) ? activeGroup.settlements : []),
    [activeGroup]
  );
  const completedSettlements = useMemo(
    () => (Array.isArray(activeGroup?.completed_settlements) ? activeGroup.completed_settlements : []),
    [activeGroup]
  );
  const expenses = useMemo(
    () => (Array.isArray(activeGroup?.expenses) ? activeGroup.expenses : []),
    [activeGroup]
  );
  const nonZeroParticipants = useMemo(
    () => participants.filter((p) => Math.abs(Number(p.net_balance || 0)) >= 0.01),
    [participants]
  );

  const handleSelectGroup = (gid) => {
    setSelectedGroupId(gid);
    setConfirmDeleteGroup(false);
    setIsAddGuestOpen(false);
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

  // --- Mon IBAN ---
  const handleSaveIban = async (e) => {
    e.preventDefault();
    setIbanError(null);
    try {
      setIbanSaving(true);
      const updated = await updateMyIban(ibanInput.trim(), activeGroup?.id || null);
      const nextState = updated?.state || updated;
      setData(nextState);
      setIbanInput(nextState?.active_member?.iban || '');
      setIsEditingIban(false);
    } catch (err) {
      setIbanError(err.message || 'IBAN invalide.');
    } finally {
      setIbanSaving(false);
    }
  };

  // --- Création d'un nouveau pot commun (2 étapes avec confirmation obligatoire) ---
  const openCreateGroupDrawer = () => {
    setCreateGroupStep(1);
    setGroupStayId('');
    setGroupTitle('');
    setGroupMemberIds(activeMemberId ? [Number(activeMemberId)] : members.map((m) => m.id));
    setGroupExtGuests([]);
    setGroupExtInput('');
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

  const handleProceedToGroupConfirm = (e) => {
    e.preventDefault();
    setGroupError(null);
    if (!groupTitle.trim()) {
      setGroupError('Indiquez un nom pour ce pot commun (ex. Séjour de Pâques).');
      return;
    }
    if (groupMemberIds.length === 0 && groupExtGuests.length === 0) {
      setGroupError('Sélectionnez au moins un participant.');
      return;
    }
    setCreateGroupStep(2);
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

  const handleConfirmCreateGroup = async () => {
    setGroupError(null);
    try {
      setGroupSaving(true);
      const res = await createTricountGroup({
        title: groupTitle.trim(),
        reservation_id: groupStayId ? Number(groupStayId) : null,
        member_ids: groupMemberIds,
        external_guests: groupExtGuests,
        notify_by_email: true,
      });
      const nextState = res?.state;
      if (nextState) {
        setData(nextState);
      }
      if (res?.id) {
        handleSelectGroup(res.id);
      }
      setIsCreateGroupOpen(false);
      const emailed = res?.email_info?.recipients || [];
      setSuccessBanner(
        emailed.length > 0
          ? `Pot commun « ${groupTitle.trim()} » créé — e-mail d'invitation envoyé à ${emailed.join(', ')}.`
          : `Pot commun « ${groupTitle.trim()} » créé.`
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

  // --- Ajout personne extérieure sur un pot commun existant ---
  const handleAddExternalGuestToActive = async (e) => {
    e.preventDefault();
    if (!activeGroup || !newGuestName.trim()) return;
    setActionError(null);
    try {
      setAddingGuest(true);
      const res = await addTricountExternalGuest(activeGroup.id, { name: newGuestName.trim() });
      if (res?.state) setData(res.state);
      setNewGuestName('');
      setIsAddGuestOpen(false);
      setSuccessBanner(
        `${res.display_name} a été ajouté(e) : copiez son lien personnel ci-dessous pour le lui transmettre.`
      );
    } catch (err) {
      setActionError(err.message || "Impossible d'ajouter cette personne extérieure.");
    } finally {
      setAddingGuest(false);
    }
  };

  // --- Dépenses ---
  const openExpenseDrawer = () => {
    if (!activeGroup) {
      openCreateGroupDrawer();
      return;
    }
    setFormTitle('');
    setFormAmount('');
    setFormDate(todayIsoDate());
    const myPart = participants.find(
      (p) => !p.is_external && activeMemberId != null && Number(p.member_id) === Number(activeMemberId)
    );
    setFormPaidByPartId(myPart?.id || participants[0]?.id || null);
    setFormParticipantIds(participants.map((p) => p.id));
    setFormError(null);
    setIsExpenseDrawerOpen(true);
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

  // --- Statut de remboursement « C'est fait » / « Pas encore fait » ---
  const handleMarkReimbursed = async (settlement, key) => {
    if (!activeGroup) return;
    setActionError(null);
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

  const handleMarkNotDoneYet = async (entryId) => {
    setActionError(null);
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
      setConfirmDeleteId(null);
    } catch (err) {
      setActionError(err.message || 'Erreur lors de la suppression.');
    } finally {
      setDeletingId(null);
    }
  };

  const savedIban = activeMember?.iban || null;
  const showIbanForm = isEditingIban || !savedIban;

  return (
    <div className="flex flex-col w-full pb-16 space-y-6">
      {/* ==================== BANDEAU HARMONISÉ CARNET DE DOMAINE ==================== */}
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

      {loadError && (
        <div className="px-4 py-3 rounded-xl border border-[#A8382B]/40 bg-[#F8EAE5] text-sm text-[#6E2C22]">
          {loadError}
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

      {/* ==================== BARRE MON IBAN COMPACTE ==================== */}
      {!loading && activeMember && (
        <section className="rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] px-4 py-3">
          {!showIbanForm ? (
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 min-w-0">
                <span className="text-xs font-medium uppercase tracking-wider text-[#6B655D]">
                  Mon IBAN personnel
                </span>
                <span className="font-mono text-sm text-[#1E1C1A] tracking-wide select-all break-all">
                  {savedIban}
                </span>
              </div>
              <button
                type="button"
                onClick={() => {
                  setIbanInput(savedIban || '');
                  setIbanError(null);
                  setIsEditingIban(true);
                }}
                className="text-xs font-semibold text-[#1B4D3E] hover:underline cursor-pointer shrink-0"
              >
                Modifier
              </button>
            </div>
          ) : (
            <form onSubmit={handleSaveIban} className="space-y-2">
              <div className="flex flex-col sm:flex-row sm:items-center gap-2.5">
                <label
                  htmlFor="tricount-iban-input"
                  className="text-xs font-medium uppercase tracking-wider text-[#6B655D] shrink-0"
                >
                  Mon IBAN personnel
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
                  className="flex-1 min-w-0 px-3 py-1.5 rounded-[6px] border border-[#D6CEBE] bg-white font-mono text-sm text-[#1E1C1A] placeholder:text-[#A39C91] focus:outline-none focus:border-[#1B4D3E]"
                />
                <div className="flex items-center gap-2 shrink-0">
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

      {/* ==================== CONTENU PRINCIPAL ==================== */}
      {loading ? (
        <div className="py-12 text-sm text-[#6B655D]">Chargement des pots communs…</div>
      ) : groups.length === 0 ? (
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
      ) : (
        <>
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
                const pendingCount = Array.isArray(g.settlements) ? g.settlements.length : 0;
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
                          {pendingCount === 0
                            ? 'Équilibré'
                            : `${pendingCount} virement${pendingCount > 1 ? 's' : ''}`}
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
                    id="btn-add-tricount-expense"
                    type="button"
                    onClick={openExpenseDrawer}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-[6px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-sm font-medium transition-colors cursor-pointer"
                  >
                    <span className="material-symbols-outlined text-[18px]">add</span>
                    <span>Ajouter une dépense</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setIsAddGuestOpen((v) => !v)}
                    className="inline-flex items-center gap-1.5 px-3 py-2 rounded-[6px] bg-[#EFECE2] hover:bg-[#E5DFD2] border border-[#D6CEBE] text-[#1E1C1A] text-xs font-medium transition-colors cursor-pointer"
                  >
                    <span className="material-symbols-outlined text-[17px] text-[#35586C]">person_add</span>
                    <span>Inviter un extérieur</span>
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

              {/* Formulaire inline d'ajout d'une personne extérieure */}
              {isAddGuestOpen && (
                <form
                  onSubmit={handleAddExternalGuestToActive}
                  className="rounded-[8px] bg-[#EFECE2]/70 border border-[#D6CEBE] p-3 flex flex-col sm:flex-row sm:items-center gap-2.5"
                >
                  <span className="text-xs font-medium text-[#1E1C1A] shrink-0">
                    Nouvelle personne extérieure :
                  </span>
                  <input
                    type="text"
                    value={newGuestName}
                    onChange={(e) => setNewGuestName(e.target.value)}
                    placeholder="Prénom ou nom (ex. Annabelle, Antoine…)"
                    required
                    className="flex-1 min-w-0 px-3 py-1.5 rounded-[6px] border border-[#D6CEBE] bg-white text-sm text-[#1E1C1A] focus:outline-none focus:border-[#1B4D3E]"
                  />
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      type="submit"
                      disabled={addingGuest}
                      className="px-3.5 py-1.5 rounded-[6px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-xs font-medium cursor-pointer disabled:opacity-50"
                    >
                      {addingGuest ? 'Création du lien…' : 'Créer son lien unique'}
                    </button>
                    <button
                      type="button"
                      onClick={() => setIsAddGuestOpen(false)}
                      className="text-xs text-[#6B655D] hover:text-[#1E1C1A] cursor-pointer"
                    >
                      Annuler
                    </button>
                  </div>
                </form>
              )}

              {/* Participants + Liens d'invitation uniques pour extérieurs */}
              <div className="space-y-2.5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-xs font-medium uppercase tracking-wider text-[#6B655D] mr-1">
                    Participants :
                  </span>
                  {participants.map((p) => (
                    <span
                      key={p.id}
                      className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-[6px] text-xs font-medium border ${
                        p.is_external
                          ? 'bg-[#E8EFF3] text-[#1E3A4A] border-[#BFD1DD]'
                          : 'bg-[#F2EFE7] text-[#1E1C1A] border-[#DFD8C8]'
                      }`}
                    >
                      <span>{p.prenom}</span>
                      {p.is_external && <span className="text-[10px] opacity-75">(ext.)</span>}
                    </span>
                  ))}
                </div>

                {externalGuests.length > 0 && (
                  <div className="rounded-[8px] bg-[#F2F6F8] border border-[#C6D5DF] p-3 space-y-2">
                    <div className="text-xs font-semibold text-[#1E3A4A] flex items-center gap-1.5">
                      <span className="material-symbols-outlined text-[16px]">link</span>
                      <span>Liens d’invitation individuels (1 lien unique par personne extérieure)</span>
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      {externalGuests.map((g) => {
                        const inviteUrl =
                          g.invite_url ||
                          (g.invite_token
                            ? `${window.location.origin}/tricount/invite/${g.invite_token}`
                            : null);
                        const copyKey = `invite-${g.id}`;
                        return (
                          <div
                            key={g.id}
                            className="flex items-center justify-between gap-2 rounded-[6px] bg-white border border-[#D2DFEA] px-3 py-1.5"
                          >
                            <div className="min-w-0">
                              <span className="text-xs font-semibold text-[#1E3A4A] block truncate">
                                {g.prenom}
                              </span>
                              <span className="font-mono text-[10px] text-[#6B655D] block truncate">
                                {inviteUrl}
                              </span>
                            </div>
                            <button
                              type="button"
                              onClick={() => handleCopyText(inviteUrl, copyKey)}
                              className="px-2.5 py-1 rounded-[6px] bg-[#E8EFF3] hover:bg-[#D7E4EC] border border-[#BFD1DD] text-xs font-semibold text-[#1E3A4A] shrink-0 transition-colors cursor-pointer"
                            >
                              {copiedKey === copyKey ? 'Copié' : 'Copier le lien'}
                            </button>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            </section>
          )}

          {/* ==================== GRILLE 2 COLONNES : QUI DOIT À QUI + DÉPENSES ==================== */}
          {activeGroup && (
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-7 items-start">
              {/* Colonne gauche : Qui doit à qui + Remboursements effectués */}
              <section className="lg:col-span-5 space-y-4">
                <h2 className="font-serif text-xl font-semibold text-[#153C30]">
                  Qui doit à qui
                </h2>

                {settlements.length === 0 ? (
                  <div className="rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] px-4 py-5 text-sm text-[#535B55] flex items-center gap-2">
                    <span className="material-symbols-outlined text-[19px] text-[#1B4D3E]">check_circle</span>
                    <span>Tout est équilibré sur ce pot commun.</span>
                  </div>
                ) : (
                  <div className="space-y-3">
                    {settlements.map((s) => {
                      const key = `${s.from_participant_id}-${s.to_participant_id}`;
                      const isMyDebt =
                        activeMemberId != null && Number(s.from_member_id) === Number(activeMemberId);
                      const isSettling = settlingKey === key;
                      const isCopied = copiedKey === key;

                      return (
                        <article
                          key={key}
                          className={`rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] p-4 space-y-3 ${
                            isMyDebt ? 'border-l-[3px] border-l-[#1B4D3E]' : ''
                          }`}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <p className="text-[15px] text-[#1E1C1A] leading-snug">
                              <span className="font-semibold">{s.from_prenom}</span>
                              <span className="text-[#6B655D]"> doit </span>
                              <span className="font-mono font-semibold tabular-nums text-[#1E1C1A]">
                                {formatEuro(s.amount)}
                              </span>
                              <span className="text-[#6B655D]"> à </span>
                              <span className="font-semibold">{s.to_prenom}</span>
                            </p>
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-[#FBF4E4] border border-[#E5D09D] text-[#6E490D] text-[11px] font-medium shrink-0">
                              Pas encore fait
                            </span>
                          </div>

                          <div className="border-t border-[#E6DFD2] pt-2.5 space-y-1.5">
                            <div className="text-xs text-[#6B655D]">
                              Envoyer {formatEuro(s.amount)} à {s.to_name}
                            </div>

                            {s.has_to_iban ? (
                              <div className="flex items-center justify-between gap-2 rounded-[6px] bg-[#EFECE2]/70 border border-[#DFD8C8] px-2.5 py-2">
                                <span className="font-mono text-xs sm:text-[13px] text-[#1E1C1A] tracking-wide select-all break-all">
                                  {s.to_iban}
                                </span>
                                <button
                                  type="button"
                                  onClick={() => handleCopyText(s.to_iban_compact || s.to_iban, key)}
                                  className="px-2.5 py-1 rounded-[6px] bg-[#FAF8F2] hover:bg-[#DCECE3] border border-[#D6CEBE] text-xs font-medium text-[#1B4D3E] shrink-0 transition-colors cursor-pointer"
                                >
                                  {isCopied ? 'Copié' : 'Copier'}
                                </button>
                              </div>
                            ) : (
                              <div className="text-xs text-[#8C857B]">
                                IBAN non renseigné par {s.to_prenom}
                              </div>
                            )}
                          </div>

                          {s.can_mark_done && (
                            <div className="pt-1 flex items-center justify-end">
                              <button
                                type="button"
                                disabled={isSettling}
                                onClick={() => handleMarkReimbursed(s, key)}
                                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[6px] bg-[#E5EFE9] hover:bg-[#D4E6DC] border border-[#BBD2C5] text-[#153C30] text-xs font-semibold transition-colors cursor-pointer disabled:opacity-50"
                              >
                                <span className="material-symbols-outlined text-[16px]">check_circle</span>
                                <span>
                                  {isSettling
                                    ? 'Enregistrement…'
                                    : isMyDebt
                                      ? "C'est fait, j'ai remboursé"
                                      : "C'est fait, remboursé"}
                                </span>
                              </button>
                            </div>
                          )}
                        </article>
                      );
                    })}
                  </div>
                )}

                {/* Remboursements marqués « C'est fait » avec bascule réversible « Pas encore fait » */}
                {completedSettlements.length > 0 && (
                  <div className="pt-3 border-t border-[#D6CEBE]/80 space-y-2.5">
                    <h3 className="text-xs font-medium uppercase tracking-wider text-[#6B655D]">
                      Remboursements effectués
                    </h3>
                    <div className="space-y-2">
                      {completedSettlements.map((cs) => {
                        const isUndoing = undoingId === cs.entry_id;
                        return (
                          <div
                            key={cs.entry_id}
                            className="rounded-[10px] bg-[#F4F8F4] border border-[#C5D8CD] px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2"
                          >
                            <div className="min-w-0">
                              <div className="flex items-center gap-1.5 text-sm text-[#153C30]">
                                <span className="material-symbols-outlined text-[16px] text-[#1B4D3E]">
                                  check_circle
                                </span>
                                <span className="font-semibold">{cs.from_prenom}</span>
                                <span className="text-[#535B55]">→</span>
                                <span className="font-semibold">{cs.to_prenom}</span>
                                <span className="font-mono text-xs font-semibold tabular-nums ml-1">
                                  {formatEuro(cs.amount)}
                                </span>
                              </div>
                              <div className="text-[11px] text-[#535B55] mt-0.5">
                                C&apos;est fait · {formatShortDate(cs.expense_date)}
                              </div>
                            </div>

                            {cs.can_undo && (
                              <button
                                type="button"
                                disabled={isUndoing}
                                onClick={() => handleMarkNotDoneYet(cs.entry_id)}
                                className="px-2.5 py-1 rounded-[6px] bg-white hover:bg-[#F8EAE5] border border-[#D6CEBE] text-[11px] font-medium text-[#6B655D] hover:text-[#6E2C22] transition-colors cursor-pointer disabled:opacity-50"
                              >
                                {isUndoing ? 'Annulation…' : 'Pas encore fait'}
                              </button>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

                {/* Soldes nets */}
                {nonZeroParticipants.length > 0 && (
                  <div className="pt-3 border-t border-[#D6CEBE]/80 space-y-2">
                    <h3 className="text-xs font-medium uppercase tracking-wider text-[#6B655D]">
                      Soldes nets
                    </h3>
                    <div className="rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] divide-y divide-[#E6DFD2]">
                      {nonZeroParticipants.map((p) => {
                        const bal = Number(p.net_balance || 0);
                        return (
                          <div
                            key={p.id}
                            className="px-3.5 py-2 flex items-center justify-between text-sm"
                          >
                            <span className="text-[#1E1C1A]">
                              {p.prenom}
                              {p.is_external ? (
                                <span className="text-xs text-[#6B655D] ml-1">(ext.)</span>
                              ) : null}
                            </span>
                            <span
                              className={`font-mono text-xs font-medium tabular-nums ${
                                bal > 0 ? 'text-[#1B4D3E]' : 'text-[#A8382B]'
                              }`}
                            >
                              {bal > 0 ? `+${formatEuro(bal)}` : formatEuro(bal)}
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}
              </section>

              {/* Colonne droite : Journal des dépenses */}
              <section className="lg:col-span-7 space-y-4">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="font-serif text-xl font-semibold text-[#153C30]">
                    Dépenses du pot commun
                  </h2>
                  <button
                    type="button"
                    onClick={openExpenseDrawer}
                    className="text-xs font-semibold text-[#1B4D3E] hover:underline cursor-pointer"
                  >
                    Ajouter une dépense
                  </button>
                </div>

                <div className="rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] divide-y divide-[#E6DFD2]">
                  {expenses.length === 0 ? (
                    <div className="px-4 py-8 text-center space-y-2">
                      <p className="text-sm text-[#6B655D]">
                        Aucune dépense enregistrée dans ce pot commun.
                      </p>
                      <button
                        type="button"
                        onClick={openExpenseDrawer}
                        className="text-xs font-semibold text-[#1B4D3E] hover:underline cursor-pointer"
                      >
                        Ajouter la première dépense
                      </button>
                    </div>
                  ) : (
                    expenses.map((exp) => {
                      const isSettlement = exp.entry_type === 'settlement';
                      const partIds = Array.isArray(exp.participant_ids) ? exp.participant_ids : [];
                      const partPrenoms = Array.isArray(exp.participants)
                        ? exp.participants.map((p) => p.prenom).filter(Boolean)
                        : [];
                      const isAll =
                        !isSettlement &&
                        participants.length > 0 &&
                        partIds.length === participants.length;
                      const isConfirmingDel = confirmDeleteId === exp.id;
                      const isDeleting = deletingId === exp.id;

                      return (
                        <div
                          key={exp.id}
                          className="px-4 py-3.5 flex items-center justify-between gap-4"
                        >
                          <div className="min-w-0">
                            <div
                              className={`text-sm truncate ${
                                isSettlement
                                  ? 'text-[#1B4D3E]'
                                  : 'font-medium text-[#1E1C1A]'
                              }`}
                            >
                              {isSettlement
                                ? `Remboursement effectué · ${exp.paid_by_prenom} → ${partPrenoms[0] || ''}`
                                : exp.title}
                            </div>
                            <div className="text-xs text-[#6B655D] mt-0.5 truncate">
                              {isSettlement
                                ? formatShortDate(exp.expense_date)
                                : `${formatShortDate(exp.expense_date)} · Payé par ${exp.paid_by_prenom} · Pour ${
                                    isAll ? 'tous' : partPrenoms.join(', ')
                                  }`}
                            </div>
                          </div>

                          <div className="flex items-center gap-3 shrink-0">
                            <span
                              className={`font-mono text-sm tabular-nums ${
                                isSettlement
                                  ? 'text-[#1B4D3E]'
                                  : 'font-medium text-[#1E1C1A]'
                              }`}
                            >
                              {formatEuro(exp.amount)}
                            </span>

                            {exp.can_delete &&
                              (isConfirmingDel ? (
                                <div className="flex items-center gap-1.5">
                                  <button
                                    type="button"
                                    disabled={isDeleting}
                                    onClick={() => handleDeleteEntry(exp.id)}
                                    className="px-2 py-0.5 rounded-[6px] bg-[#A8382B] text-[#FAF8F2] text-xs font-medium cursor-pointer disabled:opacity-50"
                                  >
                                    {isDeleting ? '…' : 'Supprimer'}
                                  </button>
                                  <button
                                    type="button"
                                    disabled={isDeleting}
                                    onClick={() => setConfirmDeleteId(null)}
                                    className="text-xs text-[#6B655D] hover:text-[#1E1C1A] cursor-pointer"
                                  >
                                    Non
                                  </button>
                                </div>
                              ) : (
                                <button
                                  type="button"
                                  onClick={() => setConfirmDeleteId(exp.id)}
                                  className="text-[#9B948A] hover:text-[#A8382B] transition-colors p-1 cursor-pointer"
                                  aria-label="Supprimer cette ligne"
                                  title="Supprimer"
                                >
                                  <span className="material-symbols-outlined text-[17px]">delete</span>
                                </button>
                              ))}
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>
              </section>
            </div>
          )}
        </>
      )}

      {/* ==================== TIROIR 2 ÉTAPES : NOUVEAU POT COMMUN (PORTAIL BODY) ==================== */}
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
                <div>
                  <h2 className="font-serif text-2xl font-semibold text-[#153C30]">
                    {createGroupStep === 1 ? 'Nouveau pot commun' : 'Confirmer la création'}
                  </h2>
                  <p className="text-xs text-[#6B655D] mt-0.5">
                    Étape {createGroupStep} sur 2
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setIsCreateGroupOpen(false)}
                  className="text-xs text-[#6B655D] hover:text-[#1E1C1A] cursor-pointer"
                >
                  Fermer · Échap
                </button>
              </div>

              {createGroupStep === 1 ? (
                <form
                  onSubmit={handleProceedToGroupConfirm}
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

                  {/* Personnes extérieures (1 lien unique par personne) */}
                  <div className="space-y-2">
                    <label
                      htmlFor="tricount-ext-guest-input"
                      className="block text-xs font-medium uppercase tracking-wider text-[#6B655D]"
                    >
                      Personnes extérieures (chacune aura son propre lien d’invitation)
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

                  {groupError && <p className="text-xs text-[#A8382B]">{groupError}</p>}

                  <div className="pt-3 border-t border-[#E6DFD2]">
                    <button
                      id="btn-tricount-group-next-confirm"
                      type="submit"
                      className="w-full py-2.5 rounded-[6px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-sm font-medium transition-colors cursor-pointer"
                    >
                      Créer
                    </button>
                  </div>
                </form>
              ) : (
                <div className="flex-1 overflow-y-auto px-6 py-5 space-y-5">
                  <div className="rounded-[10px] bg-white border border-[#D6CEBE] p-4 space-y-2.5 text-sm">
                    <div>
                      <span className="text-xs uppercase tracking-wider text-[#6B655D] block">
                        Pot commun
                      </span>
                      <span className="font-serif text-lg font-semibold text-[#153C30]">
                        {groupTitle.trim()}
                      </span>
                    </div>

                    {groupStayId && (
                      <div>
                        <span className="text-xs uppercase tracking-wider text-[#6B655D] block">
                          Séjour lié
                        </span>
                        <span className="text-[#1E1C1A]">
                          {availableReservations.find((r) => String(r.id) === String(groupStayId))?.label}
                        </span>
                      </div>
                    )}

                    <div>
                      <span className="text-xs uppercase tracking-wider text-[#6B655D] block">
                        Associés inclus ({selectedGroupMemberObjs.length})
                      </span>
                      <span className="text-[#1E1C1A]">
                        {selectedGroupMemberObjs.map((m) => m.prenom).join(', ') || 'Aucun'}
                      </span>
                    </div>

                    {groupExtGuests.length > 0 && (
                      <div>
                        <span className="text-xs uppercase tracking-wider text-[#6B655D] block">
                          Personnes extérieures ({groupExtGuests.length})
                        </span>
                        <span className="text-[#1E1C1A]">
                          {groupExtGuests.map((g) => g.name).join(', ')}
                        </span>
                      </div>
                    )}
                  </div>

                  {/* Avertissement explicite sur l'envoi d'e-mail (Directive Henri 26/12/2026) */}
                  <div className="rounded-[10px] bg-[#FBF4E4] border border-[#E5D09D] p-4 space-y-1.5 text-xs text-[#5B3D0B]">
                    <div className="font-semibold flex items-center gap-1.5 text-[#6E490D]">
                      <span className="material-symbols-outlined text-[17px]">mail</span>
                      <span>Envoi d’e-mail à la confirmation</span>
                    </div>
                    {membersToBeEmailed.length > 0 ? (
                      <p className="leading-relaxed">
                        En confirmant, un e-mail sera envoyé à{' '}
                        <strong>{membersToBeEmailed.map((m) => m.prenom).join(', ')}</strong> pour les
                        prévenir que ce Tricount est ouvert et les inviter à ajouter leurs dépenses.
                      </p>
                    ) : (
                      <p className="leading-relaxed">
                        Aucun autre associé ne sera notifié par e-mail pour cette création.
                      </p>
                    )}
                    {groupExtGuests.length > 0 && (
                      <p className="leading-relaxed pt-1">
                        Un lien d’invitation personnel et unique sera généré pour chaque personne
                        extérieure afin que vous puissiez le lui transmettre directement.
                      </p>
                    )}
                  </div>

                  {groupError && <p className="text-xs text-[#A8382B]">{groupError}</p>}

                  <div className="pt-3 border-t border-[#E6DFD2] flex flex-col gap-2">
                    <button
                      id="btn-tricount-group-confirm-submit"
                      type="button"
                      disabled={groupSaving}
                      onClick={handleConfirmCreateGroup}
                      className="w-full py-2.5 rounded-[6px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-sm font-medium transition-colors cursor-pointer disabled:opacity-50"
                    >
                      {groupSaving
                        ? 'Création en cours…'
                        : membersToBeEmailed.length > 0
                          ? 'Confirmer, créer et envoyer les e-mails'
                          : 'Confirmer et créer le pot commun'}
                    </button>
                    <button
                      type="button"
                      disabled={groupSaving}
                      onClick={() => setCreateGroupStep(1)}
                      className="w-full py-2 rounded-[6px] border border-[#D6CEBE] bg-white hover:bg-[#F2EFE7] text-xs font-medium text-[#535B55] cursor-pointer"
                    >
                      Retour et modifier
                    </button>
                  </div>
                </div>
              )}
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
