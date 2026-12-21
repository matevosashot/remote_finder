"""End-to-end UI checks in headless Chrome against a real server on a free port.

Skipped when Playwright or Chrome is missing. Any page error or console error fails the test.
"""

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import wave
import zipfile
from urllib.parse import quote

import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHROME = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
pytestmark = pytest.mark.skipif(not CHROME, reason="needs a system Chrome/Chromium (Playwright's build is unsupported here)")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def fixture_dir(tmp_path_factory):
    from PIL import Image
    d = tmp_path_factory.mktemp("ui") / "fixture"
    (d / "sub" / "deeper").mkdir(parents=True)
    (d / "photos").mkdir()
    (d / "hello.py").write_text("def hello():\n    return 'hi'\n")
    (d / "README.md").write_text("# Title\n\nSome *markdown* with a [link](hello.py).\n")
    (d / "data.json").write_text(json.dumps({"a": [1, 2, {"b": None}], "c": "text"}))
    (d / "table.csv").write_text("name,n\nbeta,2\nalpha,10\n")
    (d / "nb.ipynb").write_text(json.dumps({"cells": [
        {"cell_type": "markdown", "source": ["# Notebook"]},
        {"cell_type": "code", "execution_count": 1, "source": ["print(1)"],
         "outputs": [{"output_type": "stream", "name": "stdout", "text": ["1\n"]}]}], "metadata": {}}))
    (d / "page.html").write_text("<p id=x>static</p><script>document.title='script ran'</script>")
    (d / ".hidden_file").write_text("h")
    (d / "sub" / "deeper" / "deepnote.txt").write_text("deep\n")
    with open(d / "big.log", "w") as f:
        for i in range(1, 300_001):
            f.write(f"{i:07d} level={'ERROR' if i % 5000 == 0 else 'INFO'} message number {i}\n")
    Image.new("RGB", (64, 48), (220, 30, 30)).save(d / "photos" / "red.png")
    Image.new("RGB", (64, 48), (30, 30, 220)).save(d / "photos" / "blue.jpg")
    with zipfile.ZipFile(d / "archive.zip", "w") as zf:
        zf.writestr("archive/one.txt", "1")
        zf.writestr("archive/two.txt", "2")
    os.symlink("hello.py", d / "link_to_hello.py")
    return d


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    port = _free_port()
    state = tmp_path_factory.mktemp("ui-state")
    env = {**os.environ, "XDG_CONFIG_HOME": str(state / "config"), "XDG_CACHE_HOME": str(state / "cache")}
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "remote_finder.main:app", "--host", "127.0.0.1",
                             "--port", str(port), "--no-access-log"], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    base = f"http://localhost:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(f"{base}/api/home", timeout=1)
            break
        except OSError:
            time.sleep(0.1)
    else:
        proc.kill()
        raise RuntimeError("server did not start: " + proc.stderr.read().decode()[-2000:])
    yield base
    proc.terminate()
    proc.wait(timeout=10)


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as p:
        # no sound device here: without this Chrome waits ~3 s for one before any audio plays
        b = p.chromium.launch(executable_path=CHROME, headless=True, args=["--disable-audio-output"])
        yield b
        b.close()


UPDATE_URL = re.compile(r"/api/update(\?|$)")


@pytest.fixture
def ctx(browser):
    c = browser.new_context(viewport={"width": 1400, "height": 900}, permissions=["clipboard-read", "clipboard-write"])
    errors: list[str] = []

    def watch(page):
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)

    c.on("page", watch)
    c.route(UPDATE_URL, lambda route: route.fulfill(json={"enabled": False}))  # never ask GitHub from tests
    c.errors = errors
    yield c
    c.close()
    assert not errors, errors


@pytest.fixture
def app(ctx, server, fixture_dir):
    """The main window opened on the fixture folder, in list view."""
    page = ctx.new_page()
    page.goto(f"{server}/#{fixture_dir}")
    expect(page.locator(".statusbar")).to_contain_text("items")
    page.keyboard.press("Alt+2")
    expect(page.locator(".view-host")).to_have_class("view-host view-list")
    return page


def item(page, path):
    return page.locator(f'[data-path="{path}"]').first


def selected_names(page):
    return page.evaluate("() => [...document.querySelectorAll('.sel .name')].map(e => e.textContent)")


def hash_path(page):
    return page.evaluate("() => decodeURIComponent(location.hash.slice(1))")


def wait_until(cond, timeout=5.0):
    deadline = time.time() + timeout
    while not cond():
        if time.time() > deadline:
            raise AssertionError("condition not met in time")
        time.sleep(0.05)


# ---------------------------------------------------------------- main window

def test_views_and_selection(app, fixture_dir):
    assert "Remote Finder" in app.title()
    item(app, fixture_dir / "data.json").click()
    item(app, fixture_dir / "hello.py").click(modifiers=["Control"])
    assert sorted(selected_names(app)) == ["data.json", "hello.py"]
    item(app, fixture_dir / "data.json").click()
    item(app, fixture_dir / "table.csv").click(modifiers=["Shift"])
    expect(app.locator(".statusbar")).to_contain_text("7 selected")
    assert selected_names(app) == ["data.json", "hello.py", "link_to_hello.py", "nb.ipynb", "page.html",
                                   "README.md", "table.csv"]
    for key, view in [("Alt+1", "icons"), ("Alt+3", "columns"), ("Alt+4", "gallery"), ("Alt+2", "list")]:
        app.keyboard.press(key)
        expect(app.locator(".view-host")).to_have_class(f"view-host view-{view}")
        expect(item(app, fixture_dir / "hello.py")).to_be_visible()
    # hidden files toggle
    assert item(app, fixture_dir / ".hidden_file").count() == 0
    app.keyboard.press("Control+Shift+Period")
    expect(item(app, fixture_dir / ".hidden_file")).to_be_visible()
    app.keyboard.press("Control+Shift+Period")
    expect(item(app, fixture_dir / ".hidden_file")).to_have_count(0)


def test_menu_copy_path_and_quicklook(app, fixture_dir):
    item(app, fixture_dir / "hello.py").click(button="right")
    menu = app.locator(".menu").first
    for label in ("Open in New Tab", "Head…", "Copy Path", "Download", "Compress", "Get Info", "Open Terminal Here"):
        expect(menu.locator(".menu-item", has_text=label).first).to_be_visible()
    # icons where there is an obvious one, none for the rest
    expect(menu.locator(".menu-item", has_text="Download").first.locator(".menu-icon svg")).to_have_count(1)
    expect(menu.locator(".menu-item", has_text="Copy Name").first.locator(".menu-icon svg")).to_have_count(0)
    menu.locator(".menu-item", has_text="Copy Path").first.click()
    expect(app.locator(".toast")).to_contain_text("Copied")
    assert app.evaluate("() => navigator.clipboard.readText()") == str(fixture_dir / "hello.py")

    item(app, fixture_dir / "README.md").click()
    app.keyboard.press(" ")
    expect(app.locator(".ql-overlay .markdown-body h1")).to_have_text("Title")
    app.keyboard.press("ArrowDown")
    expect(app.locator(".ql-title")).not_to_contain_text("README.md")
    app.keyboard.press(" ")
    expect(app.locator(".ql-overlay")).to_have_count(0)



