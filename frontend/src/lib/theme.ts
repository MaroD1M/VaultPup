import { ref } from "vue";

export type ThemeMode = "system" | "dark" | "light";
export type ResolvedTheme = "dark" | "light";

const STORAGE_KEY = "vaultpup.theme";

function readStored(): ThemeMode {
  const saved = localStorage.getItem(STORAGE_KEY);
  if (saved === "system" || saved === "dark" || saved === "light") return saved;
  return "system";
}

const media = window.matchMedia("(prefers-color-scheme: dark)");
const mode = ref<ThemeMode>(readStored());
const resolved = ref<ResolvedTheme>(resolve(mode.value));

function resolve(value: ThemeMode): ResolvedTheme {
  if (value === "system") return media.matches ? "dark" : "light";
  return value;
}

function apply(): void {
  const next = resolve(mode.value);
  resolved.value = next;
  const root = document.documentElement;
  root.classList.toggle("dark", next === "dark");
  root.dataset.theme = next;
  root.style.colorScheme = next;
  try {
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", next === "dark" ? "#0c0e12" : "#f0ede6");
  } catch {
    /* ignore */
  }
}

export function initTheme(): void {
  apply();
  media.addEventListener("change", () => {
    if (mode.value === "system") apply();
  });
}

export function setTheme(value: ThemeMode): void {
  mode.value = value;
  localStorage.setItem(STORAGE_KEY, value);
  apply();
}

export function useTheme() {
  return { mode, resolved, setTheme };
}
