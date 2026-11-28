"""FastAPI 入口：扫描 / 搜索 / 打开文件夹，并托管前端页面。仅监听 127.0.0.1。"""
import json
import os
import re
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager, closing
from datetime import datetime
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, db, inventory, scanner, versioning


@asynccontextmanager
async def lifespan(app):
    db.initialize()
    yield


app = FastAPI(title="工程图纸文件管理", version=__version__, lifespan=lifespan)

_ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}


@app.middleware("http")
async def reject_foreign_host(request, call_next):
    """只接受本机回环地址的 Host 头，阻断恶意网页经 DNS 重绑定读写本地接口。"""
    host = (request.headers.get("host") or "").lower().split(":", 1)[0]
    if host.startswith("["):
        host = host[1:].split("]", 1)[0]
    if host not in _ALLOWED_HOSTS:
        return JSONResponse(status_code=403, content={"detail": "forbidden host"})
    return await call_next(request)

def _static_dir() -> Path:
    """开发态：app/static；PyInstaller 打包态：解包目录里的 app/static。"""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "app" / "static"
    return Path(__file__).resolve().parent / "static"


STATIC_DIR = _static_dir()
CONFIG_PATH = db.DATA_DIR / "config.json"

_scan_state = {"running": False, "log": [], "report": None, "error": None}
_scan_lock = threading.Lock()


def _log(msg):
    _scan_state["log"].append(msg)
    _scan_state["log"] = _scan_state["log"][-500:]


class ScanReq(BaseModel):
    root: str
    project_id: int = 1


class FolderRenameReq(BaseModel):
    root: str
    name: str = ""


class ProjectReq(BaseModel):
    name: str


class ProjectDelReq(BaseModel):
    id: int


class ProjectRenameReq(BaseModel):
    id: int
    name: str


class FolderAssignReq(BaseModel):
    root: str
    project_id: int


class OpenReq(BaseModel):
    path: str
    select: bool = False  # True=在资源管理器中定位文件，False=直接打开


@app.get("/api/version")
def app_version():
    return {"version": __version__}


@app.get("/api/runtime")
def runtime_info():
    """从正在运行的进程和索引读取位置与册数，支持源码和绿色版。"""
    program_dir = (Path(sys.executable).parent if getattr(sys, "frozen", False)
                   else Path(__file__).resolve().parent.parent)
    with closing(db.connect()) as conn:
        count = conn.execute("SELECT COUNT(*) FROM volumes").fetchone()[0]
    return {"version": __version__, "program_dir": str(program_dir),
            "index_path": str(db.DB_PATH.resolve()), "volume_count": count}


@app.post("/api/scan")
def start_scan(req: ScanReq):
    with _scan_lock:
        if _scan_state["running"]:
            raise HTTPException(409, "扫描正在进行中")
        _scan_state.update(running=True, log=[], report=None, error=None, stop_requested=False)
    root = os.path.abspath(req.root.strip().strip('"'))
    project_id = req.project_id or 1

    def run():
        try:
            _scan_state["report"] = scanner.scan_root(
                root, _log, should_stop=lambda: _scan_state.get("stop_requested"))
            # 扫描完成后把根目录归入发起扫描时的项目（已有归属不动）
            with db.connect() as conn:
                conn.execute(
                    """INSERT INTO folder_projects(scan_root, project_id) VALUES(?, ?)
                       ON CONFLICT(scan_root) DO NOTHING""", (root, project_id))
            CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
            CONFIG_PATH.write_text(json.dumps({"last_root": root}, ensure_ascii=False),
                                   encoding="utf-8")
        except Exception as ex:
            _scan_state["error"] = f"{type(ex).__name__}: {ex}"
            _log(f"扫描出错: {ex}")
        finally:
            _scan_state["running"] = False

    threading.Thread(target=run, daemon=True).start()
    return {"started": True, "root": root}


@app.post("/api/scan/stop")
def stop_scan():
    if not _scan_state["running"]:
        raise HTTPException(409, "当前没有正在进行的扫描")
    _scan_state["stop_requested"] = True
    _log("⏹ 已请求停止，当前册解析完成后中止…")
    return {"ok": True}


