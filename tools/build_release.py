"""从同一次构建生成版本目录和 ZIP，并校验包内每个文件及静态源码。"""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import __version__  # noqa: E402


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build():
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    name = f"drawing-manager-v{__version__}"
    target = dist / name
    archive = dist / f"{name}.zip"
    if target.exists() or archive.exists():
        raise RuntimeError(f"版本产物已存在，请先保留或移走后重建: {target}")
    with tempfile.TemporaryDirectory(prefix=".release-", dir=dist) as stage:
        stage = Path(stage)
        subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm",
                        "--distpath", str(stage), str(ROOT / "drawing-manager.spec")],
                       cwd=ROOT, check=True)
        package = stage / "drawing-manager"
        shutil.copy2(ROOT / "stop_server.bat", package / "停止服务.bat")
        shutil.copy2(ROOT / "README.md", package / "使用说明.md")
        for source in (ROOT / "app" / "static").rglob("*"):
            if source.is_file():
                built = package / "_internal" / "app" / "static" / source.relative_to(ROOT / "app" / "static")
                if digest(source) != digest(built):
                    raise RuntimeError(f"构建内静态文件与源码不一致: {source.name}")
        hashes = {p.relative_to(package).as_posix(): digest(p)
                  for p in package.rglob("*") if p.is_file()}
        manifest = {"version": __version__, "files_sha256": hashes,
                    "source_sha256": {p.relative_to(ROOT).as_posix(): digest(p)
                                      for p in (ROOT / "app").rglob("*")
                                      if p.is_file() and "__pycache__" not in p.parts}}
        (package / "release-manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        zip_path = stage / f"{name}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for path in package.rglob("*"):
                if path.is_file():
                    zf.write(path, path.relative_to(package).as_posix())
        with zipfile.ZipFile(zip_path) as zf:
            for member in zf.namelist():
                if hashlib.sha256(zf.read(member)).hexdigest() != digest(package / member):
                    raise RuntimeError(f"ZIP 内容校验失败: {member}")
        package.rename(target)
        zip_path.rename(archive)
    print(f"已生成并校验: {target}\n{archive}")


if __name__ == "__main__":
    build()
