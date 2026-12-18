<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref } from "vue";
import { api, type PublicMessage } from "../lib/api";
import { useAppearance } from "../lib/appearance";
import { maskAllMediaState } from "../lib/media-preference";
import { contentTypeLabel, useI18n } from "../lib/i18n";
import { formatMessageTime } from "./chat/chatGroups";
import { mediaDownloadName } from "../lib/download-name";
import MessageContextMenu from "./chat/MessageContextMenu.vue";
import RichText from "./RichText.vue";
import ClampedText from "./ui/ClampedText.vue";
import SpoilerMedia from "./SpoilerMedia.vue";
import AppIcon from "./ui/AppIcon.vue";
import Avatar from "./Avatar.vue";
import { confirmDialog } from "../lib/confirm";
import { copyTextToClipboard } from "../lib/clipboard";

const externallyRemovedIds = new Set<number>();
const props = withDefaults(
  defineProps<{
    message: PublicMessage;
    selectable?: boolean;
    selected?: boolean;
    fresh?: boolean;
    groupStart?: boolean;
    groupEnd?: boolean;
    showSource?: boolean;
    sourceTitle?: string | null;
    variant?: "chat" | "feed";
  }>(),
  {
    selectable: false,
    selected: false,
    fresh: false,
    groupStart: true,
    groupEnd: true,
    showSource: false,
    sourceTitle: "",
    variant: "feed",
  },
);
const emit = defineEmits<{
  (e: "open", id: number): void;
  (e: "reply", payload: { chatId: number; tgId: number }): void;
  (e: "topic", payload: { chatId: number; threadId: number }): void;
  (e: "select", id: number): void;
  (e: "edit", id: number): void;
  (e: "updated", id: number): void;
  (e: "local-reply", id: number): void;
  (e: "deleted", id: number): void;
  (e: "restored", id: number): void;
  (e: "resized"): void;
  (e: "updated", id: number): void;
}>();

const { t } = useI18n();
const { density } = useAppearance();
const isCompact = computed(() => density.value === "compact");

const forwardName = computed(() =>
  props.message.forward_name && props.message.forward_kind !== "none"
    ? props.message.forward_name
    : "",
);
const primaryLabel = computed(
  () =>
    props.message.sender_name || forwardName.value || t("chat.unknownSource"),
);
const showSourceLabel = computed(
  () =>
    props.showSource &&
    !!props.sourceTitle &&
    props.sourceTitle !== primaryLabel.value,
);
const showForward = computed(() => {
  const name = forwardName.value;
  if (!name || name === primaryLabel.value) return false;
  if (props.sourceTitle === name) return false;
  return true;
});
const avatarName = computed(
  () => props.sourceTitle || forwardName.value || primaryLabel.value,
);
const timeLabel = computed(() => formatMessageTime(props.message.date));
const hasMedia = computed(
  () => !!props.message.media && props.message.media.length > 0,
);
const hasBody = computed(() => !!(props.message.text || props.message.caption));
const hasBubbleMeta = computed(
  () =>
    !!props.message.reply_to_message_id ||
    !!props.message.is_topic_message ||
    !!props.message.quote_text,
);
const isMediaOnly = computed(
  () => hasMedia.value && !hasBody.value && !hasBubbleMeta.value,
);
const isVisualGallery = computed(
  () =>
    hasMedia.value &&
    (props.message.media ?? []).every((media) =>
      ["photo", "video", "animation", "video_note"].includes(media.kind),
    ),
);
const albumClass = computed(() => {
  const count = props.message.media?.length ?? 0;
  if (count === 2) return "album-grid album-grid--two";
  if (count === 3) return "album-grid album-grid--three";
  return "album-grid album-grid--many";
});

type MenuAction = {
  id: string;
  label: string;
  destructive?: boolean;
  disabled?: boolean;
  dividerBefore?: boolean;
};

