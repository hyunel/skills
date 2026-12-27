# 元数据检索与作品确认

## 步骤

1. 上游流程已确认 `source` 与 `id` 时直接复用；
2. 已知准确 `source` 和 `id` 时执行 `lookup` 校验；
3. 其余情况执行 `search`，向用户列出候选并取得确认后再进入后续流程；
4. 若公开源均无匹配（如冷门中文书、个人汉化本），告知用户并询问是否改用手动书名落盘；
5. 若所选条目的简介（`summary`）语言与 `nas_ebook.metadata.language` 不一致，自行翻译 `summary` 为目标语言并写入临时 JSON，后续通过 `--meta-file` 传给 `download.py` 与 `library.py apply-metadata`；书籍阅读语言字段仍按正文实际语言填写。

## 多部合并与合集处理

- **分卷系列**：匹配系列主条目，按各卷/话编号依次下载到同一系列目录。
- **单文件合集 / 全集**（如三部曲合集、多卷合订本）：优先匹配公开源中的合集/全集条目；若无合集条目，匹配系列主条目或第 1 部条目，落盘时用合集名作为目录与文件名（脚本中通过 `--title` 指定）。
- **跨作品合集**（单文件包含多部独立作品）：若无对应全集条目，询问用户改用手动书名落盘，或先拆分为单本后再分别匹配。

## 检索命令

按书名或 ISBN 搜索（同时查询 Bangumi 与 Google Books；ISBN 直接查 Google Books）：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/metadata.py" search \
  --query '<书名或ISBN>'
```

按 ID 查详情：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/metadata.py" lookup \
  --source '<bangumi|google>' \
  --id '<id>'
```

## 候选展示

列出所有可能的候选供用户选择，按下方格式展示（项间空一行），缺失项省略；`原名`与 `title` 相同时省略，`简介`仅在同名条目难以区分时附 1 句：

```text
1. **<title>**（<类型>｜<year>）
   - 原名：<original_title>
   - 作者：<authors>｜出版社：<publisher>
   - 来源：[<source>/<id>](<url>)｜ISBN：`<isbn>`
   - 简介：<一句话简述>
```
