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

列出所有可能的候选供用户选择，不得只回复“没有找到唯一匹配”。

按下方格式列出（项间空一行），缺失项直接省略，不得猜测；`原名`与 `title` 相同时省略，`简介`仅在同名条目难以区分时附 1 句：

```text
1. **<title>**（<剧集/电影>｜<release_date 或 year>）
   - 原名：<original_title>
   - TMDB：[<kind>/<id>](https://www.themoviedb.org/<kind>/<id>)｜语言：`<original_language>`
   - 简介：<一句话简述>
```
