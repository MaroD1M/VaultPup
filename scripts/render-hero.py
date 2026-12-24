#!/usr/bin/env python3
"""Render the README hero still and looping banner from one deterministic layout.

Requires the Inter font from ``frontend/node_modules`` (``npm ci``) plus a local
Python environment with Playwright Chromium and Pillow. Example:
``.venv/bin/python scripts/render-hero.py``. Every rendered frame is checked for
text/logo overlap before the still and GIF are written.
"""

from __future__ import annotations

import argparse
import base64
import json
import math
import os
from pathlib import Path

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "docs" / "screenshots"
FONT = (
    REPO_ROOT
    / "frontend"
    / "node_modules"
    / "@fontsource-variable"
    / "inter"
    / "files"
    / "inter-latin-wght-normal.woff2"
)
LOGO = REPO_ROOT / "frontend" / "public" / "brand-mark.svg"
STILL_SIZE = (1600, 800)
GIF_SIZE = (1600, 800)
DEFAULT_FRAMES = 32
DEFAULT_FRAME_MS = 150
DEFAULT_COLORS = 256
DEFAULT_DITHER = "none"
DITHER_MODES = {
    "none": Image.Dither.NONE,
    "floyd": Image.Dither.FLOYDSTEINBERG,
}
MIN_LOGO_GAP = 48
MIN_ROW_GAP = 12


def data_uri(path: Path, mime: str) -> str:
    payload = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{payload}"


def build_html() -> str:
    font = data_uri(FONT, "font/woff2")
    logo = data_uri(LOGO, "image/svg+xml")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
