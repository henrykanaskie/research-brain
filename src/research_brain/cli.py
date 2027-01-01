"""The `research-brain` command.

    research-brain                       start the app (same as `serve`) and open it in the browser
    research-brain open                  open it like an app: starts it if needed, stops after its windows close
    research-brain link                    print a one-time address that opens it in any browser on this computer
    research-brain quit                  stop it
    research-brain install-app [--remove] add it to the Dock/Launchpad (macOS), Start menu or app menu
    research-brain uninstall             remove the program (your library stays)
    research-brain serve [--port P] [--vault DIR | --profile NAME] [--no-open]
    research-brain --version
    research-brain where                 print the data folder and the library this would use
    research-brain profiles              list profiles
    research-brain profiles create NAME [--path DIR]
    research-brain profiles use NAME     open NAME from the next start on
    research-brain backup [--schedule]   snapshot the library into local git history (nightly with --schedule), and
                                         back it up, PDFs included, to the backup folder when one is set in Settings
    research-brain restore --from DIR --into NEWDIR [--snapshot ID]   get a library back from a backup folder
    research-brain export FILE.zip [--no-pdfs]          says what the file holds first
    research-brain export FILE.rbvault --encrypt [--no-pdfs]   asks for a passphrase and encrypts the file
    research-brain import FILE --profile NAME           a zip or an encrypted export (asks for its passphrase)
    research-brain move-legacy-vault     move an old ./vault into the data folder (server must be stopped)

`serve` supervises the server process: when the app asks for a restart (switching profile, moving the
legacy library) it writes RB_RESTART_FILE and exits, and serve starts it again with the new settings.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from . import __version__, localauth, paths, serving


HOST = "127.0.0.1"  # the only address the server listens on: this computer


def _port_in_use(host: str, port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def _claude_hint() -> None:
    if os.environ.get("RB_CLAUDE_BIN") or os.environ.get("RB_AGENT") or \
            any(shutil.which(n) for n in ("claude", "codex", "agy", "copilot", "opencode", "cursor-agent", "ollama")) or \
            (Path.home() / ".local/bin/claude").exists() or (Path.home() / ".claude/local/claude").exists():
        return
    print("Note: no AI agent CLI was found on your PATH. Your library, PDFs, search, graph, review and the browser\n"
          "extension all work without one; critiques and Ask/Research need an AI tool you already have (Claude Code,\n"
          "Codex, Antigravity, Copilot, OpenCode, Cursor) or a local model server (Ollama, LM Studio). No API key needed.\n"
          "Pick one in View > Library settings > AI agent.")


def _open_browser(url: str) -> None:
    from . import launcher
    if not launcher.open_browser(localauth.entry_url(url)):  # /enter signs the browser in (app/localauth.py)
        print(launcher.no_window(url), flush=True)


def _open_when_ready(url: str, port: int) -> None:
    def run():
        for _ in range(120):
            try:
                with urllib.request.urlopen(url + "/api/status", timeout=1):
                    break
            except OSError:
                time.sleep(0.5)
        else:
            return
        from . import launcher
        if why := launcher.not_ours(port):  # another program took the port first
            print(why, file=sys.stderr)
        else:
            _open_browser(url)
    threading.Thread(target=run, daemon=True).start()


def _std(stream):
    """The OS handle behind sys.stdout / sys.stderr, for a child to write to; DEVNULL when there is none."""
    try:
        stream.flush()
        return stream.fileno()
    except (AttributeError, OSError, ValueError):
        return subprocess.DEVNULL


def _quiet_child() -> dict:
    """How serve starts the server on Windows when opened as an app (`open`, from the Start menu): no console
    window, and this process's output (app.log) handed on explicitly. Opened with pythonw, the server gets no
    stdout or stderr otherwise, stops while it starts, and says nothing: the window waited on a server that
    was gone ("research brain is starting" for minutes, with no CPU use)."""
    return {"creationflags": 0x08000000, "stdin": subprocess.DEVNULL,
            "stdout": _std(sys.stdout), "stderr": _std(sys.stderr)}


def cmd_serve(a) -> int:
    port = a.port
    if a.vault:
        os.environ["RB_VAULT"] = str(Path(a.vault).expanduser().resolve())
    if a.profile:
        if not paths.valid_profile(a.profile):
            print(f"Invalid profile name {a.profile!r}", file=sys.stderr)
            return 2
        os.environ["RB_PROFILE"] = a.profile
    url = f"http://{HOST}:{port}"
    from . import launcher
    if _port_in_use(HOST, port):
        if why := launcher.not_ours(port):
            print(why, file=sys.stderr)
            return 3  # (no fault of this version: app/slots.py SHIM_SOURCE)
        print(f"Port {port} is already in use; research_brain may already be running: {url}")
        if not a.no_open:
            _open_browser(url)
        return 0
    with serving.on(port):
        return _serve(a, port, url)


def _serve(a, port: int, url: str) -> int:
    _claude_hint()
    restart_file = Path(tempfile.mkdtemp(prefix="rb_sup_")) / "restart.json"
    first = True
    child: subprocess.Popen | None = None

    def forward(sig, _frame):
        if child and child.poll() is None:
            child.send_signal(sig)
    signal.signal(signal.SIGTERM, forward)
    try:
        while True:
            from . import migrate
            if why := migrate.why_not():  # said in the window too (launcher.why_not_started)
                print(why, file=sys.stderr)
                return 3  # (no fault of this version: app/slots.py SHIM_SOURCE)
            if paths.load_settings().get("move_legacy_on_start"):
                try:
                    dst = paths.move_legacy_vault()
                    print(f"Moved your library to {dst} (the old folder was renamed, not deleted).")
                except paths.MoveError as e:
                    print(f"Couldn't move the old library: {e}")
                    paths.save_settings({"move_legacy_on_start": None})
            r = paths.resolve()
            for n in r.notices:
                print(n)
            print(f"research_brain {__version__}: {url}  library: {r.vault}"
                  + (f"  profile: {r.profile}" if r.profile else "") + "  (Ctrl+C to stop)")
            env = dict(os.environ, RB_RESTART_FILE=str(restart_file), RB_PORT=str(port))
            if getattr(a, "quit_when_closed", False):
                env.setdefault("RB_IDLE_EXIT", "180")
            args = [sys.executable, "-m", "uvicorn", "research_brain.server:app", "--host", HOST, "--port", str(port),
                    "--log-level", a.log_level,
                    # a request still running when it stops (an AI answer being written) is given 5 s, not for ever: Quit
                    # and an update (app/update_run.py waits for this process) would otherwise wait on it
                    "--timeout-graceful-shutdown", "5"]
            quiet = _quiet_child() if os.name == "nt" and getattr(a, "quit_when_closed", False) else {}
            child = subprocess.Popen(args, env=env, cwd=str(paths.app_root()), **quiet)  # no console window when opened as an app
            if first and not a.no_open:
                _open_when_ready(url, port)
            first = False
            code = child.wait()
            if not restart_file.exists():
                return code
            try:
                req = json.loads(restart_file.read_text(encoding="utf-8") or "{}")
            except ValueError:
                req = {}
            restart_file.unlink(missing_ok=True)
            if req.get("profile"):  # the app selected a profile in settings.json; let that win
                os.environ.pop("RB_PROFILE", None)
            for _ in range(40):  # wait for the port to be free again
                if not _port_in_use(HOST, port):
                    break
                time.sleep(0.25)
            print("Restarting research_brain…")
    except KeyboardInterrupt:
        if child and child.poll() is None:
            if sys.platform != "win32":
                child.send_signal(signal.SIGINT)
            # on Windows, Ctrl+C already reached the server (same console); it only needs time to stop
            try:
                child.wait(10)
            except subprocess.TimeoutExpired:
                child.kill()
        return 0
    finally:
        shutil.rmtree(restart_file.parent, ignore_errors=True)


def cmd_where(a) -> int:
    r = paths.resolve(a.vault, a.profile)
    out = r.as_dict()
    out.update(version=__version__, extension=str(paths.app_root() / "extension"),
               settings=str(paths.settings_path()))
    print(json.dumps(out, indent=1))
    return 0


def cmd_backup(a) -> int:
    from . import backup
    try:
        if a.schedule or a.unschedule:
            print(backup.schedule(enable=not a.unschedule))
            return 0
        vault = paths.resolve(a.vault, a.profile).vault
        paths.check(vault)  # a folder that is not there is not backed up as an empty one
        code = _full_backup(vault)  # the real backup first: it needs no git
        print(backup.snapshot_library(vault))
        return code
    except backup.BackupError as e:
        print(f"backup: {e}", file=sys.stderr)
        return 1


def _full_backup(vault) -> int:
    """The backup with PDFs (app/snapshots.py), to the folder set in Settings. Nothing when none is set."""
    from . import snapshots
    if snapshots.load_config(vault).get("choice") != "set":
        return 0
    try:
        r = snapshots.run(snapshots.library_of(vault))
    except snapshots.Skipped as e:
        print(f"backup: {e}")
        return 0
    except snapshots.BackupError as e:
        print(f"backup: {e}", file=sys.stderr)
        return 1
    print(f"Backed up {r['files']} files ({snapshots.human(r['bytes'])}) to {r['store']}: "
          f"{snapshots.human(r['copied_bytes'])} new, every copied file checked.")
    for d in r["away"]:
        print(f"backup: the folder {d} is not there. What earlier backups have of it stays in this one as it was last copied. "
              "Put the folder back, or make a new one of that name to go on without what was in it.", file=sys.stderr)
    if r["lost"]:
        print("backup: gone from the library with its folder, and kept as last copied: "
              + ", ".join(f"{n} ({c} files)" for n, c in r["lost"].items()), file=sys.stderr)
    if r["torn"]:
        print("backup: empty or cut short, and kept as last copied before that: " + ", ".join(r["torn"]), file=sys.stderr)
    return 0


def cmd_restore(a) -> int:
    from . import snapshots
    src = Path(a.source).expanduser()
    if (src / snapshots.FOLDER).is_dir():
        src = src / snapshots.FOLDER
    stores = [src] if (src / "snapshots").is_dir() else sorted(d for d in src.iterdir() if snapshots.snapshot_ids(d)) \
        if src.is_dir() else []
    if len(stores) != 1:
        print("restore: no backups in that folder." if not stores else
              "restore: that folder holds backups of several libraries. Name one of:\n  " + "\n  ".join(
                  f"{d}   (newest: {snapshots.snapshot_ids(d)[0]}, {(snapshots._newest(d).get('totals') or {}).get('files', 0)} files)"
                  for d in stores),
              file=sys.stderr)
        return 1
    snaps = snapshots.snapshots(stores[0])
    if a.list or not a.into:
        for sn in snaps:
            print(f"{sn['id']}  " + ("damaged: its list of files can't be trusted" if sn.get("damaged") else
                                     f"{sn['files']} files  {snapshots.human(sn['bytes'])}"))
        if not a.list:
            print("restore: give --into NEWDIR (a new, empty folder).", file=sys.stderr)
        return 0 if a.list else 1
    if not snaps:
        print("restore: no backups in that folder.", file=sys.stderr)
        return 1
    newest = next((sn["id"] for sn in snaps if not sn.get("damaged")), snaps[0]["id"])
    if not a.snapshot and newest != snaps[0]["id"]:
        print(f"The newest backup, {snaps[0]['id']}, is damaged. The newest whole one is {newest}.", file=sys.stderr)
    try:
        r = snapshots.restore(stores[0], a.snapshot or newest, a.into)
    except snapshots.BackupError as e:
        print(f"restore: {e}", file=sys.stderr)
        return 1
    print(f"Restored the backup {r['id']} into {r['into']}: {r['verified']} of {r['files']} files match the backup's "
          f"checksums ({snapshots.human(r['bytes'])}).")
    for f in r["failed"]:
        print(f"  NOT restored: {f['file']} ({f['why']})", file=sys.stderr)
    for f in r["renamed"]:
        print(f"  under another name, which this computer allows: {f['file']} is {f['as']}")
    if r["ok"]:
        print(f"Open it with: research-brain serve --vault \"{r['library']}\"")
    return 0 if r["ok"] else 1


def cmd_profiles(a) -> int:
    from . import profiles
    try:
        if a.action == "create":
            out = profiles.create(a.name, a.path)
            print(f"Created profile {out['name']} at {out['path']}")
        elif a.action == "use":
            out = profiles.select(a.name)
            print(f"research_brain will open profile {out['name']} ({out['path']}) from the next start on.")
        else:
            cur = paths.resolve()
            for p in profiles.list_profiles(cur)["profiles"]:
                mark = "*" if p["selected"] else " "
                print(f"{mark} {p['name']:<20} {p['notes']:>6} notes  {p['path']}")
    except profiles.ProfileError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


def _ask_passphrase(prompt: str, confirm: bool = False) -> str | None:
    """A passphrase typed at the terminal (not shown), or one line from stdin when it is piped. Never an
    argument: other programs on the computer can read a command line. None (with a message) when unusable."""
    if sys.stdin is not None and sys.stdin.isatty():
        import getpass
        p = getpass.getpass(prompt + ": ")
        if confirm and p and getpass.getpass("Type it again: ") != p:
            print("The two passphrases are different. Nothing was written.", file=sys.stderr)
            return None
    else:
        p = (sys.stdin.readline() if sys.stdin is not None else "").rstrip("\r\n")
    if not p:
        print("No passphrase given.", file=sys.stderr)
        return None
    return p


def cmd_export(a) -> int:
    from . import vaultzip
    try:
        return _export(a)
    except vaultzip.ExportError as e:
        print(f"export: {e}", file=sys.stderr)
        return 1


def _export(a) -> int:
    from . import vaultcrypt, vaultzip
    r = paths.resolve(a.vault, a.profile)
    paths.check(r.vault)
    w = vaultzip.export_warning(not a.no_pdfs, r.vault)
    # said before anything is written (stderr, so a script reading stdout is not disturbed)
    for line in (w["contains"], w["pdfs"], w["not_included"], w["beside"], w["passphrase"] if a.encrypt else w["no_passphrase"]):
        if line:
            print(line, file=sys.stderr)
    dest = Path(a.file).expanduser()
    if not a.encrypt:
        m = vaultzip.export_zip(r.vault, dest, include_pdfs=not a.no_pdfs)
    else:
        passphrase = _ask_passphrase("Passphrase for the export", confirm=True)
        if passphrase is None:
            return 1
        # what is encrypted is first a plain zip: never beside `dest`, which may be a cloud folder or somebody's USB stick
        from . import diskspace
        tmpdir = Path(tempfile.mkdtemp(prefix="rb_export_"))
        try:
            m = vaultzip.export_zip(r.vault, tmpdir / "plain.zip", include_pdfs=not a.no_pdfs)
            dest.parent.mkdir(parents=True, exist_ok=True)
            diskspace.ensure_room(dest.parent, (tmpdir / "plain.zip").stat().st_size, "the export")
            vaultcrypt.encrypt_file(tmpdir / "plain.zip", dest, passphrase)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
    paths.log(f"exported {r.vault} to {a.file} (encrypted={'yes' if a.encrypt else 'no'})")
    print(f"Wrote {a.file}: {m['notes']} notes, {m['pdfs']} PDFs, {m['bytes'] / 1e6:.1f} MB"
          + (", encrypted with your passphrase" if a.encrypt else ""))
    return 0


def cmd_import(a) -> int:
    from . import migrate, profiles, vaultcrypt, vaultzip
    if not paths.valid_profile(a.profile):
        print("Profile names use lowercase letters, digits, - and _", file=sys.stderr)
        return 2
    if a.profile in profiles.names() and paths.profile_path(a.profile).exists():
        print(f"Profile {a.profile!r} already exists; pick a new name.", file=sys.stderr)
        return 1
    target = paths.user_data_dir() / "profiles" / a.profile
    src, tmpdir = Path(a.file).expanduser(), None
    if not src.is_file():
        print(f"import: there is no file {src}", file=sys.stderr)
        return 1
    try:
        if vaultcrypt.file_is_encrypted(src):
            passphrase = _ask_passphrase("Passphrase of this export")
            if passphrase is None:
                return 1
            import tempfile
            tmpdir = Path(tempfile.mkdtemp(prefix="rb_import_"))
            vaultcrypt.decrypt_file(src, tmpdir / "plain.zip", passphrase)
            src = tmpdir / "plain.zip"
        res = vaultzip.import_zip(src, target)
        migrate.run(target)
    except (vaultzip.ZipImportError, vaultcrypt.VaultCryptError, migrate.SchemaError) as e:
        print(e, file=sys.stderr)
        return 1
    finally:
        if tmpdir is not None:
            shutil.rmtree(tmpdir, ignore_errors=True)
    paths.log(f"imported {a.file} into profile {a.profile}")
    print(f"Imported {res['notes']} notes into profile {a.profile} ({target}). "
          f"Open it with: research-brain profiles use {a.profile}")
    if res["skipped_count"]:
        print(f"Left out ({res['skipped_count']}): " + ", ".join(res["skipped"]))
    if res["allows"]:
        print("Settings that came with this library: " + "; ".join(res["allows"])
              + ". Change them in Settings, Library settings, Permissions, after switching to it.")
    if res["remembers"]:
        print(f"Memory that came with this library: {res['remembers']}. Read and delete it in Memory, above the chat, "
              "after switching to it.")
    return 0


def cmd_link(a) -> int:
    """A one-time address (good for 90 seconds) that signs a browser on this computer in: research brain answers
    only browsers it opened itself (app/localauth.py), and this is how you open it in one of your choosing."""
    from . import launcher
    url = f"http://{HOST}:{a.port}"
    if not launcher._status_ok(url, 5):
        print(f"research brain is not running (nothing answers on port {a.port}), so there is no address to open. Start it with "
              "research-brain open, or with research-brain serve --no-open, which goes on until you press Ctrl+C. Then run this "
              "again. If you gave it another port, give the same one here: research-brain link --port 8991.", file=sys.stderr)
        return 1
    if why := launcher.not_ours(a.port):
        print(why, file=sys.stderr)
        return 1
    print(localauth.entry_url(url, a.path, anyone=True))
    return 0


def cmd_quit(a) -> int:
    """Stop the research brain of this account that runs on this port (the Dock applet's Quit too)."""
    from . import launcher
    try:
        code, said = launcher.stop(a.port, a.wait)
    except KeyboardInterrupt:  # Ctrl+C while it waits for one that is starting
        print("\nNo longer waiting. research brain may still be running.", file=sys.stderr)
        return 130
    if code == 1:
        said += "\nYours also stops by closing its windows (within a few minutes), or with Ctrl+C where research-brain serve runs."
    print(said, file=sys.stderr if code else None)
    return code


def cmd_move_legacy(a) -> int:
    if _port_in_use("127.0.0.1", a.port):
        print(f"Stop research_brain first (something is listening on port {a.port}).", file=sys.stderr)
        return 1
    try:
        dst = paths.move_legacy_vault()
    except paths.MoveError as e:
        print(e, file=sys.stderr)
        return 1
    print(f"Moved your library to {dst}. The old folder was renamed to vault.moved-<date>; delete it once "
          "you've checked everything is there.")
    return 0


def cmd_uninstall(a) -> int:
    from . import uninstall
    return uninstall.cmd_uninstall(a)


def cmd_update(a) -> int:
    from . import slots, updates
    if a.source is not None:
        try:
            v = updates.set_source(a.source)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
        print(f"Update source: {v or 'the GitHub repository (needs a GitHub token or the gh command)'}")
        return 0
    if a.allow_unsigned is not None:
        updates.set_allow_unsigned(a.allow_unsigned == "on")
        print("Unsigned updates: " + ("allowed. Only releases from a folder or address you run yourself should need this."
                                      if a.allow_unsigned == "on" else "refused (the default)."))
        return 0
    info = updates.fetch() if not a.to else None
    if a.to:
        info = updates.fetch_version(a.to)  # that version's own signed latest.json
        if not info:
            # none: a release from before updates were signed, installed only when unsigned updates are allowed
            info = {"version": a.to.lstrip("v"), "tag": "v" + a.to.lstrip("v"), "wheel": "", "signed": False,
                    "unsigned": f"Version {a.to.lstrip('v')} has no signed latest.json (releases up to 2.8.9 weren't signed)."}
            base = updates.fetch()  # a folder source may hold that version's wheel
            if base and base.get("source") and Path(base["source"]).is_dir():
                w = next(Path(base["source"]).glob(f"research_brain-{info['version']}-*.whl"), None)
                if w:
                    info.update(wheel=str(w), source=base["source"])
    if not info:
        src = updates.source()
        print("Couldn't find a release. " + (f"Nothing readable at {src}." if src else
              "Check the internet connection, or set a shared update folder with: research-brain update --source <folder>"),
              file=sys.stderr)
        return 1
    print(f"Installed: {__version__}   Latest: {info['version']}")
    if a.check:
        return 0
    if not a.to and not updates.newer(info["version"]):
        back = slots.untried()
        print("You're up to date." if not back else
              f"{__version__} has not started yet. If it doesn't, the next start goes back to {back['version']} by itself.")
        return 0
    how = updates.how_installed()
    if how == "checkout":
        print("This is a source checkout: update it with `git pull` (then restart the app).")
        return 0
    ok, why_how = updates.can_install(how)
    if not ok:
        print(f"Not installed: {why_how}", file=sys.stderr)
        return 1
    # the signature of latest.json, then the hash of each file, before anything is installed (app/updates.py)
    why = updates.refusal(info)
    if why:
        print(f"Not installed: {why}", file=sys.stderr)
        return 1
    if not info.get("wheel"):
        print("Not installed: this release has no installable wheel.", file=sys.stderr)
        return 1
    try:
        local = updates.prepare(info)
        staged = updates.stage(local)
    except updates.UpdateError as e:
        print(f"Not installed: {e}", file=sys.stderr)
        return 1
    slots.activate(staged["version"], staged["deps_hash"])
    if not updates.newer(staged["version"]):  # an older one you asked for stays (it may not say that it started well)
        slots.back_file().unlink(missing_ok=True)
    print(f"Updated to {staged['version']}. Start it with: research-brain")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="research-brain", description="A local research library for papers and notes.")
    ap.add_argument("--version", action="version", version=f"research_brain {__version__}")
    sub = ap.add_subparsers(dest="cmd")

    def lib_opts(p):
        g = p.add_mutually_exclusive_group()
        g.add_argument("--vault", help="use this library folder (turns off profile switching)")
        g.add_argument("--profile", help="use this profile")

    s = sub.add_parser("serve", help="start the app (default)")
    s.add_argument("--port", type=int, default=int(os.environ.get("RB_PORT", "8765")))
    s.add_argument("--no-open", action="store_true", default=bool(os.environ.get("RB_NO_OPEN")),
                   help="don't open a browser tab")
    s.add_argument("--log-level", default="warning")
    s.add_argument("--quit-when-closed", action="store_true",
                   help="stop by itself a few minutes after the last research brain window closes (what `open` uses)")
    lib_opts(s)
    s.set_defaults(fn=cmd_serve)

    from . import launcher
    o = sub.add_parser("open", help="open research brain like an app: starts it if needed, stops when its windows close")
    o.add_argument("--port", type=int, default=int(os.environ.get("RB_PORT", "8765")))
    o.add_argument("--profile", default="")
    o.set_defaults(fn=launcher.cmd_open)

    ln = sub.add_parser("link", help="print a one-time address that opens research brain in any browser on this computer")
    ln.add_argument("--port", type=int, default=int(os.environ.get("RB_PORT", "8765")))
    ln.add_argument("--path", default="/", help="the page to land on")
    ln.set_defaults(fn=cmd_link)

    q = sub.add_parser("quit", help="stop research brain")
    q.add_argument("--port", type=int, default=int(os.environ.get("RB_PORT", "8765")))
    q.add_argument("--wait", type=float, default=150, metavar="SECONDS",
                   help="how long to wait for one that is still starting (a first start can take two minutes)")
    q.set_defaults(fn=cmd_quit)

    ia = sub.add_parser("install-app", help="add research brain to the Dock/Launchpad, Start menu or app menu")
    ia.add_argument("--remove", action="store_true", help="take the entry away again")
    ia.set_defaults(fn=launcher.cmd_install_app)

    un = sub.add_parser("uninstall", help="remove research brain from this computer (your library stays)")
    un.set_defaults(fn=cmd_uninstall)

    w = sub.add_parser("where", help="print the data folder and which library would be used")
    lib_opts(w)
    w.set_defaults(fn=cmd_where)

    p = sub.add_parser("profiles", help="list, create or select profiles")
    p.add_argument("action", nargs="?", choices=["list", "create", "use"], default="list")
    p.add_argument("name", nargs="?")
    p.add_argument("--path", help="(create) keep this profile's library in this folder")
    p.set_defaults(fn=cmd_profiles)

    e = sub.add_parser("export", help="write the whole library to a zip")
    e.add_argument("file")
    e.add_argument("--no-pdfs", action="store_true")
    e.add_argument("--encrypt", action="store_true",
                   help="ask for a passphrase and encrypt the file (name it FILE.rbvault); it cannot be recovered")
    lib_opts(e)
    e.set_defaults(fn=cmd_export)

    i = sub.add_parser("import", help="unpack a library zip or an encrypted export into a new profile")
    i.add_argument("file")
    i.add_argument("--profile", required=True)
    i.set_defaults(fn=cmd_import)

    rs = sub.add_parser("restore", help="restore a backup into a new folder and check every file")
    rs.add_argument("--from", dest="source", required=True, help="the backup folder (or the drive's folder you chose)")
    rs.add_argument("--into", help="a new, empty folder")
    rs.add_argument("--snapshot", help="which backup (default: the newest); see --list")
    rs.add_argument("--list", action="store_true", help="list the backups")
    rs.set_defaults(fn=cmd_restore)

    b = sub.add_parser("backup", help="snapshot the library into its own local git history")
    b.add_argument("--schedule", action="store_true", help="snapshot every night (Task Scheduler, systemd or launchd)")
    b.add_argument("--unschedule", action="store_true", help="stop the nightly snapshot")
    lib_opts(b)
    b.set_defaults(fn=cmd_backup)

    u = sub.add_parser("update", help="install the newest release (from a shared update folder or GitHub)")
    u.add_argument("--check", action="store_true", help="only say whether there's a newer version")
    u.add_argument("--to", metavar="VERSION", help="install this version (also to go back to an older one)")
    u.add_argument("--source", metavar="FOLDER_OR_URL",
                   help="where releases are published: a shared folder holding latest.json, or its https URL "
                        "(\"\" goes back to GitHub)")
    u.add_argument("--allow-unsigned", choices=["on", "off"], default=None,
                   help="on: also install releases that aren't signed by the project (a folder or address you run "
                        "yourself); off, the default: refuse them. RB_ALLOW_UNSIGNED_UPDATES=1 does the same for one run")
    u.set_defaults(fn=cmd_update)

    m = sub.add_parser("move-legacy-vault", help="move an old ./vault into the data folder")
    m.add_argument("--port", type=int, default=int(os.environ.get("RB_PORT", "8765")))
    m.set_defaults(fn=cmd_move_legacy)
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0].startswith("--") and argv[0] not in ("--version", "-h", "--help"):
        argv = ["serve", *argv]  # `research-brain --profile x` == `research-brain serve --profile x`
    a = ap.parse_args(argv)
    from . import slots
    if slots.is_slot_install():  # compiled when it was installed (slots.COMPILE)
        sys.dont_write_bytecode = True
        os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    for k in ("RB_DATA_DIR", "RB_VAULT", "RB_DOCUMENTS_DIR"):  # whole: the server it starts runs in another folder
        if v := os.environ.get(k, "").strip():
            os.environ[k] = str(Path(v).expanduser().absolute())
    if a.cmd == "profiles" and a.action in ("create", "use") and not a.name:
        ap.error(f"profiles {a.action} needs a NAME")
    try:
        return a.fn(a)
    except paths.Unreadable as e:
        print(e.at_start() if a.cmd in ("serve", "open") else f"This was not done: {e}", file=sys.stderr)
        return 1
    except OSError as e:   # a full disk, a folder that may not be written in
        if a.cmd not in ("export", "import", "restore", "backup", "uninstall"):
            raise
        from . import diskspace
        print(f"{a.cmd}: " + (str(e) if isinstance(e, diskspace.DiskFull) else "This was not done: the disk is full. Free up some "
                              "space, then try again." if diskspace.is_disk_full(e) else f"This was not done: {e}"), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
