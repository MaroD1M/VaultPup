<script lang="ts">
import { defineComponent, h, ref, type PropType, type VNodeChild } from "vue";
import { useI18n } from "../lib/i18n";

interface Entity {
  type: string;
  offset: number;
  length: number;
  url?: string;
  language?: string;
  custom_emoji_id?: string;
  user_id?: number;
}

interface PreparedEntity {
  type: string;
  start: number;
  end: number;
  url?: string;
  language?: string;
  custom_emoji_id?: string;
  user_id?: number;
}

interface TreeNode {
  entity?: PreparedEntity;
  start: number;
  end: number;
  children: TreeNode[];
}

type Translate = (key: string, params?: Record<string, string | number>) => string;

const WRAPPED_TYPES = new Set([
  "bold",
  "italic",
  "underline",
  "strikethrough",
  "spoiler",
  "code",
  "pre",
  "blockquote",
  "expandable_blockquote",
  "text_link",
  "text_mention",
  "mention",
  "hashtag",
  "cashtag",
  "url",
  "email",
  "phone_number",
  "bot_command",
  "custom_emoji",
]);

const LINK_TYPES = new Set(["text_link", "text_mention", "mention", "hashtag", "url", "email", "phone_number"]);

const INTERACTIVE_TYPES = new Set(["spoiler", "expandable_blockquote"]);

const SpoilerText = defineComponent({
  name: "RichTextSpoiler",
  setup(_, { slots }) {
    const { t } = useI18n();
    const revealed = ref(false);

    function toggle() {
      revealed.value = !revealed.value;
    }

    function onKeydown(event: KeyboardEvent) {
      if (event.key === "Enter" || event.key === " " || event.key === "Spacebar") {
        event.preventDefault();
        toggle();
      }
    }

    return () =>
      h(
        "span",
        {
          class:
            "rt-spoiler inline cursor-pointer rounded px-0.5 align-baseline outline-none focus-visible:ring-2 focus-visible:ring-accent",
          role: "button",
          tabindex: 0,
          "aria-label": revealed.value ? t("chat.spoilerHide") : t("chat.spoilerReveal"),
          "aria-pressed": revealed.value ? "true" : "false",
          onClick: toggle,
          onKeydown,
        },
        h(
          "span",
          {
            class: [
              "rt-spoiler-content rounded transition-[filter] duration-150 motion-reduce:transition-none",
              revealed.value ? "bg-panel2/60" : "pointer-events-none select-none blur-[6px]",
            ],
            "aria-hidden": revealed.value ? undefined : "true",
          },
          slots.default?.(),
        ),
      );
  },
});

const CustomEmoji = defineComponent({
  name: "RichTextCustomEmoji",
  props: {
    emojiId: { type: String, required: true },
    char: { type: String, default: "" },
  },
  setup(props) {
    const failed = ref(false);
    return () => {
      if (failed.value || !props.emojiId) {
        return h("span", { class: "inline align-baseline" }, props.char);
      }
      return h("img", {
        src: `/api/custom-emoji/${encodeURIComponent(props.emojiId)}`,
        alt: props.char,
        title: props.char,
        class: "inline-block h-[1.25em] w-[1.25em] align-[-0.2em] object-contain",
        loading: "lazy",
        onError: () => {
          failed.value = true;
        },
      });
    };
  },
});

function normalizeEntities(text: string, entities: Entity[] | null | undefined): PreparedEntity[] {
  const length = text.length;
  const out: PreparedEntity[] = [];
  for (const entity of entities ?? []) {
    if (!entity || typeof entity.type !== "string") continue;
    if (!WRAPPED_TYPES.has(entity.type)) continue;
    const rawStart = Number(entity.offset);
    const rawLength = Number(entity.length);
    if (!Number.isFinite(rawStart) || !Number.isFinite(rawLength) || rawLength <= 0) continue;
    const start = Math.min(Math.max(0, rawStart), length);
    const end = Math.min(Math.max(start, rawStart + rawLength), length);
    if (end <= start) continue;
    out.push({
      type: entity.type,
      start,
      end,
      url: entity.url,
      language: entity.language,
      custom_emoji_id: entity.custom_emoji_id,
      user_id: entity.user_id,
    });
  }
  out.sort((a, b) => a.start - b.start || b.end - a.end);
  return out;
}

function contains(parent: TreeNode, entity: PreparedEntity): boolean {
  return parent.start <= entity.start && parent.end >= entity.end;
}

