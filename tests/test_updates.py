"""Release updates (app/updates.py, app/updates_api.py, `research-brain update`)."""
import datetime as dt
import json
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
