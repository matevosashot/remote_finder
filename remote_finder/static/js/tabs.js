// Tabs inside the window, like Finder's: each keeps its folder, its back/forward history and its
// selection. The bar shows once there are two. Kept in sessionStorage, so a reload brings them back;
// a new browser tab starts with one. Dropping items on a tab moves them into its folder, and holding
// a drag over a tab opens it.
import * as A from "./actions.js";
import { ICONS } from "./icons.js";
import { navigate } from "./nav.js";
import { bindDropTarget } from "./selection.js";
import { on, state } from "./state.js";
import { basename, dirname, h } from "./util.js";

const KEY = "remote-finder.tabs";
const SPRING_MS = 700;

let tabs = [];
let active = 0;
let bar = null;

const blank = (path) => ({ path, back: [], fwd: [], sel: [] });

/** Before the first navigate: restore the tabs of a reload, the active one at the address's folder. */
export function initTabs(host, start) {
  bar = host;
  const how = performance.getEntriesByType?.("navigation")[0]?.type;
  let saved = null;
  if (how === "reload" || how === "back_forward") {
    try { saved = JSON.parse(sessionStorage.getItem(KEY)); } catch {}
  }
  if (saved?.tabs?.length) {
    tabs = saved.tabs;
    active = Math.max(0, Math.min(saved.active, tabs.length - 1));
  } else {
    tabs = [blank(start)];
  }
  tabs[active].path = start;
  state.tab = tabs[active];
  on("path", () => { state.tab.path = state.path; save(); render(); });
  bindDropTarget(bar, A.dropOn, (e) => {
    const el = e.target.closest(".tab[data-target]");
    return el ? { path: el.dataset.target, el } : null;
  });
  springLoad();
  render();
}

function save() {
  try { sessionStorage.setItem(KEY, JSON.stringify({ tabs, active })); } catch {}
}

export const tabCount = () => tabs.length;

/** A new tab at the end, on `path` (default: this folder). */
export function newTab(path = state.path, { activate = true } = {}) {
  tabs.push(blank(path));
  if (activate) show(tabs.length - 1);
  else { save(); render(); }
}

export function switchTab(i) {
  if (i !== active && tabs[i]) show(i);
}

/** The tab before or after the active one, wrapping around. */
export const cycleTab = (delta) => switchTab((active + delta + tabs.length) % tabs.length);

export function closeTab(i = active) {
  if (tabs.length < 2 || !tabs[i]) return;
  tabs.splice(i, 1);
  if (i === active) return show(Math.min(i, tabs.length - 1), { keep: false });
  if (i < active) active--;
  save();
  render();
}

function show(i, { keep = true } = {}) {
  const cur = tabs[active];
  if (keep && cur) cur.sel = [...state.selection];
  active = i;
  const t = state.tab = tabs[i];
  save();
  render();
  navigate(t.path, { push: false, select: t.sel })
    .catch(() => navigate(dirname(t.path), { push: false, quiet: true }));
}

function render() {
  if (!bar) return;
  bar.hidden = tabs.length < 2;
  if (bar.hidden) return bar.replaceChildren();
  bar.replaceChildren(...tabs.map((t, i) => h("div", {
    class: `tab ${i === active ? "on" : ""}`, "data-target": t.path, title: t.path,
    onclick: () => switchTab(i),
    onmousedown: (e) => { if (e.button === 1) e.preventDefault(); },  // no autoscroll
    onauxclick: (e) => { if (e.button === 1) closeTab(i); },
  },
  h("button", { class: "tab-close", title: "Close Tab (Alt+W)", html: ICONS.close,
    onclick: (e) => { e.stopPropagation(); closeTab(i); } }),
  h("span", { class: "tab-label" }, basename(t.path) || state.host || "/"))),
  h("button", { class: "tab-new", title: "New Tab (Alt+T)", html: ICONS.plus, onclick: () => newTab() }));
}

/** Hold a drag over a tab to open it, so the items can go into a folder inside it. */
function springLoad() {
  let over = null, timer = 0;
  const reset = (el = null) => { clearTimeout(timer); over = el; };
  bar.addEventListener("dragover", (e) => {
    const el = e.target.closest(".tab:not(.on)");
    if (el === over) return;
    reset(el);
    if (el) timer = setTimeout(() => switchTab([...bar.querySelectorAll(".tab")].indexOf(el)), SPRING_MS);
  });
  bar.addEventListener("dragleave", (e) => { if (!bar.contains(e.relatedTarget)) reset(); });
  bar.addEventListener("drop", () => reset());
}
