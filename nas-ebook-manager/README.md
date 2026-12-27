# nas-ebook-manager

面向 NAS 电子书库场景的自动化管理 Skill，配合 **Hermes** 与 **Kavita** 完成图书、轻小说与漫画的资源搜索下载、元数据刮削、规范入库及书库管理。

## 核心能力

- **资源搜索与下载**：常规图书动态查询 `open-slum.org/status.json` 选取可用镜像由 Agent 访问下载；轻小说与漫画支持 Nyaa、动漫花园及可用电子书镜像。
- **多源元数据刮削**：聚合查询 **Bangumi**（漫画/轻小说/小说）与 **Google Books**（常规图书/技术书/ISBN），输出统一元数据并支持交互确认。
- **规范入库与元数据嵌入**：
  - 默认以硬链接或软链接入库，保留源文件继续做种并节省空间。
  - 散装图片目录自动打包为 `.cbz` 并写入符合规范的 `ComicInfo.xml`（含日漫右翻 `YesAndRightToLeft`、`LocalizedSeries` 等）。
  - 支持通过 `--embed` 生成内嵌 OPF（Dublin Core 与 `calibre:series` / `calibre:series_index`）的 `.epub` 或内嵌 `ComicInfo.xml` 的 `.cbz`。
- **书库 API 集成**：基于 Kavita API 支持列库、搜书、查看卷/话进度、按库或目录触发扫描、写入并锁定系列元数据与封面以及刷新元数据。

## 环境要求

- **Agent Harness**：Hermes（Linux）。
- **Python**：3.10+，仅依赖标准库。
- **服务端**：Kavita（建议开启书库的 `Enable Metadata` 以读取嵌入式元数据）。

## 环境变量

| 环境变量 | 必填 | 说明 |
|---|---|---|
| `NAS_EBOOK_SERVER_URL` | 是 | Kavita 服务地址，如 `http://192.168.1.10:5000` |
| `NAS_EBOOK_SERVER_API_KEY` | 是 | Kavita 用户 API Key（位于 User Settings → 3rd Party Clients / Manage Auth Keys） |
| `NAS_EBOOK_LIBRARY_ROOT` | 是 | Agent 侧挂载的书库根目录（其下包含各分类子目录） |
| `NAS_EBOOK_GOOGLE_API_KEY` | 是 | Google Books API Key（用于常规图书与 ISBN 检索） |
| `NAS_EBOOK_BGM_API_KEY` | 否 | 可选，Bangumi Personal Access Token（提高限额并支持全量条目） |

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
│       ├── 三体 - v01.epub
│       └── 三体 - v02.epub
├── LightNovels/
│   └── 无职转生/
│       └── 无职转生 - v01.epub
└── Manga/
    └── 葬送的芙莉莲/
        ├── 葬送的芙莉莲 - v01.cbz
        └── 葬送的芙莉莲 - v02.cbz
```

## 使用示例

- **搜书入库**：「帮我找《三体》的 EPUB，下载并入库」
- **轻小说追卷**：「找一下《无职转生》第 15 卷 EPUB，刮削后入库」
- **漫画整理**：「把 `/tmp/frieren-v01` 里的漫画图片打包入库并触发扫描」
- **书库查询**：「查一下书库里有没有《葬送的芙莉莲》，现在到第几卷了」
