// Resizable list columns and side panels.
// Columns: the edge right of a header cell resizes that column only; every other column keeps its
// width, so the rows get wider than the view (scroll sideways) or leave room at the right. Until the
// first drag the name column takes whatever room is left; the first drag fixes every column at its
// current width. Double-click an edge to fit the column to its content. Widths are CSS variables
// (--col-<key>) on the host, remembered in localStorage per list.
import { h, store } from "./util.js";

const MIN = 44;
const MAX = 2000;

export class ColumnWidths {
  constructor(host, storeKey, { scroller, flex = "name", minFlex = 160 } = {}) {
    Object.assign(this, { host, storeKey, scroller, flex, minFlex, keys: [] });
    this.widths = store.get(storeKey, {});
    for (const [k, w] of Object.entries(this.widths)) this.apply(k, w);
    // the header scrolls sideways with the rows
    this.onScroll = () => { if (this.header) this.header.scrollLeft = scroller.scrollLeft; };
    scroller?.addEventListener("scroll", this.onScroll, { passive: true });
  }

  get fixed() { return this.flex in this.widths; }

  apply(key, w) { this.host.style.setProperty(`--col-${key}`, `${w}px`); }

  /** Put grips on a freshly rendered header whose cells are .col-<key> in this order. */
  decorate(header, keys) {
    if (this.header !== header) header.addEventListener("wheel", (e) => this.wheel(e), { passive: false });
    Object.assign(this, { header, keys });
    for (const key of keys) {
      header.querySelector(`.col-${key}`)?.append(h("span", {
        class: "col-grip", title: "Drag to resize · double-click to fit",
        onmousedown: (e) => this.drag(e, key),
        ondblclick: (e) => { e.stopPropagation(); this.fit(key); },
        onclick: (e) => e.stopPropagation(),
      }));
    }
    header.append(h("div", { class: "col-fill" }));  // room for the rows' scrollbar when scrolled right
    this.layout();
    this.onScroll();
  }

  /** The wheel over the header scrolls the rows sideways, for a mouse without a sideways wheel. */
  wheel(e) {
    const s = this.scroller;
    if (!s || s.scrollWidth <= s.clientWidth) return;
    e.preventDefault();
    s.scrollLeft += Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
  }

  cell(key) { return this.header?.querySelector(`.col-${key}`); }

  /** Fix every column at the width it has now, so one can change alone. */
  freeze() {
    if (this.fixed) return;
    for (const key of this.keys) {
      const cell = this.cell(key);
      if (cell) this.widths[key] = Math.round(cell.getBoundingClientRect().width);
    }
    for (const [k, w] of Object.entries(this.widths)) this.apply(k, w);
  }

  layout() {
    this.host.classList.toggle("cols-fixed", this.fixed);
    if (this.fixed) {
      // a column shown for the first time since (search's Where) keeps its default width
      for (const k of this.keys) {
        if (this.widths[k] != null || !this.cell(k)) continue;
        this.widths[k] = Math.round(this.cell(k).getBoundingClientRect().width);
        this.apply(k, this.widths[k]);
      }
    }
    const total = this.keys.reduce((sum, k) => sum + (this.widths[k] ?? 0), 0);
    this.host.style.setProperty("--cols-total", `${total}px`);
  }

  min(key) { return key === this.flex ? this.minFlex : MIN; }

  drag(e, key) {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    this.freeze();
    const start = this.widths[key];
    const x0 = e.clientX;
    document.body.classList.add("resizing-x");
    const move = (ev) => this.set(key, start + ev.clientX - x0);
    const up = () => {
      document.body.classList.remove("resizing-x");
      removeEventListener("mousemove", move);
      removeEventListener("mouseup", up);
      // the click that ends a drag must not sort by the column under the pointer
      const swallow = (ev) => ev.stopPropagation();
      addEventListener("click", swallow, { capture: true, once: true });
      setTimeout(() => removeEventListener("click", swallow, { capture: true }));
      store.set(this.storeKey, this.widths);
    };
    addEventListener("mousemove", move);
    addEventListener("mouseup", up);
  }

  /** Fit the header and the rows on screen. */
  fit(key) {
    this.freeze();
    const cells = [...this.host.querySelectorAll(`.col-${key}`)];
    for (const el of cells) Object.assign(el.style, { flex: "none", width: "max-content" });
    let w = MIN;
    for (const el of cells) w = Math.max(w, Math.ceil(el.getBoundingClientRect().width));
    for (const el of cells) Object.assign(el.style, { flex: "", width: "" });
    this.set(key, w + 2);
    store.set(this.storeKey, this.widths);
  }

  set(key, w) {
    this.widths[key] = Math.round(Math.max(this.min(key), Math.min(MAX, w)));
    this.apply(key, this.widths[key]);
    this.layout();
  }

  /** Forget the variables on a host other views reuse. */
  detach() {
    for (const k of Object.keys(this.widths)) this.host.style.removeProperty(`--col-${k}`);
    this.host.style.removeProperty("--cols-total");
    this.host.classList.remove("cols-fixed");
    this.scroller?.removeEventListener("scroll", this.onScroll);
  }
}

/**
 * A draggable edge for a side panel (the sidebar, the preview pane); put it next to the panel.
 * `side` is the panel's edge it sits on. The width is remembered; double-click restores the default.
 */
export function panelEdge(panel, storeKey, { side = "right", min = 140, max = () => innerWidth / 2 } = {}) {
  const saved = store.get(storeKey, null);
  if (saved) panel.style.width = `${saved}px`;
  const sign = side === "right" ? 1 : -1;
  return h("div", {
    class: `panel-edge panel-edge-${side}`, title: "Drag to resize · double-click to reset",
    onmousedown: (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      const start = panel.getBoundingClientRect().width;
      const x0 = e.clientX;
      document.body.classList.add("resizing-x");
      const move = (ev) => {
        const w = Math.round(Math.max(min, Math.min(max(), start + sign * (ev.clientX - x0))));
        panel.style.width = `${w}px`;
      };
      const up = () => {
        document.body.classList.remove("resizing-x");
        removeEventListener("mousemove", move);
        removeEventListener("mouseup", up);
        store.set(storeKey, Math.round(panel.getBoundingClientRect().width));
      };
      addEventListener("mousemove", move);
      addEventListener("mouseup", up);
    },
    ondblclick: () => { panel.style.width = ""; store.set(storeKey, null); },
  });
}
