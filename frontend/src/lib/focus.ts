/**
 * 页面处于后台/最小化状态时，忽略程序触发的 focus 调用。
 *
 * Edge 等浏览器（尤其已安装 PWA 窗口）最小化后可能仍报告
 * document.hasFocus() 为 true，但会先派发 window blur；因此需要同时
 * 跟踪 visibility、document.hasFocus() 与 window focus/blur 事件，
 * 任一表明窗口不在前台时都拦截程序化聚焦，避免窗口被反复恢复。
 */
let windowFocused = false;

function canFocusProgrammatically(): boolean {
  if (typeof document === "undefined") return true;
  if (document.hidden || document.visibilityState !== "visible") return false;
  if (!windowFocused) return false;
  if (!document.hasFocus()) return false;
  return true;
}

export function installFocusGuard(): void {
  if (typeof window === "undefined" || typeof HTMLElement === "undefined") return;
  const prototype = HTMLElement.prototype;
  const marker = "__tgvFocusGuard";
  if ((prototype.focus as unknown as Record<string, unknown>)[marker]) return;

  windowFocused = document.hasFocus();
  window.addEventListener("focus", () => {
    windowFocused = true;
  });
  window.addEventListener("blur", () => {
    windowFocused = false;
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) windowFocused = false;
    else if (document.hasFocus()) windowFocused = true;
  });

  const original = prototype.focus;
  const guarded = function (this: HTMLElement, options?: FocusOptions): void {
    if (!canFocusProgrammatically()) return;
    original.call(this, options);
  };
  (guarded as unknown as Record<string, unknown>)[marker] = true;
  prototype.focus = guarded;

  const originalWindowFocus = window.focus.bind(window);
  try {
    Object.defineProperty(window, "focus", {
      configurable: true,
      writable: true,
      value: () => {
        if (!canFocusProgrammatically()) return;
        originalWindowFocus();
      },
    });
  } catch {
    /* ignore if browser prevents overriding window.focus */
  }
}
