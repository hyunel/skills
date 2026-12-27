# 刮削与入库 SOP

用于将已下载或用户提供的本地电子书、轻小说、漫画文件按规范入库并同步元数据与封面。

## 步骤

1. 按 `metadata.md` 确认作品元数据（取得 `--meta-source` 与 `--meta-id`，或由用户确认手动书名）；
2. 按 `categories.md` 确定类别名与卷/话编号；
3. 按 `nas_ebook.link.method` 执行 `ingest.py ingest` 归档入库（默认硬链接/软链接保留源文件；若需将元数据直接写入副本文件再追加 `--embed`；散图目录自动打包为 `.cbz` 并写入 `ComicInfo.xml`）；
4. 调用 `library.py libraries` 找到对应书库 ID，执行 `library.py scan --library-id <id>` 触发扫描；
5. 扫描识别出系列后，调用 `library.py search` 取得 `series_id`，执行 `library.py apply-metadata` 写入系列元数据与封面。

## 单本 / 单卷入库

```bash
python3 "${HERMES_SKILL_DIR}/scripts/ingest.py" ingest \
  --source '<local-file-or-image-dir>' \
  --category '<Books|LightNovels|Manga|Comics>' \
  --link-method '<hardlink-or-symlink>' \
  --meta-source '<bangumi|google>' \
  --meta-id '<id>' \
  --volume '<volume>' \
  --chapter '<chapter>' \
  --language '<language>'
```

- 软链接模式传入 `--symlink-target '<书库服务侧可见的绝对路径>'`。
- 独立单本图书省略 `--volume` 与 `--chapter`；整卷漫画/轻小说省略 `--chapter`；合订本可传卷范围（如 `--volume '01-03'`）；番外/特典使用 `--special '<名称>'`。
- 单文件合集复用系列主条目或第 1 部元数据时，可追加 `--title '<合集名>'` 覆盖系列目录与文件名；公开源无条目时省略 `--meta-source` / `--meta-id`，改传 `--title '<书名>'` 或 `--meta-file '<meta.json>'`。
- 目标已存在且内容不同时脚本会报错；取得用户确认覆盖后再追加 `--overwrite`。

## 多卷 / 多话批量入库

一次入库同一系列的多卷或多话时，写入 manifest JSON：

```json
[
  {"source": "/downloads/frieren/v01.cbz", "volume": 1},
  {"source": "/downloads/frieren/v02.cbz", "volume": 2}
]
```

每项支持 `source`（必填）以及可选的 `volume`、`chapter`、`title`、`special`、`symlink_target`。执行：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/ingest.py" ingest \
  --manifest '<manifest.json>' \
  --category '<Books|LightNovels|Manga|Comics>' \
  --link-method '<hardlink-or-symlink>' \
  --meta-source '<bangumi|google>' \
  --meta-id '<id>' \
  --language '<language>'
```

无法唯一确定卷/话映射的文件，询问用户后再写入 manifest。

## 扫描与写入元数据

入库后按 `library-sop.md` 执行 `scan` 触发书库扫描，再执行 `apply-metadata` 将已确认的元数据与封面同步到书库服务。
