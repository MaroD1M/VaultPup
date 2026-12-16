<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { api, type LocalReply } from "../lib/api";
import { formatDateTime } from "../lib/datetime";
import { confirmDialog } from "../lib/confirm";
import { useI18n } from "../lib/i18n";
import { useLocalUploadLimits } from "../lib/local-limits";
import { mediaDownloadName } from "../lib/download-name";
import { useProfile } from "../lib/profile";
import Avatar from "./Avatar.vue";
import MaskedImage from "./MaskedImage.vue";
import AppIcon from "./ui/AppIcon.vue";
import MessageContextMenu from "./chat/MessageContextMenu.vue";
import { copyTextToClipboard } from "../lib/clipboard";
import { localRepliesCache, localRepliesLoaded } from "../lib/local-replies";
import { showToast } from "../lib/toast";

const props = withDefaults(
  defineProps<{
    messageId: number;
    replies?: LocalReply[];
    compact?: boolean;
    showComposer?: boolean;
    limit?: number;
  }>(),
  { replies: undefined, compact: false, showComposer: true, limit: 0 },
);

const emit = defineEmits<{
  "update:replies": [value: LocalReply[]];
  "open-composer": [];
}>();
const { t } = useI18n();
const limits = useLocalUploadLimits();
const { profile, loadProfile } = useProfile();
const items = ref<LocalReply[]>(props.replies ?? []);
const text = ref("");
const files = ref<File[]>([]);
const busy = ref(false);
const error = ref("");
const fileInput = ref<HTMLInputElement | null>(null);
const showAll = ref(false);

type MenuAction = {
  id: string;
  label: string;
  destructive?: boolean;
  dividerBefore?: boolean;
};
const menuOpen = ref(false);
const menuX = ref(0);
const menuY = ref(0);
const menuReply = ref<LocalReply | null>(null);
const menuTrigger = ref<HTMLElement | null>(null);
const menuItems = computed<MenuAction[]>(() => {
  const reply = menuReply.value;
  if (!reply) return [];
  const items: MenuAction[] = [];
  if (reply.text) items.push({ id: "copy-text", label: t("chat.copyText") });
  items.push({
    id: "delete",
    label: t("detail.localReplyDelete"),
    destructive: true,
    dividerBefore: items.length > 0,
  });
  return items;
});

watch(
  () => props.replies,
  (value) => {
    if (value !== undefined) items.value = value;
  },
);

const authorName = computed(
  () => profile.value?.display_name || profile.value?.username || "",
);
const visibleLimit = computed(() => (props.limit > 0 ? props.limit : props.compact ? 2 : 0));
const visibleItems = computed(() => {
  if (showAll.value || visibleLimit.value <= 0) return items.value;
  return items.value.slice(-visibleLimit.value);
});
const hiddenCount = computed(() => Math.max(0, items.value.length - visibleItems.value.length));

function replyName(reply: LocalReply): string {
  return reply.author_display_name || reply.author || authorName.value || t("common.unknown");
}

const hintText = computed(() => {
  const { maxFiles, maxFileMb, maxTotalMb } = limits.value;
  const filesLabel = maxFiles > 0 ? maxFiles : t("detail.unlimited");
  const fileLabel = maxFileMb > 0 ? maxFileMb : t("detail.unlimited");
  const totalLabel = maxTotalMb > 0 ? maxTotalMb : t("detail.unlimited");
  return t("detail.localReplyHintDynamic", {
    files: filesLabel,
    fileMb: fileLabel,
    totalMb: totalLabel,
  });
});

function sync(list: LocalReply[]) {
  items.value = list;
  localRepliesCache[props.messageId] = list;
  localRepliesLoaded.add(props.messageId);
  emit("update:replies", list);
}

function formatSize(bytes: number | null | undefined): string {
  if (!bytes || !Number.isFinite(bytes) || bytes <= 0) return "";
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index += 1;
  }
  return `${value.toFixed(value >= 100 ? 0 : 1)} ${units[index]}`;
}

