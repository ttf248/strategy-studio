import { DEFAULT_THEME, STUDIO_THEMES, THEME_STORAGE_KEY, resolveThemeId, type ThemeId } from "./theme";

const THEME_EVENT = "studio:theme-change";

export function getThemeSnapshot(): ThemeId {
  return typeof document === "undefined" ? DEFAULT_THEME : resolveThemeId(document.documentElement.dataset.theme);
}

export function getActiveTheme() { return STUDIO_THEMES[getThemeSnapshot()]; }
export function getServerThemeSnapshot(): ThemeId { return DEFAULT_THEME; }

export function setStudioTheme(value: ThemeId): void {
  const id = resolveThemeId(value);
  document.documentElement.dataset.theme = id;
  try { window.localStorage.setItem(THEME_STORAGE_KEY, id); } catch { /* 隐私模式下仍可切换当前页面。 */ }
  window.dispatchEvent(new Event(THEME_EVENT));
}

export function subscribeTheme(listener: () => void): () => void {
  const storage = (event: StorageEvent) => {
    if (event.key !== THEME_STORAGE_KEY && event.key !== null) return;
    document.documentElement.dataset.theme = resolveThemeId(event.newValue);
    listener();
  };
  window.addEventListener(THEME_EVENT, listener);
  window.addEventListener("storage", storage);
  return () => { window.removeEventListener(THEME_EVENT, listener); window.removeEventListener("storage", storage); };
}
