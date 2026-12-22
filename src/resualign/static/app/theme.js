import { icon } from "./icons.js";

const STORAGE_KEY = "resualign_theme";

function preferredTheme() {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (stored === "light" || stored === "dark" || stored === "system") {
      return stored;
    }
  } catch {
    /* storage can be unavailable in embedded contexts */
  }
  if (document.documentElement.classList.contains("dark")) {
    return "dark";
  }
  if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {
    return "dark";
  }
  return "light";
}

export function applyTheme(theme) {
  const mode =
    theme === "light" || theme === "dark" || theme === "system"
      ? theme
      : preferredTheme();
  const resolved =
    mode === "system"
      ? window.matchMedia &&
        window.matchMedia("(prefers-color-scheme: dark)").matches
        ? "dark"
        : "light"
      : mode;
  theme = resolved;
  document.documentElement.classList.toggle("dark", theme === "dark");
  document.documentElement.dataset.theme = theme;
  document.documentElement.dataset.themeMode = mode;
  const toggle = document.querySelector("[data-theme-toggle]");
  if (!toggle) return;
  toggle.setAttribute("aria-pressed", String(theme === "dark"));
  const label = toggle.querySelector("[data-theme-label]");
  if (label) {
    label.textContent =
      mode === "system" ? "系统" : theme === "dark" ? "深色" : "浅色";
  }
  const iconMount = toggle.querySelector("[data-theme-icon]");
  if (iconMount) iconMount.innerHTML = icon(theme === "dark" ? "moon" : "sun", 16);
}

export function getThemeMode() {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (stored === "light" || stored === "dark" || stored === "system") {
      return stored;
    }
  } catch {
    /* use resolved system preference when storage is unavailable */
  }
  return "system";
}

export function setThemeMode(mode) {
  if (mode !== "light" && mode !== "dark" && mode !== "system") return;
  try {
    localStorage.setItem(STORAGE_KEY, mode);
  } catch {
    /* keep the in-page choice working when storage is blocked */
  }
  applyTheme(mode);
}

export function toggleTheme() {
  const next =
    document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  try {
    localStorage.setItem(STORAGE_KEY, next);
  } catch {
    /* keep the in-page toggle working when storage is blocked */
  }
  applyTheme(next);
  return next;
}

export function initTheme() {
  applyTheme(preferredTheme());
  return document.documentElement.dataset.theme;
}