@app.get("/api/scan/status")
def scan_status():
    if CONFIG_PATH.exists():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except UnicodeDecodeError:  # 兼容历史上按 GBK 写入的文件
            cfg = json.loads(CONFIG_PATH.read_text(encoding="gbk"))
    else:
        cfg = {}
    return {**_scan_state, "last_root": cfg.get("last_root")}


@app.get("/api/volumes")
def list_volumes(project: int = 1):
    pf = db.project_filter(project)
    with db.connect() as conn:
        rows = conn.execute(
            f"""SELECT v.*, COUNT(DISTINCT e.id) AS entry_count, COUNT(DISTINCT f.id) AS file_count
               FROM volumes v
               LEFT JOIN entries e ON e.volume_id=v.id
               LEFT JOIN files f ON f.volume_id=v.id
               WHERE ({pf})
               GROUP BY v.id ORDER BY v.code, v.date_tag""", {"pid": project}).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d.pop("ml_raw_text", None)
            if d.get("ml_file"):
                d["ml_path"] = os.path.join(d["folder_path"], d["ml_file"])
            out.append(d)
        return out


_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _haystack(*parts) -> str:
    return re.sub(r"\s+", "", " ".join(p or "" for p in parts)).upper()


def _match_score(hay: str, tokens) -> int:
    """每个关键字都必须命中：非中文按整体子串，中文拆单字全部在场即算命中。
    连续出现加分更多，用于结果排序。返回 -1 表示不命中。"""
    score = 0
    for tok in tokens:
        t = re.sub(r"\s+", "", tok).upper()
        if not t:
            continue
        if t in hay:
            score += len(t) * 2
            continue
        cjk = [c for c in t if _CJK_RE.match(c)]
        rest = "".join(c for c in t if not _CJK_RE.match(c))
        if (rest and rest not in hay) or any(c not in hay for c in cjk):
            return -1
        score += len(cjk)
    return score


@app.get("/api/search")
def search(q: str, project: int = 1, scope: Literal["all", "volumes", "drawings"] = "all",
           root: str | None = None):
    tokens = [t for t in re.split(r"\s+", q.strip()) if t]
    if not tokens:
        return {"q": q, "entry_groups": [], "loose_files": [], "volume_hits": []}
    filters = f"({db.project_filter(project)})"
    if root is not None:
        filters += " AND v.scan_root = :root"
    params = {"pid": project, "root": root}
    with db.connect() as conn:
        entry_rows = [dict(r) for r in conn.execute(
            f"""SELECT e.id, e.seq, e.drawing_no, e.title, e.rev, e.page,
                      v.id AS volume_id, v.folder_name, v.folder_path, v.code,
                      v.title AS volume_title, v.date_tag, v.rev_tag, v.scanned_at,
                      v.project
               FROM entries e JOIN volumes v ON v.id=e.volume_id
               WHERE {filters}""", params).fetchall()] if scope != "volumes" else []
        for r in entry_rows:
            r["files"] = [dict(f) for f in conn.execute(
                "SELECT id, filename, path, ext, size, mtime FROM files WHERE matched_entry_id=?",
                (r["id"],)).fetchall()]
        all_files = [dict(r) for r in conn.execute(
            f"""SELECT f.id, f.filename, f.path, f.ext, f.size, v.id AS volume_id,
                      v.folder_name, v.folder_path, v.code, v.title AS volume_title,
                      v.date_tag, v.rev_tag, v.project
               FROM files f JOIN volumes v ON v.id=f.volume_id
               WHERE {filters} AND f.matched_entry_id IS NULL AND f.filename <> v.ml_file""",
            params).fetchall()] if scope != "volumes" else []
        volume_rows = [dict(r) for r in conn.execute(
            f"""SELECT id, folder_name, folder_path, code, title, date_tag, rev_tag,
                      project, parse_status, ml_file, ml_raw_text
               FROM volumes v
               WHERE {filters}""", params).fetchall()] if scope != "drawings" else []
        for r in volume_rows:
            r["entry_count"] = conn.execute(
                "SELECT COUNT(*) FROM entries WHERE volume_id=?", (r["id"],)).fetchone()[0]

    def pick(rows, own_fn, extra_fn):
        """命中条件：所有关键字在 自身+所在册 字段合集中满足；
        排序：自身字段（图号/图名/文件名）命中的权重远高于册级字段。"""
        out = []
        for r in rows:
            own, extra = own_fn(r), extra_fn(r)
            if _match_score(own + extra, tokens) < 0:
                continue
            rank = max(_match_score(own, tokens), 0) * 3 + max(_match_score(extra, tokens), 0)
            r["_score"] = rank
            out.append(r)
        out.sort(key=lambda r: r["_score"], reverse=True)
        for r in out:
            r.pop("_score", None)
        return out

    from .scanner import is_ml_file as _is_ml
    all_files = [f for f in all_files if not _is_ml(f["filename"])]  # ML 目录文件不算散文件
    matched_entries = pick(
        entry_rows,
        lambda r: _haystack(r["drawing_no"], r["title"]),
        lambda r: "" if scope == "drawings" else _haystack(r["folder_name"], r["folder_path"], r["code"],
                            r["volume_title"], r["project"]))
    loose_files = pick(
        all_files,
        lambda r: _haystack(r["filename"]),
        lambda r: "" if scope == "drawings" else _haystack(r["folder_name"], r["folder_path"], r["code"],
                            r["volume_title"], r["project"]))
    volume_hits = pick(
        volume_rows,
        lambda r: _haystack(r["folder_name"], r["title"], r["code"], r["project"], r["rev_tag"]),
        lambda r: "" if scope == "volumes" else _haystack(r["ml_raw_text"]))
    for r in volume_hits:
        r.pop("ml_raw_text", None)
        if r.get("ml_file"):
            r["ml_path"] = os.path.join(r["folder_path"], r["ml_file"])
    attached = {f["id"] for r in matched_entries for f in r["files"]}
    loose_files = [f for f in loose_files if f["id"] not in attached]
    return {"q": q, "entry_groups": versioning.group_entry_hits(matched_entries),
            "loose_files": loose_files, "volume_hits": volume_hits}