const cardRef = ref<HTMLElement | null>(null);
const menuOpen = ref(false);
const menuX = ref(0);
const menuY = ref(0);
const menuTrigger = ref<HTMLElement | null>(null);
const favorite = ref<boolean | null>(null);
const favoriteBusy = ref(false);
const deleting = ref(false);
const removed = ref(externallyRemovedIds.has(props.message.id));
const inlineEditing = ref(false);
const inlineText = ref("");
const inlineCaption = ref("");
const savingInline = ref(false);
const inlineError = ref("");
const inlineTextarea = ref<HTMLTextAreaElement | null>(null);
const canEditText = computed(() => props.message.text != null);
const canEditCaption = computed(
  () => props.message.caption != null || props.message.text == null,
);
const announcement = ref("");
const noticeType = ref<"ok" | "error">("ok");
const undoDeleteId = ref<number | null>(null);

let announcementTimer: number | undefined;
let suppressReset: number | undefined;
let longPressTimer: number | undefined;
let longPressOrigin = { x: 0, y: 0 };
let suppressClick = false;
let favoriteRequest = 0;

const menuMedia = computed(
  () =>
    (props.message.media ?? []).find(
      (media) => media.status === "ready" && !!media.url,
    ) ?? null,
);

const menuItems = computed<MenuAction[]>(() => {
  const items: MenuAction[] = [{ id: "open", label: t("chat.detail") }];
  if (hasBody.value) {
    items.push({ id: "copy-text", label: t("chat.copyText") });
  }
  items.push({ id: "edit-local", label: t("chat.editLocal") });
  items.push({ id: "local-reply", label: t("chat.localReply") });
  if (menuMedia.value) {
    items.push({
      id: "open-media",
      label: t("chat.openMedia"),
      dividerBefore: true,
    });
    items.push({ id: "download-media", label: t("chat.downloadMedia") });
  }
  items.push({
    id: "favorite",
    label: favorite.value ? t("detail.unfavorite") : t("detail.favorite"),
    disabled: favoriteBusy.value,
    dividerBefore: true,
  });
  items.push({
    id: "delete",
    label: t("detail.delete"),
    destructive: true,
    dividerBefore: true,
  });
  return items;
});

function notify(text: string, type: "ok" | "error" = "ok", duration = 2800) {
  announcement.value = text;
  noticeType.value = type;
  window.clearTimeout(announcementTimer);
  announcementTimer = window.setTimeout(() => {
    announcement.value = "";
    undoDeleteId.value = null;
  }, duration);
}

async function copyText() {
  const value = [props.message.text, props.message.caption]
    .filter(Boolean)
    .join("\n\n");
  if (!value) return;
  const ok = await copyTextToClipboard(value);
  notify(ok ? t("chat.textCopied") : t("share.copyFailed"), ok ? "ok" : "error");
}

async function copyLink(value: string) {
  if (!value) return;
  const ok = await copyTextToClipboard(value);
  notify(ok ? t("share.copied") : t("share.copyFailed"), ok ? "ok" : "error");
}

function openMedia() {
  const media = menuMedia.value;
  if (!media?.url) return;
  window.open(media.url, "_blank", "noopener,noreferrer");
}

function downloadMedia() {
  const media = menuMedia.value;
  if (!media?.url) return;
  const link = document.createElement("a");
  link.href = media.url;
  link.download = mediaDownloadName(media);
  link.rel = "noopener";
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
}

async function loadFavoriteState() {
  const request = ++favoriteRequest;
  try {
    const data = (await api.getMessage(props.message.id)) as {
      is_favorite?: boolean;
    };
    if (request === favoriteRequest) favorite.value = !!data.is_favorite;
  } catch {
    /* The favorite action still works without the initial hint. */
  }
}

async function toggleFavoriteAction() {
  if (favoriteBusy.value) return;
  const request = ++favoriteRequest;
  favoriteBusy.value = true;
  try {
    const res = (await api.toggleFavorite(props.message.id)) as {
      is_favorite?: boolean;
    };
    if (request === favoriteRequest) favorite.value = !!res.is_favorite;
    emit("updated", props.message.id);
    notify(t("detail.favoriteSaved"));
  } catch {
    notify(t("detail.saveFailed"), "error");
  } finally {
    favoriteBusy.value = false;
  }
}