function buildTree(text: string, entities: PreparedEntity[]): TreeNode | null {
  const root: TreeNode = { start: 0, end: text.length, children: [] };
  const stack: TreeNode[] = [root];
  for (const entity of entities) {
    while (stack.length > 1 && !contains(stack[stack.length - 1], entity)) stack.pop();
    const parent = stack[stack.length - 1];
    if (!contains(parent, entity)) return null;
    const previous = parent.children[parent.children.length - 1];
    if (previous && previous.end > entity.start) return null;
    const node: TreeNode = { entity, start: entity.start, end: entity.end, children: [] };
    parent.children.push(node);
    stack.push(node);
  }
  return root;
}

function hasInteractiveDescendant(node: TreeNode): boolean {
  return node.children.some((child) => {
    if (child.entity && INTERACTIVE_TYPES.has(child.entity.type)) return true;
    return hasInteractiveDescendant(child);
  });
}

function externalHref(raw: string | undefined): string | null {
  const value = (raw ?? "").trim();
  if (!value) return null;
  if (/^https?:\/\//i.test(value)) return value;
  if (/^(www\.)?[a-z0-9-]+(\.[a-z0-9-]+)+([/?#].*)?$/i.test(value)) return `https://${value}`;
  return null;
}

function mentionHref(raw: string): string | null {
  const name = raw.replace(/^@/, "");
  return /^[A-Za-z0-9_]{3,64}$/.test(name) ? `https://t.me/${name}` : null;
}

function hashtagHref(raw: string): string | null {
  const tag = raw.replace(/^#/, "").trim();
  if (!tag) return null;
  return `https://t.me/s/hashtag?q=${encodeURIComponent(`#${tag}`)}`;
}

function emailHref(raw: string): string | null {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(raw) ? `mailto:${raw}` : null;
}

function phoneHref(raw: string): string | null {
  if (!/^[+\d][\d\s().-]{2,}$/.test(raw)) return null;
  const digits = raw.replace(/[^\d+]/g, "");
  return digits ? `tel:${digits}` : null;
}

function renderLink(
  href: string | null,
  inner: VNodeChild[],
  insideInteractive: boolean,
): VNodeChild {
  if (href && !insideInteractive) {
    return h(
      "a",
      {
        href,
        target: "_blank",
        rel: "noopener noreferrer",
        class:
          "text-accent underline decoration-accent/40 underline-offset-2 break-all hover:brightness-110",
      },
      inner,
    );
  }
  return h("span", { class: "text-accent" }, inner);
}

function wrapEntity(
  node: TreeNode,
  inner: VNodeChild[],
  raw: string,
  t: Translate,
  insideInteractive: boolean,
): VNodeChild {
  const entity = node.entity;
  if (!entity) return inner;
  switch (entity.type) {
    case "bold":
      return h("strong", null, inner);
    case "italic":
      return h("em", null, inner);
    case "underline":
      return h("span", { class: "underline decoration-fg2/60 underline-offset-2" }, inner);
    case "strikethrough":
      return h("s", null, inner);
    case "spoiler":
      if (insideInteractive) return h("span", null, inner);
      return h(SpoilerText, null, { default: () => inner });
    case "code":
      return h("code", { class: "rounded bg-panel2 px-1 py-0.5 font-mono text-[0.85em]" }, inner);
    case "pre":
      return h(
        "pre",
        {
          class:
            "my-1 overflow-x-auto whitespace-pre-wrap break-words rounded-lg bg-panel2 p-2 font-mono text-meta",
          "aria-label": entity.language || undefined,
        },
        inner,
      );
    case "blockquote":
      return h(
        "blockquote",
        {
          class:
            "my-1 whitespace-pre-wrap break-words border-l-2 border-accent/60 pl-2 text-fg2",
        },
        inner,
      );
    case "expandable_blockquote":
      if (insideInteractive) {
        return h(
          "blockquote",
          {
            class:
              "my-1 whitespace-pre-wrap break-words border-l-2 border-accent/60 pl-2 text-fg2",
          },
          inner,
        );
      }
      return h("details", { class: "my-1 border-l-2 border-accent/60 pl-2 text-fg2" }, [
        h("summary", { class: "cursor-pointer text-meta text-accent" }, t("chat.expandQuote")),
        h("div", { class: "whitespace-pre-wrap break-words" }, inner),
      ]);
    case "text_link": {
      const blocked = insideInteractive || hasInteractiveDescendant(node);
      return renderLink(externalHref(entity.url), inner, blocked);
    }
    case "text_mention": {
      const blocked = insideInteractive || hasInteractiveDescendant(node);
      const id = entity.user_id;
      const href =
        typeof id === "number" && Number.isFinite(id) && id > 0
          ? `tg://user?id=${Math.trunc(id)}`
          : null;
      return renderLink(href, inner, blocked);
    }
    case "mention": {
      const blocked = insideInteractive || hasInteractiveDescendant(node);
      return renderLink(mentionHref(raw), inner, blocked);
    }
    case "hashtag": {
      const blocked = insideInteractive || hasInteractiveDescendant(node);
      return renderLink(hashtagHref(raw), inner, blocked);
    }
    case "url": {
      const blocked = insideInteractive || hasInteractiveDescendant(node);
      return renderLink(externalHref(raw), inner, blocked);
    }
    case "email": {
      const blocked = insideInteractive || hasInteractiveDescendant(node);
      return renderLink(emailHref(raw), inner, blocked);
    }
    case "phone_number": {
      const blocked = insideInteractive || hasInteractiveDescendant(node);
      return renderLink(phoneHref(raw), inner, blocked);
    }
    case "cashtag":
    case "bot_command":
      return h("span", { class: "text-accent" }, inner);
    case "custom_emoji": {
      const emojiId = (entity.custom_emoji_id ?? "").trim();
      if (!emojiId) return inner;
      return h(CustomEmoji, { emojiId, char: raw });
    }
    default:
      return inner;
  }
}

function renderChildren(
  node: TreeNode,
  text: string,
  t: Translate,
  insideInteractive: boolean,
): VNodeChild[] {
  const out: VNodeChild[] = [];
  let cursor = node.start;
  for (const child of node.children) {
    if (child.start > cursor) out.push(text.slice(cursor, child.start));
    out.push(renderNode(child, text, t, insideInteractive));
    if (child.end > cursor) cursor = child.end;
  }
  if (cursor < node.end) out.push(text.slice(cursor, node.end));
  return out;
}

function renderNode(
  node: TreeNode,
  text: string,
  t: Translate,
  insideInteractive: boolean,
): VNodeChild {
  const entity = node.entity;
  let childBlocked = insideInteractive;
  if (entity && !childBlocked) {
    if (entity.type === "spoiler") childBlocked = true;
    else if (LINK_TYPES.has(entity.type)) childBlocked = !hasInteractiveDescendant(node);
  }
  const inner = renderChildren(node, text, t, childBlocked);
  return wrapEntity(node, inner, text.slice(node.start, node.end), t, insideInteractive);
}

function renderSegmented(text: string, entities: PreparedEntity[], t: Translate): VNodeChild[] {
  const boundaries = new Set<number>([0, text.length]);
  for (const entity of entities) {
    boundaries.add(entity.start);
    boundaries.add(entity.end);
  }
  const points = [...boundaries].sort((a, b) => a - b);
  const out: VNodeChild[] = [];
  for (let i = 0; i < points.length - 1; i += 1) {
    const start = points[i];
    const end = points[i + 1];
    if (end <= start) continue;
    const active = entities.filter((entity) => entity.start <= start && entity.end >= end);
    if (active.length === 0) {
      out.push(text.slice(start, end));
      continue;
    }
    const ordered = [...active].sort((a, b) => {
      const byLength = a.end - a.start - (b.end - b.start);
      if (byLength !== 0) return byLength;
      const aInteractive = INTERACTIVE_TYPES.has(a.type) ? 1 : 0;
      const bInteractive = INTERACTIVE_TYPES.has(b.type) ? 1 : 0;
      return aInteractive - bInteractive;
    });
    let node: TreeNode | undefined;
    for (const entity of ordered) {
      node = {
        entity,
        start,
        end,
        children: node ? [node] : [],
      };
    }
    if (node) out.push(renderNode(node, text, t, false));
  }
  return out;
}

export default defineComponent({
  name: "RichText",
  props: {
    text: { type: String, default: "" },
    entities: { type: Array as PropType<Entity[] | null | undefined>, default: () => [] },
  },
  setup(props) {
    const { t } = useI18n();
    return () => {
      const text = props.text ?? "";
      const entities = normalizeEntities(text, props.entities);
      const tree = buildTree(text, entities);
      const children = tree ? renderChildren(tree, text, t, false) : renderSegmented(text, entities, t);
      return h("div", { class: "rt-root" }, children);
    };
  },
});
</script>
