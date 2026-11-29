import React, { useState, useEffect, useCallback } from 'react';
import { acknowledgeOnboarding, fetchCurrentOnboarding } from '../api';

export default function WelcomeOnboardingModal({
  isOpen = false,
  onClose,
  release = null,
  pages = [],
  version = null,
  onAcknowledged,
}) {
  const [currentPageIndex, setCurrentPageIndex] = useState(0);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [internalRelease, setInternalRelease] = useState(release);
  const [internalPages, setInternalPages] = useState(pages);

  useEffect(() => {
    setInternalRelease(release);
  }, [release]);

  useEffect(() => {
    setInternalPages(pages);
  }, [pages]);

  useEffect(() => {
    if (isOpen) {
      setCurrentPageIndex(0);
      setIsSubmitting(false);

      const targetVersion = version || release?.version;
      if ((!pages || pages.length === 0) && targetVersion) {
        fetchCurrentOnboarding(targetVersion)
          .then((data) => {
            if (data?.release) setInternalRelease(data.release);
            if (data?.pages && data.pages.length > 0) setInternalPages(data.pages);
          })
          .catch((err) => console.warn('Erreur chargement pages version:', err));
      }
    }
  }, [isOpen, version, release, pages]);

  const activeRelease = internalRelease || release;
  const activePages = (internalPages && internalPages.length > 0) ? internalPages : pages;

  const totalPages = activePages.length || 1;
  const currentPage = activePages[currentPageIndex] || null;
  const isFirstPage = currentPageIndex === 0;
  const isLastPage = currentPageIndex === totalPages - 1;

  const handleNext = () => {
    if (!isLastPage) {
      setCurrentPageIndex((prev) => Math.min(prev + 1, totalPages - 1));
    }
  };

  const handlePrev = () => {
    if (!isFirstPage) {
      setCurrentPageIndex((prev) => Math.max(prev - 1, 0));
    }
  };

  const handleFinish = async () => {
    setIsSubmitting(true);
    try {
      const ver = activeRelease?.version || version || '1.0.0';
      await acknowledgeOnboarding(ver);
      if (onAcknowledged) {
        onAcknowledged(ver);
      }
    } catch (err) {
      console.warn('Erreur acquittement onboarding:', err);
    } finally {
      setIsSubmitting(false);
      if (onClose) {
        onClose();
      }
    }
  };

  const handleSkip = async () => {
    setIsSubmitting(true);
    try {
      const ver = activeRelease?.version || version || '1.0.0';
      await acknowledgeOnboarding(ver);
      if (onAcknowledged) {
        onAcknowledged(ver);
      }
    } catch (err) {
      console.warn('Erreur passage onboarding:', err);
    } finally {
      setIsSubmitting(false);
      if (onClose) {
        onClose();
      }
    }
  };

  // Raccourcis clavier (Flèches gauche/droite et Échap)
  const handleKeyDown = useCallback(
    (e) => {
      if (!isOpen) return;
      if (e.key === 'ArrowRight' && !isLastPage) {
        e.preventDefault();
        handleNext();
      } else if (e.key === 'ArrowLeft' && !isFirstPage) {
        e.preventDefault();
        handlePrev();
      } else if (e.key === 'Escape') {
        e.preventDefault();
        handleSkip();
      }
    },
    [isOpen, isFirstPage, isLastPage, currentPageIndex]
  );

  useEffect(() => {
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [handleKeyDown]);

  if (!isOpen) return null;

  const progressPercent = Math.round(((currentPageIndex + 1) / totalPages) * 100);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-6 bg-slate-950/75 backdrop-blur-md animate-in fade-in duration-200 select-none"
      role="dialog"
      aria-modal="true"
      aria-labelledby="onboarding-modal-title"
    >
      <div className="relative w-full max-w-3xl bg-[#FCFBF8] border border-[#DDD5C7] rounded-[10px] shadow-2xl overflow-hidden flex flex-col max-h-[92vh] sm:max-h-[88vh] text-[#1C2320] animate-in zoom-in-95 duration-200">
        
        {/* Top Header : Badge release + Stepper + Bouton Fermer */}
        <div className="px-5 sm:px-7 pt-5 pb-4 border-b border-[#DDD5C7] bg-[#F6F2EA]">
          <div className="flex items-center justify-between gap-4 mb-3">
            <div className="flex items-center gap-2.5 min-w-0">
              <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-[6px] text-xs font-semibold bg-[#E6EFEA] text-[#1E4D3E] border border-[#C6DCD0] shrink-0">
                <span className="material-symbols-outlined text-[15px]">auto_stories</span>
                {activeRelease?.version ? `Version ${activeRelease.version}` : 'Nouveautés'}
              </span>
              <span className="hidden sm:inline-block text-xs font-medium text-[#535B55] truncate max-w-sm" title={activeRelease?.title}>
                {activeRelease?.title || 'Domaine d’Hellenvilliers'}
              </span>
            </div>

            {/* Bouton Fermer */}
            <button
              type="button"
              onClick={handleSkip}
              disabled={isSubmitting}
              className="px-2.5 py-1 rounded-[6px] flex items-center gap-1 text-xs font-medium text-[#535B55] hover:text-[#1C2320] hover:bg-[#EDE7DB] transition-colors cursor-pointer shrink-0"
              title="Fermer (Échap)"
              aria-label="Fermer"
            >
              <span>Fermer</span>
              <span className="material-symbols-outlined text-[17px]">close</span>
            </button>
          </div>

          {/* Barre de progression calme */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs font-medium text-[#535B55]">
              <span className="flex items-center gap-1.5 text-[#1E4D3E] font-semibold">
                <span className="material-symbols-outlined text-[16px]">
                  {currentPage?.icon || 'checklist'}
                </span>
                Page {currentPageIndex + 1} sur {totalPages}
              </span>
              <span className="text-[#7A827B] font-mono text-[11px]">{progressPercent}%</span>
            </div>

            <div className="w-full bg-[#DDD5C7] rounded-full h-1.5 overflow-hidden">
              <div
                className="bg-[#1E4D3E] h-1.5 rounded-full transition-all duration-200 ease-out"
                style={{ width: `${progressPercent}%` }}
              />
            </div>
          </div>
        </div>

        {/* Scrollable Content Body */}
        <div className="flex-1 overflow-y-auto px-5 py-5 sm:px-7 sm:py-6 space-y-5 bg-[#FCFBF8]">
          {currentPage && (
            <div className="space-y-5 animate-in fade-in duration-150" key={currentPage.id || currentPageIndex}>
              
              {/* En-tête de la page active */}
              <div className="space-y-1">
                <h2
                  id="onboarding-modal-title"
                  className="text-xl sm:text-2xl font-semibold text-[#1C2320] tracking-tight leading-snug"
                  style={{ fontFamily: 'Fraunces, Georgia, serif' }}
                >
                  {currentPage.title}
                </h2>
                {currentPage.subtitle && (
                  <p className="text-sm text-[#535B55]">
                    {currentPage.subtitle}
                  </p>
                )}
              </div>

              {/* Cartes d'explications épurées */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
                {Array.isArray(currentPage.cards) && currentPage.cards.map((card, idx) => (
                  <div
                    key={idx}
                    className="p-4 rounded-[8px] bg-[#F6F2EA]/80 border border-[#DDD5C7] flex flex-col gap-2"
                  >
                    <div className="flex items-center gap-2.5">
                      <div className="w-7 h-7 rounded-[6px] bg-[#FCFBF8] text-[#1E4D3E] flex items-center justify-center shrink-0 border border-[#DDD5C7]">
                        <span className="material-symbols-outlined text-[16px]">
                          {card.icon || 'check'}
                        </span>
                      </div>
                      <h3 className="font-semibold text-sm text-[#1C2320] leading-snug">
                        {card.title}
                      </h3>
                    </div>
                    <p className="text-[13px] sm:text-sm text-[#535B55] leading-relaxed whitespace-pre-line">
                      {card.text}
                    </p>
                  </div>
                ))}
              </div>

              {/* Fallback si format simple paragraphe */}
              {(!currentPage.cards || currentPage.cards.length === 0) && Array.isArray(currentPage.paragraphs) && (
                <div className="space-y-3">
                  {currentPage.paragraphs.map((p, idx) => (
                    <div key={idx} className="p-4 rounded-[8px] bg-[#F6F2EA] border border-[#DDD5C7] text-sm text-[#535B55] leading-relaxed">
                      {typeof p === 'string' ? p : p.text || p.title}
                    </div>
                  ))}
                </div>
              )}

            </div>
          )}
        </div>

        {/* Modal Footer : Navigation boutons */}
        <div className="px-5 sm:px-7 py-4 border-t border-[#DDD5C7] bg-[#F6F2EA] flex items-center justify-between gap-3">
          
          {/* Bouton Passer */}
          <button
            type="button"
            onClick={handleSkip}
            disabled={isSubmitting}
            className="text-xs sm:text-sm font-medium text-[#7A827B] hover:text-[#1C2320] px-2.5 py-2 rounded-[6px] hover:bg-[#EDE7DB] transition-colors cursor-pointer"
          >
            Passer
          </button>

          {/* Boutons Précédent & Suivant / Terminer */}
          <div className="flex items-center gap-2">
            {!isFirstPage && (
              <button
                type="button"
                onClick={handlePrev}
                disabled={isSubmitting}
                className="px-3.5 py-2 rounded-[6px] border border-[#DDD5C7] bg-[#FCFBF8] hover:bg-[#EDE7DB] text-[#1C2320] text-xs sm:text-sm font-semibold transition-colors flex items-center gap-1.5 cursor-pointer"
              >
                <span className="material-symbols-outlined text-[17px]">arrow_back</span>
                Précédent
              </button>
            )}

            {!isLastPage ? (
              <button
                type="button"
                onClick={handleNext}
                disabled={isSubmitting}
                className="px-4 py-2 rounded-[6px] bg-[#1E4D3E] hover:bg-[#15392E] text-white text-xs sm:text-sm font-semibold transition-colors flex items-center gap-1.5 cursor-pointer"
              >
                Suivant
                <span className="material-symbols-outlined text-[17px]">arrow_forward</span>
              </button>
            ) : (
              <button
                type="button"
                onClick={handleFinish}
                disabled={isSubmitting}
                className="px-5 py-2 rounded-[6px] bg-[#1E4D3E] hover:bg-[#15392E] text-white text-xs sm:text-sm font-semibold transition-colors flex items-center gap-1.5 cursor-pointer"
              >
                {isSubmitting ? (
                  <>
                    <span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                    Enregistrement...
                  </>
                ) : (
                  <>
                    <span>C&apos;est noté, merci</span>
                    <span className="material-symbols-outlined text-[17px]">check</span>
                  </>
                )}
              </button>
            )}
          </div>

        </div>

      </div>
    </div>
  );
}
