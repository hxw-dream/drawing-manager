/* 公共：侧边栏注入 + 主题切换 + 项目选择器（所有页面共用） */
(function () {
  const h = document.documentElement;
  // 目录原文常把两种语言排在同一行；仅处理展示，人工编辑仍使用原文。
  const han = /\p{Script=Han}/u;
  function technicalText(text) {
    const words = text.match(/[A-Za-z]+/g) || [];
    return words.every(word => (/^[A-Z]{1,4}$/.test(word)
      || /^(?:V|A|m|kV|kVA|kW|mm|cm|mA|Hz|kHz|Modbus|Ethernet)$/i.test(word))
      && !/^(?:of|for|the|and|with|room|plan|list|note)$/i.test(word));
  }

  window.dmDrawingTitle = function (raw) {
    const title = String(raw || "").trim();
    if (!han.test(title)) return title ? "暂无中文图名" : "—";
    return title.replace(/[^\p{Script=Han}]+/gu, (part, offset) => {
      if (technicalText(part)) return part;
      // 英文译名两端可能紧邻中文的编号、单位或右括号。
      const left = offset > 0 ? part.match(/^[^\s/／|｜]+/)?.[0] : "";
      const right = offset + part.length < title.length ? part.match(/[^\s/／|｜]+$/)?.[0] : "";
      return [left, right].filter(s => s && technicalText(s)).join(" ") || " ";
    }).replace(/\s+/g, " ").trim().replace(/^[|｜/／:：;；\s]+|[|｜/／:：;；\s]+$/g, "");
  };
  const systemTheme = window.matchMedia("(prefers-color-scheme: dark)");
  function syncTheme() {
    const saved = localStorage.getItem("dm_theme");
    const mode = saved === "dark" || saved === "light" ? saved : "system";
    h.classList.toggle("dark", mode === "dark" || (mode === "system" && systemTheme.matches));
    document.querySelectorAll("#themeSeg .segopt").forEach(button =>
      button.setAttribute("aria-pressed", String(button.dataset.mode === mode)));
  }
  syncTheme();
  systemTheme.addEventListener("change", syncTheme);
  window.addEventListener("storage", event => {
    if (event.key === "dm_theme" || event.key === null) syncTheme();
  });

  const SUN = '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg>';
  const MOON = '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>';
  const NAVS = [
    { hash: "search", label: "搜索", icon: '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>' },
    { hash: "scan", label: "扫描入库", icon: '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/><path d="M21 17v2a2 2 0 0 1-2 2h-2"/><path d="M7 21H5a2 2 0 0 1-2-2v-2"/><path d="M7 12h10"/></svg>' },
    { hash: "projects", label: "项目管理", icon: '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/></svg>' },
    { hash: "volumes", label: "册列表", icon: '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/></svg>' },
    { hash: "versions", label: "版本对比", icon: '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m16 3 4 4-4 4"/><path d="M20 7H4"/><path d="m8 21-4-4 4-4"/><path d="M4 17h16"/></svg>' },
    { hash: "inventory", label: "图纸清册", icon: '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="8" y="2" width="8" height="4" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><path d="M12 11h4"/><path d="M12 16h4"/><path d="M8 11h.01"/><path d="M8 16h.01"/></svg>' },
  ];

  window.dmBindSidebar = function () {
    if (document.getElementById("sidebar")) return;
    const aside = document.createElement("aside");
    aside.id = "sidebar";
    aside.className = "sidebar";
    aside.innerHTML = `
      <div class="sb-logo" title="工程图纸文件管理"><span class="brand-sheet" aria-hidden="true"></span><span class="sb-label">工程图纸管理</span></div>
      <div class="sb-proj"><label for="projSel">当前项目</label><select id="projSel" class="projsel" title="切换项目"></select></div>
      <nav class="sb-nav" aria-label="主要功能">
        ${NAVS.map(n => `<a class="sb-link" data-view="${n.hash}" href="#${n.hash}" title="${n.label}">${n.icon}<span class="sb-label">${n.label}</span></a>`).join("")}
      </nav>
      <div class="sb-foot">
        <button type="button" id="runtimeBtn" aria-label="运行信息" title="运行信息">ⓘ<span class="sb-label"> 运行信息</span></button>
        <div class="themeseg" id="themeSeg" role="group" aria-label="外观主题">
          <button type="button" class="segopt" data-mode="light" aria-pressed="false" title="浅色主题">${SUN}<span class="seglabel">浅色</span></button>
          <button type="button" class="segopt" data-mode="dark" aria-pressed="false" title="深色主题">${MOON}<span class="seglabel">深色</span></button>
          <button type="button" class="segopt" data-mode="system" aria-pressed="false" title="跟随系统">
            <svg aria-hidden="true" viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="1.5" y="2" width="13" height="9" rx="1.5"/><path d="M8 11v3m-3 0h6"/></svg><span class="seglabel">跟随系统</span></button>
        </div>
        <button type="button" id="sbAuto" class="sb-auto" aria-pressed="false" title="收起后鼠标悬停自动展开">
          <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 12h10"/><path d="m13 6 6 6-6 6"/><path d="m3 6 3 3-3 3"/></svg><span class="sb-label">悬停展开</span>
        </button>
        <button type="button" id="sbToggle" class="sb-collapse" title="收起侧边栏">«<span class="sb-label"> 收起</span></button>
      </div>`;
    const content = document.createElement("div");
    content.className = "content";
    document.body.prepend(aside);
    document.body.appendChild(content);
    const header = document.querySelector("body > header");
    const main = document.querySelector("body > main");
    if (header) content.appendChild(header);
    if (main) content.appendChild(main);
    // 收起状态持久化
    const apply = (c) => {
      document.body.classList.toggle("sb-collapsed", c);
      aside.querySelector("#sbToggle").innerHTML =
        c ? '»' : '«<span class="sb-label"> 收起</span>';
      aside.querySelector("#sbToggle").title = c ? "展开侧边栏" : "收起侧边栏";
    };
    apply(localStorage.getItem("dm_sidebar") === "1");
    aside.querySelector("#sbToggle").onclick = () => {
      const c = document.body.classList.toggle("sb-collapsed");
      localStorage.setItem("dm_sidebar", c ? "1" : "0");
      apply(c);
    };
    // 悬停自动展开：收起态下鼠标进入侧边栏临时展开，移出收起
    const syncAuto = () => {
      const on = localStorage.getItem("dm_autoexpand") === "1";
      document.body.classList.toggle("sb-auto-on", on);
      const btn = aside.querySelector("#sbAuto");
      btn.setAttribute("aria-pressed", String(on));
      btn.title = on ? "悬停自动展开：已开启（点击关闭）" : "悬停自动展开：已关闭（点击开启）";
      if (!on) document.body.classList.remove("sb-hover");
    };
    aside.addEventListener("mouseenter", () => {
      if (localStorage.getItem("dm_autoexpand") === "1"
          && document.body.classList.contains("sb-collapsed")) {
        document.body.classList.add("sb-hover");
      }
    });
    aside.addEventListener("mouseleave", () => {
      document.body.classList.remove("sb-hover");
    });
    aside.querySelector("#sbAuto").onclick = () => {
      const on = localStorage.getItem("dm_autoexpand") === "1";
      localStorage.setItem("dm_autoexpand", on ? "0" : "1");
      syncAuto();
    };
    syncAuto();
  };

  window.dmSetTheme = function (mode) {
    localStorage.setItem("dm_theme", mode);
    syncTheme();
  };

  window.dmBindTheme = function () {
    const seg = document.getElementById("themeSeg");
    if (!seg) return;
    seg.querySelectorAll(".segopt").forEach(b => {
      b.onclick = () => window.dmSetTheme(b.dataset.mode);
    });
    syncTheme();
  };

  window.dmCurrentProject = function () {
    return parseInt(localStorage.getItem("dm_project") || "1", 10) || 1;
  };

  window.dmFillProjects = async function () {
    const sel = document.getElementById("projSel");
    if (!sel) return;
    const list = await (await fetch("/api/projects")).json();
    sel.innerHTML = list.map(p =>
      `<option value="${p.id}">${p.name}（${p.folders} 文件夹）</option>`).join("");
    const saved = window.dmCurrentProject();
    sel.value = list.some(p => p.id === saved) ? saved : 1;
    if (String(sel.value) !== String(saved)) localStorage.setItem("dm_project", sel.value);
    sel.onchange = () => {
      localStorage.setItem("dm_project", sel.value);
      document.dispatchEvent(new Event("dmprojectchange"));
    };
  };
})();

