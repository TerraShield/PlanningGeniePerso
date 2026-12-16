const path = require("node:path");

const root = path.resolve(__dirname, "../..");

module.exports = {
  content: [
    path.join(root, "html/**/*.{html,js}"),
    path.join(root, "templates/**/*.{html,js}"),
    path.join(root, "**/*.py"),
  ],
  theme: {
    extend: {
      colors: {
        marianne: {
          blue: "var(--pg-marianne-blue, #000091)",
          blueHover: "var(--pg-marianne-blue-hover, #1212ff)",
          red: "var(--pg-marianne-red, #e1000f)",
          bg: "var(--pg-marianne-bg, #f5f6fa)",
          surface: "var(--pg-marianne-surface, #ffffff)",
          border: "var(--pg-marianne-border, #d9dce6)",
          text: "var(--pg-marianne-text, #161616)",
          muted: "var(--pg-marianne-muted, #575a66)",
          navy: "var(--pg-marianne-navy, #000091)",
          accent: "var(--pg-marianne-accent, #2563eb)",
        },
      },
    },
  },
  plugins: [],
};
