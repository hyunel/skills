# nas-ebook-manager

面向 NAS 电子书库场景的自动化管理 Skill，配合 **Hermes** 与 **Kavita** 完成图书、轻小说与漫画的资源搜索、下载入库、元数据刮削及书库管理。

## 核心能力

- **资源搜索与下载**：支持常规图书与中文轻小说（网页下载）、在线漫画（CopyManga、GoDa、MangaDex、WeebCentral，自动打包 `.cbz`）以及 BT 合集（配合 `nas-downloader`）的检索与下载。
- **元数据刮削**：聚合 **Bangumi** 与 **Google Books**，支持按书名或 ISBN 检索作品元数据与封面。
- **入库整理**：支持将 `.epub`、`.pdf`、`.cbz` 等文件按分类与命名规范入库，自动补齐 EPUB OPF 与漫画 `ComicInfo.xml` 元数据、清理冗余站点信息与内嵌广告页/水印。
- **书库管理**：对接 Kavita 支持书库检索、卷/话进度查询、触发扫描以及写入并锁定系列元数据与封面。

## 环境要求

- **Agent Harness**：Hermes（Linux）。
- **Python**：3.10+，安装依赖：`pip install -r requirements.txt`（或使用 `uv` 等虚拟环境安装）。
- **服务端**：Kavita（建议开启书库的 `Enable Metadata` 以读取漫画内嵌 `ComicInfo.xml`）。

## 环境变量

| 环境变量 | 必填 | 说明 |
|---|---|---|
| `NAS_EBOOK_SERVER_URL` | 是 | Kavita 服务地址，如 `http://192.168.1.10:5000` |
| `NAS_EBOOK_SERVER_API_KEY` | 是 | Kavita 用户 API Key（位于 User Settings → 3rd Party Clients / Manage Auth Keys） |
| `NAS_EBOOK_LIBRARY_ROOT` | 是 | 书库根目录（其下包含各分类子目录） |
| `NAS_EBOOK_GOOGLE_API_KEY` | 是 | Google Books API Key（用于常规图书与 ISBN 检索） |
| `NAS_EBOOK_BGM_API_KEY` | 否 | 可选，Bangumi Personal Access Token（提高限额并支持全量条目） |
| `NAS_EBOOK_COPYMANGA_DOMAIN` | 否 | 可选，自定义 CopyManga API 域名（域名轮换时覆盖默认值） |

## 分类与目录规范

在 Kavita 中为每个分类创建对应类型（`LibraryType`）的书库：

| 目录名 | Kavita 书库类型 | 适用内容 | 推荐格式 |
|---|---|---|---|
| `Books` | `Book` | 常规图书、社科/文学/技术书籍 | `.epub`、`.pdf` |
| `LightNovels` | `Light Novel` | 轻小说 | `.epub`、`.pdf` |
| `Manga` | `Manga` | 日漫、韩漫、国漫 | `.cbz`、`.cbr`、`.cb7`、`.epub` |
| `Comics` | `Comic` | 美漫、欧漫 | `.cbz`、`.cbr`、`.cb7`、`.pdf` |

目录结构示例：

```text
<NAS_EBOOK_LIBRARY_ROOT>/
├── Books/
│   └── 三体/
│       └── 三体.epub
├── LightNovels/
│   └── 无职转生/
│       └── 无职转生 - v01.epub
└── Manga/
    └── 葬送的芙莉莲/
        ├── 葬送的芙莉莲 - v01.cbz
        └── 葬送的芙莉莲 - v02.cbz
```

## 使用示例

- **图书下载**：「帮我找《三体》的 EPUB」
- **轻小说**：「下载《无职转生》第 14 卷轻小说」
- **漫画**：「下载《葬送的芙莉莲》漫画第 1 卷」
- **入库**：「帮我把这个 EPUB 入库」
- **书库查询**：「查一下书库里有没有《葬送的芙莉莲》，现在到第几卷了」