def test_quicklook_plays_audio(app, server, tmp_path):
    with wave.open(str(tmp_path / "tone.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\1" * 8000 * 3)
    app.goto(f"{server}/#{tmp_path}")
    item(app, tmp_path / "tone.wav").click()
    app.keyboard.press(" ")
    audio = app.locator(".ql-overlay audio")
    expect(audio).to_have_count(1)
    wait_until(lambda: audio.evaluate("a => !a.paused && a.currentTime > 0"))
    app.keyboard.press(" ")
    expect(app.locator(".ql-overlay")).to_have_count(0)
    # the preview pane doesn't start it by itself
    assert app.evaluate("() => [...document.querySelectorAll('audio')].every(a => a.paused)")


def set_loading(page, load_all=False, files="", sub_files=""):
    """Bottom-left gear: how big folders load."""
    page.locator(".status-gear").click()
    dialog = page.locator(".dialog")
    dialog.locator("input[name=set-load]").nth(1 if load_all else 0).check()
    if not load_all:
        dialog.locator(".set-num").nth(0).fill(str(files))
        dialog.locator(".set-num").nth(1).fill(str(sub_files))
    dialog.locator(".btn.primary", has_text="Save").click()
    expect(dialog).to_have_count(0)


def test_big_folder_a_part_at_a_time(app, server, tmp_path):
    for i in range(300):
        (tmp_path / f"n{i:03d}.txt").write_text("x" * i)
    (tmp_path / "deep").mkdir()
    for i in range(40):
        (tmp_path / "deep" / f"d{i:02d}.txt").write_text("d")
    bar = app.locator(".more-bar")
    try:
        set_loading(app, files=100, sub_files=5)
        app.goto(f"{server}/#{tmp_path}")
        expect(bar).to_contain_text("Showing 100 of 301")
        expect(app.locator(".statusbar")).to_contain_text("100 of 301 items")
        assert app.locator(f'[data-path="{tmp_path / "n299.txt"}"]').count() == 0
        bar.locator("button", has_text="Show 100 More").click()
        expect(bar).to_contain_text("Showing 200 of 301")

        # an expanded folder loads a part at a time too, with its own row of buttons
        item(app, tmp_path / "deep").locator(".disclosure").click()
        more = app.locator(".row.more-row")
        expect(more).to_contain_text("Showing 5 of 40")
        expect(item(app, tmp_path / "deep" / "d04.txt")).to_be_visible()
        assert item(app, tmp_path / "deep" / "d05.txt").count() == 0
        more.locator("button", has_text="Show 5 More").click()
        expect(more).to_contain_text("Showing 10 of 40")
        more.locator("button", has_text="Show All 40").click()
        expect(more).to_have_count(0)
        expect(item(app, tmp_path / "deep" / "d39.txt")).to_be_attached()
        item(app, tmp_path / "deep").locator(".disclosure").click()

        # a new sort loads the whole folder, growing as it arrives
        app.locator(".list-header .col-size").click()
        expect(bar).to_be_hidden()
        expect(app.locator(".statusbar")).to_contain_text(re.compile(r"^301 items"))
        names = app.evaluate("() => [...document.querySelectorAll('.list-scroll .row .name')].slice(0, 3).map(e => e.textContent)")
        assert names == ["deep", "n299.txt", "n298.txt"]  # the folder first, then biggest first
        app.locator("input.search").fill("n29")
        expect(app.locator(".statusbar")).to_contain_text("10 items matching")
        app.locator("input.search").fill("")
        app.locator(".list-header .col-name").click()

        # everything at once: the rest of this folder now, whole folders from then on
        app.reload()
        expect(bar).to_contain_text("Showing 100 of 301")
        set_loading(app, load_all=True)
        expect(app.locator(".statusbar")).to_contain_text(re.compile(r"^301 items"))
        expect(bar).to_be_hidden()
        app.reload()
        expect(app.locator(".statusbar")).to_contain_text(re.compile(r"^301 items"))
        expect(bar).to_be_hidden()
    finally:
        app.evaluate("""() => fetch('/api/settings', {method: 'PUT', headers: {'Content-Type': 'application/json', 'X-Remote-Finder': '1'},
          body: JSON.stringify({loadAll: false, pageFiles: null, subPageFiles: null, sort: {key: 'name', dir: 1}})})""")


def test_server_sort_follows_the_browser_collator(app):
    from test_listing import COLLATOR_ORDER
    js = app.evaluate("n => n.slice().sort(new Intl.Collator(undefined, {numeric: true, sensitivity: 'base'}).compare)",
                      list(reversed(COLLATOR_ORDER)))
    assert js == COLLATOR_ORDER


def test_view_switcher_opens_on_hover_and_new_tab(app, ctx, fixture_dir):
    seg = app.locator(".seg-wrap")
    columns = app.locator('.seg [data-btn="columns"]')
    assert col_width(seg) < 40 and col_width(columns) < 1  # only the current view's button
    seg.hover()
    expect(columns).to_be_visible()
    app.wait_for_function("() => document.querySelector('.seg [data-btn=columns]').offsetWidth === 32")
    columns.click()
    expect(app.locator(".view-host")).to_have_class("view-host view-columns")
    app.mouse.move(5, 300)
    app.wait_for_function("() => document.querySelector('.seg [data-btn=list]').offsetWidth === 0")
    app.keyboard.press("Alt+2")
    app.locator('.toolbar > [data-btn="newtab"]').click()  # the button at the top left: a tab of this folder
    expect(app.locator(".tabbar .tab")).to_have_count(2)
    expect(app.locator(".tabbar .tab.on")).to_have_text(fixture_dir.name)


def test_tabs(app, fixture_dir):
    tabs = app.locator(".tabbar .tab")
    expect(app.locator(".tabbar")).to_be_hidden()  # one tab: no bar
    app.locator(".list-scroll").click(button="right", position={"x": 300, "y": 500})  # the blank space's menu
    expect(app.locator(".menu-item", has_text="Open in New Browser Tab")).to_be_visible()
    app.locator(".menu-item", has_text="Open in New Tab").first.click()
    expect(tabs).to_have_count(2)
    item(app, fixture_dir / "sub").dblclick()
    expect(app.locator(".tabbar .tab.on")).to_have_text("sub")
    tabs.nth(0).click()  # each tab keeps its folder and its own history
    wait_until(lambda: hash_path(app) == str(fixture_dir))
    expect(app.locator('[data-btn="back"]')).to_be_disabled()
    item(app, fixture_dir / "hello.py").click()
    app.keyboard.press("Control+c")  # copy here, paste in the other tab
    app.keyboard.press("Alt+Shift+ArrowRight")
    wait_until(lambda: hash_path(app) == str(fixture_dir / "sub"))
    app.locator(".list-scroll").focus()
    app.keyboard.press("Control+v")
    try:
        expect(item(app, fixture_dir / "sub" / "hello.py")).to_be_visible()
        app.click('[data-btn="back"]')
        wait_until(lambda: hash_path(app) == str(fixture_dir))
        app.click('[data-btn="fwd"]')
        wait_until(lambda: hash_path(app) == str(fixture_dir / "sub"))
        tabs.nth(0).click()  # its selection came back with it
        wait_until(lambda: selected_names(app) == ["hello.py"])
        app.reload()  # the tabs survive a reload
        expect(tabs).to_have_count(2)
        expect(app.locator(".tabbar .tab.on")).to_have_text(fixture_dir.name)
        app.keyboard.press("Alt+w")
        expect(app.locator(".tabbar")).to_be_hidden()
        wait_until(lambda: hash_path(app) == str(fixture_dir / "sub"))
    finally:
        (fixture_dir / "sub" / "hello.py").unlink(missing_ok=True)


def test_drop_on_a_tab_moves_into_its_folder(app, fixture_dir):
    (fixture_dir / "moveme.txt").write_text("m")
    try:
        app.keyboard.press("Alt+t")
        item(app, fixture_dir / "sub").dblclick()
        app.locator(".tabbar .tab").nth(0).click()
        wait_until(lambda: hash_path(app) == str(fixture_dir))
        item(app, fixture_dir / "moveme.txt").click()  # a selected row drags
        item(app, fixture_dir / "moveme.txt").drag_to(app.locator(".tabbar .tab").nth(1))
        wait_until(lambda: (fixture_dir / "sub" / "moveme.txt").exists())
        assert not (fixture_dir / "moveme.txt").exists()
        # holding a drag over a tab opens it, so the item can go into a folder there
        (fixture_dir / "moveme.txt").write_text("m")
        app.locator(".tabbar .tab").nth(1).click()
        app.locator(".tabbar .tab").nth(0).click()  # re-list, with moveme.txt back
        row = item(app, fixture_dir / "moveme.txt")
        row.click()
        box, tab = row.bounding_box(), app.locator(".tabbar .tab").nth(1).bounding_box()
        app.mouse.move(box["x"] + 40, box["y"] + 10)
        app.mouse.down()
        app.mouse.move(box["x"] + 60, box["y"] + 20, steps=4)
        app.mouse.move(tab["x"] + 40, tab["y"] + 10, steps=6)
        for _ in range(8):  # keep the drag alive over the tab
            app.wait_for_timeout(120)
            app.mouse.move(tab["x"] + 42, tab["y"] + 11)
            app.mouse.move(tab["x"] + 40, tab["y"] + 10)
        wait_until(lambda: hash_path(app) == str(fixture_dir / "sub"))
        deeper = item(app, fixture_dir / "sub" / "deeper").bounding_box()
        app.mouse.move(deeper["x"] + 60, deeper["y"] + 10, steps=6)
        app.mouse.up()
        wait_until(lambda: (fixture_dir / "sub" / "deeper" / "moveme.txt").exists())
    finally:
        (fixture_dir / "sub" / "deeper" / "moveme.txt").unlink(missing_ok=True)
        (fixture_dir / "moveme.txt").unlink(missing_ok=True)
        (fixture_dir / "sub" / "moveme.txt").unlink(missing_ok=True)


def test_clipboard_is_shared_by_browser_tabs(app, ctx, server, fixture_dir):
    other = ctx.new_page()
    other.goto(f"{server}/#{fixture_dir / 'sub'}")
    expect(other.locator(".statusbar")).to_contain_text("item")
    item(app, fixture_dir / "data.json").click()
    app.keyboard.press("Control+c")
    other.bring_to_front()
    other.locator(".view-bg").first.focus()
    other.keyboard.press("Control+v")
    try:
        expect(item(other, fixture_dir / "sub" / "data.json")).to_be_visible()
    finally:
        (fixture_dir / "sub" / "data.json").unlink(missing_ok=True)


def test_go_to_path_takes_folders_and_files(app, ctx, fixture_dir):
    def go(path):
        app.keyboard.press("Control+Shift+g")
        app.locator(".dialog input").fill(str(path))
        app.keyboard.press("Enter")

    app.click('[data-btn="goto"]')  # the current path comes selected, so typing replaces it
    expect(app.locator(".dialog input")).to_have_value(str(fixture_dir))
    app.keyboard.type(str(fixture_dir / "sub"))
    app.keyboard.press("Enter")  # closes it, and doesn't press the button again
    wait_until(lambda: hash_path(app) == str(fixture_dir / "sub"))
    app.wait_for_timeout(200)
    expect(app.locator(".dialog")).to_have_count(0)
    with ctx.expect_page() as opened:
        go(fixture_dir / "hello.py")
    wait_until(lambda: hash_path(app) == str(fixture_dir))
    wait_until(lambda: selected_names(app) == ["hello.py"])
    viewer = opened.value
    viewer.wait_for_load_state()
    assert "viewer.html" in viewer.url and "hello.py" in viewer.url
    go(fixture_dir / "missing.txt")
    expect(app.locator(".toast.error, .toast")).to_be_visible()
    ctx.errors.clear()  # the failed lookup is logged by the browser


def test_address_with_a_file_opens_its_folder(ctx, server, fixture_dir):
    page = ctx.new_page()
    page.goto(f"{server}/#{fixture_dir / 'hello.py'}")
    wait_until(lambda: selected_names(page) == ["hello.py"])
    ctx.errors.clear()


def test_submenu_stays_next_to_its_item(app, fixture_dir):
    """Right-click far from the corner: the Compress As submenu must open beside its row, on screen."""
    app.keyboard.press("Alt+1")
    row = item(app, fixture_dir / "table.csv")
    box = row.bounding_box()
    row.click(button="right", position={"x": box["width"] / 2, "y": box["height"] / 2})
    parent = app.locator(".menu-item", has_text="Compress As")
    parent.hover()
    sub = app.locator(".submenu")
    expect(sub).to_be_visible()
    p, s = parent.bounding_box(), sub.bounding_box()
    vw, vh = app.viewport_size["width"], app.viewport_size["height"]
    assert s["x"] >= 0 and s["y"] >= 0 and s["x"] + s["width"] <= vw and s["y"] + s["height"] <= vh
    assert abs(s["x"] - (p["x"] + p["width"])) < 12 or abs(s["x"] + s["width"] - p["x"]) < 12  # right or left of it
    assert abs(s["y"] - p["y"]) < 20
    sub.locator(".menu-item").first.click()  # clicking inside the submenu works
    expect(app.locator(".menu")).to_have_count(0)


def test_expand_and_type_select(app, fixture_dir):
    item(app, fixture_dir / "sub").locator(".disclosure").click()
    expect(item(app, fixture_dir / "sub" / "deeper")).to_be_visible()
    app.locator(".list-scroll").click(position={"x": 500, "y": 700})
    app.keyboard.type("tab")
    assert selected_names(app) == ["table.csv"]


def test_expanded_folders_survive_reload_and_expand_all(app, fixture_dir):
    deeper = item(app, fixture_dir / "sub" / "deeper")
    item(app, fixture_dir / "sub").locator(".disclosure").click()
    expect(deeper).to_be_visible()
    app.reload()
    expect(deeper).to_be_visible()
    app.locator(".list-scroll").click(position={"x": 500, "y": 700}, button="right")
    app.locator(".menu-item", has_text="Collapse All Folders").click()
    expect(deeper).to_have_count(0)
    app.reload()
    expect(item(app, fixture_dir / "hello.py")).to_be_visible()
    expect(deeper).to_have_count(0)
    app.locator(".list-scroll").click(position={"x": 500, "y": 700}, button="right")
    app.locator(".menu-item", has_text="Expand All Folders").click()
    expect(deeper).to_be_visible()
    expect(item(app, fixture_dir / "photos" / "red.png")).to_be_visible()
    expect(item(app, fixture_dir / "sub" / "deeper" / "deepnote.txt")).to_have_count(0)  # one level per click


def test_folder_sizes_from_the_size_header(app, fixture_dir):
    sub, photos = item(app, fixture_dir / "sub"), item(app, fixture_dir / "photos")
    expect(sub.locator(".col-size")).to_have_text("--")
    app.locator(".list-header .col-size").click()  # sort by size first, then calculate
    app.locator(".sizes-btn").click()
    expect(photos.locator(".col-size")).not_to_have_text("--")
    expect(sub.locator(".col-size")).to_have_text("5 bytes")
    expect(app.locator(".sizes-btn")).not_to_have_class(re.compile("busy"))
    names = app.evaluate("() => [...document.querySelectorAll('.list-scroll .row .name')].map(e => e.textContent)")
    assert names.index("photos") < names.index("sub")  # largest first: images beat a 5-byte note


def drag_by(page, handle, dx):
    box = handle.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx / 2, y)
    page.mouse.move(x + dx, y)
    page.mouse.up()


