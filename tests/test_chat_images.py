"""Images with a chat question (pasted, dropped or attached in the composer, static/chatimg.js): checked by the
server (at most 5, PNG/JPEG/GIF/WebP, at most 5 MB, really that format), answered through the agent's image
path (Claude streams them), refused for agents that can't read images and for web search, and the answer counts
toward AI usage once.

Run:  python -m pytest -q tests/test_chat_images.py
"""
from __future__ import annotations

import base64
import json

import pytest

from rb_app import add_note, load_server

# a 1x1 PNG
PNG = base64.b64encode(bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")).decode()


@pytest.fixture()
def client(tmp_path, monkeypatch):
    srv = load_server(monkeypatch, tmp_path, RB_AGENT="claude", RB_FAKE_STREAM_DELAY="0")
    from fastapi.testclient import TestClient
    c = TestClient(srv.app)
    add_note(c, title="Breathing mode in Hall thrusters", abstract="Ionization oscillations near 20 kHz.")
    return srv, c


def _events(text: str) -> list[tuple[str, dict]]:
    out = []
    for frame in text.split("\n\n"):
        ev, data = "message", []
        for line in frame.splitlines():
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].lstrip())
        if data:
            out.append((ev, json.loads("\n".join(data))))
    return out


def test_chat_stream_with_images_is_answered_from_them(client):
    srv, c = client
    r = c.post("/api/chat/stream", json={"question": "What does this plot show?",
                                         "images": [{"media_type": "image/png", "data": PNG}] * 2})
    assert r.status_code == 200, r.text
    evs = _events(r.text)
    done = [d for e, d in evs if e == "done"]
    assert done and "saw 2 images" in done[0]["answer"]
    assert any(e == "delta" for e, _ in evs)
    # the text went through the privacy check and the send log; the answer counted once toward AI usage
    sent = [e for e in srv.privacy.read_log(50) if e["purpose"] == "chat"]
    assert len(sent) == 1
    replies = srv.privacy.read_replies(50)
    assert len(replies) == 1 and replies[0]["purpose"] == "chat" and replies[0]["chars"] == len(done[0]["answer"])
    # a data: URL is fine too, and so is the plain (non-streaming) endpoint
    r = c.post("/api/chat", json={"question": "And this?", "images": [{"data": "data:image/png;base64," + PNG}]})
    assert r.status_code == 200 and "saw 1 image" in r.json()["answer"]


def test_general_chat_with_images_and_no_web(client):
    _, c = client
    r = c.post("/api/general/stream", json={"question": "Explain this figure", "images": [{"media_type": "image/png", "data": PNG}]})
    assert r.status_code == 200
    assert "saw 1 image" in [d for e, d in _events(r.text) if e == "done"][0]["answer"]
    r = c.post("/api/general/stream", json={"question": "Explain", "web": True, "images": [{"media_type": "image/png", "data": PNG}]})
    assert r.status_code in (400, 403)


@pytest.mark.parametrize("images, why", [
    ([{"media_type": "image/png", "data": PNG}] * 6, "at most 5"),
    ([{"media_type": "image/tiff", "data": PNG}], "PNG, JPEG, GIF or WebP"),
    ([{"media_type": "image/jpeg", "data": PNG}], "isn't the kind of file"),
    ([{"media_type": "image/png", "data": "not base64!!"}], "couldn't be read"),
    ([{"media_type": "image/png", "data": base64.b64encode(b"\x89PNG" + b"0" * (5 * 1024 * 1024)).decode()}], "too large"),
])
def test_bad_images_are_refused(client, images, why):
    _, c = client
    r = c.post("/api/chat/stream", json={"question": "Look", "images": images})
    assert r.status_code == 400 and why in r.json()["detail"]


def test_an_agent_that_cant_read_images_says_so(client, monkeypatch):
    srv, c = client
    b = srv.agents.get("claude")
    monkeypatch.setattr(type(b), "reads_images", False)
    r = c.post("/api/chat/stream", json={"question": "Look", "images": [{"media_type": "image/png", "data": PNG}]})
    assert r.status_code == 400 and "can't read images" in r.json()["detail"]


def test_saved_conversations_keep_only_how_many_images(client):
    _, c = client
    r = c.put("/api/chats/library", json={"messages": [
        {"role": "user", "content": "What is this?", "imagesDropped": 2, "images": ["data:image/jpeg;base64,AAAA"]},
        {"role": "assistant", "content": "A plot."}]})
    assert r.status_code == 200
    msgs = c.get("/api/chats/library").json()["messages"]
    assert msgs[0].get("imagesDropped") == 2 and "images" not in msgs[0]
