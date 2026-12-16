import { ref } from "vue";
import { api } from "./api";

export type ChatWallpaper =
  | "none"
  | "grid"
  | "dots"
  | "soft"
  | "waves"
  | "aurora"
  | "paper"
  | "custom";
export type ChatDensity = "comfortable" | "compact";
export type ChatWallpaperFit = "cover" | "contain" | "tile";
export type AccentPreset = "blue" | "teal" | "violet" | "rose" | "amber" | "emerald";

const WALLPAPER_KEY = "vaultpup.chat.wallpaper";
const DENSITY_KEY = "vaultpup.chat.density";
const ACCENT_KEY = "vaultpup.accent";
const CUSTOM_WALLPAPER_KEY = "vaultpup.chat.wallpaper.custom";
const CUSTOM_BLUR_KEY = "vaultpup.chat.wallpaper.blur";
const CUSTOM_OPACITY_KEY = "vaultpup.chat.wallpaper.opacity";
const CUSTOM_DIM_KEY = "vaultpup.chat.wallpaper.dim";
const CUSTOM_FIT_KEY = "vaultpup.chat.wallpaper.fit";
const WALLPAPER_FITS: readonly ChatWallpaperFit[] = ["cover", "contain", "tile"];

const WALLPAPERS: readonly ChatWallpaper[] = [
  "none",
  "grid",
  "dots",
  "soft",
  "waves",
  "aurora",
  "paper",
  "custom",
];
const DENSITIES: readonly ChatDensity[] = ["comfortable", "compact"];
const ACCENTS: readonly AccentPreset[] = ["blue", "teal", "violet", "rose", "amber", "emerald"];

function readStored<T extends string>(
  key: string,
  allowed: readonly T[],
  fallback: T,
): T {
  try {
    const saved = localStorage.getItem(key);
    if (saved && allowed.includes(saved as T)) return saved as T;
  } catch {}
  return fallback;
}

function readStoredString(key: string): string {
  try {
    return localStorage.getItem(key) || "";
  } catch {
    return "";
  }
}

function readStoredNumber(key: string, fallback: number, min: number, max: number): number {
  try {
    const raw = localStorage.getItem(key);
    if (raw == null || raw === "") return fallback;
    const value = Number(raw);
    if (!Number.isFinite(value)) return fallback;
    return Math.min(max, Math.max(min, value));
  } catch {
    return fallback;
  }
}

function storeNumber(key: string, value: number): void {
  try {
    localStorage.setItem(key, String(value));
  } catch {}
}

export function isAllowedCustomWallpaper(value: string): boolean {
  const text = value.trim();
  if (!text) return false;
  if (text.startsWith("/api/appearance/wallpaper")) return true;
  if (/^data:image\/(?:png|jpe?g|webp|gif|avif);base64,/i.test(text)) return true;
  try {
    const url = new URL(text);
    return url.protocol === "http:" || url.protocol === "https:";
  } catch {
    return false;
  }
}

const wallpaper = ref<ChatWallpaper>(
  readStored(WALLPAPER_KEY, WALLPAPERS, "grid"),
);
const density = ref<ChatDensity>(
  readStored(DENSITY_KEY, DENSITIES, "comfortable"),
);
const accent = ref<AccentPreset>(readStored(ACCENT_KEY, ACCENTS, "blue"));
const customWallpaper = ref<string>(readStoredString(CUSTOM_WALLPAPER_KEY));
const customWallpaperBlur = ref<number>(readStoredNumber(CUSTOM_BLUR_KEY, 0, 0, 24));
const customWallpaperOpacity = ref<number>(readStoredNumber(CUSTOM_OPACITY_KEY, 100, 10, 100));
const customWallpaperDim = ref<number>(readStoredNumber(CUSTOM_DIM_KEY, 0, 0, 80));
const customWallpaperFit = ref<ChatWallpaperFit>(
  readStored(CUSTOM_FIT_KEY, WALLPAPER_FITS, "cover"),
);

