import { onBeforeUnmount } from "vue";

export function useLongPressMenu(
  open: (x: number, y: number, trigger: HTMLElement | null) => void,
  delay = 550,
) {
  let timer: number | undefined;
  let origin = { x: 0, y: 0 };
  let row: HTMLElement | null = null;
  let suppressClick = false;
  let suppressTimer: number | undefined;

  function clear() {
    if (timer !== undefined) {
      window.clearTimeout(timer);
      timer = undefined;
    }
    row = null;
  }

  function onPointerDown(event: PointerEvent) {
    if (event.pointerType === "mouse" || event.button !== 0) return;
    clear();
    origin = { x: event.clientX, y: event.clientY };
    row = event.currentTarget as HTMLElement | null;
    timer = window.setTimeout(() => {
      timer = undefined;
      suppressClick = true;
      window.clearTimeout(suppressTimer);
      suppressTimer = window.setTimeout(() => {
        suppressClick = false;
      }, 700);
      const trigger = row?.querySelector<HTMLElement>("a, button") ?? row;
      open(origin.x, origin.y, trigger);
    }, delay);
  }

  function onPointerMove(event: PointerEvent) {
    if (timer === undefined) return;
    if (Math.hypot(event.clientX - origin.x, event.clientY - origin.y) > 10) clear();
  }

  function onClickCapture(event: MouseEvent) {
    if (!suppressClick) return;
    suppressClick = false;
    event.preventDefault();
    event.stopPropagation();
  }

  onBeforeUnmount(() => {
    clear();
    window.clearTimeout(suppressTimer);
  });

  return {
    onPointerDown,
    onPointerMove,
    onPointerUp: clear,
    onPointerCancel: clear,
    onClickCapture,
  };
}
