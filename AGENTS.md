# AGENTS.md

本文件供 AI 编码代理快速了解本工作区。2026-10-24 已同步 v2.6.2 的完整册号及旧索引迁移；项目发生较大变更时应同步更新本文件。

## 工作区概览

当前工作区 `C:\Users\28376\CodexProjects\Drawing manger\` 本身就是项目根目录（没有额外的 `drawing-manager/` 子目录）：

- **drawing-manager**：工程图纸文件管理系统，本地网页应用。Git 仓库，远端为 GitHub 私有仓 `hxw-dream/drawing-manager`，主分支 `main`。

## 项目目标

扫描本地图纸库，识别每册图纸的 `-ML` 目录文件（PDF/DWG），解析出图号目录建立可搜索索引，支持按版本归类、册列表浏览、版本对比和图纸清册 Excel 导出。三条硬性原则：

1. **只读索引**——绝不移动/修改用户的图纸文件；
2. **完全本地**——服务仅监听 `127.0.0.1:8000`，全程离线（OCR 也是本地模型）；
3. **图纸保密**——用户明确关心，任何调试产物不得上传外部服务。

## 技术栈

| 层 | 选型 |
|---|---|
| 后端 | Python 3.12、FastAPI、Uvicorn、SQLite（WAL 模式，库文件 `data/index.db`） |
| PDF 解析 | pdfplumber（文字层直提）；pypdfium2 渲染 300 DPI + RapidOCR（onnxruntime，本地 OCR）处理扫描件 |
| DWG 解析 | ODA File Converter 转 DXF 后提取 TEXT/MTEXT 矢量文字（零 OCR 误差；exe 路径可用环境变量 `ODA_CONVERTER` 覆盖） |
| 前端 | 原生 HTML/CSS/JS，无框架、无构建步骤；hash 路由单页六视图；GitHub Primer 风格浅色/深色双主题 |
| Excel 导出 | openpyxl |
| 测试 / 质量 | pytest + httpx（TestClient）、ruff（配置见 `ruff.toml`，line-length 100、target py312）、GitHub Actions CI |
| 打包 | PyInstaller onedir 绿色版（入口 `launcher.py`，配置 `drawing-manager.spec`） |

## 目录结构

```
drawing-manager/
├── app/                    # 后端包：扫描/解析、搜索/导出与旧索引升级
│   ├── main.py             # FastAPI 入口：全部 API 路由、Host 白名单中间件、静态托管
│   ├── db.py               # SQLite schema 与连接；data/ 目录定位（打包态跟随 exe）
│   ├── index_migrations.py # 启动时备份并修复旧索引册名，只更新已确认的册级元数据与完整册号
│   ├── scanner.py          # 递归扫描识别册、文件夹名解析、增量缓存 parse_cache、文件↔条目匹配
│   ├── parser_ml.py        # ML 目录解析三管道（文字层 PDF / OCR / DWG-DXF）与表格行解析引擎
│   ├── dwg.py              # ODA File Converter 调用与 DXF 实体提取
│   ├── versioning.py       # 图号归一化（NFKC 全角→半角）、版本后缀解析、版本聚类排序
│   ├── inventory.py        # 图纸清册聚合（类别关键词归类）与 ZX 样式 Excel 生成
│   └── static/             # 前端：index.html 单页 + common.js（侧边栏/主题/项目选择器注入）
│                           # + app.js/volumes.js/versions.js/inventory.js/projects.js + style.css
├── tests/                  # pytest：临时库夹具；合成扫描件/文字 PDF；Playwright 浏览器测试
├── tools/build_release.py  # 单次构建生成版本目录/ZIP，核对静态源码和逐文件 SHA-256
├── tools/verify_release.ps1 # ZIP 临时副本的无控制台启动、OCR 和人工目录实测
├── data/                   # 运行时产物（index.db、config.json），不进 git
├── build.bat / run.bat / stop_server.bat   # 打包 / 开发启动 / 停服务（杀 8000 端口）
├── launcher.py             # 打包入口：自动开浏览器、单实例端口检测、崩溃写 crash.log
├── make_test_dwg.py        # 手工构造 DXF→ODA 转 DWG，生成测试用 DWG 目录文件
├── requirements.txt        # fastapi uvicorn[standard] pdfplumber pypdfium2 rapidocr-onnxruntime numpy pillow openpyxl
├── requirements-dev.txt    # pytest httpx ruff
├── ruff.toml / .github/workflows/ci.yml / CHANGELOG.md / drawing-manager.spec
└── dist/                   # 打包产物（drawing-manager-v2.6.2/ 与同名 ZIP），不进 git
```

## 关键业务约定

- **一册 = 一个文件夹**，文件夹内有一个 `-ML` 后缀的目录文件（按 `-_ ` 切分出现 `ML`/`MULU` 段即认定，如 `F11701S-D1420-ML.pdf`）。同册 PDF 与 DWG 目录文件并存时**优先识别 PDF**。
- **文件夹命名**：`{卷册号}【{册名}】-{日期}-{修订标记}`，如 `D1420【取水系统照明施工图】-2024.5.7-改明敷`；括号编号属于完整图册号，`D0902`、`D0902(1)`、`D0902(2)` 是不同册，不能去掉括号归并；全角括号统一为半角，工程号前缀排除。
- **整册版本** = 同卷册号多个文件夹（日期/修订标记区分）；**单图版本** = 文件名后缀 `{图号}-{日期}{修改说明}.pdf`。
- **册名以 ML 目录识别出的为准**，文件夹名【】只是后备。
- 双语册名只能在 `VOLUME NAME` 所在行/单元格内取值；单独 `NAME` 必须与上方 `VOLUME` 配对，不能选到工程名称。无【】时也支持 `D0920(2) REV.00 册名`，NBSP 按空格处理。
- 解析缓存指纹包含 `header-v3:`，表头规则升级会令 PDF/OCR/DWG/DXF 旧缓存失效。
- 旧库首次启动由 `index_migrations.py` 检查已保存的错误册名；有原文依据才修复，先备份到 `data/backups/`，保护人工结果且不改 entries/files。升级不能仅验证数据复制一致，还必须验证旧错误已被纠正。册号迁移另备份 `index-before-code-migration-*.db`，保留人工册名和 entries/files，不依赖原文件在线。
- **搜索规则**：每个关键字都必须命中；中文拆单字、字词不必连续（"取水照明"要命中不连续词）；命中按自身字段 > 册级字段加权排序；空白关键字直接返回空。
- **搜索精度**：前端选择 `drawings`（默认，按图号/图名/文件名）或 `volumes`（按册级信息，不按 ML 全文）；`dm_search_scope` 记住选择。`/api/search` 省略 scope 时保留历史 `all` 行为；缓存身份和请求序号同时包含范围检查。
- **图纸库搜索**：`/api/search/libraries` 列出当前项目内已索引的导入根目录和自定义库名；`/api/search` 可按 `root` 精确限定来源，省略时搜索当前项目全部库。切换项目后默认搜索该项目的全部库。
- **项目隔离**：导入根目录 → 项目（`folder_projects` 表）；默认项目（id=1）持有未映射来源的册，SQL 过滤逻辑见 `db.project_filter()`；清册可按项目或全部（project=0）导出。
- **清册导出为 ZX 格式**：每个导入文件夹一张工作表，每册一行、图册号自然升序、相邻同类合并块、留"已完成/已核对/备注"空列；另有"图纸明细"与"分类统计"表。类别关键词表在 `app/inventory.py` 的 `CATEGORIES`（顺序即优先级）。
- 完整重扫后只清理当前来源下确认已消失的子册；离线/权限失败保留索引，读取接口不清理。手动删除的册进 `ignored_volumes` 表（重扫跳过、可恢复）。删除移除记录后只留跳过路径，列表和恢复接口仅处理 `record_deleted=0` 的记录。
- 人工目录：`manual_corrections` 按 `folder_path` 独立保存整册目录与册名，重扫和移除后恢复均保留；在单册提交事务内读取，避免覆盖解析期间保存的修正。`parse_method=manual` 表示人工结果，文件关联不做 OCR 图号愈合。
- 人工修正接口的 `revision` 来自 `scanned_at`，过期保存会拒绝。恢复自动识别仅在文件读取/解析完成后，与整册替换在同一事务中删除人工记录。

## 开发与验证

```powershell
# 开发启动（或双击 run.bat，自动开浏览器）
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 测试与 lint（CI 同款命令，push main/PR 自动跑）
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m pytest tests -q  # OCR 黄金用例较慢，项数以实际收集为准
.\.venv\Scripts\python.exe -m ruff check app tests tools/build_release.py