function isImage(attachment: { mime: string | null }): boolean {
  return Boolean(attachment.mime?.startsWith("image/"));
}

function addFiles(picked: File[]) {
  error.value = "";
  const { maxFiles, maxFileMb, maxTotalMb } = limits.value;
  for (const file of picked) {
    if (maxFiles > 0 && files.value.length >= maxFiles) {
      error.value = t("detail.localReplyTooMany", { count: maxFiles });
      break;
    }
    if (maxFileMb > 0 && file.size > maxFileMb * 1024 * 1024) {
      error.value = t("detail.localReplyFileTooLarge", { name: file.name, mb: maxFileMb });
      continue;
    }
    if (maxTotalMb > 0) {
      const total = files.value.reduce((sum, item) => sum + item.size, 0);
      if (total + file.size > maxTotalMb * 1024 * 1024) {
        error.value = t("detail.localReplyTotalTooLarge", { mb: maxTotalMb });
        break;
      }
    }
    files.value.push(file);
  }
}

function pickFiles(event: Event) {
  const input = event.target as HTMLInputElement;
  addFiles(Array.from(input.files || []));
  input.value = "";
}

function onPaste(event: ClipboardEvent) {
  const picked = Array.from(event.clipboardData?.files || []);
  if (!picked.length) return;
  event.preventDefault();
  addFiles(picked);
}

function removeFile(index: number) {
  files.value.splice(index, 1);
}

async function send() {
  if (busy.value) return;
  const body = text.value.trim();
  if (!body && !files.value.length) {
    error.value = t("detail.localReplyEmptyInput");
    return;
  }
  busy.value = true;
  error.value = "";
  try {
    const reply = await api.createLocalReplyMultipart(props.messageId, body, files.value);
    sync([...items.value, reply]);
    showAll.value = false;
    text.value = "";
    files.value = [];
  } catch (e) {
    error.value = (e as Error).message || t("detail.localReplyFailed");
  } finally {
    busy.value = false;
  }
}

async function remove(reply: LocalReply) {
  const ok = await confirmDialog({ message: t("detail.localReplyDeleteConfirm"), danger: true });
  if (!ok) return;
  try {
    await api.deleteLocalReply(reply.id);
    sync(items.value.filter((item) => item.id !== reply.id));
  } catch (e) {
    error.value = (e as Error).message || t("detail.saveFailed");
  }
}

function openMenu(reply: LocalReply, x: number, y: number, trigger: HTMLElement | null) {
  menuReply.value = reply;
  menuTrigger.value = trigger;
  menuX.value = x;
  menuY.value = y;
  menuOpen.value = true;
}

function closeMenu(reason: "escape" | "outside" | "select" | "viewport") {
  const trigger = menuTrigger.value;
  menuOpen.value = false;
  menuReply.value = null;
  menuTrigger.value = null;
  if ((reason === "escape" || reason === "select") && trigger) {
    void nextTick(() => trigger.focus());
  }
}

function openMenuAt(event: MouseEvent, reply: LocalReply) {
  event.preventDefault();
  event.stopPropagation();
  openMenu(reply, event.clientX, event.clientY, event.currentTarget as HTMLElement | null);
}

function openMenuFromButton(event: MouseEvent, reply: LocalReply) {
  event.preventDefault();
  event.stopPropagation();
  const target = event.currentTarget as HTMLElement | null;
  if (!target) return;
  const rect = target.getBoundingClientRect();
  openMenu(reply, rect.right + 4, rect.bottom + 4, target);
}

function onReplyKeydown(event: KeyboardEvent, reply: LocalReply) {
  const target = event.currentTarget as HTMLElement | null;
  const isMenuKey =
    event.key === "ContextMenu" ||
    (event.shiftKey && event.key === "F10") ||
    (event.key.toLowerCase() === "m" &&
      event.target === target &&
      !event.altKey &&
      !event.ctrlKey &&
      !event.metaKey);
  if (!isMenuKey || !target) return;
  event.preventDefault();
  const rect = target.getBoundingClientRect();
  openMenu(reply, rect.left + 16, rect.top + 12, target);
}

