# 元数据检索与作品确认

## 步骤

1. 上游流程已确认 `source` 与 `id` 时直接复用；
2. 已知准确 `source` 和 `id` 时执行 `lookup` 校验；
3. 其余情况执行 `search`，向用户列出候选并取得确认后再进入后续流程；
4. 若公开源均无匹配，告知用户并询问处理方式；
5. 若所选条目的简介（`summary`）语言与 `nas_ebook.metadata.language` 不一致，自行翻译 `summary` 为目标语言并写入临时 JSON，后续通过 `--meta-file` 传给 `library.py import` 与 `library.py apply-metadata`；书籍阅读语言字段仍按正文实际语言填写。

## 多部合并与合集处理

- **分卷系列**：匹配系列主条目，按各卷/话编号依次入库。
- **单文件合集 / 全集**（如三部曲合集、多卷合订本）：优先匹配公开源中的合集/全集条目；若无合集条目，匹配系列主条目或第 1 部条目，入库时通过 `--title` 指定合集名。
- **跨作品合集**（单文件包含多部独立作品）：优先匹配对应全集条目，无匹配时停止并询问用户。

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

列出所有可能的候选供用户选择，按下方表格列出，缺失项写 `-`；`原名`与 `title` 相同时写 `-`，仅在同名条目难以区分时追加`简介`列（1 句简述）：

```markdown
| 编号 | 名称 | 原名 | 类型 | 年份 | 作者 | 出版社 | ISBN | 来源 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | <title> | <original_title> | <类型> | <year> | <authors> | <publisher> | `<isbn>` | [<source>/<id>](<url>) |
```
