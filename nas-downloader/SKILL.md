---
name: nas-downloader
description: 提交磁力/种子下载任务、查询下载进度与文件、监控传输速率、删除任务，以及登记下载完成自动唤醒队列。涉及下载器操作或 BT/磁力下载时使用。
version: 1.0.0
author: Hyun
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [nas, download, torrent, magnet]
    related_skills: []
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
  - name: NAS_DOWNLOADER_DOWNLOAD_ROOT
    prompt: Download root as seen by the downloader
    required_for: Download save paths and completed download path mapping
  - name: NAS_DOWNLOAD_MOUNT_ROOT
    prompt: Download root mounted locally
    required_for: Mapping completed download paths to accessible files
---
# NAS 下载器管理

通过 `scripts/downloader.py` 提交磁力/种子下载、查询任务状态与文件、维护异步完成队列并监控传输速率；通过 `scripts/cron_precheck.py` 安装全局完成检查 Cron，在下载完成后唤醒对应上游 Skill（如 `nas-media-manager`、`nas-ebook-manager`）执行后续入库。

## 核心原则

- 面向用户只报告当前结果或当前需要的操作。
- 读取下载完成的文件时，一律使用脚本返回的映射路径（`mounted_content_path` 或 `files[].mounted_path`）；该字段为空或路径缺失时立即停止并询问用户。
- 删除任务或源文件前取得用户明确要求。
- 凭据缺失、脚本返回失败或任务异常时立即停止并询问用户。

## 命令

### 提交任务

支持磁力链接、种子 URL 或本地 `.torrent` 文件：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/downloader.py" submit \
  --source '<url-magnet-or-torrent-file>' \
  --category '<category>' \
  --tag '<tag>'
```

- `--category` 可选；传入时保存到下载根目录下的同名子目录并设置下载器分类。
- `--tag` 可选，默认 `nas-downloader`；上游 Skill 调用时传入自身标识。
- 相同 infohash 的健康任务会自动复用并返回唯一 `task_id`。

### 登记异步完成跟踪

需要下载完成后自动唤醒上游 Skill 处理时，立即登记并确保全局 `nas-downloads` Cron 已创建：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/downloader.py" track \
  --task-id '<task_id>' \
  --skill '<consumer-skill>' \
  --context '<json-object>'
```

复杂上下文改传 `--context-file '<context.json>'`；重新 `track` 可重新触发未完成处理。取消跟踪使用 `untrack --task-id '<task_id>'`。

### 列出任务

```bash
python3 "${HERMES_SKILL_DIR}/scripts/downloader.py" list \
  --filter active \
  --limit 100 \
  --offset 0
```

支持按 `--category`、`--tag`、`--name '<关键词>'` 筛选；翻页使用返回的 `next_offset`。

### 查询任务状态与文件

```bash
python3 "${HERMES_SKILL_DIR}/scripts/downloader.py" status \
  --task-id '<task_id>'
```

支持重复传入多个 `--task-id`；追加 `--no-wait` 跳过新任务入队等待。查看任务文件列表：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/downloader.py" files \
  --task-id '<task_id>'
```

### 添加标签与查询传输信息

```bash
python3 "${HERMES_SKILL_DIR}/scripts/downloader.py" tag \
  --task-id '<task_id>' \
  --tag '<tag>'
```

```bash
python3 "${HERMES_SKILL_DIR}/scripts/downloader.py" transfer
```

### 删除任务

取得用户明确要求后执行，同时移除下载队列中的跟踪记录：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/downloader.py" delete \
  --task-id '<task_id>'
```

追加 `--files` 同时删除已下载源文件；返回值会带出原队列关联的 `skill` 与 `context`，供上游 Skill 同步清理状态。

## 下载完成检查 Cron

创建 Cron 前先安装 runner：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/cron_precheck.py" install
```

检查是否存在 `nas-downloads` Cron，不存在时创建，配置不一致时更新：

```text
cronjob(
    action="create",
    name="nas-downloads",
    schedule="every 5m",
    script="nas-downloads.py",
    skills=["nas-downloader"],
    prompt="处理 Script Output.completed_downloads：按每条记录的 skill 字段调用 skill_view(<skill>)（及所需 references/）加载对应上游 Skill，使用 mounted_content_path 与 context 完成后续入库与状态确认；入库失败只报告。同时报告 Script Output.errors。",
)
```

## 展示格式

向用户列出多个下载任务时，按下方表格展示，缺失项写 `-`：

```markdown
| 名称 | 状态 | 进度 | 大小 | 分类 | 速度 | ID |
| --- | --- | --- | --- | --- | --- | --- |
| <name> | <state> | <progress%> | <size> | <category> | <download_speed> | `<task_id>` |
```
