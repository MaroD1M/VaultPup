<script setup lang="ts">
import { dismissToast, runToastAction, useToasts } from "../../lib/toast";

const toasts = useToasts();
</script>

<template>
  <div
    class="keyboard-lift pointer-events-none fixed inset-x-0 bottom-20 z-[80] flex flex-col items-center gap-2 px-4 sm:bottom-6"
    aria-live="polite"
    aria-atomic="false"
  >
    <div
      v-for="item in toasts.items"
      :key="item.id"
      class="pointer-events-auto flex max-w-[min(100%,28rem)] items-start gap-2 rounded-2xl border px-3.5 py-2 text-meta shadow-depth-overlay backdrop-blur"
      :class="
        item.type === 'error'
          ? 'border-danger/40 bg-danger/15 text-danger'
          : item.type === 'info'
            ? 'border-line bg-panel/95 text-fg2'
            : 'border-success/40 bg-success/15 text-success'
      "
      :role="item.type === 'error' ? 'alert' : 'status'"
    >
      <button
        type="button"
        class="min-w-0 break-words py-0.5 text-left"
        @click="dismissToast(item.id)"
      >
        {{ item.message }}
      </button>
      <button
        v-if="item.action"
        type="button"
        class="shrink-0 rounded-full px-2 py-0.5 font-medium underline decoration-current/40 underline-offset-2 hover:bg-current/10"
        @click="runToastAction(item.id)"
      >
        {{ item.action.label }}
      </button>
    </div>
  </div>
</template>
