import React from 'react';

const BANNER_TONES = {
  dashboard: {
    container: 'from-[#F4F8F4] via-[#FAF8F2] to-[#F3ECDC] border-[#D2DDCE]',
    badge: 'bg-[#E5EFE9] border-[#C5D8CD] text-[#1B4D3E]',
  },
  sejour: {
    container: 'from-[#ECF6F0] via-[#F7FAF7] to-[#E6F1EB] border-[#C3DACD]',
    badge: 'bg-[#DCEEE4] border-[#B6D5C4] text-[#153C30]',
  },
  calendrier: {
    container: 'from-[#FCF6E8] via-[#FAF8F2] to-[#F5EBD4] border-[#E2D1AC]',
    badge: 'bg-[#F7EACA] border-[#E1C992] text-[#6E490D]',
  },
  taches: {
    container: 'from-[#EEF4EF] via-[#FAF8F2] to-[#E9EFE5] border-[#C8D8CE]',
    badge: 'bg-[#E2EFE7] border-[#BDD3C5] text-[#1B4D3E]',
  },
  tricount: {
    container: 'from-[#EDF3F6] via-[#FAF8F2] to-[#E8F0EE] border-[#C6D5DF]',
    badge: 'bg-[#E2ECF2] border-[#BCD0DC] text-[#1E3A4A]',
  },
  admin: {
    container: 'from-[#F8EFEA] via-[#FAF8F2] to-[#F3E9E2] border-[#DFC9BF]',
    badge: 'bg-[#F3E2DC] border-[#DDBFB5] text-[#6E2C22]',
  },
};

const HERO_BUTTON_VARIANTS = {
  amber: {
    button: 'bg-[#FBF4E4] hover:bg-[#F5E8C7] text-[#6E490D] border-[#E5D09D]',
    icon: 'text-[#9A6B19]',
  },
  sage: {
    button: 'bg-[#E5EFE9] hover:bg-[#D4E6DC] text-[#153C30] border-[#BBD2C5]',
    icon: 'text-[#1B4D3E]',
  },
  leaf: {
    button: 'bg-[#EDF4EE] hover:bg-[#DDECE0] text-[#1E4B39] border-[#C3D8C8]',
    icon: 'text-[#2E6B52]',
  },
  sand: {
    button: 'bg-[#F5EFE6] hover:bg-[#ECE1D1] text-[#4C3B28] border-[#DACBB5]',
    icon: 'text-[#7A5934]',
  },
  slate: {
    button: 'bg-[#E8EFF3] hover:bg-[#D7E4EC] text-[#1E3A4A] border-[#BFD1DD]',
    icon: 'text-[#35586C]',
  },
  terracotta: {
    button: 'bg-[#F6EBE8] hover:bg-[#EDD9D3] text-[#6E2C22] border-[#DFC0B7]',
    icon: 'text-[#A8382B]',
  },
};

export function HeroActionButton({
  id,
  icon,
  label,
  sublabel = null,
  variant = 'sage',
  onClick,
  disabled = false,
  title,
  className = '',
}) {
  const styles = HERO_BUTTON_VARIANTS[variant] || HERO_BUTTON_VARIANTS.sage;
  return (
    <button
      id={id}
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={title || label}
      className={`group rounded-xl p-3.5 flex items-center gap-2.5 text-left transition-all duration-200 hover:-translate-y-0.5 hover:shadow-sm cursor-pointer border disabled:opacity-45 disabled:pointer-events-none ${styles.button} ${className}`}
    >
      {icon && (
        <span
          className={`material-symbols-outlined text-[21px] shrink-0 transition-transform duration-200 group-hover:scale-105 ${styles.icon}`}
        >
          {icon}
        </span>
      )}
      <span className="flex flex-col min-w-0">
        <span className="text-xs sm:text-sm font-semibold leading-tight">{label}</span>
        {sublabel && (
          <span className="text-[11px] opacity-80 leading-tight mt-0.5">{sublabel}</span>
        )}
      </span>
    </button>
  );
}

export default function PageHeroBanner({
  tone = 'dashboard',
  eyebrow,
  eyebrowIcon = 'forest',
  title,
  subtitle,
  actions = null,
  actionsClassName = 'flex flex-wrap items-stretch gap-2.5 sm:gap-3 shrink-0',
  className = '',
}) {
  const palette = BANNER_TONES[tone] || BANNER_TONES.dashboard;
  return (
    <section
      className={`relative overflow-hidden rounded-xl bg-gradient-to-br p-6 sm:p-7 lg:p-8 shadow-[0_2px_12px_-3px_rgba(27,77,62,0.08)] border ${palette.container} ${className}`}
    >
      <div className="relative z-10 flex flex-col xl:flex-row xl:items-center justify-between gap-5 lg:gap-6">
        <div className="space-y-2 max-w-2xl">
          {eyebrow && (
            <span
              className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full border font-mono text-[11px] uppercase tracking-[0.12em] font-semibold ${palette.badge}`}
            >
              {eyebrowIcon && (
                <span className="material-symbols-outlined text-[14px]">{eyebrowIcon}</span>
              )}
              <span>{eyebrow}</span>
            </span>
          )}
          <h1 className="font-serif text-2xl sm:text-3xl lg:text-4xl text-[#153C30] tracking-tight font-semibold pt-0.5">
            {title}
          </h1>
          {subtitle && (
            <p className="text-sm sm:text-base text-[#4A554F] leading-relaxed">{subtitle}</p>
          )}
        </div>

        {actions && <div className={actionsClassName}>{actions}</div>}
      </div>
    </section>
  );
}
