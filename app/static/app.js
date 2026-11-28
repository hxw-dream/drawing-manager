(function () {
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) {
    const error = new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    error.status = r.status;
    throw error;
  }
  return r.json();
}

function fileButton(path, label, { select = false, primary = false } = {}) {
  return `<button type="button" class="${primary ? "primary" : ""}" data-file="${esc(path)}"
    data-select="${select}">${esc(label)}</button>`;
}

function sourcePath(path, select = false) {
  return `<details class="source-path"><summary>来源路径</summary><div class="path">${esc(path)}</div>
    ${fileButton(path, select ? "打开所在文件夹" : "打开文件夹", { select })}</details>`;
}

function catalogButton(volumeId, path, entry) {
  if (!volumeId) return "";
  return `<button type="button" data-catalog="${esc(volumeId)}" data-folder="${esc(path)}"
    data-entry="${esc(entry?.id)}" data-number="${esc(entry?.drawing_no)}">查看整册</button>`;
}

function verMeta({ date_tag, rev_tag, code }, extra = []) {
  const parts = [];
  if (date_tag) parts.push(`📅 ${esc(date_tag)}`);
  if (rev_tag) parts.push(`<span class="badge rev">修订: ${esc(rev_tag)}</span>`);
  if (code) parts.push(`<span class="badge">${esc(code)}</span>`);
  extra.forEach(e => parts.push(e));
  return parts.join(" ");
}

/* ---------- 条目排序 ---------- */
let sortKey = localStorage.getItem("dm_sort_key") || "drawing_no";
let sortDir = localStorage.getItem("dm_sort_dir") || "asc";

function natKey(s) {
  return String(s || "").split(/(\d+)/).map(p => /^\d+$/.test(p) ? parseInt(p, 10) : p);
}
function cmpNat(a, b) {
  const ka = natKey(a), kb = natKey(b);
  for (let i = 0; i < Math.max(ka.length, kb.length); i++) {
    const x = ka[i] ?? "", y = kb[i] ?? "";
    if (x !== y) return x < y ? -1 : 1;
  }
  return 0;
}
function groupDate(g) {
  let t = 0;
  for (const v of g.versions) for (const f of (v.files || [])) t = Math.max(t, f.mtime || 0);
  return t;
}
function groupFileCount(g) {
  return g.versions.reduce((s, v) => s + (v.files || []).length, 0);
}
function sortedGroups(groups) {
  const dir = sortDir === "asc" ? 1 : -1;
  const arr = [...groups];
  if (sortKey === "date")
    arr.sort((a, b) => dir * ((groupDate(a) - groupDate(b)) || cmpNat(a.drawing_no, b.drawing_no)));
  else if (sortKey === "versions")
    arr.sort((a, b) => dir * ((groupFileCount(a) - groupFileCount(b)) || cmpNat(a.drawing_no, b.drawing_no)));
  else
    arr.sort((a, b) => dir * cmpNat(a.drawing_no, b.drawing_no));
  return arr;
}

function renderEntryGroups(groups) {
  if (!groups.length) return "";
  const title = `图纸条目 · ${groups.length} 个图号`;
  return `<div class="section-title">${title}</div>` +
    groups.map(g => {
      const firstTitle = dmDrawingTitle(g.versions[0].title);
      const nVersions = g.versions.length > 1 ? `<span class="badge rev">${g.versions.length} 个版本</span>` : "";
      const onlyFile = groupFileCount(g) === 1;
      const vers = g.versions.map(v => {
        const title = dmDrawingTitle(v.title);
        const files = v.files.map(f => `
          <div class="fileline">
            ${fileButton(f.path, "打开图纸", { primary: onlyFile })}
            <span class="fname">${esc(f.filename)}</span>
            ${sourcePath(f.path, true)}
          </div>`).join("") || `<div class="path">（该版本所在册内没有匹配到文件）</div>`;
        return `
        <div class="ver">
          <div class="result-meta">${esc(v.volume_title || v.folder_name)} ${verMeta(v)}
            ${v.rev ? `<span class="badge">REV ${esc(v.rev)}</span>` : ""}
            ${catalogButton(v.volume_id, v.folder_path, v)}</div>
          ${v.title && title !== firstTitle ? `<div>该版图名 · ${esc(title)}</div>` : ""}
          ${files}
          ${v.files.length ? "" : sourcePath(v.folder_path)}
        </div>`;
      }).join("");
      return `
      <div class="card">
        <h3 class="drawing-heading"><span class="drawing-no">${esc(g.drawing_no)}</span> ${esc(firstTitle)} ${nVersions}</h3>
        ${vers}
      </div>`;
    }).join("");
}

