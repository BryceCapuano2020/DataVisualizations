/** @type {import('tailwindcss').Config} */

/*
 * Alpha-aware color from a CSS variable.
 *
 * Our color tokens are full hex values living in CSS variables (index.css)
 * because the Vega chart theme reads them at runtime via getComputedStyle and
 * needs real colors, not channel triples. That means the usual Tailwind alpha
 * trick (`rgb(var(--x) / <alpha-value>)`) can't work — so `bg-accent/15` and
 * friends would silently compile to nothing. This helper restores the opacity
 * modifier by emitting `color-mix(...)`, so `text-accent`, `bg-accent/15`,
 * `border-accent/25`, etc. all resolve correctly while the variables stay hex.
 */
const alphaVar = (cssVar) => ({ opacityValue, opacityVariable } = {}) => {
  if (opacityValue !== undefined) {
    return `color-mix(in srgb, var(${cssVar}) calc(${opacityValue} * 100%), transparent)`;
  }
  if (opacityVariable !== undefined) {
    return `color-mix(in srgb, var(${cssVar}) calc(var(${opacityVariable}, 1) * 100%), transparent)`;
  }
  return `var(${cssVar})`;
};

export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      fontFamily: {
        // High-contrast Didone for headlines — WaPo "Postoni" lineage
        display: ['"Playfair Display"', 'Georgia', 'Cambria', 'serif'],
        // Readable editorial serif for dek / captions / body prose
        serif: ['"Source Serif 4"', 'Georgia', 'Cambria', '"Times New Roman"', 'serif'],
        // Franklin Gothic descendant for UI chrome, labels, meta
        sans: ['"Libre Franklin"', 'system-ui', '-apple-system', 'sans-serif'],
      },
      colors: {
        // Every token resolves to a CSS variable defined in index.css :root.
        // Alpha modifiers work via the color-mix helper above.
        ink: {
          DEFAULT: alphaVar('--color-ink'),
          light: alphaVar('--color-ink-light'),
          muted: alphaVar('--color-ink-muted'),
        },
        accent: {
          DEFAULT: alphaVar('--color-accent'),
          strong: alphaVar('--color-accent-strong'),
          // Pre-mixed editorial tint (used for tag fills); kept opaque-as-authored.
          tint: 'var(--color-accent-tint)',
          // legacy alias used by tag fills
          light: 'var(--color-accent-tint)',
        },
        'on-accent': alphaVar('--color-on-accent'),
        surface: {
          DEFAULT: alphaVar('--color-surface'),
          raised: alphaVar('--color-surface-raised'),
          card: alphaVar('--color-surface-card'),
          inset: alphaVar('--color-surface-inset'),
          border: alphaVar('--color-surface-border'),
          'border-strong': alphaVar('--color-surface-border-strong'),
        },
      },
    },
  },
  plugins: [],
}
