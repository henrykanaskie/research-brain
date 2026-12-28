"""Tests for local Manim video generation (manim_api.py, formats.py, intent.py)."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from research_brain import formats, intent, manim_api


VALID_SCENE = """
from manim import *
import numpy as np

class CrossSectionDemo(Scene):
    def construct(self):
        self.camera.background_color = '#0F141B'
        t = Text('Kr excitation cross section', font_size=32)
        self.play(Write(t))
        self.wait(1)
"""


def test_check_script_accepts_valid_manim():
    scene, errs = manim_api.check_script(VALID_SCENE)
    assert scene == "CrossSectionDemo"
    assert errs == []


def test_check_script_blocks_unsafe_imports_and_calls():
    for bad in (
        "import os\nfrom manim import *\nclass S(Scene):\n    def construct(self): os.system('id')",
        "import subprocess\nfrom manim import *\nclass S(Scene):\n    def construct(self): pass",
        "from urllib.request import urlopen\nfrom manim import *\nclass S(Scene):\n    def construct(self): pass",
        "from manim import *\nclass S(Scene):\n    def construct(self): open('/etc/passwd')",
        "from manim import *\nclass S(Scene):\n    def construct(self): eval('1+1')",
        "from manim import *\nclass S(Scene):\n    def construct(self): ().__class__.__bases__",
    ):
        _, errs = manim_api.check_script(bad)
        assert errs, f"Expected AST block for: {bad}"


def test_check_script_requires_scene_and_valid_syntax():
    _, errs = manim_api.check_script("from manim import *\nx = 1 + 2")
    assert any("Scene" in e for e in errs)
    _, errs2 = manim_api.check_script("def broken(:\n    pass")
    assert any("syntax" in e.lower() for e in errs2)


def test_intent_and_format_routing():
    assert intent.make_kind("video") == "manim"
    assert intent.make_kind("/manim") == "manim"
    hit = intent.detect("Make a video explaining this paper")
    assert hit and hit["kind"] == "manim"
    hit2 = intent.detect("Animate the cross-section integral with manim")
    assert hit2 and hit2["kind"] == "manim"

    brief = formats.prompt("rich", only={"manim"})
    assert "```manim" in brief
    assert "ARTIFACT CRAFT & GROUNDING" in brief


def test_manim_routes_status_validation_and_video_serve(tmp_path: Path):
    app = FastAPI()
    manim_api.install(app, root_of=lambda: tmp_path)
    client = TestClient(app)

    r = client.get("/api/manim/status")
    assert r.status_code == 200
    data = r.json()
    assert "ready" in data and "has_latex" in data and "installing" in data and "installing_latex" in data

    # Managed TinyTeX detection finds pdflatex in managed_tinytex_dir/bin/<arch>/
    fake_bin = tmp_path / "tinytex" / "bin" / "universal-darwin"
    fake_bin.mkdir(parents=True, exist_ok=True)
    (fake_bin / ("pdflatex.exe" if manim_api.sys.platform == "win32" else "pdflatex")).write_text("", encoding="utf-8")
    with patch.object(manim_api, "managed_tinytex_dir", return_value=tmp_path / "tinytex"):
        bdir, src = manim_api._find_latex_bin_dir()
        assert bdir == str(fake_bin) and src == "managed"

    # Unsafe script is rejected cleanly before invoking Manim
    r_bad = client.post("/api/manim/render", json={"code": "import os\nclass S(Scene): pass"})
    assert r_bad.status_code == 200
    assert r_bad.json()["ok"] is False
    assert r_bad.json().get("validation_error") is True

    # Bad video id rejected with 400
    assert client.get("/api/manim/video/not-a-valid-id.mp4").status_code == 400

    # Valid cached mp4 is served with video/mp4
    vid = "0123456789abcdef"
    mp4 = tmp_path / ".rb" / "manim" / f"{vid}.mp4"
    mp4.parent.mkdir(parents=True, exist_ok=True)
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42")
    r_vid = client.get(f"/api/manim/video/{vid}.mp4")
    assert r_vid.status_code == 200
    assert r_vid.headers["content-type"].startswith("video/mp4")
    assert r_vid.content.startswith(b"\x00\x00\x00\x18ftypmp42")

    # Render returns not_installed cleanly when env is not ready
    with patch.object(manim_api, "detect_env", return_value={"ready": False, "has_manim": False, "has_ffmpeg": False, "has_latex": False}):
        r_ni = client.post("/api/manim/render", json={"code": VALID_SCENE, "quality": "low"})
        assert r_ni.status_code == 200
        assert r_ni.json()["ok"] is False
        assert r_ni.json().get("not_installed") is True


def test_find_untypeset_math_and_flagship_model_routing():
    from research_brain import budget
    bad = "from manim import *\nclass S(Scene):\n    def construct(self):\n        t = Text('I_e / e')\n"
    assert manim_api.find_untypeset_math(bad) == ["I_e / e"]
    assert manim_api.find_untypeset_math(VALID_SCENE) == []

    assert budget.flagship_model("claude") == ""
    with budget.heavy_job():
        assert budget.flagship_model("claude") == "opus"
        assert budget.flagship_model("ollama") == ""
        picked = budget._pick_flagship_from_list(
            "antigravity",
            ["gemini-4-neon-low", "gemini-4-neon-medium", "gemini-4-neon-high", "gemini-4-hydrogen-medium", "claude-opus-5-5-medium"],
            "gemini-4-neon-low",
        )
        assert picked == "gemini-4-neon-medium"
        picked_h = budget._pick_flagship_from_list(
            "antigravity",
            ["gemini-4-carbon-medium", "gemini-4-hydrogen-medium", "gemini-4-hydrogen-high"],
            "gemini-4-carbon-medium",
        )
        assert picked_h == "gemini-4-hydrogen-medium"
        picked_cl = budget._pick_flagship_from_list(
            "antigravity",
            ["gemini-4-neon-medium", "claude-sonnet-5-5-medium", "claude-opus-5-5-medium", "claude-opus-5-5-high"],
            "claude-sonnet-5-5-medium",
        )
        assert picked_cl == "claude-opus-5-5-medium"


def test_manim_verify_endpoint(tmp_path: Path):
    import json
    script = VALID_SCENE.replace("Text('Kr excitation cross section', font_size=32)",
                                 "MathTex(r'n \\propto \\dot{F}\\sqrt{m}')")
    eqs = manim_api.extract_equations(script)
    assert eqs and "sqrt" in eqs[0]

    app = FastAPI()
    fixed = script.replace("\\sqrt{m}", "/ \\sqrt{m}")
    reply = json.dumps({
        "verified": False,
        "summary": "Mass factor inverted for mass flow rate.",
        "issues": ["For mass flow rate F_dot = m * N_dot, n scales as F_dot / sqrt(m), not F_dot * sqrt(m)."],
        "fixed_code": fixed,
    })
    manim_api.install(app, root_of=lambda: tmp_path, ask=lambda i, c, p, s: reply)
    client = TestClient(app)
    r = client.post("/api/manim/verify", json={"code": script})
    assert r.status_code == 200
    d = r.json()
    assert d["ok"] is True and d["verified"] is False
    assert d["issues"] and "/ \\sqrt{m}" in d["fixed_code"]


def test_manim_elevate_endpoint(tmp_path: Path):
    app = FastAPI()
    upgraded = VALID_SCENE.replace("Kr excitation cross section", "Kr excitation (elevated)")
    manim_api.install(app, root_of=lambda: tmp_path, ask=lambda i, c, p, s: f"```manim\n{upgraded}\n```")
    client = TestClient(app)
    r = client.post("/api/manim/elevate", json={"code": VALID_SCENE, "vid": ""})
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is True
    assert "elevated" in data["code"]


def test_server_manim_render_wiring(monkeypatch, tmp_path):
    """Verify server.app wires root_of=lambda: store.root without TypeError."""
    # a server of its own, as every other test gets one (tests/rb_app.py). It used whichever research_brain.server
    # an earlier test file had left imported, whose sign-in module was not always the one the test client takes
    # its token from: 401, once, on a Windows runner.
    import rb_app
    srv = rb_app.load_server(monkeypatch, tmp_path)
    client = TestClient(srv.app)
    with patch.object(srv.manim_api, "detect_env", return_value={"ready": False, "has_manim": False, "has_ffmpeg": False, "has_latex": False}):
        r = client.post("/api/manim/render", json={"code": VALID_SCENE, "quality": "low"})
        assert r.status_code == 200
        assert r.json().get("not_installed") is True


# ---------------------------------------------------------------- past the filter, and what holds a script then
@pytest.mark.parametrize("line", [
    "import random\nrandom._os.system('id')", "import statistics\nstatistics.sys.modules", "g = getattr\ng(1, 'real')",
    "from random import _os", "from statistics import sys", "from operator import attrgetter",
    "import operator\noperator.attrgetter('x')", "x = __builtins__", "import numpy as np\nnp.ctypeslib.load_library('c', '/')",
    "from manim.utils.file_ops import sp", "import manim.utils.file_ops as f\nf.sp.run(['id'])", "import numpy.f2py",
    "import manim\nmanim.utils.file_ops.sp.run(['id'])", "from manim import config\nfrom manim._config import utils",
])
def test_the_filter_refuses_the_ways_around_it(line):
    _, errs = manim_api.check_script(f"{line}\n{VALID_SCENE}")
    assert errs and all("Blocked" in e for e in errs)


def test_the_filter_leaves_ordinary_scripts_alone():
    code = """from manim import *