@app.get("/api/search/libraries")
def search_libraries(project: int = 1):
    """列出当前项目有索引记录的导入根目录，沿用册列表的自定义名称。"""
    pf = db.project_filter(project)
    with closing(db.connect()) as conn:
        return [dict(r) for r in conn.execute(
            f"""SELECT DISTINCT v.scan_root AS root, n.name
                FROM volumes v LEFT JOIN folder_names n ON n.scan_root = v.scan_root
                WHERE ({pf}) AND v.scan_root IS NOT NULL AND v.scan_root <> ''
                ORDER BY v.scan_root""", {"pid": project})]


@app.get("/api/folders")
def get_folder_names():
    with db.connect() as conn:
        return {r["scan_root"]: r["name"] for r in
                conn.execute("SELECT scan_root, name FROM folder_names").fetchall()}


@app.post("/api/folders/rename")
def rename_folder(req: FolderRenameReq):
    if not req.root.strip():
        raise HTTPException(400, "文件夹路径不能为空")
    name = req.name.strip()
    with db.connect() as conn:
        if name:
            conn.execute(
                """INSERT INTO folder_names(scan_root, name) VALUES(?, ?)
                   ON CONFLICT(scan_root) DO UPDATE SET name=excluded.name""",
                (req.root, name))
        else:  # 留空 = 恢复默认名（文件夹名）
            conn.execute("DELETE FROM folder_names WHERE scan_root=?", (req.root,))
    return {"ok": True}


@app.get("/api/projects")
def list_projects():
    with db.connect() as conn:
        rows = conn.execute(
            """SELECT p.id, p.name,
                      (SELECT COUNT(*) FROM folder_projects fp WHERE fp.project_id=p.id) AS folders
               FROM projects p ORDER BY p.id""").fetchall()
        return [dict(r) for r in rows]


