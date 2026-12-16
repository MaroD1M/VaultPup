<script setup lang="ts">
import { ref } from "vue";
import AppIcon from "./AppIcon.vue";

const button = ref<HTMLButtonElement | null>(null);
defineExpose({ focus: () => button.value?.focus() });

withDefaults(
  defineProps<{
    icon: string;
    label: string;
    size?: number;
    type?: "button" | "submit" | "reset";
  }>(),
  { size: 18, type: "button" },
);
</script>

<template>
  <button ref="button" :type="type" class="icon-btn" :aria-label="label" :title="label">
    <AppIcon :name="icon" :size="size" />
  </button>
</template>
