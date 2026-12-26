import React, { useState, useRef, useEffect } from 'react';
import NotificationBell from './NotificationBell';

// Logo SVG épuré et architectural : Monogramme 'H' surmonté du toit de la bâtisse familiale
function HouseHLogo({ className = "w-10 h-10" }) {
  return (
    <div
      className={`${className} rounded-xl bg-sage-soft text-primary flex items-center justify-center p-1.5 shadow-sm border border-sage-border/60 transition-all duration-200 group-hover:scale-105 group-hover:bg-primary group-hover:text-white`}
    >
      <svg
        viewBox="0 0 36 36"
        className="w-full h-full"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        aria-label="Logo Domaine d'Hellenvilliers"
      >
        {/* Toit de la bâtisse avec débord architectural */}
        <path
          d="M 5 15 L 18 5 L 31 15"
          stroke="currentColor"
          strokeWidth="2.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        {/* Cheminée épurée sur le versant droit */}
        <path
          d="M 23 8.8 V 5.5 H 26 V 11.2"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        {/* Monogramme 'H' formant les piliers et la structure du domaine */}
        <line x1="11" y1="16" x2="11" y2="30.5" stroke="currentColor" strokeWidth="2.75" strokeLinecap="round" />
        <line x1="25" y1="16" x2="25" y2="30.5" stroke="currentColor" strokeWidth="2.75" strokeLinecap="round" />
        <line x1="11" y1="23" x2="25" y2="23" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" />
      </svg>
    </div>
  );
}

const NAV_ITEMS = [
  { id: 'mr-collins', label: 'Mr. Collins', path: '/', icon: 'auto_awesome' },
  { id: 'home', label: 'Tableau de bord', path: '/tableau-de-bord', icon: 'dashboard' },
  { id: 'sejour', label: 'Séjour', path: '/sejour', icon: 'cottage' },
  { id: 'calendrier', label: 'Calendrier', path: '/calendrier', icon: 'calendar_month' },
  { id: 'taches', label: 'Tâches et Votes', path: '/taches', icon: 'checklist' },
  { id: 'tricount', label: 'Tricount', path: '/tricount', icon: 'account_balance_wallet' },
  { id: 'admin', label: 'Administratif', path: '/admin', icon: 'folder_shared' },
];

