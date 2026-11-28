"""在真实浏览器中验证恢复入口及搜索请求的项目隔离。"""
import os
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.sync_api import expect

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args):
    args = dict(browser_type_launch_args)
    if executable := os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"):
        args["executable_path"] = executable
    return args


def volume(code="D0401"):
    return {"id": 1, "folder_path": f"C:/library/{code}", "folder_name": code, "scan_root": "C:/library",
            "title": "照明册", "code": code, "entry_count": 1, "file_count": 2, "parse_status": "ok"}


def search_result(text):
    return {"entry_groups": [{"drawing_no": "F10001-D0401-01", "versions": [
        {"title": text, "folder_name": text, "folder_path": "C:/library", "files": []}]}],
        "volume_hits": [{**volume(), "title": "图册：" + text}],
        "loose_files": [{"filename": "散文件：" + text + ".pdf", "path": "C:/library/file.pdf"}]}


@pytest.fixture()
def ui(page):
    state = {"volumes": [], "ignored": [], "hold_search": False,
             "searches": [], "pending": [], "restored": [], "errors": [],
             "entries": [], "saved": [], "save_error": None, "resets": []}

    def handle(route):
        request = route.request
        url = urlparse(request.url)
        path = url.path
        if not path.startswith("/api/"):
            file = STATIC / (path.lstrip("/") or "index.html")
            if file.is_file():
                route.fulfill(path=str(file))
            else:
                route.fulfill(status=404)
            return
        if path == "/api/projects":
            result = [{"id": 1, "name": "项目1", "folders": 1},
                      {"id": 2, "name": "项目2", "folders": 1}]
        elif path == "/api/scan/status":
            result = {"running": False, "log": [], "report": None, "error": None, "last_root": None}
        elif path == "/api/folders":
            result = {}
        elif path == "/api/search/libraries":
            project = parse_qs(url.query)["project"][0]
            result = [{"root": "C:/library", "name": "电气图纸"}] if project == "1" else []
        elif path == "/api/volumes":
            result = state["volumes"]
        elif path == "/api/volumes/ignored":
            result = state["ignored"]
        elif path == "/api/volumes/1/entries":
            result = {"volume": state["volumes"][0], "entries": state["entries"],
                      "revision": 123, "files": [{"filename": "F10001-D0401-01.pdf"}]}
        elif path == "/api/volumes/1/correction":
            if state["save_error"]:
                route.fulfill(status=400, json={"detail": state["save_error"]})
                return
            body = request.post_data_json
            state["saved"].append(body)
            state["entries"] = body["entries"]
            state["volumes"][0].update(title=body["title"], parse_method="manual",
                                       entry_count=len(body["entries"]), parse_status="ok")
            result = {"ok": True}
        elif path == "/api/volumes/1/correction/reset":
            state["resets"].append(request.post_data_json)
            state["volumes"][0].update(parse_method="text")
            result = {"ok": True}
        elif path in ("/api/volumes/delete", "/api/folders/delete"):
            body = request.post_data_json
            removed = [v for v in state["volumes"] if
                       (v["folder_path"] == body.get("folder_path") if path.endswith("volumes/delete")
                        else v["scan_root"] == body["root"])]
            state["volumes"] = [v for v in state["volumes"] if v not in removed]
            state["ignored"].extend(removed)
            result = {"ok": True, "removed": len(removed)}
        elif path == "/api/volumes/restore":
            restored = request.post_data_json["folder_path"]
            state["restored"].append(restored)
            state["ignored"] = [v for v in state["ignored"] if v["folder_path"] != restored]
            result = {"ok": True}
        elif path == "/api/search":
            params = parse_qs(url.query)
            state["searches"].append(params)
            if state["hold_search"]:
                state["pending"].append(route)
                return
            result = search_result(f"项目{params['project'][0]}的结果：{params['q'][0]}")
        else:
            route.fulfill(status=404, json={"detail": "未知测试接口"})
            return
        route.fulfill(json=result)

    page.on("dialog", lambda dialog: dialog.accept())
    page.on("pageerror", lambda error: state["errors"].append(str(error)))
    page.route("http://127.0.0.1:8000/**", handle)
    page.goto("http://127.0.0.1:8000/")
    expect(page.locator("#projSel option")).to_have_count(2)
    yield state
    assert not state["errors"]


def wait_pending(page, ui, count):
    deadline = time.monotonic() + 5
    while len(ui["pending"]) < count and time.monotonic() < deadline:
        page.wait_for_timeout(10)
    assert len(ui["pending"]) == count