@app.post("/api/projects")
def create_project(req: ProjectReq):
    name = req.name.strip()
    if not name:
        raise HTTPException(400, "项目名不能为空")
    with db.connect() as conn:
        dup = conn.execute("SELECT id FROM projects WHERE name=?", (name,)).fetchone()
        if dup:
            raise HTTPException(409, f"项目「{name}」已存在")
        cur = conn.execute("INSERT INTO projects(name, created_at) VALUES(?, ?)",
                           (name, time.time()))
        return {"id": cur.lastrowid, "name": name}


@app.post("/api/projects/rename")
def rename_project(req: ProjectRenameReq):
    name = req.name.strip()
    if not name:
        raise HTTPException(400, "项目名不能为空")
    with db.connect() as conn:
        if not conn.execute("SELECT id FROM projects WHERE id=?", (req.id,)).fetchone():
            raise HTTPException(404, "项目不存在")
        dup = conn.execute("SELECT id FROM projects WHERE name=? AND id<>?",
                           (name, req.id)).fetchone()
        if dup:
            raise HTTPException(409, f"项目「{name}」已存在")
        conn.execute("UPDATE projects SET name=? WHERE id=?", (name, req.id))
    return {"ok": True}


@app.post("/api/projects/delete")
def delete_project(req: ProjectDelReq):
    if req.id == 1:
        raise HTTPException(400, "默认项目不能删除")
    with db.connect() as conn:
        n = conn.execute("SELECT COUNT(*) FROM folder_projects WHERE project_id=?",
                         (req.id,)).fetchone()[0]
        if n:
            raise HTTPException(409, f"该项目下还有 {n} 个图纸文件夹，请先把它们归入其他项目")
        conn.execute("DELETE FROM projects WHERE id=?", (req.id,))
    return {"ok": True}


@app.post("/api/folders/assign")
def assign_folder(req: FolderAssignReq):
    if not req.root.strip():
        raise HTTPException(400, "文件夹路径不能为空")
    with db.connect() as conn:
        if not conn.execute("SELECT id FROM projects WHERE id=?", (req.project_id,)).fetchone():
            raise HTTPException(404, "目标项目不存在")
        conn.execute(
            """INSERT INTO folder_projects(scan_root, project_id) VALUES(?, ?)
               ON CONFLICT(scan_root) DO UPDATE SET project_id=excluded.project_id""",
            (req.root, req.project_id))
    return {"ok": True}


class VolumePathReq(BaseModel):
    folder_path: str


class FolderPathReq(BaseModel):
    root: str


@app.post("/api/volumes/delete")
def delete_volume(req: VolumePathReq):
    """从索引移除一册（不删磁盘文件）：重扫跳过，可恢复。"""
    path = req.folder_path.strip()
    if not path:
        raise HTTPException(400, "册路径不能为空")
    with db.connect() as conn:
        row = conn.execute("SELECT folder_name, scan_root FROM volumes WHERE folder_path=?",
                           (path,)).fetchone()
        if not row:
            raise HTTPException(404, "该册不在索引中")
        conn.execute("DELETE FROM volumes WHERE folder_path=?", (path,))
        conn.execute(
            """INSERT INTO ignored_volumes(folder_path, folder_name, scan_root)
               VALUES(?, ?, ?) ON CONFLICT(folder_path) DO NOTHING""",
            (path, row["folder_name"], row["scan_root"]))
    return {"ok": True}


@app.post("/api/folders/delete")
def delete_folder(req: FolderPathReq):
    """把一个导入文件夹下的全部册移出索引（逐册入忽略表，可恢复）。"""
    root = req.root.strip()
    if not root:
        raise HTTPException(400, "文件夹路径不能为空")
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT folder_path, folder_name, scan_root FROM volumes WHERE scan_root=?",
            (root,)).fetchall()
        if not rows:
            raise HTTPException(404, "该文件夹下没有已入库的册")
        for r in rows:
            conn.execute("DELETE FROM volumes WHERE folder_path=?", (r["folder_path"],))
            conn.execute(
                """INSERT INTO ignored_volumes(folder_path, folder_name, scan_root)
                   VALUES(?, ?, ?) ON CONFLICT(folder_path) DO NOTHING""",
                (r["folder_path"], r["folder_name"], r["scan_root"]))
    return {"removed": len(rows)}