from manim.utils.color import BLUE_A
from manim.utils.rate_functions import ease_in_sine
import numpy.linalg as la
from scipy.integrate import odeint
class S(MovingCameraScene):
    def __init__(self, **kw):
        super().__init__(**kw)
        self._speed = 2
    def construct(self):
        dir = RIGHT
        input = Square()
        self._draw(input, dir)
    def _draw(self, m, d):
        self.play(m.animate.shift(d * self._speed))
if __name__ == "__main__":
    pass
"""
    assert manim_api.check_script(code) == ("S", [])


def test_a_render_runs_in_the_sandbox(tmp_path, monkeypatch):
    """The command render_scene starts goes through renderbox.wrap, with the library and the folders outside it closed,
    and gets none of the variables of the program that started research brain."""
    seen = {}

    def wrap(cmd, work, readable, private):
        seen.update(cmd=cmd, work=work, readable=readable, private=[str(p) for p in private])
        return [manim_api.sys.executable, "-c", "import os; raise SystemExit('stopped ' + os.environ.get('MY_KEY', 'clean'))"]
    monkeypatch.setenv("MY_KEY", "secret")
    monkeypatch.setattr(manim_api.renderbox, "wrap", wrap)
    monkeypatch.setattr(manim_api, "detect_env", lambda: {"ready": True, "manim_cmd": ["/opt/x/bin/manim"], "ffmpeg_exe": "",
                                                          "latex_bin_dir": "/opt/tex/bin/arm", "has_latex": True})
    r = manim_api.render_scene(VALID_SCENE, "low", tmp_path / "vault", private=["/papers"])
    assert not r["ok"] and "stopped clean" in r["error"]
    assert seen["cmd"][0] == "/opt/x/bin/manim" and str(tmp_path / "vault") in seen["private"] and "/papers" in seen["private"]
    assert str(manim_api.paths.user_data_dir()) in seen["private"]
    if manim_api.os.name != "nt":
        assert [Path(p).name for p in seen["readable"]] == ["tex", "x"]


def test_the_tools_never_open_the_home_folder(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "bin").mkdir(parents=True)
    monkeypatch.setattr(manim_api.Path, "home", classmethod(lambda c: home))
    env = {"manim_cmd": [str(home / "bin" / "manim")], "ffmpeg_exe": str(home / "bin" / "ffmpeg"), "latex_bin_dir": str(home / "bin")}
    assert manim_api._tool_dirs(env) == [str((home / "bin").resolve())]


@pytest.mark.parametrize("platform, bwrap, says", [
    ("win32", "", "Windows"), ("linux", "", "bubblewrap"), ("linux", "/usr/bin/bwrap", "does not let it start"), ("darwin", "", "")])
def test_the_status_says_in_words_when_nothing_holds_a_script(monkeypatch, platform, bwrap, says):
    box = manim_api.renderbox
    monkeypatch.setattr(box.sys, "platform", platform)
    monkeypatch.setattr(box.programs, "find", lambda name, *a, **k: bwrap)
    monkeypatch.setattr(box, "_bwrap_works", lambda exe: False)
    monkeypatch.setattr(box.os, "access", lambda *a: True)
    note = box.missing_note()
    assert (says in note and "read your files" in note) if says else note == ""


def test_the_linux_sandbox_gives_a_script_its_own_folder_and_nothing_else(tmp_path, monkeypatch):
    """bubblewrap's command line, read without running it: no network, the disk read-only, an empty folder in place of the
    home folder, the library and the sockets, the tools read-only, and one folder that can be written."""
    box = manim_api.renderbox
    home, vault, tools, work = (tmp_path / d for d in ("home", "vault", "tools", "work"))
    for d in (home, vault, tools, work):
        d.mkdir()
    monkeypatch.setattr(box, "kind", lambda: "bubblewrap")
    monkeypatch.setattr(box, "_bwrap", lambda: "/usr/bin/bwrap")
    monkeypatch.setattr(box.Path, "home", classmethod(lambda c: home))
    line = box.wrap(["manim", "x.py"], work, [tools], [vault])
    args = line[:line.index("--")]
    assert line[len(args) + 1:] == ["manim", "x.py"] and args[0] == "/usr/bin/bwrap" and "--unshare-all" in args
    assert not [a for a in args if a.startswith("--share")]
    mounts = [(a, args[i + 1]) for i, a in enumerate(args) if a in ("--tmpfs", "--bind", "--bind-try", "--dev-bind", "--ro-bind", "--ro-bind-try")]
    home, vault, tools, work = (str(d.resolve()) for d in (home, vault, tools, work))
    assert [m for m in mounts if m[0] != "--tmpfs"] == [("--ro-bind", "/"), ("--ro-bind-try", "/run/current-system"),
                                                        ("--ro-bind-try", tools), ("--bind", work)]
    assert {p for a, p in mounts if a == "--tmpfs"} == {"/tmp", "/run", home, vault}
    # and no option that isn't known here: one that is added could give a script more than it has
    assert {a for a in args[1:] if a.startswith("--")} - {a for a, _ in mounts} == {"--unshare-all", "--die-with-parent", "--new-session",
                                                                                    "--dev", "--proc", "--chdir"}
    order = [p for _, p in mounts]  # what comes later covers what came before: the empty folders first, then the tools and its own
    assert order[0] == "/" and max(order.index(home), order.index(vault), order.index("/tmp")) < min(order.index(tools), order.index(work))


@pytest.mark.skipif(manim_api.renderbox.kind() == "", reason="no sandbox on this computer")
def test_the_sandbox_holds_a_hostile_program(tmp_path, monkeypatch):
    """The real sandbox: the work folder works; the home folder, the library, other folders and the network don't."""
    import socket
    import subprocess
    home, vault, work = tmp_path / "home", tmp_path / "vault", tmp_path / "work"
    for d in (home, vault, work):
        d.mkdir()
        (d / "f.txt").write_text(d.name)
    monkeypatch.setattr(manim_api.renderbox.Path, "home", classmethod(lambda c: home))
    listener = socket.create_server(("127.0.0.1", 0))
    outside = Path(__file__).with_name("written-by-the-sandbox.txt")
    prog = f"""
import socket
def t(f):
    try: f(); print('yes', end=' ')
    except OSError: print('no', end=' ')
t(lambda: open({str(work / 'f.txt')!r}).read())
t(lambda: open({str(work / 'new.txt')!r}, 'w').write('x'))
t(lambda: open({str(home / 'f.txt')!r}).read())
t(lambda: open({str(vault / 'f.txt')!r}).read())
t(lambda: open({str(outside)!r}, 'w').write('x'))
t(lambda: socket.create_connection(('127.0.0.1', {listener.getsockname()[1]}), 3))
try: open({str(tmp_path / 'out.txt')!r}, 'w').write('x')
except OSError: pass
"""
    py = Path(manim_api.sys.executable)
    cmd = manim_api.renderbox.wrap([str(py), "-c", prog], work, [manim_api.sys.prefix, manim_api.sys.base_prefix], [vault])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60, cwd=work, env={"PATH": "/usr/bin:/bin", "HOME": str(work)})
    listener.close()
    escaped = outside.exists()
    outside.unlink(missing_ok=True)  # (left there, it failed every later run too)
    assert r.stdout.split() == ["yes", "yes", "no", "no", "no", "no"], r.stderr
    # (bubblewrap gives the program a /tmp of its own to throw away: writing there may work, and never arrives here)
    assert (work / "new.txt").exists() and not (tmp_path / "out.txt").exists() and not escaped