function apply(): void {
  const root = document.documentElement;
  root.dataset.chatWallpaper = wallpaper.value;
  root.dataset.chatDensity = density.value;
  if (accent.value === "blue") delete root.dataset.accent;
  else root.dataset.accent = accent.value;

  root.style.setProperty("--chat-wallpaper-blur", `${customWallpaperBlur.value}px`);
  root.style.setProperty("--chat-wallpaper-opacity", String(customWallpaperOpacity.value / 100));
  root.style.setProperty("--chat-wallpaper-dim", String(customWallpaperDim.value / 100));
  if (customWallpaperFit.value === "tile") {
    root.style.setProperty("--chat-wallpaper-size", "auto");
    root.style.setProperty("--chat-wallpaper-repeat", "repeat");
  } else {
    root.style.setProperty("--chat-wallpaper-size", customWallpaperFit.value);
    root.style.setProperty("--chat-wallpaper-repeat", "no-repeat");
  }

  if (wallpaper.value === "custom" && isAllowedCustomWallpaper(customWallpaper.value)) {
    const safe = customWallpaper.value.trim().replace(/"/g, "%22");
    root.style.setProperty("--chat-wallpaper-custom", `url("${safe}")`);
  } else {
    root.style.removeProperty("--chat-wallpaper-custom");
  }
}

export function initAppearance(): void {
  apply();
}

export function setWallpaper(value: ChatWallpaper): void {
  wallpaper.value = value;
  try {
    localStorage.setItem(WALLPAPER_KEY, value);
  } catch {}
  apply();
}

export function setDensity(value: ChatDensity): void {
  density.value = value;
  try {
    localStorage.setItem(DENSITY_KEY, value);
  } catch {}
  apply();
}

export function setAccent(value: AccentPreset): void {
  accent.value = value;
  try {
    localStorage.setItem(ACCENT_KEY, value);
  } catch {}
  apply();
}

export function setCustomWallpaper(value: string): void {
  const next = isAllowedCustomWallpaper(value) ? value.trim() : "";
  customWallpaper.value = next;
  try {
    if (next) localStorage.setItem(CUSTOM_WALLPAPER_KEY, next);
    else localStorage.removeItem(CUSTOM_WALLPAPER_KEY);
  } catch {}
  apply();
}

export function setCustomWallpaperBlur(value: number): void {
  customWallpaperBlur.value = Math.min(24, Math.max(0, Math.round(value)));
  storeNumber(CUSTOM_BLUR_KEY, customWallpaperBlur.value);
  apply();
}

export function setCustomWallpaperOpacity(value: number): void {
  customWallpaperOpacity.value = Math.min(100, Math.max(10, Math.round(value)));
  storeNumber(CUSTOM_OPACITY_KEY, customWallpaperOpacity.value);
  apply();
}

export function setCustomWallpaperDim(value: number): void {
  customWallpaperDim.value = Math.min(80, Math.max(0, Math.round(value)));
  storeNumber(CUSTOM_DIM_KEY, customWallpaperDim.value);
  apply();
}

export function setCustomWallpaperFit(value: ChatWallpaperFit): void {
  if (!WALLPAPER_FITS.includes(value)) return;
  customWallpaperFit.value = value;
  try {
    localStorage.setItem(CUSTOM_FIT_KEY, value);
  } catch {}
  apply();
}

export function resetCustomWallpaperOptions(): void {
  customWallpaperBlur.value = 0;
  customWallpaperOpacity.value = 100;
  customWallpaperDim.value = 0;
  customWallpaperFit.value = "cover";
  storeNumber(CUSTOM_BLUR_KEY, 0);
  storeNumber(CUSTOM_OPACITY_KEY, 100);
  storeNumber(CUSTOM_DIM_KEY, 0);
  try {
    localStorage.setItem(CUSTOM_FIT_KEY, "cover");
  } catch {}
  apply();
}

function storeValue(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {}
}

function applyRemoteState(remote: {
  wallpaper: string;
  accent: string;
  density: string;
  blur: number;
  opacity: number;
  dim: number;
  fit: string;
  custom_url: string;
}): void {
  wallpaper.value = WALLPAPERS.includes(remote.wallpaper as ChatWallpaper)
    ? (remote.wallpaper as ChatWallpaper)
    : "grid";
  accent.value = ACCENTS.includes(remote.accent as AccentPreset)
    ? (remote.accent as AccentPreset)
    : "blue";
  density.value = DENSITIES.includes(remote.density as ChatDensity)
    ? (remote.density as ChatDensity)
    : "comfortable";
  customWallpaperBlur.value = Math.min(24, Math.max(0, Math.round(Number(remote.blur) || 0)));
  customWallpaperOpacity.value = Math.min(100, Math.max(10, Math.round(Number(remote.opacity) || 100)));
  customWallpaperDim.value = Math.min(80, Math.max(0, Math.round(Number(remote.dim) || 0)));
  customWallpaperFit.value = WALLPAPER_FITS.includes(remote.fit as ChatWallpaperFit)
    ? (remote.fit as ChatWallpaperFit)
    : "cover";
  customWallpaper.value = isAllowedCustomWallpaper(remote.custom_url)
    ? remote.custom_url.trim()
    : "";

  storeValue(WALLPAPER_KEY, wallpaper.value);
  storeValue(ACCENT_KEY, accent.value);
  storeValue(DENSITY_KEY, density.value);
  storeNumber(CUSTOM_BLUR_KEY, customWallpaperBlur.value);
  storeNumber(CUSTOM_OPACITY_KEY, customWallpaperOpacity.value);
  storeNumber(CUSTOM_DIM_KEY, customWallpaperDim.value);
  storeValue(CUSTOM_FIT_KEY, customWallpaperFit.value);
  if (customWallpaper.value) storeValue(CUSTOM_WALLPAPER_KEY, customWallpaper.value);
  else {
    try {
      localStorage.removeItem(CUSTOM_WALLPAPER_KEY);
    } catch {}
  }
  apply();
}

function dataUrlToFile(value: string): File | null {
  const match = /^data:(image\/[a-z0-9.+-]+);base64,(.+)$/i.exec(value.trim());
  if (!match) return null;
  try {
    const binary = atob(match[2]);
    const bytes = new Uint8Array(binary.length);
    for (let index = 0; index < binary.length; index += 1) {
      bytes[index] = binary.charCodeAt(index);
    }
    return new File([bytes], "wallpaper", { type: match[1] });
  } catch {
    return null;
  }
}

export async function loadRemoteAppearance(): Promise<void> {
  try {
    const remote = await api.getAppearance();
    if (remote.configured) {
      applyRemoteState(remote);
      return;
    }
    // 旧版本把自定义图片以 data URL 存在本机 localStorage，首次升级时自动迁移到服务器。
    if (customWallpaper.value.startsWith("data:image/")) {
      const file = dataUrlToFile(customWallpaper.value);
      if (file) {
        await api.uploadAppearanceWallpaper(file);
        const updated = await api.updateAppearance({
          wallpaper: wallpaper.value,
          accent: accent.value,
          density: density.value,
          blur: customWallpaperBlur.value,
          opacity: customWallpaperOpacity.value,
          dim: customWallpaperDim.value,
          fit: customWallpaperFit.value,
        });
        applyRemoteState(updated);
      }
    }
  } catch {
    /* 离线或接口异常时保留本地缓存 */
  }
}

export function useAppearance() {
  return {
    wallpaper,
    density,
    accent,
    customWallpaper,
    customWallpaperBlur,
    customWallpaperOpacity,
    customWallpaperDim,
    customWallpaperFit,
    setWallpaper,
    setDensity,
    setAccent,
    setCustomWallpaper,
    setCustomWallpaperBlur,
    setCustomWallpaperOpacity,
    setCustomWallpaperDim,
    setCustomWallpaperFit,
    resetCustomWallpaperOptions,
  };
}