# 打包绿色版（或双击 build.bat），同名版本产物已存在时先移走保存
.\.venv\Scripts\python.exe tools/build_release.py
```

- 前端改动需递增 HTML 里的 `?v=N` 查询参数防缓存。
- 版本发布遵循 Keep a Changelog + 语义化版本，写入 `CHANGELOG.md`；当前本地版本 **v2.8.0**（2026-11-27），版本号源为 `app/__init__.py`；GitHub 发布状态需另查。

## 已知坑（踩过的，勿重蹈）

- **FastAPI TestClient 必须显式 `base_url="http://127.0.0.1"`**——默认 Host 是 `testserver`，会被自家 Host 白名单中间件 403。
- Windows 中文环境：所有文件读写显式 UTF-8（config.json 曾因 GBK 踩坑，读侧已兼容）；bash 写中文文件名会乱码，打包/发版相关操作用 PowerShell。
- 打包版（console=False）stdout/stderr 为 None 会崩 uvicorn 日志，`launcher.py` 已重定向到 `service.log`；验证打包版必须无控制台启动（`Start-Process`），bash `&` 后台继承句柄会造成假阴性。
- 缓存命中分支必须补齐调用方用到的全部字段（曾漏 `parse_status` 导致 `scan_volume` KeyError）。
- 文件↔条目匹配必须**先精确后包含**（否则 X-1 条目靠包含错抢 X-12.pdf）。
- 前端各视图脚本是 IIFE，common.js 动态注入元素的绑定要推迟到 DOMContentLoaded。
- 前端 UI 自动化验证：后台标签页会冻结 CSS 过渡造成假象（断言前注入 `*{transition:none!important}`）。

## 代码风格

- 注释和日志用中文，标识符用英文；docstring 说明模块职责与关键决策（为什么这么做）。
- ruff 规则：`E, W, F, I, B, UP`，忽略 E501/B008（FastAPI 依赖注入惯用法），import 排序 first-party 为 `app`。
- 测试用合成 ML 文件做黄金用例（`tests/fixtures/` 三份：扫描件 / 双语表头 / 全角括号图号）；文字 PDF 动态生成，修复 bug 时须带行为回归用例。
