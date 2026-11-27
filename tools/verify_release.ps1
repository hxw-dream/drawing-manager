param([string]$Version = '2.7.0')
$ErrorActionPreference = 'Stop'
$taskRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$taskPython = Join-Path $taskRoot '.venv\Scripts\python.exe'
$taskZip = Join-Path $taskRoot "dist\drawing-manager-v$Version.zip"
$taskTemp = Join-Path $taskRoot ('.release-smoke-' + [guid]::NewGuid().ToString('N'))
$taskProcess = $null
$secondProcess = $null

# 检查端口，避免把其他已运行的服务当作这次测试结果。
$probe = [System.Net.Sockets.TcpClient]::new()
try {
    try { $probe.Connect('127.0.0.1', 8000) } catch [System.Net.Sockets.SocketException] { }
    if ($probe.Connected) { throw '8000 端口已有服务，请先停止该服务再验证绿色版。' }
} finally { $probe.Dispose() }

try {
    New-Item -ItemType Directory -Path $taskTemp | Out-Null
    $prepare = @'
import sys, zipfile, hashlib, json, shutil
from pathlib import Path
import pefile
from tests.test_text_pdf import text_page, write_text_pdf
target, archive = map(Path, sys.argv[1:])
package = target / 'package'
with zipfile.ZipFile(archive) as zf:
    zf.extractall(package)
manifest = json.loads((package / 'release-manifest.json').read_text(encoding='utf-8'))
for name, expected in manifest['files_sha256'].items():
    assert hashlib.sha256((package / name).read_bytes()).hexdigest() == expected, name
assert pefile.PE(str(package / 'DrawingManager.exe')).OPTIONAL_HEADER.Subsystem == 2
text = target / 'library' / 'D0401-text'
ocr = target / 'library' / 'D0402-ocr'
text.mkdir(parents=True)
ocr.mkdir(parents=True)
write_text_pdf(text / 'F10001-D0401-ML.pdf', [text_page()])
shutil.copy2(Path('tests/fixtures/ml-demo-lighting-scanned.pdf'), ocr / 'F10001-D0401-ML.pdf')
for folder in (text, ocr):
    for number in (1, 2, 3):
        (folder / f'F10001-D0401-0{number}.pdf').write_bytes(b'drawing')
# 打包版必须实际迁移一个旧错误，不能只验证全新索引。
from app import db
db.DATA_DIR = package / 'data'
db.DB_PATH = db.DATA_DIR / 'index.db'
with db.connect() as conn:
    conn.execute('''INSERT INTO volumes(folder_path,folder_name,title,project,parse_method,
                   ml_file,ml_raw_text,scanned_at) VALUES(?,?,?,?,?,?,?,?)''',
                 (str(target / 'legacy'), 'D9999 REV.00 升级册名验证', 'DEMO PROJECT',
                  'DEMO PROJECT', 'ocr', 'demo-ML.pdf',
                  'DEMO PROJECT\nPROJECT\nVOLUME\n升级册名验证\nNAME\nUPGRADE TEST CATALOG', 1))
    for code, folder in [('D9905', 'D9905 REV.00 【接线】'),
                         ('D9905', 'F11701S-D9905(1)【流程版CAD】'),
                         ('D9906', 'D9906(1)【接线】'),
                         (None, 'D9906(2)\u00a0REV.00\u00a0SCHEMATIC')]:
        conn.execute('''INSERT INTO volumes(folder_path,folder_name,code,title,parse_method,
                       ml_file,scanned_at) VALUES(?,?,?,?,?,?,?)''',
                     (str(target / folder), folder, code, '册号升级验证', 'manual', 'demo-ML.pdf', 1))
print('ZIP manifest and GUI subsystem verified')
'@
    Push-Location -LiteralPath $taskRoot
    try { & $taskPython -c $prepare $taskTemp $taskZip } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw '测试包准备失败' }
    $taskPackage = Join-Path $taskTemp 'package'
    $taskExe = Join-Path $taskPackage 'DrawingManager.exe'
    $taskProcess = Start-Process -FilePath $taskExe -WorkingDirectory $taskPackage -WindowStyle Hidden -PassThru
    $ready = $false
    $deadline = [DateTime]::UtcNow.AddSeconds(45)
    while ([DateTime]::UtcNow -lt $deadline) {
        if ($taskProcess.HasExited) { throw '绿色版启动后退出，请检查测试目录的 crash.log' }
        try {
            $result = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/version' -TimeoutSec 2
            if ($result.version -eq $Version) { $ready = $true; break }
        } catch { }
        Start-Sleep -Milliseconds 250
    }
    if (-not $ready) { throw '绿色版启动超时' }
    $legacy = Invoke-RestMethod 'http://127.0.0.1:8000/api/volumes'
    if ($legacy.Count -ne 5 -or '升级册名验证' -notin $legacy.title) { throw '旧索引启动迁移失败' }
    foreach ($expectedCode in @('D9905','D9905(1)','D9906(1)','D9906(2)')) {
        if ($expectedCode -notin $legacy.code) { throw "旧索引完整册号迁移失败: $expectedCode" }
    }
    $migrationBackups = @(Get-ChildItem -LiteralPath (Join-Path $taskPackage 'data\backups') -Filter 'index-before-title-migration-*.db')
    if ($migrationBackups.Count -ne 1) { throw '迁移前未生成数据库备份' }
    $codeBackups = @(Get-ChildItem -LiteralPath (Join-Path $taskPackage 'data\backups') -Filter 'index-before-code-migration-*.db')
    if ($codeBackups.Count -ne 1) { throw '册号迁移前未生成数据库备份' }
    foreach ($legacyVolume in $legacy) {
        $legacyDelete = @{folder_path=$legacyVolume.folder_path} | ConvertTo-Json
        Invoke-RestMethod 'http://127.0.0.1:8000/api/volumes/delete' -Method Post -ContentType 'application/json; charset=utf-8' -Body $legacyDelete | Out-Null
    }
    $html = (Invoke-WebRequest 'http://127.0.0.1:8000/').Content
    if ($html -notmatch 'volumes.js\?v=12') { throw '服务返回的首页不是最新版本' }
    if ($html -notmatch 'id="searchScope"') { throw '服务未加载搜索精度选择' }
    if ([version]$Version -ge [version]'2.7.0' -and $html -notmatch 'id="searchLibrary"') {
        throw '服务未加载图纸库选择'
    }
    $secondProcess = Start-Process -FilePath $taskExe -WorkingDirectory $taskPackage -WindowStyle Hidden -PassThru
    if (-not $secondProcess.WaitForExit(10000)) { throw '单实例检测失败，第二次启动未退出' }
    $scanBody = @{root=(Join-Path $taskTemp 'library')} | ConvertTo-Json
    Invoke-RestMethod 'http://127.0.0.1:8000/api/scan' -Method Post -ContentType 'application/json; charset=utf-8' -Body $scanBody | Out-Null
    $deadline = [DateTime]::UtcNow.AddSeconds(180)
    do {
        Start-Sleep -Milliseconds 500
        $status = Invoke-RestMethod 'http://127.0.0.1:8000/api/scan/status'
    } while ($status.running -and [DateTime]::UtcNow -lt $deadline)
    if ($status.running -or $status.error -or $status.report.ok -ne 2) { throw '绿色版文字 PDF / OCR 扫描失败' }
    $volumes = Invoke-RestMethod 'http://127.0.0.1:8000/api/volumes'
    if ('text' -notin $volumes.parse_method -or 'ocr' -notin $volumes.parse_method) { throw '缺少文字或 OCR 识别结果' }
    $textVolume = $volumes | Where-Object parse_method -eq 'text'
    $ocrVolume = $volumes | Where-Object parse_method -eq 'ocr'
    if ($textVolume.title -ne 'Lighting drawings' -or $ocrVolume.title -ne '综合办公楼照明施工图') { throw '绿色版册名识别不正确' }
    $scopeVolumes = Invoke-RestMethod 'http://127.0.0.1:8000/api/search?q=Lighting%20drawings&scope=volumes'
    if ($scopeVolumes.volume_hits.Count -ne 1 -or $scopeVolumes.entry_groups.Count -ne 0 -or $scopeVolumes.loose_files.Count -ne 0) { throw '图册搜索范围错误' }
    $scopeDrawings = Invoke-RestMethod 'http://127.0.0.1:8000/api/search?q=UNIT%2012&scope=drawings'
    if ($scopeDrawings.entry_groups.Count -ne 1 -or $scopeDrawings.volume_hits.Count -ne 0) { throw '图纸搜索范围错误' }
    if ([version]$Version -ge [version]'2.7.0') {
        $libraries = Invoke-RestMethod 'http://127.0.0.1:8000/api/search/libraries'
        if ($libraries.Count -ne 1 -or $libraries[0].root -ne (Join-Path $taskTemp 'library')) {
            throw '图纸库列表与已导入根目录不符'
        }
        $root = [uri]::EscapeDataString($libraries[0].root)
        $filtered = Invoke-RestMethod "http://127.0.0.1:8000/api/search?q=UNIT%2012&scope=drawings&root=$root"
        $noHits = Invoke-RestMethod "http://127.0.0.1:8000/api/search?q=UNIT%2012&scope=drawings&root=$root-missing"
        if ($filtered.entry_groups.Count -ne 1 -or $noHits.entry_groups.Count -ne 0) { throw '按图纸库筛选错误' }
    }
    $editUrl = "http://127.0.0.1:8000/api/volumes/$($textVolume.id)"
    $detail = Invoke-RestMethod "$editUrl/entries"
    $body = @{title='人工照明册'; revision=$detail.revision; entries=@(
        @{drawing_no='F10001-D0401-02'; title='绿色版人工核对'; page='7'}
    )} | ConvertTo-Json -Depth 5
    Invoke-RestMethod "$editUrl/correction" -Method Post -ContentType 'application/json; charset=utf-8' -Body $body | Out-Null
    $query = [uri]::EscapeDataString('绿色版人工核对')
    $search = Invoke-RestMethod "http://127.0.0.1:8000/api/search?q=$query"
    if ($search.entry_groups.Count -ne 1 -or $search.entry_groups[0].versions[0].files.Count -ne 1) { throw '绿色版人工目录及文件匹配失败' }
    $export = Invoke-WebRequest 'http://127.0.0.1:8000/api/inventory/export'
    if ($export.RawContentLength -lt 1000) { throw '绿色版 Excel 导出失败' }
    $listener = Get-NetTCPConnection -LocalPort 8000 -State Listen
    if ($listener.LocalAddress -ne '127.0.0.1' -or $listener.OwningProcess -ne $taskProcess.Id) { throw '测试服务监听地址或进程不符' }
    Write-Output "PASS v${Version}: ZIP hash / GUI startup / single instance / text PDF / local OCR / manual correction / search / Excel / loopback binding"
} catch {
    Write-Output "验证失败，临时目录: $taskTemp"
    throw
} finally {
    foreach ($ownedProcess in @($secondProcess, $taskProcess)) {
        if ($null -ne $ownedProcess -and -not $ownedProcess.HasExited) {
            Stop-Process -Id $ownedProcess.Id -Force
            $ownedProcess.WaitForExit(10000) | Out-Null
        }
    }
}
# 保留目录与日志供检查，由调用方确认结果后清理。
Write-Output "测试目录: $taskTemp"
