import { defineStore } from "pinia";

export const useSelectionStore = defineStore("selection", {
  state: () => ({
    active: false,
    ids: [] as number[],
    scopeKey: "",
    scopeLabel: "",
    currentScopeKey: "",
    currentScopeLabel: "",
  }),
  getters: {
    count: (state) => state.ids.length,
    isStale: (state) =>
      state.ids.length > 0 &&
      state.currentScopeKey !== "" &&
      state.scopeKey !== state.currentScopeKey,
    activeScopeLabel: (state) => state.scopeLabel || state.currentScopeLabel,
  },
  actions: {
    useScope(key: string, label: string) {
      this.currentScopeKey = key;
      this.currentScopeLabel = label;
      if (this.scopeKey === key) {
        this.scopeLabel = label;
      }
    },
    ensureScope() {
      if (this.scopeKey !== this.currentScopeKey) {
        this.ids = [];
        this.scopeKey = this.currentScopeKey;
      }
      this.scopeLabel = this.currentScopeLabel;
    },
    start() {
      this.active = true;
      this.ids = [];
      this.scopeKey = this.currentScopeKey;
      this.scopeLabel = this.currentScopeLabel;
    },
    stop() {
      this.active = false;
      this.ids = [];
      this.scopeKey = "";
      this.scopeLabel = "";
    },
    toggle(id: number) {
      this.ensureScope();
      this.ids = this.ids.includes(id)
        ? this.ids.filter((value) => value !== id)
        : [...this.ids, id];
    },
    set(ids: number[]) {
      this.scopeKey = this.currentScopeKey;
      this.scopeLabel = this.currentScopeLabel;
      this.ids = [...new Set(ids)];
    },
    clear() {
      this.scopeKey = this.currentScopeKey;
      this.scopeLabel = this.currentScopeLabel;
      this.ids = [];
    },
  },
});
