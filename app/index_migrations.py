"""修复历史索引的册级元数据；只读已有原文，不重扫、不改目录条目。"""
import json
import os
import re
import sqlite3
import time
import unicodedata
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from .versioning import normalize_no


def _cached_header(cache):
    try:
        value = json.loads(cache["header_json"] or "{}") if cache else {}
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError):
        return {}


def _name_from_raw(raw):
    """只取 VOLUME NAME 字段附近的文本，不把上方工程名当作册名。"""
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    candidates = []
    for i, line in enumerate(lines):
        norm = normalize_no(line).rstrip('.:：')
        if norm in ('VOLUMENAME', '册名', '卷册名称', '卷名'):
            candidates.extend(lines[i + 1:i + 3])
        elif norm == 'VOLUME':
            for j in range(i + 1, min(i + 5, len(lines))):
                if normalize_no(lines[j]) == 'NAME':
                    candidates.extend(lines[i + 1:j])
                    candidates.extend(lines[j + 1:j + 2])
                    break
    labels = ('PROJECT', 'PHASE', 'SPECIALTY', 'VOLUME', 'NAME', 'DRAWING', 'FILE',
              'QTY', 'REV', 'PIECE', 'BOOK', 'REMARK', 'APPROVED', 'REVIEWED', 'DESIGNED',
              '工程名称', '项目名称', '图号', '图纸名称', '专业', '阶段', '册名', '备注')
    candidates = [s for s in candidates if len(s) > 2 and not s.isdigit()
                  and not normalize_no(s).startswith(labels)
                  and not re.fullmatch(r"(?:\d+-)?[A-Z]+\d+(?:\(\d+\))?(?:-[A-Z0-9()]+)+",
                                       normalize_no(s))]
    chinese = [s for s in candidates if re.search(r'[\u4e00-\u9fff]', s)]
    return next(iter(chinese or candidates), None)


def plan_title_repairs(conn):
    """仅对确认误取工程名、且有原文依据的旧记录生成修复计划。"""
    from .scanner import parse_folder_name

    columns = {row[1] for row in conn.execute('PRAGMA table_info(volumes)')}
    required = {'title', 'project', 'parse_method', 'ml_raw_text', 'ml_file', 'scanned_at',
                'folder_path', 'folder_name', 'code', 'rev_tag', 'date_tag'}
    if not required <= columns:
        return []  # 极早期的简化索引仍由既有 schema 升级流程处理。
    caches = {os.path.normcase(os.path.normpath(r['ml_path'])): dict(r)
              for r in conn.execute('SELECT ml_path,header_json,raw_text FROM parse_cache')}
    manual = {r['folder_path'] for r in conn.execute('SELECT folder_path FROM manual_corrections')}
    plans = []
    for record in conn.execute('SELECT * FROM volumes').fetchall():
        row = dict(record)
        if row['parse_method'] == 'manual' or row['folder_path'] in manual or not row['title']:
            continue
        path = os.path.join(row['folder_path'], row['ml_file'] or '')
        cache = caches.get(os.path.normcase(os.path.normpath(path)))
        header = _cached_header(cache)
        raw = row['ml_raw_text'] or (cache or {}).get('raw_text') or ''
        title = normalize_no(row['title'])
        project_names = {normalize_no(p) for p in (row['project'], header.get('project')) if isinstance(p, str) and p}
        lines = raw.splitlines()
        near_project = any(title == normalize_no(value)
                           for i, line in enumerate(lines)
                           if normalize_no(line).startswith(('PROJECT', '工程名称', '项目名称'))
                           for value in lines[max(0, i - 2):i + 3])
        if title not in project_names and not near_project:
            continue
        folder_name = unicodedata.normalize('NFKC', row['folder_name'])
        ml_book = re.search(r'([A-Za-z]+\d+(?:\(\d+\))?)[-_](?:ML|MULU)(?:[-_.]|$)',
                            unicodedata.normalize('NFKC', row['ml_file'] or ''), re.I)
        if ml_book:
            code_start = re.search(rf'(?<![A-Za-z0-9]){re.escape(ml_book[1])}(?=【|\s|_|$)',
                                   folder_name, re.I)
            if code_start:
                folder_name = folder_name[code_start.start():]  # 去掉工程号前缀，避免 F10001 被当作卷册号。
        code, folder_title, date, revision = parse_folder_name(folder_name)
        candidate = _name_from_raw(raw)
        # OCR 顺序乱时，可用文件夹册名，但必须在识别原文中实际出现。
        if not candidate and folder_title and normalize_no(folder_title) in normalize_no(raw):
            candidate = folder_title
        if not candidate or normalize_no(candidate) == title or normalize_no(candidate) in project_names:
            continue
        plans.append({'id': row['id'], 'folder_path': row['folder_path'],
                      'old_title': row['title'], 'revision': row['scanned_at'], 'title': candidate,
                      'code': code or row['code'], 'date_tag': date or row['date_tag'],
                      'rev_tag': revision if code else row['rev_tag'], 'ml_path': path})
    return plans


