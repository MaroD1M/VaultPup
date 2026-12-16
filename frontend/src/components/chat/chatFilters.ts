import type { PublicMessage } from "../../lib/api";

export type ChatFilter = "all" | "media" | "files" | "links";

export interface ChatMediaPreview {
  key: string;
  messageId: number;
  src: string | null;
  kind: string;
  hasSpoiler: boolean;
}

const MEDIA_CONTENT_TYPES = new Set([
  "photo",
  "video",
  "animation",
  "audio",
  "voice",
  "video_note",
  "sticker",
]);

const LINK_PATTERN = /(?:https?:\/\/|www\.|t\.me\/|telegram\.me\/)\S+/i;

export function messageHasMedia(message: PublicMessage): boolean {
  return (
    (message.media?.length ?? 0) > 0 ||
    MEDIA_CONTENT_TYPES.has(message.content_type)
  );
}

export function messageIsFile(message: PublicMessage): boolean {
  if (message.content_type === "document") return true;
  return (message.media ?? []).some((media) => media.kind === "document");
}

export function messageHasLink(message: PublicMessage): boolean {
  if (
    LINK_PATTERN.test(message.text || "") ||
    LINK_PATTERN.test(message.caption || "")
  ) {
    return true;
  }
  const entities = [
    ...(message.entities ?? []),
    ...(message.caption_entities ?? []),
  ];
  return entities.some(
    (entity) => entity.type === "url" || entity.type === "text_link",
  );
}

export function messageMatchesFilter(
  message: PublicMessage,
  filter: ChatFilter,
): boolean {
  switch (filter) {
    case "media":
      return messageHasMedia(message);
    case "files":
      return messageIsFile(message);
    case "links":
      return messageHasLink(message);
    default:
      return true;
  }
}

export function countByFilter(
  messages: PublicMessage[],
): Record<ChatFilter, number> {
  const counts: Record<ChatFilter, number> = {
    all: messages.length,
    media: 0,
    files: 0,
    links: 0,
  };
  for (const message of messages) {
    if (messageHasMedia(message)) counts.media += 1;
    if (messageIsFile(message)) counts.files += 1;
    if (messageHasLink(message)) counts.links += 1;
  }
  return counts;
}

export function mediaPreviewSource(
  media: PublicMessage["media"][number],
): string | null {
  if (media.has_thumb && media.thumb_url) return media.thumb_url;
  if (
    media.status === "ready" &&
    (media.kind === "photo" || media.kind === "sticker")
  ) {
    return media.url || null;
  }
  return null;
}