@pytest.mark.skipif(manim_api.renderbox.kind() != "seatbelt", reason="the sandbox of macOS")
def test_the_mac_sandbox_lets_a_script_ask_no_other_program(tmp_path):
    """Asked from inside the real sandbox (macOS answers what it would allow, nothing is done): no Apple event, no app
    started or link opened, no hardware, no network, and no service but the ones for fonts and names."""
    import subprocess
    ask = """if 1:
        import ctypes, os, sys
        check = ctypes.CDLL(None).sandbox_check  # 0 allowed, 1 refused, -1 no such operation
        check.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
        for line in sys.argv[1:]:
            op, _, service = line.partition(" ")
            print(check(os.getpid(), op.encode(), 2, ctypes.c_char_p(service.encode())) if service else check(os.getpid(), op.encode(), 0))
    """
    refused = ["appleevent-send", "lsopen", "job-creation", "mach-register", "iokit-open-user-client", "system-socket",
               "network-outbound", "network-bind", "mach-lookup com.apple.pasteboard.1", "mach-lookup com.apple.SecurityServer",
               "mach-lookup com.apple.coreservices.launchservicesd", "mach-lookup com.apple.windowserver.active",
               "mach-lookup any.other.service"]
    cmd = manim_api.renderbox.wrap([manim_api.sys.executable, "-c", ask, "mach-lookup com.apple.fonts", *refused], tmp_path,
                                   [manim_api.sys.prefix, manim_api.sys.base_prefix])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60, cwd=tmp_path)
    assert dict(zip(["fonts", *refused], r.stdout.split(), strict=True)) == {"fonts": "0", **dict.fromkeys(refused, "1")}, r.stderr


