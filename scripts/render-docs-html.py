#!/usr/bin/env python3
"""把 README 与 manual 文档渲染为可离线阅读的静态 HTML。"""

from __future__ import annotations

import html
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_ROOT = ROOT / "frontend" / "public" / "docs"
DOCS = [
    ROOT / "README.md",
    ROOT / "README.en.md",
    ROOT / "CHANGELOG.md",
    ROOT / "SECURITY.md",
    ROOT / "THIRD_PARTY_NOTICES.md",
    *sorted((ROOT / "manual").glob("*.md")),
]

STYLE = """
:root { color-scheme: light dark; }
* { box-sizing: border-box; }
body { margin: 0; background: #0c0e12; color: #e6e9ef; font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif; line-height: 1.7; }
main { width: min(100% - 2rem, 60rem); margin: 0 auto; padding: 2.25rem 0 4rem; }
nav { margin-bottom: 1.25rem; font-size: 0.875rem; }
a { color: #7aa7ff; text-decoration: underline; text-underline-offset: 2px; }
h1 { font-size: 1.6rem; margin: 0 0 1rem; }
h2 { font-size: 1.25rem; margin: 2rem 0 0.75rem; border-bottom: 1px solid #2a303c; padding-bottom: 0.35rem; }
h3 { font-size: 1.05rem; margin: 1.5rem 0 0.5rem; }
p, li, td, th { font-size: 0.9375rem; }
code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 0.85em; background: #141821; border: 1px solid #2a303c; border-radius: 0.3rem; padding: 0.1rem 0.3rem; }
pre { overflow-x: auto; padding: 1rem; border: 1px solid #2a303c; border-radius: 0.75rem; background: #141821; }
pre code { background: none; border: 0; padding: 0; }
blockquote { margin: 1rem 0; padding: 0.25rem 1rem; border-left: 3px solid #4b5563; color: #b6bfce; }
.table-wrap { overflow-x: auto; margin: 1rem 0; border: 1px solid #2a303c; border-radius: 0.75rem; }
table { width: 100%; border-collapse: collapse; }
th, td { padding: 0.55rem 0.7rem; text-align: left; vertical-align: top; border-bottom: 1px solid #2a303c; }
th { background: #141821; color: #9aa3b2; }
tr:last-child td { border-bottom: 0; }
hr { border: 0; border-top: 1px solid #2a303c; margin: 1.5rem 0; }
.doc-image { color: #9aa3b2; font-style: italic; }
@media (prefers-color-scheme: light) {
  body { background: #f6f7f9; color: #1b1f27; }
  a { color: #1d4ed8; }
  h2 { border-bottom-color: #d8dde6; }
  code, pre, th { background: #ffffff; }
  code, pre, .table-wrap, th, td, hr { border-color: #d8dde6; }
  th { color: #5b6472; }
  blockquote { color: #4b5563; }
}
"""

LINK_MAP = {
    "LICENSE": "/legal/LICENSE.html",
    "THIRD_PARTY_NOTICES.md": "/legal/THIRD_PARTY_NOTICES.html",
    "CHANGELOG.md": "CHANGELOG.html",
    "SECURITY.md": "SECURITY.html",
    "README.en.md": "README.en.html",
    "README.md": "README.html",
}


def slugify(value: str) -> str:
    text = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", value.strip().lower()).strip("-")
    return text or "section"


def map_href(href: str) -> str:
    if href.startswith(("http://", "https://", "mailto:", "#")):
        return href
    clean = href.split("#", 1)[0]
    anchor = href[len(clean):]
    if clean in LINK_MAP:
        return LINK_MAP[clean] + anchor
    if clean.endswith(".md"):
        return clean[:-3] + ".html" + anchor
    return href


def inline(text: str) -> str:
    pattern = re.compile(
        r"!\[([^\]]*)\]\(([^)]+)\)|\[([^\]]+)\]\(([^)]+)\)|`([^`]+)`|\*\*([^*]+)\*\*"
    )
    out: list[str] = []
    pos = 0
    for match in pattern.finditer(text):
        out.append(html.escape(text[pos:match.start()]))
        if match.group(1) is not None:
            alt = html.escape(match.group(1))
            out.append(f'<span class="doc-image">[图片：{alt}]</span>')
        elif match.group(3) is not None:
            label = html.escape(match.group(3))
            href = html.escape(map_href(match.group(4)), quote=True)
            out.append(f'<a href="{href}">{label}</a>')
        elif match.group(5) is not None:
            out.append(f"<code>{html.escape(match.group(5))}</code>")
        else:
            out.append(f"<strong>{html.escape(match.group(6))}</strong>")
        pos = match.end()
    out.append(html.escape(text[pos:]))
    return "".join(out)


