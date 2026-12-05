# 刮削与入库 SOP

用于已完成下载的媒体，或用户明确提供的完整本地媒体文件。开始前确认元数据凭据可用；剧集文件还必须能够确定季、集编号。使用软链接时，单文件提供 `--symlink-target`，批量 manifest 为每个文件提供媒体库消费者可访问的 `symlink_target`。

## 步骤

1. 按 `tmdb.md` 确定唯一项目，记录 `tmdb_id` 和 `kind`。
2. 按 `media-categories.md` 确定类别名，入库目录由脚本按类别解析。
3. 源文件来自下载器时，必须按 `download-sop.md` 取脚本返回的挂载路径，并且只使用该路径进行刮削；不得将下载器返回的原始保存路径用作 `--source` 或 manifest `source`。
4. 根据已确认的 `kind` 选择剧集单集、剧集批量或电影入库，并遵循 `media-categories.md` 中的媒体库结构与命名规则。
5. 执行入库并确认脚本成功返回。

## 剧集单集入库

单集模式用于处理一个已经明确季、集的文件：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/scrape.py" ingest \
  --kind tv \
  --source '<video>' \
  --category '<类别名>' \
  --tmdb-id '<id>' \
  --season '<season>' \
  --episode '<episode>' \
  --link-method '<hardlink-or-symlink>' \
  --language '<language>'
```

## 剧集批量入库

下载包含多个视频或多季时，使用显式 manifest；同一 manifest 对应一个 TMDB 剧集。manifest 只列出已经下载且已确认映射的文件；缺失集无需填入，之后补充 manifest 再次执行即可：

```json
[
  {"source": "/downloads/show/S01E01.mkv", "season": 1, "episode": 1},
  {"source": "/downloads/show/S02E01.mkv", "season": 2, "episode": 1}
]
```

```bash
python3 "${HERMES_SKILL_DIR}/scripts/scrape.py" ingest \
  --kind tv \
  --manifest '<manifest.json>' \
  --category '<类别名>' \
  --tmdb-id '<id>' \
  --link-method '<hardlink-or-symlink>' \
  --language '<language>'
```

目标已存在且内容一致时跳过，缺失集正常补入。无法唯一映射的文件应当询问用户，不得猜测。

软链接批量入库时，每行增加 `"symlink_target": "<该文件在媒体库消费者侧的绝对路径>"`，省略全局 `--symlink-target`。

已有的 NFO、海报和背景图直接保留，只补充缺失文件；已有图片不会重新下载。

## 电影入库

```bash
python3 "${HERMES_SKILL_DIR}/scripts/scrape.py" ingest \
  --kind movie \
  --source '<video>' \
  --category '<类别名>' \
  --tmdb-id '<id>' \
  --link-method '<hardlink-or-symlink>' \
  --language '<language>'
```

## 自动任务中的刮削

下载或订阅任务确认下载完成后，可以在同一次运行中执行本 SOP。

如果运行时无法确认季、集编号、元数据 ID、文件映射或目标路径，自动任务应当跳过并告知用户。
