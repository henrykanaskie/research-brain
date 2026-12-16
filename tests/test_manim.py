"""Tests for local Manim video generation (manim_api.py, formats.py, intent.py)."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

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
