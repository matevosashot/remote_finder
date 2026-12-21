// Global app state + a tiny event bus.

const listeners = {};
export const on = (evt, fn) => ((listeners[evt] ||= []).push(fn), () => off(evt, fn));
export const off = (evt, fn) => { listeners[evt] = (listeners[evt] || []).filter((f) => f !== fn); };
export const emit = (evt, ...args) => (listeners[evt] || []).forEach((fn) => fn(...args));

export const state = {
  home: "/",
  user: "",
  host: "",
  path: "/",
  listing: null,          // last /api/list response for state.path
  items: [],              // what the active view shows, in order (entries with .path)
  selection: new Set(),   // selected paths
  anchor: null,           // path that Shift-range selection extends from
  focus: null,            // keyboard cursor (path)
  view: "list",           // icons | list | columns | gallery
  iconSize: 72,
  showHidden: false,
  foldersFirst: true,
  sort: { key: "name", dir: 1 },
  loadAll: false,         // big folders: load everything at once instead of a part at a time
  pageFiles: null,        // rows per part of a folder (null: 4 screens)
  subPageFiles: null,     // rows per part of an expanded folder (null: half a screen)
  filter: "",
  search: null,           // {root, q, results: [], running} while searching
  preview: false,
  expanded: new Set(),    // list view: expanded folder paths
  childCache: new Map(),  // list view: path -> entries for expanded folders
  clipboard: null,        // {op: 'copy'|'move', paths: []}
  sizes: new Map(),       // du results: path -> bytes
  fileServers: [],        // running file servers (from the presence socket)
  fileServersAt: 0,       // when that list arrived, to count idle time down locally
  sizing: null,           // folder sizes being calculated: path -> bytes so far (null when idle)
  disks: [],
  bookmarks: [],
  tab: { path: "/", back: [], fwd: [], sel: [] },  // the active tab (tabs.js): its Back / Forward lists
  historyIdx: 0,          // the browser history entry we are on, to tell its back from its forward
};

export const selectedEntries = () => state.items.filter((it) => state.selection.has(it.path));