def col_width(loc):
    return loc.bounding_box()["width"]


def test_resize_list_columns(app, fixture_dir):
    header = app.locator(".list-header")
    cols = ["name", "mtime", "size", "kind"]
    widths = lambda: [col_width(header.locator(f".col-{k}")) for k in cols]  # noqa: E731
    before = widths()
    sort = app.evaluate("() => document.querySelector('.list-header .sorted')?.className")
    drag_by(app, header.locator(".col-size .col-grip"), 60)  # the edge right of Size: only Size grows
    after = widths()
    assert abs(after[2] - (before[2] + 60)) <= 2
    assert all(abs(a - b) <= 1 for i, (a, b) in enumerate(zip(after, before)) if i != 2)
    assert app.evaluate("() => document.querySelector('.list-header .sorted')?.className") == sort  # no sort
    drag_by(app, header.locator(".col-name .col-grip"), -50)  # the name too: the rest stay as they are
    assert abs(widths()[0] - (after[0] - 50)) <= 2 and widths()[1:] == after[1:]
    row_size = item(app, fixture_dir / "hello.py").locator(".col-size")
    assert abs(col_width(row_size) - col_width(header.locator(".col-size"))) <= 1
    assert header.locator(".col-kind .col-grip").count() == 1  # the last one too
    drag_by(app, header.locator(".col-mtime .col-grip"), 400)  # wider than the view
    scroller = app.locator(".list-scroll")
    assert scroller.evaluate("e => e.scrollWidth > e.clientWidth")
    scroller.evaluate("e => e.scrollLeft = 300")  # the header follows the rows sideways
    app.wait_for_function("() => document.querySelector('.list-header').scrollLeft === 300")
    header.hover()
    app.mouse.wheel(0, -200)  # the wheel over the header scrolls sideways, for a mouse
    app.wait_for_function("() => document.querySelector('.list-scroll').scrollLeft === 100")
    app.wait_for_function("() => document.querySelector('.list-header').scrollLeft === 100")
    app.reload()
    expect(item(app, fixture_dir / "hello.py")).to_be_visible()
    assert abs(widths()[2] - (before[2] + 60)) <= 2  # remembered
    assert abs(widths()[1] - (after[1] + 400)) <= 2
    header.locator(".col-mtime .col-grip").dblclick()  # fit the date to its content
    assert col_width(header.locator(".col-mtime")) < after[1]
    assert not scroller.evaluate("e => e.scrollWidth > e.clientWidth")


