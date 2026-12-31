/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        canvas: '#0B0E11',
        panel: '#12161C',
        surface: '#171C24',
        hairline: '#1E242D',
        ink: '#E2E8F0',
        meta: '#8B95A5',
        muted: '#5C6675',
        ok: '#10B981',
        warn: '#F59E0B',
        crit: '#EF4444',
        ack: '#64748B',
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', '-apple-system', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
    },
  },
  plugins: [],
};
