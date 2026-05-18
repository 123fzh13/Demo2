/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: [
          "Inter",
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          "BlinkMacSystemFont",
          "Segoe UI",
          "sans-serif"
        ]
      },
      colors: {
        ink: "#17202a",
        line: "#d9e2ec",
        mist: "#f6f8fb",
        accent: "#2563eb",
        success: "#148a5b",
        warning: "#b45309"
      }
    }
  },
  plugins: []
};
