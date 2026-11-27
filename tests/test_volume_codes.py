"""括号编号是独立册号；验证新扫描、旧库升级、搜索、文件归属与清册导出。"""
import sqlite3
from contextlib import closing
from io import BytesIO

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app import db, main, scanner
from app.index_migrations import plan_code_repairs, repair_legacy_codes
from tests.test_text_pdf import text_page, write_text_pdf


@pytest.mark.parametrize('folder,ml,ref,expected', [
    ('D0905 REV.00 【接线图】', None, None, 'D0905'),
    ('D0905(1)-00', None, None, 'D0905(1)'),
    ('D0906(1)【接线】-2024.7.3', None, None, 'D0906(1)'),
    ('D0906（2）\u00a0REV.00\u00a0SCHEMATIC', None, None, 'D0906(2)'),
    ('D0906(12)', None, None, 'D0906(12)'),
    ('F11701S-D0905(1)【流程版CAD】', None, None, 'D0905(1)'),
    ('D0923(1)【接线】', 'F11701S-D0923-ML.pdf', '13-F11701S-D0923', 'D0923(1)'),
    ('未命名目录', 'F11701S-D0906（2）-ML.PDF', None, 'D0906(2)'),
    ('未命名目录', 'catalog-ML.pdf', '13-F11701S-D0906（2）', 'D0906(2)'),
])
def test_complete_volume_code_sources(folder, ml, ref, expected):
    assert scanner.resolve_volume_code(folder, ml, ref) == expected


def test_scan_search_and_export_keep_distinct_books(tmp_db, tmp_path):
    root = tmp_path / 'library'
    cases = [('D0905', 'D0905 REV.00 【Wiring】'),
             ('D0905(1)', 'F11701S-D0905(1)【Wiring】'),
             ('D0906(1)', 'D0906(1)【Wiring】-2024.7.3'),
             ('D0906(2)', 'D0906（2）\u00a0REV.00\u00a0SCHEMATIC')]
    for code, name in cases:
        folder = root / name
        folder.mkdir(parents=True)
        no = f'F11701S-{code}-01'
        write_text_pdf(folder / f'F11701S-{code}-ML.pdf', [text_page(no)])
        (folder / f'{no}.pdf').write_bytes(b'drawing')
        (folder / f'{no}-2025.1.1-revised.pdf').write_bytes(b'revised drawing')
    scanner.scan_root(str(root), log=lambda _: None)
    scanner.scan_root(str(root), log=lambda _: None)
    with TestClient(main.app, base_url='http://127.0.0.1') as client:
        volumes = client.get('/api/volumes').json()
        assert {v['code'] for v in volumes} == {c for c, _ in cases}
        assert len(volumes) == 4
        hits = client.get('/api/search', params={'q': 'D0905', 'scope': 'volumes'}).json()
        assert {v['code'] for v in hits['volume_hits']} == {'D0905', 'D0905(1)'}
        drawings = client.get('/api/search', params={'q': 'F11701S-D0906', 'scope': 'drawings'}).json()
        assert {g['drawing_no'] for g in drawings['entry_groups']} == {
            'F11701S-D0906(1)-01', 'F11701S-D0906(2)-01'}
        for group in drawings['entry_groups']:
            assert len(group['versions']) == 1
            assert len(group['versions'][0]['files']) == 2
        groups = client.get('/api/versions').json()['groups']
        assert len(groups) == 4
        assert {g['code'] for g in groups} == {c for c, _ in cases}
        book = openpyxl.load_workbook(BytesIO(client.get('/api/inventory/export').content))
        assert [r[1] for r in book['library'].iter_rows(min_row=2, values_only=True)] == [c for c, _ in cases]


def test_upgrade_codes_preserves_manual_data_and_is_idempotent(tmp_db, monkeypatch):
    cases = [('D0905', 'D0905 REV.00 【接线】', 'D0905'),
             ('F11701S', 'F11701S-D0905(1)【流程版CAD】', 'D0905(1)'),
             ('D0906', 'D0906(1)【接线】', 'D0906(1)'),
             (None, 'D0906(2)\u00a0REV.00\u00a0SCHEMATIC', 'D0906(2)'),
             ('D0923', 'D0923(1)【接线】', 'D0923(1)')]
    with closing(db.connect()) as conn, conn:
        for vid, (old, name, _) in enumerate(cases, 1):
            folder = str(tmp_db / name)
            conn.execute('''INSERT INTO volumes(id,folder_path,folder_name,code,title,parse_method,
                            ml_file,rev_tag,scanned_at) VALUES(?,?,?,?,?,?,?,?,?)''',
                         (vid, folder, name, old, '人工确认册名', 'manual', 'F11701S-D0923-ML.pdf', '旧错误', 1))
            conn.execute('INSERT INTO manual_corrections(folder_path,title,entries_json,updated_at) VALUES(?,?,?,?)',
                         (folder, '人工确认册名', '[]', 1))
            conn.execute('INSERT INTO entries(volume_id,drawing_no,title) VALUES(?,?,?)', (vid, f'{vid}-01', '人工目录'))
            conn.execute('INSERT INTO files(volume_id,filename,path,matched_entry_id) VALUES(?,?,?,?)',
                         (vid, f'{vid}-01.pdf', folder + '/file.pdf', vid))
        protected = {table: [tuple(r) for r in conn.execute(f'SELECT * FROM {table}')]
                     for table in ('entries', 'files', 'manual_corrections', 'parse_cache')}
    monkeypatch.setattr(db, '_initialized_db', None)
    db.initialize()
    with closing(db.connect()) as conn:
        assert [r[0] for r in conn.execute('SELECT code FROM volumes ORDER BY id')] == [c for _, _, c in cases]
        assert all(r[0] == '人工确认册名' for r in conn.execute('SELECT title FROM volumes'))
        assert conn.execute('SELECT rev_tag FROM volumes WHERE id=4').fetchone()[0] == 'REV.00'
        for table, rows in protected.items():
            assert [tuple(r) for r in conn.execute(f'SELECT * FROM {table}')] == rows
        assert not plan_code_repairs(conn)
        assert repair_legacy_codes(conn, tmp_db)['updated'] == 0
    backups = list((tmp_db / 'backups').glob('index-before-code-migration-*.db'))
    assert len(backups) == 1
    with closing(sqlite3.connect(backups[0])) as old:
        assert old.execute('SELECT code FROM volumes WHERE id=2').fetchone()[0] == 'F11701S'
    monkeypatch.setattr(db, '_initialized_db', None)
    db.initialize()
    assert len(list((tmp_db / 'backups').glob('*.db'))) == 1
