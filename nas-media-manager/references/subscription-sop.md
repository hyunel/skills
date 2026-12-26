# 媒体订阅 SOP

用户要求“订阅”“追更”或自动下载新集时使用本 SOP。

订阅分为两种：

- RSS 订阅：支持 `tv` 和 `movie`，脚本发现新条目后交给 Agent 核对，确认需要的资源才提交下载，完成后按 TMDB 项目刮削入库；
- 资源搜索订阅：支持 `tv` 的指定单季或多季，按订阅记录的缺失集调用 `search-sop.md` 寻找资源，找到后交给 `download-sop.md` 下载。

## 步骤

1. 按 `tmdb.md` 确定项目。
2. 检查当前已播出的剧集、当前媒体库已存在的剧集（媒体库结构阅读 `media-categories.md`）；存在未下载的剧集时，询问用户是否一并下载。
3. 按已确认项目的 `kind` 和 `media-categories.md` 确定媒体类别。
4. 如果用户未指明 RSS 地址，则根据 `references/search-sop.md` 尝试进行一次资源搜索，再根据搜索结果询问用户订阅偏好哪个（如字幕组、编码格式等），对于有 RSS 链接的站点，优先使用 RSS 订阅。
5. 根据已确认的 `kind` 和用户偏好创建 RSS 订阅或资源搜索订阅，用 `--preference` 记录用户偏好。
6. 用户选择下载已有剧集时，按 `search-sop.md` 与 `download-sop.md` 直接下载入库，不经过订阅机制；下载完成后用 `downloader.py track --subscription-id --item-id` 关联对应订阅条目（历史条目只接受已完成的任务），入库后执行 `ack`。
7. 检查是否存在全局订阅检查 Cron，不存在则创建。
8. 检查是否存在全局下载状态检查 Cron，不存在则创建。

## 订阅检查 Cron

创建 Cron 前安装 runner：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/cron_precheck.py" install
```

列出 Cron；`nas-media-subscriptions` 不存在时按下方配置创建，存在但配置不一致时按 job ID 更新：

```text
cronjob(
    action="create",
    name="nas-media-subscriptions",
    schedule="every 12h",
    script="nas-media-subscriptions.py",
    skill="nas-media-manager",
    prompt="按 nas-media-manager 订阅 SOP 处理 Script Output.rss_items：核对发布信息、订阅偏好、媒体库和下载任务，需要的资源提交后立即 track，无需下载的条目用 subscription.py skip 记录原因。Script Output.search_items 按资源搜索 SOP 处理，提交后立即 track。报告 Script Output.errors。如果本次未找到资源且没有发生错误，回复 [SILENT]。",
)
```

同时按 `download-sop.md` 检查是否存在下载状态检查 Cron，不存在则创建。两个 Cron 只在交互会话创建或更新，Cron 执行期间不管理 Cron。

RSS 条目和搜索剧集使用 `subscription_id + item_id` 标识逻辑任务；脚本据此生成下载器内部 tag 防止重复提交。任务上下文保存在独立下载队列中。

## RSS 订阅

### 创建

1. 确认 RSS、目标字幕组和用户偏好；
2. 执行：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/subscription.py" add \
  --mode rss \
  --title '<title>' \
  --kind '<tv|movie>' \
  --tmdb-id '<tmdb-id>' \
  --season '<season>' \
  --feed-url '<rss-url>' \
  --title-filter '<title>' \
  --group-filter '<subtitle-group>' \
  --preference '<user-preference>' \
  --category '<media_category>' \
  --language '<language>'
```

电影订阅省略 `--season`。

电视订阅可重复传入 `--season`，例如 `--season 1 --season 2`。多季 RSS 资源登记时按 `download-sop.md` 传入逐文件 manifest。

`--title-filter`、`--group-filter` 和 `--preference` 作为订阅条件交给 Agent 判断。优先使用目标项目、目标字幕组专属的 RSS 地址。

### 处理

创建订阅时将 RSS 中全部现有条目标记为历史条目。runner 按条目 ID 或明确的下载、页面地址发现新项，保存为 `pending`，通过 `Script Output.rss_items` 交给 Agent；待处理条目持续返回，直到登记下载或执行 `skip`。

Agent 阅读条目的原始 `entry_xml`、发布页面和订阅条件，核实资源覆盖的内容，再对照媒体库和下载器任务。合集所含单集全部已入库、已下载完成或正在下载时，执行 `skip`；不符合订阅条件的条目也执行 `skip`。历史 RSS 条目本身不代表已经下载。

