import { reactive } from "vue";

export type ToastType = "success" | "error" | "info";

export interface ToastAction {
  label: string;
  run: () => void | Promise<void>;
}

export interface ToastItem {
  id: number;
  message: string;
  type: ToastType;
  action?: ToastAction;
}

const state = reactive<{ items: ToastItem[] }>({ items: [] });
let seq = 0;

export function showToast(
  message: string,
  type: ToastType = "success",
  ttl = 3600,
  action?: ToastAction,
): number {
  const id = ++seq;
  state.items.push({ id, message, type, action });
  window.setTimeout(() => dismissToast(id), ttl);
  return id;
}

export function dismissToast(id: number): void {
  const index = state.items.findIndex((item) => item.id === id);
  if (index >= 0) state.items.splice(index, 1);
}

export async function runToastAction(id: number): Promise<void> {
  const item = state.items.find((entry) => entry.id === id);
  if (!item?.action) return;
  dismissToast(id);
  try {
    await item.action.run();
  } catch {
    /* action handles its own error feedback */
  }
}

export function useToasts() {
  return state;
}
