# 设计文档索引

本目录是 VaultPup 的**详细设计文档（Design Docs）**。按「需求 → 架构 → 技术栈 → 模块 → 数据库 →
媒体 → UI → 安全合规 → 路线图 → 参考项目」组织。实现任何功能前应先阅读对应章节。

| 编号 | 文档 | 内容 |
|---|---|---|
| 01 | [需求规格](01-requirements.md) | 功能/非功能需求、需求编号、验收标准、范围边界 |
| 02 | [总体架构](02-architecture.md) | 系统上下文、组件图、数据流、单镜像进程模型 |
| 03 | [技术栈与选型](03-tech-stack.md) | 框架、库、版本、取舍理由、License 影响 |
| 04 | [模块设计](04-modules.md) | 包结构、各模块职责、接口契约、时序 |
| 05 | [数据库设计](05-database-design.md) | ER 模型、表结构、索引、迁移、SQLite（WAL） |
| 06 | [媒体与贴纸管线](06-media-and-stickers.md) | 下载、去重、转码、TGS/WebM/WebP、缩略图 |
| 07 | [聊天式 UI 设计](07-ui-design.md) | 信息架构、消息模型到视图映射、搜索、交互 |
| 08 | [安全与合规](08-security-legal.md) | 会话保护、权限、Telegram ToS、风险 |
| 09 | [路线图](09-roadmap.md) | MVP → 完整 → 进阶，里程碑与验收 |
| 10 | [参考项目](10-references.md) | 上游项目能力对照、借鉴点、License |
| 11 | [设置中心与访问控制](11-settings-and-access.md) | 首启向导、全部配置入库、白名单/待审批、持久化 |
| 12 | [Bot 能力边界与支持矩阵](12-bot-capability-matrix.md) | 纯 Bot 可实现的更新/消息/实体/线程/限流；忽略与非目标 |
| 13 | [开发与维护指南](13-development-and-maintenance.md) | 仓库布局、本地开发/测试/E2E、路由/仓储/迁移/前端扩展、常见坑与审查清单 |
| 14 | [产品路线与版本记录](14-development-roadmap.md) | 当前基线、版本记录、下一步优先级与边界 |
| 15 | [安全、账户与发布自检](15-product-and-security-plan.md) | 身份权限、待审批/安全观察、账户头像、外观同步、发布自检 |
| — | [发布与镜像构建](PUBLISHING.md) | GitHub Actions/GHCR、Synology 导入、回滚与发布检查 |
| — | [界面预览](screenshots/chat.png) | 桌面/移动端截图（README 中集中展示） |

## 状态标记（统一约定）

文档中的功能状态统一使用以下标记，避免把「计划」读成「现状」：

- **已实现**：代码与测试均存在。
- **计划**：设计目标，尚未实现。
- **非目标**：Bot 不可行或明确不做。

对未实现的功能，禁止使用「支持 / 具备 / 一键」等完成态措辞；必须显式写「计划」或「非目标」。

> **当前验证范围**：452 项后端测试、ruff/mypy、前端构建、视觉回归 28+8、E2E smoke 通过。
> Docker/GHCR 由 tag 后 GitHub Actions 验证；真实 Telegram Bot/Local Bot API 与群晖实机仍需另行验收。

## 阅读顺序建议

- **产品/决策**：01 → 09 → 10
- **开发/维护入门**：13 → 14 → 02 → 03 → 04 → 05
- **后端开发**：02 → 03 → 04 → 05
- **媒体/前端**：06 → 07 → 12（能力边界）
- **Bot 能做什么**：12 → 01 → 04
- **运维/安全**：02 → 08 → `../manual/operations.md`

## 已定稿决策（ADR）

- 前端：**Vue 3 + TS + Vite SPA**（Tailwind；WebSocket 已实现）。已接入 `vue-virtual-scroller`、
  TanStack Query、Reka UI、Fontsource 自托管字体、PWA；Pinia 用于跨页选择状态。
- 数据库：**仅 SQLite（WAL）**；SQLite FTS5 trigram 全文索引已实现（不可用时回退 LIKE）。
- 队列：**DB 持久化 jobs 表**（无 Redis，跨重启可靠）。
- 配置：**入库 + 应用设置界面**，首启向导；环境变量一次性导入已实现（不完整时回退向导）。
- 详见 [03 技术栈](03-tech-stack.md) 与 [11 设置与访问](11-settings-and-access.md)。

## 约定

- 需求编号 `Rxx`（功能）、`NFRxx`（非功能），在代码/PR/测试中引用。
- 所有时间戳统一 **UTC、带时区**存储，展示时按设置中的时区转换（数据库 `settings.timezone` 优先，`VAULTPUP_TZ`/`TZ` 仅兜底）。
- 数据库访问只通过 SQLAlchemy ORM；原生 SQL 仅限全文检索适配层（`db/search.py` FTS DDL/查询）。
- 实机验证清单见 [`verification-runbook.md`](verification-runbook.md)。