def test_resize_sidebar_and_preview(app, fixture_dir):
    sidebar, pane = app.locator(".sidebar"), app.locator("aside.preview-pane")
    w = col_width(sidebar)
    drag_by(app, app.locator(".panel-edge-right"), 70)
    assert abs(col_width(sidebar) - (w + 70)) <= 1
    expect(app.locator(".panel-edge-left")).to_be_hidden()  # no edge while the preview is closed
    item(app, fixture_dir / "data.json").click()
    app.click('[data-btn="preview"]')
    p = col_width(pane)
    drag_by(app, app.locator(".panel-edge-left"), -100)  # the preview's left edge, dragged left
    assert abs(col_width(pane) - (p + 100)) <= 1
    app.reload()
    item(app, fixture_dir / "data.json").click()
    if not pane.is_visible():
        app.click('[data-btn="preview"]')
    expect(pane).to_be_visible()
    assert abs(col_width(sidebar) - (w + 70)) <= 1 and abs(col_width(pane) - (p + 100)) <= 1
    box = app.locator(".panel-edge-left").bounding_box()
    app.mouse.dblclick(box["x"], box["y"] + 100)  # back to the default
    assert abs(col_width(pane) - p) <= 1
    app.click('[data-btn="preview"]')  # the preview setting is the server's; leave it off
    expect(pane).to_be_hidden()


