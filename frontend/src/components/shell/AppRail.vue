<script setup lang="ts">
import { computed, onMounted } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "../../lib/api";
import { useI18n, type Locale } from "../../lib/i18n";
import { useTheme } from "../../lib/theme";
import { useProfile } from "../../lib/profile";
import Avatar from "../Avatar.vue";
import BrandMark from "../brand/BrandMark.vue";
import BrandLockup from "../brand/BrandLockup.vue";
import AppIcon from "../ui/AppIcon.vue";
import IconButton from "../ui/IconButton.vue";
import { showToast } from "../../lib/toast";

withDefaults(defineProps<{ expanded?: boolean }>(), { expanded: false });
const emit = defineEmits<{ (e: "toggle"): void }>();

const route = useRoute();
const router = useRouter();
const { t, locale, setLocale } = useI18n();
const { resolved, setTheme } = useTheme();
const { profile, loadProfile } = useProfile();
const displayName = computed(
  () => profile.value?.display_name || profile.value?.username || "",
);
const isSettingsRoute = computed(() => route.path.startsWith("/settings"));
const isAccountRoute = computed(
  () => isSettingsRoute.value && String(route.query.tab || "") === "account",
);

const primaryItems = computed(() => [
  { key: "overview", to: "/", icon: "overview", label: t("nav.overview") },
  { key: "messages", to: "/messages", icon: "messages", label: t("nav.messages") },
  { key: "search", to: "/search", icon: "search", label: t("nav.search") },
  { key: "library", to: "/library", icon: "library", label: t("nav.library") },
  { key: "local", to: "/local", icon: "local", label: t("nav.local") },
  { key: "trash", to: "/trash", icon: "trash", label: t("nav.trash") },
]);

const manageItems = computed(() => [
  { key: "access", to: "/access", icon: "access", label: t("nav.access") },
  { key: "jobs", to: "/jobs", icon: "jobs", label: t("nav.jobs") },
]);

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

async function toggleLanguage() {
  const previous = locale.value;
  const next: Locale = previous === "zh" ? "en" : "zh";
  setLocale(next);
  try {
    await api.putSettings({ language: next });
  } catch (error: any) {
    setLocale(previous);
    showToast(error?.message || t("common.failed"), "error");
  }
}

function toggleTheme() {
  setTheme(resolved.value === "dark" ? "light" : "dark");
}

async function logout() {
  await api.logout();
  await router.push("/login");
}

onMounted(() => {
  void loadProfile();
});
</script>

