---
name: nas-ebook-manager
description: 用于 NAS 电子书、轻小说与漫画的资源搜索下载、元数据刮削、规范入库及书库管理
version: 1.0.0
author: Hyun
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [nas, ebook, manga, light-novel, epub, cbz, metadata]
    related_skills: []
    config:
      - key: nas_ebook.link.method
        description: File linking method
        default: "hardlink"
        prompt: "File linking method: hardlink or symlink"
      - key: nas_ebook.metadata.language
        description: Metadata language
        default: "zh-CN"
        prompt: Metadata language
required_environment_variables:
  - name: NAS_EBOOK_SERVER_URL
    prompt: E-book server base URL
    required_for: E-book library API access
  - name: NAS_EBOOK_SERVER_API_KEY
    prompt: E-book server API key
    required_for: E-book server authentication and library scanning
  - name: NAS_EBOOK_LIBRARY_ROOT
    prompt: E-book library root mounted for the agent
    required_for: Linking and writing ingested books into the library
  - name: NAS_EBOOK_GOOGLE_API_KEY
    prompt: Google Books API key
    required_for: Searching and fetching general book metadata
---
# NAS 电子书管理

## 核心原则

每次执行前读取 Hermes 注入的 `nas_ebook.*` 配置，有传入值时直接使用传入值。

入库目录由脚本按类别解析；面向用户只报告当前结果或当前需要的操作。

处理新的电子书、轻小说或漫画目标时，先按 `metadata.md` 确认唯一作品，再按 `categories.md` 确定类别。查询已有书库内容或触发扫描可直接调用 `library.py`。

出现异常、歧义、冲突或需要人工介入时，立即停止并询问用户：
- 所需配置或凭据缺失
- 站点需要登录、验证码、多因素认证或人工交互
- 无法唯一确定目标作品、卷/话编号或格式转换方式
- 脚本返回失败或目标文件已存在且需确认覆盖

## 任务路由

按用户意图选择入口 SOP，路径前缀均为 `${HERMES_SKILL_DIR}/references/`：

| 用户意图 | 入口 SOP |
|---|---|
| 找书、搜索并下载电子书/轻小说/漫画 | `search-sop.md` |
| 刮削元数据、整理格式并入库 | `ingest-sop.md` |
| 查看书库、搜索已入库作品、触发扫描或刷新元数据 | `library-sop.md` |

执行前读完入口 SOP，并按依赖顺序读取当前阶段需要的支撑参考：

- 作品确认与元数据检索：`metadata.md`
- 分类、支持格式与目录命名：`categories.md`

## 脚本职责

- `scripts/metadata.py`：检索和获取 Bangumi、Google Books 元数据；
- `scripts/ingest.py`：按规范硬链接/软链接入库（支持散图打包 `.cbz` 及按需写入内嵌元数据）；
- `scripts/library.py`：调用电子书库 API 查询书库与作品、触发扫描、写入系列元数据与封面。
