<script setup lang="ts">
import {
  DialogContent,
  DialogDescription,
  DialogOverlay,
  DialogPortal,
  DialogRoot,
  DialogTitle,
} from "reka-ui";
import { useI18n } from "../../lib/i18n";
import { resolveConfirm, useConfirmState } from "../../lib/confirm";

const { t } = useI18n();
const state = useConfirmState();
</script>

<template>
  <DialogRoot :open="state.open" @update:open="(open) => { if (!open) resolveConfirm(false); }">
    <DialogPortal>
      <DialogOverlay class="fixed inset-0 z-[90] bg-black/55 backdrop-blur-sm" />
      <DialogContent
        class="fixed left-1/2 top-1/2 z-[91] w-[calc(100%-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 rounded-3xl border border-line/60 bg-panel/95 p-5 shadow-depth-overlay backdrop-blur-xl outline-none"
        @escape-key-down="resolveConfirm(false)"
      >
        <DialogTitle class="text-title font-semibold">
          {{ state.title || t("common.confirmTitle") }}
        </DialogTitle>
        <DialogDescription class="mt-2 whitespace-pre-wrap text-body text-fg2">
          {{ state.message }}
        </DialogDescription>
        <div class="mt-4 flex justify-end gap-2">
          <button type="button" class="btn-ghost" @click="resolveConfirm(false)">
            {{ state.cancelLabel || t("common.cancel") }}
          </button>
          <button
            type="button"
            :class="state.danger ? 'btn-danger' : 'btn-primary'"
            @click="resolveConfirm(true)"
          >
            {{ state.confirmLabel || t("common.confirm") }}
          </button>
        </div>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
