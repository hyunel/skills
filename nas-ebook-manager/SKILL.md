---
name: nas-ebook-manager
description: 找电子书、轻小说与漫画（含镜像站、直连源与 BT 单行本）、下载、品质清理、元数据刮削、入库及书库管理。用户搜索、下载或整理电子书/轻小说/漫画时使用。
version: 1.0.0
author: Hyun
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [nas, ebook, manga, light-novel, epub, cbz, metadata]
    related_skills: [nas-downloader]
    config:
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
    prompt: E-book library root
    required_for: Saving downloaded books directly into the library
  - name: NAS_EBOOK_GOOGLE_API_KEY
    prompt: Google Books API key
    required_for: Searching and fetching general book metadata
---
# NAS 电子书管理

## 核心原则

每次执行前读取 Hermes 注入的 `nas_ebook.*` 配置，有传入值时直接使用传入值。

面向用户只报告当前结果或当前需要的操作。

处理新的电子书、轻小说或漫画目标时，先按 `metadata.md` 确认唯一作品，再按 `categories.md` 确定类别。查询已有书库内容、触发扫描或同步元数据可直接调用 `library.py`。

出现异常、歧义、冲突或需要人工介入时，立即停止并询问用户：
- 所需配置或凭据缺失
- 站点需要登录、验证码、多因素认证或人工交互
- 无法唯一确定目标作品、卷/话编号或格式转换方式
- 脚本返回失败或目标文件已存在且需确认覆盖

## 任务路由

按用户意图选择入口 SOP，路径前缀均为 `${HERMES_SKILL_DIR}/references/`：

| 用户意图 | 入口 SOP |
|---|---|
| 找书、搜索或下载电子书/轻小说/漫画 | `search-sop.md` |
| 电子书/漫画入库、查看书库、搜索已入库作品、触发扫描、写入或刷新元数据 | `library-sop.md` |

执行前读完入口 SOP，并按依赖顺序读取当前阶段需要的支撑参考：

- 作品确认与元数据检索：`metadata.md`
- 分类、支持格式与目录命名：`categories.md`

## 脚本职责

- `scripts/metadata.py`：检索和获取 Bangumi、Google Books 元数据；
- `scripts/download.py`：搜索在线漫画站（CopyManga、GoDa、MangaDex、WeebCentral），列出可下载卷/话并抓取图片打包为 `.cbz`；
- `scripts/library.py`：导入电子书/漫画文件入库，以及调用电子书库 API 查询书库与作品、触发扫描、写入并锁定系列元数据与封面。
