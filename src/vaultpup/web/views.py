"""视图模型组装与模板渲染。当前提供最小占位页。"""

from __future__ import annotations

_PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>VaultPup</title>
<style>
  :root { color-scheme: light dark; }
  body { font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
         margin: 0; display: grid; place-items: center; min-height: 100vh;
         background: #0e1621; color: #e6e6e6; }
  .card { max-width: 640px; padding: 32px; border-radius: 16px;
          background: #17212b; box-shadow: 0 8px 40px rgba(0,0,0,.4); }
  h1 { margin: 0 0 8px; font-size: 22px; }
  p { color: #8a9aa8; line-height: 1.7; margin: 8px 0; }
  code { background: #0e1621; padding: 2px 6px; border-radius: 6px; }
  .badge { display:inline-block; background:#2aabee; color:#fff; padding:2px 8px;
           border-radius:999px; font-size:12px; }
</style></head>
<body><div class="card">
  <span class="badge">scaffold</span>
  <h1>VaultPup</h1>
  <p>项目骨架已就绪。聊天式 UI 将在里程碑 M1 实现。</p>
  <p>健康检查：<code>/healthz</code> · 文档：<code>docs/</code> · 手册：<code>manual/</code></p>
  <p>数据目录：<code>/data</code>（数据库、媒体、会话、日志、备份）。</p>
</div></body></html>"""


def index_html() -> str:
    return _PAGE
