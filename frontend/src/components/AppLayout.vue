<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { provide } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api } from "../lib/api";
import { initAppearance, loadRemoteAppearance } from "../lib/appearance";
import { useI18n } from "../lib/i18n";
import { useTheme } from "../lib/theme";
import SidebarNav from "./SidebarNav.vue";
import AppRail from "./shell/AppRail.vue";
import ChatListPane from "./shell/ChatListPane.vue";
import BrandLockup from "./brand/BrandLockup.vue";
import AppIcon from "./ui/AppIcon.vue";
import IconButton from "./ui/IconButton.vue";
import { MobileNavKey } from "../lib/mobile-nav";
import { lockBodyScroll } from "../lib/scroll-lock";
import { loadSourceChats } from "../lib/chats";
import { useViewportMetrics } from "../lib/viewport";
import CommandPalette from "./CommandPalette.vue";
import PwaInstallPrompt from "./PwaInstallPrompt.vue";
import PwaUpdatePrompt from "./PwaUpdatePrompt.vue";

const SWIPE_EDGE = 24;
const RAIL_STORAGE_KEY = "vaultpup.sidebar.collapsed";
const SWIPE_TRIGGER = 80;
const SWIPE_VERTICAL_TOLERANCE = 40;
const SWIPE_COOLDOWN_MS = 500;
const SWIPE_ROUTES = new Set(["chat", "message-detail", "message-deep-link"]);

const route = useRoute();
const router = useRouter();
const { t } = useI18n();
const { resolved: resolvedTheme, setTheme } = useTheme();
const { keyboardOpen } = useViewportMetrics();
initAppearance();

const mobileOpen = ref(false);
const paletteOpen = ref(false);

function readRailCollapsed(): boolean {
  try {
    const saved = localStorage.getItem(RAIL_STORAGE_KEY);
    if (saved === null) return true;
    return saved === "1";
  } catch {
    return true;
  }
}

const railCollapsed = ref(readRailCollapsed());

function toggleRail(): void {
  railCollapsed.value = !railCollapsed.value;
  try {
    localStorage.setItem(RAIL_STORAGE_KEY, railCollapsed.value ? "1" : "0");
  } catch {}
}
const mobileTrigger = ref<HTMLElement | null>(null);
const mobilePanel = ref<HTMLElement | null>(null);
let gReady = false;
let gTimer: number | undefined;

const primaryTabs = computed(() => [
  { key: "overview", to: "/", icon: "overview", label: t("nav.overview") },
  { key: "messages", to: "/messages", icon: "messages", label: t("nav.messages") },
  { key: "search", to: "/search", icon: "search", label: t("nav.search") },
  { key: "settings", to: "/settings", icon: "settings", label: t("nav.settings") },
]);

const showChatList = computed(
  () => route.name === "messages" || route.name === "chat",
);

function tabActive(tab: { key: string; to: string }): boolean {
  if (tab.key === "overview") return route.path === "/";
  if (tab.key === "messages") {
    return (
      route.path === "/messages" ||
      route.name === "chat" ||
      route.name === "message-detail" ||
      route.name === "message-deep-link"
    );
  }
  return route.path === tab.to;
}

function focusables(): HTMLElement[] {
  if (!mobilePanel.value) return [];
  return Array.from(
    mobilePanel.value.querySelectorAll<HTMLElement>(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    ),
  ).filter((el) => el.offsetParent !== null);
}

function onDrawerKeydown(event: KeyboardEvent) {
  if (event.key === "Escape") {
    event.preventDefault();
    mobileOpen.value = false;
    return;
  }
  if (event.key !== "Tab") return;
  const items = focusables();
  if (!items.length) {
    event.preventDefault();
    return;
  }
  const first = items[0];
  const last = items[items.length - 1];
  const active = document.activeElement as HTMLElement | null;
  if (!active || !mobilePanel.value?.contains(active)) {
    event.preventDefault();
    first.focus();
    return;
  }
  if (event.shiftKey && (active === first || active === mobilePanel.value)) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && active === last) {
    event.preventDefault();
    first.focus();
  }
}

function openMobileNav(trigger?: HTMLElement | null) {
  mobileTrigger.value = trigger ?? null;
  paletteOpen.value = false;
  mobileOpen.value = true;
}

provide(MobileNavKey, openMobileNav);

function openPalette() {
  mobileOpen.value = false;
  paletteOpen.value = true;
}

