"""Stand-ins for an AI program, for the tests that run the app in this process, and the questions put to them."""
from __future__ import annotations

import contextlib

from research_brain.agents.base import Backend, Detection
from rb_shared import sse_events


class FakeAI(Backend):
    """Keeps every prompt it was sent and answers from `script`, in order; after that with `otherwise`."""
    otherwise = "An answer."

    def __init__(self, id="pfake", kind="cli", script=(), available=True):
        self.id, self.name, self.kind, self.home, self.cost_note = id, f"Fake {id}", kind, "https://example.invalid", ""
        self.script = list(script)
        self.available = available
        self.prompts: list[str] = []

    def detect(self):
        return Detection(self.available, version="1", path="/fake", signed_in=True)

    def ask_stream(self, prompt, *, system="", timeout=180):
        self.prompts.append(prompt)
        yield self.script.pop(0) if self.script else self.otherwise


def use(ai):
    """This AI is the chosen one from now on."""
    from research_brain import agents  # (the app is imported anew for each test)
    agents.register(ai)
    agents.set_active(ai.id)
    return ai


@contextlib.contextmanager
def using(ai):
    """This AI is the chosen one until the end of the block."""
    try:
        yield use(ai)
    finally:
        from research_brain import agents
        agents.unregister(ai.id)


def ask(c, question, url="/api/chat/stream", **more):
    """What the stream of an answer ended with."""
    r = c.post(url, json={"question": question, "history": [], **more})
    assert r.status_code == 200, r.text
    ev = sse_events(r.text)
    assert ev[-1][0] == "done", ev[-1]
    return ev[-1][1]
