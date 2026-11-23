/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
      },
      colors: {
        ink: { 950: "#07090d", 900: "#0b0f15", 850: "#0f141c", 800: "#141a24", 700: "#1d2531", 600: "#2a3442", 500: "#3a4656" },
        signal: { DEFAULT: "#5eead4", dim: "#2dd4bf", deep: "#0f766e" },
        amberx: "#fbbf24",
        rosex: "#fb7185",
      },
      boxShadow: { panel: "0 0 0 1px rgba(148,163,184,0.06), 0 8px 24px -12px rgba(0,0,0,0.5)" },
    },
  },
  plugins: [],
};