def repair_legacy_titles(conn, data_dir: Path):
    """首次打开旧库时先备份，再原子修复已确认的错误；重复启动不重复改写。"""
    plans = plan_title_repairs(conn)
    if not plans:
        return {'updated': 0, 'backup': None}
    backup_dir = data_dir / 'backups'
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / f'index-before-title-migration-{uuid4().hex[:12]}.db'
    with closing(sqlite3.connect(backup_path)) as backup:
        conn.backup(backup)
    updated = 0
    with conn:
        conn.execute('BEGIN IMMEDIATE')
        for plan in plans:
            cursor = conn.execute(
                """UPDATE volumes SET title=:title,code=:code,date_tag=:date_tag,
                   rev_tag=:rev_tag,scanned_at=:now
                   WHERE id=:id AND folder_path=:folder_path AND title=:old_title
                     AND scanned_at IS :revision AND COALESCE(parse_method,'') <> 'manual'
                     AND NOT EXISTS (SELECT 1 FROM manual_corrections m
                                     WHERE m.folder_path=volumes.folder_path)""",
                {**plan, 'now': time.time()})
            if not cursor.rowcount:
                continue  # 编辑期间有新值时保留新值。
            cache = conn.execute('SELECT header_json FROM parse_cache WHERE ml_path=?',
                                 (plan['ml_path'],)).fetchone()
            if cache:
                header = _cached_header(cache)
                header['volume_name'] = plan['title']
                conn.execute('UPDATE parse_cache SET header_json=? WHERE ml_path=?',
                             (json.dumps(header, ensure_ascii=False), plan['ml_path']))
            updated += 1
    return {'updated': updated, 'backup': str(backup_path)}


def plan_code_repairs(conn):
    """恢复旧索引中被截断的完整册号，也处理工程号误作册号及缺失册号。"""
    from .scanner import parse_folder_name, resolve_volume_code

    columns = {r[1] for r in conn.execute('PRAGMA table_info(volumes)')}
    if not {'code', 'folder_name', 'ml_file', 'volume_ref_no', 'rev_tag', 'scanned_at'} <= columns:
        return []
    plans = []
    for record in conn.execute('SELECT * FROM volumes').fetchall():
        row = dict(record)
        code = resolve_volume_code(row['folder_name'], row['ml_file'], row['volume_ref_no'])
        if not code or code == row['code']:
            continue
        folder_code, _, _, revision = parse_folder_name(row['folder_name'])
        plans.append({'id': row['id'], 'folder_path': row['folder_path'],
                      'old_code': row['code'], 'revision': row['scanned_at'], 'code': code,
                      'rev_tag': revision if folder_code else row['rev_tag']})
    return plans


def repair_legacy_codes(conn, data_dir: Path):
    """旧册号迁移只改册号/文件夹修订标记，人工册名和目录保持原样。"""
    plans = plan_code_repairs(conn)
    if not plans:
        return {'updated': 0, 'backup': None}
    backup_dir = data_dir / 'backups'
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / f'index-before-code-migration-{uuid4().hex[:12]}.db'
    with closing(sqlite3.connect(backup_path)) as backup:
        conn.backup(backup)
    updated = 0
    with conn:
        conn.execute('BEGIN IMMEDIATE')
        for plan in plans:
            updated += conn.execute(
                """UPDATE volumes SET code=:code,rev_tag=:rev_tag,scanned_at=:now
                   WHERE id=:id AND folder_path=:folder_path AND code IS :old_code
                     AND scanned_at IS :revision""", {**plan, 'now': time.time()}).rowcount
    return {'updated': updated, 'backup': str(backup_path)}