function isTyping(event: KeyboardEvent): boolean {
  const target = event.target as HTMLElement | null;
  return Boolean(
    target?.closest("input, textarea, select, [contenteditable='true']"),
  );
}

function isChatShortcutContext(): boolean {
  return (
    route.name === "chat" ||
    route.path === "/messages" ||
    route.name === "message-detail" ||
    route.name === "message-deep-link"
  );
}

function toggleThemeShortcut(): void {
  setTheme(resolvedTheme.value === "dark" ? "light" : "dark");
}

async function openConversationSearch(): Promise<void> {
  if (paletteOpen.value) paletteOpen.value = false;
  if (mobileOpen.value) mobileOpen.value = false;
  if (route.name === "message-detail" || route.name === "message-deep-link") {
    const raw = route.params.id;
    const messageId = Number(Array.isArray(raw) ? raw[0] : raw);
    if (!Number.isInteger(messageId) || messageId <= 0) return;
    try {
      const message = await api.getMessage(messageId);
      const chatId = message.tg_chat_id;
      if (chatId == null) return;
      const query: Record<string, string> = { search: "1" };
      if (message.message_thread_id != null) {
        query.thread = String(message.message_thread_id);
      }
      await router.push({ name: "chat", params: { id: chatId }, query });
    } catch {}
    return;
  }
  window.dispatchEvent(new CustomEvent("tgv:chat-search"));
}

function onGlobalKeydown(event: KeyboardEvent) {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    mobileOpen.value = false;
    paletteOpen.value = !paletteOpen.value;
    return;
  }
  if (
    (event.metaKey || event.ctrlKey) &&
    !event.altKey &&
    !event.shiftKey &&
    event.key.toLowerCase() === "f" &&
    isChatShortcutContext()
  ) {
    event.preventDefault();
    void openConversationSearch();
    return;
  }
  if (
    event.altKey &&
    !event.ctrlKey &&
    !event.metaKey &&
    (event.code === "KeyT" || event.key.toLowerCase() === "t") &&
    !isTyping(event)
  ) {
    event.preventDefault();
    toggleThemeShortcut();
    return;
  }
  if (paletteOpen.value || event.metaKey || event.ctrlKey || event.altKey || isTyping(event)) return;
  const key = event.key.toLowerCase();
  if (!gReady && key === "g") {
    gReady = true;
    window.clearTimeout(gTimer);
    gTimer = window.setTimeout(() => (gReady = false), 900);
    return;
  }
  if (!gReady) return;
  const routes: Record<string, string> = {
    o: "/",
    i: "/messages",
    s: "/search",
    l: "/library",
    t: "/trash",
    a: "/access",
    x: "/access?tab=security",
    j: "/jobs",
    ",": "/settings",
  };
  const target = routes[key];
  if (!target) return;
  event.preventDefault();
  gReady = false;
  window.clearTimeout(gTimer);
  void router.push(target);
}

interface SwipeStart {
  x: number;
  y: number;
  pointerId: number;
  path: string;
}

let swipeStart: SwipeStart | null = null;
let swipeTriggeredAt = 0;

function isMobileViewport(): boolean {
  return window.matchMedia("(max-width: 767.98px)").matches;
}

function canSwipeBack(): boolean {
  return isMobileViewport() && SWIPE_ROUTES.has(String(route.name ?? ""));
}

function inHorizontalScroller(node: HTMLElement | null): boolean {
  let current: HTMLElement | null = node;
  let depth = 0;
  while (current && current !== document.body && depth < 8) {
    const overflowX = getComputedStyle(current).overflowX;
    if (
      (overflowX === "auto" || overflowX === "scroll") &&
      current.scrollWidth > current.clientWidth + 2
    ) {
      return true;
    }
    current = current.parentElement;
    depth += 1;
  }
  return false;
}

function onSwipePointerDown(event: PointerEvent) {
  if (!event.isPrimary || event.button !== 0) return;
  if (!canSwipeBack() || mobileOpen.value || paletteOpen.value) return;
  if (event.clientX > SWIPE_EDGE) return;
  const target = event.target instanceof HTMLElement ? event.target : null;
  if (
    target?.closest(
      "input, textarea, select, [contenteditable='true'], [role='dialog'], img, video, audio, [data-swipe-back-ignore]",
    )
  ) {
    return;
  }
  if (inHorizontalScroller(target)) return;
  swipeStart = {
    x: event.clientX,
    y: event.clientY,
    pointerId: event.pointerId,
    path: route.fullPath,
  };
}

