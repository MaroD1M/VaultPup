<script setup lang="ts">
import { computed } from "vue";
import { useI18n } from "../../lib/i18n";
import Avatar from "../Avatar.vue";
import IconButton from "../ui/IconButton.vue";
import ChatMediaThumb from "./ChatMediaThumb.vue";
import type { ChatFilter, ChatMediaPreview } from "./chatFilters";

const props = defineProps<{
  chatId: number;
  title: string;
  subtitle?: string;
  counts: Record<ChatFilter, number>;
  filter: ChatFilter;
  recentMedia: ChatMediaPreview[];
}>();

defineEmits<{
  (e: "update:filter", value: ChatFilter): void;
  (e: "open", messageId: number): void;
  (e: "open-gallery"): void;
  (e: "close"): void;
}>();

const { t } = useI18n();

const stats = computed(() => [
  { key: "all", label: t("chat.filterAll"), count: props.counts.all },
  { key: "media", label: t("chat.filterMedia"), count: props.counts.media },
  { key: "files", label: t("chat.filterFiles"), count: props.counts.files },
  { key: "links", label: t("chat.filterLinks"), count: props.counts.links },
]);

const filterOptions = computed(() => [
  { key: "all" as const, label: t("chat.filterAll"), count: props.counts.all },
  { key: "media" as const, label: t("chat.filterMedia"), count: props.counts.media },
  { key: "files" as const, label: t("chat.filterFiles"), count: props.counts.files },
  { key: "links" as const, label: t("chat.filterLinks"), count: props.counts.links },
]);
</script>

<template>
  <aside
    class="flex h-full w-full flex-col border-l border-line/50 bg-panel/80 backdrop-blur-xl"
    role="complementary"
    :aria-label="t('chat.infoTitle')"
  >
    <header
      class="flex min-h-toolbar items-center justify-between gap-2 border-b border-line/50 px-4 py-2"
    >
      <h2 class="text-meta font-semibold text-muted">
        {{ t("chat.infoTitle") }}
      </h2>
      <IconButton
        icon="close"
        :label="t('chat.hideInfo')"
        :size="16"
        @click="$emit('close')"
      />
    </header>

    <div class="min-h-0 flex-1 space-y-5 overflow-y-auto p-4">
      <section class="rounded-2xl border border-line/50 bg-panel2/40 p-3.5">
        <div class="flex items-center gap-3">
          <Avatar kind="chat" :id="chatId" :name="title" :size="46" />
          <div class="min-w-0 flex-1">
            <p class="truncate text-heading font-semibold text-fg">{{ title }}</p>
            <p
              v-if="subtitle"
              class="mt-0.5 truncate text-meta text-muted"
              :title="subtitle"
            >
              {{ subtitle }}
            </p>
          </div>
        </div>

        <dl class="mt-4 grid grid-cols-4 gap-1.5">
          <div
            v-for="stat in stats"
            :key="stat.key"
            class="flex flex-col-reverse rounded-xl bg-panel/70 px-1 py-2 text-center"
          >
            <dt class="truncate text-micro font-medium text-muted">
              {{ stat.label }}
            </dt>
            <dd class="text-body font-semibold tabular-nums text-fg">
              {{ stat.count }}
            </dd>
          </div>
        </dl>
      </section>

      <section>
        <h3 class="section-title mb-2">
          {{ t("chat.filterTitle") }}
        </h3>
        <div class="flex flex-wrap gap-1.5">
          <button
            v-for="option in filterOptions"
            :key="option.key"
            type="button"
            class="inline-flex min-h-[30px] items-center gap-1.5 rounded-full border px-2.5 text-meta transition-colors"
            :class="
              filter === option.key
                ? 'border-accent/40 bg-accent/10 text-accent'
                : 'border-line/60 bg-panel2/50 text-fg2 hover:bg-panel2 hover:text-fg'
            "
            :aria-pressed="filter === option.key"
            @click="$emit('update:filter', option.key)"
          >
            {{ option.label }}
            <span class="tabular-nums text-micro opacity-70">{{ option.count }}</span>
          </button>
        </div>
      </section>

      <section>
        <div class="mb-2 flex items-center justify-between gap-2">
          <h3 class="section-title">
            {{ t("chat.recentMedia") }}
          </h3>
          <button
            v-if="recentMedia.length"
            type="button"
            class="inline-flex min-h-[32px] items-center rounded-full px-2 text-meta font-medium text-accent transition-colors hover:bg-accent/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
            @click="$emit('open-gallery')"
          >
            {{ t("chat.viewAllMedia") }}
          </button>
        </div>
        <div v-if="recentMedia.length" class="grid grid-cols-3 gap-1.5">
          <ChatMediaThumb
            v-for="item in recentMedia"
            :key="item.key"
            :src="item.src"
            :kind="item.kind"
            :has-spoiler="item.hasSpoiler"
            :label="`${t('chat.detail')} · ${item.kind}`"
            @click="$emit('open', item.messageId)"
          />
        </div>
        <p
          v-else
          class="rounded-xl border border-dashed border-line/60 px-3 py-5 text-center text-meta text-muted"
        >
          {{ t("chat.noRecentMedia") }}
        </p>
      </section>
    </div>
  </aside>
</template>
