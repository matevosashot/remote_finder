// App shell: toolbar, breadcrumbs, view switching, preview pane, status bar, bootstrap.
import * as A from "./actions.js";
import { get } from "./api.js";
import { panelEdge } from "./colresize.js";
import { modal } from "./dialogs.js";
import { backgroundMenu, crumbMenu, itemMenu } from "./contextmenu.js";
import { ICONS } from "./icons.js";
import { goToPath, initKeyboard } from "./keyboard.js";
import { exitSearch, goBack, goForward, loadMore, navigate, pageSize, pathFromHash, rebuildItems, screenful, startSearch, stopLoading, syncListing } from "./nav.js";
import { renderPreview } from "./preview.js";
import { bindDropTarget, bindItems } from "./selection.js";
import { loadSettings, saveSettingsNow, setOption } from "./settings.js";
import { initSidebar } from "./sidebar.js";
import { emit, on, selectedEntries, state } from "./state.js";
import { initTabs, newTab } from "./tabs.js";
import { initTerminal, toggleTerminal } from "./terminal.js";
import { K, ancestors, basename, fmtSize, h, isInside } from "./util.js";
import { moreControls } from "./views/common.js";
import { ColumnsView } from "./views/columns.js";
import { GalleryView } from "./views/gallery.js";
import { IconsView } from "./views/icons.js";
import { ListView } from "./views/list.js";

const VIEWS = { icons: IconsView, list: ListView, columns: ColumnsView, gallery: GalleryView };
let view = null;
const el = {};

function buildShell() {
  const btn = (name, title, onclick, cls = "") => h("button", { class: `tb-btn ${cls}`, title, html: ICONS[name], onclick, "data-btn": name });
  el.back = btn("back", `Back (${K.mod}[)`, goBack);
  el.fwd = btn("fwd", `Forward (${K.mod}])`, goForward);
  el.crumbs = h("div", { class: "crumbs", title: `Double-click to type a path (${K.mod}${K.shift}G)` });
  el.viewSeg = h("div", { class: "seg" }, Object.keys(VIEWS).map((v, i) =>
    btn(v, `${v[0].toUpperCase() + v.slice(1)} (${K.alt}${i + 1})`, () => setOption("view", v))));
  el.size = h("input", { type: "range", class: "size-slider", min: 16, max: 256, step: 4, title: "Icon size",
    oninput: (e) => setOption("iconSize", +e.target.value) });
  el.search = h("input", { class: "search", type: "search", placeholder: "Filter · Enter: search subfolders", spellcheck: false });
  el.preview = btn("preview", "Show preview pane", () => setOption("preview", !state.preview));
  el.hidden = btn("hidden", `Show hidden files (${K.mod}${K.shift}.)`, () => setOption("showHidden", !state.showHidden));

  const toolbar = h("header", { class: "toolbar" },
    btn("newtab", "New Tab (Alt+T)", () => newTab()),
    h("div", { class: "nav-btns" }, el.back, el.fwd),
    el.crumbs,
    h("div", { class: "spacer" }),
    el.size,
    h("div", { class: "seg-wrap", title: "" }, el.viewSeg),  // shows the current view; the others on hover
    h("div", { class: "tb-group" },
      btn("newfolder", `New folder (${K.alt}${K.shift}N)`, () => A.newFolder()),
      btn("upload", "Upload files (drag & drop works too)", () => import("./upload.js").then((u) => u.pickFiles(state.path))),
      btn("goto", `Go to a folder or file (${K.mod}${K.shift}G)`, () => goToPath()),
      el.hidden, el.preview,
      btn("terminal", "Terminal (Ctrl+`)", () => toggleTerminal())),
    h("div", { class: "search-wrap", html: ICONS.search }, el.search));

  el.sidebar = h("aside", { class: "sidebar" });
  el.viewHost = h("div", { class: "view-host" });
  el.pane = h("aside", { class: "preview-pane", hidden: true });
  el.more = h("div", { class: "more-bar", hidden: true });
  el.content = h("div", { class: "content" }, h("div", { class: "view-col" }, el.viewHost, el.more),
    panelEdge(el.pane, "pane.previewWidth", { side: "left", min: 220, max: () => el.content.getBoundingClientRect().width - 260 }), el.pane);
  el.workspace = h("div", { class: "workspace dock-bottom" }, el.content);
  el.statusL = h("span", {});
  el.statusR = h("span", {});
  const gear = h("button", { class: "status-gear", title: "Settings", html: ICONS.gear, onclick: settingsDialog });
  const status = h("footer", { class: "statusbar" }, gear, el.statusL, h("div", { class: "spacer" }), el.statusR);
  el.tabs = h("nav", { class: "tabbar", hidden: true });
  document.body.append(h("div", { class: "app" }, toolbar, el.tabs, h("div", { class: "main-area" },
    el.sidebar, panelEdge(el.sidebar, "pane.sidebarWidth", { min: 130, max: () => innerWidth * 0.4 }), el.workspace), status));
}