function renderVolumes(vols) {
  if (!vols.length) return "";
  return `<div class="section-title">匹配图册 · ${vols.length} 册</div>` + vols.map(v => `
    <div class="card">
      <h3>${esc(v.title || v.folder_name)} ${v.code ? `<span class="badge">${esc(v.code)}</span>` : ""}</h3>
      <div>${verMeta({ date_tag: v.date_tag, rev_tag: v.rev_tag }, [`${v.entry_count} 条目录`])}</div>
      <div class="fileline">${catalogButton(v.id, v.folder_path)}
        ${v.ml_file ? fileButton(v.ml_path || (v.folder_path + '\\' + v.ml_file), "打开目录文件") : ""}
        ${v.ml_file ? `<span class="fname">${esc(v.ml_file)}</span>` : ""}
        ${sourcePath(v.folder_path)}</div>
    </div>`).join("");
}

function renderLooseFiles(files) {
  if (!files.length) return "";
  return `<div class="section-title">未入目录的文件 · ${files.length} 个</div>` + files.map(f => `
    <div class="card">
      <h3>📄 ${esc(f.filename)}</h3>
      <div>${verMeta(f, [esc(f.folder_name)])}</div>
      <div class="fileline">${fileButton(f.path, "打开文件", { primary: true })}
        ${catalogButton(f.volume_id ?? legacyVolumeIds?.get(f.folder_path), f.folder_path)}
        ${sourcePath(f.path, true)}</div>
    </div>`).join("");
}


let lastData = null;
let lastSearchPath = null;
let searchSerial = 0;
let pendingSearch = null;
let loadingLibraries = null;
let legacyVolumeRoots = null;
let legacyVolumeIds = null;

async function projectLibraries(project) {
  try {
    return { libraries: await api(`/api/search/libraries?project=${project}`), roots: null };
  } catch (error) {
    if (error.status !== 404) throw error;
  }
  // 旧绿色版没有分库搜索接口，按已索引册的确切归属筛选同一项目的结果。
  const [volumes, names] = await Promise.all([api(`/api/volumes?project=${project}`), api("/api/folders")]);
  const roots = new Map(volumes.map(v => [v.folder_path, v.scan_root]));
  const libraries = [...new Set(roots.values())].filter(Boolean).sort()
    .map(root => ({ root, name: names[root] }));
  return { libraries, roots, ids: new Map(volumes.map(v => [v.folder_path, v.id])) };
}

function loadLibraries() {
  const project = dmCurrentProject();
  const select = $("#searchLibrary");
  select.disabled = true;
  const request = projectLibraries(project).then(({ libraries, roots, ids }) => {
    if (loadingLibraries !== request || project !== dmCurrentProject()) return;
    legacyVolumeRoots = roots;
    legacyVolumeIds = ids;
    const selected = select.value;
    const names = libraries.map(({ root, name }) => name || root.split(/[\\/]/).filter(Boolean).pop() || root);
    const counts = new Map();
    for (const name of names) counts.set(name, (counts.get(name) || 0) + 1);
    const options = libraries.map(({ root }, i) => {
      const name = names[i];
      const option = new Option(counts.get(name) > 1 ? `${name}（${root}）` : name, root);
      option.title = root;
      return option;
    });
    select.replaceChildren(new Option("全部图纸库", ""), ...options);
    if (libraries.some(({ root }) => root === selected)) select.value = selected;
  }).catch(() => {
    if (loadingLibraries === request && project === dmCurrentProject()) {
      legacyVolumeRoots = null;
      legacyVolumeIds = null;
      select.replaceChildren(new Option("全部图纸库（列表加载失败）", ""));
    }
  }).finally(() => {
    if (loadingLibraries === request) {
      loadingLibraries = null;
      select.disabled = false;
    }
  });
  loadingLibraries = request;
}

function searchPath() {
  const params = new URLSearchParams({
    q: $("#q").value.trim(), project: dmCurrentProject(), scope: $("#searchScope").value,
  });
  const root = $("#searchLibrary").value;
  if (root) params.set("root", root);
  return `/api/search?${params}`;
}

