import { ref } from "vue";
import { api } from "./api";

export interface LocalUploadLimits {
  maxFiles: number;
  maxFileMb: number;
  maxTotalMb: number;
}

const limits = ref<LocalUploadLimits>({ maxFiles: 10, maxFileMb: 200, maxTotalMb: 1024 });
let loaded = false;
let inflight: Promise<void> | null = null;

export function useLocalUploadLimits() {
  if (!loaded && !inflight) {
    inflight = api
      .getSettings()
      .then((settings: any) => {
        limits.value = {
          maxFiles: Number(settings?.local_upload_max_files ?? 10),
          maxFileMb: Number(settings?.local_upload_max_file_mb ?? 200),
          maxTotalMb: Number(settings?.local_upload_max_total_mb ?? 1024),
        };
        loaded = true;
      })
      .catch(() => {
        loaded = true;
      })
      .finally(() => {
        inflight = null;
      });
  }
  return limits;
}