def test_file_server_here(app, fixture_dir):
    item(app, fixture_dir / "sub").click(button="right")
    app.locator(".menu-item", has_text="File Server Here…").click()
    expect(app.locator(".fs-port")).to_have_value("8000")
    expect(app.locator("input[name=fs-host][value='0.0.0.0']")).to_be_checked()
    expect(app.locator(".fs-note", has_text="Anyone who can reach")).to_be_visible()
    port = _free_port()
    app.locator(".fs-port").fill(str(port))
    app.locator("input[name=fs-host][value='127.0.0.1']").check()
    expect(app.locator(".fs-note", has_text="Anyone who can reach")).to_be_hidden()
    app.locator(".dialog .btn.primary", has_text="Start").click()

    window = app.locator(".fs-window")
    expect(window.locator(".fs-urls")).to_contain_text(f"http://localhost:{port}/")
    expect(window.locator(".fs-urls")).to_contain_text(f"ssh -N -L {port}:localhost:{port}")
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/deeper/deepnote.txt", timeout=5) as r:
        assert r.read() == b"deep\n"
    expect(window.locator(".fs-log")).to_contain_text("GET /deeper/deepnote.txt")
    expect(window.locator(".fs-status")).to_contain_text("1 request ·")
    window.locator(".btn", has_text="Close").click()

    row = app.locator(".sb-server", has_text=f":{port}")
    expect(row).to_contain_text("sub")
    row.hover()
    row.locator(".sb-server-x").click()
    expect(row).to_have_count(0)
    with pytest.raises(OSError):
        urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2)


def test_file_operations(app, fixture_dir):
    # new folder + inline rename
    app.locator(".list-scroll").click(position={"x": 500, "y": 700})
    app.keyboard.press("Alt+Shift+N")
    app.locator(".rename-input").fill("made by test")
    app.locator(".rename-input").press("Enter")
    folder = fixture_dir / "made by test"
    expect(item(app, folder)).to_be_visible()
    assert folder.is_dir()
    # copy a file, paste inside the folder
    item(app, fixture_dir / "hello.py").click()
    app.keyboard.press("Control+c")
    item(app, folder).dblclick()
    expect(app.locator(".statusbar")).to_contain_text("0 items")
    app.keyboard.press("Control+v")
    expect(item(app, folder / "hello.py")).to_be_visible()
    # going up selects the folder we came from
    app.keyboard.press("Control+ArrowUp")
    expect(app.locator(".sel .name")).to_have_text("made by test")
    # compress via menu; archive lands next to it, selected
    item(app, folder).click(button="right")
    app.locator(".menu-item", has_text="Compress “made by test”").click()
    expect(app.locator(".sel .name")).to_have_text("made by test.zip")
    with zipfile.ZipFile(fixture_dir / "made by test.zip") as zf:
        assert "made by test/hello.py" in zf.namelist()
    # extract an archive with one top-level folder
    item(app, fixture_dir / "archive.zip").click(button="right")
    app.locator(".menu-item", has_text="Extract Here").click()
    expect(app.locator(".sel .name")).to_have_text("archive")
    assert sorted(os.listdir(fixture_dir / "archive")) == ["one.txt", "two.txt"]
    # drag a file onto a folder moves it
    item(app, fixture_dir / "made by test.zip").click()  # in list view, dragging an unselected row draws a band
    item(app, fixture_dir / "made by test.zip").drag_to(item(app, folder))
    expect(item(app, fixture_dir / "made by test.zip")).to_have_count(0)
    wait_until(lambda: (folder / "made by test.zip").exists())
    # delete with confirmation
    for p in (folder, fixture_dir / "archive"):
        item(app, p).click()
        app.keyboard.press("Delete")
        expect(app.locator(".dialog")).to_contain_text("permanently delete")
        app.locator(".dialog .btn.primary").click()
        expect(item(app, p)).to_have_count(0)
        assert not p.exists()


def test_search_quick_open_and_preview(app, fixture_dir):
    app.locator(".search").fill("deepnote")
    app.locator(".search").press("Enter")
    expect(app.locator(".statusbar")).to_contain_text("1 result")
    expect(item(app, fixture_dir / "sub" / "deeper" / "deepnote.txt")).to_be_visible()
    app.locator(".search").press("Escape")
    expect(item(app, fixture_dir / "hello.py")).to_be_visible()

    app.locator(".list-scroll").click(position={"x": 500, "y": 700})
    app.keyboard.press("Control+p")
    expect(app.locator(".qo-input")).to_be_focused()
    app.keyboard.type("deepnote")
    expect(app.locator(".qo-item").first).to_contain_text("deepnote.txt")
    # the match is highlighted in the file name, not spent on the "deeper" folder
    marks = app.locator(".qo-item").first.locator(".qo-name mark")
    expect(marks).to_have_count(8)
    assert "".join(marks.all_text_contents()) == "deepnote"
    app.keyboard.press("Alt+Enter")  # reveal in its folder
    expect(app.locator(".sel .name")).to_have_text("deepnote.txt")
    assert hash_path(app) == str(fixture_dir / "sub" / "deeper")

    app.keyboard.press("Control+ArrowUp")
    app.keyboard.press("Control+ArrowUp")
    app.wait_for_function("p => decodeURIComponent(location.hash.slice(1)) === p", arg=str(fixture_dir))
    item(app, fixture_dir / "data.json").click()
    app.click('[data-btn="preview"]')
    expect(app.locator("aside.preview-pane .json-tree")).to_be_visible()
    app.click('[data-btn="preview"]')
    expect(app.locator("aside.preview-pane")).to_be_hidden()


def test_columns_and_history(app, fixture_dir):
    app.keyboard.press("Alt+3")
    app.locator(f'.column.current [data-path="{fixture_dir / "sub"}"]').click()
    expect(item(app, fixture_dir / "sub" / "deeper")).to_be_visible()
    item(app, fixture_dir / "sub" / "deeper").click()
    app.wait_for_function("p => decodeURIComponent(location.hash.slice(1)) === p", arg=str(fixture_dir / "sub"))
    app.keyboard.press("ArrowLeft")
    app.wait_for_function("p => decodeURIComponent(location.hash.slice(1)) === p", arg=str(fixture_dir))
    app.keyboard.press("Alt+2")
    item(app, fixture_dir / "photos").dblclick()
    app.wait_for_function("p => decodeURIComponent(location.hash.slice(1)) === p", arg=str(fixture_dir / "photos"))
    app.keyboard.press("Control+BracketLeft")
    app.wait_for_function("p => decodeURIComponent(location.hash.slice(1)) === p", arg=str(fixture_dir))
    expect(app.locator(".sel .name")).to_have_text("photos")


