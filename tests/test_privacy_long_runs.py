"""A long unbroken run in a question (a protein or DNA sequence, a hash) must not stall the privacy check."""
import random
import re
import time

import pytest

from research_brain import privacy

pytestmark = pytest.mark.timing  # measures speed: runs alone, after the parallel tests (scripts/run_tests.py)

OLD = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+){2,}")


def test_a_pasted_sequence_is_checked_quickly():
    for text in ("acgt" * 50000, "a1" * 100000 + "-x", "MKV" * 20000):
        t = time.perf_counter()
        privacy._BARE_ID_RE.findall(text.lower())
        assert time.perf_counter() - t < 0.5


def test_the_same_ids_are_found_as_before():
    rnd = random.Random(7)
    for _ in range(20000):
        s = "".join(rnd.choice("ab1- _A.") for _ in range(rnd.randint(0, 30)))
        assert privacy._BARE_ID_RE.findall(s) == OLD.findall(s), s
