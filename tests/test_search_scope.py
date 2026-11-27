"""图册/图纸搜索按所选字段查询，保持项目隔离及旧 API 兼容。"""
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app import db, main


@pytest.fixture()
def scoped_client(tmp_db):
    with closing(db.connect()) as conn, conn:
        conn.execute("INSERT INTO projects(id,name) VALUES(2,'其他项目')")
        for vid, pid, root in ((1, 1, 'C:/demo'), (2, 2, 'C:/other')):
            conn.execute("INSERT INTO folder_projects(scan_root,project_id) VALUES(?,?)", (root, pid))
            conn.execute("""INSERT INTO volumes(id,folder_path,folder_name,title,code,project,
                            scan_root,ml_file,ml_raw_text) VALUES(?,?,?,?,?,?,?,?,?)""",
                         (vid, root + '/D0401', 'D0401供水总册', '供水总册', 'D0401', '示例工程',
                          root, 'F10001-D0401-ML.pdf', '泵房照明布置 仅原文关键词'))
            conn.execute("""INSERT INTO entries(id,volume_id,drawing_no,title) VALUES(?,?,?,?)""",
                         (vid, vid, 'F10001-D0401-01', '泵房照明布置'))
            for filename, match in (('F10001-D0401-01.pdf', vid), ('设备清单.xlsx', None),
                                    ('F10001-D0401-ML.pdf', None)):
                conn.execute("""INSERT INTO files(volume_id,filename,path,matched_entry_id)
                                VALUES(?,?,?,?)""", (vid, filename, root + '/' + filename, match))
    with TestClient(main.app, base_url='http://127.0.0.1') as client:
        yield client


def test_volume_scope_uses_volume_metadata_only(scoped_client):
    response = scoped_client.get('/api/search', params={'q': '供水总册', 'scope': 'volumes'}).json()
    assert [v['id'] for v in response['volume_hits']] == [1]
    assert response['entry_groups'] == response['loose_files'] == []
    for query in ('泵房照明', '仅原文关键词', '设备清单'):
        result = scoped_client.get('/api/search', params={'q': query, 'scope': 'volumes'}).json()
        assert not result['volume_hits']


def test_drawing_scope_matches_entry_and_unlisted_filename(scoped_client):
    result = scoped_client.get('/api/search', params={'q': '泵房照明', 'scope': 'drawings'}).json()
    assert len(result['entry_groups']) == 1
    assert result['entry_groups'][0]['versions'][0]['files'][0]['filename'] == 'F10001-D0401-01.pdf'
    assert not result['volume_hits']
    loose = scoped_client.get('/api/search', params={'q': '设备清单', 'scope': 'drawings'}).json()
    assert [f['filename'] for f in loose['loose_files']] == ['设备清单.xlsx']
    for query in ('供水总册', '示例工程', 'ML'):
        result = scoped_client.get('/api/search', params={'q': query, 'scope': 'drawings'}).json()
        assert result['entry_groups'] == result['loose_files'] == result['volume_hits'] == []


@pytest.mark.parametrize('scope', ['volumes', 'drawings'])
def test_scoped_search_retains_project_isolation_and_blank_query(scoped_client, scope):
    query = '供水总册' if scope == 'volumes' else '泵房照明'
    response = scoped_client.get('/api/search', params={'q': query, 'scope': scope, 'project': 2}).json()
    if scope == 'volumes':
        assert [v['id'] for v in response['volume_hits']] == [2]
    else:
        assert [v['volume_id'] for v in response['entry_groups'][0]['versions']] == [2]
    result = scoped_client.get('/api/search', params={'q': ' ', 'scope': scope}).json()
    assert result['entry_groups'] == result['volume_hits'] == result['loose_files'] == []


def test_legacy_default_and_invalid_scope(scoped_client):
    legacy = scoped_client.get('/api/search', params={'q': '供水总册'}).json()
    assert legacy['entry_groups'] and legacy['volume_hits'] and legacy['loose_files']
    assert scoped_client.get('/api/search', params={'q': '泵房', 'scope': 'invalid'}).status_code == 422


def test_library_options_and_filter_respect_project(scoped_client):
    assert scoped_client.post('/api/folders/rename', json={'root': 'C:/demo', 'name': '电气图纸'}).status_code == 200
    assert scoped_client.get('/api/search/libraries').json() == [
        {'root': 'C:/demo', 'name': '电气图纸'},
    ]
    assert scoped_client.get('/api/search/libraries', params={'project': 2}).json() == [
        {'root': 'C:/other', 'name': None},
    ]
    for root in ('C:/other', 'C:/dem'):
        response = scoped_client.get('/api/search', params={'q': '供水总册', 'root': root}).json()
        assert response['entry_groups'] == response['loose_files'] == response['volume_hits'] == []
