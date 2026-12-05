# nas-media-manager
面向 NAS 影音库场景的自动化管理 Skill，用于配合 **Hermes** 完成媒体资源搜索、下载提交与跟踪、TMDB 元数据刮削入库、字幕整理以及剧集/番剧追更订阅。

## 核心能力

- **资源搜索**：按媒体信息检索可用影视/动漫资源，并结合 TMDB 核对目标作品。
- **下载管理**：对接 qBittorrent WebUI API，支持提交磁力/种子下载、按类别规划目录、追踪下载状态与映射容器/宿主机挂载路径。
- **刮削与入库**：基于 TMDB API 获取元数据，自动以硬链接（`hardlink`）或软链接（`symlink`）入库，并生成适配主流媒体服务器（Jellyfin / Emby / Plex / Kodi）的 `.nfo` 文件与海报/背景图。
- **追更与订阅**：支持 **RSS 订阅** 与 **TMDB 播出进度搜索订阅** 两种模式，自动检测更新与缺失剧集。
- **字幕整理**：搜索并匹配媒体字幕，按媒体库规范归档命名。
- **低开销定时巡检**：通过 `cron_precheck.py` 安装 Hermes Cron Pre-check Runner，先由本地脚本检查下载完成、RSS 新条目或已播出缺失集，仅在确有待办事项时唤醒 Agent。

## 兼容性与环境要求

- **Agent Harness**：仅兼容 **Hermes**（依赖 `HERMES_SKILL_DIR`、`HERMES_HOME`、Hermes 配置注入 `nas_media.*` 及 Cron pre-check runner 机制）。
- **操作系统**：Linux。
- **Python**：3.10 及以上版本，脚本仅使用 Python 标准库，无需安装第三方依赖。
- **外部服务**：
  - **下载器**：qBittorrent（需开启 WebUI API）。
  - **元数据**：TMDB API（支持 v3 API Key 或 Bearer Read Access Token）。

## 安装与配置

### 1. 安装 Skill

将 `nas-media-manager` 目录放置到 Hermes 的 Skills 目录中（默认 `~/.hermes/skills/nas-media-manager`）。

### 2. 配置环境变量

在 Hermes 环境中配置以下环境变量：

| 环境变量 | 必填 | 说明 |
|---|---|---|
| `NAS_DOWNLOADER_BASE_URL` | 是 | 下载器 WebUI API 地址，例如 `http://192.168.1.10:8080` |
| `NAS_DOWNLOADER_USERNAME` | 是* | 下载器登录用户名 |
| `NAS_DOWNLOADER_PASSWORD` | 是* | 下载器登录密码 |
| `NAS_DOWNLOADER_API_KEY` | 否 | 可选；若配置则以 `Bearer` Token 认证，跳过用户名/密码登录 |
| `NAS_METADATA_API_KEY` | 是 | TMDB v3 API Key（32 位十六进制）或 Read Access Token |
| `NAS_DOWNLOADER_DOWNLOAD_ROOT` | 是 | 下载器视角下的下载根目录绝对路径（如容器内 `/downloads`） |
| `NAS_DOWNLOAD_MOUNT_ROOT` | 是 | Agent 视角下同一目录的挂载绝对路径（如宿主机 `/mnt/downloads`） |
| `NAS_MEDIA_LIBRARY_ROOT` | 是 | 媒体库根目录绝对路径（如 `/mnt/media`） |

> \* 使用用户名/密码认证时必填。若使用硬链接（`hardlink`），请确保 `NAS_DOWNLOAD_MOUNT_ROOT` 与 `NAS_MEDIA_LIBRARY_ROOT` 位于同一文件系统。

### 3. 配置 Hermes Skill 参数

在 Hermes 中为本 Skill 设置以下配置项：

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `nas_media.link.method` | `hardlink` | 入库链接方式：`hardlink` 或 `symlink` |
| `nas_media.metadata.language` | `zh-CN` | TMDB 元数据与命名使用的语言 |

## 媒体库分类与目录规范

Skill 会先通过 TMDB 确认唯一作品及 `kind`（`movie` / `tv`）和类型（是否包含 Animation），再自动映射到以下四个预设类别目录（区分大小写）：

| 类别目录 | 对应类型 |
|---|---|
| `Movies` | 非动漫电影 |
| `TVShows` | 非动漫剧集 |
| `Anime` | 动漫番剧 |
| `AnimeMovie` | 动漫电影 / 剧场版 |

入库结构示例：

```text
<NAS_MEDIA_LIBRARY_ROOT>/
├── Movies/
│   └── <TMDB title> (<year>)/
│       ├── poster.jpg
│       ├── fanart.jpg
│       ├── <TMDB title> (<year>).mkv
│       └── <TMDB title> (<year>).nfo
└── TVShows/ (或 Anime/)
    └── <TMDB name> (<year>)/
        ├── tvshow.nfo
        ├── poster.jpg
        ├── fanart.jpg
        ├── season01-poster.jpg
        └── Season 1/
            ├── season.nfo
            ├── <TMDB name> - S01E01.mkv
            └── <TMDB name> - S01E01.nfo
```

## 使用示例

配置完成后，直接在 Hermes 中使用自然语言对话即可：

- **搜索并下载**：「帮我找一下《沙丘2》的 4K 资源并提交下载」
- **查看进度**：「查一下当前 NAS 上的下载任务状态」
- **刮削入库**：「把刚下载完的《葬送的芙莉莲》第一季刮削入库」
- **追更订阅**：「用这个 RSS 订阅本季新番，有更新自动下载并入库」
- **字幕整理**：「给媒体库里的《奥本海默》找一份中文字幕并放到对应目录」