async function moveToTrash() {
  if (deleting.value) return;
  const ok = await confirmDialog({ message: t("detail.deleteConfirm"), danger: true });
  if (!ok) return;
  deleting.value = true;
  try {
    await api.deleteMessage(props.message.id);
    removed.value = true;
    externallyRemovedIds.add(props.message.id);
    undoDeleteId.value = props.message.id;
    emit("deleted", props.message.id);
    notify(t("detail.deleted"), "ok", 8000);
  } catch (error) {
    notify((error as Error).message || t("detail.saveFailed"), "error");
  } finally {
    deleting.value = false;
  }
}

function openMenuAt(x: number, y: number, trigger: HTMLElement | null) {
  menuTrigger.value = trigger;
  menuX.value = x;
  menuY.value = y;
  menuOpen.value = true;
  void loadFavoriteState();
}

function closeMenu(reason: "escape" | "outside" | "select" | "viewport") {
  const trigger = menuTrigger.value;
  menuOpen.value = false;
  menuTrigger.value = null;
  if ((reason === "escape" || reason === "select") && trigger) {
    nextTick(() => trigger.focus());
  }
}

async function undoDelete() {
  const id = undoDeleteId.value;
  if (id == null) return;
  undoDeleteId.value = null;
  window.clearTimeout(announcementTimer);
  announcement.value = "";
  try {
    await api.restoreMessage(id);
    removed.value = false;
    externallyRemovedIds.delete(id);
    emit("restored", id);
    notify(t("chat.bulkUndoDone"));
  } catch (error) {
    notify((error as Error).message || t("detail.saveFailed"), "error");
  }
}

function onMenuSelect(id: string) {
  closeMenu("select");
  switch (id) {
    case "open":
      emit("open", props.message.id);
      break;
    case "copy-text":
      void copyText();
      break;
    case "edit-local":
      startInlineEdit();
      break;
    case "local-reply":
      emit("local-reply", props.message.id);
      break;
    case "open-original":
      if (props.message.message_link) {
        window.open(
          props.message.message_link,
          "_blank",
          "noopener,noreferrer",
        );
      }
      break;
    case "copy-tg-link":
      void copyLink(props.message.message_link || "");
      break;
    case "copy-app-link":
      void copyLink(`${window.location.origin}/message/${props.message.id}`);
      break;
    case "open-media":
      openMedia();
      break;
    case "download-media":
      downloadMedia();
      break;
    case "favorite":
      void toggleFavoriteAction();
      break;
    case "share":
      emit("open", props.message.id);
      break;
    case "delete":
      void moveToTrash();
      break;
  }
}

function openMenuFromButton(event: MouseEvent) {
  const target = event.currentTarget as HTMLElement | null;
  if (!target) return;
  const rect = target.getBoundingClientRect();
  openMenuAt(rect.right + 4, rect.bottom + 4, target);
}

function onContextMenu(event: MouseEvent) {
  event.preventDefault();
  if (event.button !== 2) armClickSuppression();
  if (menuOpen.value) return;
  openMenuAt(event.clientX, event.clientY, cardRef.value);
}

function onCardKeydown(event: KeyboardEvent) {
  if (event.key === "Enter" || event.key === " ") {
    if (event.target !== cardRef.value) return;
    event.preventDefault();
    if (props.selectable) emit("select", props.message.id);
    else emit("open", props.message.id);
    return;
  }
  const isMenuKey =
    event.key === "ContextMenu" ||
    (event.shiftKey && event.key === "F10") ||
    (event.key.toLowerCase() === "m" &&
      event.target === cardRef.value &&
      !event.altKey &&
      !event.ctrlKey &&
      !event.metaKey);
  if (!isMenuKey) return;
  event.preventDefault();
  const active = document.activeElement as HTMLElement | null;
  const trigger =
    active && cardRef.value?.contains(active) ? active : cardRef.value;
  const rect = trigger?.getBoundingClientRect() ?? null;
  if (!rect) return;
  openMenuAt(rect.left + 16, rect.top + 12, trigger);
}