<template>
  <nav
    class="flex h-full w-full flex-col bg-panel/95 py-3 scrollbar-none"
    :class="expanded ? 'items-stretch gap-1 overflow-y-auto overflow-x-hidden px-2.5' : 'items-center gap-1 overflow-y-auto overflow-x-hidden px-2'"
    :aria-label="t('nav.primary')"
  >
    <div
      class="flex w-full shrink-0 items-center"
      :class="expanded ? 'gap-1 px-1' : 'flex-col gap-1'"
    >
      <router-link
        to="/"
        class="flex min-w-0 items-center rounded-2xl transition-colors hover:bg-panel2"
        :class="expanded ? 'h-11 flex-1 gap-2.5 px-1' : 'h-11 w-11 justify-center'"
        :aria-label="'VaultPup'"
        title="VaultPup"
      >
        <BrandLockup v-if="expanded" :size="26" compact />
        <BrandMark v-else :size="30" />
      </router-link>
      <IconButton
        :icon="expanded ? 'arrow-left' : 'chevron-right'"
        :label="expanded ? t('nav.collapseSidebar') : t('nav.expandSidebar')"
        :size="16"
        @click="emit('toggle')"
      />
    </div>

    <div class="my-1 h-px w-full shrink-0 bg-line/60" aria-hidden="true" />

    <router-link
      v-for="item in primaryItems"
      :key="item.key"
      :to="item.to"
      class="rail-link"
      :class="[isActive(item) ? 'rail-link-active' : '', expanded ? 'rail-link-wide' : '']"
      :aria-current="isActive(item) ? 'page' : undefined"
      :aria-label="item.label"
      :title="item.label"
      active-class=""
      exact-active-class=""
    >
      <span v-if="isActive(item)" class="rail-indicator" aria-hidden="true" />
      <AppIcon :name="item.icon" :size="20" />
      <span v-if="expanded" class="min-w-0 flex-1 truncate">{{ item.label }}</span>
    </router-link>

    <div class="my-1 h-px w-full shrink-0 bg-line/60" aria-hidden="true" />

    <router-link
      v-for="item in manageItems"
      :key="item.key"
      :to="item.to"
      class="rail-link"
      :class="[isActive(item) ? 'rail-link-active' : '', expanded ? 'rail-link-wide' : '']"
      :aria-current="isActive(item) ? 'page' : undefined"
      :aria-label="item.label"
      :title="item.label"
      active-class=""
      exact-active-class=""
    >
      <span v-if="isActive(item)" class="rail-indicator" aria-hidden="true" />
      <AppIcon :name="item.icon" :size="20" />
      <span v-if="expanded" class="min-w-0 flex-1 truncate">{{ item.label }}</span>
    </router-link>

    <div class="min-h-2 flex-1" />

    <router-link
      to="/settings?tab=account"
      class="rail-link"
      :class="[isAccountRoute ? 'rail-link-active' : '', expanded ? 'rail-link-wide' : '']"
      :aria-label="displayName || t('settings.tabAccount')"
      :title="displayName || t('settings.tabAccount')"
      active-class=""
      exact-active-class=""
    >
      <span v-if="isAccountRoute" class="rail-indicator" aria-hidden="true" />
      <Avatar
        kind="profile"
        :id="profile?.id ?? 0"
        :src="profile?.avatar_url"
        :name="displayName"
        :size="28"
      />
      <span v-if="expanded" class="min-w-0 flex-1 truncate">{{ displayName || t("settings.tabAccount") }}</span>
    </router-link>

    <button
      type="button"
      class="rail-link"
      :class="expanded ? 'rail-link-wide' : ''"
      :aria-label="t('shell.toggleTheme')"
      :title="t('shell.toggleTheme')"
      @click="toggleTheme"
    >
      <AppIcon :name="resolved === 'dark' ? 'sun' : 'moon'" :size="18" />
      <span v-if="expanded" class="min-w-0 flex-1 truncate">{{ t("shell.toggleTheme") }}</span>
    </button>
    <button
      type="button"
      class="rail-link"
      :class="expanded ? 'rail-link-wide' : ''"
      :aria-label="t('nav.language')"
      :title="`${t('nav.language')} · ${locale.toUpperCase()}`"
      @click="toggleLanguage"
    >
      <AppIcon name="globe" :size="18" />
      <span v-if="expanded" class="min-w-0 flex-1 truncate">{{ t("nav.language") }}</span>
      <span v-if="expanded" class="shrink-0 text-meta uppercase text-muted">{{ locale }}</span>
    </button>
    <router-link
      to="/settings"
      class="rail-link"
      :class="[isSettingsRoute && !isAccountRoute ? 'rail-link-active' : '', expanded ? 'rail-link-wide' : '']"
      :aria-current="isSettingsRoute && !isAccountRoute ? 'page' : undefined"
      :aria-label="t('nav.settings')"
      :title="t('nav.settings')"
      active-class=""
      exact-active-class=""
    >
      <span v-if="isSettingsRoute && !isAccountRoute" class="rail-indicator" aria-hidden="true" />
      <AppIcon name="settings" :size="20" />
      <span v-if="expanded" class="min-w-0 flex-1 truncate">{{ t("nav.settings") }}</span>
    </router-link>
    <button
      type="button"
      class="rail-link"
      :class="expanded ? 'rail-link-wide' : ''"
      :aria-label="t('nav.logout')"
      :title="t('nav.logout')"
      @click="logout"
    >
      <AppIcon name="logout" :size="20" />
      <span v-if="expanded" class="min-w-0 flex-1 truncate">{{ t("nav.logout") }}</span>
    </button>
  </nav>
</template>

<style scoped>
.rail-link {
  position: relative;
  display: inline-flex;
  height: 2.5rem;
  width: 2.5rem;
  flex-shrink: 0;
  align-items: center;
  justify-content: center;
  gap: 0.75rem;
  border-radius: 0.75rem;
  padding-inline: 0;
  color: rgb(var(--color-muted));
  transition:
    color 150ms ease,
    background-color 150ms ease;
}
.rail-link-wide {
  width: 100%;
  justify-content: flex-start;
  padding-inline: 0.65rem;
  font-size: 0.8125rem;
  font-weight: 500;
  text-align: left;
}
.rail-link:hover {
  background-color: rgb(var(--color-panel2) / 0.8);
  color: rgb(var(--color-fg));
}
.rail-link-active {
  background-color: rgb(var(--color-accent) / 0.12);
  color: rgb(var(--color-accent));
}
.rail-link-active:hover {
  background-color: rgb(var(--color-accent) / 0.16);
  color: rgb(var(--color-accent));
}
.rail-indicator {
  position: absolute;
  left: -0.5rem;
  top: 50%;
  height: 1.25rem;
  width: 3px;
  transform: translateY(-50%);
  border-radius: 0 9999px 9999px 0;
  background-color: rgb(var(--color-accent));
}
@media (prefers-reduced-motion: reduce) {
  .rail-link {
    transition: none;
  }
}
</style>
