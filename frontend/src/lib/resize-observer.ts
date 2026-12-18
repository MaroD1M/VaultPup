type ResizeCallback = () => void;

const resizeCallbacks = new Map<Element, ResizeCallback>();
let sharedResizeObserver: ResizeObserver | null = null;

export function observeResize(element: Element, callback: ResizeCallback): () => void {
  if (typeof ResizeObserver === "undefined") {
    window.addEventListener("resize", callback);
    return () => window.removeEventListener("resize", callback);
  }
  if (!sharedResizeObserver) {
    sharedResizeObserver = new ResizeObserver((entries) => {
      for (const entry of entries) {
        resizeCallbacks.get(entry.target)?.();
      }
    });
  }
  resizeCallbacks.set(element, callback);
  sharedResizeObserver.observe(element);
  return () => {
    resizeCallbacks.delete(element);
    sharedResizeObserver?.unobserve(element);
    if (!resizeCallbacks.size) {
      sharedResizeObserver?.disconnect();
      sharedResizeObserver = null;
    }
  };
}
