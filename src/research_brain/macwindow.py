"""research brain in its own Mac window: no Chrome window, no title bar.

`research-brain open` on a Mac (what the app in /Applications runs) shows research brain in a native window
(pywebview, on WebKit, what Safari uses) instead of a Chrome app window:
- no title bar: a normal Mac window (so resizing, the red/yellow/green buttons, Cmd+W and Cmd+Q are all
  native) whose title bar is transparent with no title, the page running under it; the buttons sit at the
  left end of research brain's header, and pressing on an empty part of the header drags the window
  (a double-click zooms it), the way a title bar does;
- the window shows "Starting research brain" at once, while the server starts;
- closing the window, or Quit (Cmd+Q, the Dock icon), stops research brain; if research brain stops some
  other way, the window closes;
- links that open a new tab or window open in your default browser, and downloads ask where to save.

Without pywebview, or with RB_APP_WINDOW=browser (or 0), `open` uses the Chrome/default-browser window.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import threading
import time
import urllib.request
import webbrowser

from . import __version__, applog, localauth, paths, serverwatch

APP_NAME = "research brain"
MIC_REASON = ("research brain listens in voice mode, so you can talk with the AI hands-free. What you say is "
              "transcribed on this computer.")
HEADER_H = 52  # static/style.css --topbar-h: the band that drags the window like a title bar

LOADING = """<!doctype html><meta charset="utf-8"><title>research brain</title>
<style>html,body{margin:0;height:100%;background:#EEEFEB;color:#5A6169;font:14px -apple-system,system-ui,sans-serif}
@media (prefers-color-scheme:dark){html,body{background:#121518;color:#9AA1A9}}
body{display:flex;align-items:center;justify-content:center;-webkit-user-select:none;cursor:default}
p{margin:0}b{font:italic 500 17px Georgia,serif;color:inherit}</style>
<p><b>research brain</b> &nbsp;is starting{more}</p>"""


def available() -> bool:
    """A native window can be used here: a Mac, pywebview installed, and not switched off."""
    if sys.platform != "darwin" or os.environ.get("RB_APP_WINDOW", "1").strip().lower() in ("0", "browser"):
        return False
    try:
        return importlib.util.find_spec("webview") is not None
    except (ImportError, ValueError):
        return False


def _status(url: str, path: str = "/api/status", timeout: float = 1.0) -> dict | None:
    try:
        with urllib.request.urlopen(url + path, timeout=timeout) as r:
            return json.loads(r.read() or b"{}") if r.status == 200 else None
    except (OSError, ValueError):
        return None


def _quit_server(url: str, window_closed: bool = False) -> None:
    """Ask the server to stop. Its answer comes in milliseconds (it stops afterwards, in the background), and
    from then on it says it's stopping, so an app opened again right away starts a fresh one.

    window_closed: only the window closed (not Quit): the server stays while PDF viewers in your browser still use
    it, and stops by itself a while after the last one closes (app/server.py api_quit)."""
    try:
        body = json.dumps({"window_closed": True} if window_closed else {}).encode()
        req = urllib.request.Request(url + "/api/quit", data=body, method="POST",
                                     headers=localauth.headers({"Content-Type": "application/json"}))
        urllib.request.urlopen(req, timeout=0.5).close()
    except OSError:
        pass


def _ask_page(win, script: str, timeout: float = 3.0) -> str | None:
    """What script says in the window's page (its value as text), or None if it doesn't answer in time."""
    box: list = []

    def ask():
        try:
            box.append(str(win.evaluate_js(script)))
        except Exception:
            box.append(None)
    th = threading.Thread(target=ask, daemon=True)
    th.start()
    th.join(timeout)
    return box[0] if box else None


_PAGE_STATE = ("document.getElementById('rb-stopped') ? 'stopped' : window.__rbUpdating ? 'waiting' : "
               "(window.__rbUpdates ? 'ok' : 'other')")


def _after_update(win, since: float) -> str:
    """Research brain answers again after an update: "wait" while the page that asked for it reloads itself
    (static/updates.js, a second or so), "reload" when the window has to (the update came from a terminal, and the
    page says research brain stopped, or it never reloaded), else "ok"."""
    got = _ask_page(win, _PAGE_STATE)
    if got == "waiting":
        return "wait" if since < 20 else "reload"
    return "reload" if got in ("stopped", "other") else "ok"


def _identity() -> None:
    """Menu bar name and Dock icon: research brain, not Python."""
    import AppKit
    from Foundation import NSBundle
    info = NSBundle.mainBundle().localizedInfoDictionary() or NSBundle.mainBundle().infoDictionary()
    try:
        info["CFBundleName"] = APP_NAME
        # voice mode listens through the page (static/voice.js): macOS needs to know why before it asks you
        info["NSMicrophoneUsageDescription"] = MIC_REASON
    except (TypeError, AttributeError):
        pass
    icon = paths.app_root() / "static" / "icons" / "icon-mac.png"  # rounded, with the Dock's margin
    if icon.exists():
        img = AppKit.NSImage.alloc().initWithContentsOfFile_(str(icon))
        if img:
            AppKit.NSApplication.sharedApplication().setApplicationIconImage_(img)


class _Header:
    """Where the header has buttons and fields (sent by static/live.js): a press anywhere else in the header
    band drags the window. Rects are [x, y, w, h] in page pixels, which are window points."""

    def __init__(self):
        self.keep_clear: list = []
        self.unsaved = False      # the page has edits not yet on disk (static/app.js tellWindow)
        self.may_close = False    # the page said close (after its own "Save before closing?" dialog)
        self.win = None
        self.base = ""            # this research brain's address: links to it are signed in on their way to your browser
        self.cloud = None         # downloads dropped OneDrive links (app/cloudfetch.py)


def _titlebar(nsw) -> None:
    """A normal titled window, its title bar transparent and untitled, the page underneath it."""
    import AppKit
    nsw.setStyleMask_(nsw.styleMask() | AppKit.NSWindowStyleMaskFullSizeContentView)
    nsw.setTitlebarAppearsTransparent_(True)
    nsw.setTitleVisibility_(AppKit.NSWindowTitleHidden)
    if hasattr(nsw, "setTitlebarSeparatorStyle_"):
        nsw.setTitlebarSeparatorStyle_(0)  # NSTitlebarSeparatorStyleNone (macOS 11+): no line under it
    # pywebview paints the title bar's background (a non-frameless window); make it clear again
    container = nsw.standardWindowButton_(AppKit.NSWindowCloseButton)
    view = container.superview().superview() if container is not None and container.superview() else None
    for v in ([view] if view is not None else []) + list(view.subviews() if view is not None else []):
        if hasattr(v, "setBackgroundColor_"):
            v.setBackgroundColor_(AppKit.NSColor.clearColor())


def _in(rects, x: float, y: float) -> bool:
    return any(r[0] <= x <= r[0] + r[2] and r[1] <= y <= r[1] + r[3] for r in rects)


def _drag(nsw, event) -> None:
    nsw.performWindowDragWithEvent_(event)


def _zoom(nsw) -> None:
    """Double-click: what the user chose for title bars (System Settings > Desktop & Dock)."""
    import AppKit
    action = AppKit.NSUserDefaults.standardUserDefaults().stringForKey_("AppleActionOnDoubleClick") or "Maximize"
    if action == "Minimize":
        nsw.performMiniaturize_(None)
    elif action != "None":
        nsw.performZoom_(None)


def _focus_page(nsw) -> None:
    """A click in the page: give the web view the keyboard focus again if something else holds it (a window
    drag from the header can leave it with the window). Without it WebKit takes the typing but draws no
    blinking cursor, so you can't see where your text will go."""
    try:
        view = nsw.contentView()
        if view is None or "WK" not in type(view).__name__ and "WebKit" not in type(view).__name__:
            return
        fr = nsw.firstResponder()
        if fr is view or (hasattr(fr, "isDescendantOf_") and fr.isDescendantOf_(view)):
            return
        nsw.makeFirstResponder_(view)
    except Exception:  # never lose a click over this
        pass


def _header_press(nsw, header: _Header, event):
    """A mouse-down in the window: on an empty part of the header, drag (or zoom on a double-click) the
    window and keep the click from the page; anything else goes on as usual. Returns the event or None."""
    if event.window() is not nsw:
        return event
    p = event.locationInWindow()
    y = nsw.frame().size.height - p.y  # from the top, like the page
    if y > HEADER_H or nsw.styleMask() & (1 << 14):  # below the header, or full screen
        _focus_page(nsw)
        return event
    hit = nsw.contentView().superview().hitTest_(p)
    if hit is not None and "WebKit" not in type(hit).__name__ and "WKWebView" not in type(hit).__name__:
        return event  # the red/yellow/green buttons
    if _in(header.keep_clear, p.x, y):
        return event  # a button or field in research brain's header
    if event.clickCount() >= 2:
        _zoom(nsw)
    else:
        _drag(nsw, event)
    return None


def _style(nsw, header: _Header, keep: list) -> None:
    import AppKit
    try:
        _titlebar(nsw)
    except Exception as e:  # never lose the window over its looks; say why in app.log
        import traceback
        print(f"[research_brain] couldn't hide the title bar: {e!r}\n{traceback.format_exc()}", file=sys.stderr)
    keep.append(AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
        AppKit.NSEventMaskLeftMouseDown, lambda e: _header_press(nsw, header, e)))


def _on_message(header: _Header, body: str) -> None:
    """A message from the page (static/live.js, window.webkit.messageHandlers.rb): the header's buttons and
    fields, or a link to open in your browser. Its own channel: pywebview's js_api needs eval, which
    research brain's Content-Security-Policy doesn't allow."""
    try:
        msg = json.loads(body)
    except (TypeError, ValueError):
        return
    if not isinstance(msg, dict):
        return
    if "keep_clear" in msg:
        try:
            header.keep_clear = [[float(v) for v in r[:4]] for r in (msg["keep_clear"] or [])][:200]
        except (TypeError, ValueError, IndexError):
            pass
    url = str(msg.get("open") or "")
    if url.startswith(("http://", "https://")):  # window.open() and new-tab links: in your default browser
        # a page of research brain itself (the PDF viewer) goes through /enter, which signs that browser in
        webbrowser.open(localauth.browser_url(url, header.base) if header.base else url)
    if "attention" in msg:  # a Find papers search finished (static/finder.js): call you back to the app
        _attention(str(msg.get("badge") or "")[:4])
    if msg.get("log"):  # voice mode's diagnostics (static/voice.js): into app.log
        print(f"[research_brain] page: {str(msg['log'])[:300]}", file=sys.stderr)
    if msg.get("dropped"):  # files or folders dropped on the page (static/live.js droppedPaths): where they are
        _dropped(header, str(msg["dropped"])[:64], msg.get("names"))
    if isinstance(msg.get("cloud"), dict) and header.cloud is not None:  # a OneDrive link dropped (app/cloudfetch.py)
        header.cloud.handle(str(msg["cloud"].get("id") or ""), str(msg["cloud"].get("url") or ""),
                            str(msg["cloud"].get("kind") or "pdf"))
    if "dictate" in msg:  # the chat's mic button (static/app.js): macOS dictation into the focused field
        _dictate(bool(msg["dictate"]))
    if "unsaved" in msg:
        header.unsaved = bool(msg["unsaved"])
    if msg.get("focus"):  # extension "Open in research brain": bring the native app window to front
        import AppKit
        AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        for w in AppKit.NSApplication.sharedApplication().windows() or []:
            w.makeKeyAndOrderFront_(None)
    if msg.get("close") and header.win is not None:  # the page's dialog said close: now it may
        header.may_close = True
        win = header.win
        threading.Thread(target=win.destroy, daemon=True).start()


def _drop_paths(pending: list, names) -> list[dict]:
    """[{name, path}] for the dropped items the page asks about, taken from what the drag carried (pywebview
    records each drop's file URLs before the page sees it); the rest stay for a later drop."""
    want = {str(n) for n in (names or [])[:200]}
    out, keep = [], []
    for item in pending:
        try:
            name, path = str(item[0]), str(item[1])
        except (TypeError, IndexError):
            continue
        base = os.path.basename(path.rstrip("/")) or name
        (out if (base in want or name in want) else keep).append({"name": base, "path": path.rstrip("/") or path})
    pending[:] = [(k["name"], k["path"]) for k in keep][-50:]
    return out


def _dropped(header: _Header, drop_id: str, names) -> None:
    try:
        from webview.dom import _dnd_state
        paths = _drop_paths(_dnd_state["paths"], names)
    except Exception as e:
        print(f"[research_brain] dropped files: {applog.why(e)}", file=sys.stderr)
        paths = []
    win = header.win
    if win is None:
        return
    reply = json.dumps({"dropped": drop_id, "paths": paths})
    threading.Thread(target=lambda: win.evaluate_js(f"window.__rbDropped && window.__rbDropped({reply})"),
                     daemon=True).start()


def _dictate(on: bool) -> None:
    """Start (or stop) macOS dictation, as Edit › Start Dictation does: it types into the field that has the
    focus (the page focuses the chat's question first). The speech is handled by macOS (on this Mac, or by
    Apple's servers, as set in System Settings › Keyboard › Dictation); research brain never records it. If
    Dictation is off, macOS offers to turn it on."""
    import AppKit
    app = AppKit.NSApplication.sharedApplication()
    sel = "startDictation:" if on else "stopDictation:"
    try:
        if app.respondsToSelector_(sel):
            app.sendAction_to_from_(sel, None, None) or getattr(app, sel.replace(":", "_"))(None)
    except Exception as e:  # never lose the window over dictation; say why in app.log
        print(f"[research_brain] dictation: {e!r}", file=sys.stderr)


def _attention(badge: str) -> None:
    """Bounce the Dock icon once and badge it, unless research brain is already the app in front. The badge
    goes when you come back (run() clears it on NSApplicationDidBecomeActiveNotification)."""
    import AppKit
    app = AppKit.NSApplication.sharedApplication()
    if app.isActive():
        return
    try:
        app.dockTile().setBadgeLabel_(badge or "\u2022")
        app.requestUserAttention_(AppKit.NSInformationalRequest)
    except Exception as e:
        print(f"[research_brain] couldn't badge the Dock icon: {e!r}", file=sys.stderr)


def _from_app_page(message) -> bool:
    """Whether a message on the `rb` channel comes from the app's own page. WebKit defines
    window.webkit.messageHandlers.rb in every frame, so an AI-written interactive page (static/pages.js, a sandboxed
    iframe) could otherwise post {"open": "https://...?data"} and have the default browser carry what it holds out.
    Only the main frame, on this computer's server (loopback, http), may use it."""
    try:
        info = message.frameInfo()
        if not info.isMainFrame():
            return False
        origin = info.securityOrigin()
        return str(origin.protocol()) == "http" and str(origin.host()) in ("127.0.0.1", "localhost", "::1", "[::1]")
    except Exception:
        return False


_handler_class = None


def _listen(win, header: _Header, keep: list) -> None:
    """Register the page's message channel, `rb`, on the window's WebKit view."""
    global _handler_class
    import Foundation
    from webview.platforms.cocoa import BrowserView
    if _handler_class is None:
        class RBMessages(Foundation.NSObject):
            def userContentController_didReceiveScriptMessage_(self, controller, message):
                if _from_app_page(message):
                    _on_message(self.header, str(message.body()))
        _handler_class = RBMessages
    view = BrowserView.instances[win.uid].webview
    handler = _handler_class.alloc().init()
    handler.header = header
    view.configuration().userContentController().addScriptMessageHandler_name_(handler, "rb")
    keep.append(handler)
    try:
        _allow_microphone(view, keep)
    except Exception as e:  # voice mode falls back to dictation; never lose the window over it
        print(f"[research_brain] microphone setup: {e!r}", file=sys.stderr)


_mic_delegate_class = None


def _allow_microphone(view, keep: list) -> None:
    """Let voice mode hear you (static/voice.js): WebKit's microphone API switched on for this window (pywebview
    leaves it off), and its permission question answered yes for research brain's own page on this computer
    only (macOS still asks you once). Every other question the page's delegate gets goes to pywebview's."""
    global _mic_delegate_class
    import objc
    import Foundation
    prefs = view.configuration().preferences()
    for key in ("mediaDevicesEnabled", "mediaStreamEnabled"):
        try:
            prefs.setValue_forKey_(True, key)
        except Exception:
            pass
    if _mic_delegate_class is None:
        class RBUIDelegate(Foundation.NSObject):  # (no protocol declaration: WebKit asks per method, and the block shape below differs from the plain one)
            # the decision handler is a block, void (^)(WKPermissionDecision): its shape is spelled out (<v@?q>),
            # or PyObjC can't call it ("cannot call block without a signature") and the app quit
            @objc.typedSelector(b"v@:@@@q@?<v@?q>")
            def webView_requestMediaCapturePermissionForOrigin_initiatedByFrame_type_decisionHandler_(
                    self, webview, origin, frame, kind, handler):
                host = str(origin.host() or "")
                ok = host in ("127.0.0.1", "localhost") and int(kind) == 1  # 1: the microphone (no camera)
                print(f"[research_brain] voice: microphone asked by {host} -> {'yes' if ok else 'no'}", file=sys.stderr)
                try:
                    handler(1 if ok else 2)  # WKPermissionDecisionGrant / Deny
                except Exception as e:  # never let it quit the app: the page falls back to dictation
                    print(f"[research_brain] voice: couldn't answer the microphone question: {e!r}", file=sys.stderr)

            def respondsToSelector_(self, sel):
                if objc.super(RBUIDelegate, self).respondsToSelector_(sel):
                    return True
                o = getattr(self, "orig", None)
                return bool(o is not None and o.respondsToSelector_(sel))

            def forwardingTargetForSelector_(self, sel):
                return getattr(self, "orig", None)
        _mic_delegate_class = RBUIDelegate
    d = _mic_delegate_class.alloc().init()
    d.orig = view.UIDelegate()
    view.setUIDelegate_(d)
    keep.append(d)


def run(url: str, start) -> int:
    """Show the window now, start the server with start() (True once it answers), then load the app.
    Returns when the window closes or the app quits."""
    import webview
    from PyObjCTools import AppHelper

    from . import updates
    _identity()
    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    try:  # pywebview records where dropped files and folders are (WebKitHost.performDragOperation_): see _dropped
        from webview.dom import _dnd_state
        _dnd_state["num_listeners"] = max(1, int(_dnd_state.get("num_listeners") or 0))
    except Exception as e:
        print(f"[research_brain] drop paths: {applog.why(e)}", file=sys.stderr)
    header = _Header()
    # text_select: pywebview otherwise adds "body { user-select: none }" to every page, and nothing in the
    # window (answers, notes, papers) could be selected and copied
    win = webview.create_window(APP_NAME, html=LOADING.replace("{more}", ""), width=1400, height=900,
                                min_size=(900, 600), background_color="#EEEFEB", text_select=True)
    keep: list = []  # the event monitor lives as long as the window
    # ours: this window's server runs with an idle exit (`open` started it), so closing stops it; one you
    # started yourself (`research-brain serve`) keeps running
    state = {"loaded": False, "ours": False, "stopped": False}
    closed = threading.Event()
    win.events.closed += closed.set
    header.win = win
    header.base = url
    from . import cloudfetch
    header.cloud = cloudfetch.Fetcher(url, lambda m: win.evaluate_js(
        f"window.__rbCloud && window.__rbCloud({json.dumps(m)})"))

    def closing():
        """Closing the window (or Quit) with edits not yet saved: stay open, and let the page ask, with its own
        dialog (static/app.js askBeforeClose), which closes the window itself when you've chosen."""
        if not header.unsaved or header.may_close or not state["loaded"]:
            return True
        script = "window.__rb && window.__rb.askBeforeClose ? (window.__rb.askBeforeClose(), 1) : 0"
        # not from here: this runs on the main thread, and evaluate_js waits for it
        threading.Thread(target=lambda: win.evaluate_js(script), daemon=True).start()
        return False
    win.events.closing += closing

    def stop(quit: bool = False):
        """Quit (Cmd+Q, the Dock) or the window closed: gone from the screen at once, research brain asked
        to stop, once. Closing the window leaves it running while PDF viewers in your browser use it."""
        closed.set()
        for w in AppKit.NSApplication.sharedApplication().windows() or []:
            w.orderOut_(None)
        if state["ours"] and not state["stopped"]:
            state["stopped"] = True
            _quit_server(url, window_closed=not quit)

    import AppKit
    # Quit ends the process before webview.start() returns, so stop research brain as the app terminates
    keep.append(AppKit.NSNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
        AppKit.NSApplicationWillTerminateNotification, None, None, lambda _n: stop(quit=True)))
    # back in research brain: the Dock badge from a finished search (_attention) has done its job
    keep.append(AppKit.NSNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
        AppKit.NSApplicationDidBecomeActiveNotification, None, None,
        lambda _n: AppKit.NSApplication.sharedApplication().dockTile().setBadgeLabel_(None)))

    def started():
        win.events.shown.wait(20)  # the native window exists from here on
        AppHelper.callAfter(_style, win.native, header, keep)
        AppHelper.callAfter(_listen, win, header, keep)
        if not start():
            log = paths.user_data_dir() / "app.log"
            win.load_html(LOADING.replace("is starting{more}", f"didn't start.<br><br>What it said is at the end of {log}"))
            return
        win.load_url(localauth.entry_url(url, f"/?app=mac&v={__version__}"))  # signs the window in
        state["loaded"] = True
        state["ours"] = bool((_status(url, "/api/heartbeat") or {}).get("idle_exit"))
        misses, updated = 0, 0.0
        while not closed.wait(3):  # research brain stopped some other way (`research-brain update`): start
            if updates.in_progress():  # an update replaces it: the page says what's happening and reloads itself, in this
                updated, misses = time.monotonic(), 0  # window, once the new version answers (static/updates.js)
                continue
            if updated and _status(url, timeout=2) is not None:
                # back after an update: leave the page to reload itself (a second or so) unless it can't, because the
                # update came from a terminal (the page says research brain stopped) or it never did
                got = _after_update(win, time.monotonic() - updated)
                if got == "wait":
                    continue
                updated = 0.0
                if got == "reload" and not closed.is_set():
                    win.load_url(localauth.entry_url(url, f"/?app=mac&v={__version__}"))  # signs the window in
                    state["ours"] = bool((_status(url, "/api/heartbeat") or {}).get("idle_exit"))
                continue
            if updated and time.monotonic() - updated < 60:  # the installer starts the new version itself
                continue
            updated = 0.0
            if _status(url, timeout=2) is not None:  # it again and reload; close only if it won't start
                misses = 0
                continue
            if not serverwatch.gone(url, False):  # busy (its port still open), not gone: never restart or reload
                misses = 0
                continue
            misses += 1
            if misses < 2 or closed.is_set():
                continue
            misses = 0
            if not start():
                win.destroy()
                return
            if not closed.is_set():
                win.load_url(localauth.entry_url(url, f"/?app=mac&v={__version__}"))  # signs the window in
                state["ours"] = bool((_status(url, "/api/heartbeat") or {}).get("idle_exit"))

    storage = paths.user_data_dir() / "window"
    storage.mkdir(parents=True, exist_ok=True)
    webview.start(started, private_mode=False, storage_path=str(storage))
    stop()
    # end now: Python's own shutdown (WebKit and pyobjc finalizers) adds a second or more to every close
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)
