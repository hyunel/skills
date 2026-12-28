# nas-downloader

面向 NAS 场景的独立下载器管理 Skill，配合 **Hermes** 与 **qBittorrent** 完成磁力/种子提交、任务查询、路径映射、传输监控以及通用下载完成自动唤醒，供 `nas-media-manager`、`nas-ebook-manager` 等上游 Skill 复用。

## 核心能力

- **任务提交与去重**：支持磁力链接、种子 URL 与 `.torrent` 文件提交，按分类规划目录并自动复用已有健康任务。
- **进度与文件查询**：按状态、分类、标签或关键词列出任务，查看单任务进度、文件列表与实时传输速率。
- **路径自动映射**：将下载器视角路径自动映射为本地挂载路径，供上游入库流程直接读取。
- **通用完成唤醒**：维护持久化跟踪队列并通过低开销 Cron Pre-check Runner（`nas-downloads`）检测下载完成，自动携带挂载路径与上下文唤醒对应 Skill 完成入库。

## 环境要求

- **Agent Harness**：Hermes（Linux）。
- **Python**：3.10+，仅依赖标准库。
- **下载器**：qBittorrent（需开启 WebUI API）。

## 环境变量

| 环境变量 | 必填 | 说明 |
|---|---|---|
| `NAS_DOWNLOADER_BASE_URL` | 是 | qBittorrent WebUI API 地址，如 `http://192.168.1.10:8080` |
| `NAS_DOWNLOADER_USERNAME` | 是* | 登录用户名 |
| `NAS_DOWNLOADER_PASSWORD` | 是* | 登录密码 |
| `NAS_DOWNLOADER_API_KEY` | 否 | 可选；若配置则以 `Bearer` Token 认证，跳过用户名/密码登录 |
| `NAS_DOWNLOADER_DOWNLOAD_ROOT` | 是 | 下载器视角下的下载根目录绝对路径（如容器内 `/downloads`） |
| `NAS_DOWNLOAD_MOUNT_ROOT` | 是 | 本地挂载的同一下载根目录绝对路径（如宿主机 `/mnt/downloads`） |

> \* 使用用户名/密码认证时必填。

## 使用示例

- **提交下载**：「帮我把这个磁力链接提交到下载器」
- **查看任务**：「查一下当前正在下载的任务和速度」
- **删除任务**：「删掉这个下载任务，保留本地文件」