function clearSearch() {
  searchSerial++;
  if (pendingSearch) pendingSearch.abort();
  pendingSearch = null;
  lastData = null;
  lastSearchPath = null;
  $("#sortbar").style.display = "none";
}

function showSearchStart() {
  $("#results").replaceChildren($("#searchStart").content.cloneNode(true));
}

function renderResults() {
  if (!lastData || lastSearchPath !== searchPath()) return;
  const drawings = $("#searchScope").value === "drawings";
  const groups = drawings ? sortedGroups(lastData.entry_groups) : [];
  $("#sortbar").style.display = groups.length ? "flex" : "none";
  const html = drawings ? renderEntryGroups(groups) + renderLooseFiles(lastData.loose_files)
    : renderVolumes(lastData.volume_hits);
  $("#results").innerHTML = html || `<div class="empty">没有匹配的${drawings ? "图纸" : "图册"}。试试别的关键字，或先扫描入库。</div>`;
}

async function doSearch() {
  const box = $("#results");
  clearSearch();
  const serial = searchSerial;
  if (!$("#q").value.trim()) { showSearchStart(); return; }
  box.innerHTML = `<div class="empty">搜索中…</div>`;
  await loadingLibraries;
  if (serial !== searchSerial) return;
  const path = searchPath();
  const controller = new AbortController();
  pendingSearch = controller;
  try {
    const data = await api(path, { signal: controller.signal });
    if (serial !== searchSerial || path !== searchPath()) return;
    const root = $("#searchLibrary").value;
    if (legacyVolumeRoots && root) {
      const inLibrary = row => legacyVolumeRoots.get(row.folder_path) === root;
      data.volume_hits = data.volume_hits.filter(inLibrary);
      data.loose_files = data.loose_files.filter(inLibrary);
      data.entry_groups = data.entry_groups.map(group => ({
        ...group, versions: group.versions.filter(inLibrary),
      })).filter(group => group.versions.length);
    }
    lastData = data;
    lastSearchPath = path;
    renderResults();
  } catch (e) {
    if (serial === searchSerial && e.name !== "AbortError")
      box.innerHTML = `<div class="empty">搜索出错: ${esc(e.message)}</div>`;
  } finally {
    if (serial === searchSerial) pendingSearch = null;
  }
}

document.addEventListener("dmprojectchange", () => {
  clearSearch();
  $("#searchLibrary").replaceChildren(new Option("全部图纸库", ""));
  showSearchStart();
});

/* ---------- 扫描 ---------- */
let pollTimer = null;

const STATUS_LABEL = {
  empty: "目录未解析",
  failed: "解析失败",
  dwg_unsupported: "ML 非 PDF",
};

function renderScanIssues(report) {
  const box = $("#scanissues");
  const problems = (report?.volumes || [])
    .filter(v => v.status !== "ok")
    .map(v => ({
      name: (v.folder || "").split(/[\\/]/).pop(),
      tag: STATUS_LABEL[v.status] || v.status,
      reason: v.reason || "未记录原因",
    }));
  if (!problems.length) { box.style.display = "none"; box.innerHTML = ""; return; }
  box.style.display = "block";
  box.innerHTML = `<div class="card" style="border-color:#f59e0b">
    <h3>⚠ 扫描发现问题（${problems.length}）</h3>
    ${problems.map(p => `
      <div class="ver">
        <div><span class="badge rev">${esc(p.tag)}</span> <b>${esc(p.name)}</b></div>
        <div class="meta" style="margin-top:2px">原因：${esc(p.reason)}</div>
      </div>`).join("")}
  </div>`;
}

async function pollScan() {
  const st = await api("/api/scan/status");
  const el = $("#scanstatus");
  el.style.display = "block";
  el.textContent = st.log.join("\n") || (st.running ? "扫描启动中…" : "");
  el.scrollTop = el.scrollHeight;
  $("#scanBtn").disabled = st.running;
  const sb = $("#stopBtn");
  if (sb) { sb.style.display = st.running ? "inline-block" : "none"; sb.disabled = false; }
  if (!st.running) {
    clearInterval(pollTimer); pollTimer = null;
    if (st.error) el.textContent += `\n✗ ${st.error}`;
    else if (st.report) {
      const r = st.report;
      el.textContent += `\n✓ 完成：${r.ok} 册成功 / ${r.warn} 警告 / ${r.fail} 失败，${r.total_entries} 条目录条目` +
        (r.unmatched.length ? `\n⚠ 未匹配到目录条目的文件 ${r.unmatched.length} 个（仍可按文件名搜索）` : "");
      renderScanIssues(r);
    }
    return;
  }
  if (!pollTimer) pollTimer = setInterval(pollScan, 800);
}

