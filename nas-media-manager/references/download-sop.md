# 下载与任务跟踪 SOP

用于下载任务提交、任务查询、完成检查和下载后入库。查询已有任务不需要确认 TMDB 项目或媒体类别；以下完整步骤用于提交新的媒体下载。

## 步骤

1. 没有已确认资源时执行 `search-sop.md`，并直接复用它返回的 TMDB 项目、媒体类别和资源；用户已明确资源时，再按 `tmdb.md` 和 `media-categories.md` 补齐前两项。
2. 检查媒体库和已有下载任务是否已经包含目标内容；交互任务存在时停止并询问用户是否替换，RSS 待处理条目按 `subscription-sop.md` 执行 `skip`，资源搜索订阅已入库的剧集执行 `ack`，不得重复下载。
3. 使用 `<media_category>` 提交任务，记录唯一 `task_id`。
4. 将任务及其 TMDB、季集和订阅上下文写入持久化下载队列。
5. 检查是否存在全局下载状态检查 Cron，不存在则创建。
6. 下载完成后只使用脚本返回的挂载路径确认源文件，再按 `scrape-sop.md` 入库并确认队列项。

## 提交任务

URL 或磁力链接：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/downloader.py" \
  submit-url \
  --source '<url-or-magnet>' \
  --category '<media_category>'
```

本地种子文件：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/downloader.py" \
  submit-file \
  --file '<torrent-file>' \
  --category '<media_category>'
```

从 RSS 或资源搜索订阅提交时，在对应命令末尾追加：

```bash
  --subscription-id '<item.subscription_id>' \
  --item-id '<item.item_id>'
```

普通下载不传这两个参数。

必须从结果中取得唯一 `task_id`。无法确认唯一任务 ID 时立即停止。

提交成功后，为了实现自动入库，必须立即登记下载。普通电影或剧集任务写入完整媒体上下文：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/downloader.py" \
  track \
  --task-id '<task_id>' \
  --title '<title>' \
  --kind '<tv|movie>' \
  --tmdb-id '<tmdb_id>' \
  --season '<season>' \
  --episode '<episode>' \
  --category '<media_category>' \
  --language '<language>'
```

电影省略 `--season` 和 `--episode`；整季或多集任务可以省略 `--episode`。订阅任务改为引用订阅条目：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/downloader.py" \
  track \
  --task-id '<task_id>' \
  --subscription-id '<subscription-id>' \
  --item-id '<item-id>'
```

同一 TMDB 剧集的多季资源使用 `track --manifest '<manifest.json>'`，省略 `--season` 和 `--episode`；RSS、搜索订阅任务也可追加该参数。提交后先用 `files` 取得挂载路径，由 Agent 核对全部待入库视频并确认季集映射，manifest 格式见 `scrape-sop.md`。登记时不要求视频已下载完成，但所有 `source` 必须属于该下载任务。

队列保存 manifest 内容及其 `seasons`，完成项会携带同一映射；Agent 将其写入 manifest 文件后批量入库。显式重新 `track` 可重新触发未确认入库的任务处理。

## 删除下载任务

需要用户明确要求后执行。删除下载器任务并同时移除下载队列中的跟踪记录：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/downloader.py" delete \
  --task-id '<task_id>'
```

- 追加 `--files` 同时删除已下载的源文件；媒体库已链接的副本不受影响。
- 队列项关联订阅条目时，删除会解除关联并把未完成的条目重置为待处理，之后由订阅检查 Cron 重新处理；已入库的条目状态不受影响。

## 任务查询

### 列出任务

```bash
python3 "${HERMES_SKILL_DIR}/scripts/downloader.py" \
  list \
  --filter active \
  --sort added_on \
  --reverse \
  --limit 100 \
  --offset 0
```

默认每次最多读取 100 个任务；需要下一页时使用返回的 `next_offset`。

RSS 条目的 `download_tag` 可通过 `--tag` 查询对应任务。

按任务名称查找时，在同一条 `list` 命令追加 `--name '<keyword>'`；默认只请求当前一页。确需全库搜索时再追加 `--scan-all`，脚本会沿用状态、分类和标签过滤并逐页扫描。

### 查询任务状态

只查询当前流程记录的任务 ID：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/downloader.py" \
  status --task-id '<task_id>'
```

状态查询也支持在同一条命令中重复传入多个 `--task-id`；任务列表直接包含进度字段。

### 查询任务文件

需要确认任务包含哪些文件时才调用：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/downloader.py" \
  files --task-id '<task_id>'
```

### 查询传输信息

```bash
python3 "${HERMES_SKILL_DIR}/scripts/downloader.py" \
  transfer
```

## 路径映射

下载器返回的 `save_path` 与 `content_path` 只代表下载器视角，不得用于刮削。传给 `scrape-sop.md` 的 `--source` 或 manifest `source` 只能取脚本已经映射好的挂载路径：任务查询的 `mounted_content_path`、文件查询的 `mounted_path`、下载状态检查 Cron 完成项的 `mounted_content_path` 或 `manifest[].source`。该字段为空或对应路径不存在时，停止并询问用户。

## 下载状态检查 Cron

创建 Cron 前安装 runner：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/cron_precheck.py" install
```

列出 Cron；`nas-media-downloads` 不存在时按下方配置创建，存在但配置不一致时按 job ID 更新：

```text
cronjob(
    action="create",
    name="nas-media-downloads",
    schedule="every 5m",
    script="nas-media-downloads.py",
    skill="nas-media-manager",
    prompt="只处理 Script Output.completed_downloads：按 nas-media-manager 下载与刮削 SOP 入库；有 manifest 时使用其逐文件季集映射批量入库，否则使用 mounted_content_path。存在 subscription_id 和 item_id 时，全部入库成功后执行 subscription.py ack。入库失败只报告。报告 Script Output.errors；不得使用下载器原始路径刮削。",
)
```

完成项包含 `subscription_id` 和 `item_id` 时，入库成功后执行：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/subscription.py" ack \
  --id '<subscription-id>' \
  --item-id '<item-id>'
```

## 禁止操作

除非用户另行明确要求，不得删除任务、删除源文件、移动下载器负载、修改下载器全局设置、修改分享率、限速或强制重新校验。删除任务只使用上方“删除下载任务”的命令。