@font-face {{
  font-family: Inter;
  src: url("{font}") format("woff2");
  font-weight: 100 900;
  font-style: normal;
}}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; width: 1600px; height: 800px; overflow: hidden; background: #0b0d13; }}
body {{ font-family: Inter, sans-serif; color: #f6f5f2; -webkit-font-smoothing: antialiased; }}
.banner {{
  position: relative;
  width: 1600px;
  height: 800px;
  overflow: hidden;
  isolation: isolate;
  background:
    radial-gradient(520px 390px at 20% 51%, rgba(229, 138, 58, 0.10), transparent 72%),
    radial-gradient(560px 430px at 94% 92%, rgba(74, 98, 196, 0.12), transparent 72%),
    linear-gradient(128deg, #090b11 0%, #0d1018 48%, #111522 100%);
}}
.grid {{
  position: absolute;
  inset: 0;
  opacity: 0.28;
  background-image:
    linear-gradient(to right, rgba(255,255,255,0.035) 1px, transparent 1px),
    linear-gradient(to bottom, rgba(255,255,255,0.028) 1px, transparent 1px);
  background-size: 80px 80px;
  mask-image: linear-gradient(90deg, transparent 0%, #000 16%, #000 82%, transparent 100%);
}}
.ambient {{
  position: absolute;
  pointer-events: none;
  border-radius: 999px;
}}
.ambient-warm {{
  left: 110px;
  top: 190px;
  width: 360px;
  height: 360px;
  background: radial-gradient(circle, rgba(229, 138, 58, 0.18), transparent 68%);
  filter: blur(26px);
}}
.ambient-cool {{
  right: -250px;
  bottom: -270px;
  width: 680px;
  height: 600px;
  background: radial-gradient(circle, rgba(86, 113, 224, 0.20), transparent 68%);
  filter: blur(34px);
  transform-origin: center;
}}
.content {{
  position: relative;
  z-index: 2;
  display: grid;
  grid-template-columns: 430px minmax(0, 1fr);
  align-items: center;
  gap: 62px;
  height: 100%;
  padding: 78px 96px;
}}
.brand {{
  position: relative;
  display: grid;
  place-items: center;
  height: 100%;
}}
.halo {{
  position: absolute;
  width: 440px;
  height: 440px;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(229, 138, 58, 0.28), rgba(229, 138, 58, 0.08) 48%, transparent 72%);
  filter: blur(18px);
  transform-origin: center;
}}
.logo-wrap {{
  position: relative;
  width: 260px;
  height: 260px;
  display: grid;
  place-items: center;
  will-change: transform;
}}
.logo-wrap img {{ display: block; width: 260px; height: 260px; filter: drop-shadow(0 18px 36px rgba(0,0,0,0.30)); }}
.copy {{
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  min-width: 0;
  padding-top: 6px;
}}
.eyebrow {{
  display: flex;
  align-items: center;
  gap: 18px;
  margin: 0 0 24px;
  color: #a9afc3;
  font-size: 20px;
  font-weight: 650;
  letter-spacing: 0.22em;
  line-height: 1;
}}
.eyebrow::before {{ content: ""; width: 46px; height: 2px; background: #7d92d2; opacity: 0.9; }}
.eyebrow span + span::before {{ content: "·"; margin: 0 10px; color: #7f8598; }}
.title {{
  margin: 0;
  font-size: 142px;
  line-height: 0.94;
  font-weight: 820;
  letter-spacing: -0.052em;
  color: #f7f6f2;
}}
.title span {{ color: #f0a35e; }}
.tagline {{ margin: 22px 0 0; font-size: 38px; line-height: 1.15; font-weight: 480; color: #f2f1ee; letter-spacing: -0.025em; }}
.lead {{ margin: 8px 0 0; font-size: 34px; line-height: 1.25; font-weight: 430; color: #e7e5e0; letter-spacing: -0.02em; }}
.lead strong {{ color: #f0a35e; font-weight: 640; }}
.pills {{ display: flex; flex-direction: column; align-items: flex-start; gap: 14px; margin-top: 38px; }}
.pill-main, .pill-tag {{
  display: inline-flex;
  align-items: center;
  border: 1px solid rgba(255,255,255,0.15);
  background: rgba(20, 23, 31, 0.56);
  color: #d4d7df;
  white-space: nowrap;
}}
.pill-main {{ gap: 12px; height: 46px; padding: 0 20px; border-radius: 999px; font-size: 20px; font-weight: 520; }}
.pill-main::before {{ content: ""; width: 8px; height: 8px; border-radius: 50%; background: #f0a35e; box-shadow: 0 0 0 4px rgba(240,163,94,0.12); }}
.tag-row {{ display: flex; align-items: center; gap: 10px; }}
.pill-tag {{ height: 38px; padding: 0 16px; border-radius: 999px; font-size: 17px; font-weight: 500; }}
</style>
</head>
<body>
<div class="banner" id="banner">
  <div class="grid"></div>
  <div class="ambient ambient-warm"></div>
  <div class="ambient ambient-cool" id="cool"></div>
  <div class="content">
    <div class="brand">
      <div class="halo" id="halo"></div>
      <div class="logo-wrap" id="logo"><img src="{logo}" alt=""></div>
    </div>
    <div class="copy" id="copy">
      <p class="eyebrow" data-block id="eyebrow"><span>SELF-HOSTED</span><span>PRIVATE</span><span>LOCAL-FIRST</span></p>
      <h1 class="title" data-block id="title">Vault<span>Pup</span></h1>
      <p class="tagline" data-block id="tagline">Your Telegram archive.</p>
      <p class="lead" data-block id="lead"><strong>Forward it to your bot.</strong> Keep it on your disk.</p>
      <div class="pills">
        <div class="pill-main" data-block id="pill-main">Single-user · One container · MIT</div>
        <div class="tag-row">
          <span class="pill-tag" data-block>FTS5 Search</span>
          <span class="pill-tag" data-block>Media Archive</span>
          <span class="pill-tag" data-block>PWA</span>
        </div>
      </div>
    </div>
  </div>
</div>
<script>
window.setHeroPhase = (phase) => {{
  const sine = Math.sin(phase);
  const cosine = Math.cos(phase);
  const halo = document.getElementById('halo');
  const logo = document.getElementById('logo');
  const cool = document.getElementById('cool');
  halo.style.opacity = (0.76 + 0.24 * (0.5 + 0.5 * sine)).toFixed(3);
  halo.style.transform = `scale(${{(1 + 0.025 * sine).toFixed(4)}})`;
  logo.style.transform = `translate3d(0, ${{(6 * sine).toFixed(2)}}px, 0)`;
  cool.style.transform = `translate3d(${{(22 * cosine).toFixed(2)}}px, ${{(14 * sine).toFixed(2)}}px, 0)`;
}};
window.measureHero = () => {{
  const selectors = ['#logo', '#eyebrow', '#title', '#tagline', '#lead', '#pill-main', '.pill-tag'];
  const rect = (el) => {{
    const r = el.getBoundingClientRect();
    return {{ left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height }};
  }};
  const blocks = selectors.flatMap((selector) => Array.from(document.querySelectorAll(selector)).map((el) => ({{ selector, ...rect(el) }})));
  const logo = rect(document.getElementById('logo'));
  const copy = rect(document.getElementById('copy'));
  const main = rect(document.getElementById('pill-main'));
  const tag = rect(document.querySelector('.pill-tag'));
  return {{ blocks, logo, copy, main, tag }};
}};
</script>
</body>
</html>"""


def overlaps(a: dict, b: dict) -> bool:
    return (
        min(a["right"], b["right"]) - max(a["left"], b["left"]) > 0.5
        and min(a["bottom"], b["bottom"]) - max(a["top"], b["top"]) > 0.5
    )


def validate_layout(metrics: dict) -> None:
    blocks = metrics["blocks"]
    for i, a in enumerate(blocks):
        for b in blocks[i + 1 :]:
            if overlaps(a, b):
                raise AssertionError(f"overlap: {a['selector']} intersects {b['selector']}")
    logo = metrics["logo"]
    copy = metrics["copy"]
    if logo["right"] + MIN_LOGO_GAP > copy["left"]:
        raise AssertionError(f"logo/copy gap below {MIN_LOGO_GAP}px")
    if metrics["tag"]["top"] - metrics["main"]["bottom"] < MIN_ROW_GAP:
        raise AssertionError(f"pill row gap below {MIN_ROW_GAP}px")
    for block in blocks:
        if block["left"] < 56 or block["right"] > STILL_SIZE[0] - 56:
            raise AssertionError(f"block outside horizontal safe area: {block['selector']}")
        if block["top"] < 40 or block["bottom"] > STILL_SIZE[1] - 40:
            raise AssertionError(f"block outside vertical safe area: {block['selector']}")


def build_palette(images: list[Image.Image], colors: int) -> Image.Image:
    width, height = images[0].size
    sample = images[:: max(1, len(images) // 6)]
    cols = 3
    rows = math.ceil(len(sample) / cols)
    sheet = Image.new("RGB", (width * cols, height * rows), (11, 13, 19))
    for index, frame in enumerate(sample):
        sheet.paste(frame, ((index % cols) * width, (index // cols) * height))
    return sheet.quantize(colors=colors, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)


def render(
    out_dir: Path,
    *,
    frame_count: int = DEFAULT_FRAMES,
    frame_ms: int = DEFAULT_FRAME_MS,
    colors: int = DEFAULT_COLORS,
    gif_width: int = GIF_SIZE[0],
    dither: str = DEFAULT_DITHER,
    executable_path: str | None = None,
) -> dict:
    from playwright.sync_api import sync_playwright

    out_dir.mkdir(parents=True, exist_ok=True)
    html = build_html()
    frames: list[Image.Image] = []
    metrics: dict | None = None
    with sync_playwright() as playwright:
        launch_kwargs: dict = {
            "headless": True,
            "args": [
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--font-render-hinting=none",
            ],
        }
        if executable_path:
            launch_kwargs["executable_path"] = executable_path
        browser = playwright.chromium.launch(**launch_kwargs)
        page = browser.new_page(
            viewport={"width": STILL_SIZE[0], "height": STILL_SIZE[1]}, device_scale_factor=1
        )
        page.set_content(html, wait_until="load")
        page.evaluate("() => document.fonts.ready")
        page.wait_for_timeout(250)
        for index in range(frame_count):
            phase = 2 * math.pi * index / frame_count
            page.evaluate("(phase) => window.setHeroPhase(phase)", phase)
            if index == 0:
                metrics = page.evaluate("() => window.measureHero()")
            validate_layout(page.evaluate("() => window.measureHero()"))
            shot = page.screenshot(type="png")
            import io

            image = Image.open(io.BytesIO(shot)).convert("RGB")
            frames.append(image)
            if index == 0:
                image.save(out_dir / "hero.png", "PNG", optimize=True)
        browser.close()
    gif_size = (gif_width, gif_width // 2)
    if gif_size == STILL_SIZE:
        small = frames
    else:
        small = [frame.resize(gif_size, Image.Resampling.LANCZOS) for frame in frames]
    palette = build_palette(small, colors)
    quantize_dither = DITHER_MODES[dither]
    quantized = [
        frame.quantize(palette=palette, dither=quantize_dither) for frame in small
    ]
    gif_path = out_dir / "hero-loop.gif"
    quantized[0].save(
        gif_path,
        save_all=True,
        append_images=quantized[1:],
        duration=frame_ms,
        loop=0,
        optimize=True,
        disposal=1,
    )
    return {
        "still": str(out_dir / "hero.png"),
        "gif": str(gif_path),
        "gif_bytes": gif_path.stat().st_size,
        "gif_frames": len(quantized),
        "gif_duration_ms": frame_ms * len(quantized),
        "gif_colors": colors,
        "gif_dither": dither,
        "layout": metrics,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    parser.add_argument("--frames", type=int, default=DEFAULT_FRAMES)
    parser.add_argument("--frame-ms", type=int, default=DEFAULT_FRAME_MS)
    parser.add_argument("--colors", type=int, default=DEFAULT_COLORS)
    parser.add_argument("--gif-width", type=int, default=GIF_SIZE[0])
    parser.add_argument(
        "--dither", choices=sorted(DITHER_MODES), default=DEFAULT_DITHER
    )
    parser.add_argument(
        "--chromium",
        default=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", ""),
        help="Optional Chromium/Chrome executable path",
    )
    args = parser.parse_args()
    result = render(
        args.out,
        frame_count=args.frames,
        frame_ms=args.frame_ms,
        colors=args.colors,
        gif_width=args.gif_width,
        dither=args.dither,
        executable_path=args.chromium or None,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