function onMenuSelect(id: string) {
  const reply = menuReply.value;
  closeMenu("select");
  if (!reply) return;
  if (id === "copy-text") {
    void copyTextToClipboard(reply.text || "").then((ok) => {
      showToast(ok ? t("chat.textCopied") : t("share.copyFailed"), ok ? "success" : "error");
    });
  } else if (id === "delete") {
    void remove(reply);
  }
}

let longPressTimer: number | undefined;
let longPressOrigin = { x: 0, y: 0 };
let longPressReply: LocalReply | null = null;
let longPressTrigger: HTMLElement | null = null;
let suppressReplyClick = false;
let suppressReplyClickTimer: number | undefined;

function clearLongPress() {
  if (longPressTimer !== undefined) {
    window.clearTimeout(longPressTimer);
    longPressTimer = undefined;
  }
  longPressReply = null;
  longPressTrigger = null;
}

function armReplyClickSuppression() {
  suppressReplyClick = true;
  window.clearTimeout(suppressReplyClickTimer);
  suppressReplyClickTimer = window.setTimeout(() => {
    suppressReplyClick = false;
  }, 700);
}

function onReplyClickCapture(event: MouseEvent) {
  if (!suppressReplyClick) return;
  suppressReplyClick = false;
  event.preventDefault();
  event.stopPropagation();
}

function onReplyPointerDown(event: PointerEvent, reply: LocalReply) {
  if (event.pointerType === "mouse" || event.button !== 0) return;
  clearLongPress();
  longPressOrigin = { x: event.clientX, y: event.clientY };
  longPressReply = reply;
  longPressTrigger = event.currentTarget as HTMLElement | null;
  longPressTimer = window.setTimeout(() => {
    longPressTimer = undefined;
    armReplyClickSuppression();
    if (longPressReply) {
      openMenu(longPressReply, longPressOrigin.x, longPressOrigin.y, longPressTrigger);
    }
  }, 550);
}

function onReplyPointerMove(event: PointerEvent) {
  if (longPressTimer === undefined) return;
  if (
    Math.hypot(
      event.clientX - longPressOrigin.x,
      event.clientY - longPressOrigin.y,
    ) > 10
  ) {
    clearLongPress();
  }
}

let repliesSeq = 0;

async function loadReplies() {
  if (props.replies !== undefined) return;
  const seq = ++repliesSeq;
  const messageId = props.messageId;
  try {
    const result = await api.listLocalReplies(messageId);
    if (seq !== repliesSeq) return;
    items.value = result.items || [];
    localRepliesCache[messageId] = items.value;
    localRepliesLoaded.add(messageId);
  } catch {
    if (seq === repliesSeq) items.value = [];
  }
}

watch(
  () => props.messageId,
  () => {
    showAll.value = false;
    items.value = [];
    void loadReplies();
  },
);

onMounted(() => {
  void loadProfile();
  void loadReplies();
});

onBeforeUnmount(() => {
  clearLongPress();
  window.clearTimeout(suppressReplyClickTimer);
});
</script>

