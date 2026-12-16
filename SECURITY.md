# Security Policy

## Reporting

请通过 GitHub Security Advisory（仓库 **Security → Advisories → Report a vulnerability**）私下报告，
不要先开公开 Issue。请包含复现步骤、影响范围与版本/提交。

## Scope

重点包括：

- 认证/会话/CSRF 绕过、越权访问归档/媒体/分享
- Bot Token、api_hash、代理凭据、`encryption.key` 泄露
- 路径穿越、任意文件读取/写入、SSRF
- 依赖漏洞与镜像供应链问题

## Handling secrets

- 不要把 `.env`、`/data`、`encryption.key`、数据库、媒体、代理配置提交到 Git。
- 泄露 Bot Token 后请在 @BotFather 轮换；`api_hash` 在 my.telegram.org 重新生成。
- 生产环境请使用 HTTPS 反向代理，并确保 `X-Forwarded-Proto` 正确（CSRF Secure Cookie）。

## Supported versions

当前仅维护最新发布标签对应版本。