def test_get_info_and_sidebar_bookmark(app, fixture_dir):
    item(app, fixture_dir / "sub").click()
    app.keyboard.press("Control+i")
    expect(app.locator(".dialog .info-table")).to_contain_text("Permissions")
    app.locator(".dialog button", has_text="Calculate Size").click()
    expect(app.locator(".dialog .info-table tr", has_text="Size")).to_contain_text("1 files")
    app.keyboard.press("Escape")
    # drop on the Favorites header: dropping on an existing bookmark would move the folder into it
    item(app, fixture_dir / "photos").click()
    item(app, fixture_dir / "photos").drag_to(app.locator(".sb-favorites .sb-head"))
    expect(app.locator(f'.sb-item[data-target="{fixture_dir / "photos"}"]')).to_be_visible()
    app.locator(f'.sb-item[data-target="{fixture_dir / "photos"}"]').click()
    app.wait_for_function("p => decodeURIComponent(location.hash.slice(1)) === p", arg=str(fixture_dir / "photos"))


def test_desktop_drop_on_a_folder_uploads(app, fixture_dir):
    target = item(app, fixture_dir / "sub")
    target.evaluate("""el => {
        const dt = new DataTransfer();
        dt.items.add(new File(["dropped\\n"], "dropped.txt", { type: "text/plain" }));
        for (const type of ["dragenter", "dragover", "drop"])
            el.dispatchEvent(new DragEvent(type, { dataTransfer: dt, bubbles: true, cancelable: true }));
        dt.items.clear();  // like a real drop: the DataTransfer is unreadable once the event returns
    }""")
    wait_until(lambda: (fixture_dir / "sub" / "dropped.txt").exists())
    wait_until(lambda: (fixture_dir / "sub" / "dropped.txt").read_text() == "dropped\n")


def test_list_band_select_and_drag_of_a_selection(app, fixture_dir):
    rows = app.locator(".list-scroll .row")
    first = rows.nth(1).bounding_box()
    names = app.evaluate("() => [...document.querySelectorAll('.list-scroll .row .name')].slice(1, 4).map(e => e.textContent)")
    app.keyboard.press("Escape")
    # drag from an unselected row down over three rows: a selection rectangle, not a drag-and-drop
    app.mouse.move(first["x"] + 200, first["y"] + 5)
    app.mouse.down()
    app.mouse.move(first["x"] + 220, first["y"] + 30, steps=4)
    app.mouse.move(first["x"] + 220, first["y"] + first["height"] * 2 + 10, steps=4)
    expect(app.locator(".list-scroll .band")).to_be_visible()
    app.mouse.up()
    assert sorted(selected_names(app)) == sorted(names)
    # starting on a selected row drags it as before
    item(app, fixture_dir / "table.csv").click()
    item(app, fixture_dir / "table.csv").drag_to(item(app, fixture_dir / "photos"))
    wait_until(lambda: (fixture_dir / "photos" / "table.csv").exists())
    os.rename(fixture_dir / "photos" / "table.csv", fixture_dir / "table.csv")  # put it back for later tests


def test_rate_meter_speed_and_time_left(app):
    out = app.evaluate("""async () => {
        const { rateMeter } = await import("/js/dialogs.js");
        let t = 0;
        const meter = rateMeter({ now: () => t });
        const seen = [meter(0, 100e6)];
        t = 500; seen.push(meter(5e6, 100e6));     // under a second of data: nothing yet
        t = 2000; seen.push(meter(20e6, 100e6));   // 10 MB/s, 80 MB to go
        t = 3000; seen.push(meter(20e6, 100e6));   // nothing moved since the last sample
        return seen;
    }""")
    assert out[:3] == ["", "", "10.0 MB/s · 8 s left"]
    assert out[3] == "6.67 MB/s · 12 s left"


def drag_to_download(page, source):
    """Native drag of `source` onto the sidebar's Download slot, which only appears mid-drag."""
    box = source.bounding_box()
    page.mouse.move(box["x"] + 40, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] + 60, box["y"] + box["height"] / 2 + 10, steps=5)
    slot = page.locator(".sb-download")
    expect(slot).to_be_visible()
    target = slot.bounding_box()
    page.mouse.move(target["x"] + 20, target["y"] + 10, steps=5)
    page.mouse.up()


def test_drag_to_download(app, fixture_dir):
    expect(app.locator(".sb-download")).to_be_hidden()
    item(app, fixture_dir / "hello.py").click()
    with app.expect_download() as dl:
        drag_to_download(app, item(app, fixture_dir / "hello.py"))
    assert dl.value.suggested_filename == "hello.py"
    expect(app.locator(".sb-download")).to_be_hidden()
    # several items: asked first, .zip by default
    item(app, fixture_dir / "hello.py").click()
    item(app, fixture_dir / "data.json").click(modifiers=["Control"])
    drag_to_download(app, item(app, fixture_dir / "data.json"))
    expect(app.locator(".dialog")).to_contain_text("Download 2 items")
    with app.expect_download() as dl:
        app.keyboard.press("Enter")
    assert dl.value.suggested_filename.endswith(".zip")


def test_path_bar_context_menu(app, fixture_dir):
    app.locator(f'.crumb[data-target="{fixture_dir.parent}"]').click(button="right")
    menu = app.locator(".menu").first
    expect(menu.locator(".menu-item", has_text="Open Terminal Here")).to_be_visible()
    menu.locator(".menu-item", has_text="Copy Path").click()
    assert app.evaluate("() => navigator.clipboard.readText()") == str(fixture_dir.parent)
    # between crumbs: go to / copy this folder
    app.locator(".crumb-sep").first.click(button="right")
    expect(app.locator(".menu .menu-item", has_text="Go to Folder or File")).to_be_visible()
    app.keyboard.press("Escape")


def test_update_banner(ctx, server, fixture_dir):
    fake = {"enabled": True, "kind": "pip", "behind": 2, "current": "a" * 40, "latest": "c" * 40,
            "commits": [{"sha": "bbbbbbb", "message": "First change"}, {"sha": "ccccccc", "message": "Second change"}]}
    page = ctx.new_page()
    page.route(UPDATE_URL, lambda route: route.fulfill(json=fake))
    page.goto(f"{server}/#{fixture_dir}")
    banner = page.locator(".update-banner")
    expect(banner).to_contain_text("2 new commits")
    banner.locator("summary").click()
    expect(banner.locator(".update-notes li")).to_have_count(2)
    expect(banner.locator("button", has_text="Upgrade")).to_be_visible()
    banner.locator("button", has_text="Later").click()
    expect(banner).to_have_count(0)
    page.reload()
    expect(page.locator(".statusbar")).to_contain_text("items")
    page.wait_for_timeout(300)
    expect(page.locator(".update-banner")).to_have_count(0)  # dismissed until something newer than "c…"


