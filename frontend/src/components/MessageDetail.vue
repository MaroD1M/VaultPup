<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { api, type Folder, type Reminder, type Tag } from "../lib/api";
import { maskAllMediaState } from "../lib/media-preference";
import { contentTypeLabel, useI18n } from "../lib/i18n";
import { formatDateTime } from "../lib/datetime";
import RichText from "./RichText.vue";
import SpoilerMedia from "./SpoilerMedia.vue";
import ShareLinkPanel from "./ShareLinkPanel.vue";
import MessageLocalReplies from "./MessageLocalReplies.vue";
import Avatar from "./Avatar.vue";
import { confirmDialog, useConfirmState } from "../lib/confirm";
import { lockBodyScroll } from "../lib/scroll-lock";

interface MsgEntity {
  type: string;
  offset: number;
  length: number;
  url?: string;
  language?: string;
  custom_emoji_id?: string;
  user_id?: number;
}

interface MediaItem {
  id: number;
  kind: string;
  status: string;
  has_spoiler: boolean;
  width: number | null;
  height: number | null;
  duration: number | null;
  mime: string | null;
  file_name: string | null;
  size_bytes: number | null;
  sticker_format: string | null;
  has_thumb: boolean;
  url: string;
  thumb_url: string;
}

interface Detail {
  id: number;
  tg_chat_id: number | null;
  content_type: string;
  text: string | null;
  caption: string | null;
  date: string;
  sender_name: string | null;
  forward_kind: string;
  forward_name: string | null;
  message_link: string | null;
  media: MediaItem[];
  entities?: MsgEntity[];
  caption_entities?: MsgEntity[];
  media_group_id?: string | null;
  reply_to_message_id?: number | null;
  quote_text?: string | null;
  message_thread_id?: number | null;
  is_topic_message?: boolean;
  tags: Tag[];
  is_favorite: boolean;
  note: string | null;
  local_edited_at?: string | null;
  local_edited_by?: string | null;
  has_original?: boolean;
}

const props = withDefaults(
  defineProps<{
    messageId: number;
    variant?: "modal" | "page" | "inspector";
    autoEdit?: boolean;
  }>(),
  { variant: "modal", autoEdit: false },
);
const isPage = computed(() => props.variant === "page");
const isInspector = computed(() => props.variant === "inspector");
const isModal = computed(() => props.variant === "modal");
const isEmbedded = computed(() => isPage.value || isInspector.value);
const emit = defineEmits<{
  (e: "open"): void;
  (e: "close"): void;
  (e: "changed"): void;
  (e: "deleted"): void;
}>();

const { t } = useI18n();

const panel = ref<HTMLElement | null>(null);
const detail = ref<Detail | null>(null);
const loading = ref(true);
const loadFailed = ref(false);
const forwardLabel = computed(() => {
  const name = detail.value?.forward_name?.trim();
  if (!name || detail.value?.forward_kind === "none") return "";
  if (name === (detail.value?.sender_name || "")) return "";
  return name;
});

const currentTags = ref<Tag[]>([]);
const tagDraft = ref("");
const noteDraft = ref("");
const folders = ref<Folder[]>([]);
const foldersReady = ref(false);
const selectedFolderId = ref<number | null>(null);

const reminders = ref<Reminder[]>([]);
const revisions = ref<any[]>([]);
const reminderDraft = ref("");
const savingReminder = ref(false);
const deletingReminderId = ref<number | null>(null);

const savingFavorite = ref(false);
const savingTags = ref(false);
const savingNote = ref(false);
const addingFolder = ref(false);
const deleting = ref(false);
const editing = ref(false);
const localComposerOpen = ref(false);
type DetailTab = "overview" | "organize" | "share" | "more";
const activeTab = ref<DetailTab>("overview");
const detailTabs = computed<{ key: DetailTab; label: string }[]>(() => [
  { key: "overview", label: t("detail.tabOverview") },
  { key: "organize", label: t("detail.tabOrganize") },
  { key: "share", label: t("detail.tabShare") },
  { key: "more", label: t("detail.tabMore") },
]);