需要下载的资源按 `download-sop.md` 使用 `subscription_id + item_id` 提交，并立即 `track`。同一批次先核对单集与合集的重叠内容；已用 `download_tag` 提交但尚未登记的任务先恢复 `track`。合集部分内容已存在、无法只下载缺失部分，或无法确认内容范围时，保持待处理并询问用户。完成检测和入库交给下载状态检查 Cron，入库成功后执行 `ack`。

跳过已核实无需下载的 RSS 条目：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/subscription.py" skip \
  --id '<subscription-id>' \
  --item-id '<item-id>' \
  --reason '<核实后的跳过原因>'
```

`skip` 将没有关联下载任务的待处理条目标记为 `skipped`，后续不再返回。已有订阅 Cron 需更新为上方 prompt，以处理 `rss_items`。

## 资源搜索订阅

### 创建

资源搜索订阅不需要 RSS，可重复传入 `--season` 选择多季。创建时已播出剧集标记为历史条目，只处理之后播出的剧集：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/subscription.py" add \
  --mode search \
  --title '<title>' \
  --kind tv \
  --tmdb-id '<tmdb-id>' \
  --season '<season>' \
  --language '<language>' \
  --preference '<user-preference>' \
  --category '<media_category>'
```

### 处理

runner 每次查询 TMDB 中所有选定季并返回全部满足以下条件的 `Script Output.search_items`：已经播出、尚未成功入库、没有对应队列项和对应下载器任务。未播出、历史、正在下载或等待入库的剧集不唤醒 Agent。

每个 `search_items` 条目带上订阅记录的 `preference` 和 `media_category`；搜索时按该偏好筛选候选，偏好为空时按 `search-sop.md` 的默认判断。

找到唯一合适资源后按 `download-sop.md` 使用 `subscription_id + item_id` 提交，并立即用相同字段登记：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/downloader.py" \
  track \
  --task-id '<task_id>' \
  --subscription-id '<subscription-id>' \
  --item-id '<item-id>'
```

已有下载任务覆盖该集时等待其入库；媒体库中已经存在该集时直接执行 `subscription.py ack`，无需下载。只有选定季的 TMDB 剧集均有播出日期、全部已经播出且所有非历史剧集均成功入库时，订阅状态才变为 `completed`。

## 失败条目与重试

处理失败的条目标记为 `error`，不会自动重试。用户要求重试时，可重新手动下载并track媒体的下载任务并提醒用户等待 下载状态检查 Cron 检查并入库（如果已有完成的下载任务则直接重新track即可）。

## 查询与管理订阅

列出所有订阅：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/subscription.py" list
```

查询进度：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/subscription.py" status \
  --id '<subscription-id>' --refresh --details
```

省略 `--id` 时查询全部订阅。

返回的 `progress` 按条目状态计数，互不重叠：`historical`（创建时已有，不处理）、`waiting_air`（未播出）、`pending`（RSS 待 Agent 核对，或剧集待搜索、提交）、`downloading`（已提交，下载中）、`complete`（下载完成，待确认入库）、`handled`（已确认入库）、`skipped`（Agent 已核实无需下载，详情含 `skip_reason`）、`error`（失败）；`total` 为已知条目总数。

向用户列出订阅时，按下方格式列出（项间空一行）；无偏好时省略`偏好`行，`进度`忽略 `historical` 仅列非零项（全为零时写“无待处理”）：

```text
1. **<标题>**（<剧集 S01 / 电影>｜<RSS/搜索>｜<进行中/已完结>）
   - ID：`<id>`｜TMDB：[<kind>/<tmdb_id>](https://www.themoviedb.org/<kind>/<tmdb_id>)
   - 偏好：<preference>
   - 进度：<已入库 / 待入库 / 下载中 / 待处理 / 未播出 / 已跳过 / 失败>
```

修改订阅（只传入需要修改的参数）：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/subscription.py" update \
  --id '<subscription-id>' \
  --title '<title>' \
  --preference '<user-preference>' \
  --language '<language>' \
  --category '<media_category>' \
  --feed-url '<rss-url>' \
  --title-filter '<title>' \
  --group-filter '<subtitle-group>'
```

删除订阅记录：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/subscription.py" remove \
  --id '<subscription-id>'
```

删除订阅不删除下载器任务、源文件或媒体库文件。
已经进入下载队列的任务会保留完整媒体上下文并继续由下载状态检查 Cron 处理；订阅检查 Cron 和下载状态检查 Cron 不随单个订阅删除。
