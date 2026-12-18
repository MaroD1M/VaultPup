<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { api, type PublicMedia, type PublicShare } from "../lib/api";
import { contentTypeLabel, useI18n } from "../lib/i18n";
import { formatDateTime } from "../lib/datetime";
import RichText from "../components/RichText.vue";
import SpoilerMedia from "../components/SpoilerMedia.vue";
import AppButton from "../components/ui/AppButton.vue";
import AppIcon from "../components/ui/AppIcon.vue";
import EmptyState from "../components/ui/EmptyState.vue";
import ListSkeleton from "../components/ui/ListSkeleton.vue";
import BrandLockup from "../components/brand/BrandLockup.vue";
import ShareMediaGallery from "../components/share/ShareMediaGallery.vue";

const route = useRoute();
const { t, locale, setLocale } = useI18n();

const loading = ref(true);
const failed = ref(false);
const failedText = ref("");
const locked = ref(false);
const password = ref("");
const unlockError = ref("");
const data = ref<PublicShare | null>(null);
const galleryOpen = ref(false);

type ShareGalleryCategory = "photo" | "video" | "file";

interface ShareGalleryItem {
  key: string;
  mediaId: number;
  messageId: number;
  kind: string;
  category: ShareGalleryCategory;
  src: string;
  thumb: string | null;
  fileName: string | null;
  mime: string | null;
  sizeBytes: number | null;
  stickerFormat: string | null;
  date: string | null;
  status: string;
  hasSpoiler: boolean;
}

const token = computed(() => String(route.params.token || ""));

const scopeLabel = computed(() => {
  if (data.value?.scope_type === "folder") return t("share.folder");
  if (data.value?.scope_type === "local_message") return t("share.localMessage");
  return t("share.message");
});

const expiryText = computed(() => {
  if (!data.value) return "";
  if (!data.value.expires_at) return t("share.never");
  return t("share.expiresAt", {
    time: formatDateTime(data.value.expires_at),
  });
});

async function load() {
  loading.value = true;
  failed.value = false;
  failedText.value = "";
  locked.value = false;
  unlockError.value = "";
  data.value = null;
  galleryOpen.value = false;
  try {
    data.value = await api.publicShare(token.value, password.value);
  } catch (error: any) {
    if (error?.status === 401) {
      locked.value = true;
      if (password.value) unlockError.value = t("share.unlockFailed");
    } else if (error?.status === 429) {
      failed.value = true;
      failedText.value = t("share.rateLimited");
    } else {
      failed.value = true;
    }
  } finally {
    loading.value = false;
  }
}

function mediaUrl(media: PublicMedia, thumb = false): string {
  return api.publicShareMediaUrl(token.value, media.id, thumb);
}

function formatDate(value: string | null): string {
  return value ? formatDateTime(value, t("common.unknown")) : t("common.unknown");
}

function galleryCategory(media: PublicMedia): ShareGalleryCategory {
  const kind = (media.kind || "").toLowerCase();
  if (kind === "video" || kind === "animation" || kind === "video_note") return "video";
  if (kind === "photo") return "photo";
  if (kind === "sticker") {
    if (media.sticker_format === "tgs" && !media.has_thumb) return "file";
    return media.sticker_format === "webm" ? "video" : "photo";
  }
  return "file";
}

const shareMedia = computed<ShareGalleryItem[]>(() => {
  const items: ShareGalleryItem[] = [];
  for (const message of data.value?.messages ?? []) {
    for (const media of message.media ?? []) {
      const category = galleryCategory(media);
      items.push({
        key: `${message.id}:${media.id}`,
        mediaId: media.id,
        messageId: message.id,
        kind: media.kind,
        category,
        src: mediaUrl(media),
        thumb: media.has_thumb
          ? mediaUrl(media, true)
          : category === "photo" && media.status === "ready"
            ? mediaUrl(media)
            : null,
        fileName: media.file_name ?? null,
        mime: media.mime ?? null,
        sizeBytes: media.size_bytes ?? null,
        stickerFormat: media.sticker_format ?? null,
        date: message.date,
        status: media.status,
        hasSpoiler: media.has_spoiler,
      });
    }
  }
  return items;
});

const galleryPreview = computed(() => shareMedia.value.slice(0, 8));
const galleryRemaining = computed(() =>
  Math.max(0, shareMedia.value.length - galleryPreview.value.length),
);

watch(token, load, { immediate: true });
</script>

