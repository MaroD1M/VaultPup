export interface DownloadNameInput {
  id: number | string;
  fileName?: string | null;
  mime?: string | null;
  kind?: string | null;
  stickerFormat?: string | null;
}

const MIME_EXTENSIONS: Record<string, string> = {
  "image/jpeg": ".jpg",
  "image/jpg": ".jpg",
  "image/png": ".png",
  "image/webp": ".webp",
  "image/gif": ".gif",
  "image/avif": ".avif",
  "image/bmp": ".bmp",
  "video/mp4": ".mp4",
  "video/webm": ".webm",
  "video/quicktime": ".mov",
  "audio/mpeg": ".mp3",
  "audio/mp3": ".mp3",
  "audio/ogg": ".ogg",
  "audio/wav": ".wav",
  "audio/x-wav": ".wav",
  "audio/mp4": ".m4a",
  "application/pdf": ".pdf",
  "application/zip": ".zip",
  "application/json": ".json",
  "text/plain": ".txt",
};

const KIND_EXTENSIONS: Record<string, string> = {
  photo: ".jpg",
  image: ".jpg",
  video: ".mp4",
  animation: ".mp4",
  video_note: ".mp4",
  voice: ".ogg",
  audio: ".mp3",
  document: "",
};

function extensionFor(input: DownloadNameInput): string {
  const mime = String(input.mime || "").trim().toLowerCase();
  if (mime && MIME_EXTENSIONS[mime]) return MIME_EXTENSIONS[mime];
  if (mime.startsWith("image/")) return ".jpg";
  if (mime.startsWith("video/")) return ".mp4";
  if (mime.startsWith("audio/")) return ".mp3";
  if (input.kind === "sticker") {
    const format = String(input.stickerFormat || "").toLowerCase();
    if (format === "tgs") return ".tgs";
    if (format === "webm") return ".webm";
    return ".webp";
  }
  return KIND_EXTENSIONS[String(input.kind || "")] ?? "";
}

export function mediaDownloadName(input: DownloadNameInput): string {
  const fileName = String(input.fileName || "").trim();
  if (fileName) return fileName;
  return `vaultpup-${input.id}${extensionFor(input)}`;
}
