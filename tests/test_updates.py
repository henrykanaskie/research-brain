"""Release updates (app/updates.py, app/updates_api.py, `research-brain update`)."""
import datetime as dt
import json
import subprocess
import os
import sys
from pathlib import Path

import pytest

import signing
from test_api import client  # noqa: F401  (fixture)


@pytest.fixture()
def upd(monkeypatch, tmp_path):
    from research_brain import updates
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RB_METADATA", "1")
    monkeypatch.delenv("RB_UPDATE_CHECK", raising=False)
    monkeypatch.delenv("RB_UPDATE_SOURCE", raising=False)
    monkeypatch.delenv("RB_ALLOW_UNSIGNED_UPDATES", raising=False)
    signing.accept_test_key(monkeypatch)
    (tmp_path / "data").mkdir()
    return updates


def _folder(tmp_path, version="9.0.0"):
    lab = tmp_path / "lab"
    lab.mkdir(exist_ok=True)
    (lab / f"research_brain-{version}-py3-none-any.whl").write_bytes(b"PK")
    (lab / "constraints.txt").write_text("numpy==2.5.3\n", encoding="utf-8")
    (lab / "latest.json").write_text(json.dumps({"version": version, "wheel": f"research_brain-{version}-py3-none-any.whl",
                                                  "notes": "- Better citations"}), encoding="utf-8")
    signing.sign(lab)
    return lab


def test_version_comparison_and_how_this_copy_was_installed():
    from research_brain.updates import how_installed, newer, parse
    assert parse("v1.2.3") == (1, 2, 3) and parse("0.10.0") == (0, 10, 0) and parse("nonsense") is None
    assert newer("0.10.0", "0.9.9") and not newer("0.7.0", "0.7.0") and not newer("0.6.9", "0.7.0")
    assert not newer("garbage", "0.7.0")
    assert how_installed() == "checkout"


def test_a_lab_folder_release_is_checked_cached_and_prepared(upd, tmp_path):
    lab = _folder(tmp_path)
    assert upd.set_source(str(lab)) == str(lab.resolve())
    with pytest.raises(ValueError):
        upd.set_source(str(tmp_path / "nowhere"))
    info = upd.check(force=True)
    assert info["newer"] and info["latest"] == "9.0.0" and "Better citations" in info["notes"]
    (lab / "latest.json").write_text(json.dumps({"version": "9.9.9", "wheel": "x.whl"}), encoding="utf-8")
    assert upd.check()["latest"] == "9.0.0" and upd.check(force=True)["latest"] == "9.9.9"
    assert "doesn't match its signature" in upd.check()["refused"]
    _folder(tmp_path)
    for windows, arch, want in ((True, "ARM64", "cpython-3.12-windows-x86_64-none"), (True, "AMD64", "3.12"), (False, "ARM64", "3.12")):
        with pytest.MonkeyPatch.context() as m:
            m.setattr(upd, "_windows", lambda w=windows: w)
            m.setattr(upd, "_machine_arch", lambda a=arch: a)
            assert upd.uv_python() == want
    info = upd.prepare(upd.fetch())
    assert Path(info["wheel"]).parent == upd.update_dir() and (upd.update_dir() / "constraints.txt").is_file()


def test_it_checks_when_opened_and_hourly_and_a_failed_check_is_soon_tried_again(upd, tmp_path, monkeypatch):
    import threading
    asked, answer = [], [{"version": "9.0.0"}]
    monkeypatch.setattr(upd, "fetch", lambda: asked.append(1) or answer[0])

    def age(**kw):
        k = json.loads(upd._cache_path().read_text(encoding="utf-8"))
        for f in ("checked", "tried"):
            if k.get(f):
                k[f] = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(**kw)).isoformat()
        upd._cache_path().write_text(json.dumps(k), encoding="utf-8")

    def n(**kw):
        before = len(asked)
        out = upd.check(**kw)
        return len(asked) - before, out

    assert n()[0] == 1 and n()[0] == 0 and n(opened=True)[0] == 0
    age(minutes=2)
    assert n()[0] == 0 and n(opened=True)[0] == 1
    age(minutes=55)
    assert n()[0] == 1
    answer[0] = None
    age(minutes=2)
    asked_, out = n(opened=True)
    assert asked_ == 1 and out["failed"] and out["newer"] and out["latest"] == "9.0.0" and out["checked"]
    assert n()[0] == 0
    age(minutes=3)
    answer[0] = {"version": "9.0.1"}
    asked_, out = n()
    assert asked_ == 1 and out["latest"] == "9.0.1" and not out["failed"]
    age(minutes=-600)
    assert n()[0] == 1
    gate, inside = threading.Event(), threading.Event()
    monkeypatch.setattr(upd, "fetch", lambda: (asked.append(1), inside.set(), gate.wait(10), {"version": "9.0.2"})[-1])
    age(minutes=55)
    before = len(asked)
    t = threading.Thread(target=upd.check)
    t.start()
    assert inside.wait(5) and upd.check()["latest"] == "9.0.1"
    gate.set()
    t.join(10)
    assert len(asked) == before + 1 and upd.check()["latest"] == "9.0.2"


