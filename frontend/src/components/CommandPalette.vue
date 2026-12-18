<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { useI18n } from "../lib/i18n";
import { useTheme } from "../lib/theme";
import AppIcon from "./ui/AppIcon.vue";

type Group = "navigation" | "actions";
type Command = {
  id: string;
  group: Group;
  label: string;
  icon: string;
  hint?: string;
  run: () => void;
};

const props = defineProps<{ open: boolean }>();
const emit = defineEmits<{ (e: "update:open", value: boolean): void }>();

const router = useRouter();
const { t } = useI18n();
const { resolved, setTheme } = useTheme();
const query = ref("");
const active = ref(0);
const input = ref<HTMLInputElement | null>(null);
const panel = ref<HTMLElement | null>(null);
let previousFocus: HTMLElement | null = null;

const commands = computed<Command[]>(() => [
  {
    id: "overview",
    group: "navigation",
    label: t("nav.overview"),
    icon: "overview",
    hint: "G O",
    run: () => void router.push("/"),
  },
  {
    id: "messages",
    group: "navigation",
    label: t("nav.messages"),
    icon: "messages",
    hint: "G I",
    run: () => void router.push("/messages"),
  },
  {
    id: "search",
    group: "navigation",
    label: t("nav.search"),
    icon: "search",
    hint: "G S",
    run: () => void router.push("/search"),
  },
  {
    id: "library",
    group: "navigation",
    label: t("nav.library"),
    icon: "library",
    hint: "G L",
    run: () => void router.push("/library"),
  },
  {
    id: "trash",
    group: "navigation",
    label: t("nav.trash"),
    icon: "trash",
    hint: "G T",
    run: () => void router.push("/trash"),
  },
  {
    id: "access",
    group: "navigation",
    label: t("nav.access"),
    icon: "access",
    hint: "G A",
    run: () => void router.push("/access"),
  },
  {
    id: "jobs",
    group: "navigation",
    label: t("nav.jobs"),
    icon: "jobs",
    hint: "G J",
    run: () => void router.push("/jobs"),
  },
  {
    id: "settings",
    group: "navigation",
    label: t("nav.settings"),
    icon: "settings",
    hint: "G ,",
    run: () => void router.push("/settings"),
  },
  {
    id: "theme",
    group: "actions",
    label: resolved.value === "dark" ? t("palette.themeLight") : t("palette.themeDark"),
    icon: resolved.value === "dark" ? "sun" : "moon",
    run: () => setTheme(resolved.value === "dark" ? "light" : "dark"),
  },
]);

const filtered = computed(() => {
  const value = query.value.trim().toLowerCase();
  if (!value) return commands.value;
  return commands.value.filter((command) =>
    `${command.label} ${command.group}`.toLowerCase().includes(value),
  );
});

const grouped = computed(() =>
  (["navigation", "actions"] as Group[])
    .map((group) => ({
      group,
      items: filtered.value.filter((command) => command.group === group),
    }))
    .filter((entry) => entry.items.length),
);

const flat = computed(() => grouped.value.flatMap((entry) => entry.items));
const activeOptionId = computed(() => {
  const item = flat.value[active.value];
  return item ? `palette-option-${item.id}` : undefined;
});

function groupLabel(group: Group): string {
  return group === "navigation" ? t("palette.navigation") : t("palette.actions");
}

function close() {
  emit("update:open", false);
}

function execute(command: Command) {
  command.run();
  close();
}

function move(delta: number) {
  if (!flat.value.length) return;
  active.value = (active.value + delta + flat.value.length) % flat.value.length;
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === "ArrowDown") {
    event.preventDefault();
    move(1);
  } else if (event.key === "ArrowUp") {
    event.preventDefault();
    move(-1);
  } else if (event.key === "Enter") {
    event.preventDefault();
    const command = flat.value[active.value];
    if (command) execute(command);
  } else if (event.key === "Escape") {
    event.preventDefault();
    close();
  } else if (event.key === "Tab" && panel.value) {
    const focusables = Array.from(
      panel.value.querySelectorAll<HTMLElement>(
        'input, button:not([disabled]), [tabindex]:not([tabindex="-1"])',
      ),
    ).filter((el) => el.offsetParent !== null);
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }
}

watch(query, () => {
  active.value = 0;
});