/* ---------- 单页视图切换（hash 路由） ---------- */
const DM_VIEWS = ["search", "scan", "projects", "volumes", "versions", "inventory"];
window.dmCurrentView = function () {
  const v = location.hash.replace("#", "");
  return DM_VIEWS.includes(v) ? v : "search";
};
window.dmShowView = function (name) {
  if (!DM_VIEWS.includes(name)) name = "search";
  DM_VIEWS.forEach(v => {
    const sec = document.getElementById("view-" + v);
    if (sec) sec.hidden = v !== name;
  });
  document.querySelectorAll("#sidebar .sb-link").forEach(a => {
    const active = a.dataset.view === name;
    a.classList.toggle("active", active);
    if (active) {
      a.setAttribute("aria-current", "page");
      const title = name === "search" ? "图纸搜索" : a.textContent.trim();
      document.querySelector(".page-title").textContent = title;
      document.title = title + " · 工程图纸管理";
    } else {
      a.removeAttribute("aria-current");
    }
  });
  const loader = { search: window.dmLoadSearch, scan: window.dmLoadScan, projects: window.dmLoadProjects, volumes: window.dmLoadVolumes,
                   versions: window.dmLoadVersions, inventory: window.dmLoadInventory }[name];
  if (loader) loader();
};
window.dmBindViews = function () {
  window.addEventListener("hashchange", () => window.dmShowView(window.dmCurrentView()));
  document.addEventListener("dmprojectchange", () => window.dmShowView(window.dmCurrentView()));
  window.dmShowView(window.dmCurrentView());
};
