# 书库查询与元数据同步 SOP

用于查看书库列表、搜索已入库作品、查看卷/话清单、触发扫描以及同步系列元数据与封面。

## 命令

列出书库：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/library.py" libraries
```

搜索已入库作品：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/library.py" search \
  --query '<关键词>'
```

查看作品详情与已有卷/话：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/library.py" series \
  --id '<series_id>'
```

触发书库扫描（推荐按 `--library-id` 扫描；省略范围参数时扫描全部书库；更新已有文件内嵌元数据后追加 `--force`）：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/library.py" scan \
  --library-id '<library_id>'
```

也可按服务端路径局部扫描：`scan --folder '<server-folder-path>'`。

同步系列元数据与封面（支持在线源、本地 JSON 或本地封面图片）：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/library.py" apply-metadata \
  --series-id '<series_id>' \
  --meta-source '<bangumi|google>' \
  --meta-id '<id>'
```

可选传 `--meta-file '<meta.json>'`（如按 `metadata.md` 翻译简介后的本地 JSON）、`--language '<语言代码>'`（显式覆盖书籍正文阅读语言；省略时保留文件自带语言，缺失时回退元数据语言）或 `--cover '<image-path>'`。

刷新单个作品元数据与封面：

```bash
python3 "${HERMES_SKILL_DIR}/scripts/library.py" refresh \
  --library-id '<library_id>' \
  --series-id '<series_id>' \
  --force
```

## 书库作品展示

向用户列出书库搜索结果或作品信息时，按下方格式展示（项间空一行），缺失项省略：

```text
1. **<name>**（<format>｜书库：<library_name>）
   - 原名：<localized_name>
   - ID：`<series_id>`｜卷数：<卷数或范围>
```
