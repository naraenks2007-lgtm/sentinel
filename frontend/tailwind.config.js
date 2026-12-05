/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        slatebg: '#0b101b',
        panel: '#111827',
        borderc: '#1f2937',
      },
    },
  },
  plugins: [],
};
