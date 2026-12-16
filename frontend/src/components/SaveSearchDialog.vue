<script setup lang="ts">
import { ref, watch } from "vue";
import {
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogOverlay,
  DialogPortal,
  DialogRoot,
  DialogTitle,
} from "reka-ui";
import { useI18n } from "../lib/i18n";

const props = defineProps<{
  open: boolean;
  defaultName?: string;
  busy?: boolean;
  error?: string;
}>();
const emit = defineEmits<{
  (e: "update:open", value: boolean): void;
  (e: "save", name: string): void;
}>();

const { t } = useI18n();
const name = ref("");

watch(
  () => [props.open, props.defaultName] as const,
  ([open, defaultName]) => {
    if (open) name.value = defaultName || "";
  },
  { immediate: true },
);

function save() {
  const value = name.value.trim();
  if (!value) return;
  emit("save", value);
}
</script>

<template>
  <DialogRoot :open="open" @update:open="emit('update:open', $event)">
    <DialogPortal>
      <DialogOverlay class="fixed inset-0 z-[70] bg-black/55 backdrop-blur-sm" />
      <DialogContent
        class="fixed left-1/2 top-1/2 z-[71] w-[calc(100%-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 rounded-3xl border border-line/60 bg-panel/95 p-5 shadow-depth-overlay backdrop-blur-xl outline-none"
      >
        <DialogTitle class="text-title font-semibold">{{ t("search.saveTitle") }}</DialogTitle>
        <DialogDescription class="mt-1 text-meta text-muted">
          {{ t("search.saveHint") }}
        </DialogDescription>
        <input
          v-model="name"
          class="input mt-3"
          :placeholder="t('search.saveNamePlaceholder')"
          :aria-label="t('search.saveName')"
          @keydown.enter.prevent="save"
        />
        <p v-if="error" class="mt-2 text-meta text-danger">{{ error }}</p>
        <div class="mt-4 flex justify-end gap-2">
          <DialogClose as-child>
            <button type="button" class="btn-ghost">{{ t("common.cancel") }}</button>
          </DialogClose>
          <button type="button" class="btn-primary" :disabled="busy || !name.trim()" @click="save">
            {{ busy ? t("common.saving") : t("common.save") }}
          </button>
        </div>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