<template>
  <div class="safe-frame relative isolate min-h-full overflow-hidden bg-bg text-fg">
    <div class="auth-atmosphere" aria-hidden="true"></div>

    <header class="share-header relative z-10 border-b border-line/50">
      <div class="mx-auto flex max-w-3xl flex-wrap items-center gap-2 px-4 py-3">
        <span class="auth-brand inline-flex">
          <BrandLockup :size="22" compact />
        </span>
        <span class="chip px-2 py-0 text-caption">{{ t("share.readOnly") }}</span>
        <div class="ml-auto flex items-center gap-1 rounded-lg bg-panel2 p-1" :aria-label="t('nav.language')">
          <button
            type="button"
            class="share-lang-btn rounded-md px-2 py-1 text-meta transition-colors"
            :class="locale === 'zh' ? 'bg-panel text-fg shadow-sm' : 'text-muted hover:text-fg'"
            :aria-pressed="locale === 'zh'"
            @click="setLocale('zh')"
          >
            中文
          </button>
          <button
            type="button"
            class="share-lang-btn rounded-md px-2 py-1 text-meta transition-colors"
            :class="locale === 'en' ? 'bg-panel text-fg shadow-sm' : 'text-muted hover:text-fg'"
            :aria-pressed="locale === 'en'"
            @click="setLocale('en')"
          >
            EN
          </button>
        </div>
      </div>
    </header>

    <main class="relative z-10 mx-auto max-w-3xl px-4 py-8">
      <div v-if="loading" class="mx-auto max-w-2xl">
        <ListSkeleton variant="rows" :count="3" :label="t('common.loading')" />
      </div>

      <EmptyState
        v-else-if="locked"
        class="share-state"
        icon="lock"
        :title="t('share.passwordTitle')"
        :hint="t('share.passwordHint')"
      >
        <form class="flex flex-wrap items-center justify-center gap-2" @submit.prevent="load">
          <input
            v-model="password"
            type="password"
            class="input max-w-[16rem]"
            :placeholder="t('share.passwordInputPlaceholder')"
            :aria-label="t('share.password')"
            autocomplete="current-password"
          />
          <AppButton type="submit" variant="primary" :loading="loading">
            {{ t("share.unlock") }}
          </AppButton>
        </form>
        <p v-if="unlockError" class="mt-2 text-meta text-danger" role="alert">{{ unlockError }}</p>
      </EmptyState>

      <EmptyState
        v-else-if="failed || !data"
        class="share-state"
        icon="lock"
        :title="t('share.expiredTitle')"
        :hint="failedText || t('share.expiredHint')"
      >
        <AppButton variant="primary" :loading="loading" @click="load">
          {{ t("common.retry") }}
        </AppButton>
      </EmptyState>

      <template v-else>
        <div class="mb-4 flex flex-wrap items-center gap-2 text-meta text-muted">
          <span class="chip px-2 py-0 text-caption text-fg2">{{ scopeLabel }}</span>
          <span>{{ t("share.messageCount", { count: data.messages.length }) }}</span>
          <span>· {{ expiryText }}</span>
        </div>

        <section
          v-if="shareMedia.length"
          class="share-panel mb-5 rounded-2xl border border-line/60 px-4 py-4"
          :aria-label="t('share.galleryTitle')"
        >
          <div class="mb-2 flex flex-wrap items-center gap-2">
            <h2 class="text-title font-semibold">{{ t("share.galleryTitle") }}</h2>
            <span class="chip px-2 py-0 text-caption text-fg2">
              {{ t("share.galleryCount", { count: shareMedia.length }) }}
            </span>
            <button
              type="button"
              class="ml-auto inline-flex min-h-[44px] items-center gap-1.5 rounded-full px-3 text-meta font-medium text-accent transition-colors hover:bg-accent/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
              aria-haspopup="dialog"
              @click="galleryOpen = true"
            >
              <AppIcon name="inbox" :size="16" />
              {{ t("share.galleryOpen") }}
            </button>
          </div>
          <div class="grid grid-cols-4 gap-1.5 sm:grid-cols-6">
            <button
              v-for="item in galleryPreview"
              :key="item.key"
              type="button"
              class="group relative aspect-square min-h-[44px] min-w-0 overflow-hidden rounded-lg border border-line/60 bg-panel2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus"
              :title="item.fileName || t('media.preview')"
              :aria-label="item.fileName || t('media.preview')"
              @click="galleryOpen = true"
            >
              <img
                v-if="item.thumb"
                :src="item.thumb"
                alt=""
                class="h-full w-full object-cover transition-transform duration-200 group-hover:scale-105"
                loading="lazy"
                decoding="async"
              />
              <span
                v-else
                class="absolute inset-0 grid place-items-center text-muted"
              >
                <svg
                  v-if="item.category === 'video'"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="1.8"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                  class="h-5 w-5"
                  aria-hidden="true"
                >
                  <rect x="3" y="5" width="13" height="14" rx="2" />
                  <path d="m16 10 5-3v10l-5-3" />
                </svg>
                <AppIcon v-else name="inbox" :size="18" />
              </span>
              <span
                v-if="item.category === 'video'"
                class="pointer-events-none absolute inset-0 grid place-items-center"
                aria-hidden="true"
              >
                <span
                  class="grid h-7 w-7 place-items-center rounded-full bg-black/55 text-white"
                >
                  <svg viewBox="0 0 24 24" fill="currentColor" class="h-3.5 w-3.5">
                    <path d="M8 5v14l11-7z" />
                  </svg>
                </span>
              </span>
              <span
                v-if="item.hasSpoiler"
                class="pointer-events-none absolute inset-0 grid place-items-center bg-black/35 text-micro font-semibold text-white backdrop-blur-[2px]"
                aria-hidden="true"
              >
                ◉
              </span>
            </button>
          </div>
          <p v-if="galleryRemaining" class="mt-2 text-right text-meta text-muted">
            {{ t("share.galleryMore", { count: galleryRemaining }) }}
          </p>
        </section>

        <EmptyState
          v-if="data.messages.length === 0"
          class="share-state"
          icon="share"
          :title="t('share.emptyShare')"
        />

        <div v-else class="space-y-3">
          <article
            v-for="m in data.messages"
            :key="m.id"
            class="share-panel rounded-2xl rounded-tl-lg border border-line/60 px-4 py-3.5"
          >
            <div
              v-if="m.reply_to_message_id || m.is_topic_message"
              class="mb-2 flex flex-wrap items-center gap-1.5 text-meta"
            >
              <span
                v-if="m.reply_to_message_id"
                class="rounded-full bg-panel2 px-2 py-0.5 text-muted"
              >
                {{ t("chat.replyTo", { id: m.reply_to_message_id }) }}
              </span>
              <span
                v-if="m.is_topic_message"
                class="chip px-2 py-0 text-caption text-accent"
                :title="
                  m.message_thread_id
                    ? t('chat.topicThread', { id: m.message_thread_id })
                    : t('chat.topic')
                "
              >
                {{ t("chat.topic") }}
              </span>
            </div>

            <blockquote
              v-if="m.quote_text"
              class="mb-2 rounded-lg border-l-2 border-accent/60 bg-panel2/50 px-3 py-1.5 text-meta text-fg2"
              :aria-label="t('chat.quoteLabel')"
            >
              <RichText :text="m.quote_text" class="whitespace-pre-wrap break-words" />
            </blockquote>

            <div class="mb-2 flex flex-wrap items-center gap-2 text-meta text-muted">
              <span
                v-if="m.forward_name && m.forward_kind !== 'none'"
                class="chip px-2 py-0 text-caption text-accent"
              >
                {{ t("chat.forwardFrom", { name: m.forward_name }) }}
              </span>
              <span>{{ m.sender_name || t("chat.unknownSource") }}</span>
              <span>· {{ formatDate(m.date) }}</span>
            </div>

            <div
              v-if="m.media && m.media.length"
              class="mb-2"
              :class="m.media.length > 1 ? 'grid grid-cols-2 gap-2' : 'flex flex-wrap gap-2'"
            >
              <SpoilerMedia
                v-for="media in m.media"
                :key="media.id"
                :id="media.id"
                :kind="media.kind"
                :status="media.status"
                :has-spoiler="media.has_spoiler"
                :width="media.width"
                :height="media.height"
                :url="mediaUrl(media)"
                :thumb-url="mediaUrl(media, true)"
                :has-thumb="media.has_thumb"
                :mime="media.mime"
                :file-name="media.file_name"
                :size-bytes="media.size_bytes"
                :sticker-format="media.sticker_format"
              />
            </div>

            <RichText
              v-if="m.text"
              :text="m.text"
              :entities="m.entities"
              class="whitespace-pre-wrap break-words text-body"
            />
            <p
              v-else-if="!m.media || m.media.length === 0"
              class="text-body text-muted"
            >
              [{{ contentTypeLabel(m.content_type) }}]
            </p>
            <RichText
              v-if="m.caption"
              :text="m.caption"
              :entities="m.caption_entities"
              class="mt-1 whitespace-pre-wrap break-words text-body text-fg2"
            />
          </article>
        </div>
      </template>
    </main>

    <ShareMediaGallery
      :open="galleryOpen"
      :items="shareMedia"
      @close="galleryOpen = false"
    />
  </div>
