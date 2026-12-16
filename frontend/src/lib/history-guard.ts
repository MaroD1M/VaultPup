/**
 * Edge 会因页面隐藏时调用 history.replaceState 而把最小化的窗口恢复到前台。
 *
 * Vue Router 的 HTML5 history 会在 visibilitychange(hidden) 时调用
 * replaceState 保存滚动位置，因此这里在 Edge 页面不可见时忽略该类调用，
 * 避免最小化后窗口立即弹回。其它浏览器保持原行为。
 */
const MARKER = "__tgvEdgeHistoryGuard";

export function installEdgeHistoryGuard(): void {
  if (typeof window === "undefined" || typeof document === "undefined") return;
  if (!/\bEdg\//.test(navigator.userAgent)) return;

  const history = window.history;
  const current = history.replaceState as unknown as Record<string, unknown>;
  if (current[MARKER]) return;

  const original = history.replaceState.bind(history);
  const guarded = function (
    data: unknown,
    unused: string,
    url?: string | URL | null,
  ): void {
    if (document.visibilityState === "hidden" || document.hidden) return;
    original(data, unused, url);
  };
  (guarded as unknown as Record<string, unknown>)[MARKER] = true;
  history.replaceState = guarded as History["replaceState"];
}