function onDetailTabKeydown(event: KeyboardEvent, index: number) {
  const last = detailTabs.value.length - 1;
  let next: number | null = null;
  if (event.key === "ArrowRight") next = index === last ? 0 : index + 1;
  else if (event.key === "ArrowLeft") next = index === 0 ? last : index - 1;
  else if (event.key === "Home") next = 0;
  else if (event.key === "End") next = last;
  if (next == null) return;
  event.preventDefault();
  activeTab.value = detailTabs.value[next].key;
  void nextTick(() => {
    document
      .querySelectorAll<HTMLElement>("[data-detail-tab]")
      [next as number]?.focus();
  });
}
watch(
  () => props.messageId,
  () => {
    activeTab.value = "overview";
    localComposerOpen.value = false;
    editing.value = false;
    detail.value = null;
    currentTags.value = [];
    reminders.value = [];
    notice.value = "";
    void loadDetail();
    void loadReminders();
  },
);
const savingEdit = ref(false);
const editText = ref("");
const editCaption = ref("");

const notice = ref("");
const noticeType = ref<"ok" | "error">("ok");
const closing = ref(false);
let noticeTimer: number | undefined;
let closeTimer: number | undefined;

function showNotice(message: string, type: "ok" | "error" = "ok") {
  notice.value = message;
  noticeType.value = type;
  window.clearTimeout(noticeTimer);
  noticeTimer = window.setTimeout(() => (notice.value = ""), 3200);
}

let detailSeq = 0;

async function loadDetail() {
  const seq = ++detailSeq;
  const messageId = props.messageId;
  loading.value = true;
  loadFailed.value = false;
  try {
    const data = (await api.getMessage(messageId)) as Detail;
    if (seq !== detailSeq) return;
    detail.value = data;
    currentTags.value = [...(data.tags ?? [])];
    noteDraft.value = data.note ?? "";
    try {
      const revisionData = (await api.getMessageRevisions(messageId)).items || [];
      if (seq !== detailSeq) return;
      revisions.value = revisionData;
    } catch {
      if (seq === detailSeq) revisions.value = [];
    }
    if (props.autoEdit) startEdit();
  } catch {
    if (seq === detailSeq) loadFailed.value = true;
  } finally {
    if (seq === detailSeq) loading.value = false;
  }
}

async function loadFolders() {
  try {
    const data = await api.listFolders();
    folders.value = data.items || [];
  } catch {
    folders.value = [];
  } finally {
    foldersReady.value = true;
  }
}

let reminderSeq = 0;

async function loadReminders() {
  const seq = ++reminderSeq;
  const messageId = props.messageId;
  try {
    const data = await api.listReminders("pending", 200);
    if (seq !== reminderSeq) return;
    reminders.value = (data.items || []).filter(
      (item) => item.message_id === messageId,
    );
  } catch {
    if (seq === reminderSeq) reminders.value = [];
  }
}

function localInputToIso(value: string): string | null {
  if (!value) return null;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return null;
  return parsed.toISOString();
}

async function saveReminder() {
  if (savingReminder.value) return;
  const iso = localInputToIso(reminderDraft.value);
  if (!iso) return;
  savingReminder.value = true;
  try {
    await api.createReminder(props.messageId, iso);
    reminderDraft.value = "";
    await loadReminders();
    showNotice(t("detail.reminderSaved"));
    emit("changed");
  } catch (error) {
    showNotice((error as Error).message || t("detail.saveFailed"), "error");
  } finally {
    savingReminder.value = false;
  }
}

async function removeReminder(id: number) {
  if (deletingReminderId.value != null) return;
  deletingReminderId.value = id;
  try {
    await api.deleteReminder(id);
    await loadReminders();
    showNotice(t("detail.reminderDeleted"));
    emit("changed");
  } catch (error) {
    showNotice((error as Error).message || t("detail.saveFailed"), "error");
  } finally {
    deletingReminderId.value = null;
  }
}

