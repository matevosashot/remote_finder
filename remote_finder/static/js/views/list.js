// List view: sortable columns, disclosure triangles, virtualized rows.
import { calcFolderSizes, loadMoreChild, stopChild, subPageSize, toggleExpand } from "../nav.js";
import { focusIndex, indexOf, moveTo } from "../selection.js";
import { sortBy } from "../settings.js";
import { state } from "../state.js";
import { dirname, fmtDate, fmtSize, h, kindLabel, mod } from "../util.js";
import { VirtualList } from "../virtual.js";
import { ICONS } from "../icons.js";
import { ColumnWidths } from "../colresize.js";
import { bindBand, iconEl, itemAttrs, itemClasses, moreControls } from "./common.js";

const ROW = 24;

export class ListView {
  constructor() { this.name = "list"; }

  mount(root) {
    this.root = root;
    this.header = h("div", { class: "list-header" });
    this.scroller = h("div", { class: "list-scroll view-bg", tabindex: "-1" });
    root.append(this.header, this.scroller);
    this.widths = new ColumnWidths(root, "columns.list", { scroller: this.scroller });
    this.vl = new VirtualList(this.scroller, { rowHeight: ROW, count: 0, renderRow: (i) => this.row(i) });
    this.scroller.addEventListener("click", (e) => {
      const tri = e.target.closest(".disclosure");
      if (tri) toggleExpand(tri.closest("[data-path]").dataset.path);
    });
    // a band starts below the rows or on a row that isn't selected; a selected row drags instead
    bindBand(this.scroller, {
      canStart: (e) => {
        if (e.target.closest(".disclosure, button")) return false;
        const row = e.target.closest("[data-path]");
        return !row || (!state.selection.has(row.dataset.path) && !mod(e) && !e.shiftKey);
      },
      hitTest: (L, T, R, B) => {
        const out = [];
        const last = Math.min(state.items.length - 1, Math.floor(B / ROW));
        for (let i = Math.max(0, Math.floor(T / ROW)); i <= last; i++) {
          if (state.items[i].kind !== "placeholder") out.push(state.items[i].path);
        }
        return out;
      },
    });
  }

  columns() {
    const cols = [["name", "Name"], ["mtime", "Date Modified"], ["size", "Size"], ["kind", "Kind"]];
    if (state.search) cols.push(["where", "Where"]);
    return cols;
  }

  renderHeader() {
    this.header.replaceChildren(...this.columns().map(([key, label]) => h("div", {
      class: `col col-${key} ${state.sort.key === key ? "sorted" : ""}`,
      onclick: () => key !== "where" && sortBy(key),
    }, key === "size" ? this.sizesButton() : null, label,
    state.sort.key === key ? h("span", { class: "sort-arrow" }, state.sort.dir > 0 ? "▲" : "▼") : null)));
    this.widths.decorate(this.header, this.columns().map(([key]) => key));
    this.root.classList.toggle("searching", !!state.search);
  }

  sizesButton() {
    const busy = !!state.sizing;
    return h("button", {
      class: `col-btn sizes-btn ${busy ? "busy" : ""}`,
      title: busy ? `Stop calculating folder sizes (${state.sizing.size} left)` : "Calculate folder sizes",
      html: ICONS.chart,
      onclick: (e) => { e.stopPropagation(); calcFolderSizes(); },
    });
  }

  render() {
    this.renderHeader();
    this.vl.setCount(state.items.length);
  }

  row(i) {
    const e = state.items[i];
    const el = h("div", { class: `row ${i % 2 ? "odd" : ""} ${e.kind === "placeholder" ? "placeholder" : ""}`, ...itemAttrs(e) });
    const indent = { paddingLeft: `${6 + e.depth * 18}px` };
    if (e.more) {
      // the end of a big expanded folder loaded a part at a time
      el.classList.add("more-row");
      el.append(h("div", { class: "col col-name", style: indent }, h("span", { class: "disclosure none" }),
        moreControls(e.more, e.more, subPageSize(), {
          more: () => loadMoreChild(e.dir), all: () => loadMoreChild(e.dir, true), stop: () => stopChild(e.dir),
        })));
      return el;
    }
    const tri = e.kind === "dir" && !state.search
      ? h("span", { class: `disclosure ${state.expanded.has(e.path) ? "open" : ""}` }, "")
      : h("span", { class: "disclosure none" });
    const size = e.kind === "dir" ? this.dirSize(e.path) : e.kind === "file" ? fmtSize(e.size) : "";
    el.append(
      h("div", { class: "col col-name", style: indent }, tri, e.kind === "placeholder" ? null : iconEl(e, 0), h("span", { class: "name" }, e.name)),
      h("div", { class: "col col-mtime" }, e.kind === "placeholder" ? "" : fmtDate(e.mtime)),
      h("div", { class: "col col-size" }, size),
      h("div", { class: "col col-kind" }, e.kind === "placeholder" ? "" : kindLabel(e)),
      ...(state.search ? [h("div", { class: "col col-where", title: dirname(e.path) }, dirname(e.path))] : []),
    );
    if (e.error) el.title = e.error;
    itemClasses(el, e);
    return el;
  }

  /** A folder's size: known, being calculated (bytes so far, muted), or "--". */
  dirSize(path) {
    if (state.sizing?.has(path)) {
      const n = state.sizing.get(path);
      return h("span", { class: "sizing", title: "Calculating…" }, n ? `${fmtSize(n)}…` : "…");
    }
    return state.sizes.has(path) ? fmtSize(state.sizes.get(path)) : "--";
  }

  updateSelection() {
    for (const [i, el] of this.vl.rows) itemClasses(el, state.items[i]);
  }

  reveal(path) {
    const i = indexOf(path);
    if (i >= 0) this.vl.scrollToRow(i);
  }

  key(e) {
    const i = focusIndex();
    const cur = state.items[i];
    switch (e.key) {
      case "ArrowDown": moveTo(i < 0 ? 0 : i + 1, e); return true;
      case "ArrowUp": moveTo(i < 0 ? state.items.length - 1 : i - 1, e); return true;
      case "Home": moveTo(0, e); return true;
      case "End": moveTo(state.items.length - 1, e); return true;
      case "PageDown": moveTo(i + Math.floor(this.scroller.clientHeight / ROW), e); return true;
      case "PageUp": moveTo(i - Math.floor(this.scroller.clientHeight / ROW), e); return true;
      case "ArrowRight":
        if (cur?.kind === "dir" && !state.search) { toggleExpand(cur.path, true); return true; }
        return false;
      case "ArrowLeft":
        if (!cur || state.search) return false;
        if (cur.kind === "dir" && state.expanded.has(cur.path)) { toggleExpand(cur.path, false); return true; }
        if (cur.depth > 0) { moveTo(indexOf(dirname(cur.path))); return true; }
        return false;
    }
    return false;
  }

  bgPathAt() { return state.search ? null : state.path; }
  destroy() { this.vl.destroy(); this.widths.detach(); this.root.replaceChildren(); }
}
