/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        // Direction artistique « Carnet de Domaine » — Palettes vertes cyprès/sauge & pierre calcaire chaleureuse
        "forest-deep": "#133A2E",
        "primary": "#1B4D3E",
        "primary-container": "#246350",
        "primary-fixed": "#CBE4D7",
        "primary-fixed-dim": "#9EC7B3",
        "on-primary": "#FAF8F2",
        "on-primary-container": "#E4F1EA",
        "on-primary-fixed": "#0D2920",
        "on-primary-fixed-variant": "#1B4D3E",
        "emerald-brand": "#2A6F58",
        "emerald-dark": "#133A2E",
        "emerald-light": "#E5F1EA",

        // Matières papier calcaire, lin & sauge (casse l'effet « trop blanc partout »)
        "sage-soft": "#DCECE3",
        "sage-border": "#9FC6B2",
        "canvas-slate": "#EFECE2",
        "surface": "#F4F0E6",
        "surface-bright": "#FAF8F2",
        "surface-dim": "#DDD5C5",
        "surface-container-lowest": "#FAF8F2",
        "surface-container-low": "#E7E2D5",
        "surface-container": "#DFD9CA",
        "surface-container-high": "#D6CEBC",
        "surface-container-highest": "#CCC3AF",
        "surface-variant": "#E5DFD2",
        "surface-tint": "#1B4D3E",

        // Accents Domaine : laiton, ocre, terre cuite & ardoise
        "domain-cypress": "#1B4D3E",
        "domain-sage": "#DCECE3",
        "domain-moss": "#4B7F5C",
        "domain-terracotta": "#B44D32",
        "domain-brass": "#9A6F26",
        "domain-slate-blue": "#35586C",
        "domain-paper": "#EFECE2",
        "domain-linen": "#FAF8F2",

        // Amber & Warm Accents
        "amber-soft": "#F4E8CD",
        "amber-rich": "#9A6F26",
        "tertiary": "#7A4319",
        "tertiary-container": "#9A5B2A",
        "tertiary-fixed": "#F7DFC9",
        "tertiary-fixed-dim": "#E5B991",
        "on-tertiary": "#FAF8F2",
        "on-tertiary-container": "#FCE9D7",
        "on-tertiary-fixed": "#381B06",
        "on-tertiary-fixed-variant": "#7A4319",

        // Secondary & Botanical Green Accents
        "secondary": "#2B6A53",
        "secondary-container": "#CFE6D9",
        "secondary-fixed": "#D5EADF",
        "secondary-fixed-dim": "#A5CEB9",
        "on-secondary": "#FAF8F2",
        "on-secondary-container": "#153D2F",
        "on-secondary-fixed": "#0F2B21",
        "on-secondary-fixed-variant": "#1F5240",

        // Typography & Architectural Hairlines
        "on-surface": "#1C2420",
        "on-surface-variant": "#4D5750",
        "on-background": "#1C2420",
        "outline": "#747D76",
        "outline-variant": "#C5BCAA",
        "border-subtle": "#D6CEBE",

        // Alerts & Errors
        "error": "#A93B2A",
        "error-container": "#F8E5E0",
        "on-error": "#FAF8F2",
        "on-error-container": "#7C2618",
        "inverse-surface": "#22302A",
        "inverse-on-surface": "#F2EFE6",
        "inverse-primary": "#9EC7B3",

        // Backward compatibility brand tokens
        brand: {
          50: '#eef5f1',
          100: '#d9ece2',
          500: '#2a6f58',
          600: '#1b4d3e',
          700: '#133a2e',
          900: '#0d2920',
        },
        sci: {
          gold: '#9a6f26',
          emerald: '#1b4d3e',
          ruby: '#b44d32',
          violet: '#5b527a',
          slate: '#1c2420',
        }
      },
      borderRadius: {
        "DEFAULT": "0.5rem",
        "default": "0.5rem",
        "sm": "0.25rem",
        "md": "0.375rem",
        "lg": "0.5rem",
        "xl": "0.625rem",
        "2xl": "0.75rem",
        "3xl": "1rem",
        "full": "9999px"
      },
      spacing: {
        "space-xs": "0.5rem",
        "space-sm": "0.75rem",
        "space-md": "1.25rem",
        "space-lg": "2rem",
        "space-xl": "3rem",
        "gutter": "1.5rem",
        "gutter-mobile": "1rem",
        "margin": "3rem",
        "margin-mobile": "1.25rem"
      },
      fontFamily: {
        sans: ['"DM Sans"', 'system-ui', 'sans-serif'],
        serif: ['Fraunces', 'Georgia', 'serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'monospace'],
        "display-lg": ['Fraunces', 'Georgia', 'serif'],
        "headline-lg": ['Fraunces', 'Georgia', 'serif'],
        "headline-md": ['Fraunces', 'Georgia', 'serif'],
        "headline-sm": ['Fraunces', 'Georgia', 'serif'],
        "body-xl": ['"DM Sans"', 'system-ui', 'sans-serif'],
        "body-lg": ['"DM Sans"', 'system-ui', 'sans-serif'],
        "body-md": ['"DM Sans"', 'system-ui', 'sans-serif'],
        "label-lg": ['"DM Sans"', 'system-ui', 'sans-serif'],
        "label-md": ['"DM Sans"', 'system-ui', 'sans-serif'],
        "label-sm": ['"DM Sans"', 'system-ui', 'sans-serif']
      },
      fontSize: {
        "display-lg": ["2.5rem", { lineHeight: "3rem", letterSpacing: "-0.02em", fontWeight: "700" }],
        "headline-lg": ["2rem", { lineHeight: "2.5rem", letterSpacing: "-0.01em", fontWeight: "600" }],
        "headline-md": ["1.5rem", { lineHeight: "2rem", fontWeight: "600" }],
        "headline-sm": ["1.25rem", { lineHeight: "1.75rem", fontWeight: "600" }],
        "body-xl": ["1.125rem", { lineHeight: "1.875rem", fontWeight: "400" }],
        "body-lg": ["1rem", { lineHeight: "1.625rem", fontWeight: "400" }],
        "body-md": ["0.9375rem", { lineHeight: "1.5rem", fontWeight: "400" }],
        "label-lg": ["1.0625rem", { lineHeight: "1.5rem", fontWeight: "600" }],
        "label-md": ["0.9375rem", { lineHeight: "1.375rem", fontWeight: "600" }],
        "label-sm": ["0.875rem", { lineHeight: "1.25rem", fontWeight: "600" }]
      }
    },
  },
  plugins: [],
}
