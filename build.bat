@echo off
chcp 65001 >nul
cd /d %~dp0
if not exist .venv\Scripts\python.exe (
  echo 未找到虚拟环境，请先按 README 初始化项目
  pause & exit /b 1
)
.venv\Scripts\python -m pip show pyinstaller >nul 2>&1 || .venv\Scripts\python -m pip install pyinstaller
.venv\Scripts\python tools\build_release.py || (echo 打包失败 & pause & exit /b 1)
echo.
echo 打包完成: dist\drawing-manager-v版本号.zip （解压给同事，双击 DrawingManager.exe 即用）
pause