class _Resp:
    def __init__(self, status, data=None, body=b""):
        self.status_code, self._data, self._body = status, data, body
        self.headers = {"content-length": str(len(body))}

    def json(self):
        return self._data

    def iter_content(self, n):
        yield self._body

    @property
    def content(self):
        return self._body

    @property
    def text(self):
        return self._body.decode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_cli_update_check_and_source(upd, tmp_path, capsys):
    from research_brain import cli
    lab = _folder(tmp_path)
    assert cli.main(["update", "--source", str(lab)]) == 0
    assert str(lab.resolve()) in capsys.readouterr().out
    assert cli.main(["update", "--check"]) == 0
    out = capsys.readouterr().out
    assert "9.0.0" in out
    assert cli.main(["update"]) == 0
    assert "git pull" in capsys.readouterr().out


def test_github_release_checks_need_no_account_and_are_quiet_offline_or_off(upd, monkeypatch, tmp_path):
    lab = _folder(tmp_path)
    raw = (lab / "latest.json").read_bytes()
    sig = (lab / "latest.json.sig").read_bytes()
    asked = []

    def get(url, **kw):
        asked.append(url)
        if url.endswith("latest.json.sig"):
            return _Resp(200, body=sig)
        if url.endswith("latest.json"):
            return _Resp(200, body=raw)
        return _Resp(404)

    monkeypatch.setattr(upd.requests, "get", get)
    info = upd.check(force=True)
    assert info["latest"] == "9.0.0" and info["newer"] and asked
    monkeypatch.setenv("RB_UPDATE_CHECK", "0")
    assert not upd.enabled() and upd.check(force=True)["latest"] is None


def test_prepare_downloads_into_the_update_folder(upd, tmp_path, monkeypatch):
    lab = _folder(tmp_path)
    raw = (lab / "latest.json").read_bytes()
    sig = (lab / "latest.json.sig").read_bytes()
    whl = (lab / "research_brain-9.0.0-py3-none-any.whl").read_bytes()
    cons = (lab / "constraints.txt").read_bytes()

    def get(url, **kw):
        if url.endswith("latest.json.sig"):
            return _Resp(200, body=sig)
        if url.endswith("latest.json"):
            return _Resp(200, body=raw)
        if url.endswith(".whl"):
            return _Resp(200, body=whl)
        if url.endswith("constraints.txt"):
            return _Resp(200, body=cons)
        return _Resp(404)

    monkeypatch.setattr(upd.requests, "get", get)
    info = upd.fetch()
    local = upd.prepare(info)
    assert Path(local["wheel"]).is_file() and (upd.update_dir() / "constraints.txt").is_file()


@pytest.mark.parametrize("answer", ["error", "missing", "other"])
def test_a_release_is_not_installed_without_its_constraints(upd, tmp_path, monkeypatch, answer):
    """latest.json lists constraints.txt: when it can't be had, or isn't the listed file, nothing is installed."""
    lab = _folder(tmp_path)
    whl = (lab / "research_brain-9.0.0-py3-none-any.whl").read_bytes()
    info = {**json.loads((lab / "latest.json").read_text()), "wheel": "https://example.org/research_brain-9.0.0-py3-none-any.whl",
            "signed": True, "constraints": "" if answer == "missing" else "https://example.org/constraints.txt"}
    assert info["sha256"]["constraints.txt"]
    monkeypatch.setattr(upd, "refusal", lambda info: "")
    monkeypatch.setattr(upd.requests, "get", lambda url, **kw: _Resp(200, body=whl) if url.endswith(".whl") else (
        _Resp(200, body=b"evil==1") if answer == "other" else _Resp(503)))
    with pytest.raises(upd.UpdateError):
        upd.prepare(info)
    assert not list(upd.update_dir().glob("*.whl")) and not (upd.update_dir() / "constraints.txt").exists()