def split_table_row(line: str) -> list[str]:
    raw = line.strip().strip("|")
    return [cell.strip() for cell in raw.split("|")]


def render_markdown(markdown: str) -> str:
    lines = markdown.splitlines()
    out: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if stripped.startswith("```"):
            language = stripped[3:].strip()
            index += 1
            code_lines: list[str] = []
            while index < len(lines) and not lines[index].strip().startswith("```"):
                code_lines.append(lines[index])
                index += 1
            index += 1
            cls = f' class="language-{html.escape(language)}"' if language else ""
            out.append(f"<pre><code{cls}>{html.escape(chr(10).join(code_lines))}</code></pre>")
            continue
        if stripped.startswith("|") and index + 1 < len(lines):
            separator = lines[index + 1].strip()
            if re.match(r"^\|?[\s:|-]+\|?$", separator) and "-" in separator:
                headers = split_table_row(line)
                index += 2
                rows: list[list[str]] = []
                while index < len(lines) and lines[index].strip().startswith("|"):
                    rows.append(split_table_row(lines[index]))
                    index += 1
                out.append('<div class="table-wrap"><table><thead><tr>')
                out.extend(f"<th>{inline(cell)}</th>" for cell in headers)
                out.append("</tr></thead><tbody>")
                for row in rows:
                    out.append("<tr>")
                    out.extend(f"<td>{inline(cell)}</td>" for cell in row)
                    out.append("</tr>")
                out.append("</tbody></table></div>")
                continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            level = len(heading.group(1))
            title = heading.group(2).strip()
            out.append(
                f'<h{level} id="{slugify(title)}">{inline(title)}</h{level}>'
            )
            index += 1
            continue
        if stripped in ("---", "***"):
            out.append("<hr />")
            index += 1
            continue
        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while index < len(lines) and lines[index].strip().startswith(">"):
                quote_lines.append(lines[index].strip()[1:].strip())
                index += 1
            out.append(f"<blockquote><p>{inline(' '.join(quote_lines))}</p></blockquote>")
            continue
        list_match = re.match(r"^\s*([-*]|\d+\.)\s+(.*)$", line)
        if list_match:
            ordered = list_match.group(1)[0].isdigit()
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>")
            while index < len(lines):
                item = re.match(r"^\s*([-*]|\d+\.)\s+(.*)$", lines[index])
                if not item:
                    break
                out.append(f"<li>{inline(item.group(2))}</li>")
                index += 1
            out.append(f"</{tag}>")
            continue
        if not stripped:
            index += 1
            continue
        paragraph = [stripped]
        index += 1
        while index < len(lines):
            nxt = lines[index].strip()
            if (
                not nxt
                or nxt.startswith(("#", "```", ">", "|", "- ", "* "))
                or re.match(r"^\d+\.\s", nxt)
                or nxt in ("---", "***")
            ):
                break
            paragraph.append(nxt)
            index += 1
        out.append(f"<p>{inline(' '.join(paragraph))}</p>")
    return "\n".join(out)


def render_file(path: Path) -> None:
    relative = path.relative_to(ROOT)
    if path.parent == ROOT:
        target = OUT_ROOT / (path.stem + ".html")
    else:
        target = OUT_ROOT / relative.with_suffix(".html")
    target.parent.mkdir(parents=True, exist_ok=True)
    body = render_markdown(path.read_text(encoding="utf-8"))
    title = html.escape(path.stem)
    target.write_text(
        f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <meta name="color-scheme" content="light dark" />
    <title>{title} · VaultPup</title>
    <style>{STYLE}</style>
  </head>
  <body>
    <main>
      <nav><a href="/settings">← 返回设置</a> · <a href="/docs/README.html">文档首页</a></nav>
      {body}
    </main>
  </body>
</html>
""",
        encoding="utf-8",
    )
    print(target.relative_to(ROOT))


def main() -> None:
    for path in DOCS:
        render_file(path)


if __name__ == "__main__":
    main()