def test_upload_with_conflict(app, fixture_dir, tmp_path):
    src = tmp_path / "up1.txt"
    src.write_text("uploaded\n")
    for expect_dialog in (False, True):
        with app.expect_file_chooser() as fc:
            app.click('[data-btn="upload"]')
        fc.value.set_files([str(src)])
        if expect_dialog:
            expect(app.locator(".dialog")).to_contain_text("already exists")
            app.locator(".dialog button", has_text="Keep Both").click()
            expect(item(app, fixture_dir / "up1 2.txt")).to_be_visible()
        else:
            expect(item(app, fixture_dir / "up1.txt")).to_be_visible()
    assert (fixture_dir / "up1.txt").read_text() == (fixture_dir / "up1 2.txt").read_text() == "uploaded\n"


def test_terminal(app, fixture_dir):
    app.keyboard.press("Control+Backquote")
    rows = app.locator(".xterm-rows")
    expect(app.locator(".term-panel")).to_be_visible()
    app.wait_for_timeout(800)  # login shell startup
    app.keyboard.type("echo TERM_OK_$((40+2)); pwd\n")
    expect(rows).to_contain_text("TERM_OK_42")
    expect(rows).to_contain_text(str(fixture_dir))
    item(app, fixture_dir / "sub").click(button="right")
    app.locator(".menu-item", has_text="Open Terminal Here").click()
    app.wait_for_timeout(500)
    app.keyboard.type("echo NOW=$PWD\n")
    expect(rows).to_contain_text(f"NOW={fixture_dir / 'sub'}")
    workspace = app.locator(".workspace")
    app.click('.term-bar [title="Move to side / bottom"]')
    expect(workspace).to_have_class("workspace dock-right")
    app.click('.term-bar [title="Move to side / bottom"]')
    expect(workspace).to_have_class("workspace dock-bottom")
    app.keyboard.press("Control+Backquote")
    expect(app.locator(".term-panel")).to_be_hidden()


# ---------------------------------------------------------------- new-tab pages

@pytest.mark.parametrize("name,selector,text", [
    ("hello.py", ".code-view .hljs .hljs-keyword", "def"),
    ("README.md", ".markdown-body h1", "Title"),
    ("data.json", ".json-tree .j-str", '"text"'),
    ("table.csv", "table.csv tbody tr:first-child td:nth-child(2)", "beta"),
    ("nb.ipynb", ".notebook .nb-cell h1", "Notebook"),
    ("photos/red.png", ".img-stage img", None),
    ("page.html", ".code-view", "<script>"),
])
def test_viewer(ctx, server, fixture_dir, name, selector, text):
    page = ctx.new_page()
    page.goto(f"{server}/viewer.html?path={quote(str(fixture_dir / name))}")
    target = page.locator(selector).first
    expect(target).to_be_visible()
    if text:
        expect(target).to_contain_text(text)
    assert page.title() != "script ran"


def test_viewer_retries_when_the_connection_drops(ctx, server, fixture_dir):
    drops = []

    def flaky(route):
        if len(drops) < 2:
            drops.append(1)
            route.abort("connectionreset")
        else:
            route.continue_()

    page = ctx.new_page()
    page.route("**/api/stat**", flaky)
    page.goto(f"{server}/viewer.html?path={quote(str(fixture_dir / 'hello.py'))}")
    expect(page.locator(".code-view .hljs-keyword").first).to_be_visible()
    assert len(drops) == 2
    ctx.errors.clear()  # the aborted requests are logged by the browser


def test_viewer_offers_retry_when_the_server_is_unreachable(ctx, server, fixture_dir):
    page = ctx.new_page()
    page.route("**/api/stat**", lambda route: route.abort("connectionreset"))
    page.goto(f"{server}/viewer.html?path={quote(str(fixture_dir / 'hello.py'))}")
    expect(page.locator(".page-msg")).to_contain_text("Can't reach the server")
    page.unroute("**/api/stat**")
    page.locator(".page-msg button", has_text="Retry").click()
    expect(page.locator(".code-view .hljs-keyword").first).to_be_visible()
    ctx.errors.clear()


def test_viewer_highlight_toggle_is_remembered(ctx, server, fixture_dir):
    url = f"{server}/viewer.html?path={quote(str(fixture_dir / 'hello.py'))}"
    page = ctx.new_page()
    page.goto(url)
    expect(page.locator(".code-view .hljs-keyword").first).to_be_visible()
    page.locator("#actions button", has_text="Highlight").click()
    expect(page.locator(".code-view")).to_contain_text("def hello")
    expect(page.locator(".code-view .hljs-keyword")).to_have_count(0)
    page.reload()
    expect(page.locator(".code-view")).to_contain_text("def hello")
    expect(page.locator(".code-view .hljs-keyword")).to_have_count(0)


def test_viewer_html_render_is_sandboxed(ctx, server, fixture_dir):
    page = ctx.new_page()
    page.goto(f"{server}/viewer.html?path={quote(str(fixture_dir / 'page.html'))}")
    page.locator(".seg-btn", has_text="Render").click()
    frame = page.frame_locator("iframe.full-frame")
    expect(frame.locator("#x")).to_have_text("static")
    assert page.title() == "page.html"  # the script ran inside the sandbox, not in our page
    assert page.locator("iframe.full-frame").bounding_box()["height"] > 400  # fills the page, not the 150px default
    with page.expect_popup() as tab:
        page.locator("button", has_text="Open Rendered in New Tab").click()
    expect(tab.value.locator("#x")).to_have_text("static")
    page.locator(".seg-btn", has_text="Source").click()
    expect(page.locator("button", has_text="Open Rendered in New Tab")).to_have_count(0)


def test_rendered_page_loads_files_next_to_it(ctx, server, tmp_path):
    from PIL import Image
    (tmp_path / "my site" / "media").mkdir(parents=True)
    Image.new("RGB", (32, 16), (0, 160, 0)).save(tmp_path / "my site" / "media" / "pic #1.png")
    (tmp_path / "my site" / "index.html").write_text("<img id=pic src='media/pic%20%231.png'>")
    page = ctx.new_page()
    page.goto(f"{server}/viewer.html?path={quote(str(tmp_path / 'my site' / 'index.html'))}")
    page.locator(".seg-btn", has_text="Render").click()
    frame = page.frame_locator("iframe.full-frame")
    expect(frame.locator("#pic")).to_have_js_property("naturalWidth", 32)


def test_viewer_big_file_loads_in_chunks(ctx, server, fixture_dir):
    page = ctx.new_page()
    page.goto(f"{server}/viewer.html?path={quote(str(fixture_dir / 'big.log'))}")
    expect(page.locator(".load-more")).to_contain_text("Showing")
    page.locator(".load-more button", has_text="Load More").click()
    expect(page.locator(".code-view")).to_have_count(2)


