<script setup lang="ts">
import { computed, onMounted } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api, type SourceChat } from "../lib/api";
import { contentTypeLabel, useI18n, type Locale } from "../lib/i18n";
import Avatar from "./Avatar.vue";
import { useProfile } from "../lib/profile";
import { useSourceChats } from "../lib/chats";
import BrandLockup from "./brand/BrandLockup.vue";
import BrandMark from "./brand/BrandMark.vue";
import AppIcon from "./ui/AppIcon.vue";
import IconButton from "./ui/IconButton.vue";
import { showToast } from "../lib/toast";

withDefaults(
  defineProps<{
    collapsed?: boolean;
    showToggle?: boolean;
    showBrand?: boolean;
  }>(),
  { collapsed: false, showToggle: true, showBrand: true },
);

const emit = defineEmits<{
  (e: "navigate"): void;
  (e: "toggle-collapse"): void;
  (e: "open-palette"): void;
}>();

const route = useRoute();
const router = useRouter();
const { t, locale, setLocale } = useI18n();
const { chats, loadSourceChats } = useSourceChats();
const { profile, loadProfile } = useProfile();
const profileName = computed(
  () => profile.value?.display_name || profile.value?.username || "",
);
const shortcutLabel =
  typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform)
    ? "⌘K"
    : "Ctrl K";

const browseItems = computed(() => [
  { key: "overview", to: "/", icon: "overview", label: t("nav.overview") },
  { key: "messages", to: "/messages", icon: "messages", label: t("nav.messages") },
  { key: "search", to: "/search", icon: "search", label: t("nav.search") },
  { key: "library", to: "/library", icon: "library", label: t("nav.library") },
  { key: "local", to: "/local", icon: "messages", label: t("nav.local") },
  { key: "trash", to: "/trash", icon: "trash", label: t("nav.trash") },
]);
const manageItems = computed(() => [
  { key: "access", to: "/access", icon: "access", label: t("nav.access") },
  { key: "jobs", to: "/jobs", icon: "jobs", label: t("nav.jobs") },
]);
const languageOptions = computed<{ value: Locale; label: string }[]>(() => [
  { value: "zh", label: languageLabel("zh") },
  { value: "en", label: languageLabel("en") },
]);

function languageLabel(value: Locale): string {
  try {
    return (
      new Intl.DisplayNames([locale.value], { type: "language" }).of(
        value === "zh" ? "zh-CN" : "en",
      ) ?? value.toUpperCase()
    );
  } catch {
    return value.toUpperCase();
  }
}

function isActive(item: { key: string; to: string }): boolean {
  if (item.key === "overview") return route.path === "/";
  if (item.key === "messages") {
    return (
      route.path === "/messages" ||
      route.name === "chat" ||
      route.name === "message-detail" ||
      route.name === "message-deep-link"
    );
  }
  return route.path === item.to || route.path.startsWith(`${item.to}/`);
}

function chatActive(chat: SourceChat): boolean {
  return route.path === `/chat/${chat.tg_chat_id}`;
}

interface ChatRow extends SourceChat {
  preview: string;
  timeLabel: string;
  countLabel: string;
}

function chatPreview(chat: SourceChat): string {
  const body = (chat.last_caption || chat.last_text || "").replace(/\s+/g, " ").trim();
  if (body) return body;
  const type = (chat.last_content_type || "").trim().toLowerCase();
  if (!type || type === "text") return "";
  return contentTypeLabel(type);
}

function chatTime(chat: SourceChat): string {
  if (!chat.last_date) return "";
  const date = new Date(chat.last_date);
  if (Number.isNaN(date.getTime())) return "";
  const now = new Date();
  const sameDay = date.toDateString() === now.toDateString();
  try {
    if (sameDay) {
      return new Intl.DateTimeFormat(locale.value, {
        hour: "2-digit",
        minute: "2-digit",
      }).format(date);
    }
    if (date.getFullYear() === now.getFullYear()) {
      return new Intl.DateTimeFormat(locale.value, {
        month: "short",
        day: "numeric",
      }).format(date);
    }
    return new Intl.DateTimeFormat(locale.value, {
      year: "numeric",
      month: "short",
      day: "numeric",
    }).format(date);
  } catch {
    return "";
  }
}

