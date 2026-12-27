# 资源搜索与下载 SOP

用于搜索并下载电子书、轻小说与漫画资源。站点访问与下载由 Agent 直接完成，按实际情况灵活处理页面导航与镜像切换。

## 步骤

1. 按 `metadata.md` 确认目标作品，按 `categories.md` 确定类别；
2. 先调用 `library.py search` 检查书库是否已存在目标卷/书，已存在时询问用户是否覆盖或补充缺卷；
3. 按类别对应的“资源来源”搜索，优先选择原生格式（图书/轻小说优先 `.epub`，其次 `.pdf`；漫画优先 `.cbz`/`.zip`/`.epub`）；
4. 站点需要登录、验证码、人机校验或多因素认证时，立即停止并询问用户处理；
5. 按“下载候选展示”列出候选并取得用户确认；
6. 用户确认后下载到本地，验证文件非空且格式完整，再按 `ingest-sop.md` 入库。

## 搜索关键词

优先使用简短书名、原名或 ISBN；卷号、版本、汉化组等信息仅用于筛选结果。单次无合适结果时可换用原名、别名或 ISBN 重试。

## 资源来源

### `Books`（常规图书）

1. 先访问 `https://open-slum.org/status.json`，筛选当前可用（`UP` 且无拦截验证优先）的镜像站点（如 Anna's Archive、Z-Library、LibGen 等）；
2. 访问可用镜像站点检索书名或 ISBN，必要时切换其他可用镜像。

### `LightNovels`（轻小说）

1. 哔哩轻小说：`https://www.bilinovel.com/` / `https://www.linovelib.com/`（更新活跃、带插图）
2. 轻小说文库：`https://www.wenku8.net/`（经典文库全量，部分资源需登录）
3. 轻之国度 / 天使动漫：`https://www.lightnovel.fun/`、`https://www.tsdm39.com/`（台版/录入 EPUB，需用户登录）
4. Nyaa（Literature 分类）/ 动漫花园：`https://nyaa.si/`、`http://share.dmhy.org/`（整套文库本 EPUB / 生肉 BT）
5. 常规图书渠道：通过 `https://open-slum.org/status.json` 选取可用站点检索 EPUB

### `Manga` 与 `Comics`（漫画）

1. Kmoe 系列（原 vol.moe / mox.moe / kox.moe，如 `https://kxo.moe/`、`https://mox.moe/`，域名可能变动，提供高清 EPUB/MOBI/ZIP 漫画，需用户登录）
2. Nyaa（Literature 分类）：`https://nyaa.si/`（高清 CBZ/CBR/EPUB 整卷与合集 BT）
3. 动漫花园：`http://share.dmhy.org/`（中文漫画单行本与合集 BT）
4. MangaDex：`https://mangadex.org/`（多语言连载漫画）
5. 常规图书渠道：通过 `https://open-slum.org/status.json` 选取可用站点（覆盖美漫/欧漫及单行本）

## 下载候选展示

请求用户确认下载时，按下方格式列出（项间空一行），缺失项直接省略，用户确认前不开始下载：

```text
1. **<完整资源名>**
   - 来源：<站点>｜发布者/汉化组：<发布组或上传者>｜语言：<语言>
   - 规格：<格式，如 EPUB/CBZ/PDF>｜<大小>｜<卷/话范围或说明>
   - 链接：<链接>
```
