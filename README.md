<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/banner-dark.svg?v=2">
    <img src="docs/banner-light.svg?v=2" alt="工程图纸文件管理系统 —— 本地图纸库：目录识别、秒级检索、版本对比、清册导出">
  </picture>
</p>
<p align="center">
  <a href="https://github.com/hxw-dream/drawing-manager/actions/workflows/ci.yml"><img src="https://github.com/hxw-dream/drawing-manager/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/hxw-dream/drawing-manager/releases"><img src="https://img.shields.io/github/v/release/hxw-dream/drawing-manager?include_prereleases&label=%E7%89%88%E6%9C%AC" alt="版本"></a>
  <img src="https://img.shields.io/badge/%E8%BF%90%E8%A1%8C%E6%96%B9%E5%BC%8F-%E5%AE%8C%E5%85%A8%E6%9C%AC%E5%9C%B0-blue" alt="完全本地">
</p>

# 工程图纸文件管理（drawing-manager）

本地网页应用：扫描本地图纸库，识别每册的 `-ML` 目录文件，建立可搜索索引，
定位文件所在文件夹，并按版本归类。**只读索引，绝不移动/修改图纸文件。**

## 约定

- 一册 = 一个文件夹，文件夹内有一个 `-ML` 后缀的目录文件（如 `F10001-D0401-ML.pdf`）
- 目录文件支持 PDF 与 DWG/DXF：
  - 带文字层的 PDF 直接提取；扫描件走本地 OCR（RapidOCR，离线，300 DPI）
  - DWG/DXF 调用 ODA File Converter 转 DXF 后提取矢量文字（无 OCR 误差），
    默认自动查找常见安装路径，也可用环境变量 `ODA_CONVERTER` 指定 exe
- 整册版本：同卷册号多文件夹（文件夹名含日期/修订标记，如 `…-2024.5.7-改明敷`）
- 单图版本：文件名 `图号-日期修改说明.pdf`，如 `…-03-2025.3.9桥架定位变化-模型.pdf`
- 图纸清册导出（Excel）：每册一行按图册号升序，类别合并块 + 逐张明细 + 分类统计

## 分发给别人用（绿色版打包）

双击 `build.bat`：自动用 PyInstaller 打成 onedir 文件夹并压缩为
`dist\drawing-manager-v2.8.0.zip`，同时生成同名解压目录。
两份产物来自同一次构建，每个文件的 SHA-256 记录在 `release-manifest.json`，打包脚本会核对 ZIP 和目录以及静态文件与源码是否一致。
重复构建同一版本前，先将已有同名产物移走保存；脚本不会覆盖它们。
当前版本为 `v2.8.0`，旧版本产物保留为历史版本。也可从 [GitHub Releases 下载 v2.8.0 绿色版](https://github.com/hxw-dream/drawing-manager/releases/download/v2.8.0/drawing-manager-v2.8.0.zip)。发给同事后：

1. 解压到任意位置（U 盘也行）
2. 双击 `DrawingManager.exe` —— 无窗口，自动在浏览器打开页面（`http://127.0.0.1:8000`）
3. 索引库建在 exe 旁的 `data\` 文件夹，整个文件夹可整体搬走
4. 停止服务：双击文件夹里的 `停止服务.bat`（或关机）

无需安装 Python 和任何依赖。DWG 目录识别需要对方另装
[ODA File Converter](https://www.opendesign.com/guestfiles/oda_file_converter)（免费），
没装不影响 PDF 目录功能。

## 开发模式启动

双击 `run.bat`（需先按 requirements.txt 建好 .venv），或：

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

访问 http://127.0.0.1:8000 。仅监听本机。

## 使用

1. 顶部输入图纸根目录 → 「扫描入库」（可随时重扫，增量更新）
2. 搜索页的「图纸库」默认覆盖当前项目下的全部图纸库，选中一个库即可限定来源。
3. 「搜索精度」默认是图纸，按图号、图名和文件名查询。也可选择图册，按册级信息查询。
4. 输入关键字搜索。切换图纸库或搜索精度会自动重查。图纸结果按图号分组，优先显示中文图名，可打开文件或展开来源路径。
5. 点击「查看整册」可浏览整册目录，并定位当前搜索图号；点击目录行中的文件名可直接打开对应图纸。

侧栏可切换浅色、深色或跟随系统主题；「运行信息」显示程序版本、索引册数以及程序和索引位置。
「册列表」的已移除记录可恢复；确认「删除记录」后只保留扫描跳过该路径所需的信息，磁盘图纸不会被删除。

图纸库暂时掉线或无权限时保留已有索引。仅在完整重扫一个可访问的根目录后，
清理该来源下确认已删除的子册；查看列表、搜索和清册不会自动删除索引。

### 特殊版式或识别失败时补录目录

在「册列表」进入图纸库，点击对应册的「补录 / 修正目录」。可以修正册名，
新增、修改或删除目录行（序号、图号、图名、版本、页码、备注），并展开查看本册文件名和识别原文。
图号必填且同册不能重复；全角字符会归一化。目录行全部删除后，也可保存空目录。

保存后立即重建文件关联，搜索、版本浏览和 Excel 清册使用修正后的值。
人工目录独立保存在本地索引库，重扫、目录文件变化以及索引移除后恢复均会保留，
不会改动 PDF/DWG 等原始文件。需要采用新的 ML 目录时，重新打开编辑器并点击「恢复自动识别」。
恢复时若目录不可读或识别报错，会保留人工目录；自动识别成功但没有条目时会恢复为空目录。
同一册在编辑期间被扫描或再次修改，保存会提示重新打开编辑器，防止覆盖新值。

v2.5.1 修复了双语表头把上方工程名误当成册名的问题；升级后重扫一次，旧解析缓存会自动更新。
人工修正的册名仍保留，需要重新采用识别结果时点击「恢复自动识别」。

v2.6.2 保留完整括号册号，例如 `D0905` 与 `D0905(1)`、`D0906(1)` 与 `D0906(2)` 分别显示；全角括号按半角处理。启动时自动修复旧索引中被截断、缺失或误取工程号的册号，无需重新导入，人工册名及目录保留。

v2.6.2 启动时也会检查旧索引中已保存的错误册名，依据已有识别原文恢复册名，并先备份到 `data/backups/`。
此过程只更新能够确认的册级信息，不重扫目录、不改变图纸条目和文件关联，也不覆盖人工修正。

## 数据位置

- 索引库：`data/index.db`（SQLite）
- 上次扫描根目录：`data/config.json`

## 开发检查

在虚拟环境中安装开发依赖和测试浏览器，再运行回归测试：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m pytest tests -q
.\.venv\Scripts\python.exe -m ruff check app tests tools/build_release.py
```

测试样例为合成图纸目录，不包含用户原图；文字层 PDF 测试还验证直接提取时不会调用 OCR。
浏览器测试覆盖人工目录编辑、恢复操作、项目切换及搜索请求乱序。已安装 Chromium 时，
也可用 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` 指定浏览器路径。