function formatCount(value: number): string {
  if (!Number.isFinite(value) || value < 0) return "0";
  if (value < 1000) return String(value);
  try {
    return new Intl.NumberFormat(locale.value, {
      notation: "compact",
      maximumFractionDigits: 1,
    }).format(value);
  } catch {
    return String(value);
  }
}

const chatRows = computed<ChatRow[]>(() =>
  chats.value.map((chat) => ({
    ...chat,
    preview: chatPreview(chat),
    timeLabel: chatTime(chat),
    countLabel: formatCount(chat.message_count),
  })),
);

async function logout() {
  await api.logout();
  emit("navigate");
  router.push("/login");
}

async function changeLanguage(value: Locale) {
  const previous = locale.value;
  setLocale(value);
  try {
    await api.putSettings({ language: value });
  } catch (error: any) {
    setLocale(previous);
    showToast(error?.message || t("common.failed"), "error");
  }
}

function toggleLanguage() {
  void changeLanguage(locale.value === "zh" ? "en" : "zh");
}

onMounted(() => {
  void loadSourceChats();
  void loadProfile();
});
</script>

<template>
  <div class="flex h-full min-h-0 flex-col bg-panel">
    <header
      v-if="showBrand"
      class="flex shrink-0 items-center gap-2 px-2 pb-2 pt-3"
      :class="collapsed ? 'flex-col' : ''"
    >
      <div v-if="!collapsed" class="min-w-0 flex-1 pl-1">
        <BrandLockup :size="28" />
      </div>
      <BrandMark v-else :size="28" class="text-accent" />
      <IconButton
        v-if="showToggle"
        :icon="collapsed ? 'chevron-right' : 'arrow-left'"
        :label="collapsed ? t('nav.expandSidebar') : t('nav.collapseSidebar')"
        @click="emit('toggle-collapse')"
      />
    </header>

    <div class="shrink-0 px-2 pb-2">
      <button
        v-if="!collapsed"
        type="button"
        class="flex min-h-9 w-full items-center gap-2 rounded-full border border-line/60 bg-panel2/50 px-3 text-meta text-muted transition-colors hover:bg-panel2 hover:text-fg"
        :aria-label="t('palette.open')"
        :aria-keyshortcuts="'Control+K Meta+K'"
        @click="emit('open-palette')"
      >
        <AppIcon name="search" :size="15" class="shrink-0 opacity-70" />
        <span class="min-w-0 flex-1 truncate text-left">{{ t("palette.open") }}</span>
        <kbd class="shrink-0 rounded border border-line px-1 py-0.5 text-micro text-muted">{{ shortcutLabel }}</kbd>
      </button>
      <IconButton
        v-else
        class="w-full"
        icon="search"
        :label="t('palette.open')"
        @click="emit('open-palette')"
      />
    </div>

    <nav class="min-h-0 flex-1 overflow-y-auto overflow-x-hidden px-2 pb-3" :aria-label="t('nav.primary')">
      <p v-if="!collapsed" class="section-title px-3 pb-1.5 pt-2">{{ t("nav.browse") }}</p>
      <div v-else class="h-1" />
      <router-link
        v-for="item in browseItems"
        :key="item.key"
        :to="item.to"
        class="nav-item sidebar-row min-h-9"
        :class="[collapsed ? 'justify-center gap-0 px-0' : '', isActive(item) ? 'nav-item-active' : '']"
        :aria-current="isActive(item) ? 'page' : undefined"
        :aria-label="collapsed ? item.label : undefined"
        :title="collapsed ? item.label : undefined"
        active-class=""
        exact-active-class=""
        @click="emit('navigate')"
      >
        <AppIcon
          :name="item.icon"
          :size="17"
          class="shrink-0 transition-opacity duration-150 motion-reduce:transition-none"
          :class="collapsed ? 'opacity-90' : 'opacity-80'"
        />
        <span class="sidebar-label truncate" :class="collapsed ? 'sidebar-label-collapsed' : ''">{{ item.label }}</span>
      </router-link>

      <div v-if="collapsed" class="mx-2 my-2 h-px bg-line/70" />
      <p v-if="!collapsed" class="section-title px-3 pb-1.5 pt-4">{{ t("nav.manage") }}</p>
      <router-link
        v-for="item in manageItems"
        :key="item.key"
        :to="item.to"
        class="nav-item sidebar-row min-h-9"
        :class="[collapsed ? 'justify-center gap-0 px-0' : '', isActive(item) ? 'nav-item-active' : '']"
        :aria-current="isActive(item) ? 'page' : undefined"
        :aria-label="collapsed ? item.label : undefined"
        :title="collapsed ? item.label : undefined"
        active-class=""
        exact-active-class=""
        @click="emit('navigate')"
      >
        <AppIcon
          :name="item.icon"
          :size="17"
          class="shrink-0 transition-opacity duration-150 motion-reduce:transition-none"
          :class="collapsed ? 'opacity-90' : 'opacity-80'"
        />
        <span class="sidebar-label truncate" :class="collapsed ? 'sidebar-label-collapsed' : ''">{{ item.label }}</span>
      </router-link>

      <template v-if="chatRows.length">
        <div v-if="collapsed" class="mx-2 my-2 h-px bg-line/70" />
        <p v-if="!collapsed" class="section-title px-3 pb-1.5 pt-4">{{ t("nav.sources") }}</p>
        <router-link
          v-for="chat in chatRows"
          :key="chat.tg_chat_id"
          :to="`/chat/${chat.tg_chat_id}`"
          class="nav-item sidebar-row"
          :class="[
            collapsed ? 'min-h-9 justify-center gap-0 px-0' : 'source-chat-row',
            chatActive(chat) ? 'nav-item-active source-chat-active' : '',
          ]"
          :aria-current="chatActive(chat) ? 'page' : undefined"
          :aria-label="collapsed ? chat.title : undefined"
          :title="chat.title"
          active-class=""
          exact-active-class=""
          @click="emit('navigate')"
        >
          <span
            v-if="!collapsed"
            class="source-chat-rail"
            :class="chatActive(chat) ? 'opacity-100' : 'opacity-0'"
            aria-hidden="true"
          />
          <Avatar
            kind="chat"
            :id="chat.tg_chat_id"
            :name="chat.title"
            :size="collapsed ? 18 : 34"
          />
          <span v-if="!collapsed" class="source-chat-main">
            <span class="source-chat-top">
              <span class="source-chat-title">{{ chat.title }}</span>
              <span v-if="chat.timeLabel" class="source-chat-time">{{ chat.timeLabel }}</span>
            </span>
            <span class="source-chat-bottom">
              <span
                class="source-chat-preview"
                :class="chat.preview ? '' : 'source-chat-preview-empty'"
              >{{ chat.preview || "—" }}</span>
              <span class="source-chat-count">{{ chat.countLabel }}</span>
            </span>
          </span>
        </router-link>
      </template>
    </nav>

    <div class="shrink-0 border-t border-line px-2 py-2">
      <p v-if="!collapsed" class="section-title px-3 pb-1 pt-1">{{ t("nav.account") }}</p>
      <router-link
        v-if="profile"
        to="/settings?tab=account"
        class="nav-item sidebar-row min-h-10"
        :class="collapsed ? 'justify-center gap-0 px-0' : ''"
        :aria-label="t('settings.tabAccount')"
        :title="profileName || t('settings.tabAccount')"
        active-class=""
        exact-active-class=""
        @click="emit('navigate')"
      >
        <Avatar
          kind="profile"
          :id="profile.id ?? 0"
          :src="profile.avatar_url"
          :name="profileName"
          :size="collapsed ? 20 : 26"
        />
        <span class="sidebar-label truncate" :class="collapsed ? 'sidebar-label-collapsed' : ''">{{ profileName }}</span>
      </router-link>
      <router-link
        to="/settings"
        class="nav-item sidebar-row min-h-9"
        :class="[collapsed ? 'justify-center gap-0 px-0' : '', isActive({ key: 'settings', to: '/settings' }) ? 'nav-item-active' : '']"
        :aria-current="isActive({ key: 'settings', to: '/settings' }) ? 'page' : undefined"
        :aria-label="collapsed ? t('nav.settings') : undefined"
        :title="collapsed ? t('nav.settings') : undefined"
        active-class=""
        exact-active-class=""
        @click="emit('navigate')"
      >
        <AppIcon
          name="settings"
          :size="17"
          class="shrink-0 transition-opacity duration-150 motion-reduce:transition-none"
          :class="collapsed ? 'opacity-90' : 'opacity-80'"
        />
        <span class="sidebar-label truncate" :class="collapsed ? 'sidebar-label-collapsed' : ''">{{ t("nav.settings") }}</span>
      </router-link>

      <div
        v-if="!collapsed"
        class="mt-2 flex items-center gap-1 rounded-lg bg-panel2 p-1"
        role="group"
        :aria-label="t('nav.language')"
      >
        <AppIcon name="globe" :size="14" class="ml-1 shrink-0 text-muted" />
        <button
          v-for="option in languageOptions"
          :key="option.value"
          type="button"
          class="min-w-0 flex-1 truncate rounded-md px-2 py-1 text-meta transition-colors"
          :class="locale === option.value ? 'bg-panel text-fg shadow-sm' : 'text-muted hover:text-fg'"
          :aria-pressed="locale === option.value"
          :title="option.label"
          @click="changeLanguage(option.value)"
        >
          {{ option.label }}
        </button>
      </div>
      <IconButton
        v-else
        class="mt-1 w-full"
        icon="globe"
        :label="t('nav.language')"
        @click="toggleLanguage"
      />

      <button
        type="button"
        class="nav-item sidebar-row mt-1 w-full min-h-9 text-left"
        :class="collapsed ? 'justify-center gap-0 px-0' : ''"
        :aria-label="collapsed ? t('nav.logout') : undefined"
        :title="collapsed ? t('nav.logout') : undefined"
        @click="logout"
      >
        <AppIcon
          name="logout"
          :size="17"
          class="shrink-0 transition-opacity duration-150 motion-reduce:transition-none"
          :class="collapsed ? 'opacity-90' : 'opacity-80'"
        />
        <span class="sidebar-label truncate" :class="collapsed ? 'sidebar-label-collapsed' : ''">{{ t("nav.logout") }}</span>
      </button>
    </div>
  </div>
