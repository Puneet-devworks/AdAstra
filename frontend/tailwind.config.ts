import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: "class",
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          50: "#eef4f8",
          100: "#d6e4ed",
          500: "#245a7a",
          600: "#183e55",
          700: "#112e40",
          900: "#0b1e2a",
        },
      },
    },
  },
  plugins: [],
};

export default config;