def test_theme_follows_system_until_manually_overridden(page, ui):
    root = page.locator("html")
    system = page.get_by_role("button", name="跟随系统", exact=True)
    expect(system).to_have_attribute("aria-pressed", "true")
    page.emulate_media(color_scheme="dark")
    expect(root).to_have_class("dark")
    page.emulate_media(color_scheme="light")
    expect(root).not_to_have_class("dark")
    page.get_by_role("button", name="深色", exact=True).click()
    page.reload()
    expect(page.get_by_role("button", name="深色", exact=True)).to_have_attribute("aria-pressed", "true")
    page.emulate_media(color_scheme="dark")
    page.emulate_media(color_scheme="light")
    expect(root).to_have_class("dark")
    system.click()
    expect(root).not_to_have_class("dark")
    page.emulate_media(color_scheme="dark")
    page.reload()
    expect(root).to_have_class("dark")
    expect(system).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="浅色", exact=True).click()
    expect(root).not_to_have_class("dark")


def test_bilingual_drawing_titles_and_reader_column(page, ui):
    cases = [
        ("LIST OF MAIN EQUIPMENT AND MATERIAL 设备材料清册", "设备材料清册"),
        ("220VDC热控电源柜系统图1 220VDC I&C POWER CABINET CONFIGURATION DIAGRAM 1", "220VDC热控电源柜系统图1"),
        ("WIRING DIAGRAM 取水 PC 段接线图（HVAC启动）", "取水 PC 段接线图（HVAC启动）"),
        ("10 kV UPS 电源接线图", "10 kV UPS 电源接线图"),
        ("LIGHTING LAYOUT", "暂无中文图名"),
    ]
    assert page.evaluate("titles => titles.map(dmDrawingTitle)", [s for s, _ in cases]) == [
        expected for _, expected in cases
    ]
    title = cases[0][0]
    v = volume()
    ui["volumes"] = [v]
    ui["entries"] = [{"id": 3, "drawing_no": "D01", "title": title}]
    hit = {**v, "volume_id": 1, "id": 3, "drawing_no": "D01", "title": title, "files": []}
    page.route("**/api/search?*", lambda r: r.fulfill(json={
        "entry_groups": [{"drawing_no": "D01", "versions": [hit]}], "loose_files": [],
    }))
    page.set_viewport_size({"width": 1176, "height": 729})
    page.locator("#q").fill("MATERIAL")
    page.locator("#q").press("Enter")
    expect(page.locator(".drawing-heading")).to_have_text("D01 设备材料清册")
    page.get_by_role("button", name="查看整册").click()
    expect(page.locator("#readerTable td:nth-child(3)")).to_have_text("设备材料清册")
    header = page.locator("#readerTable th").nth(2)
    assert abs(header.bounding_box()["width"] - 400) <= 1
    page.set_viewport_size({"width": 390, "height": 844})
    assert header.bounding_box()["width"] < 400


def test_legacy_library_filter_uses_volume_ownership(page, ui):
    # 两个库有相同图号，所选库只保留属于它的版本、散文件和图册。
    roots = ["C:/A", "C:/AB"]
    volumes = [{**volume(), "scan_root": root, "folder_path": root + "/vol",
                "title": title} for root, title in zip(roots, ["来自甲库", "来自乙库"], strict=True)]
    page.route("**/api/search/libraries?*", lambda route: route.fulfill(status=404, json={}))
    page.route("**/api/volumes?*", lambda route: route.fulfill(json=volumes))
    page.route("**/api/search?*", lambda route: route.fulfill(json={
        "volume_hits": volumes,
        "entry_groups": [{"drawing_no": "D01", "versions": [{**v, "files": []} for v in volumes]}],
        "loose_files": [{**v, "filename": v["title"] + ".pdf"} for v in volumes],
    }))
    page.reload()
    page.locator("#searchLibrary").select_option(roots[1])
    page.locator("#q").fill("D01")
    page.locator("#q").press("Enter")
    results = page.locator("#results")
    expect(results).to_contain_text("来自乙库.pdf")
    expect(results).not_to_contain_text("来自甲库")
    page.locator("#searchScope").select_option("volumes")
    expect(results).to_contain_text("匹配图册 · 1 册")
    expect(results).to_contain_text("来自乙库")
    expect(results).not_to_contain_text("来自甲库")


def test_empty_index_still_allows_restore(page, ui):
    ui["ignored"] = [volume()]
    page.locator('[data-view="volumes"]').click()
    expect(page.locator(".vol-restore")).to_be_visible()
    page.locator(".vol-restore").click()
    expect(page.locator(".vol-restore")).to_have_count(0)
    assert ui["restored"] == [volume()["folder_path"]]


