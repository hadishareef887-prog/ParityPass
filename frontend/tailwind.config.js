/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        obsidian: "#FAF6EF",
        charcoal: "#FFFDF9",
        borderline: "#E5DDD0",
        alabaster: "#1F1A17",
        stone: "#6B5E52",
        gold: "#B87B1E",
        crimson: "#C92A2A",
        sage: "#2D7A4D",
      },
      fontFamily: {
        mono: ['"JetBrains Mono"', "Consolas", "ui-monospace", "SFMono-Regular", "monospace"],
        sans: ['"Inter"', "system-ui", "-apple-system", "sans-serif"],
      },
    },
  },
  plugins: [],
};
