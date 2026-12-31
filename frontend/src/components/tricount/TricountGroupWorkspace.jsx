import React, { useState, useEffect, useMemo } from 'react';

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

/**
 * Espace principal d'un pot commun Tricount en 2 colonnes épurées (Carnet de Domaine) :
 * - Colonne gauche : « Mes dépenses » (saisie rapide en ligne + consultation transparente des dépenses des autres).
 * - Colonne droite : « Ce que je dois / Ce qu'on me doit » (virements personnels avec IBAN copiable, autres virements repliables, remboursements effectués et soldes nets).
 */
export default function TricountGroupWorkspace({
  group,
  myParticipantId = null,
  myPrenom = null,
  onQuickCreateExpense,
  onOpenAdvancedExpense,
  onMarkReimbursed,
  onConfirmSettlement,
  onDisputeSettlement,
  onMarkNotDoneYet,
  onDeleteExpense,
  onCopyText,
  copiedKey = null,
  settlingKey = null,
  confirmingId = null,
  disputingId = null,
  undoingId = null,
  deletingId = null,
}) {
  const participants = useMemo(
    () => (Array.isArray(group?.participants) ? group.participants : []),
    [group]
  );
  const settlements = useMemo(
    () => (Array.isArray(group?.settlements) ? group.settlements : []),
    [group]
  );
  const completedSettlements = useMemo(
    () => (Array.isArray(group?.completed_settlements) ? group.completed_settlements : []),
    [group]
  );
  const rawExpenses = useMemo(
    () => (Array.isArray(group?.expenses) ? group.expenses : []),
    [group]
  );

  // Dépenses réelles uniquement (les lignes de remboursement vivent dans « Remboursements effectués » à droite)
  const regularExpenses = useMemo(
    () => rawExpenses.filter((e) => e.entry_type !== 'settlement'),
    [rawExpenses]
  );

  const myParticipant = useMemo(() => {
    if (myParticipantId == null) return null;
    return participants.find((p) => Number(p.id) === Number(myParticipantId)) || null;
  }, [participants, myParticipantId]);

  const isParticipant = Boolean(myParticipant);
  const resolvedMyPrenom = myPrenom || myParticipant?.prenom || 'moi';

  const myExpenses = useMemo(() => {
    if (!isParticipant) return [];
    return regularExpenses.filter(
      (e) => Number(e.paid_by_participant_id) === Number(myParticipant.id)
    );
  }, [regularExpenses, isParticipant, myParticipant]);

  const otherExpenses = useMemo(() => {
    if (!isParticipant) return regularExpenses;
    return regularExpenses.filter(
      (e) => Number(e.paid_by_participant_id) !== Number(myParticipant.id)
    );
  }, [regularExpenses, isParticipant, myParticipant]);

  const myExpensesTotal = useMemo(
    () => myExpenses.reduce((acc, e) => acc + Number(e.amount || 0), 0),
    [myExpenses]
  );
  const otherExpensesTotal = useMemo(
    () => otherExpenses.reduce((acc, e) => acc + Number(e.amount || 0), 0),
    [otherExpenses]
  );

  // Onglet actif du journal gauche : choix manuel utilisateur sinon défaut intelligent
  const [manualTab, setManualTab] = useState(null);
  const [showOtherSettlements, setShowOtherSettlements] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState(null);

  // Formulaire rapide inline « Mes dépenses »
  const [quickTitle, setQuickTitle] = useState('');
  const [quickAmount, setQuickAmount] = useState('');
  const [quickSaving, setQuickSaving] = useState(false);
  const [quickError, setQuickError] = useState(null);

  useEffect(() => {
    setManualTab(null);
    setShowOtherSettlements(false);
    setConfirmDeleteId(null);
    setQuickError(null);
  }, [group?.id]);

  const activeExpenseTab = useMemo(() => {
    if (!isParticipant) return 'others';
    if (manualTab === 'mine' || manualTab === 'others') return manualTab;
    if (myExpenses.length === 0 && otherExpenses.length > 0) return 'others';
    return 'mine';
  }, [isParticipant, manualTab, myExpenses.length, otherExpenses.length]);

  const displayedExpenses = activeExpenseTab === 'mine' ? myExpenses : otherExpenses;
  const displayedTotal = activeExpenseTab === 'mine' ? myExpensesTotal : otherExpensesTotal;

  // Virements personnalisés (à droite)
  const mySettlements = useMemo(() => {
    if (!isParticipant) return settlements;
    return settlements
      .filter(
        (s) =>
          Number(s.from_participant_id) === Number(myParticipant.id) ||
          Number(s.to_participant_id) === Number(myParticipant.id)
      )
      .sort((a, b) => {
        // Ce que je dois en premier, puis ce qu'on me doit
        const aIsMineDebt = Number(a.from_participant_id) === Number(myParticipant.id) ? 0 : 1;
        const bIsMineDebt = Number(b.from_participant_id) === Number(myParticipant.id) ? 0 : 1;
        if (aIsMineDebt !== bIsMineDebt) return aIsMineDebt - bIsMineDebt;
        return Number(b.amount || 0) - Number(a.amount || 0);
      });
  }, [settlements, isParticipant, myParticipant]);

  const otherSettlements = useMemo(() => {
    if (!isParticipant) return [];
    return settlements.filter(
      (s) =>
        Number(s.from_participant_id) !== Number(myParticipant.id) &&
        Number(s.to_participant_id) !== Number(myParticipant.id)
    );
  }, [settlements, isParticipant, myParticipant]);

  const nonZeroParticipants = useMemo(
    () => participants.filter((p) => Math.abs(Number(p.net_balance || 0)) >= 0.01),
    [participants]
  );

  const myNetBalance = Number(
    group?.my_pending_net_balance ?? myParticipant?.net_balance ?? 0
  );

  const parsedQuickAmount = Number(String(quickAmount).replace(',', '.'));
  const hasValidQuickAmount =
    quickAmount.trim() !== '' && Number.isFinite(parsedQuickAmount) && parsedQuickAmount > 0;
  const quickSharePerPerson =
    hasValidQuickAmount && participants.length > 0
      ? parsedQuickAmount / participants.length
      : null;

  const handleQuickSubmit = async (e) => {
    e.preventDefault();
    if (!onQuickCreateExpense || !isParticipant) return;
    setQuickError(null);
    const cleanTitle = quickTitle.trim();
    if (!cleanTitle) {
      setQuickError('Indiquez un intitulé (ex. Courses, boulangerie).');
      return;
    }
    if (!hasValidQuickAmount) {
      setQuickError('Indiquez un montant valide supérieur à 0 €.');
      return;
    }
    try {
      setQuickSaving(true);
      await onQuickCreateExpense({
        title: cleanTitle,
        amount: Math.round(parsedQuickAmount * 100) / 100,
      });
      setQuickTitle('');
      setQuickAmount('');
      setManualTab('mine');
    } catch (err) {
      setQuickError(err?.message || "Erreur lors de l'enregistrement.");
    } finally {
      setQuickSaving(false);
    }
  };

  const renderSettlementCard = (s) => {
    const status = s.settlement_status || 'open';
    const key = s.entry_id
      ? `entry-${s.entry_id}`
      : `${s.from_participant_id}-${s.to_participant_id}`;
    const isMyDebt =
      isParticipant && Number(s.from_participant_id) === Number(myParticipant.id);
    const isOwedToMe =
      isParticipant && Number(s.to_participant_id) === Number(myParticipant.id);
    const isSettling = settlingKey === key;
    const isConfirming = s.entry_id != null && confirmingId === s.entry_id;
    const isDisputing = s.entry_id != null && disputingId === s.entry_id;
    const isUndoing = s.entry_id != null && undoingId === s.entry_id;
    const isCopied = copiedKey === key;
    const isAwaitingCreditor = status === 'awaiting_creditor';
    const isAwaitingDebtor = status === 'awaiting_debtor';

    const isLockedProvisional = Boolean(s.iban_locked_until_validated);
    const holderDisplay = s.to_iban_holder_name || s.to_name || s.to_prenom;

    let badgeText = isLockedProvisional ? 'Montant provisoire' : 'Pas encore fait';
    let badgeClass = 'bg-[#FBF4E4] border-[#E5D09D] text-[#6E490D]';
    if (isAwaitingCreditor) {
      badgeText = `${s.from_prenom} a indiqué avoir remboursé`;
      badgeClass = 'bg-[#E5EFE9] border-[#BBD2C5] text-[#153C30]';
    } else if (isAwaitingDebtor) {
      badgeText = `${s.to_prenom} a indiqué avoir reçu`;
      badgeClass = 'bg-[#E5EFE9] border-[#BBD2C5] text-[#153C30]';
    }

    return (
      <article
        key={key}
        className={`rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] p-4 space-y-3 ${
          isAwaitingCreditor && isOwedToMe
            ? 'border-l-[3px] border-l-[#9A6B19]'
            : isMyDebt
              ? 'border-l-[3px] border-l-[#1B4D3E]'
              : ''
        }`}
      >
        <div className="flex flex-wrap items-start justify-between gap-2">
          <p className="text-[15px] text-[#1E1C1A] leading-snug">
            {isMyDebt ? (
              <>
                <span className="font-semibold">Vous</span>
                <span className="text-[#6B655D]"> devez </span>
                <span className="font-mono font-semibold tabular-nums text-[#1E1C1A]">
                  {formatEuro(s.amount)}
                </span>
                <span className="text-[#6B655D]"> à </span>
                <span className="font-semibold">{s.to_prenom}</span>
              </>
            ) : isOwedToMe ? (
              <>
                <span className="font-semibold">{s.from_prenom}</span>
                <span className="text-[#6B655D]"> vous doit </span>
                <span className="font-mono font-semibold tabular-nums text-[#1E1C1A]">
                  {formatEuro(s.amount)}
                </span>
              </>
            ) : (
              <>
                <span className="font-semibold">{s.from_prenom}</span>
                <span className="text-[#6B655D]"> doit </span>
                <span className="font-mono font-semibold tabular-nums text-[#1E1C1A]">
                  {formatEuro(s.amount)}
                </span>
                <span className="text-[#6B655D]"> à </span>
                <span className="font-semibold">{s.to_prenom}</span>
              </>
            )}
          </p>
          <span
            className={`inline-flex items-center px-2 py-0.5 rounded-full border text-[11px] font-medium shrink-0 ${badgeClass}`}
          >
            {badgeText}
          </span>
        </div>

        {/* Bandeau d'alerte si le bénéficiaire a contesté un précédent « C'est fait » */}
        {status === 'open' && s.last_disputed_at && (
          <div className="rounded-[6px] bg-[#F8EAE5] border border-[#DFC0B7] px-3 py-2 text-xs text-[#6E2C22] flex items-center gap-2">
            <span className="material-symbols-outlined text-[16px] text-[#A8382B] shrink-0">
              error_outline
            </span>
            <span>
              {s.last_disputed_by_prenom || s.to_prenom} a indiqué ne pas avoir reçu ce remboursement.
            </span>
          </div>
        )}

        <div className="border-t border-[#E6DFD2] pt-2.5 space-y-1.5">
          {isLockedProvisional ? (
            <div className="text-xs text-[#7D5817] bg-[#FBF4E4]/75 border border-[#E5D09D]/80 rounded-[6px] px-2.5 py-2">
              IBAN masqué tant que tous les participants n’ont pas validé leurs dépenses.
            </div>
          ) : (
            <>
              <div className="text-xs text-[#6B655D]">
                {isOwedToMe
                  ? `IBAN communiqué (${holderDisplay})`
                  : `Envoyer ${formatEuro(s.amount)} à ${holderDisplay}`}
              </div>

              {s.has_to_iban ? (
                <div className="flex items-center justify-between gap-2 rounded-[6px] bg-[#EFECE2]/70 border border-[#DFD8C8] px-2.5 py-2">
                  <span className="font-mono text-xs sm:text-[13px] text-[#1E1C1A] tracking-wide select-all break-all">
                    {s.to_iban}
                  </span>
                  <button
                    type="button"
                    onClick={() => onCopyText?.(s.to_iban_compact || s.to_iban, key)}
                    className="px-2.5 py-1 rounded-[6px] bg-[#FAF8F2] hover:bg-[#DCECE3] border border-[#D6CEBE] text-xs font-medium text-[#1B4D3E] shrink-0 transition-colors cursor-pointer"
                  >
                    {isCopied ? 'Copié' : 'Copier'}
                  </button>
                </div>
              ) : (
                <div className="text-xs text-[#8C857B]">
                  {isOwedToMe
                    ? 'Renseignez votre IBAN ci-dessus pour faciliter le virement.'
                    : `IBAN non renseigné par ${s.to_prenom}`}
                </div>
              )}
            </>
          )}
        </div>

        {/* Actions selon l'état du flux de double confirmation souple */}
        {status === 'open' && s.can_mark_done && (
          <div className="pt-1 flex items-center justify-end">
            <button
              type="button"
              disabled={isSettling}
              onClick={() => onMarkReimbursed?.(s, key)}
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

        {isAwaitingCreditor && s.can_confirm && (
          <div className="pt-1 flex flex-wrap items-center justify-end gap-2">
            {s.can_dispute && onDisputeSettlement && (
              <button
                type="button"
                disabled={isDisputing || isConfirming}
                onClick={() => onDisputeSettlement(s)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[6px] bg-white hover:bg-[#F8EAE5] border border-[#DFC0B7] text-[#6E2C22] text-xs font-medium transition-colors cursor-pointer disabled:opacity-50"
              >
                <span className="material-symbols-outlined text-[15px]">cancel</span>
                <span>
                  {isDisputing ? 'Envoi…' : "Non, le remboursement n'a pas eu lieu"}
                </span>
              </button>
            )}
            {onConfirmSettlement && (
              <button
                type="button"
                disabled={isConfirming || isDisputing}
                onClick={() => onConfirmSettlement(s)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[6px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-xs font-semibold transition-colors cursor-pointer disabled:opacity-50"
              >
                <span className="material-symbols-outlined text-[16px]">check_circle</span>
                <span>
                  {isConfirming ? 'Confirmation…' : "Je confirme, c'est bien remboursé"}
                </span>
              </button>
            )}
          </div>
        )}

        {isAwaitingDebtor && s.can_confirm && (
          <div className="pt-1 flex flex-wrap items-center justify-end gap-2">
            {s.can_undo && onMarkNotDoneYet && (
              <button
                type="button"
                disabled={isUndoing || isConfirming}
                onClick={() => onMarkNotDoneYet(s.entry_id)}
                className="px-2.5 py-1.5 rounded-[6px] bg-white hover:bg-[#F8EAE5] border border-[#D6CEBE] text-xs font-medium text-[#6B655D] hover:text-[#6E2C22] transition-colors cursor-pointer disabled:opacity-50"
              >
                {isUndoing ? 'Annulation…' : 'Pas encore payé'}
              </button>
            )}
            {onConfirmSettlement && (
              <button
                type="button"
                disabled={isConfirming || isUndoing}
                onClick={() => onConfirmSettlement(s)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[6px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-xs font-semibold transition-colors cursor-pointer disabled:opacity-50"
              >
                <span className="material-symbols-outlined text-[16px]">check_circle</span>
                <span>{isConfirming ? 'Confirmation…' : "Je confirme, c'est fait"}</span>
              </button>
            )}
          </div>
        )}
      </article>
    );
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-7 items-start">
      {/* ==================== COLONNE GAUCHE : MES DÉPENSES & TRANSPARENCE ==================== */}
      <section className="lg:col-span-6 space-y-4">
        <div className="space-y-1">
          <div className="flex items-baseline justify-between gap-2">
            <h2 className="font-serif text-xl font-semibold text-[#153C30]">
              {isParticipant ? 'Mes dépenses' : 'Dépenses du pot commun'}
            </h2>
            {onOpenAdvancedExpense && (
              <button
                id="btn-add-tricount-expense"
                type="button"
                onClick={() =>
                  onOpenAdvancedExpense({
                    title: quickTitle.trim(),
                    amount: quickAmount.trim(),
                  })
                }
                className="text-xs font-medium text-[#1B4D3E] hover:underline cursor-pointer shrink-0"
              >
                Options avancées
              </button>
            )}
          </div>
          {isParticipant && (
            <p className="text-xs text-[#6B655D]">
              Ajoutez vos propres achats directement ici — le partage se recalcule aussitôt.
            </p>
          )}
        </div>

        {/* Formulaire rapide en ligne pour saisir ses propres dépenses */}
        {isParticipant && onQuickCreateExpense && (
          <form
            onSubmit={handleQuickSubmit}
            className="rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] p-3.5 space-y-2.5"
          >
            <div className="flex flex-col sm:flex-row gap-2">
              <label htmlFor="tricount-quick-title" className="sr-only">
                Intitulé de ma dépense
              </label>
              <input
                id="tricount-quick-title"
                type="text"
                value={quickTitle}
                onChange={(e) => {
                  setQuickTitle(e.target.value);
                  if (quickError) setQuickError(null);
                }}
                placeholder="Ex. Boulangerie, fromage, vin…"
                className="flex-1 min-w-0 px-3 py-2 rounded-[6px] border border-[#D6CEBE] bg-white text-sm text-[#1E1C1A] placeholder:text-[#A39C91] focus:outline-none focus:border-[#1B4D3E]"
              />
              <div className="flex gap-2">
                <label htmlFor="tricount-quick-amount" className="sr-only">
                  Montant en euros
                </label>
                <input
                  id="tricount-quick-amount"
                  type="number"
                  step="0.01"
                  min="0.01"
                  value={quickAmount}
                  onChange={(e) => {
                    setQuickAmount(e.target.value);
                    if (quickError) setQuickError(null);
                  }}
                  placeholder="0,00 €"
                  className="w-28 sm:w-28 px-3 py-2 rounded-[6px] border border-[#D6CEBE] bg-white font-mono text-sm text-[#1E1C1A] placeholder:text-[#A39C91] focus:outline-none focus:border-[#1B4D3E]"
                />
                <button
                  id="btn-tricount-quick-add"
                  type="submit"
                  disabled={quickSaving}
                  className="px-4 py-2 rounded-[6px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-sm font-medium transition-colors cursor-pointer disabled:opacity-50 shrink-0"
                >
                  {quickSaving ? 'Ajout…' : 'Ajouter'}
                </button>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-[11px] text-[#6B655D]">
              <span>
                Payé par <span className="font-medium text-[#1E1C1A]">{resolvedMyPrenom}</span> ·
                partagé entre les {participants.length} participants
                {quickSharePerPerson != null && (
                  <span className="font-mono text-[#1B4D3E] font-medium ml-1.5 tabular-nums">
                    ({formatEuro(quickSharePerPerson)} / pers.)
                  </span>
                )}
              </span>
              {onOpenAdvancedExpense && (
                <button
                  type="button"
                  onClick={() =>
                    onOpenAdvancedExpense({
                      title: quickTitle.trim(),
                      amount: quickAmount.trim(),
                    })
                  }
                  className="text-[#1B4D3E] hover:underline cursor-pointer"
                >
                  Part spécifique ou autre payeur ?
                </button>
              )}
            </div>

            {quickError && <p className="text-xs text-[#A8382B]">{quickError}</p>}
          </form>
        )}

        {/* Journal des dépenses avec onglets sobres : Mes dépenses / Dépenses des autres */}
        <div className="rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] overflow-hidden">
          {isParticipant && (
            <div className="flex items-center justify-between gap-2 px-4 border-b border-[#E6DFD2] bg-[#F5F1E8]/60">
              <div className="flex items-center gap-5" role="tablist" aria-label="Filtrer les dépenses">
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeExpenseTab === 'mine'}
                  onClick={() => setManualTab('mine')}
                  className={`py-2.5 text-xs transition-colors cursor-pointer border-b-2 -mb-px ${
                    activeExpenseTab === 'mine'
                      ? 'border-[#1B4D3E] text-[#153C30] font-semibold'
                      : 'border-transparent text-[#6B655D] hover:text-[#1E1C1A] font-medium'
                  }`}
                >
                  Mes dépenses ({myExpenses.length})
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeExpenseTab === 'others'}
                  onClick={() => setManualTab('others')}
                  className={`py-2.5 text-xs transition-colors cursor-pointer border-b-2 -mb-px ${
                    activeExpenseTab === 'others'
                      ? 'border-[#1B4D3E] text-[#153C30] font-semibold'
                      : 'border-transparent text-[#6B655D] hover:text-[#1E1C1A] font-medium'
                  }`}
                >
                  Dépenses des autres ({otherExpenses.length})
                </button>
              </div>
              <span className="font-mono text-xs text-[#535B55] tabular-nums shrink-0">
                {formatEuro(displayedTotal)}
              </span>
            </div>
          )}

          <div className="divide-y divide-[#E6DFD2]">
            {displayedExpenses.length === 0 ? (
              <div className="px-4 py-6 text-center space-y-1.5">
                <p className="text-sm text-[#6B655D]">
                  {activeExpenseTab === 'mine'
                    ? 'Vous n’avez pas encore saisi de dépense dans ce pot commun.'
                    : isParticipant
                      ? 'Aucune dépense saisie par les autres participants pour le moment.'
                      : 'Aucune dépense enregistrée dans ce pot commun.'}
                </p>
                {activeExpenseTab === 'mine' && otherExpenses.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setManualTab('others')}
                    className="text-xs font-medium text-[#1B4D3E] hover:underline cursor-pointer"
                  >
                    {otherExpenses.length === 1
                      ? `Consulter la dépense des autres (${formatEuro(otherExpensesTotal)})`
                      : `Consulter les ${otherExpenses.length} dépenses des autres (${formatEuro(otherExpensesTotal)})`}
                  </button>
                )}
              </div>
            ) : (
              displayedExpenses.map((exp) => {
                const partIds = Array.isArray(exp.participant_ids) ? exp.participant_ids : [];
                const partPrenoms = Array.isArray(exp.participants)
                  ? exp.participants.map((p) => p.prenom).filter(Boolean)
                  : [];
                const isAll =
                  participants.length > 0 && partIds.length === participants.length;
                const isConfirmingDel = confirmDeleteId === exp.id;
                const isDeleting = deletingId === exp.id;

                return (
                  <div
                    key={exp.id}
                    className="px-4 py-3.5 flex items-center justify-between gap-4"
                  >
                    <div className="min-w-0">
                      <div className="text-sm font-medium text-[#1E1C1A] truncate">
                        {exp.title}
                      </div>
                      <div className="text-xs text-[#6B655D] mt-0.5 truncate">
                        {formatShortDate(exp.expense_date)} · Payé par {exp.paid_by_prenom} · Pour{' '}
                        {isAll ? 'tous' : partPrenoms.join(', ')}
                        {exp.share_per_person ? ` (${formatEuro(exp.share_per_person)} / pers.)` : ''}
                      </div>
                    </div>

                    <div className="flex items-center gap-3 shrink-0">
                      <span className="font-mono text-sm font-medium tabular-nums text-[#1E1C1A]">
                        {formatEuro(exp.amount)}
                      </span>

                      {exp.can_delete &&
                        onDeleteExpense &&
                        (isConfirmingDel ? (
                          <div className="flex items-center gap-1.5">
                            <button
                              type="button"
                              disabled={isDeleting}
                              onClick={async () => {
                                await onDeleteExpense(exp.id);
                                setConfirmDeleteId(null);
                              }}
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
        </div>
      </section>

      {/* ==================== COLONNE DROITE : CE QUE JE DOIS / CE QU'ON ME DOIT ==================== */}
      <section className="lg:col-span-6 space-y-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="font-serif text-xl font-semibold text-[#153C30]">
            {isParticipant ? 'Ce que je dois / Ce qu’on me doit' : 'Qui doit à qui'}
          </h2>
          {isParticipant && (
            <span
              className={`font-mono text-xs font-semibold tabular-nums ${
                myNetBalance > 0.005
                  ? 'text-[#1B4D3E]'
                  : myNetBalance < -0.005
                    ? 'text-[#A8382B]'
                    : 'text-[#535B55]'
              }`}
            >
              {myNetBalance > 0.005
                ? `À recevoir : +${formatEuro(myNetBalance)}`
                : myNetBalance < -0.005
                  ? `À rembourser : ${formatEuro(Math.abs(myNetBalance))}`
                  : 'Compte équilibré'}
            </span>
          )}
        </div>

        {mySettlements.length === 0 ? (
          <div className="rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] px-4 py-5 text-sm text-[#535B55] flex items-center gap-2">
            <span className="material-symbols-outlined text-[19px] text-[#1B4D3E]">check_circle</span>
            <span>
              {settlements.length === 0
                ? 'Tout est équilibré sur ce pot commun.'
                : 'Aucun remboursement en attente vous concernant.'}
            </span>
          </div>
        ) : (
          <div className="space-y-3">{mySettlements.map(renderSettlementCard)}</div>
        )}

        {/* Autres virements du groupe (transparence repliable, sans encombrer la vue personnelle) */}
        {isParticipant && otherSettlements.length > 0 && (
          <div className="pt-2 border-t border-[#D6CEBE]/80 space-y-2.5">
            <button
              type="button"
              onClick={() => setShowOtherSettlements((v) => !v)}
              aria-expanded={showOtherSettlements}
              className="w-full flex items-center justify-between gap-2 py-1 text-xs font-medium uppercase tracking-wider text-[#6B655D] hover:text-[#153C30] transition-colors cursor-pointer"
            >
              <span>
                Autres virements du groupe ({otherSettlements.length})
              </span>
              <span className="material-symbols-outlined text-[18px]">
                {showOtherSettlements ? 'expand_less' : 'expand_more'}
              </span>
            </button>
            {showOtherSettlements && (
              <div className="space-y-3">{otherSettlements.map(renderSettlementCard)}</div>
            )}
          </div>
        )}

        {/* Remboursements marqués « C'est fait » avec bascule réversible « Pas encore fait » */}
        {completedSettlements.length > 0 && (
          <div className="pt-3 border-t border-[#D6CEBE]/80 space-y-2.5">
            <h3 className="text-xs font-medium uppercase tracking-wider text-[#6B655D]">
              Remboursements effectués ({completedSettlements.length})
            </h3>
            <div className="space-y-2">
              {completedSettlements.map((cs) => {
                const isUndoing = undoingId === cs.entry_id;
                const isFullyConfirmed = cs.is_fully_confirmed !== false;
                return (
                  <div
                    key={cs.entry_id}
                    className={`rounded-[10px] border px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 ${
                      isFullyConfirmed
                        ? 'bg-[#F4F8F4] border-[#C5D8CD]'
                        : 'bg-[#FBF8F0] border-[#E5D7B7]'
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5 text-sm text-[#153C30]">
                        <span
                          className={`material-symbols-outlined text-[16px] ${
                            isFullyConfirmed ? 'text-[#1B4D3E]' : 'text-[#9A6B19]'
                          }`}
                        >
                          {isFullyConfirmed ? 'check_circle' : 'schedule'}
                        </span>
                        <span className="font-semibold">{cs.from_prenom}</span>
                        <span className="text-[#535B55]">→</span>
                        <span className="font-semibold">{cs.to_prenom}</span>
                        <span className="font-mono text-xs font-semibold tabular-nums ml-1">
                          {formatEuro(cs.amount)}
                        </span>
                      </div>
                      <div className="text-[11px] text-[#535B55] mt-0.5">
                        {cs.status_label || "C'est fait"} · {formatShortDate(cs.expense_date)}
                      </div>
                    </div>

                    {cs.can_undo && onMarkNotDoneYet && (
                      <button
                        type="button"
                        disabled={isUndoing}
                        onClick={() => onMarkNotDoneYet(cs.entry_id)}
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

        {/* Soldes nets de l'ensemble du groupe */}
        {nonZeroParticipants.length > 0 && (
          <div className="pt-3 border-t border-[#D6CEBE]/80 space-y-2">
            <h3 className="text-xs font-medium uppercase tracking-wider text-[#6B655D]">
              Soldes nets du groupe
            </h3>
            <div className="rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] divide-y divide-[#E6DFD2]">
              {nonZeroParticipants.map((p) => {
                const bal = Number(p.net_balance || 0);
                const isMe = isParticipant && Number(p.id) === Number(myParticipant.id);
                return (
                  <div
                    key={p.id}
                    className={`px-3.5 py-2 flex items-center justify-between text-sm ${
                      isMe ? 'bg-[#F3F8F5]' : ''
                    }`}
                  >
                    <span className={isMe ? 'font-semibold text-[#153C30]' : 'text-[#1E1C1A]'}>
                      {p.prenom}
                      {isMe && <span className="text-xs font-normal text-[#535B55] ml-1">(vous)</span>}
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
    </div>
  );
}