// ---------------------------------------------------------------- views

const effectiveView = () => (state.search && state.view === "columns" ? "list" : state.view);

function setView(name) {
  if (view?.name === name) return view.render();
  view?.destroy();
  view = new VIEWS[name]();
  el.viewHost.className = `view-host view-${name}`;
  view.mount(el.viewHost);
  view.render();
  if (state.focus) view.reveal(state.focus);
  syncToolbar();
}

function syncToolbar() {
  el.viewSeg.querySelectorAll(".tb-btn").forEach((b) => b.classList.toggle("on", b.dataset.btn === effectiveView()));
  el.size.hidden = effectiveView() !== "icons";
  el.size.value = state.iconSize;
  el.preview.classList.toggle("on", state.preview);
  el.hidden.classList.toggle("on", state.showHidden);
  el.back.disabled = !state.tab.back.length;
  el.fwd.disabled = !state.tab.fwd.length;
  el.pane.hidden = !state.preview || effectiveView() === "columns" || effectiveView() === "gallery";
}

function drawCrumbs() {
  const segs = ancestors(state.path).map((path, i) => ({ path, label: i ? basename(path) : state.host || "/" }));
  el.crumbs.replaceChildren(...segs.flatMap((s, i) => [
    ...(i ? [h("span", { class: "crumb-sep", html: ICONS.chevron })] : []),
    h("button", { class: `crumb ${i === segs.length - 1 ? "last" : ""}`, "data-target": s.path, title: s.path,
      onclick: () => s.path !== state.path && navigate(s.path) },
      i === 0 ? h("span", { class: "crumb-icon", html: ICONS.root }) : null, s.label),
  ]));
  el.crumbs.scrollLeft = el.crumbs.scrollWidth;
}

function updatePane() {
  if (el.pane.hidden) return;
  const sel = selectedEntries();
  const entry = sel.length === 1 ? sel[0] : null;
  if (el.pane._path === entry?.path && entry) return;
  el.pane._path = entry?.path;
  const box = h("div", {});
  el.pane.replaceChildren(box);
  renderPreview(box, entry, "pane");
}

function updateStatus() {
  const n = state.items.filter((i) => i.kind !== "placeholder").length;
  const s = state.selection.size;
  let left;
  if (state.search) {
    left = `${state.search.results.length.toLocaleString()} result(s) for “${state.search.q}” in ${state.search.root}` +
      (state.search.running ? ` — searching… (${state.search.scanned.toLocaleString()} scanned)` : "");
  } else {
    const l = state.listing;
    const of = l && !l.complete ? ` of ${l.total.toLocaleString()}` : "";
    left = `${n.toLocaleString()}${of} item${n === 1 && !of ? "" : "s"}${state.filter ? ` matching “${state.filter}”` : ""}`;
    if (state.listing && !state.listing.writable) left += " · read-only";
  }
  if (s) {
    const bytes = selectedEntries().reduce((a, e) => a + (e.kind === "file" ? e.size : 0), 0);
    left += ` · ${s.toLocaleString()} selected${bytes ? ` (${fmtSize(bytes)})` : ""}`;
  }
  el.statusL.textContent = left;
  const disk = state.disks.filter((d) => isInside(state.path, d.mount)).sort((a, b) => b.mount.length - a.mount.length)[0];
  el.statusR.textContent = disk ? `${fmtSize(disk.free)} available on ${disk.mount}` : "";
}

