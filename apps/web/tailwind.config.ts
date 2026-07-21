import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        ink: "#11231f",
        canvas: "#f5f3ed",
        paper: "#fffdf8",
        evergreen: "#174f43",
        mint: "#78d7b1",
        amber: "#d98e42",
      },
      boxShadow: {
        panel: "0 22px 70px -34px rgba(17, 35, 31, 0.32)",
      },
      fontFamily: {
        sans: ["var(--font-inter)", "ui-sans-serif", "system-ui"],
        display: ["var(--font-manrope)", "ui-sans-serif", "system-ui"],
      },
    },
  },
  plugins: [],
};

export default config;

