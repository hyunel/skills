# 资源搜索与下载 SOP

用于搜索电子书、轻小说与漫画资源并直接下载落盘到目标书库目录，随后触发扫库并同步元数据与封面。

## 流程

1. 按 `metadata.md` 确认目标作品，按 `categories.md` 确定类别与目标路径；
2. 调用 `library.py search` 检查书库是否已存在目标书/卷，已存在时询问用户是否覆盖或补充缺卷；
3. 按下方对应方式搜索并列出候选，取得用户确认后再下载；
4. 直接下载落盘到 `${NAS_EBOOK_LIBRARY_ROOT}/<类别目录>/<作品名>/<规范文件名>`；
5. 调用 `library.py libraries` 获取书库 ID，执行 `library.py scan --library-id <id>` 触发扫描；
6. 扫描识别出作品后，调用 `library.py search` 取得 `series_id`，执行 `library.py apply-metadata` 写入并锁定系列元数据与封面。

## 常规图书（网页直下）

常规图书由 Agent 直接访问可用镜像网页下载到目标位置：

1. 访问 `https://open-slum.org/status.json`，筛选状态为 `UP` 或 `PROTECTED` 的可用镜像（优先 `UP`，`PROTECTED` 镜像如 LibGen 在浏览器中通常可直接访问）；
2. 访问可用镜像按书名、原名或 ISBN 搜索，遇到登录、验证码、人机校验或超时时切换其他镜像；所有镜像均受限时立即停止并询问用户；
3. 优先选择原生 `.epub`，其次 `.pdf`；按“下载候选展示”列出候选并取得用户确认；
4. 确认后直接下载到 `${NAS_EBOOK_LIBRARY_ROOT}/Books/<作品名>/<规范文件名>`，校验文件非空且格式完整。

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

3. 列出候选并取得用户确认后，直接下载到目标书库路径：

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
- 公开源无元数据或按 `metadata.md` 翻译简介后，改传 `--meta-file '<meta.json>'` 或 `--title '<书名>'`。
- 目标文件已存在时脚本会报错，取得用户确认覆盖后再追加 `--overwrite`。
- 若上述源未收录（如特定出版轻小说或美漫），可补充查询 `https://open-slum.org/status.json` 的可用镜像网页直下。

## 下载候选展示

取得用户确认后再开始下载，按下方格式列出候选（项间空一行），缺失项直接省略：

```text
1. **<完整资源名>**
   - 来源：<站点>｜发布者/汉化组：<发布组或上传者>｜语言：<语言>
   - 规格：<格式，如 EPUB/CBZ/PDF>｜<大小或页数>｜<卷/话范围或说明>
   - 链接：<链接>
```
