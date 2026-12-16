import { reactive } from "vue";

export type ToastType = "success" | "error" | "info";

export interface ToastItem {
  id: number;
  message: string;
  type: ToastType;
}

const state = reactive<{ items: ToastItem[] }>({ items: [] });
let seq = 0;

export function showToast(message: string, type: ToastType = "success", ttl = 3600): void {
  const id = ++seq;
  state.items.push({ id, message, type });
  window.setTimeout(() => dismissToast(id), ttl);
}

export function dismissToast(id: number): void {
  const index = state.items.findIndex((item) => item.id === id);
  if (index >= 0) state.items.splice(index, 1);
}

export function useToasts() {
  return state;
}