function startInlineEdit() {
  if (inlineEditing.value) return;
  inlineText.value = props.message.text ?? "";
  inlineCaption.value = props.message.caption ?? "";
  inlineError.value = "";
  inlineEditing.value = true;
  void nextTick(() => inlineTextarea.value?.focus());
}

function cancelInlineEdit() {
  inlineEditing.value = false;
  inlineError.value = "";
}

async function saveInlineEdit() {
  if (savingInline.value) return;
  const body: { text?: string | null; caption?: string | null } = {};
  if (canEditText.value) body.text = inlineText.value;
  if (canEditCaption.value) body.caption = inlineCaption.value;
  if (!Object.keys(body).length) return;
  savingInline.value = true;
  inlineError.value = "";
  try {
    await api.editMessageContent(props.message.id, body);
    inlineEditing.value = false;
    emit("updated", props.message.id);
    notify(t("detail.localEditSaved"));
  } catch (error) {
    inlineError.value = (error as Error).message || t("detail.saveFailed");
  } finally {
    savingInline.value = false;
  }
}

async function revertInlineEdit() {
  const ok = await confirmDialog({
    message: t("detail.localRevertConfirm"),
    danger: true,
  });
  if (!ok) return;
  savingInline.value = true;
  inlineError.value = "";
  try {
    await api.revertMessageContent(props.message.id);
    inlineEditing.value = false;
    emit("updated", props.message.id);
    notify(t("detail.localRevertDone"));
  } catch (error) {
    inlineError.value = (error as Error).message || t("detail.saveFailed");
  } finally {
    savingInline.value = false;
  }
}

function clearLongPress() {
  if (longPressTimer != null) {
    window.clearTimeout(longPressTimer);
    longPressTimer = undefined;
  }
}

function armClickSuppression() {
  suppressClick = true;
  if (suppressReset != null) window.clearTimeout(suppressReset);
  suppressReset = window.setTimeout(() => {
    suppressClick = false;
  }, 700);
}

function onPointerDown(event: PointerEvent) {
  if (event.pointerType === "mouse" || event.button !== 0) return;
  clearLongPress();
  longPressOrigin = { x: event.clientX, y: event.clientY };
  longPressTimer = window.setTimeout(() => {
    longPressTimer = undefined;
    armClickSuppression();
    if (typeof navigator.vibrate === "function") navigator.vibrate(10);
    openMenuAt(longPressOrigin.x, longPressOrigin.y, cardRef.value);
  }, 520);
}

function onPointerMove(event: PointerEvent) {
  if (longPressTimer == null) return;
  const moved = Math.hypot(
    event.clientX - longPressOrigin.x,
    event.clientY - longPressOrigin.y,
  );
  if (moved > 10) clearLongPress();
}

function onClickCapture(event: MouseEvent) {
  if (!suppressClick) return;
  suppressClick = false;
  event.preventDefault();
  event.stopPropagation();
}

const bubbleClasses = computed(() => [
  "bubble relative max-w-[min(100%,44rem)] border text-body",
  props.variant === "chat" ? "bubble--chat" : "bubble--feed",
  "rounded-tr-2xl rounded-br-2xl",
  props.groupStart ? "rounded-tl-2xl" : "rounded-tl-lg",
  props.groupEnd ? "rounded-bl-2xl" : "rounded-bl-lg",
  isMediaOnly.value
    ? "bubble--media p-1.5"
    : isCompact.value
      ? "px-3 py-1.5"
      : "px-3 py-1.5",
  props.selected ? "bubble--selected" : "",
  hasMedia.value ? "bubble--has-media" : "",
  hasBody.value ? "bubble--text" : "",
]);

function openReply() {
  if (props.message.reply_to_message_id) {
    emit("reply", {
      chatId: props.message.tg_chat_id,
      tgId: props.message.reply_to_message_id,
    });
  }
}

function openTopic() {
  if (props.message.message_thread_id) {
    emit("topic", {
      chatId: props.message.tg_chat_id,
      threadId: props.message.message_thread_id,
    });
  }
}

