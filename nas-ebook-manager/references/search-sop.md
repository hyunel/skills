# 资源搜索与下载 SOP

用于搜索并下载电子书、轻小说与漫画资源，完成入库、扫库及元数据与封面同步。

## 流程

1. 按 `metadata.md` 确认目标作品，按 `categories.md` 确定类别；
2. 调用 `library.py search` 检查书库是否已存在目标书/卷，已存在时询问用户是否覆盖或补充缺卷；
3. 按下方对应方式搜索并列出候选，取得用户确认后再下载；
4. 下载并经脚本入库；
5. 调用 `library.py libraries` 获取书库 ID，执行 `library.py scan --library-id <id>` 触发扫描；
6. 扫描识别出作品后，调用 `library.py search` 取得 `series_id`，执行 `library.py apply-metadata` 写入并锁定系列元数据与封面。

## 常规图书（网页下载）

常规图书通过可用镜像网页下载，再经 `library.py import` 规范入库：

1. 访问 `https://open-slum.org/status.json`，筛选状态为 `UP` 或 `PROTECTED` 的可用镜像（优先 `UP`，`PROTECTED` 镜像如 LibGen 在浏览器中通常可直接访问）；
2. 访问可用镜像按书名、原名或 ISBN 搜索，遇到登录、验证码、人机校验或超时时切换其他镜像；所有镜像均受限时立即停止并询问用户；
3. 优先选择原生 `.epub`，其次 `.pdf`；按“下载候选展示”列出候选并取得用户确认；
4. 确认后下载文件，通过 `library.py import` 入库到 `Books`（命令见 `library-sop.md`）。

## 轻小说与漫画（脚本直下）

轻小说（Novelia 整卷中文 `.epub`）与漫画（Komiic 中文单行本/单话、MangaDex 多语言章节，下载图片并直接打包带 `ComicInfo.xml` 的 `.cbz`）通过 `download.py` 完成：

1. 搜索作品（并行查询 Novelia、Komiic、MangaDex）：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/download.py" search \
  --query '<书名或原名>'
```

2. 查看指定源的可下载卷/话清单（MangaDex 可选 `--lang zh,zh-hk,en` 或 `all`；Komiic 会同时返回当日剩余图片配额）：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/download.py" list \
  --source '<novelia|komiic|mangadex>' \
  --id '<work_id>'
```

3. 列出候选并取得用户确认后，执行下载入库：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/download.py" download \
  --source '<novelia|komiic|mangadex>' \
  --id '<work_id>' \
  --item '<item_id_or_filename>' \
  --category '<LightNovels|Manga|Comics>' \
  --meta-source '<bangumi|google>' \
  --meta-id '<meta_id>' \
  --volume '<volume>' \
  --chapter '<chapter>'
```

- 下载源会自动写入正文阅读语言（Novelia 为 `zh-Hans-CN`，Komiic 为 `zh-Hant-TW`，MangaDex 取章节 `translatedLanguage`），仅需覆盖时追加 `--language '<语言代码>'`。
- Komiic 与 MangaDex 省略 `--volume` / `--chapter` 时自动使用条目自带的卷/话号；Novelia 建议显式传入 `--volume`。
- 单文件合订本可传卷范围（如 `--volume '01-03'`）；番外/特典使用 `--special '<名称>'`；需覆盖系列名时追加 `--title '<书名>'`。
- 按 `metadata.md` 翻译简介后改传 `--meta-file '<meta.json>'`。
- 目标文件已存在时脚本会报错，取得用户确认覆盖后再追加 `--overwrite`。
- 若上述源未收录（如特定出版轻小说或美漫），可补充查询 `https://open-slum.org/status.json` 的可用镜像下载后经 `library.py import` 入库。

## 下载候选展示

取得用户确认后再开始下载，按下方表格列出，缺失项写 `-`：

```markdown
| 编号 | 资源名 | 来源 | 发布者/汉化组 | 语言 | 格式 | 大小/页数 | 卷/话 | 链接 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | <完整资源名> | <站点> | <发布组或上传者> | <语言> | <格式> | <大小或页数> | <卷/话范围或说明> | [链接](<链接>) |
```
