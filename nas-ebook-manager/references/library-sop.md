# 入库、书库查询与元数据同步 SOP

用于将电子书/漫画文件规范入库，以及查询书库、触发扫描和同步系列元数据与封面。

## 入库流程

收到 `.epub` / `.pdf` / `.cbz` / `.cbr` / `.cb7` / `.cbt` 文件时按以下流程执行：

1. 按 `metadata.md` 确认唯一作品，按 `categories.md` 确定类别；
2. 调用 `library.py search` 检查书库是否已存在目标书/卷，已存在时询问用户是否覆盖或补充缺卷；
3. 抽检文件品质并清理杂质：
   - 对 `.epub` 抽查 OPF、目录、首尾数页及偏短/未入目录页（并抽查若干章首尾行），核实内容与目标作品、简繁体一致且章节结构完整；遇错书或 TXT 硬切残次本时换选其他候选或告知用户；
   - 发现内嵌广告页、推广页、站点声明页或重复水印时自行清理，移除整页时同步清理 OPF `spine`/`manifest`、目录引用及仅被广告页使用的图片（保留封面）；漫画 `.cbz` 抽查首尾各 1–2 页（可拼成单张拼图一次核对），发现招募/广告页时一并移除；
4. 调用 `library.py import` 入库（`.epub` 自动清理冗余站点 OPF 标签、重写系列与卷号，`.cbz` 自动写入 `ComicInfo.xml`，并保留或规范化正文语言）；文件来自临时目录时入库完成后删除临时文件，来自 `nas-downloader` Skill 的文件保留原文件继续做种；
5. 调用 `library.py libraries` 获取书库 ID，执行 `library.py scan --library-id <id>` 触发扫描；
6. 扫描识别出作品后，调用 `library.py search` 取得 `series_id`，执行 `library.py apply-metadata` 写入并锁定系列元数据与封面。

## 命令

导入文件入库：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/library.py" import \
  --file '<file-path>' \
  --category '<Books|LightNovels|Manga|Comics>' \
  --meta-source '<bangumi|google>' \
  --meta-id '<meta_id>'
```

- 按卷/话或番外入库时追加 `--volume` / `--chapter` / `--special`；合集覆盖书名用 `--title`；需要覆盖正文语言时追加 `--language`；目标已存在且取得用户确认覆盖后追加 `--overwrite`。
- 按 `metadata.md` 翻译简介后改传 `--meta-file '<meta.json>'`。

列出书库：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/library.py" libraries
```

搜索已入库作品：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/library.py" search \
  --query '<关键词>'
```

查看作品详情与已有卷/话：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/library.py" series \
  --id '<series_id>'
```

触发书库扫描（推荐按 `--library-id` 扫描；省略范围参数时扫描全部书库；更新已有文件内嵌元数据后追加 `--force`）：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/library.py" scan \
  --library-id '<library_id>'
```

同步系列元数据与封面（支持在线源、本地 JSON 或本地封面图片）：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/library.py" apply-metadata \
  --series-id '<series_id>' \
  --meta-source '<bangumi|google>' \
  --meta-id '<id>'
```

可选传 `--meta-file '<meta.json>'`（如按 `metadata.md` 翻译简介后的本地 JSON）、`--language '<语言代码>'`（显式覆盖书籍正文阅读语言；省略时保留文件自带语言，缺失时回退元数据语言）或 `--cover '<image-path>'`。

刷新单个作品元数据与封面：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/library.py" refresh \
  --library-id '<library_id>' \
  --series-id '<series_id>' \
  --force
```

## 书库作品展示

向用户列出书库搜索结果或作品信息时，按下方表格列出，缺失项写 `-`：

```markdown
| 名称 | 原名 | 格式 | 书库 | 卷数 | ID |
| --- | --- | --- | --- | --- | --- |
| <name> | <localized_name> | <format> | <library_name> | <卷数或范围> | `<series_id>` |
```
