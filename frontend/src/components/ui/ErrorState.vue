<script setup lang="ts">
import AppIcon from "./AppIcon.vue";
import AppButton from "./AppButton.vue";

withDefaults(
  defineProps<{
    title: string;
    hint?: string;
    retryLabel?: string;
  }>(),
  { hint: "", retryLabel: "Retry" },
);

defineEmits<{ (event: "retry"): void }>();
</script>

<template>
  <div class="mx-auto flex max-w-md flex-col items-center px-6 py-16 text-center" role="alert">
    <div class="mb-4 grid h-12 w-12 place-items-center rounded-2xl bg-danger/10 text-danger">
      <AppIcon name="alert" :size="22" />
    </div>
    <p class="text-body font-medium text-fg">{{ title }}</p>
    <p v-if="hint" class="mt-1.5 text-body leading-6 text-muted">{{ hint }}</p>
    <AppButton class="mt-4" size="sm" @click="$emit('retry')">{{ retryLabel }}</AppButton>
  </div>
</template>