async function startScan() {
  const root = $("#root").value.trim();
  if (!root) { alert("请填写图纸根目录路径"); return; }
  $("#scanissues").style.display = "none";
  try {
    await api("/api/scan", { method: "POST", headers: { "Content-Type": "application/json" },
                             body: JSON.stringify({ root, project_id: dmCurrentProject() }) });
  } catch (e) {
    const msg = String(e.message || "");
    if (msg.includes("进行中")) {          // 已有扫描在跑：直接跟进进度，不算失败
      pollScan();
      pollTimer = setInterval(pollScan, 800);
      return;
    }
    if (/failed to fetch|networkerror|load failed/i.test(msg)) {
      alert("无法连接本地服务：请双击项目里的 run.bat 启动服务（保持窗口开着），再点扫描。");
      return;
    }
    alert("启动扫描失败: " + msg);
    return;
  }
  pollScan();
  pollTimer = setInterval(pollScan, 800);
}

let readerRequest = 0;

async function readCatalog(button) {
  const dialog = $("#catalogReader");
  const table = $("#readerTable");
  const status = $("#readerStatus");
  const request = ++readerRequest;
  const { catalog, folder, entry, number } = button.dataset;
  $("#readerTitle").textContent = "整册目录";
  table.replaceChildren();
  status.textContent = "读取目录中…";
  dialog.showModal();
  try {
    const { volume, entries, files } = await api(`/api/volumes/${catalog}/entries`);
    if (!dialog.open || request !== readerRequest) return;
    if (volume.folder_path !== folder) throw new Error("索引已更新，请返回后重新搜索。");
    $("#readerTitle").textContent = volume.title || volume.folder_name;
    const matchedFiles = new Map();
    for (const file of files) {
      if (!file.matched_entry_id) continue;
      if (!matchedFiles.has(file.matched_entry_id)) matchedFiles.set(file.matched_entry_id, []);
      matchedFiles.get(file.matched_entry_id).push(file.filename);
    }
    const current = entries.find(row => String(row.id) === entry && row.drawing_no === number);
    status.textContent = [volume.code, `整册目录 · ${entries.length} 条`,
      current ? `已定位 · ${current.drawing_no}` : entry ? "原条目已更新，请重新搜索" : ""
    ].filter(Boolean).join("　");
    if (!entries.length) return;
    const rows = entries.map(row => {
      const buttons = (matchedFiles.get(row.id) || []).map(name => {
        const separator = volume.folder_path.includes("\\") ? "\\" : "/";
        const path = volume.folder_path.replace(/[\\/]$/, "") + separator + name;
        return fileButton(path, name);
      }).join(" ");
      return `<tr ${row === current ? 'aria-current="true"' : ""}>
        <td>${esc(row.seq)}</td><td class="no">${esc(row.drawing_no)}</td><td>${esc(dmDrawingTitle(row.title))}</td>
        <td>${esc(row.rev)}</td><td>${esc(row.page)}</td><td>${esc(row.remark)}</td>
        <td>${buttons || "—"}</td></tr>`;
    });
    table.innerHTML = `<table><colgroup><col class="reader-seq"><col class="reader-number"><col class="reader-title">
      <col class="reader-rev"><col class="reader-page"><col class="reader-remark"><col></colgroup>
      <thead><tr><th>序号</th><th>图号</th><th>图名</th><th>版本</th>
      <th>页码</th><th>备注</th><th>打开图纸</th></tr></thead><tbody>${rows.join("")}</tbody></table>`;
    const target = table.querySelector('[aria-current="true"]');
    table.scrollTop = target ? target.getBoundingClientRect().top - table.getBoundingClientRect().top
      + table.scrollTop - (table.clientHeight - target.clientHeight) / 2 : 0;
  } catch (error) {
    if (request === readerRequest) status.textContent = "无法读取整册目录：" + error.message;
  }
}

