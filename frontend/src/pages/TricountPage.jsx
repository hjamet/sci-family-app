import React, { useState, useEffect, useCallback, useMemo } from 'react';
import {
  fetchTricount,
  createTricountExpense,
  createTricountSettlement,
  deleteTricountExpense,
  updateMyIban,
} from '../api';

function formatEuro(value) {
  const num = Number(value || 0);
  return new Intl.NumberFormat('fr-FR', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(num) + ' €';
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
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);

  // Mon IBAN
  const [isEditingIban, setIsEditingIban] = useState(false);
  const [ibanInput, setIbanInput] = useState('');
  const [ibanSaving, setIbanSaving] = useState(false);
  const [ibanError, setIbanError] = useState(null);

  // Copie IBAN
  const [copiedKey, setCopiedKey] = useState(null);

  // Confirmations en ligne (zéro window.confirm)
  const [confirmSettleKey, setConfirmSettleKey] = useState(null);
  const [settlingKey, setSettlingKey] = useState(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState(null);
  const [deletingId, setDeletingId] = useState(null);
  const [actionError, setActionError] = useState(null);

  // Tiroir éditorial Nouvelle dépense
  const [isDrawerOpen, setIsDrawerOpen] = useState(false);
  const [formTitle, setFormTitle] = useState('');
  const [formAmount, setFormAmount] = useState('');
  const [formDate, setFormDate] = useState(todayIsoDate);
  const [formPaidById, setFormPaidById] = useState(null);
  const [formParticipantIds, setFormParticipantIds] = useState([]);
  const [formSaving, setFormSaving] = useState(false);
  const [formError, setFormError] = useState(null);

  const loadData = useCallback(async () => {
    try {
      setLoadError(null);
      const res = await fetchTricount();
      setData(res);
      if (!isEditingIban) {
        setIbanInput(res?.active_member?.iban || '');
      }
    } catch (err) {
      setLoadError(err.message || 'Impossible de charger les comptes.');
    } finally {
      setLoading(false);
    }
  }, [isEditingIban]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  // Fermer le tiroir via Échap
  useEffect(() => {
    if (!isDrawerOpen) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') {
        setIsDrawerOpen(false);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [isDrawerOpen]);

  const members = useMemo(() => (Array.isArray(data?.members) ? data.members : []), [data]);
  const settlements = useMemo(() => (Array.isArray(data?.settlements) ? data.settlements : []), [data]);
  const expenses = useMemo(() => (Array.isArray(data?.expenses) ? data.expenses : []), [data]);
  const activeMember = data?.active_member || null;
  const activeMemberId = activeMember?.id ?? currentUser?.id ?? null;
  const isCoordinator = Boolean(activeMember?.is_coordinator || currentUser?.is_coordinator);

  const nonZeroMembers = useMemo(
    () => members.filter((m) => Math.abs(Number(m.net_balance || 0)) >= 0.01),
    [members]
  );

  const openExpenseDrawer = () => {
    setFormTitle('');
    setFormAmount('');
    setFormDate(todayIsoDate());
    const defaultPayer = activeMemberId || members[0]?.id || null;
    setFormPaidById(defaultPayer);
    setFormParticipantIds(members.map((m) => m.id));
    setFormError(null);
    setIsDrawerOpen(true);
  };

  const toggleParticipant = (memberId) => {
    setFormParticipantIds((prev) =>
      prev.includes(memberId) ? prev.filter((id) => id !== memberId) : [...prev, memberId]
    );
  };

  const handleToggleAllParticipants = () => {
    if (formParticipantIds.length === members.length) {
      setFormParticipantIds(formPaidById ? [formPaidById] : []);
    } else {
      setFormParticipantIds(members.map((m) => m.id));
    }
  };

  const parsedAmount = Number(String(formAmount).replace(',', '.'));
  const sharePerPerson =
    Number.isFinite(parsedAmount) && parsedAmount > 0 && formParticipantIds.length > 0
      ? parsedAmount / formParticipantIds.length
      : null;

  const handleCreateExpense = async (e) => {
    e.preventDefault();
    setFormError(null);
    const cleanTitle = formTitle.trim();
    if (!cleanTitle) {
      setFormError("Indiquez un intitulé.");
      return;
    }
    if (!Number.isFinite(parsedAmount) || parsedAmount <= 0) {
      setFormError("Indiquez un montant valide.");
      return;
    }
    if (!formPaidById) {
      setFormError("Sélectionnez qui a payé.");
      return;
    }
    if (formParticipantIds.length === 0) {
      setFormError("Sélectionnez au moins un participant.");
      return;
    }

    try {
      setFormSaving(true);
      const updated = await createTricountExpense({
        title: cleanTitle,
        amount: Math.round(parsedAmount * 100) / 100,
        paid_by_member_id: Number(formPaidById),
        participant_ids: formParticipantIds.map(Number),
        expense_date: formDate || todayIsoDate(),
      });
      setData(updated?.state || updated);
      setIsDrawerOpen(false);
    } catch (err) {
      setFormError(err.message || "Erreur lors de l'enregistrement.");
    } finally {
      setFormSaving(false);
    }
  };

  const handleSaveIban = async (e) => {
    e.preventDefault();
    setIbanError(null);
    try {
      setIbanSaving(true);
      const updated = await updateMyIban(ibanInput.trim());
      const nextState = updated?.state || updated;
      setData(nextState);
      setIbanInput(nextState?.active_member?.iban || '');
      setIsEditingIban(false);
    } catch (err) {
      setIbanError(err.message || "IBAN invalide.");
    } finally {
      setIbanSaving(false);
    }
  };

  const handleCopyIban = async (ibanCompact, key) => {
    if (!ibanCompact) return;
    try {
      await navigator.clipboard.writeText(ibanCompact);
      setCopiedKey(key);
      setTimeout(() => {
        setCopiedKey((prev) => (prev === key ? null : prev));
      }, 2000);
    } catch {
      setActionError("Impossible de copier dans le presse-papiers.");
    }
  };

  const handleConfirmSettlement = async (settlement, key) => {
    setActionError(null);
    try {
      setSettlingKey(key);
      const updated = await createTricountSettlement({
        from_member_id: settlement.from_member_id,
        to_member_id: settlement.to_member_id,
        amount: settlement.amount,
      });
      setData(updated?.state || updated);
      setConfirmSettleKey(null);
    } catch (err) {
      setActionError(err.message || "Erreur lors de l'enregistrement du remboursement.");
    } finally {
      setSettlingKey(null);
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
      setActionError(err.message || "Erreur lors de la suppression.");
    } finally {
      setDeletingId(null);
    }
  };

  const savedIban = activeMember?.iban || null;
  const showIbanForm = isEditingIban || !savedIban;

  return (
    <div className="min-h-[calc(100vh-4.5rem)] bg-[#EFECE2] text-[#1E1C1A]">
      <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-8 sm:py-10 space-y-8">
        {/* En-tête sobre */}
        <header className="flex items-end justify-between gap-4 border-b border-[#D6CEBE] pb-5">
          <h1 className="font-serif text-3xl sm:text-4xl font-semibold tracking-tight text-[#1E1C1A]">
            Comptes
          </h1>
          <button
            type="button"
            onClick={openExpenseDrawer}
            disabled={loading || members.length === 0}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-[6px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-sm font-medium transition-colors cursor-pointer disabled:opacity-45"
          >
            <span className="material-symbols-outlined text-[18px]">add</span>
            <span>Nouvelle dépense</span>
          </button>
        </header>

        {loadError && (
          <div className="px-4 py-3 rounded-[6px] border border-[#A93B2A]/40 bg-[#FAF8F2] text-sm text-[#A93B2A]">
            {loadError}
          </div>
        )}

        {actionError && (
          <div className="px-4 py-3 rounded-[6px] border border-[#A93B2A]/40 bg-[#FAF8F2] text-sm text-[#A93B2A] flex items-center justify-between gap-3">
            <span>{actionError}</span>
            <button
              type="button"
              onClick={() => setActionError(null)}
              className="text-xs underline cursor-pointer"
            >
              Fermer
            </button>
          </div>
        )}

        {/* Barre Mon IBAN compacte */}
        {!loading && activeMember && (
          <section className="rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] px-4 py-3">
            {!showIbanForm ? (
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 min-w-0">
                  <span className="text-xs font-medium uppercase tracking-wider text-[#6B655D]">
                    Mon IBAN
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
                  className="text-xs font-medium text-[#1B4D3E] hover:underline cursor-pointer shrink-0"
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
                    Mon IBAN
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
                {ibanError && (
                  <p className="text-xs text-[#A93B2A]">{ibanError}</p>
                )}
              </form>
            )}
          </section>
        )}

        {/* Contenu principal : Qui doit à qui + Dépenses */}
        {loading ? (
          <div className="py-12 text-sm text-[#6B655D]">Chargement…</div>
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
            {/* Colonne gauche : Qui doit à qui */}
            <section className="lg:col-span-5 space-y-4">
              <h2 className="font-serif text-xl font-semibold text-[#1E1C1A]">
                Qui doit à qui
              </h2>

              {settlements.length === 0 ? (
                <div className="rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] px-4 py-5 text-sm text-[#6B655D]">
                  Tout est équilibré.
                </div>
              ) : (
                <div className="space-y-3">
                  {settlements.map((s) => {
                    const key = `${s.from_member_id}-${s.to_member_id}`;
                    const isMyDebt = activeMemberId != null && Number(s.from_member_id) === Number(activeMemberId);
                    const canMarkSettled =
                      isCoordinator ||
                      isMyDebt ||
                      (activeMemberId != null && Number(s.to_member_id) === Number(activeMemberId));
                    const isConfirming = confirmSettleKey === key;
                    const isSettling = settlingKey === key;
                    const isCopied = copiedKey === key;

                    return (
                      <article
                        key={key}
                        className={`rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] p-4 space-y-3 ${
                          isMyDebt ? 'border-l-[3px] border-l-[#1B4D3E]' : ''
                        }`}
                      >
                        <div className="flex items-baseline justify-between gap-2">
                          <p className="text-[15px] text-[#1E1C1A]">
                            <span className="font-semibold">{s.from_prenom}</span>
                            <span className="text-[#6B655D]"> doit </span>
                            <span className="font-mono font-semibold tabular-nums text-[#1E1C1A]">
                              {formatEuro(s.amount)}
                            </span>
                            <span className="text-[#6B655D]"> à </span>
                            <span className="font-semibold">{s.to_prenom}</span>
                          </p>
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
                                onClick={() => handleCopyIban(s.to_iban_compact || s.to_iban, key)}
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

                        {canMarkSettled && (
                          <div className="pt-0.5 flex items-center justify-end gap-2">
                            {!isConfirming ? (
                              <button
                                type="button"
                                onClick={() => setConfirmSettleKey(key)}
                                className="text-xs font-medium text-[#1B4D3E] hover:underline cursor-pointer"
                              >
                                Marquer remboursé
                              </button>
                            ) : (
                              <>
                                <button
                                  type="button"
                                  disabled={isSettling}
                                  onClick={() => handleConfirmSettlement(s, key)}
                                  className="px-2.5 py-1 rounded-[6px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-xs font-medium cursor-pointer disabled:opacity-50"
                                >
                                  {isSettling ? 'Validation…' : 'Confirmer'}
                                </button>
                                <button
                                  type="button"
                                  disabled={isSettling}
                                  onClick={() => setConfirmSettleKey(null)}
                                  className="px-2 py-1 text-xs text-[#6B655D] hover:text-[#1E1C1A] cursor-pointer"
                                >
                                  Annuler
                                </button>
                              </>
                            )}
                          </div>
                        )}
                      </article>
                    );
                  })}
                </div>
              )}

              {/* Soldes nets (affichés uniquement lorsqu'il y a des écarts) */}
              {nonZeroMembers.length > 0 && (
                <div className="pt-3 border-t border-[#D6CEBE]/80 space-y-2">
                  <h3 className="text-xs font-medium uppercase tracking-wider text-[#6B655D]">
                    Soldes
                  </h3>
                  <div className="rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] divide-y divide-[#E6DFD2]">
                    {nonZeroMembers.map((m) => {
                      const bal = Number(m.net_balance || 0);
                      return (
                        <div
                          key={m.id}
                          className="px-3.5 py-2 flex items-center justify-between text-sm"
                        >
                          <span className="text-[#1E1C1A]">{m.prenom}</span>
                          <span
                            className={`font-mono text-xs font-medium tabular-nums ${
                              bal > 0 ? 'text-[#1B4D3E]' : 'text-[#A93B2A]'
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
              <h2 className="font-serif text-xl font-semibold text-[#1E1C1A]">
                Dépenses
              </h2>

              <div className="rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] divide-y divide-[#E6DFD2]">
                {expenses.length === 0 ? (
                  <div className="px-4 py-6 text-sm text-[#6B655D]">
                    Aucune dépense enregistrée.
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
                      members.length > 0 &&
                      partIds.length === members.length;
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
                                ? 'text-[#6B655D]'
                                : 'font-medium text-[#1E1C1A]'
                            }`}
                          >
                            {isSettlement
                              ? `Remboursement · ${exp.paid_by_prenom} → ${partPrenoms[0] || ''}`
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
                                ? 'text-[#6B655D]'
                                : 'font-medium text-[#1E1C1A]'
                            }`}
                          >
                            {formatEuro(exp.amount)}
                          </span>

                          {exp.can_delete && (
                            isConfirmingDel ? (
                              <div className="flex items-center gap-1.5">
                                <button
                                  type="button"
                                  disabled={isDeleting}
                                  onClick={() => handleDeleteEntry(exp.id)}
                                  className="px-2 py-0.5 rounded-[6px] bg-[#A93B2A] text-[#FAF8F2] text-xs font-medium cursor-pointer disabled:opacity-50"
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
                                className="text-[#9B948A] hover:text-[#A93B2A] transition-colors p-1 cursor-pointer"
                                aria-label="Supprimer cette ligne"
                                title="Supprimer"
                              >
                                <span className="material-symbols-outlined text-[17px]">delete</span>
                              </button>
                            )
                          )}
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            </section>
          </div>
        )}
      </div>

      {/* Tiroir latéral éditorial : Nouvelle dépense */}
      {isDrawerOpen && (
        <div
          className="fixed inset-0 z-[70] flex justify-end bg-[#1E1C1A]/25"
          onClick={(e) => {
            if (e.target === e.currentTarget) setIsDrawerOpen(false);
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Nouvelle dépense"
            className="w-full max-w-md bg-[#FAF8F2] border-l border-[#D6CEBE] h-full flex flex-col"
          >
            <div className="px-6 pt-5 pb-4 border-b border-[#E6DFD2] flex items-center justify-between">
              <h2 className="font-serif text-2xl font-semibold text-[#1E1C1A]">
                Nouvelle dépense
              </h2>
              <button
                type="button"
                onClick={() => setIsDrawerOpen(false)}
                className="text-xs text-[#6B655D] hover:text-[#1E1C1A] cursor-pointer"
              >
                Fermer · Échap
              </button>
            </div>

            <form onSubmit={handleCreateExpense} className="flex-1 overflow-y-auto px-6 py-5 space-y-5">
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
                  placeholder="Courses, boulangerie, bois…"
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
                  {members.map((m) => {
                    const selected = Number(formPaidById) === Number(m.id);
                    return (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => setFormPaidById(m.id)}
                        className={`px-3 py-1.5 rounded-[6px] text-xs font-medium border transition-colors cursor-pointer ${
                          selected
                            ? 'bg-[#1B4D3E] text-[#FAF8F2] border-[#1B4D3E]'
                            : 'bg-[#EFECE2] text-[#1E1C1A] border-[#D6CEBE] hover:border-[#1B4D3E]/50'
                        }`}
                      >
                        {m.prenom}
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
                      onClick={handleToggleAllParticipants}
                      className="text-xs font-medium text-[#1B4D3E] hover:underline cursor-pointer"
                    >
                      {formParticipantIds.length === members.length ? 'Moi seul' : 'Tous'}
                    </button>
                  </div>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {members.map((m) => {
                    const checked = formParticipantIds.includes(m.id);
                    return (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => toggleParticipant(m.id)}
                        className={`px-3 py-1.5 rounded-[6px] text-xs font-medium border transition-colors cursor-pointer ${
                          checked
                            ? 'bg-[#DCECE3] text-[#153C30] border-[#1B4D3E]/40'
                            : 'bg-[#FAF8F2] text-[#6B655D] border-[#D6CEBE] hover:border-[#1B4D3E]/40'
                        }`}
                      >
                        {m.prenom}
                      </button>
                    );
                  })}
                </div>
              </div>

              {formError && (
                <p className="text-xs text-[#A93B2A]">{formError}</p>
              )}

              <div className="pt-3 border-t border-[#E6DFD2]">
                <button
                  type="submit"
                  disabled={formSaving}
                  className="w-full py-2.5 rounded-[6px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-sm font-medium transition-colors cursor-pointer disabled:opacity-50"
                >
                  {formSaving ? 'Enregistrement…' : 'Enregistrer'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
