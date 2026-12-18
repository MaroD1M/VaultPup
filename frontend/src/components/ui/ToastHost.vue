<script setup lang="ts">
import { dismissToast, useToasts } from "../../lib/toast";

const toasts = useToasts();
</script>

<template>
  <div
    class="keyboard-lift pointer-events-none fixed inset-x-0 bottom-20 z-[80] flex flex-col items-center gap-2 px-4 sm:bottom-6"
    aria-live="polite"
    aria-atomic="false"
  >
    <button
      v-for="item in toasts.items"
      :key="item.id"
      type="button"
      class="pointer-events-auto max-w-[min(100%,28rem)] rounded-full border px-3.5 py-2 text-meta shadow-depth-overlay backdrop-blur"
      :class="
        item.type === 'error'
          ? 'border-danger/40 bg-danger/15 text-danger'
          : item.type === 'info'
            ? 'border-line bg-panel/95 text-fg2'
            : 'border-success/40 bg-success/15 text-success'
      "
      :role="item.type === 'error' ? 'alert' : 'status'"
      @click="dismissToast(item.id)"
    >
      {{ item.message }}
    </button>
  </div>
</template>
