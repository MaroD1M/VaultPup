import { reactive } from "vue";

export interface ConfirmOptions {
  title?: string;
  message: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
}

interface ConfirmState extends ConfirmOptions {
  open: boolean;
  resolve: ((value: boolean) => void) | null;
}

const state = reactive<ConfirmState>({
  open: false,
  message: "",
  resolve: null,
});

export function confirmDialog(options: ConfirmOptions): Promise<boolean> {
  if (state.resolve) {
    state.resolve(false);
    state.resolve = null;
  }
  state.title = options.title;
  state.message = options.message;
  state.confirmLabel = options.confirmLabel;
  state.cancelLabel = options.cancelLabel;
  state.danger = options.danger ?? false;
  state.open = true;
  return new Promise<boolean>((resolve) => {
    state.resolve = resolve;
  });
}

export function resolveConfirm(value: boolean): void {
  state.open = false;
  const resolve = state.resolve;
  state.resolve = null;
  resolve?.(value);
}

export function useConfirmState() {
  return state;
}