def test_a_render_that_takes_too_long_is_stopped_with_all_it_started(tmp_path, monkeypatch):
    from test_agent_cli_adapters import _alive
    started = tmp_path / "pid"
    script = ("import subprocess, sys, time\n"
              "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
              f"open({str(started)!r}, 'w').write(f'{{c.pid}}.')\ntime.sleep(60)\n")
    monkeypatch.setattr(manim_api.renderbox, "wrap", lambda *a: [manim_api.sys.executable, "-c", script])
    monkeypatch.setattr(manim_api, "detect_env", lambda: {"ready": True, "manim_cmd": ["manim"], "ffmpeg_exe": "",
                                                          "latex_bin_dir": "", "has_latex": False})
    real = manim_api.subprocess.Popen.communicate

    def communicate(self, *a, timeout=None, **k):  # the limit, once the script and what it started are running
        until = manim_api.time.monotonic() + 30
        while timeout and not (started.exists() and "." in started.read_text()) and manim_api.time.monotonic() < until:
            manim_api.time.sleep(0.05)
        return real(self, *a, timeout=timeout, **k)
    monkeypatch.setattr(manim_api.subprocess.Popen, "communicate", communicate)
    monkeypatch.setitem(manim_api.QUALITY_FLAGS, "low", (*manim_api.QUALITY_FLAGS["low"][:2], 1))
    r = manim_api.render_scene(VALID_SCENE, "low", tmp_path / "vault")
    assert not r["ok"] and "timed out after 1s" in r["error"]
    until = manim_api.time.monotonic() + 10
    child = int(started.read_text().rstrip("."))
    while _alive(child) and manim_api.time.monotonic() < until:
        manim_api.time.sleep(0.05)
    assert not _alive(child)


