/** @type {import('tailwindcss').Config} */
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
        // Every token resolves to a CSS variable defined in index.css :root
        ink: {
          DEFAULT: 'var(--color-ink)',
          light: 'var(--color-ink-light)',
          muted: 'var(--color-ink-muted)',
        },
        accent: {
          DEFAULT: 'var(--color-accent)',
          strong: 'var(--color-accent-strong)',
          tint: 'var(--color-accent-tint)',
          // legacy alias used by tag fills
          light: 'var(--color-accent-tint)',
        },
        'on-accent': 'var(--color-on-accent)',
        surface: {
          DEFAULT: 'var(--color-surface)',
          raised: 'var(--color-surface-raised)',
          card: 'var(--color-surface-card)',
          inset: 'var(--color-surface-inset)',
          border: 'var(--color-surface-border)',
          'border-strong': 'var(--color-surface-border-strong)',
        },
      },
    },
  },
  plugins: [],
}
