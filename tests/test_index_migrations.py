"""升级旧索引必须修复已保存的错误册名，保护人工结果与图纸条目。"""
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db, main
from app.index_migrations import plan_title_repairs, repair_legacy_titles

PROJECT = '示例电厂联合循环机组项目'


def seed_legacy(conn, *, vid=1, manual=False, project=PROJECT, title='供水系统开关柜接线图'):
    folder = str(Path('C:/library') / f'D0920({vid}) REV.00 {title}')
    raw = f'{PROJECT}\n施工图\nPROJECTAL-Anbar Demo project\nVOLUME\n{title}\nNAME\nSWITCHGEAR DIAGRAM\nQty. of Drawings'
    conn.execute("""INSERT INTO volumes(id,folder_path,folder_name,title,project,parse_method,
                    ml_file,ml_raw_text,scanned_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                 (vid, folder, Path(folder).name, PROJECT, project,
                  'manual' if manual else 'ocr', 'catalog-ML.pdf', raw, 1))
    conn.execute("INSERT INTO entries(id,volume_id,drawing_no,title) VALUES(?,?,?,?)",
                 (vid, vid, f'F10001-D0920-0{vid}', '泵接线图'))
    conn.execute("INSERT INTO files(volume_id,filename,path,matched_entry_id) VALUES(?,?,?,?)",
                 (vid, f'F10001-D0920-0{vid}.pdf', folder + '/file.pdf', vid))
    conn.execute("""INSERT INTO parse_cache(ml_path,sig,entries_json,header_json,raw_text)
                    VALUES(?,?,?,?,?)""", (str(Path(folder) / 'catalog-ML.pdf'), 'text-v2:old', '[]',
                                          json.dumps({'volume_name': PROJECT}), raw))
    if manual:
        conn.execute("INSERT INTO manual_corrections(folder_path,title,entries_json,updated_at) VALUES(?,?,?,?)",
                     (folder, PROJECT, '[]', 1))
    return folder


@pytest.mark.parametrize('project', [PROJECT, None])
def test_startup_repairs_legacy_index_without_rescan_and_preserves_files(tmp_db, monkeypatch, project):
    with closing(db.connect()) as conn, conn:
        seed_legacy(conn, project=project)
        entries = [tuple(r) for r in conn.execute('SELECT * FROM entries')]
        files = [tuple(r) for r in conn.execute('SELECT * FROM files')]
    monkeypatch.setattr(db, '_initialized_db', None)
    with TestClient(main.app, base_url='http://127.0.0.1') as client:
        result = client.get('/api/search', params={'q': '供水', 'scope': 'volumes'}).json()
        assert result['volume_hits'][0]['title'] == '供水系统开关柜接线图'
    with closing(db.connect()) as conn:
        row = conn.execute('SELECT title,code,rev_tag FROM volumes').fetchone()
        assert tuple(row) == ('供水系统开关柜接线图', 'D0920(1)', 'REV.00')
        assert [tuple(r) for r in conn.execute('SELECT * FROM entries')] == entries
        assert [tuple(r) for r in conn.execute('SELECT * FROM files')] == files
        assert not plan_title_repairs(conn)
    backups = list((tmp_db / 'backups').glob('*.db'))
    assert len(backups) == 1
    with closing(sqlite3.connect(backups[0])) as old:
        assert old.execute('SELECT title FROM volumes').fetchone()[0] == PROJECT
    monkeypatch.setattr(db, '_initialized_db', None)
    db.initialize()
    assert len(list((tmp_db / 'backups').glob('*.db'))) == 1


def test_manual_and_valid_titles_are_never_replaced(tmp_db):
    with closing(db.connect()) as conn, conn:
        seed_legacy(conn, vid=1, manual=True)
        seed_legacy(conn, vid=2)
        conn.execute('UPDATE volumes SET title=? WHERE id=2', ('正确的人工命名',))
    with closing(db.connect()) as conn:
        assert repair_legacy_titles(conn, tmp_db)['updated'] == 0
        assert [r['title'] for r in conn.execute('SELECT title FROM volumes ORDER BY id')] == [PROJECT, '正确的人工命名']
    assert not (tmp_db / 'backups').exists()


def test_scrambled_ocr_uses_folder_title_only_with_original_text_evidence(tmp_db):
    with closing(db.connect()) as conn, conn:
        seed_legacy(conn, title='低压开关柜标准图集二次线')
        conn.execute('UPDATE volumes SET ml_raw_text=?', (f'{PROJECT}\nPROJECT\nVOLUME\n低压开关柜标准图集二次线\nF10001-D0511-19\n2\nNAME',))
    with closing(db.connect()) as conn:
        assert repair_legacy_titles(conn, tmp_db)['updated'] == 1
        assert conn.execute('SELECT title FROM volumes').fetchone()[0] == '低压开关柜标准图集二次线'


def test_unproven_folder_alias_is_not_used_as_title(tmp_db):
    with closing(db.connect()) as conn, conn:
        seed_legacy(conn, title='流程版PDF')
        conn.execute('UPDATE volumes SET ml_raw_text=?,project=NULL', (PROJECT + '\nPROJECT',))
        conn.execute('UPDATE parse_cache SET raw_text=NULL,header_json=?', ('{broken',))
    with closing(db.connect()) as conn:
        assert repair_legacy_titles(conn, tmp_db)['updated'] == 0


def test_engineering_prefix_is_not_mistaken_for_volume_code(tmp_db):
    with closing(db.connect()) as conn, conn:
        folder = seed_legacy(conn)
        conn.execute("UPDATE volumes SET folder_name='F10001-D0920(1)【流程版PDF】',ml_file='F10001-D0920(1)-ML.PDF'")
        # 路径和文件夹显示名可能来自搬迁前的索引，迁移只修改元数据。
        assert conn.execute('SELECT folder_path FROM volumes').fetchone()[0] == folder
    with closing(db.connect()) as conn:
        assert repair_legacy_titles(conn, tmp_db)['updated'] == 1
        assert tuple(conn.execute('SELECT title,code,rev_tag FROM volumes').fetchone()) == (
            '供水系统开关柜接线图', 'D0920(1)', None)


def test_actual_project_named_volume_is_kept_when_raw_confirms_it(tmp_db):
    with closing(db.connect()) as conn, conn:
        seed_legacy(conn, title=PROJECT)
    with closing(db.connect()) as conn:
        assert repair_legacy_titles(conn, tmp_db)['updated'] == 0


def test_english_catalog_title_is_recovered_from_raw_not_folder_alias(tmp_db):
    with closing(db.connect()) as conn, conn:
        seed_legacy(conn, title='流程版PDF')
        raw = f'{PROJECT}\nPROJECT\nVOLUME\nNAME\nSWITCHGEAR DIAGRAM OF CHEMICAL STATION\nQty. of Drawings'
        conn.execute('UPDATE volumes SET ml_raw_text=?', (raw,))
    with closing(db.connect()) as conn:
        assert repair_legacy_titles(conn, tmp_db)['updated'] == 1
        assert conn.execute('SELECT title FROM volumes').fetchone()[0] == 'SWITCHGEAR DIAGRAM OF CHEMICAL STATION'