watch(
  () => props.open,
  async (open) => {
    if (open) {
      previousFocus = document.activeElement as HTMLElement | null;
      query.value = "";
      active.value = 0;
      await nextTick();
      input.value?.focus();
    } else {
      previousFocus?.focus?.();
      previousFocus = null;
    }
  },
);

onBeforeUnmount(() => {
  document.body.style.overflow = "";
});
</script>

<template>
  <Teleport to="body">
    <Transition name="palette">
      <div
        v-if="open"
        class="palette-overlay fixed inset-0 z-[70] flex items-start justify-center bg-black/55 px-4 pt-[12vh] backdrop-blur-sm"
        @click.self="close"
      >
        <section
          ref="panel"
          role="dialog"
          aria-modal="true"
          :aria-label="t('palette.title')"
          class="palette-panel w-full max-w-xl overflow-hidden rounded-3xl border border-line/60 bg-panel/95 shadow-depth-overlay backdrop-blur-xl"
          @keydown="onKeydown"
        >
        <div class="flex items-center gap-2 border-b border-line/50 px-4 py-3.5">
          <AppIcon name="search" :size="18" class="shrink-0 text-muted" />
          <input
            ref="input"
            v-model="query"
            type="text"
            class="min-w-0 flex-1 bg-transparent text-body text-fg outline-none placeholder:text-muted"
            :placeholder="t('palette.placeholder')"
            :aria-label="t('palette.placeholder')"
            role="combobox"
            aria-autocomplete="list"
            aria-controls="palette-listbox"
            :aria-expanded="open"
            :aria-activedescendant="activeOptionId"
            autocomplete="off"
            spellcheck="false"
          />
          <kbd class="hidden rounded border border-line px-1.5 py-0.5 text-micro text-muted sm:block">ESC</kbd>
        </div>

        <div id="palette-listbox" class="max-h-[min(60vh,28rem)] overflow-y-auto p-2" role="listbox">
          <template v-for="entry in grouped" :key="entry.group">
            <p class="section-title px-2 pb-1 pt-2">{{ groupLabel(entry.group) }}</p>
            <button
              v-for="command in entry.items"
              :key="command.id"
              :id="`palette-option-${command.id}`"
              type="button"
              role="option"
              :aria-selected="flat[active]?.id === command.id"
              class="list-row min-h-[44px] rounded-xl text-left"
              :class="flat[active]?.id === command.id ? 'bg-accent/10 text-fg' : ''"
              @mouseenter="active = flat.findIndex((item) => item.id === command.id)"
              @click="execute(command)"
            >
              <AppIcon :name="command.icon" :size="17" class="shrink-0 opacity-75" />
              <span class="min-w-0 flex-1 truncate">{{ command.label }}</span>
              <kbd v-if="command.hint" class="text-micro tracking-wider text-muted">{{ command.hint }}</kbd>
            </button>
          </template>
          <p v-if="!filtered.length" class="px-3 py-8 text-center text-body text-muted">
            {{ t("palette.noResults") }}
          </p>
        </div>

        <p class="border-t border-line/50 px-4 py-2.5 text-meta text-muted">
          {{ t("palette.hint") }}
        </p>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.palette-overlay {
  padding-top: max(12vh, calc(var(--safe-top) + 1rem));
  padding-right: max(1rem, var(--safe-right));
  padding-left: max(1rem, var(--safe-left));
}

.palette-enter-active,
.palette-leave-active {
  transition: opacity 150ms ease;
}

.palette-enter-from,
.palette-leave-to {
  opacity: 0;
}

.palette-enter-active .palette-panel,
.palette-leave-active .palette-panel {
  transition:
    opacity 160ms ease,
    transform 170ms cubic-bezier(0.32, 0.72, 0, 1);
}

.palette-enter-from .palette-panel,
.palette-leave-to .palette-panel {
  opacity: 0;
  transform: translateY(-6px) scale(0.98);
}

@media (prefers-reduced-motion: reduce) {
  .palette-enter-active,
  .palette-leave-active,
  .palette-enter-active .palette-panel,
  .palette-leave-active .palette-panel {
    transition: none;
  }

  .palette-enter-from .palette-panel,
  .palette-leave-to .palette-panel {
    transform: none;
  }
}
</style>
