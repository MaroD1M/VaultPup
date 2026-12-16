import type { PublicMessage } from "../../lib/api";
import { mediaPreviewSource } from "./chatFilters";
import { messageDayKey, messageDayLabel } from "./chatGroups";

export type GalleryCategory = "photo" | "video" | "file";
export type GalleryFilter = "all" | GalleryCategory;

export interface ChatGalleryItem {
  key: string;
  messageId: number;
  mediaId: number;
  src: string | null;
  kind: string;
  category: GalleryCategory;
  fileName: string | null;
  mime: string | null;
  date: string | null;
  hasSpoiler: boolean;
}

export interface ChatGalleryGroup {
  key: string;
  label: string;
  items: ChatGalleryItem[];
}

const VIDEO_KINDS = new Set(["video", "animation", "video_note"]);
const PHOTO_KINDS = new Set(["photo", "sticker"]);

export function galleryCategoryForKind(kind: string): GalleryCategory {
  const value = (kind || "").toLowerCase();
  if (VIDEO_KINDS.has(value)) return "video";
  if (PHOTO_KINDS.has(value)) return "photo";
  return "file";
}

export function buildGalleryItems(messages: PublicMessage[]): ChatGalleryItem[] {
  const items: ChatGalleryItem[] = [];
  for (const message of messages) {
    for (const media of message.media ?? []) {
      items.push({
        key: `${message.id}:${media.id}`,
        messageId: message.id,
        mediaId: media.id,
        src: mediaPreviewSource(media),
        kind: media.kind,
        category: galleryCategoryForKind(media.kind),
        fileName: media.file_name ?? null,
        mime: media.mime ?? null,
        date: message.date,
        hasSpoiler: media.has_spoiler,
      });
    }
  }
  return items;
}

export function filterGalleryItems(
  items: ChatGalleryItem[],
  filter: GalleryFilter,
): ChatGalleryItem[] {
  if (filter === "all") return items;
  return items.filter((item) => item.category === filter);
}

export function countGalleryItems(
  items: ChatGalleryItem[],
): Record<GalleryFilter, number> {
  const counts: Record<GalleryFilter, number> = {
    all: items.length,
    photo: 0,
    video: 0,
    file: 0,
  };
  for (const item of items) counts[item.category] += 1;
  return counts;
}

export function groupGalleryItemsByDay(
  items: ChatGalleryItem[],
): ChatGalleryGroup[] {
  const groups = new Map<string, ChatGalleryGroup>();
  for (const item of items) {
    const key = messageDayKey(item.date) || "unknown";
    let group = groups.get(key);
    if (!group) {
      group = { key, label: messageDayLabel(item.date), items: [] };
      groups.set(key, group);
    }
    group.items.push(item);
  }
  return [...groups.values()];
}