def test_removing_last_volume_keeps_restore_entry(page, ui):
    ui["volumes"] = [volume()]
    page.locator('[data-view="volumes"]').click()
    page.locator(".volcard").click()
    page.locator(".vol-del").click()
    expect(page.locator(".vol-restore")).to_be_visible()
    expect(page.locator("#vol-results")).to_contain_text("索引为空")
    page.locator(".vol-restore").click()
    expect(page.locator(".vol-restore")).to_have_count(0)
    assert ui["restored"] == [volume()["folder_path"]]


def test_removing_entire_library_keeps_restore_all(page, ui):
    ui["volumes"] = [volume(), volume("D0402")]
    page.locator('[data-view="volumes"]').click()
    page.locator(".fol-del").click()
    expect(page.locator(".vol-restore")).to_have_count(2)
    page.locator("#restoreAllBtn").click()
    expect(page.locator(".vol-restore")).to_have_count(0)
    assert ui["restored"] == [volume()["folder_path"], volume("D0402")["folder_path"]]


def test_project_switch_refreshes_search(page, ui):
    page.locator("#q").fill("照明")
    page.locator("#searchBtn").click()
    expect(page.locator("#results")).to_contain_text("项目1的结果")
    page.locator("#projSel").select_option("2")
    expect(page.locator("#results")).to_contain_text("项目2的结果")
    expect(page.locator("#results")).not_to_contain_text("项目1的结果")
    assert [r["project"][0] for r in ui["searches"]] == ["1", "2"]


def test_project_switch_in_another_view_invalidates_search(page, ui):
    page.locator("#q").fill("照明")
    page.locator("#searchBtn").click()
    expect(page.locator("#results")).to_contain_text("项目1的结果")
    page.locator('[data-view="scan"]').click()
    page.locator("#projSel").select_option("2")
    page.locator('[data-view="search"]').click()
    expect(page.locator("#results")).to_contain_text("项目2的结果")
    expect(page.locator("#results")).not_to_contain_text("项目1的结果")


@pytest.mark.parametrize("switch_project", [False, True])
def test_late_search_response_cannot_replace_new_results(page, ui, switch_project):
    # 模拟请求已到达服务器、取消失效的情况，验证身份校验而不只依赖 abort。
    page.evaluate("""() => {
        const fetch = window.fetch;
        window.fetch = (url, opts = {}) => fetch(url, {...opts, signal: undefined});
    }""")
    ui["hold_search"] = True
    page.locator("#q").fill("旧查询")
    page.locator("#searchBtn").click()
    wait_pending(page, ui, 1)
    if switch_project:
        page.locator("#projSel").select_option("2")
    else:
        page.locator("#q").fill("新查询")
        page.locator("#searchBtn").click()
    wait_pending(page, ui, 2)
    ui["pending"][1].fulfill(json=search_result("新结果"))
    expect(page.locator("#results")).to_contain_text("新结果")
    with page.expect_response(lambda r: r.url == ui["pending"][0].request.url):
        ui["pending"][0].fulfill(json=search_result("旧结果"))
    page.wait_for_timeout(50)
    expect(page.locator("#results")).to_contain_text("新结果")
    expect(page.locator("#results")).not_to_contain_text("旧结果")


def test_blank_search_does_not_restore_cached_results(page, ui):
    page.locator("#q").fill("照明")
    page.locator("#searchBtn").click()
    expect(page.locator("#results")).to_contain_text("项目1的结果")
    page.locator("#q").fill("")
    page.locator("#searchBtn").click()
    expect(page.locator("#sortbar")).to_be_hidden()
    page.locator('[data-view="scan"]').click()
    page.locator('[data-view="search"]').click()
    expect(page.locator("#results")).not_to_contain_text("项目1的结果")
    assert len(ui["searches"]) == 1


def test_search_scope_switch_requeries_and_remembers_choice(page, ui):
    page.locator('#q').fill('照明')
    page.locator('#searchBtn').click()
    expect(page.locator('#results')).to_contain_text('图纸条目')
    expect(page.locator('#results')).to_contain_text('散文件：')
    expect(page.locator('#results')).not_to_contain_text('图册：')
    page.locator('#searchScope').select_option('volumes')
    expect(page.locator('#results')).to_contain_text('图册：')
    expect(page.locator('#results')).not_to_contain_text('图纸条目')
    expect(page.locator('#results')).not_to_contain_text('散文件：')
    expect(page.locator('#sortbar')).to_be_hidden()
    assert [q['scope'][0] for q in ui['searches']] == ['drawings', 'volumes']
    page.locator('#projSel').select_option('2')
    expect(page.locator('#results')).to_contain_text('项目2的结果')
    assert ui['searches'][-1]['scope'] == ['volumes']
    page.reload()
    expect(page.locator('#searchScope')).to_have_value('volumes')
    expect(page.locator('#q')).to_have_attribute('placeholder', '搜册名、卷册号… 如：供水系统 / D0920')