# ---------------------------------------------------------------- installing Manim and LaTeX
def test_offline_installs_nothing(monkeypatch):
    monkeypatch.setenv("RB_OFFLINE", "1")
    for name in ("run", "Popen"):
        monkeypatch.setattr(manim_api.subprocess, name, lambda *a, **k: pytest.fail("a program was started"))
    monkeypatch.setattr(manim_api.urllib.request, "urlopen", lambda *a, **k: pytest.fail("a request was sent"))
    manim_api._run_install_worker()
    manim_api._run_latex_install_worker()
    assert "Offline is on" in manim_api._install_state["error"] and "Offline is on" in manim_api._latex_state["error"]


def test_manim_is_installed_at_fixed_versions_and_hashes():
    lines = manim_api.MANIM_REQUIREMENTS.read_text(encoding="utf-8").splitlines()
    reqs = [ln for ln in lines if ln and not ln.startswith(("#", " "))]
    assert any(r.startswith("manim==") for r in reqs) and any(r.startswith("imageio-ffmpeg==") for r in reqs)
    assert all("==" in r and r.endswith("\\") for r in reqs)  # a version, and hashes on the lines after it


def test_a_tinytex_that_is_not_the_expected_file_is_not_unpacked(tmp_path, monkeypatch):
    import io

    class Resp(io.BytesIO):
        headers = {}
    monkeypatch.delenv("RB_OFFLINE", raising=False)
    monkeypatch.setattr(manim_api.netgate, "check", lambda what="": None)
    monkeypatch.setattr(manim_api, "managed_tinytex_dir", lambda: tmp_path / "tinytex")
    monkeypatch.setattr(manim_api.urllib.request, "urlopen", lambda req, timeout=0: Resp(b"something else"))
    monkeypatch.setattr(manim_api, "_safe_extract_tar", lambda *a: pytest.fail("unpacked"))
    monkeypatch.setattr(manim_api, "_safe_extract_zip", lambda *a: pytest.fail("unpacked"))
    manim_api._run_latex_install_worker()
    assert "not the file" in manim_api._latex_state["error"] and not (tmp_path / "tinytex").exists()


def test_an_archive_cannot_write_beside_its_folder(tmp_path):
    import tarfile
    import zipfile
    dest = tmp_path / "extracted"
    dest.mkdir()
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as z:
        z.writestr("../extracted-evil/x.txt", "x")
    with tarfile.open(tmp_path / "a.tar", "w") as t:
        t.addfile(tarfile.TarInfo("../extracted-evil/x.txt"))
    for unpack, name in ((manim_api._safe_extract_zip, "a.zip"), (manim_api._safe_extract_tar, "a.tar")):
        with pytest.raises(RuntimeError, match="Unsafe"):
            unpack(tmp_path / name, dest)
    assert not (tmp_path / "extracted-evil").exists()