function onCardClick(event: MouseEvent) {
  if (!props.selectable) return;
  const target = event.target as HTMLElement | null;
  if (target?.closest("a, button, input, label, select, textarea")) return;
  emit("select", props.message.id);
}

onBeforeUnmount(() => {
  clearLongPress();
  window.clearTimeout(announcementTimer);
  if (suppressReset != null) window.clearTimeout(suppressReset);
});
</script>

<template>
  <article
    v-if="!removed"
    ref="cardRef"
    tabindex="0"
    class="group relative flex w-full gap-2.5 text-fg transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus/50"
    :class="[
      selected ? 'bg-accent/[0.045]' : '',
      selectable ? 'cursor-pointer' : '',
      fresh ? 'is-fresh' : '',
      groupStart ? (isCompact ? 'pt-1' : 'pt-2') : isCompact ? 'pt-0' : 'pt-0.5',
      groupEnd ? (isCompact ? 'pb-1' : 'pb-1.5') : isCompact ? 'pb-0' : 'pb-0.5',
    ]"
    @click.capture="onClickCapture"
    @click="onCardClick"
    @contextmenu.prevent="onContextMenu"
    @keydown="onCardKeydown"
    @pointerdown="onPointerDown"
    @pointermove="onPointerMove"
    @pointerup="clearLongPress"
    @pointercancel="clearLongPress"
  >
    <div class="flex w-9 shrink-0 flex-col items-center pt-0.5">
      <input
        v-if="selectable"
        type="checkbox"
        class="mt-1 h-4 w-4 accent-accent"
        :checked="selected"
        :aria-label="t('chat.selectMessage')"
        @click.stop
        @change="emit('select', message.id)"
      />
      <Avatar
        v-else-if="groupStart"
        kind="chat"
        :id="message.tg_chat_id"
        :name="avatarName"
        :size="32"
        class="mt-0.5"
      />
    </div>

    <div class="message-content flex min-w-0 flex-1 flex-col items-start">
      <div
        v-if="groupStart"
        class="mb-0.5 flex min-w-0 max-w-full flex-wrap items-center gap-x-2 gap-y-1 px-0.5 text-meta"
      >
        <span class="min-w-0 truncate text-compact font-semibold tracking-[-0.005em] text-fg">
          {{ primaryLabel }}
        </span>
        <span
          v-if="showSourceLabel"
          class="max-w-full truncate rounded-full bg-panel2/80 px-2 py-0.5 text-caption text-accent"
          :title="sourceTitle || undefined"
          :aria-label="`${t('chat.source')}: ${sourceTitle}`"
        >
          {{ sourceTitle }}
        </span>
        <span
          v-if="showForward"
          class="inline-flex min-w-0 max-w-full items-center gap-1 rounded-full bg-panel2/70 px-2 py-0.5 text-caption text-muted"
          :title="t('chat.forwardFrom', { name: forwardName })"
        >
          <span aria-hidden="true">↪</span>
          <span class="truncate">{{ t("chat.forwardFrom", { name: forwardName }) }}</span>
        </span>
      </div>

      <div
        class="relative max-w-[min(100%,44rem)]"
        :class="variant === 'feed' ? 'w-full' : ''"
      >
        <div class="relative" :class="bubbleClasses">
          <div
            class="message-actions absolute right-2 top-2 z-20 hidden items-center rounded-full border border-line/50 bg-panel/95 p-0.5 opacity-0 shadow-depth-card backdrop-blur-md transition-opacity duration-150 group-hover:opacity-100 group-focus-within:opacity-100 md:flex"
          >
            <button
              type="button"
              class="inline-grid h-7 w-7 place-items-center rounded-full text-muted hover:bg-panel2 hover:text-fg"
              :aria-label="t('chat.detail')"
              :title="t('chat.detail')"
              @click.stop="emit('open', message.id)"
            >
              <AppIcon name="chevron-right" :size="15" />
            </button>
            <button
              type="button"
              class="inline-grid h-7 w-7 place-items-center rounded-full text-muted hover:bg-panel2 hover:text-fg"
              :aria-label="t('chat.messageActions')"
              :title="t('chat.messageActions')"
              aria-haspopup="menu"
              :aria-expanded="menuOpen"
              @click.stop="openMenuFromButton"
            >
              <AppIcon name="menu" :size="15" />
            </button>
          </div>

          <div
            v-if="message.reply_to_message_id || message.is_topic_message"
            class="mb-1 flex flex-wrap items-center gap-1.5 text-meta"
          >
            <button
              v-if="message.reply_to_message_id"
              type="button"
              class="rounded-full bg-panel2/80 px-2 py-0.5 text-muted hover:text-fg"
              @click="openReply"
            >
              {{ t("chat.replyTo", { id: message.reply_to_message_id }) }}
            </button>
            <button
              v-if="message.is_topic_message"
              type="button"
              class="rounded-full bg-accent/10 px-2 py-0.5 text-accent hover:bg-accent/15"
              :title="
                message.message_thread_id
                  ? t('chat.topicThread', { id: message.message_thread_id })
                  : t('chat.topic')
              "
              @click="openTopic"
            >
              {{ t("chat.topic") }}
            </button>
          </div>

          <blockquote
            v-if="message.quote_text"
            class="mb-1.5 rounded-md border-l-2 border-accent/60 bg-panel2/50 px-2.5 py-1 text-meta text-fg2"
            :aria-label="t('chat.quoteLabel')"
          >
            <RichText :text="message.quote_text" class="whitespace-pre-wrap break-words" />
          </blockquote>

          <div
            v-if="hasMedia"
            class="media-block relative"
            :class="[
              message.media.length > 1 && isVisualGallery
                ? albumClass
                : 'flex flex-wrap gap-1.5',
              hasBody || hasBubbleMeta ? 'mb-1.5' : '',
            ]"
          >
            <SpoilerMedia
              v-for="(media, mediaIndex) in message.media"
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
              :media="message.media"
              :media-index="mediaIndex"
            />
          </div>

          <div v-if="inlineEditing" class="space-y-2">
            <label v-if="canEditText" class="block">
              <span class="label">{{ t("detail.localEditText") }}</span>
              <textarea
                ref="inlineTextarea"
                v-model="inlineText"
                rows="3"
                class="input min-h-[76px] w-full resize-y"
                data-testid="inline-edit-text"
                :aria-label="t('detail.localEditText')"
                @keydown.ctrl.enter.prevent="saveInlineEdit"
                @keydown.meta.enter.prevent="saveInlineEdit"
                @keydown.esc.prevent="cancelInlineEdit"
              ></textarea>
            </label>
            <label v-if="canEditCaption" class="block">
              <span class="label">{{ t("detail.localEditCaption") }}</span>
              <textarea
                v-model="inlineCaption"
                rows="2"
                class="input min-h-[58px] w-full resize-y"
                data-testid="inline-edit-caption"
                :aria-label="t('detail.localEditCaption')"
                @keydown.ctrl.enter.prevent="saveInlineEdit"
                @keydown.meta.enter.prevent="saveInlineEdit"
                @keydown.esc.prevent="cancelInlineEdit"
              ></textarea>
            </label>
            <p class="text-meta text-muted">{{ t("detail.localEditHint") }}</p>
            <p v-if="inlineError" class="text-meta text-danger" role="alert">{{ inlineError }}</p>
            <div class="flex flex-wrap items-center gap-2">
              <button type="button" class="btn-primary" :disabled="savingInline" data-testid="inline-edit-save" @click="saveInlineEdit">
                {{ savingInline ? t("common.saving") : t("common.save") }}
              </button>
              <button type="button" class="btn-ghost" :disabled="savingInline" @click="cancelInlineEdit">
                {{ t("common.cancel") }}
              </button>
              <button
                v-if="message.has_original"
                type="button"
                class="btn-ghost"
                :disabled="savingInline"
                data-testid="inline-edit-revert"
                @click="revertInlineEdit"
              >
                {{ t("detail.localRevertAction") }}
              </button>
            </div>
          </div>
          <template v-else>
            <ClampedText
              v-if="message.text"
              :text="message.text"
              :lines="6"
              @dblclick.stop="startInlineEdit"
              @expanded="$emit('resized')"
            >
              <RichText
                :text="message.text"
                :entities="message.entities"
                class="max-w-full whitespace-pre-wrap break-words text-body"
              />
            </ClampedText>
            <p v-else-if="!hasMedia" class="text-body text-muted">
              [{{ contentTypeLabel(message.content_type) }}]
            </p>
            <ClampedText
              v-if="message.caption"
              :text="message.caption"
              :lines="6"
              class="mt-1 text-fg2"
              @dblclick.stop="startInlineEdit"
              @expanded="$emit('resized')"
            >
              <RichText
                :text="message.caption"
                :entities="message.caption_entities"
                class="max-w-full whitespace-pre-wrap break-words text-body text-fg2"
              />
            </ClampedText>
          </template>

          <template v-if="isMediaOnly">
            <div
              class="pointer-events-none absolute bottom-2 right-2 z-20 flex items-center gap-1 rounded-full bg-black/50 px-1.5 py-0.5 text-micro font-medium leading-none text-white shadow-sm backdrop-blur-sm"
            >
              <time v-if="timeLabel" :datetime="message.date || undefined" class="tabular-nums">
                {{ timeLabel }}
              </time>
            </div>
            <button
              type="button"
              class="absolute bottom-2 left-2 z-20 inline-grid h-7 w-7 place-items-center rounded-full bg-black/50 text-white shadow-sm backdrop-blur-sm md:hidden"
              :aria-label="t('chat.detail')"
              :title="t('chat.detail')"
              @click.stop="emit('open', message.id)"
            >
              <AppIcon name="chevron-right" :size="15" />
            </button>
          </template>

          <div
            v-else
            class="mt-1 flex items-center justify-end gap-1.5 text-caption leading-none text-muted/90"
          >
            <span v-if="message.local_edited_at">{{ t("local.edited") }}</span>
            <time v-if="timeLabel" :datetime="message.date || undefined" class="tabular-nums">
              {{ timeLabel }}
            </time>
            <button
              type="button"
              class="inline-grid h-6 w-6 shrink-0 place-items-center rounded-md text-muted transition-colors hover:bg-panel2 hover:text-fg md:hidden"
              :aria-label="t('chat.detail')"
              :title="t('chat.detail')"
              @click.stop="emit('open', message.id)"
            >
              <AppIcon name="chevron-right" :size="15" />
            </button>
          </div>
        </div>
      </div>
    </div>
  </article>

  <MessageContextMenu
    :open="menuOpen"
    :x="menuX"
    :y="menuY"
    :label="t('chat.messageActions')"
    :items="menuItems"
    @select="onMenuSelect"
    @close="closeMenu"
  />

  <Teleport to="body">
    <div
      v-if="announcement"
      :role="noticeType === 'error' ? 'alert' : 'status'"
      :aria-live="noticeType === 'error' ? 'assertive' : 'polite'"
      class="fixed bottom-4 left-1/2 z-toast max-w-[calc(100vw-2rem)] -translate-x-1/2 rounded-full border px-3.5 py-2 text-meta shadow-depth-overlay backdrop-blur"
      :class="
        noticeType === 'error'
          ? 'border-danger/40 bg-panel/95 text-danger'
          : 'border-line/70 bg-panel/95 text-fg2'
      "
    >
      <span>{{ announcement }}</span>
      <button
        v-if="undoDeleteId != null"
        type="button"
        class="ml-2 font-medium text-accent underline underline-offset-2 hover:text-accent/80"
        @click="undoDelete"
      >
        {{ t("chat.bulkUndo", { count: 1 }) }}
      </button>
    </div>
  </Teleport>