/** Under a big folder shown a page at a time: how much is shown, Show More, Show All (and Stop). */
let moreTimer = null;
function updateMore() {
  const l = state.listing;
  const p = l?.pending || l;  // a new sort being fetched while the old rows show
  clearTimeout(moreTimer);
  // most loads finish in a blink: leave the bar alone unless one takes a while
  if (p?.loading && performance.now() - p.since < 400) { moreTimer = setTimeout(updateMore, 420); return; }
  const show = l && !state.search && (p.loading || !l.complete);
  el.more.hidden = !show;
  if (show) el.more.replaceChildren(...moreControls(l, p, pageSize(), { more: () => loadMore(false), all: () => loadMore(true), stop: stopLoading }));
}

/** Bottom-left gear: how big folders load. */
async function settingsDialog() {
  const fits = screenful();
  const num = (value, auto) => h("input", { class: "text set-num", type: "number", min: 1, step: 1, value: value ?? "", placeholder: `Auto: ${auto}` });
  const out = await modal((close) => {
    const parts = h("input", { type: "radio", name: "set-load", checked: !state.loadAll });
    const all = h("input", { type: "radio", name: "set-load", checked: state.loadAll });
    const page = num(state.pageFiles, `${Math.max(50, 4 * fits)}, 4 screens`);
    const sub = num(state.subPageFiles, `${Math.max(10, Math.ceil(fits / 2))}, half a screen`);
    const sync = () => { page.disabled = sub.disabled = all.checked; };
    parts.onchange = all.onchange = sync;
    sync();
    const count = (input) => (input.value.trim() ? Math.max(1, Math.round(Number(input.value))) || null : null);
    return [
      h("h3", {}, "Settings"),
      h("div", { class: "set-group" }, h("div", { class: "set-title" }, "Big folders"),
        h("label", { class: "check" }, parts, "Load a part at a time, with Show More and Show All"),
        h("label", { class: "check" }, all, "Load everything at once (the list grows as files arrive)"),
        h("table", { class: "info-table set-table" },
          h("tr", {}, h("th", {}, "Files per part of a folder"), h("td", {}, page)),
          h("tr", {}, h("th", {}, "Files per part of an expanded folder"), h("td", {}, sub))),
        h("p", { class: "muted set-note" }, "Leave a number empty to follow the window size. A new sort loads the whole folder, growing as it arrives.")),
      h("div", { class: "dialog-buttons" },
        h("button", { class: "btn", onclick: () => close(null) }, "Cancel"),
        h("button", { class: "btn primary", onclick: () => close({ loadAll: all.checked, pageFiles: count(page), subPageFiles: count(sub) }) }, "Save")),
    ];
  }, { onKey: (e, close) => { if (e.key === "Enter" && e.target.tagName === "INPUT") { e.preventDefault(); e.target.closest(".dialog").querySelector(".btn.primary").click(); } } });
  if (!out) return;
  for (const [k, v] of Object.entries(out)) setOption(k, v);
  saveSettingsNow();
  if (out.loadAll) loadMore(true);  // the rest of this folder too
}

// ---------------------------------------------------------------- wiring

