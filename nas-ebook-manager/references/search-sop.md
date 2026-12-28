# 资源搜索与下载 SOP

用于搜索并下载电子书、轻小说与漫画资源到临时目录，随后经入库流程完成品质抽检、入库、扫库及元数据与封面同步。

## 流程

1. 按 `metadata.md` 确认目标作品，按 `categories.md` 确定类别；
2. 调用 `library.py search` 检查书库是否已存在目标书/卷，已存在时询问用户是否覆盖或补充缺卷；
3. 按下方对应方式搜索并列出候选，取得用户确认后下载到临时目录；
4. 按 `library-sop.md` 完成品质抽检、杂质清理并通过 `library.py import` 入库，入库完成后删除临时文件；
5. 调用 `library.py libraries` 获取书库 ID，执行 `library.py scan --library-id <id>` 触发扫描；
6. 扫描识别出作品后，调用 `library.py search` 取得 `series_id`，执行 `library.py apply-metadata` 写入并锁定系列元数据与封面。

## 品质筛选标准

- **常规图书**：优先正规出版社原版或精排版 `.epub`（其次 `.pdf`）；核对书名、作者、出版社、年份、简繁体与体积合理性，筛选掉借热门书名引流的错书、异常偏小的残缺版、非目标形态（如漫画版/扫描版）以及带站点推广后缀的二次打包版。
- **轻小说与漫画**：漫画在有完整单行本（`volume` / 单行本分组）时优先单行本，核对语言、页数与清晰度；多卷系列保持版本一致。

## 常规图书与轻小说（网页下载）

常规图书与免登录轻小说站点均原生支持直接下载文件，通过浏览器下载到临时目录，再经 `library-sop.md` 入库：

- **常规图书**：
  1. 访问 `https://open-slum.org/status.json`，筛选状态为 `UP` 或 `PROTECTED` 的可用镜像（优先 `UP`，`PROTECTED` 镜像如 LibGen 在浏览器中通常可直接访问）；
  2. 访问可用镜像按书名、原名或 ISBN 搜索，遇到登录、验证码、人机校验或超时时切换其他镜像；所有镜像均受限时立即停止并询问用户；
  3. 按“品质筛选标准”与“下载候选展示”列出候选并取得用户确认；
  4. 确认后下载到临时目录，按 `library-sop.md` 抽检清理并通过 `library.py import` 入库到 `Books`，完成后删除临时文件。
- **中文轻小说**：
  1. 访问 `https://n.novelia.cc/`，按中文书名或日文原名检索作品（台译与陆译不同时用原名再搜）；
  2. 打开作品页查看可下载整卷 `.epub` 清单，按“下载候选展示”列出候选并取得用户确认；
  3. 确认后直接通过网页下载目标卷 `.epub` 到临时目录，按 `library-sop.md` 抽检清理并通过 `library.py import` 入库到 `LightNovels`，完成后删除临时文件。

## 漫画（脚本下载）

在线漫画站原生仅支持分页阅读，通过 `download.py` 检索、拉取整话/整卷图片并打包为 `.cbz` 到临时目录（中文源：CopyManga、GoDa；多语言/英文源：MangaDex、WeebCentral）：

1. 搜索作品（并行查询全部漫画源；中文书名无结果或不全时，结合元数据中的原名、别名或英文名再次搜索；单个源限流或缺失时切换其他源）：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/download.py" search \
  --query '<书名或原名>'
```

2. 查看指定源的可下载卷/话清单（MangaDex 可选 `--lang zh,zh-hk,en` 或 `all`）：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/download.py" list \
  --source '<copymanga|goda|mangadex|weebcentral>' \
  --id '<work_id>'
```

3. 列出候选并取得用户确认后，下载到临时目录：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/download.py" download \
  --source '<copymanga|goda|mangadex|weebcentral>' \
  --id '<work_id>' \
  --item '<item_id>' \
  --output '<temp-path>'
```

- `--output` 支持文件路径或临时目录；可重复传入多个 `--item` 批量下载到临时目录（单次会话内自动按源节流），中断续下追加 `--skip-existing`，确认覆盖已有文件时追加 `--overwrite`。
- 批量下载多卷/多话或预计耗时的下载，使用后台终端任务执行并开启完成通知（`background=true, notify=true`）。
- 脚本返回下载路径、正文语言及条目的 `volume` / `chapter`（`.cbz` 同时将语言写入初始 `ComicInfo.xml`），供后续 `library.py import` 使用。
- 下载完成后按 `library-sop.md` 抽检清理并通过 `library.py import` 依次入库，全部入库后统一执行一次 `library.py scan` 与 `library.py apply-metadata`，最后删除临时目录。

## BT 资源与登录站点（单行本合集）

获取整套漫画单行本、官方数字版轻小说合集或上述源未收录的作品时，按以下站点补充检索：

- **BT 公开站**：
  - `https://nyaa.si/?f=0&c=3_0`（Literature 分类：`3_1` 英文官方数字版单行本/轻小说，`3_2` 中文等非英译，`3_3` 日文生肉；检索时可用 `&page=rss&q=<关键词>` 获取结构化 XML）
  - `https://share.dmhy.org/`（动漫花园漫画与轻小说合集；检索可用 `/topics/rss/rss.xml?keyword=<关键词>`）
  - 取得用户确认后，交由 `nas-downloader` Skill 提交下载（分类传 `<类别>`、标签传 `nas-ebook-manager`）、登记完成回调（携带 `category`、`meta_source`、`meta_id`、`title` 上下文）并确保下载完成检查 Cron 已创建；下载完成后按 `library-sop.md` 抽检清理并入库。
- **需登录的单行本站点**：
  - **Kmoe**（`https://kxx.moe/` / `https://kzz.moe/` / `https://vol.moe/`，Kindle/EPUB 漫画单行本，需登录且有账号配额）
  - **COMICORES 漫核**（`https://www.comicores.cc/`，台版高清漫画单行本，搜索公开、下载需登录）
  - 需要从上述站点获取时，停止并请用户完成登录或提供下载文件，随后按 `library-sop.md` 入库。
- 特定出版轻小说或美漫也可补充查询 `https://open-slum.org/status.json` 的可用镜像。

## 下载候选展示

取得用户确认后再开始下载，按下方表格列出，缺失项写 `-`：

```markdown
| 编号 | 资源名 | 来源 | 发布者/汉化组 | 语言 | 格式 | 大小/页数 | 卷/话 | 链接 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | <完整资源名> | <站点> | <发布组或上传者> | <语言> | <格式> | <大小或页数> | <卷/话范围或说明> | [链接](<链接>) |
```