async function toggleFavorite() {
  if (!detail.value || savingFavorite.value) return;
  savingFavorite.value = true;
  try {
    const res = await api.toggleFavorite(props.messageId);
    detail.value.is_favorite = !!res.is_favorite;
    showNotice(t("detail.favoriteSaved"));
    emit("changed");
  } catch {
    showNotice(t("detail.saveFailed"), "error");
  } finally {
    savingFavorite.value = false;
  }
}

function normalizeTagName(value: string): string {
  return value.trim().replace(/^#+/, "").trim();
}

function addTag() {
  const name = normalizeTagName(tagDraft.value);
  if (!name) return;
  const exists = currentTags.value.some(
    (tag) => tag.name.toLowerCase() === name.toLowerCase(),
  );
  if (!exists) currentTags.value.push({ id: 0, name, color: null });
  tagDraft.value = "";
}

function removeTag(index: number) {
  currentTags.value.splice(index, 1);
}

async function saveTags() {
  if (savingTags.value) return;
  savingTags.value = true;
  try {
    const res = await api.setMessageTags(
      props.messageId,
      currentTags.value.map((tag) => tag.name),
    );
    currentTags.value = [...(res.tags ?? [])];
    showNotice(t("detail.tagsSaved"));
    emit("changed");
  } catch {
    showNotice(t("detail.saveFailed"), "error");
  } finally {
    savingTags.value = false;
  }
}

async function saveNote() {
  if (savingNote.value) return;
  savingNote.value = true;
  try {
    const res = await api.setNote(props.messageId, noteDraft.value);
    const note = (res.note ?? null) as string | null;
    if (detail.value) detail.value.note = note;
    noteDraft.value = note ?? "";
    showNotice(t("detail.noteSaved"));
    emit("changed");
  } catch {
    showNotice(t("detail.saveFailed"), "error");
  } finally {
    savingNote.value = false;
  }
}

async function allowSource() {
  try {
    const res = await api.allowMessageSource(props.messageId);
    showNotice(t("detail.allowSourceSaved", { target: res.title || res.tg_id }));
  } catch (error) {
    showNotice((error as Error).message || t("detail.saveFailed"), "error");
  }
}

const canEditContent = computed(() => Boolean(detail.value));

function startEdit() {
  if (!detail.value) return;
  editText.value = detail.value.text ?? "";
  editCaption.value = detail.value.caption ?? "";
  editing.value = true;
}

watch(
  () => props.autoEdit,
  (value) => {
    if (value && detail.value && !editing.value) startEdit();
  },
);

async function saveEdit() {
  if (!detail.value || savingEdit.value) return;
  const body: { text?: string | null; caption?: string | null } = {};
  if (detail.value.text != null) body.text = editText.value;
  if (detail.value.caption != null || detail.value.text == null) {
    body.caption = editCaption.value;
  }
  if (!Object.keys(body).length) return;
  savingEdit.value = true;
  try {
    await api.editMessageContent(props.messageId, body);
    editing.value = false;
    await loadDetail();
    showNotice(t("detail.localEditSaved"));
  } catch (error) {
    showNotice((error as Error).message || t("detail.saveFailed"), "error");
  } finally {
    savingEdit.value = false;
  }
}

async function revertEdit() {
  const ok = await confirmDialog({
    message: t("detail.localRevertConfirm"),
    danger: true,
  });
  if (!ok) return;
  try {
    await api.revertMessageContent(props.messageId);
    await loadDetail();
    showNotice(t("detail.localRevertDone"));
  } catch (error) {
    showNotice((error as Error).message || t("detail.saveFailed"), "error");
  }
}

async function removeMessage() {
  if (deleting.value) return;
  const ok = await confirmDialog({ message: t("detail.deleteConfirm"), danger: true });
  if (!ok) return;
  deleting.value = true;
  try {
    await api.deleteMessage(props.messageId);
    showNotice(t("detail.deleted"));
    emit("deleted");
  } catch (error) {
    showNotice((error as Error).message || t("detail.saveFailed"), "error");
  } finally {
    deleting.value = false;
  }
}

async function addToFolder() {
  if (selectedFolderId.value == null || addingFolder.value) return;
  addingFolder.value = true;
  try {
    const res = await api.addToFolder(selectedFolderId.value, [props.messageId]);
    showNotice(t("detail.folderAdded", { count: res.added ?? 0 }));
    emit("changed");
  } catch {
    showNotice(t("detail.saveFailed"), "error");
  } finally {
    addingFolder.value = false;
  }
}

function close() {
  if (closing.value) return;
  if (isInspector.value) {
    closing.value = true;
    closeTimer = window.setTimeout(() => emit("close"), 160);
    return;
  }
  emit("close");
}

function onBackdrop() {
  if (isModal.value) close();
}

function onKeydown(event: KeyboardEvent) {
  if (document.querySelector("[data-media-lightbox]")) return;
  if (confirmState.open) return;
  if (event.key === "Escape") {
    event.preventDefault();
    close();
    return;
  }
  if (event.key === "Tab" && panel.value && isModal.value) {
    const focusable = panel.value.querySelectorAll<HTMLElement>(
      'a[href], button:not([disabled]), textarea, input, select, [tabindex]:not([tabindex="-1"])',
    );
    if (focusable.length === 0) {
      event.preventDefault();
      panel.value.focus();
      return;
    }
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    const active = document.activeElement as HTMLElement | null;
    if (event.shiftKey) {
      if (active === first || !panel.value.contains(active)) {
        event.preventDefault();
        last.focus();
      }
    } else if (active === last) {
      event.preventDefault();
      first.focus();
    }
  }
}

let previousFocus: HTMLElement | null = null;
let releaseScrollLock: (() => void) | null = null;
const confirmState = useConfirmState();

onMounted(async () => {
  previousFocus = document.activeElement as HTMLElement | null;
  if (isModal.value) releaseScrollLock = lockBodyScroll();
  document.addEventListener("keydown", onKeydown);
  emit("open");
  await nextTick();
  if (!isInspector.value) panel.value?.focus();
  await Promise.all([loadDetail(), loadFolders(), loadReminders()]);
});

onBeforeUnmount(() => {
  document.removeEventListener("keydown", onKeydown);
  window.clearTimeout(noticeTimer);
  window.clearTimeout(closeTimer);
  releaseScrollLock?.();
  releaseScrollLock = null;
  if (isModal.value) previousFocus?.focus?.();
});
</script>

<template>
  <Teleport to="body" :disabled="isEmbedded">
    <Transition name="inspector" :appear="isInspector">
      <div
        v-if="!closing"
        class="flex"
        :class="
          isEmbedded
            ? 'h-full w-full'
            : 'viewport-height safe-overlay fixed inset-0 z-50 items-center justify-center bg-black/55 backdrop-blur-sm'
        "
        @click.self="onBackdrop"
      >
      <div
        ref="panel"
        :role="isInspector ? 'region' : 'dialog'"
        :aria-modal="isModal ? 'true' : undefined"
        :aria-label="t('detail.title')"
        tabindex="-1"
        class="flex w-full flex-col overflow-hidden bg-panel outline-none"
        :class="
          isPage
            ? 'h-full max-h-none max-w-none rounded-none border-0 shadow-none'
            : isInspector
              ? 'h-full max-h-none max-w-none rounded-none border-0 shadow-none'
              : 'max-h-full max-w-2xl rounded-3xl border border-line/60 shadow-depth-overlay'
        "
      >
        <header
          class="flex min-h-toolbar shrink-0 items-center justify-between gap-2 border-b border-line/50 bg-panel/80 px-4 py-2 backdrop-blur-xl"
        >
          <h2 class="text-heading font-semibold tracking-[-0.01em]">{{ t("detail.title") }}</h2>
          <div class="flex items-center gap-1">
            <button
              v-if="detail"
              type="button"
              class="inline-grid h-8 w-8 place-items-center rounded-full text-body transition-colors"
              :class="detail.is_favorite ? 'text-warning hover:bg-warning/10' : 'text-muted hover:bg-panel2 hover:text-fg'"
              :aria-label="detail.is_favorite ? t('detail.unfavorite') : t('detail.favorite')"
              :title="detail.is_favorite ? t('detail.unfavorite') : t('detail.favorite')"
              :aria-pressed="detail.is_favorite"
              :disabled="savingFavorite"
              @click="toggleFavorite"
            >
              {{ detail.is_favorite ? "★" : "☆" }}
            </button>
            <button
              type="button"
              class="inline-grid h-8 w-8 place-items-center rounded-full text-body text-muted transition-colors hover:bg-panel2 hover:text-fg"
              :aria-label="isPage ? t('detail.back') : t('common.close')"
              @click="close"
            >
              {{ isPage ? "←" : "✕" }}
            </button>
          </div>
        </header>
        <nav
          class="flex shrink-0 gap-1 overflow-x-auto border-b border-line/50 bg-panel/80 px-3 py-1.5 backdrop-blur-xl"
          role="tablist"
          :aria-label="t('detail.tabsLabel')"
        >
          <button
            v-for="(tab, index) in detailTabs"
            :key="tab.key"
            type="button"
            role="tab"
            data-detail-tab
            class="shrink-0 rounded-full px-3 py-1.5 text-meta font-medium transition-colors"
            :class="activeTab === tab.key ? 'bg-accent/10 text-accent' : 'text-muted hover:bg-panel2/70 hover:text-fg'"
            :aria-selected="activeTab === tab.key"
            @click="activeTab = tab.key"
            @keydown="onDetailTabKeydown($event, index)"
          >
            {{ tab.label }}
          </button>
        </nav>
        <p
          v-if="notice"
          class="shrink-0 border-b border-line/40 px-4 py-2 text-meta"
          :class="noticeType === 'error' ? 'bg-danger/10 text-danger' : 'bg-success/10 text-success'"
          aria-live="polite"
        >
          {{ notice }}
        </p>

        <div class="min-h-0 flex-1 overflow-y-auto">
          <div :class="isPage ? 'mx-auto w-full max-w-3xl px-4 py-5 sm:px-6' : 'px-4 py-4 sm:px-5'">
          <div v-if="loading" class="py-10 text-center text-body text-muted">
            {{ t("common.loading") }}
          </div>

          <div v-else-if="loadFailed || !detail" class="py-10 text-center text-body">
            <p class="text-muted">{{ t("detail.loadFailed") }}</p>
            <button type="button" class="btn-ghost mt-3" @click="loadDetail">
              {{ t("common.retry") }}
            </button>
          </div>

          <template v-else>
            <div v-if="activeTab === 'overview'">
            <div class="mb-2 flex flex-wrap items-center gap-2 text-meta text-muted">
              <Avatar
                v-if="detail.sender_name || detail.forward_name"
                kind="chat"
                :id="detail.tg_chat_id ?? 0"
                :name="detail.sender_name || detail.forward_name || t('chat.unknownSource')"
                :size="28"
                class="shrink-0"
              />
              <span
                v-if="detail.sender_name || detail.forward_name"
                class="min-w-0 truncate font-medium text-fg2"
              >
                {{ detail.sender_name || detail.forward_name || t("chat.unknownSource") }}
              </span>
              <span
                v-if="forwardLabel"
                class="rounded-full bg-panel2 px-2 py-0.5 text-accent"
              >
                {{ t("chat.forwardFrom", { name: forwardLabel }) }}
              </span>
              <span>· {{ formatDateTime(detail.date) }}</span>
            </div>

            <div class="mb-3 flex flex-wrap items-center gap-3">
              <a
                v-if="detail.message_link"
                :href="detail.message_link"
                target="_blank"
                rel="noopener noreferrer"
                class="text-meta text-accent underline decoration-accent/40 underline-offset-2"
              >
                {{ t("detail.sourceLink") }}
              </a>
            </div>

            <blockquote
              v-if="detail.quote_text"
              class="mb-3 rounded-r-xl border-l-2 border-accent/60 bg-panel2/50 px-3 py-2 text-meta text-fg2"
            >
              <RichText :text="detail.quote_text" class="whitespace-pre-wrap break-words" />
            </blockquote>

            <div
              v-if="detail.media && detail.media.length"
              class="mb-3"
              :class="detail.media.length > 1 ? 'grid grid-cols-2 gap-2' : 'flex flex-wrap gap-2'"
            >
              <SpoilerMedia
                v-for="(media, mediaIndex) in detail.media"
                :key="media.id"
                :id="media.id"
                :kind="media.kind"
                :status="media.status"
                :has-spoiler="media.has_spoiler"
                :mask-all="maskAllMediaState"
                :width="media.width"
                :height="media.height"
                :url="media.url"
                :thumb-url="media.thumb_url"
                :has-thumb="media.has_thumb"
                :mime="media.mime"
                :file-name="media.file_name"
                :size-bytes="media.size_bytes"
                :sticker-format="media.sticker_format"
                :duration="media.duration"
                :media="detail.media"
                :media-index="mediaIndex"
              />
            </div>

            <RichText
              v-if="detail.text"
              :text="detail.text"
              :entities="detail.entities"
              class="whitespace-pre-wrap break-words text-body"
            />
            <p
              v-else-if="!detail.media || detail.media.length === 0"
              class="text-body text-muted"
            >
              [{{ contentTypeLabel(detail.content_type) }}]
            </p>
            <RichText
              v-if="detail.caption"
              :text="detail.caption"
              :entities="detail.caption_entities"
              class="mt-1 whitespace-pre-wrap break-words text-body text-fg2"
            />

            <MessageLocalReplies
              :message-id="messageId"
              :limit="2"
              :show-composer="localComposerOpen"
              @open-composer="localComposerOpen = true"
            />
            </div>

            <div v-if="activeTab !== 'overview'" class="mt-5 space-y-5">
              <section v-if="activeTab === 'organize'">
                <div class="label">{{ t("detail.reminders") }}</div>
                <div v-if="reminders.length" class="mb-2 space-y-1.5">
                  <div
                    v-for="reminder in reminders"
                    :key="reminder.id"
                    class="flex items-center justify-between gap-2 rounded-lg border border-line bg-panel2 px-2.5 py-1.5 text-meta"
                  >
                    <span class="text-fg2">
                      {{ formatDateTime(reminder.remind_at) }}
                    </span>
                    <button
                      type="button"
                      class="text-muted hover:text-danger"
                      :disabled="deletingReminderId === reminder.id"
                      @click="removeReminder(reminder.id)"
                    >
                      {{ t("common.delete") }}
                    </button>
                  </div>
                </div>
                <div v-else class="mb-2 text-meta text-muted">
                  {{ t("detail.noReminders") }}
                </div>
                <div class="flex flex-wrap items-center gap-2">
                  <input
                    v-model="reminderDraft"
                    type="datetime-local"
                    class="input max-w-xs"
                    :aria-label="t('detail.reminders')"
                  />
                  <button
                    type="button"
                    class="btn-primary"
                    :disabled="!reminderDraft || savingReminder"
                    @click="saveReminder"
                  >
                    {{ savingReminder ? t("common.saving") : t("detail.saveReminder") }}
                  </button>
                </div>
                <p class="mt-2 text-meta text-muted">{{ t("detail.reminderHint") }}</p>
              </section>

              <section v-if="activeTab === 'organize'">
                <div class="label">{{ t("detail.tags") }}</div>
                <div v-if="currentTags.length" class="mb-2 flex flex-wrap gap-1.5">
                  <span
                    v-for="(tag, index) in currentTags"
                    :key="`${tag.name}-${index}`"
                    class="inline-flex items-center gap-1 rounded-full border border-line bg-panel2 px-2 py-0.5 text-meta text-fg2"
                  >
                    <span
                      v-if="tag.color"
                      class="inline-block h-2 w-2 rounded-full"
                      :style="{ backgroundColor: tag.color }"
                    ></span>
                    {{ tag.name }}
                    <button
                      type="button"
                      class="text-muted hover:text-danger"
                      :aria-label="t('detail.removeTag', { name: tag.name })"
                      @click="removeTag(index)"
                    >
                      ✕
                    </button>
                  </span>
                </div>
                <div class="flex flex-wrap items-center gap-2">
                  <input
                    v-model="tagDraft"
                    type="text"
                    class="input max-w-xs"
                    :placeholder="t('detail.tagPlaceholder')"
                    :aria-label="t('detail.tagPlaceholder')"
                    @keydown.enter.prevent="addTag"
                  />
                  <button type="button" class="btn-ghost" @click="addTag">
                    {{ t("detail.addTag") }}
                  </button>
                  <button
                    type="button"
                    class="btn-primary"
                    :disabled="savingTags"
                    @click="saveTags"
                  >
                    {{ savingTags ? t("common.saving") : t("detail.saveTags") }}
                  </button>
                </div>
              </section>

              <section v-if="activeTab === 'organize'">
                <label class="label" for="detail-note">{{ t("detail.note") }}</label>
                <textarea
                  id="detail-note"
                  v-model="noteDraft"
                  class="input min-h-[84px] resize-y"
                  :placeholder="t('detail.notePlaceholder')"
                ></textarea>
                <div class="mt-2 flex flex-wrap items-center justify-between gap-2">
                  <span class="text-meta text-muted">{{ t("detail.noteHint") }}</span>
                  <button
                    type="button"
                    class="btn-primary"
                    :disabled="savingNote"
                    @click="saveNote"
                  >
                    {{ savingNote ? t("common.saving") : t("detail.saveNote") }}
                  </button>
                </div>
              </section>

              <section
                v-if="activeTab === 'more' && detail.tg_chat_id != null"
                class="rounded-xl border border-line/50 bg-panel2/40 p-3"
              >
                <div class="label">{{ t("chat.source") }}</div>
                <button
                  type="button"
                  class="text-meta text-accent hover:underline"
                  @click="allowSource"
                >
                  {{ t("detail.allowSource") }}
                </button>
              </section>

              <section v-if="activeTab === 'more' && revisions.length">
                <div class="label">{{ t("detail.revisions", { count: revisions.length }) }}</div>
                <div class="max-h-40 space-y-2 overflow-y-auto">
                  <div
                    v-for="revision in revisions"
                    :key="revision.id"
                    class="rounded-lg border border-line bg-panel2 px-2.5 py-2 text-meta"
                  >
                    <div class="mb-1 text-muted">
                      {{ revision.created_at ? formatDateTime(revision.created_at, t("common.unknown")) : t("common.unknown") }}
                    </div>
                    <div class="whitespace-pre-wrap break-words text-fg2">
                      {{ revision.text || revision.caption || t("detail.revisionEmpty") }}
                    </div>
                  </div>
                </div>
              </section>

              <section v-if="activeTab === 'organize'">
                <div class="label">{{ t("detail.folder") }}</div>
                <div v-if="foldersReady && folders.length === 0" class="text-meta text-muted">
                  {{ t("detail.noFolders") }}
                </div>
                <div v-else class="flex flex-wrap items-center gap-2">
                  <select
                    v-model.number="selectedFolderId"
                    class="input max-w-xs"
                    :aria-label="t('detail.selectFolder')"
                  >
                    <option :value="null" disabled>{{ t("detail.selectFolder") }}</option>
                    <option v-for="folder in folders" :key="folder.id" :value="folder.id">
                      {{ folder.name }}
                    </option>
                  </select>
                  <button
                    type="button"
                    class="btn-primary"
                    :disabled="selectedFolderId == null || addingFolder"
                    @click="addToFolder"
                  >
                    {{ t("detail.addToFolder") }}
                  </button>
                </div>
              </section>

              <section v-if="activeTab === 'share'">
                <div class="label">{{ t("share.title") }}</div>
                <ShareLinkPanel scope-type="message" :scope-id="messageId" />
              </section>

              <section v-if="activeTab === 'more'" class="space-y-2 border-t border-line pt-4">
                <div class="label">{{ t("detail.localEditTitle") }}</div>
                <p
                  v-if="detail.local_edited_at"
                  class="rounded-lg bg-warning/10 px-3 py-2 text-meta text-warning"
                >
                  {{ t("detail.localEditedBanner", { actor: detail.local_edited_by || t("common.unknown") }) }}
                </p>
                <div v-if="editing" class="space-y-2">
                  <label v-if="detail.text != null" class="block">
                    <span class="label">{{ t("detail.localEditText") }}</span>
                    <textarea v-model="editText" rows="4" class="input min-h-[96px] w-full" data-testid="local-edit-text" :aria-label="t('detail.localEditText')"></textarea>
                  </label>
                  <label v-if="detail.caption != null || detail.text == null" class="block">
                    <span class="label">{{ t("detail.localEditCaption") }}</span>
                    <textarea v-model="editCaption" rows="3" class="input min-h-[72px] w-full" data-testid="local-edit-caption" :aria-label="t('detail.localEditCaption')"></textarea>
                  </label>
                  <p class="text-meta text-muted">{{ t("detail.localEditHint") }}</p>
                  <div class="flex flex-wrap gap-2">
                    <button type="button" class="btn-primary" :disabled="savingEdit" data-testid="local-edit-save" @click="saveEdit">
                      {{ savingEdit ? t("common.saving") : t("common.save") }}
                    </button>
                    <button type="button" class="btn-ghost" :disabled="savingEdit" @click="editing = false">
                      {{ t("common.cancel") }}
                    </button>
                  </div>
                </div>
                <div v-else class="flex flex-wrap gap-2">
                  <button type="button" class="btn-ghost" :disabled="!canEditContent" @click="startEdit">
                    {{ t("detail.localEditAction") }}
                  </button>
                  <button
                    v-if="detail.has_original"
                    type="button"
                    class="btn-ghost"
                    data-testid="local-edit-revert"
                    @click="revertEdit"
                  >
                    {{ t("detail.localRevertAction") }}
                  </button>
                </div>
              </section>

              <section v-if="activeTab === 'more'" class="border-t border-danger/20 pt-4">
                <button
                  type="button"
                  class="btn-danger"
                  :disabled="deleting"
                  @click="removeMessage"
                >
                  {{ t("detail.delete") }}
                </button>
              </section>
            </div>
          </template>
        </div>
        </div>
      </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.inspector-enter-active {
  transition:
    opacity 160ms ease-out,
    transform 160ms ease-out;
}

.inspector-leave-active {
  transition:
    opacity 120ms ease-in,
    transform 120ms ease-in;
}

.inspector-enter-from,
.inspector-leave-to {
  opacity: 0;
  transform: translateX(8px);
}

@media (prefers-reduced-motion: reduce) {
  .inspector-enter-active,
  .inspector-leave-active {
    transition: none;
  }

  .inspector-enter-from,
  .inspector-leave-to {
    transform: none;
  }
}
</style>