/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: "#15130F",
        paper: "#EDE6D6",
        amber: "#C97A3D",
        brick: "#9C4A2E",
        sage: "#7C8B6F",
        line: "#332F27",
        inkraised: "#1C1A14",
      },
      fontFamily: {
        display: ["Fraunces", "serif"],
        body: ["Inter", "sans-serif"],
        mono: ["IBM Plex Mono", "monospace"],
      },
    },
  },
  plugins: [],
};