def test_tail_tool(ctx, server, fixture_dir):
    log = fixture_dir / "big.log"
    page = ctx.new_page()
    page.goto(f"{server}/tail.html?path={quote(str(log))}&mode=tail&n=5")
    expect(page.locator("#text")).to_contain_text("0300000 level=")
    page.select_option("#mode", "line")
    page.fill("#start", "250000")
    page.fill("#n", "3")
    page.click("button[type=submit]")
    expect(page.locator("#gutter")).to_have_text("250000\n250001\n250002")
    page.select_option("#mode", "head")
    page.fill("#grep", "level=ERROR")
    page.click("button[type=submit]")
    expect(page.locator("#gutter")).to_have_text("5000\n10000\n15000")
    page.fill("#grep", "")
    page.select_option("#mode", "tail")
    page.check("#follow")
    expect(page.locator("#status")).to_contain_text("following")
    with open(log, "a") as f:
        f.write("APPENDED LINE\n")
    expect(page.locator("#text")).to_contain_text("APPENDED LINE")


def test_editor_save(ctx, server, fixture_dir):
    path = fixture_dir / "hello.py"
    page = ctx.new_page()
    page.goto(f"{server}/editor.html?path={quote(str(path))}")
    page.locator(".CodeMirror").click()
    page.keyboard.press("Control+End")
    page.keyboard.type("\n# edited by test\n")
    expect(page.locator("#dirty")).to_be_visible()
    page.keyboard.press("Control+s")
    expect(page.locator("#msg")).to_contain_text("Saved")
    expect(page.locator("#dirty")).to_be_hidden()
    assert "# edited by test" in path.read_text()


def test_page_path_bar(ctx, server, fixture_dir):
    """Standalone pages show the full path (readable URL, clickable folders, copy button)."""
    deep = fixture_dir / "sub" / "deeper" / "odd #name dir"
    deep.mkdir(exist_ok=True)
    f = deep / "part_0001.meta.jsonl"
    f.write_text('{"a": 1}\n{"a": 2}\n')
    page = ctx.new_page()
    page.goto(f"{server}/tail.html?path={quote(str(f), safe='/')}&mode=head&n=200")
    bar = page.locator("#path .path-crumbs")
    expect(bar).to_have_text(str(f))
    assert "%2F" not in page.url and "/sub/deeper/" in page.url
    page.locator("#path button", has_text="Copy Path").click()
    assert page.evaluate("() => navigator.clipboard.readText()") == str(f)
    page.evaluate("() => navigator.clipboard.writeText('')")
    page.locator("#name").click()  # the name copies too
    assert page.evaluate("() => navigator.clipboard.readText()") == str(f)
    with ctx.expect_page() as new:
        page.locator("#path a", has_text="odd #name dir").click()
    folder = new.value
    folder.wait_for_function("p => decodeURIComponent(location.hash.slice(1)) === p", arg=str(deep))
    expect(folder.locator(f'[data-path="{f}"]')).to_be_visible()


# ---------------------------------------------------------------- disk usage page

def test_disk_usage_page(ctx, server, app, tmp_path):
    root = tmp_path / "du root"
    (root / "big dir").mkdir(parents=True)
    (root / "it's here").mkdir()
    (root / "small").mkdir()
    (root / "big dir" / "a.bin").write_bytes(os.urandom(3 << 20))
    (root / "it's here" / "b.bin").write_bytes(os.urandom(2 << 20))
    (root / "small" / "x.txt").write_text("x")
    # opened from the main window's menu
    app.goto(f"{server}/#{root}")
    expect(item(app, str(root / "small"))).to_be_visible()
    app.locator(".view-host").click(button="right", position={"x": 600, "y": 400})
    with ctx.expect_page() as new:
        app.locator(".menu-item", has_text="Analyze Disk Usage").click()
    page = new.value
    expect(page.locator("#status")).to_contain_text("Scanned", timeout=20000)
    assert page.locator(".du-stage path.du-seg").count() >= 3
    page.locator("#chart-kind [data-kind=treemap]").click()
    assert page.locator(".du-stage rect.du-seg").count() >= 3
    page.locator("#chart-kind [data-kind=rings]").click()

    odd = str(root / "it's here")
    row = page.locator(f'.du-list .row[data-path="{odd}"]')
    before = page.locator("#meta").text_content()
    row.click()
    page.keyboard.press("Delete")
    expect(row).to_have_count(0)
    expect(page.locator(".du-archive-head .title")).to_contain_text("1 item")
    assert page.locator("#meta").text_content() != before   # subtracted from the total
    page.keyboard.press("Control+z")
    expect(row).to_have_count(1)
    expect(page.locator("#meta")).to_have_text(before)
    page.keyboard.press("Control+Shift+z")
    expect(row).to_have_count(0)

    page.locator("button", has_text="Show Delete Command").click()
    cmd = page.locator("textarea.du-cmd").input_value()
    assert cmd == "rm -rf -- \\\n  '" + odd.replace("'", "'\\''") + "'\n"
    # what bash would delete is exactly the archived path
    argv = subprocess.run(["bash", "-c", cmd.replace("rm -rf --", "printf '%s\\0'", 1)], capture_output=True, check=True).stdout
    assert argv.split(b"\0")[:-1] == [odd.encode()]
    page.keyboard.press("Escape")
    assert (root / "it's here" / "b.bin").exists()   # nothing was deleted

    # double-click zooms in, Backspace zooms out
    page.locator(f'.du-list .row[data-path="{root / "big dir"}"]').dblclick()
    expect(page.locator("#name")).to_have_text("big dir")
    page.keyboard.press("Backspace")
    expect(page.locator("#name")).to_have_text("du root")

    # a folder's "smaller files" row opens into the files themselves, which can be archived
    small = page.locator(f'.du-list .row[data-path="{root / "small"}"]')
    small.locator(".disclosure").click()
    rest = page.locator(".du-list .row.extra", has_text="1 smaller file")
    rest.locator(".disclosure").click()
    x = page.locator(f'.du-list .row[data-path="{root / "small" / "x.txt"}"]')
    expect(x).to_be_visible()
    x.click()
    page.keyboard.press("Delete")
    expect(x).to_have_count(0)
    expect(rest).to_have_count(0)
    page.keyboard.press("Control+z")
    expect(x).to_be_visible()

    items = page.locator(".du-list .list-header .col-items")
    name, w = page.locator(".du-list .list-header .col-name"), col_width(items)
    n = col_width(name)
    drag_by(page, page.locator(".du-list .list-header .col-items .col-grip"), 40)
    assert abs(col_width(items) - (w + 40)) <= 2 and abs(col_width(name) - n) <= 1
