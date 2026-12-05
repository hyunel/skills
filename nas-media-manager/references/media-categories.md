# 媒体类别

媒体类别只能在按 `tmdb.md` 确认唯一项目及其 `kind` 后确定。上游流程已经提供已校验的 `tmdb_id`、`kind` 和类别时，直接复用，不得重新推断。

## 分类步骤

1. 从已确认的 TMDB 项目读取 `kind`，不得把用户口中的“电影”“剧集”直接当作已校验的 `kind`。
2. 根据用户明确的媒体类型和 TMDB 项目的类型信息判断是否为动漫；标准化结果的 `genre_ids` 包含 `16` 表示 Animation。用户表述与 TMDB 信息冲突或仍无法确定时，询问用户。
3. 严格按下表映射类别。

| 是否为动漫 | TMDB `kind` | 类别名 |
|---|---|---|
| 是 | `tv` | `Anime` |
| 是 | `movie` | `AnimeMovie` |
| 否 | `tv` | `TVShows` |
| 否 | `movie` | `Movies` |

不得仅凭资源网站、文件名、是否存在季集编号或已有目录选择类别。尤其不得因为动漫电影带有“剧场版”或出现在动漫资源站，就将其归入 `Anime`。

## 目录规范

下载保存目录和媒体库目录都由脚本按类别名解析，提交下载和入库只传 `--category '<类别名>'`，不得自行拼接或传入目录。

源文件路径一律使用脚本返回的挂载路径（`mounted_content_path`、`mounted_path`），不得使用下载器返回的原始保存路径。

### 剧集路径

```text
<类别目录>/
└── <TMDB name> (<year>)/
    ├── tvshow.nfo
    ├── poster.jpg
    ├── fanart.jpg
    ├── season01-poster.jpg
    └── Season 1/
        ├── season.nfo
        ├── <TMDB name> - S01E01.mkv
        └── <TMDB name> - S01E01.nfo
```

类别目录下直接放剧集目录，不得再增加媒体类型目录。

### 电影路径

```text
<类别目录>/
└── <TMDB title> (<year>)/
    ├── poster.jpg
    ├── fanart.jpg
    ├── <TMDB title> (<year>).mkv
    └── <TMDB title> (<year>).nfo
```

### 标题完整性

路径中的标题必须原样使用 `--language` 对应语言下 TMDB 返回的 `name`（剧集）或 `title`（电影）。该字符串不得执行去首尾空格、大小写转换、Unicode 规范化、转写、清洗、替换或转义。若原名存在路径非法字符，必须停止并询问用户。

## 注意事项
类别名区分大小写，创建目录时必须原样使用表中的名称。

用户要求的媒体无法归入预设类别时，不得自行新建类别；先取得用户对新类别名的确认，再用于当前任务。
