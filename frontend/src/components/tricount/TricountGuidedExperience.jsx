import React, { useState, useEffect, useMemo } from 'react';
import {
  getSavedTricountProfile,
  saveTricountProfile,
} from '../../utils/tricountProfileCookie';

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
 * Parcours guidé plein écran lors de la première visite d'un nouveau Tricount
 * (Carnet de Domaine : écran quasi vide, élégamment centré, 100 % en français).
 *
 * Étapes :
 * 1. Adresse e-mail (pour les participants sans e-mail en base, pré-remplie par cookies).
 * 2. Déclaration des dépenses (« Pour le séjour du X au X » / « Combien avez-vous dépensé ? »
 *    + bouton obligatoire « Je n'ai rien dépensé pour ce séjour »).
 * 3. Nom et prénom + IBAN (uniquement si >= 1 dépense / remboursement à recevoir et IBAN non renseigné),
 *    pré-remplis par cookies, bouton « Suivant ».
 */
export function TricountGuidedOnboarding({
  group,
  myParticipant,
  isExternal = false,
  memberId = null,
  onQuickCreateExpense,
  onOpenAdvancedExpense,
  onDeleteExpense,
  onSaveProfile,
  onValidate,
  topRightAccessory = null,
  topLeftAccessory = null,
}) {
  const participants = useMemo(
    () => (Array.isArray(group?.participants) ? group.participants : []),
    [group]
  );
  const rawExpenses = useMemo(
    () => (Array.isArray(group?.expenses) ? group.expenses : []),
    [group]
  );
  const myExpenses = useMemo(() => {
    if (!myParticipant) return [];
    return rawExpenses.filter(
      (e) =>
        e.entry_type !== 'settlement' &&
        Number(e.paid_by_participant_id) === Number(myParticipant.id)
    );
  }, [rawExpenses, myParticipant]);

  const myExpensesTotal = useMemo(
    () => myExpenses.reduce((acc, e) => acc + Number(e.amount || 0), 0),
    [myExpenses]
  );

  const profileLookup = useMemo(
    () => ({
      memberId: isExternal ? null : memberId ?? myParticipant?.member_id ?? null,
      guestName: isExternal ? myParticipant?.prenom || myParticipant?.display_name || null : null,
    }),
    [isExternal, memberId, myParticipant]
  );

  const savedCookieProfile = useMemo(
    () => getSavedTricountProfile(profileLookup),
    [profileLookup]
  );

  const needsInitialEmailStep = Boolean(myParticipant && !myParticipant.has_email);

  const [step, setStep] = useState(() => (needsInitialEmailStep ? 'email' : 'expenses'));

  // Étape 1 : e-mail
  const [emailInput, setEmailInput] = useState(
    () => myParticipant?.email || savedCookieProfile.email || ''
  );
  const [emailFromCookie, setEmailFromCookie] = useState(
    () => !myParticipant?.email && Boolean(savedCookieProfile.email)
  );
  const [emailSaving, setEmailSaving] = useState(false);
  const [emailError, setEmailError] = useState(null);

  // Étape 2 : dépenses
  const [expAmount, setExpAmount] = useState('');
  const [expTitle, setExpTitle] = useState('');
  const [expSaving, setExpSaving] = useState(false);
  const [expDeletingId, setExpDeletingId] = useState(null);
  const [expError, setExpError] = useState(null);

  // Étape 3 : Nom et prénom + IBAN
  const initialHolderName =
    myParticipant?.explicit_iban_holder_name ||
    savedCookieProfile.holderName ||
    (!isExternal ? myParticipant?.iban_holder_name || myParticipant?.name || '' : '');
  const [holderNameInput, setHolderNameInput] = useState(initialHolderName);
  const [ibanInput, setIbanInput] = useState(
    () => myParticipant?.iban || savedCookieProfile.iban || ''
  );
  const [ibanFromCookie, setIbanFromCookie] = useState(
    () =>
      !myParticipant?.iban &&
      Boolean(savedCookieProfile.iban || savedCookieProfile.holderName)
  );
  const [ibanError, setIbanError] = useState(null);

  const [validating, setValidating] = useState(false);
  const [validateError, setValidateError] = useState(null);

  // Réinitialiser proprement si on change de pot commun ou d'identité invité
  useEffect(() => {
    const cookieProf = getSavedTricountProfile(profileLookup);
    const shouldAskEmail = Boolean(myParticipant && !myParticipant.has_email);
    setStep(shouldAskEmail ? 'email' : 'expenses');
    setEmailInput(myParticipant?.email || cookieProf.email || '');
    setEmailFromCookie(!myParticipant?.email && Boolean(cookieProf.email));
    setEmailError(null);
    setExpAmount('');
    setExpTitle('');
    setExpError(null);
    setHolderNameInput(
      myParticipant?.explicit_iban_holder_name ||
        cookieProf.holderName ||
        (!isExternal ? myParticipant?.iban_holder_name || myParticipant?.name || '' : '')
    );
    setIbanInput(myParticipant?.iban || cookieProf.iban || '');
    setIbanFromCookie(
      !myParticipant?.iban && Boolean(cookieProf.iban || cookieProf.holderName)
    );
    setIbanError(null);
    setValidateError(null);
  }, [group?.id, myParticipant?.id]);

  // Synchroniser automatiquement le profil existant côté serveur dans le cookie pour les séjours suivants
  useEffect(() => {
    if (!myParticipant) return;
    if (myParticipant.email || myParticipant.iban || myParticipant.explicit_iban_holder_name) {
      saveTricountProfile({
        ...profileLookup,
        ...(myParticipant.email ? { email: myParticipant.email } : {}),
        ...(myParticipant.explicit_iban_holder_name || (!isExternal && myParticipant.iban_holder_name)
          ? {
              holderName:
                myParticipant.explicit_iban_holder_name || myParticipant.iban_holder_name,
            }
          : {}),
        ...(myParticipant.iban ? { iban: myParticipant.iban } : {}),
      });
    }
  }, [
    myParticipant?.id,
    myParticipant?.email,
    myParticipant?.iban,
    myParticipant?.explicit_iban_holder_name,
    myParticipant?.iban_holder_name,
    isExternal,
    profileLookup,
  ]);

  const staySentence = group?.stay_period_label || `Pour « ${group?.title || 'ce séjour'} »`;
  const parsedAmount = Number(String(expAmount).replace(',', '.'));
  const hasValidAmount =
    expAmount.trim() !== '' && Number.isFinite(parsedAmount) && parsedAmount > 0;
  const sharePreview =
    hasValidAmount && participants.length > 0 ? parsedAmount / participants.length : null;

  const handleSubmitEmail = async (e) => {
    e.preventDefault();
    setEmailError(null);
    const cleanEmail = emailInput.trim();
    if (!cleanEmail) {
      setStep('expenses');
      return;
    }
    try {
      setEmailSaving(true);
      await onSaveProfile?.({ email: cleanEmail });
      saveTricountProfile({ ...profileLookup, email: cleanEmail });
      setStep('expenses');
    } catch (err) {
      setEmailError(err?.message || 'Adresse e-mail invalide.');
    } finally {
      setEmailSaving(false);
    }
  };

  const handleAddExpense = async (e) => {
    e.preventDefault();
    setExpError(null);
    setValidateError(null);
    if (!hasValidAmount) {
      setExpError('Indiquez un montant supérieur à 0 €.');
      return;
    }
    const cleanTitle = expTitle.trim() || 'Courses / dépenses du séjour';
    try {
      setExpSaving(true);
      await onQuickCreateExpense?.({
        title: cleanTitle,
        amount: Math.round(parsedAmount * 100) / 100,
      });
      setExpAmount('');
      setExpTitle('');
    } catch (err) {
      setExpError(err?.message || "Impossible d'ajouter cette dépense.");
    } finally {
      setExpSaving(false);
    }
  };

  const handleDeleteOneExpense = async (entryId) => {
    setExpError(null);
    try {
      setExpDeletingId(entryId);
      await onDeleteExpense?.(entryId);
    } catch (err) {
      setExpError(err?.message || 'Impossible de supprimer cette dépense.');
    } finally {
      setExpDeletingId(null);
    }
  };

  const handleNothingSpent = async () => {
    setValidateError(null);
    try {
      setValidating(true);
      await onValidate?.({});
    } catch (err) {
      setValidateError(err?.message || 'Impossible de valider votre déclaration.');
    } finally {
      setValidating(false);
    }
  };

  const handleContinueAfterExpenses = async () => {
    setValidateError(null);
    // Si une dépense est en cours de saisie dans les champs mais pas encore cliquée sur « Ajouter », l'enregistrer d'abord !
    if (hasValidAmount) {
      try {
        setExpSaving(true);
        const cleanTitle = expTitle.trim() || 'Courses / dépenses du séjour';
        await onQuickCreateExpense?.({
          title: cleanTitle,
          amount: Math.round(parsedAmount * 100) / 100,
        });
        setExpAmount('');
        setExpTitle('');
      } catch (err) {
        setExpError(err?.message || "Impossible d'ajouter cette dépense.");
        return;
      } finally {
        setExpSaving(false);
      }
    }

    const hasExpenseOrCredit =
      myExpenses.length > 0 ||
      hasValidAmount ||
      Number(myParticipant?.net_balance || 0) > 0.005;
    const alreadyHasServerIban = Boolean(myParticipant?.has_iban);

    if (hasExpenseOrCredit && !alreadyHasServerIban) {
      setStep('iban');
      return;
    }

    try {
      setValidating(true);
      await onValidate?.({});
    } catch (err) {
      setValidateError(err?.message || 'Impossible de valider vos dépenses.');
    } finally {
      setValidating(false);
    }
  };

  const handleSubmitIbanAndValidate = async (e) => {
    e.preventDefault();
    setIbanError(null);
    setValidateError(null);
    const cleanHolder = holderNameInput.trim();
    const cleanIban = ibanInput.trim();
    if (!cleanHolder) {
      setIbanError('Indiquez votre nom et prénom tels qu’ils figurent sur votre compte bancaire.');
      return;
    }
    if (!cleanIban) {
      setIbanError('Renseignez votre IBAN pour recevoir vos remboursements, ou cliquez sur « Renseigner plus tard ».');
      return;
    }
    try {
      setValidating(true);
      await onValidate?.({
        holder_name: cleanHolder,
        iban: cleanIban,
      });
      saveTricountProfile({
        ...profileLookup,
        holderName: cleanHolder,
        iban: cleanIban,
      });
    } catch (err) {
      setIbanError(err?.message || 'IBAN invalide. Vérifiez les caractères saisis.');
    } finally {
      setValidating(false);
    }
  };

  const handleSkipIbanAndValidate = async () => {
    setIbanError(null);
    setValidateError(null);
    try {
      setValidating(true);
      const cleanHolder = holderNameInput.trim();
      await onValidate?.(cleanHolder ? { holder_name: cleanHolder } : {});
      if (cleanHolder) {
        saveTricountProfile({ ...profileLookup, holderName: cleanHolder });
      }
    } catch (err) {
      setValidateError(err?.message || 'Impossible de valider vos dépenses.');
    } finally {
      setValidating(false);
    }
  };

  return (
    <section className="min-h-[calc(100dvh-8.5rem)] flex flex-col justify-between py-4 sm:py-6">
      {/* Ligne supérieure discrète (sélecteur discret ou changement d'invité si utile) */}
      {(topLeftAccessory || topRightAccessory) ? (
        <div className="flex flex-wrap items-center justify-between gap-2 pb-4">
          <div className="min-w-0">{topLeftAccessory}</div>
          <div className="shrink-0">{topRightAccessory}</div>
        </div>
      ) : (
        <div className="h-2" />
      )}

      {/* Cœur plein écran centré */}
      <div className="flex-1 flex flex-col items-center justify-center py-6">
        <div className="w-full max-w-lg mx-auto space-y-6">
          {/* Contexte du séjour */}
          <div className="text-center space-y-2">
            <div className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-[#35586C]">
              <span className="material-symbols-outlined text-[15px]">account_balance_wallet</span>
              <span>{staySentence}</span>
            </div>

            {step === 'email' && (
              <>
                <h1 className="font-serif text-3xl sm:text-4xl font-semibold text-[#153C30] tracking-tight leading-tight">
                  Quelle est votre adresse e-mail ?
                </h1>
                <p className="text-sm text-[#535B55] max-w-md mx-auto leading-relaxed">
                  Pour recevoir le récapitulatif dès que tous les participants auront validé leurs dépenses.
                </p>
              </>
            )}

            {step === 'expenses' && (
              <>
                <h1 className="font-serif text-3xl sm:text-4xl font-semibold text-[#153C30] tracking-tight leading-tight">
                  Combien avez-vous dépensé ?
                </h1>
                <p className="text-sm text-[#535B55] max-w-md mx-auto leading-relaxed">
                  Ajoutez vos dépenses partagées pour ce séjour, ou confirmez que vous n’avez rien avancé.
                </p>
              </>
            )}

            {step === 'iban' && (
              <>
                <h1 className="font-serif text-3xl sm:text-4xl font-semibold text-[#153C30] tracking-tight leading-tight">
                  Vos coordonnées bancaires
                </h1>
                <p className="text-sm text-[#535B55] max-w-md mx-auto leading-relaxed">
                  Uniquement pour vous rembourser une fois le Tricount validé par tous les participants.
                </p>
              </>
            )}
          </div>

          {/* ==================== ÉTAPE 1 : ADRESSE E-MAIL ==================== */}
          {step === 'email' && (
            <form
              onSubmit={handleSubmitEmail}
              className="rounded-xl bg-[#FAF8F2] border border-[#D6CEBE] p-6 sm:p-7 space-y-5 shadow-xs"
            >
              <div className="space-y-1.5">
                <label
                  htmlFor="guided-tricount-email"
                  className="block text-xs font-medium uppercase tracking-wider text-[#6B655D]"
                >
                  Adresse e-mail
                </label>
                <input
                  id="guided-tricount-email"
                  type="email"
                  autoFocus
                  autoComplete="email"
                  value={emailInput}
                  onChange={(e) => {
                    setEmailInput(e.target.value);
                    if (emailError) setEmailError(null);
                  }}
                  placeholder="prenom.nom@exemple.fr"
                  className="w-full px-3.5 py-2.5 rounded-[8px] border border-[#D6CEBE] bg-white text-sm text-[#1E1C1A] placeholder:text-[#A39C91] focus:outline-none focus:border-[#1B4D3E]"
                />
                {emailFromCookie && (
                  <p className="text-[11px] text-[#1B4D3E]">
                    Pré-rempli automatiquement depuis votre précédente visite.
                  </p>
                )}
                {emailError && <p className="text-xs text-[#A8382B]">{emailError}</p>}
              </div>

              <div className="space-y-2.5 pt-1">
                <button
                  id="btn-guided-email-next"
                  type="submit"
                  disabled={emailSaving}
                  className="w-full py-3 rounded-[8px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-sm font-semibold transition-colors cursor-pointer disabled:opacity-50"
                >
                  {emailSaving ? 'Enregistrement…' : 'Suivant'}
                </button>
                <button
                  type="button"
                  disabled={emailSaving}
                  onClick={() => setStep('expenses')}
                  className="w-full py-2 text-xs font-medium text-[#6B655D] hover:text-[#153C30] transition-colors cursor-pointer"
                >
                  Passer cette étape
                </button>
              </div>
            </form>
          )}

          {/* ==================== ÉTAPE 2 : DÉCLARATION DES DÉPENSES ==================== */}
          {step === 'expenses' && (
            <div className="rounded-xl bg-[#FAF8F2] border border-[#D6CEBE] p-6 sm:p-7 space-y-5 shadow-xs">
              <form onSubmit={handleAddExpense} className="space-y-3.5">
                <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
                  <div className="sm:col-span-5">
                    <label
                      htmlFor="guided-expense-amount"
                      className="block text-[11px] font-medium uppercase tracking-wider text-[#6B655D] mb-1"
                    >
                      Montant (€)
                    </label>
                    <input
                      id="guided-expense-amount"
                      type="number"
                      step="0.01"
                      min="0.01"
                      value={expAmount}
                      onChange={(e) => {
                        setExpAmount(e.target.value);
                        if (expError) setExpError(null);
                      }}
                      placeholder="0,00 €"
                      className="w-full px-3.5 py-2.5 rounded-[8px] border border-[#D6CEBE] bg-white font-mono text-base text-[#1E1C1A] placeholder:text-[#A39C91] focus:outline-none focus:border-[#1B4D3E]"
                    />
                  </div>
                  <div className="sm:col-span-7">
                    <label
                      htmlFor="guided-expense-title"
                      className="block text-[11px] font-medium uppercase tracking-wider text-[#6B655D] mb-1"
                    >
                      Intitulé
                    </label>
                    <input
                      id="guided-expense-title"
                      type="text"
                      value={expTitle}
                      onChange={(e) => {
                        setExpTitle(e.target.value);
                        if (expError) setExpError(null);
                      }}
                      placeholder="Courses, boulangerie, vin…"
                      className="w-full px-3.5 py-2.5 rounded-[8px] border border-[#D6CEBE] bg-white text-sm text-[#1E1C1A] placeholder:text-[#A39C91] focus:outline-none focus:border-[#1B4D3E]"
                    />
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-[11px] text-[#6B655D]">
                    Partagé entre les {participants.length} participants
                    {sharePreview != null && (
                      <span className="font-mono font-medium text-[#1B4D3E] ml-1.5 tabular-nums">
                        ({formatEuro(sharePreview)} / pers.)
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-3">
                    {onOpenAdvancedExpense && (
                      <button
                        type="button"
                        onClick={() =>
                          onOpenAdvancedExpense({
                            title: expTitle.trim(),
                            amount: expAmount.trim(),
                          })
                        }
                        className="text-xs font-medium text-[#535B55] hover:text-[#153C30] underline cursor-pointer"
                      >
                        Part spécifique ?
                      </button>
                    )}
                    <button
                      id="btn-guided-add-expense"
                      type="submit"
                      disabled={expSaving || !hasValidAmount}
                      className="px-4 py-2 rounded-[8px] bg-[#E5EFE9] hover:bg-[#D4E6DC] border border-[#BBD2C5] text-[#153C30] text-xs font-semibold transition-colors cursor-pointer disabled:opacity-45"
                    >
                      {expSaving ? 'Ajout…' : 'Ajouter cette dépense'}
                    </button>
                  </div>
                </div>

                {expError && <p className="text-xs text-[#A8382B]">{expError}</p>}
              </form>

              {/* Liste des dépenses déjà saisies par ce participant */}
              {myExpenses.length > 0 && (
                <div className="pt-4 border-t border-[#E6DFD2] space-y-2">
                  <div className="flex items-center justify-between text-xs text-[#6B655D]">
                    <span className="uppercase tracking-wider font-medium">
                      Vos dépenses ajoutées ({myExpenses.length})
                    </span>
                    <span className="font-mono font-semibold text-[#153C30] tabular-nums">
                      {formatEuro(myExpensesTotal)}
                    </span>
                  </div>
                  <div className="rounded-[8px] bg-white border border-[#E6DFD2] divide-y divide-[#EFECE2]">
                    {myExpenses.map((exp) => (
                      <div
                        key={exp.id}
                        className="px-3.5 py-2.5 flex items-center justify-between gap-3 text-sm"
                      >
                        <div className="min-w-0">
                          <span className="font-medium text-[#1E1C1A] block truncate">
                            {exp.title}
                          </span>
                          <span className="text-[11px] text-[#6B655D]">
                            {formatShortDate(exp.expense_date)}
                          </span>
                        </div>
                        <div className="flex items-center gap-2.5 shrink-0">
                          <span className="font-mono text-sm font-semibold text-[#1E1C1A] tabular-nums">
                            {formatEuro(exp.amount)}
                          </span>
                          {exp.can_delete && onDeleteExpense && (
                            <button
                              type="button"
                              disabled={expDeletingId === exp.id}
                              onClick={() => handleDeleteOneExpense(exp.id)}
                              className="text-[#9B948A] hover:text-[#A8382B] transition-colors cursor-pointer disabled:opacity-40"
                              title="Retirer cette dépense"
                              aria-label="Retirer cette dépense"
                            >
                              <span className="material-symbols-outlined text-[17px]">close</span>
                            </button>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {validateError && <p className="text-xs text-[#A8382B]">{validateError}</p>}

              {/* Bouton principal obligatoire pour valider et passer à la suite */}
              <div className="pt-4 border-t border-[#E6DFD2] space-y-2.5">
                {myExpenses.length > 0 || hasValidAmount ? (
                  <button
                    id="btn-guided-expenses-next"
                    type="button"
                    disabled={validating || expSaving}
                    onClick={handleContinueAfterExpenses}
                    className="w-full py-3 rounded-[8px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-sm font-semibold transition-colors cursor-pointer disabled:opacity-50"
                  >
                    {validating || expSaving ? 'Validation…' : 'Suivant'}
                  </button>
                ) : (
                  <button
                    id="btn-guided-nothing-spent"
                    type="button"
                    disabled={validating}
                    onClick={handleNothingSpent}
                    className="w-full py-3 rounded-[8px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-sm font-semibold transition-colors cursor-pointer disabled:opacity-50"
                  >
                    {validating ? 'Validation…' : "Je n'ai rien dépensé pour ce séjour"}
                  </button>
                )}

                {needsInitialEmailStep && (
                  <div className="text-center">
                    <button
                      type="button"
                      onClick={() => setStep('email')}
                      className="text-xs text-[#6B655D] hover:text-[#153C30] cursor-pointer"
                    >
                      ← Modifier mon adresse e-mail
                    </button>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* ==================== ÉTAPE 3 : NOM ET PRÉNOM + IBAN (CONDITIONNEL) ==================== */}
          {step === 'iban' && (
            <form
              onSubmit={handleSubmitIbanAndValidate}
              className="rounded-xl bg-[#FAF8F2] border border-[#D6CEBE] p-6 sm:p-7 space-y-5 shadow-xs"
            >
              <div className="space-y-4">
                <div className="space-y-1.5">
                  <label
                    htmlFor="guided-iban-holder"
                    className="block text-xs font-medium uppercase tracking-wider text-[#6B655D]"
                  >
                    Nom et prénom
                  </label>
                  <input
                    id="guided-iban-holder"
                    type="text"
                    autoFocus
                    autoComplete="name"
                    value={holderNameInput}
                    onChange={(e) => {
                      setHolderNameInput(e.target.value);
                      if (ibanError) setIbanError(null);
                    }}
                    placeholder="Ex. Alexandre Martin"
                    className="w-full px-3.5 py-2.5 rounded-[8px] border border-[#D6CEBE] bg-white text-sm text-[#1E1C1A] placeholder:text-[#A39C91] focus:outline-none focus:border-[#1B4D3E]"
                  />
                </div>

                <div className="space-y-1.5">
                  <label
                    htmlFor="guided-iban-input"
                    className="block text-xs font-medium uppercase tracking-wider text-[#6B655D]"
                  >
                    IBAN
                  </label>
                  <input
                    id="guided-iban-input"
                    type="text"
                    autoComplete="off"
                    value={ibanInput}
                    onChange={(e) => {
                      setIbanInput(e.target.value);
                      if (ibanError) setIbanError(null);
                    }}
                    placeholder="FR76 3000 6000 0112 3456 7890 189"
                    className="w-full px-3.5 py-2.5 rounded-[8px] border border-[#D6CEBE] bg-white font-mono text-sm text-[#1E1C1A] placeholder:text-[#A39C91] focus:outline-none focus:border-[#1B4D3E]"
                  />
                </div>

                {ibanFromCookie && (
                  <p className="text-[11px] text-[#1B4D3E]">
                    Pré-rempli automatiquement depuis votre précédente visite.
                  </p>
                )}
                {ibanError && <p className="text-xs text-[#A8382B]">{ibanError}</p>}
                {validateError && <p className="text-xs text-[#A8382B]">{validateError}</p>}
              </div>

              <div className="space-y-3 pt-1">
                <button
                  id="btn-guided-iban-next"
                  type="submit"
                  disabled={validating}
                  className="w-full py-3 rounded-[8px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-sm font-semibold transition-colors cursor-pointer disabled:opacity-50"
                >
                  {validating ? 'Enregistrement…' : 'Suivant'}
                </button>

                <div className="flex items-center justify-between text-xs text-[#6B655D]">
                  <button
                    type="button"
                    disabled={validating}
                    onClick={() => setStep('expenses')}
                    className="hover:text-[#153C30] cursor-pointer"
                  >
                    ← Retour aux dépenses
                  </button>
                  <button
                    type="button"
                    disabled={validating}
                    onClick={handleSkipIbanAndValidate}
                    className="hover:text-[#153C30] underline cursor-pointer"
                  >
                    Renseigner plus tard
                  </button>
                </div>
              </div>
            </form>
          )}
        </div>
      </div>

      {/* Petit espace bas symétrique */}
      <div className="h-4" />
    </section>
  );
}

/**
 * Vue finale plein écran : affiche en grand uniquement les remboursements qui concernent
 * le participant (« combien vous devez à qui » / « qui vous doit combien »),
 * sans bouton « Détail », avec une flèche élégante en bas d'écran qui fait défiler
 * la page en douceur vers la vue détaillée complète en dessous.
 *
 * Sécurité montants provisoires :
 * Tant que tous les participants n'ont pas validé (`!group.is_all_validated`),
 * les montants provisoires sont affichés avec un message clair, mais les IBAN
 * sont strictement masqués et aucun paiement ne peut être déclenché prématurément.
 */
export function TricountFullscreenSummary({
  group,
  myParticipant,
  onScrollToDetails,
  onMarkReimbursed,
  onConfirmSettlement,
  onDisputeSettlement,
  onMarkNotDoneYet,
  onCopyText,
  copiedKey = null,
  settlingKey = null,
  confirmingId = null,
  disputingId = null,
  undoingId = null,
  topLeftAccessory = null,
  topRightAccessory = null,
}) {
  const settlements = useMemo(
    () => (Array.isArray(group?.settlements) ? group.settlements : []),
    [group]
  );

  const isAllValidated = Boolean(group?.is_all_validated);
  const validatedCount = Number(group?.validated_count || 0);
  const participantsCount = Number(
    group?.participants_count || (Array.isArray(group?.participants) ? group.participants.length : 0)
  );
  const pendingPrenoms = useMemo(
    () => (Array.isArray(group?.pending_validation_prenoms) ? group.pending_validation_prenoms : []),
    [group]
  );

  const mySettlements = useMemo(() => {
    if (!myParticipant) return settlements;
    return settlements
      .filter(
        (s) =>
          Number(s.from_participant_id) === Number(myParticipant.id) ||
          Number(s.to_participant_id) === Number(myParticipant.id)
      )
      .sort((a, b) => {
        const aIsMineDebt = Number(a.from_participant_id) === Number(myParticipant.id) ? 0 : 1;
        const bIsMineDebt = Number(b.from_participant_id) === Number(myParticipant.id) ? 0 : 1;
        if (aIsMineDebt !== bIsMineDebt) return aIsMineDebt - bIsMineDebt;
        return Number(b.amount || 0) - Number(a.amount || 0);
      });
  }, [settlements, myParticipant]);

  const staySentence = group?.stay_period_label || group?.title || 'Pot commun';

  return (
    <section className="min-h-[calc(100dvh-7.5rem)] flex flex-col justify-between py-4 sm:py-6">
      {/* Ligne supérieure discrète */}
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2">
        <div className="min-w-0">{topLeftAccessory}</div>
        <div className="shrink-0">{topRightAccessory}</div>
      </div>

      {/* Bloc central plein écran : uniquement les remboursements du participant */}
      <div className="flex-1 flex flex-col items-center justify-center py-6 sm:py-10">
        <div className="w-full max-w-xl mx-auto space-y-6">
          {/* Contexte & statut de validation */}
          <div className="text-center space-y-2.5">
            <div className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-[#35586C]">
              <span className="material-symbols-outlined text-[15px]">account_balance_wallet</span>
              <span>{staySentence}</span>
            </div>

            {isAllValidated ? (
              <div>
                <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-[#E5EFE9] border border-[#BBD2C5] text-[#153C30] text-xs font-medium">
                  <span className="material-symbols-outlined text-[15px] text-[#1B4D3E]">
                    verified
                  </span>
                  <span>
                    Tricount validé par tous ({validatedCount}/{participantsCount})
                  </span>
                </span>
              </div>
            ) : (
              <div className="rounded-xl bg-[#FBF4E4] border border-[#E5D09D] px-4 py-3 text-left sm:text-center space-y-1">
                <div className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#6E490D]">
                  <span className="material-symbols-outlined text-[16px]">schedule</span>
                  <span>
                    Tricount en cours d’ajustement · montants provisoires ({validatedCount}/
                    {participantsCount} validés)
                  </span>
                </div>
                <p className="text-xs text-[#7D5817] leading-relaxed">
                  {pendingPrenoms.length > 0
                    ? `En attente de ${pendingPrenoms.join(', ')}. `
                    : ''}
                  Les montants ci-dessous peuvent encore évoluer : par sécurité, les IBAN restent
                  masqués jusqu’à la validation de tous les participants.
                </p>
              </div>
            )}
          </div>

          {/* Remboursements personnels en grand */}
          {mySettlements.length === 0 ? (
            <div className="rounded-2xl bg-[#FAF8F2] border border-[#D6CEBE] px-6 py-10 text-center space-y-2.5 shadow-xs">
              <div className="w-12 h-12 mx-auto rounded-full bg-[#E5EFE9] border border-[#C5D8CD] text-[#1B4D3E] flex items-center justify-center">
                <span className="material-symbols-outlined text-[26px]">check_circle</span>
              </div>
              <h1 className="font-serif text-2xl sm:text-3xl font-semibold text-[#153C30]">
                {settlements.length === 0
                  ? 'Tout est équilibré'
                  : 'Aucun remboursement en attente pour vous'}
              </h1>
              <p className="text-sm text-[#535B55]">
                {isAllValidated
                  ? 'Vos comptes sont à jour sur ce pot commun.'
                  : 'Vous recevrez un e-mail récapitulatif dès que tous les participants auront validé leurs dépenses.'}
              </p>
            </div>
          ) : (
            <div className="space-y-4">
              {mySettlements.map((s) => {
                const status = s.settlement_status || 'open';
                const key = s.entry_id
                  ? `hero-entry-${s.entry_id}`
                  : `hero-${s.from_participant_id}-${s.to_participant_id}`;
                const isMyDebt =
                  myParticipant && Number(s.from_participant_id) === Number(myParticipant.id);
                const isOwedToMe =
                  myParticipant && Number(s.to_participant_id) === Number(myParticipant.id);
                const isCopied = copiedKey === key;
                const isSettling = settlingKey === key;
                const isConfirming = s.entry_id != null && confirmingId === s.entry_id;
                const isDisputing = s.entry_id != null && disputingId === s.entry_id;
                const isUndoing = s.entry_id != null && undoingId === s.entry_id;
                const isAwaitingCreditor = status === 'awaiting_creditor';
                const isAwaitingDebtor = status === 'awaiting_debtor';
                const holderDisplay = s.to_iban_holder_name || s.to_name || s.to_prenom;

                return (
                  <article
                    key={key}
                    className={`rounded-2xl bg-[#FAF8F2] border border-[#D6CEBE] p-6 sm:p-8 space-y-5 shadow-xs ${
                      isMyDebt ? 'border-l-4 border-l-[#1B4D3E]' : 'border-l-4 border-l-[#9A6B19]'
                    }`}
                  >
                    <div className="text-center space-y-1.5">
                      <p className="text-xs font-medium uppercase tracking-[0.12em] text-[#6B655D]">
                        {isMyDebt
                          ? isAllValidated
                            ? 'Remboursement à effectuer'
                            : 'Estimation à rembourser'
                          : isOwedToMe
                            ? isAllValidated
                              ? 'Remboursement à recevoir'
                              : 'Estimation à recevoir'
                            : 'Remboursement'}
                      </p>
                      <h2 className="font-serif text-3xl sm:text-4xl font-semibold text-[#153C30] leading-tight">
                        {isMyDebt ? (
                          <>
                            Vous devez{' '}
                            <span className="font-mono tabular-nums text-[#1E1C1A]">
                              {formatEuro(s.amount)}
                            </span>{' '}
                            à {s.to_prenom}
                          </>
                        ) : isOwedToMe ? (
                          <>
                            {s.from_prenom} vous doit{' '}
                            <span className="font-mono tabular-nums text-[#1E1C1A]">
                              {formatEuro(s.amount)}
                            </span>
                          </>
                        ) : (
                          <>
                            {s.from_prenom} doit{' '}
                            <span className="font-mono tabular-nums text-[#1E1C1A]">
                              {formatEuro(s.amount)}
                            </span>{' '}
                            à {s.to_prenom}
                          </>
                        )}
                      </h2>
                    </div>

                    {/* Alerte si contestation antérieure */}
                    {status === 'open' && s.last_disputed_at && (
                      <div className="rounded-[8px] bg-[#F8EAE5] border border-[#DFC0B7] px-3.5 py-2.5 text-xs text-[#6E2C22] flex items-center gap-2">
                        <span className="material-symbols-outlined text-[16px] text-[#A8382B] shrink-0">
                          error_outline
                        </span>
                        <span>
                          {s.last_disputed_by_prenom || s.to_prenom} a indiqué ne pas avoir reçu ce
                          remboursement.
                        </span>
                      </div>
                    )}

                    {/* Zone IBAN : STRICTEMENT masquée tant que tous n'ont pas validé */}
                    {isAllValidated ? (
                      <div className="border-t border-[#E6DFD2] pt-4 space-y-2.5">
                        <div className="flex flex-wrap items-center justify-between gap-1 text-xs text-[#6B655D]">
                          <span>
                            Titulaire :{' '}
                            <strong className="font-semibold text-[#1E1C1A]">
                              {holderDisplay}
                            </strong>
                          </span>
                          {isAwaitingCreditor && (
                            <span className="px-2 py-0.5 rounded-full bg-[#E5EFE9] border border-[#BBD2C5] text-[#153C30] text-[11px] font-medium">
                              {s.from_prenom} a indiqué avoir remboursé
                            </span>
                          )}
                          {isAwaitingDebtor && (
                            <span className="px-2 py-0.5 rounded-full bg-[#E5EFE9] border border-[#BBD2C5] text-[#153C30] text-[11px] font-medium">
                              {s.to_prenom} a indiqué avoir reçu
                            </span>
                          )}
                        </div>

                        {s.has_to_iban ? (
                          <div className="flex items-center justify-between gap-2 rounded-[8px] bg-[#EFECE2]/80 border border-[#DFD8C8] px-3.5 py-2.5">
                            <span className="font-mono text-xs sm:text-sm text-[#1E1C1A] tracking-wide select-all break-all">
                              {s.to_iban}
                            </span>
                            <button
                              type="button"
                              onClick={() => onCopyText?.(s.to_iban_compact || s.to_iban, key)}
                              className="px-3 py-1.5 rounded-[6px] bg-[#FAF8F2] hover:bg-[#DCECE3] border border-[#D6CEBE] text-xs font-semibold text-[#1B4D3E] shrink-0 transition-colors cursor-pointer"
                            >
                              {isCopied ? 'Copié' : "Copier l'IBAN"}
                            </button>
                          </div>
                        ) : (
                          <p className="text-xs text-[#8C857B] text-center py-1">
                            {isOwedToMe
                              ? 'Renseignez votre IBAN ci-dessous pour que vos proches puissent vous rembourser.'
                              : `IBAN non encore renseigné par ${s.to_prenom}.`}
                          </p>
                        )}

                        {/* Actions de double confirmation souple */}
                        {status === 'open' && s.can_mark_done && (
                          <div className="pt-2 flex justify-center">
                            <button
                              type="button"
                              disabled={isSettling}
                              onClick={() => onMarkReimbursed?.(s, key)}
                              className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-[8px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-xs font-semibold transition-colors cursor-pointer disabled:opacity-50"
                            >
                              <span className="material-symbols-outlined text-[16px]">
                                check_circle
                              </span>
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
                          <div className="pt-2 flex flex-wrap items-center justify-center gap-2">
                            {s.can_dispute && onDisputeSettlement && (
                              <button
                                type="button"
                                disabled={isDisputing || isConfirming}
                                onClick={() => onDisputeSettlement(s)}
                                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-[8px] bg-white hover:bg-[#F8EAE5] border border-[#DFC0B7] text-[#6E2C22] text-xs font-medium transition-colors cursor-pointer disabled:opacity-50"
                              >
                                <span className="material-symbols-outlined text-[15px]">
                                  cancel
                                </span>
                                <span>
                                  {isDisputing
                                    ? 'Envoi…'
                                    : "Non, le remboursement n'a pas eu lieu"}
                                </span>
                              </button>
                            )}
                            {onConfirmSettlement && (
                              <button
                                type="button"
                                disabled={isConfirming || isDisputing}
                                onClick={() => onConfirmSettlement(s)}
                                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-[8px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-xs font-semibold transition-colors cursor-pointer disabled:opacity-50"
                              >
                                <span className="material-symbols-outlined text-[16px]">
                                  check_circle
                                </span>
                                <span>
                                  {isConfirming
                                    ? 'Confirmation…'
                                    : "Je confirme, c'est bien remboursé"}
                                </span>
                              </button>
                            )}
                          </div>
                        )}

                        {isAwaitingDebtor && s.can_confirm && (
                          <div className="pt-2 flex flex-wrap items-center justify-center gap-2">
                            {s.can_undo && onMarkNotDoneYet && (
                              <button
                                type="button"
                                disabled={isUndoing || isConfirming}
                                onClick={() => onMarkNotDoneYet(s.entry_id)}
                                className="px-3 py-2 rounded-[8px] bg-white hover:bg-[#F8EAE5] border border-[#D6CEBE] text-xs font-medium text-[#6B655D] hover:text-[#6E2C22] transition-colors cursor-pointer disabled:opacity-50"
                              >
                                {isUndoing ? 'Annulation…' : 'Pas encore payé'}
                              </button>
                            )}
                            {onConfirmSettlement && (
                              <button
                                type="button"
                                disabled={isConfirming || isUndoing}
                                onClick={() => onConfirmSettlement(s)}
                                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-[8px] bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-xs font-semibold transition-colors cursor-pointer disabled:opacity-50"
                              >
                                <span className="material-symbols-outlined text-[16px]">
                                  check_circle
                                </span>
                                <span>
                                  {isConfirming ? 'Confirmation…' : "Je confirme, c'est fait"}
                                </span>
                              </button>
                            )}
                          </div>
                        )}
                      </div>
                    ) : (
                      <div className="border-t border-[#E6DFD2] pt-3.5 text-center">
                        <p className="text-xs text-[#6B655D]">
                          IBAN masqué pour éviter tout virement prématuré — vous recevrez un e-mail
                          dès que tout le monde aura validé.
                        </p>
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {/* Flèche de défilement animé en bas d'écran (remplace le bouton « Détail ») */}
      <div className="pt-4 pb-2 flex justify-center">
        <button
          id="btn-tricount-scroll-details"
          type="button"
          onClick={onScrollToDetails}
          aria-label="Faire défiler vers les dépenses et les coordonnées"
          className="group inline-flex flex-col items-center gap-1.5 text-[#535B55] hover:text-[#153C30] transition-colors cursor-pointer focus:outline-none"
        >
          <span className="text-[11px] font-medium uppercase tracking-[0.12em]">
            Dépenses &amp; IBAN
          </span>
          <span className="w-10 h-10 rounded-full bg-[#FAF8F2] group-hover:bg-[#E5EFE9] border border-[#D6CEBE] group-hover:border-[#1B4D3E] flex items-center justify-center shadow-xs transition-all group-hover:translate-y-0.5">
            <span className="material-symbols-outlined text-[22px] text-[#1B4D3E] animate-bounce">
              keyboard_arrow_down
            </span>
          </span>
        </button>
      </div>
    </section>
  );
}