async function runtimeInfo() {
  const installedDir = document.querySelector('meta[name="dm-installed-dir"]')?.content;
  if (!installedDir) return api("/api/runtime");
  // 已发布的旧程序无法返回进程路径；部署时记录目录，版本和册数每次打开都重新读取。
  const [service, projects] = await Promise.all([api("/api/version"), api("/api/projects")]);
  const volumes = await Promise.all(projects.map(p => api(`/api/volumes?project=${p.id}`)));
  return { version: service.version, volume_count: new Set(volumes.flat().map(v => v.id)).size,
    program_dir: installedDir, index_path: installedDir + "\\data\\index.db", recorded: true };
}

async function showRuntime() {
  const box = $("#runtimeData");
  box.textContent = "正在读取本机服务信息…";
  $("#runtimeDialog").showModal();
  try {
    const info = await runtimeInfo();
    const rows = [
      ["程序版本", "v" + info.version], ["界面版本", $('meta[name="dm-ui-version"]').content],
      ["索引册数（全部项目）", `${info.volume_count} 册`],
      ["程序目录", info.program_dir], ["索引文件", info.index_path],
    ];
    box.innerHTML = `<dl>${rows.map(([label, value]) =>
      `<dt>${label}</dt><dd>${esc(value)}</dd>`).join("")}</dl>` +
      (info.recorded ? '<p class="meta">目录为本次安装时核对的位置。移动绿色版后，以实际启动目录为准。</p>' : "");
  } catch (error) { box.textContent = "无法读取运行信息：" + error.message; }
}

/* 侧栏和表单均已就绪后再绑定。 */
document.addEventListener("DOMContentLoaded", () => {
  $("#runtimeBtn").onclick = showRuntime;
  async function handleFileClick(event) {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.dataset.catalog) return readCatalog(button);
    if (!button.dataset.file) return;
    try {
      await api("/api/open", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: button.dataset.file, select: button.dataset.select === "true" }) });
    } catch (error) { alert("打开失败：" + error.message); }
  }
  $("#results").addEventListener("click", handleFileClick);
  $("#readerTable").addEventListener("click", handleFileClick);
  const scopeSelect = $("#searchScope");
  const savedScope = localStorage.getItem("dm_search_scope");
  scopeSelect.value = ["drawings", "volumes"].includes(savedScope) ? savedScope : "drawings";
  function updateSearchHint() {
    $("#q").placeholder = scopeSelect.value === "volumes"
      ? "搜册名、卷册号… 如：供水系统 / D0920"
      : "搜图号、图名、文件名… 如：照明布置 / 泵房接线";
  }
  updateSearchHint();
  scopeSelect.onchange = () => {
    localStorage.setItem("dm_search_scope", scopeSelect.value);
    updateSearchHint();
    doSearch();
  };
  $("#searchLibrary").onchange = doSearch;
  $("#searchForm").onsubmit = e => {
    e.preventDefault();
    doSearch();
  };
  $("#q").addEventListener("input", () => {
    clearSearch();
    if ($("#q").value.trim()) $("#results").innerHTML = `<div class="empty">按回车或点击搜索。</div>`;
    else showSearchStart();
  });

  /* 排序控件 */
  $("#sortKey").value = sortKey;
  $("#sortDir").textContent = sortDir === "asc" ? "递增 ↑" : "递减 ↓";
  $("#sortKey").onchange = (e) => {
    sortKey = e.target.value;
    localStorage.setItem("dm_sort_key", sortKey);
    renderResults();
  };
  $("#sortDir").onclick = () => {
    sortDir = sortDir === "asc" ? "desc" : "asc";
    localStorage.setItem("dm_sort_dir", sortDir);
    $("#sortDir").textContent = sortDir === "asc" ? "递增 ↑" : "递减 ↓";
    renderResults();
  };
  $("#scanBtn").onclick = startScan;
  $("#stopBtn").onclick = async () => {
    $("#stopBtn").disabled = true;
    try { await api("/api/scan/stop", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: "{}" }); }
    catch (e) { alert(String(e.message)); $("#stopBtn").disabled = false; }
  };

  api("/api/scan/status").then(st => {
    if (st.last_root) $("#root").value = st.last_root;
    if (st.running || st.log.length) pollScan();
  }).catch(() => {});
});

window.dmLoadSearch = function () {
  loadLibraries();
  if ($("#q").value.trim()) return doSearch();
  showSearchStart();
};

window.dmLoadScan = function () {
  api("/api/scan/status").then(st => {
    if (st.running || st.log.length) pollScan();
  }).catch(() => {});
};
})();
