import { computed, ref } from "vue";

export interface BeforeInstallPromptEvent extends Event {
  readonly userChoice: Promise<{ outcome: "accepted" | "dismissed"; platform: string }>;
  prompt: () => Promise<void>;
}

const DISMISS_KEY = "vaultpup.pwa.install.dismissed";

export const installEvent = ref<BeforeInstallPromptEvent | null>(null);
export const installed = ref(false);
export const dismissed = ref(false);
export const promptBusy = ref(false);

export const installAvailable = computed(
  () => !installed.value && !dismissed.value && installEvent.value !== null,
);

export function isStandalone(): boolean {
  if (typeof window === "undefined") return false;
  const displayMode =
    typeof window.matchMedia === "function" &&
    window.matchMedia("(display-mode: standalone)").matches;
  const iosStandalone =
    (navigator as Navigator & { standalone?: boolean }).standalone === true;
  return displayMode || iosStandalone;
}

export function isInstallDismissed(): boolean {
  try {
    return localStorage.getItem(DISMISS_KEY) === "1";
  } catch {
    return false;
  }
}

export function dismissInstall(): void {
  dismissed.value = true;
  try {
    localStorage.setItem(DISMISS_KEY, "1");
  } catch {}
}

export async function promptInstall(): Promise<
  "accepted" | "dismissed" | "unavailable"
> {
  const event = installEvent.value;
  if (!event) return "unavailable";
  promptBusy.value = true;
  try {
    await event.prompt();
    const choice = await event.userChoice;
    installEvent.value = null;
    if (choice.outcome === "accepted") installed.value = true;
    return choice.outcome;
  } catch {
    installEvent.value = null;
    return "unavailable";
  } finally {
    promptBusy.value = false;
  }
}

export function initPwaInstall(): () => void {
  dismissed.value = isInstallDismissed();
  installed.value = isStandalone();

  const onBeforeInstall = (event: Event) => {
    event.preventDefault();
    installEvent.value = event as BeforeInstallPromptEvent;
  };
  const onInstalled = () => {
    installed.value = true;
    installEvent.value = null;
  };
  const media =
    typeof window.matchMedia === "function"
      ? window.matchMedia("(display-mode: standalone)")
      : null;
  const onDisplayModeChange = () => {
    if (!isStandalone()) return;
    installed.value = true;
    installEvent.value = null;
  };

  window.addEventListener("beforeinstallprompt", onBeforeInstall);
  window.addEventListener("appinstalled", onInstalled);
  media?.addEventListener?.("change", onDisplayModeChange);

  return () => {
    window.removeEventListener("beforeinstallprompt", onBeforeInstall);
    window.removeEventListener("appinstalled", onInstalled);
    media?.removeEventListener?.("change", onDisplayModeChange);
  };
}
