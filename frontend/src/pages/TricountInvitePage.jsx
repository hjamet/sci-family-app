import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { createPortal } from 'react-dom';
import { useParams } from 'react-router-dom';
import PageHeroBanner, { HeroActionButton } from '../components/common/PageHeroBanner';
import {
  fetchTricountInvite,
  createTricountInviteExpense,
  createTricountInviteSettlement,
  deleteTricountInviteExpense,
  updateTricountInviteIban,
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

export default function TricountInvitePage() {
  const { token } = useParams();
  const [view, setView] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [actionError, setActionError] = useState(null);

  // IBAN de l'invité extérieur
  const [isEditingIban, setIsEditingIban] = useState(false);
  const [ibanInput, setIbanInput] = useState('');
  const [ibanSaving, setIbanSaving] = useState(false);
  const [ibanError, setIbanError] = useState(null);

  const [copiedKey, setCopiedKey] = useState(null);
  const [settlingKey, setSettlingKey] = useState(null);
  const [undoingId, setUndoingId] = useState(null);
  const [deletingId, setDeletingId] = useState(null);

  // Tiroir Nouvelle dépense
  const [isExpenseOpen, setIsExpenseOpen] = useState(false);
  const [formTitle, setFormTitle] = useState('');
  const [formAmount, setFormAmount] = useState('');
  const [formDate, setFormDate] = useState(todayIsoDate);
  const [formPaidByPartId, setFormPaidByPartId] = useState(null);
  const [formParticipantIds, setFormParticipantIds] = useState([]);
  const [formSaving, setFormSaving] = useState(false);
  const [formError, setFormError] = useState(null);

  const loadInvite = useCallback(async () => {
    try {
      setLoadError(null);
      const res = await fetchTricountInvite(token);
      setView(res);
      if (!isEditingIban) {
        setIbanInput(res?.guest?.iban || '');
      }
    } catch (err) {
      setLoadError(err.message || "Ce lien d'invitation est invalide ou a expiré.");
    } finally {
      setLoading(false);
    }
  }, [token, isEditingIban]);

  useEffect(() => {
    loadInvite();
  }, [loadInvite]);

  const guest = view?.guest || null;
  const group = view?.group || null;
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
  const expenses = useMemo(
    () => (Array.isArray(group?.expenses) ? group.expenses : []),
    [group]
  );

  const handleCopy = async (text, key) => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey((prev) => (prev === key ? null : prev)), 2000);
    } catch {
      setActionError('Impossible de copier dans le presse-papiers.');
    }
  };

  const handleSaveIban = async (e) => {
    e.preventDefault();
    setIbanError(null);
    try {
      setIbanSaving(true);
      const res = await updateTricountInviteIban(token, ibanInput.trim());
      if (res?.view) setView(res.view);
      setIbanInput(res?.iban || '');
      setIsEditingIban(false);
    } catch (err) {
      setIbanError(err.message || 'IBAN invalide.');
    } finally {
      setIbanSaving(false);
    }
  };

  const openExpenseDrawer = () => {
    setFormTitle('');
    setFormAmount('');
    setFormDate(todayIsoDate());
    setFormPaidByPartId(guest?.id || participants[0]?.id || null);
    setFormParticipantIds(participants.map((p) => p.id));
    setFormError(null);
    setIsExpenseOpen(true);
  };

  const handleCreateExpense = async (e) => {
    e.preventDefault();
    setFormError(null);
    const parsedAmt = Number(String(formAmount).replace(',', '.'));
    if (!formTitle.trim() || !Number.isFinite(parsedAmt) || parsedAmt <= 0 || formParticipantIds.length === 0) {
      setFormError('Renseignez un intitulé, un montant positif et au moins un participant.');
      return;
    }
    try {
      setFormSaving(true);
      const res = await createTricountInviteExpense(token, {
        title: formTitle.trim(),
        amount: Math.round(parsedAmt * 100) / 100,
        paid_by_participant_id: Number(formPaidByPartId || guest?.id),
        participant_ids: formParticipantIds.map(Number),
        expense_date: formDate || todayIsoDate(),
      });
      if (res?.view) setView(res.view);
      setIsExpenseOpen(false);
    } catch (err) {
      setFormError(err.message || "Erreur lors de l'enregistrement.");
    } finally {
      setFormSaving(false);
    }
  };

  const handleMarkReimbursed = async (s, key) => {
    setActionError(null);
    try {
      setSettlingKey(key);
      const res = await createTricountInviteSettlement(token, {
        from_participant_id: s.from_participant_id,
        to_participant_id: s.to_participant_id,
        amount: s.amount,
      });
      if (res?.view) setView(res.view);
    } catch (err) {
      setActionError(err.message || 'Erreur lors de la validation.');
    } finally {
      setSettlingKey(null);
    }
  };

  const handleUndoOrDelete = async (entryId, isUndo = false) => {
    setActionError(null);
    try {
      if (isUndo) setUndoingId(entryId);
      else setDeletingId(entryId);
      const res = await deleteTricountInviteExpense(token, entryId);
      if (res?.view) setView(res.view);
    } catch (err) {
      setActionError(err.message || 'Impossible de modifier cette ligne.');
    } finally {
      setUndoingId(null);
      setDeletingId(null);
    }
  };

  const savedIban = guest?.iban || null;
  const showIbanForm = isEditingIban || !savedIban;

  return (
    <div className="min-h-screen bg-[#F6F2EA] text-[#1C2320] font-sans">
      <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-6 sm:py-10 space-y-6">
        {loading ? (
          <div className="py-16 text-center text-sm text-[#535B55]">
            Chargement de votre invitation Tricount…
          </div>
        ) : loadError || !group || !guest ? (
          <div className="rounded-xl bg-[#FAF8F2] border border-[#DFC0B7] p-8 text-center space-y-2">
            <h1 className="font-serif text-2xl font-semibold text-[#6E2C22]">
              Lien d’invitation introuvable
            </h1>
            <p className="text-sm text-[#535B55]">{loadError}</p>
          </div>
        ) : (
          <>
            <PageHeroBanner
              tone="tricount"
              eyebrow={`Domaine d’Hellenvilliers · Invitation personnelle pour ${guest.prenom}`}
              eyebrowIcon="account_balance_wallet"
              title={group.title}
              subtitle={
                group.reservation_label
                  ? `Pot commun lié au séjour (${group.reservation_label}) · Ajoutez vos dépenses partagées et consultez l'équilibre du groupe.`
                  : "Ajoutez vos dépenses partagées et consultez l'équilibre du pot commun."
              }
              actions={
                <HeroActionButton
                  icon="add_circle"
                  label="Ajouter une dépense"
                  variant="sage"
                  onClick={openExpenseDrawer}
                />
              }
            />

            {actionError && (
              <div className="px-4 py-3 rounded-xl border border-[#A8382B]/40 bg-[#F8EAE5] text-sm text-[#6E2C22] flex items-center justify-between gap-3">
                <span>{actionError}</span>
                <button
                  type="button"
                  onClick={() => setActionError(null)}
                  className="text-xs font-semibold underline cursor-pointer"
                >
                  Fermer
                </button>
              </div>
            )}

            {/* Mon IBAN (invité) */}
            <section className="rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] px-4 py-3">
              {!showIbanForm ? (
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 min-w-0">
                    <span className="text-xs font-medium uppercase tracking-wider text-[#6B655D]">
                      Mon IBAN ({guest.prenom})
                    </span>
                    <span className="font-mono text-sm text-[#1E1C1A] select-all break-all">
                      {savedIban}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setIbanInput(savedIban || '');
                      setIsEditingIban(true);
                    }}
                    className="text-xs font-semibold text-[#1B4D3E] hover:underline cursor-pointer"
                  >
                    Modifier
                  </button>
                </div>
              ) : (
                <form onSubmit={handleSaveIban} className="space-y-2">
                  <div className="flex flex-col sm:flex-row sm:items-center gap-2.5">
                    <label className="text-xs font-medium uppercase tracking-wider text-[#6B655D] shrink-0">
                      Mon IBAN ({guest.prenom})
                    </label>
                    <input
                      type="text"
                      value={ibanInput}
                      onChange={(e) => {
                        setIbanInput(e.target.value);
                        if (ibanError) setIbanError(null);
                      }}
                      placeholder="Optionnel : FR76 … (pour recevoir vos remboursements)"
                      className="flex-1 min-w-0 px-3 py-1.5 rounded-[6px] border border-[#D6CEBE] bg-white font-mono text-sm text-[#1E1C1A] focus:outline-none focus:border-[#1B4D3E]"
                    />
                    <div className="flex items-center gap-2 shrink-0">
                      <button
                        type="submit"
                        disabled={ibanSaving}
                        className="px-3.5 py-1.5 rounded-[6px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-xs font-medium cursor-pointer disabled:opacity-50"
                      >
                        {ibanSaving ? 'Enregistrement…' : 'Enregistrer'}
                      </button>
                      {savedIban && (
                        <button
                          type="button"
                          onClick={() => setIsEditingIban(false)}
                          className="text-xs text-[#6B655D] cursor-pointer"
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

            {/* Qui doit à qui + Dépenses */}
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-7 items-start">
              <section className="lg:col-span-5 space-y-4">
                <h2 className="font-serif text-xl font-semibold text-[#153C30]">
                  Qui doit à qui
                </h2>

                {settlements.length === 0 ? (
                  <div className="rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] px-4 py-5 text-sm text-[#535B55]">
                    Tout est équilibré.
                  </div>
                ) : (
                  <div className="space-y-3">
                    {settlements.map((s) => {
                      const key = `${s.from_participant_id}-${s.to_participant_id}`;
                      const isMine = s.from_participant_id === guest.id || s.to_participant_id === guest.id;
                      const isSettling = settlingKey === key;
                      return (
                        <article
                          key={key}
                          className={`rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] p-4 space-y-3 ${
                            s.from_participant_id === guest.id ? 'border-l-[3px] border-l-[#1B4D3E]' : ''
                          }`}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <p className="text-[15px] text-[#1E1C1A]">
                              <span className="font-semibold">{s.from_prenom}</span>
                              <span className="text-[#6B655D]"> doit </span>
                              <span className="font-mono font-semibold tabular-nums">{formatEuro(s.amount)}</span>
                              <span className="text-[#6B655D]"> à </span>
                              <span className="font-semibold">{s.to_prenom}</span>
                            </p>
                            <span className="px-2 py-0.5 rounded-full bg-[#FBF4E4] border border-[#E5D09D] text-[#6E490D] text-[11px] font-medium shrink-0">
                              Pas encore fait
                            </span>
                          </div>

                          {s.has_to_iban ? (
                            <div className="flex items-center justify-between gap-2 rounded-[6px] bg-[#EFECE2]/70 border border-[#DFD8C8] px-2.5 py-2">
                              <span className="font-mono text-xs text-[#1E1C1A] select-all break-all">
                                {s.to_iban}
                              </span>
                              <button
                                type="button"
                                onClick={() => handleCopy(s.to_iban_compact || s.to_iban, key)}
                                className="px-2.5 py-1 rounded-[6px] bg-[#FAF8F2] hover:bg-[#DCECE3] border border-[#D6CEBE] text-xs font-medium text-[#1B4D3E] shrink-0 cursor-pointer"
                              >
                                {copiedKey === key ? 'Copié' : 'Copier'}
                              </button>
                            </div>
                          ) : (
                            <div className="text-xs text-[#8C857B]">
                              IBAN non renseigné par {s.to_prenom}
                            </div>
                          )}

                          {isMine && (
                            <div className="pt-1 flex justify-end">
                              <button
                                type="button"
                                disabled={isSettling}
                                onClick={() => handleMarkReimbursed(s, key)}
                                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[6px] bg-[#E5EFE9] hover:bg-[#D4E6DC] border border-[#BBD2C5] text-[#153C30] text-xs font-semibold cursor-pointer disabled:opacity-50"
                              >
                                <span className="material-symbols-outlined text-[16px]">check_circle</span>
                                <span>{isSettling ? 'Enregistrement…' : "C'est fait, c'est remboursé"}</span>
                              </button>
                            </div>
                          )}
                        </article>
                      );
                    })}
                  </div>
                )}

                {completedSettlements.length > 0 && (
                  <div className="pt-3 border-t border-[#D6CEBE]/80 space-y-2">
                    <h3 className="text-xs font-medium uppercase tracking-wider text-[#6B655D]">
                      Remboursements effectués
                    </h3>
                    {completedSettlements.map((cs) => (
                      <div
                        key={cs.entry_id}
                        className="rounded-[10px] bg-[#F4F8F4] border border-[#C5D8CD] px-3.5 py-2.5 flex items-center justify-between gap-2"
                      >
                        <div className="text-sm text-[#153C30]">
                          <span className="font-semibold">{cs.from_prenom}</span> →{' '}
                          <span className="font-semibold">{cs.to_prenom}</span> ·{' '}
                          <span className="font-mono text-xs font-semibold">{formatEuro(cs.amount)}</span>
                          <span className="block text-[11px] text-[#535B55]">C&apos;est fait</span>
                        </div>
                        {cs.can_undo && (
                          <button
                            type="button"
                            disabled={undoingId === cs.entry_id}
                            onClick={() => handleUndoOrDelete(cs.entry_id, true)}
                            className="px-2.5 py-1 rounded-[6px] bg-white border border-[#D6CEBE] text-[11px] text-[#6B655D] hover:text-[#6E2C22] cursor-pointer"
                          >
                            Pas encore fait
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </section>

              <section className="lg:col-span-7 space-y-4">
                <h2 className="font-serif text-xl font-semibold text-[#153C30]">
                  Dépenses ({formatEuro(group.total_expenses)})
                </h2>
                <div className="rounded-[10px] bg-[#FAF8F2] border border-[#D6CEBE] divide-y divide-[#E6DFD2]">
                  {expenses.length === 0 ? (
                    <div className="px-4 py-6 text-sm text-[#6B655D]">
                      Aucune dépense enregistrée pour le moment.
                    </div>
                  ) : (
                    expenses.map((exp) => (
                      <div key={exp.id} className="px-4 py-3.5 flex items-center justify-between gap-4">
                        <div className="min-w-0">
                          <div className="text-sm font-medium text-[#1E1C1A] truncate">
                            {exp.entry_type === 'settlement'
                              ? `Remboursement effectué · ${exp.paid_by_prenom} → ${(exp.participants || [])[0]?.prenom || ''}`
                              : exp.title}
                          </div>
                          <div className="text-xs text-[#6B655D] mt-0.5 truncate">
                            {formatShortDate(exp.expense_date)} · Payé par {exp.paid_by_prenom}
                          </div>
                        </div>
                        <div className="flex items-center gap-3 shrink-0">
                          <span className="font-mono text-sm tabular-nums text-[#1E1C1A]">
                            {formatEuro(exp.amount)}
                          </span>
                          {exp.can_delete && (
                            <button
                              type="button"
                              disabled={deletingId === exp.id}
                              onClick={() => handleUndoOrDelete(exp.id, false)}
                              className="text-[#9B948A] hover:text-[#A8382B] p-1 cursor-pointer"
                              title="Supprimer"
                            >
                              <span className="material-symbols-outlined text-[17px]">delete</span>
                            </button>
                          )}
                        </div>
                      </div>
                    ))
                  )}
                </div>
              </section>
            </div>
          </>
        )}
      </div>

      {/* Tiroir Nouvelle dépense (invité extérieur) */}
      {isExpenseOpen &&
        group &&
        createPortal(
          <div
            className="fixed inset-0 z-[70] flex justify-end bg-[#1E1C1A]/35 backdrop-blur-[1px]"
            onClick={(e) => {
              if (e.target === e.currentTarget) setIsExpenseOpen(false);
            }}
          >
            <div className="w-full max-w-md bg-[#FAF8F2] border-l border-[#D6CEBE] h-full flex flex-col shadow-2xl">
            <div className="px-6 pt-5 pb-4 border-b border-[#E6DFD2] flex items-center justify-between">
              <h2 className="font-serif text-2xl font-semibold text-[#153C30]">
                Nouvelle dépense
              </h2>
              <button
                type="button"
                onClick={() => setIsExpenseOpen(false)}
                className="text-xs text-[#6B655D] cursor-pointer"
              >
                Fermer
              </button>
            </div>
            <form onSubmit={handleCreateExpense} className="flex-1 overflow-y-auto px-6 py-5 space-y-5">
              <div>
                <label className="block text-xs font-medium uppercase tracking-wider text-[#6B655D] mb-1.5">
                  Intitulé
                </label>
                <input
                  type="text"
                  required
                  value={formTitle}
                  onChange={(e) => setFormTitle(e.target.value)}
                  placeholder="Courses, boulangerie…"
                  className="w-full px-3 py-2 rounded-[6px] border border-[#D6CEBE] bg-white text-sm"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium uppercase tracking-wider text-[#6B655D] mb-1.5">
                    Montant (€)
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    required
                    value={formAmount}
                    onChange={(e) => setFormAmount(e.target.value)}
                    placeholder="0,00"
                    className="w-full px-3 py-2 rounded-[6px] border border-[#D6CEBE] bg-white font-mono text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium uppercase tracking-wider text-[#6B655D] mb-1.5">
                    Date
                  </label>
                  <input
                    type="date"
                    value={formDate}
                    onChange={(e) => setFormDate(e.target.value)}
                    className="w-full px-3 py-2 rounded-[6px] border border-[#D6CEBE] bg-white text-sm"
                  />
                </div>
              </div>
              <div>
                <span className="block text-xs font-medium uppercase tracking-wider text-[#6B655D] mb-2">
                  Payé par
                </span>
                <div className="flex flex-wrap gap-1.5">
                  {participants.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => setFormPaidByPartId(p.id)}
                      className={`px-3 py-1.5 rounded-[6px] text-xs font-medium border cursor-pointer ${
                        Number(formPaidByPartId) === Number(p.id)
                          ? 'bg-[#1B4D3E] text-[#FAF8F2] border-[#1B4D3E]'
                          : 'bg-[#EFECE2] text-[#1E1C1A] border-[#D6CEBE]'
                      }`}
                    >
                      {p.prenom}
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <span className="block text-xs font-medium uppercase tracking-wider text-[#6B655D] mb-2">
                  Partagé entre
                </span>
                <div className="flex flex-wrap gap-1.5">
                  {participants.map((p) => {
                    const checked = formParticipantIds.includes(p.id);
                    return (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() =>
                          setFormParticipantIds((prev) =>
                            prev.includes(p.id) ? prev.filter((id) => id !== p.id) : [...prev, p.id]
                          )
                        }
                        className={`px-3 py-1.5 rounded-[6px] text-xs font-medium border cursor-pointer ${
                          checked
                            ? 'bg-[#DCECE3] text-[#153C30] border-[#1B4D3E]/40'
                            : 'bg-white text-[#6B655D] border-[#D6CEBE]'
                        }`}
                      >
                        {p.prenom}
                      </button>
                    );
                  })}
                </div>
              </div>
              {formError && <p className="text-xs text-[#A8382B]">{formError}</p>}
              <button
                type="submit"
                disabled={formSaving}
                className="w-full py-2.5 rounded-[6px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-sm font-medium cursor-pointer disabled:opacity-50"
              >
                {formSaving ? 'Enregistrement…' : 'Enregistrer la dépense'}
              </button>
            </form>
          </div>
        </div>,
        document.body
      )}
    </div>
  );
}
