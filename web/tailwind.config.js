/** Design tokens from docs/API_AND_UI.md section 2.3. */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        canvas: "#FAFAF8",
        surface: "#FFFFFF",
        line: "#E6E2DE",
        ink: "#151312",
        muted: "#5E5854",
        accent: "#9E1B1E",
        safe: { DEFAULT: "#1F6B4A", bg: "#E8F3EC" },
        approval: { DEFAULT: "#8A5A00", bg: "#FFF4DB" },
        blocked: { DEFAULT: "#2B2B2B", bg: "#ECECEC" },
      },
      fontFamily: {
        sans: ["Inter Variable", "Inter", "system-ui", "sans-serif"],
        mono: ["JetBrains Mono Variable", "JetBrains Mono", "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
};
