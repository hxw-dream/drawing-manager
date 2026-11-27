"""册名不能跨行取到工程名；兼容双语表头和带 REV 的文件夹。"""
import json
from contextlib import closing

import pytest

from app import db, parser_ml, scanner
from tests.test_text_pdf import write_text_pdf


def box(text, x, y, width=180, height=36):
    return {"text": text, "x0": x, "x1": x + width, "y0": y,
            "y1": y + height, "cy": y + height / 2}


def bilingual_header(volume_name="供水系统开关柜接线图"):
    return [box("PROJECT", 400, 360), box("示例电厂联合循环机组项目", 640, 320, 1000),
            box("Demo combined cycle plant project", 640, 370, 1200),
            box("VOLUME", 400, 600), box("NAME", 400, 650),
            box(volume_name, 950, 600, 650),
            box("SWITCHGEAR DIAGRAM OF WATER SUPPLY SYSTEM", 640, 650, 1300)]


@pytest.mark.parametrize("title", ["化水系统开关柜接线图", "供水系统开关柜接线图", "冷却塔系统开关柜接线图"])
def test_bilingual_name_stays_in_its_header_row(title):
    entries, header = parser_ml._parse_ocr_boxes(bilingual_header(title))
    assert not entries
    assert header["volume_name"] == title
    assert header["project"] == "示例电厂联合循环机组项目"


def test_english_volume_not_replaced_by_chinese_project():
    boxes = [box("PROJECT", 400, 200), box("示例电厂项目", 640, 200, 700),
             box("VOLUME NAME", 400, 600), box("SWITCHGEAR DIAGRAM", 640, 600, 700)]
    assert parser_ml._parse_ocr_boxes(boxes)[1]["volume_name"] == "SWITCHGEAR DIAGRAM"


def test_unrelated_name_label_cannot_claim_project_as_volume():
    boxes = [box("PROJECT", 400, 200), box("NAME", 400, 250),
             box("示例电厂项目", 640, 200, 700),
             box("VOLUME", 400, 600), box("NAME", 400, 650),
             box("供水系统接线图", 640, 620, 700)]
    assert parser_ml._parse_ocr_boxes(boxes)[1]["volume_name"] == "供水系统接线图"


def test_missing_volume_label_leaves_name_empty():
    boxes = [box("PROJECT", 400, 200), box("NAME", 400, 250),
             box("示例电厂项目", 640, 200, 700)]
    assert parser_ml._parse_ocr_boxes(boxes)[1]["volume_name"] is None


def test_text_pdf_generic_name_cannot_override_strong_volume_label(tmp_path):
    path = tmp_path / "ml.pdf"
    write_text_pdf(path, [[(20, 850, "PROJECT"), (20, 830, "NAME Demo plant"),
                          (20, 800, "VOLUME NAME"), (150, 800, "Water supply wiring"),
                          (20, 710, "F10001-D0401-01"), (250, 710, "PUMP WIRING")]])
    result = parser_ml.parse_ml_pdf_text(str(path))
    assert result["header"]["volume_name"] == "Water supply wiring"


@pytest.mark.parametrize("name,expected", [
    ("D0919(2)\u00a0REV.00\u00a0SWITCHGEAR\u00a0DIAGRAM OF CHEMICAL STATION",
     ("D0919(2)", "SWITCHGEAR DIAGRAM OF CHEMICAL STATION", None, "REV.00")),
    ("D0920(2) REV.00 供水系统开关柜接线图", ("D0920(2)", "供水系统开关柜接线图", None, "REV.00")),
    ("D0921（2） REV.01 冷却塔系统开关柜接线图", ("D0921(2)", "冷却塔系统开关柜接线图", None, "REV.01")),
])
def test_revision_folder_name(name, expected):
    assert scanner.parse_folder_name(name) == expected


def test_header_rule_change_invalidates_old_cache_and_updates_volume(tmp_db, tmp_path, monkeypatch):
    folder = tmp_path / "D0920(2) REV.00 供水系统开关柜接线图"
    folder.mkdir()
    ml = folder / "F10001-D0920(2)-ML.pdf"
    ml.write_bytes(b"synthetic")
    stat = ml.stat()
    parsed = {"entries": [{"drawing_no": "F10001-D0920(2)-01", "title": "泵接线图"}],
              "header": {"volume_name": "供水系统开关柜接线图", "project": "示例工程"},
              "raw_text": "synthetic", "method": "ocr", "parse_status": "ok"}
    calls = []

    def parse(path):
        calls.append(path)
        return parsed

    monkeypatch.setattr(scanner, "parse_ml", parse)
    with closing(db.connect()) as conn, conn:
        conn.execute("""INSERT INTO parse_cache(ml_path,sig,entries_json,header_json,method)
                        VALUES(?,?,?,?,?)""", (str(ml), f"text-v2:{stat.st_size}:{stat.st_mtime_ns}",
                                              json.dumps(parsed["entries"]),
                                              json.dumps({"volume_name": "错误工程名"}), "ocr"))
    scanner.scan_root(str(tmp_path), log=lambda _: None)
    scanner.scan_root(str(tmp_path), log=lambda _: None)
    assert calls == [str(ml)]
    with closing(db.connect()) as conn:
        row = conn.execute("SELECT title, code, rev_tag FROM volumes").fetchone()
        assert tuple(row) == ("供水系统开关柜接线图", "D0920(2)", "REV.00")
