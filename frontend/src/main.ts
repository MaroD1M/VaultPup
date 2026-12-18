import { createApp } from "vue";
import { createPinia } from "pinia";
import { QueryClient, VueQueryPlugin } from "@tanstack/vue-query";
import App from "./App.vue";
import router from "./router";
import "@fontsource-variable/inter/index.css";
import "@fontsource-variable/noto-sans-sc/index.css";
import "./lib/i18n";
import { initTheme } from "./lib/theme";
import { installFocusGuard } from "./lib/focus";
import { installEdgeHistoryGuard } from "./lib/history-guard";
import { installViewportMetrics } from "./lib/viewport";
import "./style.css";

installEdgeHistoryGuard();
installFocusGuard();
installViewportMetrics();
initTheme();

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 30_000, retry: 1 },
  },
});

createApp(App)
  .use(createPinia())
  .use(router)
  .use(VueQueryPlugin, { queryClient })
  .mount("#app");
