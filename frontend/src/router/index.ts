import { createRouter, createWebHistory } from "vue-router";
import AppLayout from "../components/AppLayout.vue";
import { api } from "../lib/api";
import { setTimezone } from "../lib/datetime";
import { setLocale } from "../lib/i18n";
import { setMaskAllMedia } from "../lib/media-preference";
import { safeInternalPath } from "../lib/redirect";

let localeSynced = false;

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/setup", component: () => import("../views/SetupView.vue"), meta: { public: true } },
    { path: "/login", component: () => import("../views/LoginView.vue"), meta: { public: true } },
    {
      path: "/s/:token",
      name: "share",
      component: () => import("../views/ShareView.vue"),
      meta: { public: true },
    },
    {
      path: "/c/:token",
      name: "collect",
      component: () => import("../views/CollectView.vue"),
      meta: { public: true },
    },
    {
      path: "/",
      component: AppLayout,
      children: [
        {
          path: "",
          name: "overview",
          component: () => import("../views/OverviewView.vue"),
        },
        {
          path: "messages",
          name: "messages",
          component: () => import("../views/ChatView.vue"),
        },
        { path: "chat/:id", name: "chat", component: () => import("../views/ChatView.vue") },
        {
          path: "message/:id",
          name: "message-detail",
          component: () => import("../views/MessageDetailView.vue"),
        },
        {
          path: "m/:id",
          name: "message-deep-link",
          component: () => import("../views/MessageDetailView.vue"),
        },
        { path: "search", component: () => import("../views/SearchView.vue") },
        { path: "library", component: () => import("../views/LibraryView.vue") },
        { path: "local", component: () => import("../views/LocalChatView.vue") },
        { path: "trash", component: () => import("../views/TrashView.vue") },
        { path: "settings", component: () => import("../views/SettingsView.vue") },
        { path: "access", component: () => import("../views/AccessView.vue") },
        { path: "security", redirect: { path: "/access", query: { tab: "security" } } },
        { path: "jobs", component: () => import("../views/JobsView.vue") },
      ],
    },
  ],
});

router.beforeEach(async (to) => {
  if (to.name === "share" || to.name === "collect") return true;
  let me;
  try {
    me = await api.me();
    setTimezone(me.timezone);
    setMaskAllMedia(me.mask_all_media);
    if (!localeSynced && (me.language === "zh" || me.language === "en")) {
      localeSynced = true;
      setLocale(me.language);
    }
  } catch {
    return true;
  }
  if (!me.onboarded) return to.path === "/setup" ? true : "/setup";
  if (to.path === "/setup") return "/";
  if (!me.username && !to.meta.public) {
    return { path: "/login", query: { redirect: to.fullPath } };
  }
  if (me.username && to.path === "/login") {
    return safeInternalPath(to.query.redirect);
  }
  return true;
});

export default router;
