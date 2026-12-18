import { readonly, ref } from "vue";

const appHeight = ref<number | null>(null);
const keyboardInset = ref(0);
const keyboardOpen = ref(false);
let installed = false;
let frame = 0;

function updateViewportMetrics(): void {
  frame = 0;
  if (typeof window === "undefined") return;
  const root = document.documentElement;
  const viewport = window.visualViewport;
  if (!viewport) {
    appHeight.value = null;
    keyboardInset.value = 0;
    keyboardOpen.value = false;
    root.style.removeProperty("--app-height");
    root.style.removeProperty("--keyboard-inset");
    root.classList.remove("keyboard-open");
    return;
  }
  if (viewport.scale > 1.01) return;
  const height = Math.max(1, Math.round(viewport.height));
  const inset = Math.max(
    0,
    Math.round(window.innerHeight - viewport.height - viewport.offsetTop),
  );
  appHeight.value = height;
  keyboardInset.value = inset;
  keyboardOpen.value = inset > 80;
  root.style.setProperty("--app-height", `${height}px`);
  root.style.setProperty("--keyboard-inset", `${inset}px`);
  root.classList.toggle("keyboard-open", keyboardOpen.value);
  if (keyboardOpen.value && (window.scrollX !== 0 || window.scrollY !== 0)) {
    window.scrollTo(0, 0);
  }
}

function scheduleUpdate(): void {
  if (frame) return;
  frame = window.requestAnimationFrame(updateViewportMetrics);
}

export function installViewportMetrics(): void {
  if (installed || typeof window === "undefined") return;
  installed = true;
  window.addEventListener("resize", scheduleUpdate);
  window.addEventListener("orientationchange", scheduleUpdate);
  window.visualViewport?.addEventListener("resize", scheduleUpdate);
  window.visualViewport?.addEventListener("scroll", scheduleUpdate);
  updateViewportMetrics();
}

export function useViewportMetrics() {
  return {
    appHeight: readonly(appHeight),
    keyboardInset: readonly(keyboardInset),
    keyboardOpen: readonly(keyboardOpen),
  };
}