function wire() {
  bindItems(el.viewHost, {
    open: (entry, e) => A.open(entry, e),
    contextmenu: (e, entry) => (entry ? itemMenu(e, entry) : backgroundMenu(e)),
    dropOn: (dest, dt, copy) => A.dropOn(dest, dt, copy),
    bgPath: (e) => view?.bgPathAt?.(e),
    select: (path, e) => (view?.select ? view.select(path, e) : true),
    lookup: (p) => view?.lookup?.(p),
  });
  bindDropTarget(el.crumbs, A.dropOn, (e) => {
    const c = e.target.closest("[data-target]");
    return c ? { path: c.dataset.target, el: c } : null;
  });
  el.crumbs.addEventListener("dblclick", (e) => { if (!e.target.closest(".crumb")) goToPath(); });
  el.crumbs.addEventListener("contextmenu", (e) => {
    e.preventDefault();
    crumbMenu(e, e.target.closest(".crumb")?.dataset.target || null);
  });

  // filter as you type; Enter searches recursively
  el.search.addEventListener("input", () => {
    if (state.search && !el.search.value) return exitSearch();
    if (state.search) return;
    state.filter = el.search.value;
    rebuildItems();
    syncListing();
  });
  el.search.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && el.search.value.trim()) startSearch(el.search.value.trim());
    else if (e.key === "Escape") {
      el.search.value = "";
      state.filter = "";
      exitSearch();
      rebuildItems();
      syncListing();
      el.viewHost.querySelector(".view-bg")?.focus();
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      el.viewHost.querySelector(".view-bg")?.focus();
      view?.key({ key: "ArrowDown" });
    }
  });

  on("items", () => { view?.render(); updateStatus(); updateMore(); });
  on("selection", () => { view?.updateSelection(); updatePane(); updateStatus(); });
  on("reveal", (p) => view?.reveal(p));
  on("clipboard", () => view?.updateSelection());
  on("path", () => {
    drawCrumbs();
    syncToolbar();
    if (!state.search) el.search.value = "";
    if (view?.name === "columns") view.render();
  });
  on("search", () => { setView(effectiveView()); updateStatus(); });
  on("options", (key) => {
    if (key === "view") setView(effectiveView());
    if (key === "iconSize" && view?.name === "icons") view.render();
    if (key === "preview") { syncToolbar(); el.pane._path = undefined; updatePane(); }
    syncToolbar();
  });

  // stop the browser from opening files dropped outside a target
  document.addEventListener("dragover", (e) => e.preventDefault());
  document.addEventListener("drop", (e) => e.preventDefault());
}

async function main() {
  buildShell();
  // the server inlines home and settings into the page (window.RF_BOOT), so a new tab skips those requests
  const [home] = await Promise.all([
    window.RF_BOOT?.home || get("/api/home").catch(() => ({ home: "/", user: "", host: "" })), loadSettings()]);
  Object.assign(state, home);
  A.shareClipboard();
  get("/api/disks").then((d) => { state.disks = d; emit("disks"); updateStatus(); }).catch(() => {});
  initSidebar(el.sidebar);
  initTerminal(el.workspace);
  initKeyboard({ getView: () => view, focusSearch: () => { el.search.focus(); el.search.select(); } });
  wire();
  setView(effectiveView());
  state.historyIdx = history.state?.idx || 1;
  const start = pathFromHash() || state.home;
  initTabs(el.tabs, start);
  try {
    await navigate(start, { push: false });
  } catch {
    // a file in the address (/#/path/to/file): show it in its folder, else fall back to home
    const parent = start.replace(/\/[^/]*$/, "") || "/";
    await navigate(parent, { push: false, select: start }).catch(() => navigate(state.home, { push: false }));
  }
  history.replaceState({ idx: state.historyIdx }, "", location.href);
  el.viewHost.querySelector(".view-bg")?.focus();
  import("./update.js").then((u) => u.checkForUpdate(document.querySelector(".toolbar")));
  import("./fileservers.js").then((f) => f.connectFileServers());
}

main();
