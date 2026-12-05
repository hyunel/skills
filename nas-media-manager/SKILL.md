---
name: nas-media-manager
description: 用于 NAS 媒体资源搜索、下载任务提交与跟踪、媒体库入库、元数据刮削、字幕整理以及媒体订阅
version: 1.6.1
author: Hyun
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [nas, media, download, metadata, subscription, rss, subtitles]
    related_skills: []
    config:
      - key: nas_media.link.method
        description: Media linking method
        default: "hardlink"
        prompt: "Media linking method: hardlink or symlink"
      - key: nas_media.metadata.language
        description: Metadata language
        default: "zh-CN"
        prompt: Metadata language
required_environment_variables:
  - name: NAS_DOWNLOADER_BASE_URL
    prompt: Downloader API base URL
    required_for: Downloader API access
  - name: NAS_DOWNLOADER_USERNAME
    prompt: Downloader username
    required_for: Downloader username/password authentication
  - name: NAS_DOWNLOADER_PASSWORD
    prompt: Downloader password
    required_for: Downloader username/password authentication
  - name: NAS_METADATA_API_KEY
    prompt: Metadata API key or bearer token
    required_for: Metadata lookup, NFO generation and artwork download
  - name: NAS_DOWNLOADER_DOWNLOAD_ROOT
    prompt: Download root as seen by the downloader
    required_for: Download save paths and completed download path mapping
  - name: NAS_DOWNLOAD_MOUNT_ROOT
    prompt: The same download root as mounted for the agent
    required_for: Reading completed downloads before ingest
  - name: NAS_MEDIA_LIBRARY_ROOT
    prompt: Media library root
    required_for: Media library ingest destination
---
# NAS 媒体管理

## 核心原则
每次执行前读取 Hermes 注入的 `nas_media.*` 配置，如果传入则使用传入的值，**不要使用默认值**。

下载与入库目录由脚本自行解析，只需按 SOP 传入媒体类别；媒体文件路径一律使用脚本返回的挂载路径。

处理新的媒体目标时，必须先按 `tmdb.md` 确认唯一项目并取得 `tmdb_id` 与 `kind`，再按 `media-categories.md` 确定媒体类别和目录。不得根据资源网站、文件名、季集编号或目标目录反推类别。查询已有下载任务不需要执行媒体识别。

本 Skill 创建的所有周期 Cron 必须先安装并绑定 `scripts/cron_precheck.py` 生成的 pre-check runner。状态检查、RSS 新条目检测以及 TMDB 已播出缺失集判断由 runner 完成；RSS 新条目交给 Agent 核对后处理。

面向用户只报告当前结果或当前需要的操作。不要复述本 Skill 已规定的前提、限制和禁止事项，也不要额外提醒“没有 X 就不能 Y”“避免 X”；只有条件在本次执行中实际触发并阻塞流程时，才说明具体事实并提出必要请求。

出现异常、歧义、冲突或无法验证的状态时，必须立即停止并询问用户。通用触发条件：
- 所需配置或凭据缺失
- 需要登录、验证码、多因素认证或人工交互
- 用户给出的媒体信息无法唯一确定目标
- 任意脚本返回失败或无法识别的状态
- 需要删除、重命名、降级或替代已有内容

## 任务路由

按用户意图选择入口 SOP，路径前缀均为 `${HERMES_SKILL_DIR}/references/`：

| 用户意图 | 入口 SOP |
|---|---|
| 下载媒体、查询下载任务 | `download-sop.md` |
| 寻找影视资源 | `search-sop.md` |
| 刮削入库 | `scrape-sop.md` |
| 订阅、追更、自动下载新一集 | `subscription-sop.md` |
| 字幕搜索、为媒体添加字幕 | `subtitle-sop.md` |

执行前读完入口 SOP，并按依赖顺序读取当前阶段需要的支撑参考：

- TMDB 项目与 `kind`：`tmdb.md`
- 基于已确认项目确定媒体类别、目录结构与命名：`media-categories.md`

## 脚本职责

- `scripts/downloader.py`：管理下载任务、获取传输信息；
- `scripts/subscription.py`：管理 RSS 与搜索订阅及其进度；
- `scripts/scrape.py`：查询 TMDB，并完成链接、刮削和入库；
- `scripts/cron_precheck.py`：安装下载、订阅 Cron 使用的 pre-check runner。
