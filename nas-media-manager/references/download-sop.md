# 下载与自动入库 SOP

用于提交媒体下载、登记完成入库上下文，以及在下载完成后触发刮削入库。下载提交、完成跟踪与任务删除交由 `nas-downloader` Skill 执行。

## 步骤

1. 没有已确认资源时执行 `search-sop.md`，并直接复用它返回的 TMDB 项目、媒体类别和资源；用户已明确资源时，再按 `tmdb.md` 和 `media-categories.md` 补齐前两项。
2. 检查媒体库和已有下载任务是否已包含目标内容；交互任务存在时停止并询问用户是否替换，RSS 待处理条目按 `subscription-sop.md` 执行 `skip`，资源搜索订阅已入库的剧集执行 `ack`。
3. 通过 `nas-downloader` Skill 提交下载（分类传 `<media_category>`、标签传 `nas-media-manager`），登记完成回调（携带下方媒体上下文）并确保下载完成检查 Cron 已创建。
4. 若本次任务属于订阅条目，执行 `subscription.py mark --id '<sub_id>' --item-id '<item_id>' --status downloading --task-id '<task_id>'`。
5. 下载完成后，使用返回的文件挂载路径按 `scrape-sop.md` 入库；属于订阅条目时入库成功后执行 `subscription.py ack`。

## 入库上下文

登记完成回调时携带以下 JSON 字段：

- **电影 / 单季或单集剧集**：
  `{"title": "<title>", "kind": "<tv|movie>", "tmdb_id": <tmdb_id>, "category": "<media_category>", "language": "<language>", "season": <season>, "episode": <episode>}`（电影省略 `season`/`episode`；整季省略 `episode`）。
- **多季资源**：附加 `"manifest": [...]`（格式见 `scrape-sop.md`，`source` 使用下载任务文件列表返回的挂载路径），省略 `season`/`episode`。
- **订阅任务**：一并携带 `"subscription_id": "<sub_id>"` 与 `"item_id": "<item_id>"`。

## 下载完成回调

收到下载完成唤醒且目标为 `nas-media-manager` 时：

1. 有 `context.manifest` 时将其写入临时 manifest 文件并按 `scrape-sop.md` 批量入库；否则使用返回的挂载路径与 `context` 中的 `tmdb_id`/`kind`/`category`/`season`/`episode`/`language` 入库；
2. 存在 `context.subscription_id` 与 `context.item_id` 时，全部入库成功后执行：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/subscription.py" ack \
  --id '<subscription-id>' \
  --item-id '<item-id>'
```

3. 入库失败直接报告；属于订阅条目时标记 `subscription.py mark --status error --error '<原因>'`。

## 删除下载任务

取得用户明确要求后，通过 `nas-downloader` Skill 删除下载任务；若返回上下文包含 `subscription_id` 与 `item_id`，同步把未完成的订阅条目重置为待处理：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/subscription.py" mark \
  --id '<subscription-id>' \
  --item-id '<item-id>' \
  --status pending
```
