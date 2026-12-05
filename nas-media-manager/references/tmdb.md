# TMDB 项目确认

TMDB 项目确认必须同时得到 `tmdb_id` 和 `kind`。`kind` 只表示 TMDB 的 `tv` 或 `movie` 类型，不是媒体类别。

## 步骤

1. 上游流程已提供经过校验的 `tmdb_id` 与 `kind` 时直接复用，无需用户确认
2. 用户同时提供 `tmdb_id` 与 `kind` 时，使用“按 ID 查询”读取并校验项目
3. 没有完整 ID 和类型时，使用“按标题搜索”
4. 搜索完成后，必须按“候选展示”列出合理候选并让用户选择，不得自动选择
5. 记录所选项目返回的 `id` 和 `kind`，再按 `media-categories.md` 分类

只有 `tmdb_id` 而没有 `kind` 时不能视为唯一项目，因为 `tv` 与 `movie` 使用独立的 ID 空间。

## 按 ID 查询

```bash
python3 "${HERMES_SKILL_DIR}/scripts/scrape.py" lookup \
  --kind '<tv-or-movie>' --tmdb-id '<id>' --language '<language>'
```

## 按标题搜索

```bash
python3 "${HERMES_SKILL_DIR}/scripts/scrape.py" search \
  --query '<title>' --language '<language>'
```

已知类型时追加 `--kind tv` 或 `--kind movie`；省略时同时查询两类。路径和文件名中的标题遵循 `media-categories.md` 中的命名规则。

## 候选展示

存在多个合理匹配时，列出候选供用户选择，不得只回复“没有找到唯一匹配”。`scrape.py` 将不同 TMDB 类型统一为 `title`、`original_title`、`release_date`、`year`、`kind` 和 `id` 等字段；展示名称、TMDB 原名、年份或日期、类型和 TMDB ID，可同时提供原始语言等有助于区分的信息。没有合理结果时再说明未找到。
