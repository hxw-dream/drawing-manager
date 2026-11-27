"""真实本地服务 + 浏览器：人工目录保存、重扫、恢复识别完整流程。"""
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

import pytest
from playwright.sync_api import expect

from tests.conftest import ROOT
from tests.test_text_pdf import text_page, write_text_pdf


@pytest.fixture()
def live_catalog(tmp_path, request):
    library = tmp_path / "library"
    folder = library / "D0401【照明册】"
    folder.mkdir(parents=True)
    write_text_pdf(folder / "F10001-D0401-ML.pdf", [text_page()])
    (folder / "F10001-D0401-02.pdf").write_bytes(b"drawing")
    libraries = [library]
    if getattr(request, "param", None) == "two libraries":
        (folder / "F10001-D0401-01.pdf").write_bytes(b"drawing")
        thermal = tmp_path / "热控图纸 & 资料"
        folder = thermal / "D0401【照明册】"
        folder.mkdir(parents=True)
        write_text_pdf(folder / "F10001-D0401-ML.pdf", [text_page()])
        (folder / "Lighting 设备清单.pdf").write_bytes(b"drawing")
        libraries.append(thermal)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    script = """
import sys
from pathlib import Path
from app import db, main, scanner
import uvicorn
db.DATA_DIR = Path(sys.argv[1])
db.DB_PATH = db.DATA_DIR / 'index.db'
main.CONFIG_PATH = db.DATA_DIR / 'config.json'
for root in sys.argv[3:]:
    scanner.scan_root(root, log=lambda _: None)
uvicorn.run(main.app, host='127.0.0.1', port=int(sys.argv[2]), log_level='warning')
"""
    base = f"http://127.0.0.1:{port}"
    with (tmp_path / "server.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, "-c", script, str(tmp_path / "data"), str(port), *map(str, libraries)],
            cwd=ROOT, stdout=log, stderr=log,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                try:
                    with urlopen(base + "/api/version", timeout=1):
                        break
                except OSError:
                    if process.poll() is not None:
                        raise AssertionError((tmp_path / "server.log").read_text(encoding="utf-8")) from None
                    time.sleep(0.1)
            else:
                raise AssertionError("测试服务启动超时")
            yield base, library
        finally:
            process.terminate()
            process.wait(timeout=10)


def test_edit_rescan_and_restore_with_real_server(page, live_catalog, tmp_path):
    base, library = live_catalog
    page.goto(base + "/#volumes")
    page.locator(".volcard").click()
    page.locator(".vol-edit").click()
    page.locator("#entry-volume-title").fill("人工照明册")
    page.locator('[data-field="drawing_no"]').fill("F10001-D0401-02")
    page.locator('[data-field="title"]').fill("12号泵照明 220V")
    page.locator('[data-field="remark"]').fill("人工核对")
    page.add_style_tag(content="*{transition:none!important}")
    page.screenshot(path=str(tmp_path / "editor-light.png"))
    page.evaluate("document.documentElement.classList.add('dark')")
    page.screenshot(path=str(tmp_path / "editor-dark.png"))
    page.locator("#entry-save").click()
    expect(page.locator("dialog")).to_have_count(0)
    expect(page.locator("#vol-results")).to_contain_text("人工照明册")
    hits = page.request.get(base + "/api/search?q=12号泵照明").json()["entry_groups"]
    assert hits[0]["versions"][0]["files"][0]["filename"] == "F10001-D0401-02.pdf"
    assert page.request.post(base + "/api/scan", data={"root": str(library)}).ok
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        status = page.request.get(base + "/api/scan/status").json()
        if not status["running"]:
            assert not status["error"]
            break
        page.wait_for_timeout(50)
    else:
        raise AssertionError("测试重扫超时")
    page.reload()
    page.locator(".volcard").click()
    expect(page.locator("#vol-results")).to_contain_text("已人工修正")
    page.locator(".vol-edit").click()
    expect(page.locator('[data-field="title"]')).to_have_value("12号泵照明 220V")
    page.on("dialog", lambda dialog: dialog.accept())
    page.locator("#entry-reset").click()
    expect(page.locator("dialog")).to_have_count(0)
    expect(page.locator("#vol-results")).to_contain_text("Lighting drawings")
    expect(page.locator("#vol-results")).not_to_contain_text("已人工修正")


def test_search_scope_with_real_server(page, live_catalog, tmp_path):
    base, _ = live_catalog
    page.goto(base)
    page.locator('#q').fill('Lighting')
    page.locator('#q').press('Enter')
    expect(page.locator('#results')).to_contain_text('图纸条目')
    expect(page.locator('#results')).not_to_contain_text('匹配图册')
    page.locator('#searchScope').select_option('volumes')
    expect(page.locator('#results')).to_contain_text('匹配图册')
    expect(page.locator('#results')).to_contain_text('Lighting drawings')
    expect(page.locator('#results')).not_to_contain_text('图纸条目')
    page.add_style_tag(content='*{transition:none!important}')
    page.screenshot(path=str(tmp_path / 'search-scope-light.png'))
    page.evaluate("document.documentElement.classList.add('dark')")
    page.screenshot(path=str(tmp_path / 'search-scope-dark.png'))
    page.set_viewport_size({'width': 390, 'height': 844})
    assert page.locator('#searchScope').is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=str(tmp_path / 'search-scope-mobile.png'))
    page.locator('#q').fill('UNIT 12')
    page.locator('#searchBtn').click()
    expect(page.locator('#results')).to_contain_text('没有匹配的图册')
    page.locator('#searchScope').select_option('drawings')
    expect(page.locator('#results')).to_contain_text('LIGHTING FOR UNIT 12')


@pytest.mark.parametrize("live_catalog", ["two libraries"], indirect=True)
def test_search_library_with_real_server(page, live_catalog):
    base, library = live_catalog
    thermal_name = "热控图纸 & 资料"
    thermal_root = str(library.parent / thermal_name)
    assert page.request.post(base + "/api/folders/rename",
                             data={"root": str(library), "name": "电气图纸"}).ok
    page.goto(base)
    picker = page.get_by_label("图纸库", exact=True)
    results = page.locator("#results")
    expect(picker.locator("option")).to_have_text(["全部图纸库", "电气图纸", thermal_name])
    page.locator("#q").fill("Lighting")
    page.locator("#searchBtn").click()
    expect(results).to_contain_text("Lighting 设备清单.pdf")
    expect(results).to_contain_text("F10001-D0401-01.pdf")

    picker.select_option(label="电气图纸")
    expect(results).to_contain_text("F10001-D0401-01.pdf")
    expect(results).not_to_contain_text(thermal_root)
    expect(results).not_to_contain_text("Lighting 设备清单.pdf")

    picker.select_option(label=thermal_name)
    expect(results).to_contain_text("Lighting 设备清单.pdf")
    expect(results).not_to_contain_text("F10001-D0401-01.pdf")
    page.get_by_label("检索对象").select_option("volumes")
    expect(results).to_contain_text("匹配图册")
    expect(results).to_contain_text(thermal_root)
    expect(results).not_to_contain_text(str(library))

    picker.select_option("")
    expect(results).to_contain_text(str(library))
    expect(results).to_contain_text(thermal_root)
