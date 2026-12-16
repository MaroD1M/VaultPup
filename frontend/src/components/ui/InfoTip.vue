<script setup lang="ts">
import {
  TooltipArrow,
  TooltipContent,
  TooltipPortal,
  TooltipProvider,
  TooltipRoot,
  TooltipTrigger,
} from "reka-ui";

withDefaults(
  defineProps<{
    content: string;
    label?: string;
    side?: "top" | "right" | "bottom" | "left";
  }>(),
  { label: "", side: "top" },
);
</script>

<template>
  <TooltipProvider :delay-duration="150">
    <TooltipRoot>
      <TooltipTrigger as-child>
        <button
          type="button"
          class="inline-grid h-6 w-6 shrink-0 place-items-center rounded-md text-muted transition-colors hover:bg-panel2 hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
          :aria-label="label || content"
        >
          <svg
            width="14"
            height="14"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
          >
            <circle cx="12" cy="12" r="9" />
            <path d="M12 11v5" />
            <path d="M12 8h.01" />
          </svg>
        </button>
      </TooltipTrigger>
      <TooltipPortal>
        <TooltipContent
          :side="side"
          :side-offset="6"
          :collision-padding="8"
          :aria-label="content"
          class="z-[70] max-w-xs rounded-xl border border-line/60 bg-panel px-3 py-2 text-meta leading-relaxed text-fg2 shadow-depth-overlay"
        >
          {{ content }}
          <TooltipArrow class="fill-panel" />
        </TooltipContent>
      </TooltipPortal>
    </TooltipRoot>
  </TooltipProvider>
</template>
