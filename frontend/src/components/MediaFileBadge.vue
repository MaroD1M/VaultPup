<script setup lang="ts">
import { computed } from "vue";

const props = defineProps<{
  kind: string;
  mime?: string | null;
  fileName?: string | null;
  sizeBytes?: number | null;
}>();

const extension = computed(() => {
  const name = props.fileName || "";
  const dot = name.lastIndexOf(".");
  if (dot >= 0 && dot < name.length - 1) return name.slice(dot + 1).toUpperCase();
  const mime = (props.mime || "").toLowerCase();
  if (mime.includes("pdf")) return "PDF";
  if (mime.includes("zip") || mime.includes("compressed")) return "ZIP";
  if (mime.startsWith("audio/")) return "AUDIO";
  if (mime.startsWith("video/")) return "VIDEO";
  return "";
});

const label = computed(() => props.fileName || props.mime || props.kind);

const sizeLabel = computed(() => {
  const value = props.sizeBytes;
  if (!value || value < 1) return "";
  if (value < 1024) return `${Math.round(value)} B`;
  const units = ["KB", "MB", "GB"];
  let current = value / 1024;
  let unit = 0;
  while (current >= 1024 && unit < units.length - 1) {
    current /= 1024;
    unit += 1;
  }
  return `${current.toFixed(current >= 100 ? 0 : 1)} ${units[unit]}`;
});

const icon = computed(() => {
  if (props.kind === "audio" || props.kind === "voice") return "audio";
  if (props.kind === "video") return "video";
  if (props.kind === "sticker") return "sticker";
  if ((props.mime || "").includes("zip") || (props.mime || "").includes("compressed")) return "archive";
  return "document";
});
</script>

<template>
  <div class="flex min-w-0 items-center gap-2.5">
    <span class="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-panel2 text-accent">
      <svg v-if="icon === 'audio'" viewBox="0 0 24 24" class="h-5 w-5" fill="none" stroke="currentColor" stroke-width="1.8">
        <path d="M9 18V6l10-2v12" stroke-linecap="round" stroke-linejoin="round" />
        <circle cx="6.5" cy="18" r="2.5" />
        <circle cx="16.5" cy="16" r="2.5" />
      </svg>
      <svg v-else-if="icon === 'video'" viewBox="0 0 24 24" class="h-5 w-5" fill="none" stroke="currentColor" stroke-width="1.8">
        <rect x="3" y="5" width="13" height="14" rx="2" />
        <path d="m16 10 5-3v10l-5-3" stroke-linejoin="round" />
      </svg>
      <svg v-else-if="icon === 'archive'" viewBox="0 0 24 24" class="h-5 w-5" fill="none" stroke="currentColor" stroke-width="1.8">
        <path d="M4 7h16v12H4zM3 7l2-3h14l2 3M10 11h4" stroke-linejoin="round" stroke-linecap="round" />
      </svg>
      <svg v-else-if="icon === 'sticker'" viewBox="0 0 24 24" class="h-5 w-5" fill="none" stroke="currentColor" stroke-width="1.8">
        <path d="M5 4h14v9l-6 6H5z" stroke-linejoin="round" />
        <path d="M14 19v-5h5" stroke-linejoin="round" />
      </svg>
      <svg v-else viewBox="0 0 24 24" class="h-5 w-5" fill="none" stroke="currentColor" stroke-width="1.8">
        <path d="M6 3h8l4 4v14H6z" stroke-linejoin="round" />
        <path d="M14 3v5h5M9 13h6M9 17h4" stroke-linecap="round" />
      </svg>
    </span>
    <span class="min-w-0">
      <span class="block truncate text-body text-fg2">{{ label }}</span>
      <span class="block truncate text-meta text-muted">
        {{ extension }}{{ extension && sizeLabel ? " · " : "" }}{{ sizeLabel }}
      </span>
    </span>
  </div>
</template>
