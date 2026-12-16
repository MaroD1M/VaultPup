import { reactive } from "vue";
import type { LocalReply } from "./api";

export const localRepliesCache = reactive<Record<number, LocalReply[]>>({});
export const localRepliesLoaded = reactive(new Set<number>());