@app.post("/api/volumes/restore")
def restore_volume(req: VolumePathReq):
    with db.connect() as conn:
        conn.execute("DELETE FROM ignored_volumes WHERE folder_path=? AND record_deleted=0",
                     (req.folder_path,))
    return {"ok": True}


@app.post("/api/volumes/ignored/delete")
def delete_ignored_record(req: VolumePathReq):
    """清除可恢复记录，仅保留扫描器跳过该册所需的路径。"""
    with closing(db.connect()) as conn, conn:
        conn.execute(
            "UPDATE ignored_volumes SET record_deleted=1, folder_name=NULL, scan_root=NULL "
            "WHERE folder_path=? AND record_deleted=0", (req.folder_path,))
    return {"ok": True}


@app.get("/api/volumes/ignored")
def list_ignored():
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT folder_path, folder_name, scan_root FROM ignored_volumes "
            "WHERE record_deleted=0 ORDER BY folder_name"
        ).fetchall()
        return [dict(r) for r in rows]


class ManualEntryReq(BaseModel):
    drawing_no: str = Field(min_length=1, max_length=200)
    seq: str = Field(default="", max_length=100)
    title: str = Field(default="", max_length=2000)
    rev: str = Field(default="", max_length=100)
    page: str = Field(default="", max_length=100)
    remark: str = Field(default="", max_length=2000)


class CorrectionRevisionReq(BaseModel):
    revision: float


class CorrectionReq(CorrectionRevisionReq):
    title: str = Field(min_length=1, max_length=2000)
    entries: list[ManualEntryReq] = Field(max_length=5000)


@app.get("/api/volumes/{volume_id}/entries")
def volume_entries(volume_id: int):
    with closing(db.connect()) as conn, conn:
        volume = conn.execute("SELECT * FROM volumes WHERE id=?", (volume_id,)).fetchone()
        if not volume:
            raise HTTPException(404, "该册不在索引中，请刷新册列表")
        entries = [dict(r) for r in conn.execute(
            "SELECT * FROM entries WHERE volume_id=? ORDER BY id", (volume_id,))]
        return {"volume": dict(volume), "entries": entries,
                "revision": volume["scanned_at"],
                "files": [dict(r) for r in conn.execute(
                    "SELECT filename, matched_entry_id FROM files WHERE volume_id=? ORDER BY filename",
                    (volume_id,))]}