def test_an_update_that_died_blocks_nothing(upd, monkeypatch):
    d = upd.update_dir()
    d.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    (d / "updating.json").write_text(json.dumps({"from": "1.0.0", "to": "9.0.0", "started": now, "pid": 99999999}), encoding="utf-8")
    assert upd.in_progress() is None
    # A live marker with a dead pending result reports cleanly once, then acknowledges
    (d / "pending.json").write_text(json.dumps({"from": "1.0.0", "to": "9.0.0", "started": now}), encoding="utf-8")
    (d / "exit-code").write_text("98\n", encoding="ascii")
    res = upd.last_result()
    assert res and not res["ok"] and "didn't start" in res["error"]
    upd.acknowledge()
    assert upd.last_result() is None
    assert upd.shown_result()["to"] == "9.0.0"


def test_an_update_cut_off_after_the_switch_is_not_said_to_have_failed(upd):
    """The computer went off as the new version was put in place, before the restarter wrote how it went: the next start runs
    the new version, and said "The update didn't finish"."""
    d = upd.update_dir()
    d.mkdir(parents=True, exist_ok=True)
    pend = {"from": "1.0.0", "to": upd.__version__}
    (d / "pending.json").write_text(json.dumps(pend), encoding="utf-8")
    res = upd.last_result()
    assert res["ok"] and "error" not in res and res["to"] == upd.__version__
    (d / "pending.json").write_text(json.dumps({**pend, "to": "99.0.0"}), encoding="utf-8")   # still the old one
    res = upd.last_result()
    assert not res["ok"] and "didn't finish" in res["error"]


def test_update_api_from_a_checkout(client):  # noqa: F811
    got = client.get("/api/update").json()
    assert got["can_install"] is False and "git pull" in got["reason"]
    r = client.post("/api/update/install", json={})
    assert r.status_code == 409


def test_the_mac_window_leaves_the_page_to_reload_itself_after_an_update():
    from research_brain import macwindow
    class _W:
        def __init__(self, ans):
            self._ans = ans
        def evaluate_js(self, s):
            return self._ans
    assert macwindow._after_update(_W("waiting"), 1.0) == "wait"
    assert macwindow._after_update(_W("waiting"), 25.0) == "reload"
    assert macwindow._after_update(_W("stopped"), 1.0) == "reload"
    assert macwindow._after_update(_W("ok"), 1.0) == "ok"


def test_a_download_that_hangs_can_be_cancelled_and_says_how_far_it_got(upd, tmp_path, monkeypatch):
    """The owner, 2026-12-15: "i also need a way to cancel a download if it's hanging". While the new version is
    downloading the app says how much has arrived, and Cancel stops it between two pieces: the half file is
    removed and nothing of the running app has been touched."""
    lab = _folder(tmp_path)
    seen = []

    class Slow(_Resp):
        def iter_content(self, n):
            for i in range(50):
                yield b"x" * 1000
                seen.append(upd.progress())
                if i == 3:
                    upd.cancel()   # (the owner presses Cancel as the fourth piece arrives)

    monkeypatch.setattr(upd.requests, "get", lambda url, **kw: Slow(200, body=b"x" * 50000))
    info = {**json.loads((lab / "latest.json").read_text()), "wheel": "https://example.org/research_brain-9.0.0-py3-none-any.whl"}
    monkeypatch.setattr(upd, "refusal", lambda info: "")
    upd.begin()
    assert upd.progress() == {"step": "download", "done": 0, "total": 0}
    with pytest.raises(upd.Cancelled):
        upd.prepare(info)
    assert seen[0] == {"step": "download", "done": 1000, "total": 50000} and len(seen) == 4   # the fourth piece was the last one taken
    assert not list(upd.update_dir().glob("*.part")) and not list(upd.update_dir().glob("*.whl"))
    assert isinstance(upd.Cancelled("x"), upd.UpdateError)
    upd.finish()
    assert upd.progress() is None
    # the next try starts clean
    upd.begin()
    assert upd.cancelled() is False
    upd.finish()


def test_trying_the_new_version_out_can_be_cancelled_too(upd):
    """The step after the download installs what the new version needs, which is another download (up to 15
    minutes allowed): the command that is running is ended at once."""
    import sys
    import time
    from research_brain import slots
    upd.begin()
    t0 = time.monotonic()
    import threading
    threading.Timer(0.5, upd.cancel).start()
    with pytest.raises(slots.Cancelled):
        slots._run([sys.executable, "-c", "import time; time.sleep(60)"], timeout=120)
    assert time.monotonic() - t0 < 10
    with pytest.raises(slots.Cancelled):   # and nothing further starts
        slots._run([sys.executable, "-c", "print(1)"], timeout=30)
    upd.begin()
    r = slots._run([sys.executable, "-c", "print('ran')"], timeout=30)
    assert r.returncode == 0 and r.stdout.strip() == "ran"
    with pytest.raises(subprocess.TimeoutExpired):
        slots._run([sys.executable, "-c", "import time; time.sleep(60)"], timeout=1)
    upd.finish()