function onSwipePointerMove(event: PointerEvent) {
  if (!swipeStart || event.pointerId !== swipeStart.pointerId) return;
  if (Math.abs(event.clientY - swipeStart.y) > SWIPE_VERTICAL_TOLERANCE) {
    swipeStart = null;
  }
}

function onSwipePointerUp(event: PointerEvent) {
  if (!swipeStart || event.pointerId !== swipeStart.pointerId) return;
  const start = swipeStart;
  swipeStart = null;
  if (!canSwipeBack() || route.fullPath !== start.path) return;
  if (performance.now() - swipeTriggeredAt < SWIPE_COOLDOWN_MS) return;
  const dx = event.clientX - start.x;
  const dy = Math.abs(event.clientY - start.y);
  if (dx <= SWIPE_TRIGGER || dy >= SWIPE_VERTICAL_TOLERANCE) return;
  swipeTriggeredAt = performance.now();
  const state = window.history.state as { back?: string | null } | null;
  if (typeof state?.back === "string") {
    router.back();
  } else {
    void router.push("/messages");
  }
}

function onSwipePointerCancel() {
  swipeStart = null;
}

onMounted(() => {
  void loadRemoteAppearance();
  void loadSourceChats();
  window.addEventListener("keydown", onGlobalKeydown);
  window.addEventListener("vaultpup-auth-expired", onAuthExpired);
  window.addEventListener("pointerdown", onSwipePointerDown, { passive: true });
  window.addEventListener("pointermove", onSwipePointerMove, { passive: true });
  window.addEventListener("pointerup", onSwipePointerUp, { passive: true });
  window.addEventListener("pointercancel", onSwipePointerCancel, { passive: true });
});

onBeforeUnmount(() => {
  window.removeEventListener("keydown", onGlobalKeydown);
  window.removeEventListener("vaultpup-auth-expired", onAuthExpired);
  window.removeEventListener("pointerdown", onSwipePointerDown);
  window.removeEventListener("pointermove", onSwipePointerMove);
  window.removeEventListener("pointerup", onSwipePointerUp);
  window.removeEventListener("pointercancel", onSwipePointerCancel);
  window.clearTimeout(gTimer);
  releaseLayoutScrollLock?.();
  releaseLayoutScrollLock = null;
});

watch(
  () => route.fullPath,
  () => {
    mobileOpen.value = false;
    paletteOpen.value = false;
    swipeStart = null;
  },
);

let releaseLayoutScrollLock: (() => void) | null = null;

watch([mobileOpen, paletteOpen], ([mobile, palette]) => {
  if (mobile || palette) {
    if (!releaseLayoutScrollLock) releaseLayoutScrollLock = lockBodyScroll();
  } else {
    releaseLayoutScrollLock?.();
    releaseLayoutScrollLock = null;
  }
});

watch(mobileOpen, async (open) => {
  if (open) {
    await nextTick();
    mobilePanel.value?.focus();
  } else {
    mobileTrigger.value?.focus();
  }
});

function onAuthExpired() {
  if (route.path === "/login" || route.name === "share") return;
  const redirect = route.fullPath;
  void router.push({ path: "/login", query: redirect && redirect !== "/" ? { redirect } : {} });
}
</script>