export default function Header({
  activeTab = 'home',
  setActiveTab,
  currentUser = null,
  onLogout,
  onNavigate,
  onOpenVoteModal,
  onOpenTaskModal,
  onOpenBookingModal,
  onViewEmail,
  onOpenOnboardingModal,
}) {
  const [isUserMenuOpen, setIsUserMenuOpen] = useState(false);
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);
  const [isNotifOpen, setIsNotifOpen] = useState(false);
  const [unreadCount, setUnreadCount] = useState(0);
  const [canInstallPwa, setCanInstallPwa] = useState(() =>
    typeof window !== 'undefined' && Boolean(window.__sciDeferredInstallPrompt)
  );
  const dropdownRef = useRef(null);
  const mobileMenuRef = useRef(null);

  useEffect(() => {
    const syncPwa = () => setCanInstallPwa(Boolean(window.__sciDeferredInstallPrompt));
    window.addEventListener('sci-pwa-install-available', syncPwa);
    window.addEventListener('sci-pwa-installed', syncPwa);
    return () => {
      window.removeEventListener('sci-pwa-install-available', syncPwa);
      window.removeEventListener('sci-pwa-installed', syncPwa);
    };
  }, []);

  const handleInstallPwaFromMenu = async () => {
    setIsUserMenuOpen(false);
    const promptEvt = window.__sciDeferredInstallPrompt;
    if (!promptEvt) return;
    try {
      await promptEvt.prompt();
      const choice = await promptEvt.userChoice;
      if (choice?.outcome === 'accepted') {
        window.__sciDeferredInstallPrompt = null;
        setCanInstallPwa(false);
      }
    } catch (_) {}
  };

  const rawDisplayName = typeof currentUser === 'object' && currentUser !== null
    ? (currentUser?.name || (currentUser?.prenom ? `${currentUser.prenom} ${currentUser.nom || 'Jamet'}` : ''))
    : (typeof currentUser === 'string' ? currentUser : '');
  const displayName = rawDisplayName
    ? rawDisplayName
        .replace(/Maman\s*\(\s*[ÉE]lisabeth\s*\)\s*Jamet/gi, 'Élisabeth Jamet')
        .replace(/\bMaman\s+Jamet\b/gi, 'Élisabeth Jamet')
        .replace(/\bMaman\b/gi, 'Élisabeth')
        .trim()
    : 'Associé';

  useEffect(() => {
    function handleClickOutside(event) {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target)) {
        setIsUserMenuOpen(false);
      }
      if (mobileMenuRef.current && !mobileMenuRef.current.contains(event.target)) {
        setIsMobileMenuOpen(false);
      }
    }

    function handleKeyDown(event) {
      if (event.key === 'Escape') {
        setIsUserMenuOpen(false);
        setIsMobileMenuOpen(false);
        setIsNotifOpen(false);
      }
    }

    document.addEventListener('mousedown', handleClickOutside);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, []);

  const handleTabClick = (item) => {
    if (setActiveTab) {
      setActiveTab(item.id);
    }
    if (onNavigate) {
      onNavigate(item.path, item.id);
    }
    setIsMobileMenuOpen(false);
    setIsUserMenuOpen(false);
  };

  const isItemActive = (item) => {
    if (activeTab === item.id) return true;
    if (
      item.id === 'mr-collins' &&
      (activeTab === 'mr-collins' || activeTab === 'grille-pain' || activeTab === 'toaster' || activeTab === 'assistant' || activeTab === '')
    ) {
      return true;
    }
    if (item.id === 'home' && (activeTab === 'home' || activeTab === 'dashboard' || activeTab === 'tableau-de-bord')) return true;
    if (item.id === 'sejour' && (activeTab === 'sejour' || activeTab === 'vademecum')) return true;
    if (item.id === 'calendrier' && (activeTab === 'calendrier' || activeTab === 'reservations')) return true;
    if (item.id === 'taches' && (activeTab === 'taches' || activeTab === 'tasks')) return true;
    if (item.id === 'tricount' && (activeTab === 'comptes' || activeTab === 'tricount')) return true;
    if (item.id === 'admin' && activeTab === 'admin') return true;
    return false;
  };

  return (
    <header className="sticky top-0 inset-x-0 z-[60] bg-[#FAF8F2]/95 backdrop-blur-md border-b border-[#D6CEBE] shadow-[0_1px_10px_rgba(27,77,62,0.06)] transition-colors print:hidden">
      <div className="h-16 sm:h-18 max-w-[1360px] mx-auto px-4 lg:px-6 xl:px-10 flex items-center justify-between gap-3 xl:gap-5">
        
        {/* Brand Logo & Title */}
        <div
          onClick={() => handleTabClick(NAV_ITEMS[0])}
          className="flex items-center gap-2.5 shrink-0 cursor-pointer select-none group"
        >
          <HouseHLogo className="w-9 h-9" />
          <div className="hidden sm:flex flex-col">
            <span className="hidden sm:block font-serif text-base xl:text-lg font-semibold text-[#153C30] leading-tight tracking-tight whitespace-nowrap">
              Domaine d’Hellenvilliers
            </span>
          </div>
        </div>

        {/* Center Nav Items (Carnet de Domaine Pill Navigation) */}
        <nav
          className="hidden lg:flex items-center gap-0.5 xl:gap-1 bg-[#F2EFE7] border border-[#DFD8C8] p-1 rounded-full"
          data-active-classes="bg-[#1B4D3E] text-[#FAF8F2] font-semibold rounded-full"
        >
          {NAV_ITEMS.map((item) => {
            const isActive = isItemActive(item);

            return (
              <button
                key={item.id}
                type="button"
                onClick={() => handleTabClick(item)}
                className={`px-3 xl:px-3.5 py-1.5 rounded-full text-xs xl:text-sm whitespace-nowrap transition-all cursor-pointer ${
                  isActive
                    ? 'bg-[#1B4D3E] text-[#FAF8F2] font-semibold shadow-2xs'
                    : 'text-[#4A554F] hover:text-[#153C30] hover:bg-[#E5EFE9]/70 font-medium'
                }`}
              >
                {item.label}
              </button>
            );
          })}
        </nav>

        {/* Action Toolbar : [🔔 Notifications] [⚙️ Paramètres] [📊 Statistiques] [👤 Profil] */}
        <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
          <div className="hidden 2xl:flex flex-col text-right mr-1">
            <span className="text-xs text-on-surface leading-tight font-semibold whitespace-nowrap">
              {displayName}
            </span>
          </div>


          {/* 1. Bouton [🔔 Notifications] avec NotificationBell factorisé (Annotation 13) */}
          <NotificationBell
            currentUser={currentUser}
            onViewEmail={onViewEmail}
            onOpenVoteModal={onOpenVoteModal}
            onOpenTaskModal={onOpenTaskModal}
            onOpenBookingModal={onOpenBookingModal}
            onNavigate={onNavigate}
            setActiveTab={setActiveTab}
            isOpen={isNotifOpen}
            setIsOpen={setIsNotifOpen}
            onUnreadCountChange={setUnreadCount}
          />

          {/* 2. Bouton [⚙️ Paramètres] */}
          <button
            type="button"
            onClick={() => {
              if (setActiveTab) setActiveTab('parametres');
              if (onNavigate) onNavigate('/parametres', 'parametres');
              setIsUserMenuOpen(false);
              setIsNotifOpen(false);
            }}
            className={`w-9 h-9 rounded-full flex items-center justify-center transition-all cursor-pointer ${
              activeTab === 'parametres'
                ? 'bg-sage-soft text-primary ring-2 ring-primary/40 shadow-xs font-bold'
                : 'bg-canvas-slate hover:bg-sage-soft/70 text-on-surface-variant hover:text-primary border border-border-subtle shadow-xs'
            }`}
            title="Paramètres & Préférences"
            aria-label="Paramètres & Préférences"
          >
            <span className="material-symbols-outlined text-[19px]">settings</span>
          </button>

          {/* 3. Bouton [📊 Statistiques] */}
          <button
            type="button"
            onClick={() => {
              if (setActiveTab) setActiveTab('statistiques');
              if (onNavigate) onNavigate('/statistiques', 'statistiques');
              setIsUserMenuOpen(false);
              setIsNotifOpen(false);
            }}
            className={`w-9 h-9 rounded-full flex items-center justify-center transition-all cursor-pointer ${
              activeTab === 'statistiques'
                ? 'bg-sage-soft text-primary ring-2 ring-primary/40 shadow-xs font-bold'
                : 'bg-canvas-slate hover:bg-sage-soft/70 text-on-surface-variant hover:text-primary border border-border-subtle shadow-xs'
            }`}
            title="Statistiques & Finances"
            aria-label="Statistiques & Finances"
          >
            <span className="material-symbols-outlined text-[19px]">bar_chart</span>
          </button>

          {/* 4. Bouton [👤 Profil] avec menu déroulant */}
          <div className="relative" ref={dropdownRef}>
            <button
              type="button"
              onClick={() => {
                setIsUserMenuOpen(!isUserMenuOpen);
                setIsNotifOpen(false);
              }}
              className="w-9 h-9 rounded-full bg-primary hover:bg-primary-container text-white flex items-center justify-center ring-2 ring-primary/20 shadow-sm transition-all focus:outline-none focus:ring-2 focus:ring-emerald-500 cursor-pointer"
              title="Menu profil"
              aria-label="Menu profil"
            >
              <span className="material-symbols-outlined text-[18px]">person</span>
            </button>

            {/* User Profile Dropdown Menu */}
            {isUserMenuOpen && (
              <div className="absolute right-0 top-full mt-2 w-56 rounded-2xl bg-white shadow-xl border border-border-subtle py-2 z-50 animate-in fade-in zoom-in-95 duration-150">
                <div className="px-4 py-2 border-b border-slate-100">
                  <p className="text-xs text-on-surface-variant">Connecté en tant que</p>
                  <p className="font-bold text-sm text-emerald-950 truncate">{displayName}</p>
                </div>

                {canInstallPwa && (
                  <div className="border-b border-slate-100 py-1">
                    <button
                      type="button"
                      onClick={handleInstallPwaFromMenu}
                      className="w-full px-4 py-2.5 text-left text-xs font-bold text-emerald-800 hover:bg-sage-soft flex items-center gap-2 transition-colors cursor-pointer"
                    >
                      <span className="material-symbols-outlined text-[18px]">install_mobile</span>
                      Installer l’application
                    </button>
                  </div>
                )}

                <div className="pt-1">
                  <button
                    type="button"
                    onClick={() => {
                      setIsUserMenuOpen(false);
                      if (onLogout) onLogout();
                    }}
                    className="w-full px-4 py-2.5 text-left text-xs font-bold text-error hover:bg-error-container/30 flex items-center gap-2 transition-colors cursor-pointer"
                  >
                    <span className="material-symbols-outlined text-[18px]">logout</span>
                    Se déconnecter
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* Mobile Menu Hamburger Button */}
          <button
            type="button"
            onClick={() => setIsMobileMenuOpen(!isMobileMenuOpen)}
            className="lg:hidden w-9 h-9 rounded-xl bg-canvas-slate hover:bg-surface-container border border-border-subtle text-forest-deep flex items-center justify-center transition-all focus:outline-none focus:ring-2 focus:ring-emerald-500 cursor-pointer"
            title="Menu de navigation"
            aria-label="Menu de navigation"
          >
            <span className="material-symbols-outlined text-[20px]">
              {isMobileMenuOpen ? 'close' : 'menu'}
            </span>
          </button>
        </div>

      </div>

      {/* Fluid Mobile Navigation Drawer */}
      {isMobileMenuOpen && (
        <div ref={mobileMenuRef} className="lg:hidden border-t border-border-subtle bg-surface-container-lowest/98 backdrop-blur-xl px-6 py-3 shadow-md animate-in slide-in-from-top-2 duration-150">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {NAV_ITEMS.map((item) => {
              const active = isItemActive(item);
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => handleTabClick(item)}
                  className={`p-3 rounded-xl text-left font-label-md text-xs font-semibold flex items-center gap-2 transition-all cursor-pointer ${
                    active
                      ? 'bg-sage-soft text-primary font-bold shadow-xs'
                      : 'text-on-surface hover:bg-canvas-slate'
                  }`}
                >
                  <span className={`material-symbols-outlined text-[18px] ${active ? 'text-primary' : 'text-outline'}`}>
                    {item.icon}
                  </span>
                  <span className="truncate">{item.label}</span>
                </button>
              );
            })}
            {/* Bouton Notifications dans le menu mobile */}
            <button
              type="button"
              onClick={() => {
                setIsMobileMenuOpen(false);
                setIsNotifOpen(true);
              }}
              className="p-3 rounded-xl text-left font-label-md text-xs font-semibold flex items-center gap-2 transition-all cursor-pointer text-on-surface hover:bg-canvas-slate"
            >
              <span className="material-symbols-outlined text-[18px] text-outline">
                notifications
              </span>
              <span className="truncate">Notifications {unreadCount > 0 ? `(${unreadCount})` : ''}</span>
            </button>
            {/* Bouton Paramètres dans le menu mobile */}
            <button
              type="button"
              onClick={() => {
                setIsMobileMenuOpen(false);
                if (setActiveTab) setActiveTab('parametres');
                if (onNavigate) onNavigate('/parametres', 'parametres');
              }}
              className={`p-3 rounded-xl text-left font-label-md text-xs font-semibold flex items-center gap-2 transition-all cursor-pointer ${
                activeTab === 'parametres'
                  ? 'bg-sage-soft text-primary font-bold shadow-xs'
                  : 'text-on-surface hover:bg-canvas-slate'
              }`}
            >
              <span className={`material-symbols-outlined text-[18px] ${activeTab === 'parametres' ? 'text-primary' : 'text-outline'}`}>
                settings
              </span>
              <span className="truncate">Paramètres</span>
            </button>
            {/* Bouton Statistiques dans le menu mobile */}
            <button
              type="button"
              onClick={() => {
                setIsMobileMenuOpen(false);
                if (setActiveTab) setActiveTab('statistiques');
                if (onNavigate) onNavigate('/statistiques', 'statistiques');
              }}
              className={`p-3 rounded-xl text-left font-label-md text-xs font-semibold flex items-center gap-2 transition-all cursor-pointer ${
                activeTab === 'statistiques'
                  ? 'bg-sage-soft text-primary font-bold shadow-xs'
                  : 'text-on-surface hover:bg-canvas-slate'
              }`}
            >
              <span className={`material-symbols-outlined text-[18px] ${activeTab === 'statistiques' ? 'text-primary' : 'text-outline'}`}>
                bar_chart
              </span>
              <span className="truncate">Statistiques</span>
            </button>
          </div>
        </div>
      )}
    </header>
  );
}