</template>

<style scoped>
.sidebar-label {
  max-width: 12rem;
  overflow: hidden;
  opacity: 1;
  transition:
    max-width 150ms ease,
    opacity 150ms ease;
}

.sidebar-label-collapsed {
  max-width: 0;
  opacity: 0;
}

.sidebar-row {
  transition:
    color 150ms ease,
    background-color 150ms ease,
    column-gap 150ms ease;
}

.source-chat-row {
  position: relative;
  min-height: 3.25rem;
  align-items: center;
  gap: 0.625rem;
  padding: 0.375rem 0.5rem 0.375rem 0.625rem;
}

.source-chat-rail {
  position: absolute;
  left: 0.125rem;
  top: 0.5rem;
  bottom: 0.5rem;
  width: 3px;
  border-radius: 9999px;
  background-color: rgb(var(--color-accent));
  transition: opacity 150ms ease;
}

.source-chat-main {
  display: flex;
  min-width: 0;
  flex: 1 1 0%;
  flex-direction: column;
  gap: 0.125rem;
}

.source-chat-top,
.source-chat-bottom {
  display: flex;
  min-width: 0;
  align-items: baseline;
  gap: 0.5rem;
}

.source-chat-title {
  min-width: 0;
  flex: 1 1 0%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 600;
  color: rgb(var(--color-fg));
}

.source-chat-time {
  flex-shrink: 0;
  font-size: 10px;
  line-height: 1rem;
  font-variant-numeric: tabular-nums;
  color: rgb(var(--color-muted));
  opacity: 0.65;
}

.source-chat-bottom {
  align-items: center;
}

.source-chat-preview {
  min-width: 0;
  flex: 1 1 0%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
  line-height: 1rem;
  color: rgb(var(--color-muted));
}

.source-chat-preview-empty {
  font-style: italic;
  opacity: 0.7;
}

.source-chat-count {
  flex-shrink: 0;
  min-width: 1rem;
  padding: 0;
  background-color: transparent;
  font-size: 10px;
  opacity: 0.65;
  line-height: 1.125rem;
  font-variant-numeric: tabular-nums;
  text-align: center;
  color: rgb(var(--color-muted));
}

.source-chat-active .source-chat-count {
  background-color: rgb(var(--color-accent) / 0.15);
  color: rgb(var(--color-accent));
}

@media (prefers-reduced-motion: reduce) {
  .sidebar-label,
  .sidebar-row,
  .source-chat-rail {
    transition: none;
  }
}
</style>