<template>
  <section :class="compact ? 'ml-11 mt-2 rounded-2xl border border-line/55 bg-panel/95 p-2.5 shadow-depth-card backdrop-blur-md' : 'mt-5 rounded-2xl border border-line/55 bg-panel/95 p-3 shadow-depth-card backdrop-blur-md'">
    <div class="relative border-l border-accent/25 pl-4">
      <div class="flex min-h-7 items-center gap-2">
        <span class="text-caption font-semibold text-accent">{{ t("detail.localReplies") }}</span>
        <span v-if="items.length" class="rounded-full bg-accent/10 px-1.5 text-micro font-medium tabular-nums text-accent">{{ items.length }}</span>
        <button
          v-if="!showComposer"
          type="button"
          class="ml-auto inline-flex min-h-[28px] items-center rounded-full px-2.5 text-caption font-medium text-accent transition-colors hover:bg-accent/10"
          @click="emit('open-composer')"
        >
          {{ t("local.reply") }}
        </button>
      </div>

      <div v-if="items.length" class="space-y-1.5">
        <button
          v-if="hiddenCount > 0"
          type="button"
          class="text-caption text-muted transition-colors hover:text-accent"
          @click="showAll = true"
        >
          {{ t("local.showAllReplies", { count: items.length }) }}
        </button>
        <button
          v-else-if="showAll && visibleLimit > 0 && items.length > visibleLimit"
          type="button"
          class="text-caption text-muted transition-colors hover:text-accent"
          @click="showAll = false"
        >
          {{ t("local.showFewerReplies") }}
        </button>

        <article
          v-for="reply in visibleItems"
          :key="reply.id"
          tabindex="0"
          class="group relative rounded-xl border border-accent/25 bg-raised/95 px-2.5 py-2 outline-none shadow-depth-card backdrop-blur-sm focus-visible:ring-2 focus-visible:ring-focus/40"
          @click.capture="onReplyClickCapture"
          @contextmenu.prevent="openMenuAt($event, reply)"
          @keydown="onReplyKeydown($event, reply)"
          @pointerdown="onReplyPointerDown($event, reply)"
          @pointermove="onReplyPointerMove"
          @pointerup="clearLongPress"
          @pointercancel="clearLongPress"
        >
          <span class="absolute -left-[19px] top-3.5 h-1.5 w-1.5 rounded-full bg-accent/60" aria-hidden="true"></span>
          <div class="flex items-start gap-2">
            <Avatar
              kind="profile"
              :id="reply.author_user_id ?? profile?.id ?? 0"
              :src="reply.author_avatar_url || (reply.author_user_id == null ? profile?.avatar_url : null)"
              :name="replyName(reply)"
              :size="24"
              class="mt-0.5"
            />
            <div class="min-w-0 flex-1">
              <div class="flex items-center gap-1.5 text-caption text-muted">
                <span class="min-w-0 truncate font-medium text-fg2">{{ replyName(reply) }}</span>
                <span class="rounded-full border border-accent/20 px-1.5 text-micro text-accent">{{ t("local.badge") }}</span>
                <span v-if="reply.created_at" class="shrink-0 tabular-nums">{{ formatDateTime(reply.created_at, "") }}</span>
                <span class="ml-auto flex shrink-0 items-center gap-0.5 opacity-100 transition-opacity md:opacity-0 md:group-hover:opacity-100 md:group-focus-within:opacity-100">
                  <button
                    type="button"
                    class="inline-grid h-6 w-6 place-items-center rounded-full text-muted hover:bg-panel2 hover:text-fg"
                    :aria-label="t('chat.messageActions')"
                    :title="t('chat.messageActions')"
                    aria-haspopup="menu"
                    :aria-expanded="menuOpen && menuReply?.id === reply.id"
                    @click.stop="openMenuFromButton($event, reply)"
                  >
                    <AppIcon name="menu" :size="13" />
                  </button>
                  <button
                    type="button"
                    class="shrink-0 rounded-full p-0.5 hover:bg-danger/10 hover:text-danger"
                    :aria-label="t('detail.localReplyDelete')"
                    :title="t('detail.localReplyDelete')"
                    @click="remove(reply)"
                  >×</button>
                </span>
              </div>
              <p v-if="reply.text" class="mt-1 whitespace-pre-wrap break-words text-body text-fg">{{ reply.text }}</p>
              <div v-if="reply.attachments.length" class="mt-2 grid gap-1.5 sm:grid-cols-2">
                <template v-for="attachment in reply.attachments" :key="attachment.id">
                  <div v-if="isImage(attachment)" class="relative overflow-hidden rounded-lg border border-line/50">
                    <MaskedImage
                      :src="attachment.thumb_url || attachment.url"
                      :href="attachment.url"
                      :alt="attachment.file_name || ''"
                      img-class="max-h-40 w-full object-cover"
                    />
                    <a
                      :href="attachment.url"
                      :download="mediaDownloadName({ id: attachment.id, fileName: attachment.file_name, mime: attachment.mime })"
                      class="absolute right-1.5 top-1.5 z-10 inline-flex min-h-[28px] items-center rounded-full bg-black/60 px-2.5 text-caption text-white"
                    >{{ t("local.download") }}</a>
                  </div>
                  <a
                    v-else
                    :href="attachment.url"
                    :download="mediaDownloadName({ id: attachment.id, fileName: attachment.file_name, mime: attachment.mime })"
                    class="flex items-center gap-2 rounded-lg border border-line/50 bg-panel/70 px-2.5 py-1.5 text-meta transition-colors hover:border-accent/40"
                  >
                    <span class="min-w-0 flex-1 truncate">{{ attachment.file_name || t("detail.localReplyAttachment") }}</span>
                    <span class="shrink-0 text-muted">{{ formatSize(attachment.size_bytes) }}</span>
                    <span class="shrink-0 text-accent">{{ t("local.download") }}</span>
                  </a>
                </template>
              </div>
            </div>
          </div>
        </article>
      </div>

      <p v-else-if="!showComposer" class="mt-1 text-caption text-muted">{{ t("detail.localReplyEmpty") }}</p>

      <div v-if="showComposer" class="mt-2 space-y-1.5">
        <div class="flex items-center gap-2">
          <Avatar
            kind="profile"
            :id="profile?.id ?? 0"
            :src="profile?.avatar_url"
            :name="authorName"
            :size="24"
          />
          <span class="text-caption text-muted">
            {{ t("local.replyAs", { name: authorName || t("common.unknown") }) }}
          </span>
        </div>
        <div v-if="files.length" class="flex flex-wrap gap-1.5">
          <span
            v-for="(file, index) in files"
            :key="`${file.name}-${index}`"
            class="inline-flex max-w-full items-center gap-1 rounded-full border border-line bg-panel px-2 py-0.5 text-caption"
          >
            <span class="min-w-0 truncate">{{ file.name }}</span>
            <button type="button" class="text-muted hover:text-danger" :aria-label="t('detail.localReplyRemoveFile')" @click="removeFile(index)">×</button>
          </span>
        </div>
        <div class="flex items-end gap-1.5">
          <textarea
            v-model="text"
            class="input min-h-[40px] flex-1 resize-y rounded-xl py-2 text-body"
            rows="1"
            :placeholder="t('detail.localReplyPlaceholder')"
            :aria-label="t('detail.localReplyPlaceholder')"
            @keydown.ctrl.enter.prevent="send"
            @keydown.meta.enter.prevent="send"
            @paste="onPaste"
          ></textarea>
          <input ref="fileInput" type="file" multiple class="sr-only" @change="pickFiles" />
          <button
            type="button"
            class="btn-ghost inline-flex h-10 w-10 shrink-0 items-center justify-center !rounded-full !p-0 text-body"
            :aria-label="t('detail.localReplyAddFiles')"
            :title="t('detail.localReplyAddFiles')"
            @click="fileInput?.click()"
          >
            +
          </button>
          <button
            type="button"
            class="btn-primary min-h-10 shrink-0 !rounded-full px-3.5 text-meta"
            :disabled="busy"
            :aria-busy="busy || undefined"
            @click="send"
          >
            {{ busy ? t("common.saving") : t("detail.localReplySend") }}
          </button>
        </div>
        <p class="text-caption text-muted">{{ hintText }}</p>
        <p v-if="error" class="text-meta text-danger" role="alert">{{ error }}</p>
      </div>
    </div>
  </section>

  <MessageContextMenu
    :open="menuOpen"
    :x="menuX"
    :y="menuY"
    :label="t('chat.messageActions')"
    :items="menuItems"
    @select="onMenuSelect"
    @close="closeMenu"
  />
</template>