<template>
  <div class="app-shell flex h-full flex-col bg-bg md:flex-row">
    <a
      href="#main-content"
      class="sr-only left-2 top-2 z-toast rounded-lg bg-panel px-3 py-2 text-body text-fg shadow-lg focus:not-sr-only focus:fixed"
    >
      {{ t("nav.skipToContent") }}
    </a>

    <aside
      class="app-rail hidden h-full shrink-0 overflow-hidden border-r border-line/60 bg-panel/90 transition-[width] duration-150 motion-reduce:transition-none md:block"
      :class="railCollapsed ? 'app-rail-collapsed md:w-16' : 'app-rail-expanded md:w-60'"
    >
      <AppRail :expanded="!railCollapsed" @toggle="toggleRail" />
    </aside>

    <aside
      v-if="showChatList"
      class="app-chat-list hidden h-full w-[300px] shrink-0 border-r border-line/60 lg:block"
      :aria-label="t('shell.conversations')"
    >
      <ChatListPane />
    </aside>

    <Transition name="drawer">
      <div v-if="mobileOpen" class="fixed inset-0 z-modal md:hidden" role="presentation">
        <button
          type="button"
          class="drawer-backdrop absolute inset-0 bg-black/60 backdrop-blur-[1px]"
          :aria-label="t('nav.closeMenu')"
          @click="mobileOpen = false"
        />
        <aside
          id="mobile-nav"
          ref="mobilePanel"
          tabindex="-1"
          class="drawer-panel safe-top safe-right safe-bottom safe-left relative flex h-full w-72 max-w-[86vw] flex-col border-r border-line bg-panel shadow-2xl outline-none"
          role="dialog"
          aria-modal="true"
          :aria-label="t('nav.menu')"
          @keydown="onDrawerKeydown"
        >
          <div class="flex h-12 shrink-0 items-center gap-2 border-b border-line px-3">
            <div class="min-w-0 flex-1">
              <BrandLockup :size="24" compact />
            </div>
            <IconButton
              icon="close"
              :label="t('nav.closeMenu')"
              @click="mobileOpen = false"
            />
          </div>
          <div class="min-h-0 flex-1">
            <SidebarNav
              :collapsed="false"
              :show-toggle="false"
              :show-brand="false"
              @navigate="mobileOpen = false"
              @open-palette="openPalette"
            />
          </div>
        </aside>
      </div>
    </Transition>

    <main id="main-content" tabindex="-1" class="min-h-0 min-w-0 flex-1 overflow-hidden bg-bg outline-none">
      <RouterView v-slot="{ Component }">
        <Transition name="page" mode="out-in">
          <component :is="Component" />
        </Transition>
      </RouterView>
    </main>

    <CommandPalette v-model:open="paletteOpen" />

    <PwaInstallPrompt />
    <PwaUpdatePrompt />

    <nav
      v-if="!keyboardOpen"
      class="grid shrink-0 grid-cols-4 border-t border-line/60 bg-panel/90 pb-safe backdrop-blur-xl md:hidden"
      :aria-label="t('nav.primary')"
    >
      <router-link
        v-for="tab in primaryTabs"
        :key="tab.key"
        :to="tab.to"
        class="relative flex min-h-[58px] flex-col items-center justify-center gap-0.5 text-micro font-medium transition-colors"
        :class="tabActive(tab) ? 'text-accent' : 'text-muted'"
        :aria-current="tabActive(tab) ? 'page' : undefined"
        active-class=""
        exact-active-class=""
      >
        <span
          class="grid h-6 w-10 place-items-center rounded-full transition-colors"
          :class="tabActive(tab) ? 'bg-accent/10' : ''"
        >
          <AppIcon :name="tab.icon" :size="20" />
        </span>
        <span>{{ tab.label }}</span>
      </router-link>
    </nav>
  </div>
</template>

<style scoped>
.app-shell {
  padding-top: var(--safe-top);
  padding-right: var(--safe-right);
  padding-left: var(--safe-left);
}

@media (min-width: 768px) {
  .app-shell {
    padding-bottom: var(--safe-bottom);
  }
}

.page-enter-active {
  transition:
    opacity 150ms ease-out,
    transform 150ms ease-out;
}

.page-leave-active {
  transition:
    opacity 100ms ease-in,
    transform 100ms ease-in;
}

.page-enter-from,
.page-leave-to {
  opacity: 0;
  transform: translateY(3px);
}

.drawer-enter-active,
.drawer-leave-active {
  transition: opacity 150ms ease;
}

.drawer-enter-from,
.drawer-leave-to {
  opacity: 0;
}

.drawer-enter-active .drawer-panel,
.drawer-leave-active .drawer-panel {
  transition: transform 180ms cubic-bezier(0.32, 0.72, 0, 1);
}

.drawer-enter-from .drawer-panel,
.drawer-leave-to .drawer-panel {
  transform: translateX(-100%);
}

@media (prefers-reduced-motion: reduce) {
  .page-enter-active,
  .page-leave-active,
  .drawer-enter-active,
  .drawer-leave-active,
  .drawer-enter-active .drawer-panel,
  .drawer-leave-active .drawer-panel {
    transition: none;
  }

  .page-enter-from,
  .page-leave-to,
  .drawer-enter-from .drawer-panel,
  .drawer-leave-to .drawer-panel {
    transform: none;
  }
}
</style>