</template>

<style scoped>
.auth-atmosphere {
  position: absolute;
  inset: 0;
  z-index: 0;
  overflow: hidden;
  pointer-events: none;
}

.auth-atmosphere::before {
  position: absolute;
  inset: -1px;
  content: "";
  background-image:
    linear-gradient(to right, rgb(var(--color-fg) / 0.055) 1px, transparent 1px),
    linear-gradient(to bottom, rgb(var(--color-fg) / 0.055) 1px, transparent 1px);
  background-size: 48px 48px;
  -webkit-mask-image: radial-gradient(ellipse 95% 82% at 50% 0%, #000 0%, transparent 72%);
  mask-image: radial-gradient(ellipse 95% 82% at 50% 0%, #000 0%, transparent 72%);
}

.auth-atmosphere::after {
  position: absolute;
  inset: 0;
  content: "";
  background:
    radial-gradient(44rem 30rem at 8% -10%, rgb(var(--color-accent) / 0.18), transparent 62%),
    radial-gradient(36rem 26rem at 92% 6%, rgb(var(--color-focus) / 0.12), transparent 64%),
    radial-gradient(48rem 32rem at 50% 118%, rgb(var(--color-accent) / 0.1), transparent 66%);
}

.auth-brand {
  animation: auth-brand-in 640ms cubic-bezier(0.22, 1, 0.36, 1) both;
  transform-origin: left center;
}

.auth-brand :deep(.brand-lockup__mark) {
  animation: auth-mark-in 700ms cubic-bezier(0.22, 1, 0.36, 1) both;
}

.share-header {
  background: rgb(var(--color-panel) / 0.78);
  -webkit-backdrop-filter: blur(16px) saturate(1.1);
  backdrop-filter: blur(16px) saturate(1.1);
}

.share-panel {
  border-color: rgb(var(--color-line) / 0.55);
  background: rgb(var(--color-panel) / 0.78);
  box-shadow:
    0 1px 0 rgb(255 255 255 / 0.04) inset,
    0 16px 40px -30px rgb(0 0 0 / 0.45);
  -webkit-backdrop-filter: blur(14px) saturate(1.1);
  backdrop-filter: blur(14px) saturate(1.1);
}

.share-state {
  border: 1px solid rgb(var(--color-line) / 0.85);
  border-radius: 1.25rem;
  background: rgb(var(--color-panel) / 0.72);
  box-shadow: 0 18px 48px -34px rgb(0 0 0 / 0.5);
  -webkit-backdrop-filter: blur(16px) saturate(1.1);
  backdrop-filter: blur(16px) saturate(1.1);
}

.share-lang-btn:focus-visible {
  outline: 2px solid rgb(var(--color-focus));
  outline-offset: 2px;
}

.share-state :deep(.input:focus) {
  border-color: rgb(var(--color-accent));
  box-shadow: 0 0 0 3px rgb(var(--color-focus) / 0.22);
}

main :deep(a:focus-visible) {
  border-radius: 4px;
  outline: 2px solid rgb(var(--color-focus));
  outline-offset: 2px;
}

html[data-theme="light"] .share-panel,
html[data-theme="light"] .share-state {
  background: rgb(var(--color-panel) / 0.76);
  box-shadow:
    0 1px 0 rgb(255 255 255 / 0.8) inset,
    0 16px 36px -28px rgb(var(--color-fg) / 0.32);
}

@supports not ((-webkit-backdrop-filter: blur(1px)) or (backdrop-filter: blur(1px))) {
  .share-header {
    background: rgb(var(--color-panel));
  }
  .share-panel,
  .share-state {
    background: rgb(var(--color-panel));
  }
}

@keyframes auth-brand-in {
  from {
    opacity: 0;
    transform: translateY(8px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@keyframes auth-mark-in {
  from {
    opacity: 0;
    transform: scale(0.72);
  }
  to {
    opacity: 1;
    transform: scale(1);
  }
}

@media (prefers-reduced-motion: reduce) {
  .auth-brand,
  .auth-brand :deep(.brand-lockup__mark) {
    animation: none;
  }
}
</style>
