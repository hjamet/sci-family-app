import React from 'react';
import {
  MIN_SCALE_SCORE,
  MAX_SCALE_SCORE,
  clampScaleScore,
  getScaleColor,
} from '../../utils/taskTaxonomy';

/**
 * Curseur continu/entier 1..10 réutilisable (« Carnet de Domaine ») :
 * - Change de couleur de façon fluide du vert sauge (1) à la terre cuite soutenue (10).
 * - Utilisé de manière DRY pour la Difficulté (points) ET l'Urgence dans TaskDetailModal et Mr. Collins.
 */
export default function ScaleSlider({
  label,
  value = 5,
  onChange,
  descriptor = '',
  unit = '/10',
  minLabel = '1 · Min',
  maxLabel = '10 · Max',
  disabled = false,
  compact = false,
  id,
}) {
  const score = clampScaleScore(value, 5);
  const color = getScaleColor(score);
  const pct = ((score - MIN_SCALE_SCORE) / (MAX_SCALE_SCORE - MIN_SCALE_SCORE)) * 100;

  const trackBg = `linear-gradient(90deg, #2B7A5B 0%, #689343 35%, #B17D26 65%, #C45328 85%, #9D2C28 100%)`;
  const fillMaskBg = `linear-gradient(90deg, ${color.hex} 0%, ${color.hex} ${pct}%, #DDD6C6 ${pct}%, #DDD6C6 100%)`;

  return (
    <div
      className={`rounded-[10px] border transition-colors duration-200 ${
        compact ? 'p-3 space-y-2' : 'p-3.5 sm:p-4 space-y-2.5'
      }`}
      style={{
        backgroundColor: color.softBg,
        borderColor: color.border,
      }}
    >
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <label
          htmlFor={id}
          className="text-xs sm:text-[13px] font-bold tracking-tight"
          style={{ color: color.text }}
        >
          {label}
        </label>

        <div className="flex items-center gap-2">
          {descriptor && (
            <span
              className="text-[11px] font-semibold"
              style={{ color: color.text }}
            >
              {descriptor}
            </span>
          )}
          <span
            className="inline-flex items-baseline gap-0.5 px-2.5 py-0.5 rounded-[6px] font-tabular text-xs font-bold text-[#FAF8F2] shadow-2xs transition-colors duration-200"
            style={{ backgroundColor: color.hex }}
          >
            <span>{score}</span>
            <span className="text-[10px] opacity-90">{unit}</span>
          </span>
        </div>
      </div>

      <div className="relative pt-0.5 pb-1">
        <input
          id={id}
          type="range"
          min={MIN_SCALE_SCORE}
          max={MAX_SCALE_SCORE}
          step={1}
          disabled={disabled}
          value={score}
          onChange={(e) => onChange && onChange(clampScaleScore(e.target.value, score))}
          className="domain-scale-slider disabled:opacity-50 disabled:cursor-not-allowed"
          style={{
            '--slider-accent': color.hex,
            background: disabled ? fillMaskBg : `linear-gradient(90deg, transparent ${pct}%, rgba(250, 248, 242, 0.78) ${pct}%), ${trackBg}`,
          }}
        />

        {/* Graduations cliquables 1..10 */}
        <div className="flex items-center justify-between mt-1.5 px-0.5">
          {Array.from({ length: MAX_SCALE_SCORE }, (_, idx) => idx + 1).map((tick) => {
            const isCurrent = tick === score;
            return (
              <button
                key={tick}
                type="button"
                disabled={disabled}
                onClick={() => onChange && onChange(tick)}
                className={`w-5 h-5 rounded-full font-tabular text-[10px] font-semibold flex items-center justify-center transition-all cursor-pointer disabled:cursor-not-allowed ${
                  isCurrent ? 'text-[#FAF8F2] scale-110 shadow-2xs' : 'hover:bg-black/5'
                }`}
                style={
                  isCurrent
                    ? { backgroundColor: color.hex }
                    : { color: color.text, opacity: 0.72 }
                }
              >
                {tick}
              </button>
            );
          })}
        </div>
      </div>

      {!compact && (
        <div
          className="flex items-center justify-between text-[10.5px] font-medium opacity-80"
          style={{ color: color.text }}
        >
          <span>{minLabel}</span>
          <span>{maxLabel}</span>
        </div>
      )}
    </div>
  );
}