def test_blank_scope_change_never_searches_whole_library(page, ui):
    page.locator('#searchScope').select_option('volumes')
    expect(page.locator('#results')).to_contain_text('请输入关键字')
    assert not ui['searches']


@pytest.mark.parametrize("filter_id, value", [("searchScope", "volumes"), ("searchLibrary", "C:/library")])
def test_late_response_cannot_restore_previous_filter(page, ui, filter_id, value):
    page.evaluate('''() => {
        const fetch = window.fetch;
        window.fetch = (url, opts = {}) => fetch(url, {...opts, signal: undefined});
    }''')
    ui['hold_search'] = True
    page.locator('#q').fill('照明')
    page.locator('#searchBtn').click()
    wait_pending(page, ui, 1)
    page.locator(f'#{filter_id}').select_option(value)
    wait_pending(page, ui, 2)
    ui['pending'][1].fulfill(json=search_result('图册新结果'))
    expect(page.locator('#results')).to_contain_text('图册新结果')
    with page.expect_response(lambda r: r.url == ui['pending'][0].request.url):
        ui['pending'][0].fulfill(json=search_result('图纸旧结果'))
    page.wait_for_timeout(50)
    expect(page.locator('#results')).not_to_contain_text('图纸旧结果')
    if filter_id == 'searchLibrary':
        assert ui['searches'][-1]['root'] == [value]
        page.locator('#projSel').select_option('2')
        wait_pending(page, ui, 3)
        assert 'root' not in ui['searches'][-1]
        expect(page.locator('#searchLibrary option')).to_have_count(1)
        ui['pending'][2].fulfill(json=search_result('其他项目结果'))
        expect(page.locator('#results')).to_contain_text('其他项目结果')
    else:
        expect(page.locator('#sortbar')).to_be_hidden()


def open_editor(page, ui):
    ui["volumes"] = [volume()]
    page.locator('[data-view="volumes"]').click()
    page.locator(".volcard").click()
    page.locator(".vol-edit").click()
    expect(page.locator(".entry-editor")).to_be_visible()


def test_manual_entry_add_delete_save(page, ui):
    open_editor(page, ui)
    page.locator("#entry-volume-title").fill("人工照明册")
    page.locator('[data-field="drawing_no"]').fill("F10001-D0401-01")
    page.locator('[data-field="title"]').fill("12号泵照明")
    page.locator("#entry-add").click()
    expect(page.locator(".entry-editor tbody tr")).to_have_count(2)
    page.locator(".entry-remove").last.click()
    page.locator("#entry-save").click()
    expect(page.locator(".entry-editor")).to_have_count(0)
    expect(page.locator("#vol-results")).to_contain_text("已人工修正")
    assert ui["saved"][0]["entries"][0]["title"] == "12号泵照明"
    assert ui["saved"][0]["revision"] == 123


def test_manual_save_error_preserves_input_and_cancel_discards(page, ui):
    open_editor(page, ui)
    ui["save_error"] = "图号重复"
    page.locator('[data-field="drawing_no"]').fill("F10001-D0401-01")
    page.locator('[data-field="title"]').fill("尚未保存的修正")
    page.locator("#entry-save").click()
    expect(page.locator("#entry-error")).to_have_text("图号重复")
    expect(page.locator('[data-field="title"]')).to_have_value("尚未保存的修正")
    page.locator("#entry-cancel").click()
    expect(page.locator(".entry-editor")).to_have_count(0)
    assert not ui["saved"]


def test_manual_restore_automatic_and_escape_close(page, ui):
    ui["volumes"] = [{**volume(), "parse_method": "manual"}]
    ui["entries"] = [{"drawing_no": "F10001-D0401-01", "title": "照明"}]
    page.locator('[data-view="volumes"]').click()
    page.locator(".volcard").click()
    page.locator(".vol-edit").click()
    expect(page.locator(".entry-editor")).to_be_visible()
    page.locator("#entry-reset").click()
    expect(page.locator(".entry-editor")).to_have_count(0)
    expect(page.locator("#vol-results")).not_to_contain_text("已人工修正")
    assert ui["resets"] == [{"revision": 123}]
    page.locator(".vol-edit").click()
    expect(page.locator(".entry-editor")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(".entry-editor")).to_have_count(0)