</template>

<style scoped>

.message-content {
  container-type: inline-size;
}
@container (min-width: 47rem) {
  .message-actions {
    left: calc(100% + 0.5rem);
    right: auto;
    top: 0.25rem;
  }
}
@container (max-width: 46.99rem) {
  .bubble--feed.bubble--text .message-actions {
    position: static;
    float: right;
    top: auto;
    right: auto;
    margin: -0.15rem 0 0.25rem 0.5rem;
  }
}
@media (hover: none), (pointer: coarse) {
  .message-actions {
    display: none;
  }
}
.bubble {
  box-shadow:
    0 1px 1px rgb(var(--color-shadow) / 0.06),
    0 14px 30px -28px rgb(var(--color-shadow) / 0.35);
}
.bubble--chat {
  background-color: rgb(var(--color-raised) / 0.96);
  border-color: rgb(var(--color-line) / 0.55);
}
.bubble--feed {
  width: fit-content;
  min-width: min(100%, 14rem);
  background-color: rgb(var(--color-panel) / 0.96);
  border-color: rgb(var(--color-line) / 0.55);
}
.bubble--feed.bubble--has-media {
  width: 100%;
}
@media (max-width: 640px) {
  .bubble--feed {
    width: 100%;
  }
}
.bubble:hover {
  border-color: rgb(var(--color-line) / 0.95);
}
.bubble--selected {
  box-shadow:
    0 0 0 2px rgb(var(--color-accent) / 0.42),
    0 1px 1px rgb(var(--color-shadow) / 0.14);
}
.media-block {
  min-width: 0;
  max-width: 100%;
}
.media-block :deep(.spoiler-media) {
  max-width: 100%;
  border-radius: 0.875rem;
  background: transparent;
}
.bubble--media :deep(.spoiler-media) {
  border-radius: 1rem;
}
.media-block.grid :deep(.spoiler-media) {
  width: 100%;
}
.album-grid {
  display: grid;
  width: 100%;
  gap: 0.25rem;
}
.album-grid--two,
.album-grid--many {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
.album-grid--three {
  grid-template-columns: 2fr 1fr;
  grid-template-rows: repeat(2, minmax(0, 1fr));
  aspect-ratio: 1 / 1;
}
.album-grid--three > :first-child {
  grid-row: span 2;
}
.album-grid :deep(.spoiler-media) {
  width: 100%;
  height: 100%;
  aspect-ratio: 1 / 1;
  border-radius: 0.5rem;
  overflow: hidden;
}
.album-grid--three :deep(.spoiler-media) {
  aspect-ratio: auto;
}
.album-grid :deep(.media-el),
.album-grid :deep(.media-placeholder) {
  width: 100%;
  height: 100%;
  max-height: none;
  object-fit: cover;
}
.media-block :deep(.media-el) {
  max-height: 360px;
}
.bubble--feed :deep(.spoiler-media.kind-photo),
.bubble--feed :deep(.spoiler-media.kind-video),
.bubble--feed :deep(.spoiler-media.kind-animation),
.bubble--feed :deep(.spoiler-media.kind-video_note),
.bubble--feed :deep(.video-preview),
.bubble--feed :deep(.audio-player),
.bubble--feed :deep(.file-card),
.bubble--feed :deep(.file-preview) {
  width: 100%;
  max-width: 100%;
}
.bubble--feed :deep(.kind-photo .media-el),
.bubble--feed :deep(.kind-video .media-el),
.bubble--feed :deep(.kind-animation .media-el),
.bubble--feed :deep(.kind-video_note .media-el),
.bubble--feed :deep(.video-preview-img) {
  width: 100%;
  object-fit: cover;
}
@media (hover: none) {
  .message-actions {
    opacity: 1;
  }
}
.is-fresh {
  animation: message-fresh 1600ms ease-out;
}
@keyframes message-fresh {
  0% {
    background-color: rgb(var(--color-accent) / 0.14);
  }
  100% {
    background-color: transparent;
  }
}
@media (prefers-reduced-motion: reduce) {
  .is-fresh {
    animation: none;
    background-color: rgb(var(--color-accent) / 0.07);
  }
}
</style>