@app.post("/api/volumes/{volume_id}/correction")
def save_correction(volume_id: int, req: CorrectionReq):
    """仅修改索引；独立保存人工目录，重扫及移除后恢复仍保留。"""
    title = req.title.strip()
    if not title:
        raise HTTPException(400, "册名不能为空")
    entries, seen = [], set()
    for item in req.entries:
        entry = {key: value.strip() for key, value in item.model_dump().items()}
        no = versioning.normalize_no(entry["drawing_no"])
        if not no:
            raise HTTPException(400, "图号不能为空；不需要的行请删除")
        if no in seen:
            raise HTTPException(400, f"图号重复: {no}")
        seen.add(no)
        entry["drawing_no"] = no
        entries.append(entry)
    with closing(db.connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        volume = conn.execute("SELECT * FROM volumes WHERE id=?", (volume_id,)).fetchone()
        if not volume:
            raise HTTPException(404, "该册不在索引中，请刷新册列表")
        if volume["scanned_at"] != req.revision:
            raise HTTPException(409, "该册已被重扫或修改，请关闭编辑器并重新打开")
        now = time.time()
        conn.execute(
            """INSERT INTO manual_corrections(folder_path,title,entries_json,updated_at)
               VALUES(?,?,?,?) ON CONFLICT(folder_path) DO UPDATE SET
               title=excluded.title, entries_json=excluded.entries_json, updated_at=excluded.updated_at""",
            (volume["folder_path"], title, json.dumps(entries, ensure_ascii=False), now))
        files = [dict(r) for r in conn.execute("SELECT * FROM files WHERE volume_id=?", (volume_id,))]
        scanner.replace_volume_entries(conn, volume_id, entries, files, heal=False)
        conn.execute(
            """UPDATE volumes SET title=?,parse_method='manual',parse_status=?,
               parse_error=NULL,scanned_at=? WHERE id=?""",
            (title, "ok" if entries else "empty", now, volume_id))
    return {"ok": True, "entries": len(entries)}


@app.post("/api/volumes/{volume_id}/correction/reset")
def reset_correction(volume_id: int, req: CorrectionRevisionReq):
    """重新识别成功后才移除人工修正；扫描进行中不能同时恢复识别。"""
    with _scan_lock:
        if _scan_state["running"]:
            raise HTTPException(409, "请等待扫描结束后恢复自动识别")
        with closing(db.connect()) as conn:
            volume = conn.execute("SELECT * FROM volumes WHERE id=?", (volume_id,)).fetchone()
            if not volume:
                raise HTTPException(404, "该册不在索引中，请刷新册列表")
            try:
                scanner.scan_volume(conn, volume["folder_path"], lambda _: None,
                                    root=volume["scan_root"], reset_correction=True,
                                    revision=req.revision)
            except Exception as ex:
                raise HTTPException(400, f"恢复识别失败，人工修正已保留: {ex}") from ex
    return {"ok": True}


@app.get("/api/versions")
def version_groups(project: int = 1):
    """同一图号挂了多个文件的，按版本时间线分组返回（旧→新）。"""
    pf = db.project_filter(project)
    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute(
            f"""SELECT e.id AS entry_id, e.drawing_no, e.title, e.rev,
                      v.id AS volume_id, v.folder_name, v.folder_path, v.code,
                      v.title AS volume_title, v.date_tag AS vol_date, v.rev_tag AS vol_rev,
                      v.scan_root,
                      f.id AS file_id, f.filename, f.path, f.size, f.mtime
               FROM entries e
               JOIN volumes v ON v.id = e.volume_id
               JOIN files f ON f.matched_entry_id = e.id
               WHERE ({pf})
               ORDER BY v.code, e.drawing_no""", {"pid": project}).fetchall()]
    groups = {}
    for r in rows:
        key = (r["volume_id"], r["drawing_no"])
        g = groups.setdefault(key, {
            "drawing_no": r["drawing_no"], "title": r["title"], "rev": r["rev"],
            "folder_name": r["folder_name"], "folder_path": r["folder_path"],
            "volume_title": r["volume_title"], "code": r["code"],
            "vol_date": r["vol_date"], "vol_rev": r["vol_rev"],
            "scan_root": r["scan_root"], "versions": []})
        stem = versioning.normalize_no(Path(r["filename"]).stem)
        date_tag, note = versioning.parse_version_suffix(r["drawing_no"], stem)
        g["versions"].append({
            "filename": r["filename"], "path": r["path"], "size": r["size"],
            "mtime": r["mtime"], "ver_date": date_tag, "note": note,
            "is_base": date_tag is None and note is None})
    out = []
    for g in groups.values():
        if len(g["versions"]) < 2:
            continue
        g["versions"].sort(key=lambda v: (v["ver_date"] or "0000.00.00", v["mtime"]))
        out.append(g)
    out.sort(key=lambda g: (g["code"] or "", g["drawing_no"]))
    return {"groups": out, "total": len(out)}


@app.get("/api/inventory")
def get_inventory(project: int = 1):
    with db.connect() as conn:
        return inventory.build_inventory(conn, project)


@app.get("/api/inventory/export")
def export_inventory(project: int = 1):
    with db.connect() as conn:
        inv = inventory.build_inventory(conn, project)
    data = inventory.make_xlsx(inv)
    fname = f"图纸清册_{datetime.now():%Y%m%d_%H%M}.xlsx"
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fname)}"})


@app.post("/api/open")
def open_path(req: OpenReq):
    p = req.path
    if not os.path.exists(p):
        raise HTTPException(404, f"路径不存在: {p}")
    if req.select:
        subprocess.Popen(["explorer", "/select,", os.path.normpath(p)])
    else:
        os.startfile(p)  # noqa: S606 本地单机工具，默认程序打开
    return {"ok": True}


app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
