"use client";
import { useState, useEffect } from "react";
import { Moon, Sun } from "lucide-react";
export function Brand() {
  return (
    <span className="cl-brand">
      <svg width="31" height="31" viewBox="0 0 36 36" aria-hidden>
        <rect width="36" height="36" rx="10" fill="#2563eb" />
        <path
          d="M7 20a11 11 0 1 1 20 4"
          stroke="white"
          strokeWidth="3"
          fill="none"
          strokeLinecap="round"
        />
        <path
          d="m7 27 8-9 5 4 8-10"
          stroke="#71f2dc"
          strokeWidth="3.2"
          strokeLinecap="round"
          strokeLinejoin="round"
          fill="none"
        />
      </svg>
      CloudLens
    </span>
  );
}
export function ThemeSwitch({ zh = true }: { zh?: boolean }) {
  const [dark, set] = useState(false);
  useEffect(() => set(document.documentElement.dataset.theme === "dark"), []);
  const title = dark
    ? zh
      ? "切换浅色"
      : "Light theme"
    : zh
      ? "切换深色"
      : "Dark theme";
  return (
    <button
      className="cl-icon"
      title={title}
      aria-label={title}
      onClick={() => {
        const theme = dark ? "light" : "dark";
        document.documentElement.dataset.theme = theme;
        delete document.documentElement.dataset.preview;
        set(!dark);
        try {
          localStorage.setItem("cl-theme", theme);
        } catch {}
      }}
    >
      {dark ? <Sun size={17} /> : <Moon size={17} />}
    </button>
  );
}
