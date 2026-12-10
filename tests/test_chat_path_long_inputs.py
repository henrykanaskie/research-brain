"""Huge pastes and long unbroken runs in a question or an answer (a DNA read, a hash, a garbled answer) are handled in
linear time: one quadratic regex held Python's GIL for minutes, so the whole server stopped answering."""
import random
import re
import time

import pytest

from research_brain import compaction, formats, intent, server

pytestmark = pytest.mark.timing  # measures speed: runs alone, after the parallel tests (scripts/run_tests.py)

N = 200_000
INPUTS = {
    "dna": "acgt" * (N // 4), "protein": "MKVLA" * (N // 5), "alnum": "a1" * (N // 2), "dashes": "a-" * (N // 2),
    "spaces": "x" + " " * N + "y", "newlines": "x" + "\n" * N + "y", "backticks": "`" * N, "stars": "*" * N,
    "underscores": "_" * N, "dollars": "$" * N, "links": "[[" * (N // 2), "words": "word " * (N // 5),
    "fences": "```chart\n" * (N // 9), "remember": "<remember>" * (N // 10), "mixed": "Ab1-_. " * (N // 7),
}
FUNCS = {
    "detect": lambda s: intent.detect(s),
    "routed": lambda s: server._routed(s, "CTX", {}, make=""),
    "promote_blocks": lambda s: formats.promote_blocks(s, None),
    "estimate": lambda s: compaction.estimate(s),
    "chat_out": lambda s: server._chat_out(s, {}),
}


@pytest.mark.parametrize("fn", list(FUNCS))
def test_the_chat_path_is_fast_on_long_runs(fn):
    for name, text in INPUTS.items():
        t = time.perf_counter()
        FUNCS[fn](text)
        assert time.perf_counter() - t < 2.0, f"{fn} took {time.perf_counter() - t:.1f}s on {name}"


OLD_FENCE = re.compile(r"```[ \t]*([\w.+-]*)[^\n]*\n(.*?)\n```", re.S)
OLD_GLUED = (r"^([ \t]*)(?:\*\*|__|\*|_)+[ \t]*(```)", r"^([ \t]*```)[ \t]*(?:\*\*|__|\*|_)+[ \t]*$")
NEW_GLUED = (r"^([ \t]*)[*_]+[ \t]*(```)", r"^([ \t]*```)[ \t]*[*_]+[ \t]*$")
OLD_REMEMBER = re.compile(r"\s*<remember>(.*?)</remember>\s*", re.S | re.I)


def _fuzz(alphabet, n=20000, seed=3):
    rnd = random.Random(seed)
    for _ in range(n):
        yield "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 24)))


def test_the_faster_patterns_match_exactly_what_the_old_ones_did():
    for s in _fuzz(["`", "```", "a", "json", " ", "\n", "*", "_", "x"]):
        assert [m.span() for m in formats._FENCE.finditer(s)] == [m.span() for m in OLD_FENCE.finditer(s)], repr(s)
        for old, new in zip(OLD_GLUED, NEW_GLUED):
            assert re.sub(old, r"\1", s, flags=re.M) == re.sub(new, r"\1", s, flags=re.M), repr(s)
    for s in _fuzz(["<remember>", "</remember>", " ", "\n", "a", "b."]):
        assert server._REMEMBER_RE.findall(s) == OLD_REMEMBER.findall(s), repr(s)
        assert server._REMEMBER_RE.sub("|", s) == OLD_REMEMBER.sub("|", s), repr(s)


def test_an_unclosed_remember_tag_is_cut_as_before():
    for s in _fuzz(["<remember>", "</remember>", " ", "\n", "a"], seed=5):
        assert server._REMEMBER_TAIL_RE.sub("", s, count=1) == re.sub(r"\s*<remember>[\s\S]*$", "", s), repr(s)
