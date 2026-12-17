"""Research brain's part of the plan, in a window the agent reports for the whole plan (app/planlimits.py): what it
shows is the most it can be, never an estimate that other use of the same plan (Claude Code, claude.ai, another
computer) pushes up. The owner, 2026-12-17: "it says that most of my usage has been from the app and that none of
it is from outside the app", in a week where Claude Code beside the app used about four times what the app did."""
import random
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_planlimits import rate_event, result_event  # noqa: E402

PER_PCT = 500_000   # tokens that are 1% of the 5-hour session, in truth


@pytest.fixture()
def pl(tmp_path, monkeypatch):
    monkeypatch.setenv("RB_DATA_DIR", str(tmp_path / "data"))
    from research_brain import planlimits
    planlimits.reset_for_tests()
    yield planlimits
    planlimits.reset_for_tests()


def _session(pl, other_per_request, requests=60, seed=1):
    """A session: research brain's requests, with other use of the plan between them. Readings come as Claude Code
    gives them, in whole percents. Returns the window, and research brain's and everyone's use in truth (0..1)."""
    rnd = random.Random(seed)
    mine = total = 0.0
    for i in range(requests):
        total += other_per_request(rnd)
        pl.observe(rate_event(round(total / PER_PCT) / 100, sid=f"q{i}"), "claude")
        toks = rnd.choice((4_000, 20_000, 60_000, 130_000))
        pl.observe(result_event(toks, sid=f"q{i}"), "claude")
        mine += toks
        total += toks
    pl.observe(rate_event(round(total / PER_PCT) / 100, sid="last"), "claude")
    return {x["window"]: x for x in pl.status("claude")["windows"]}["five_hour"], mine / PER_PCT / 100, total / PER_PCT / 100


@pytest.mark.parametrize("seed", range(6))
def test_with_other_use_all_around_it_the_part_shown_is_a_ceiling_and_never_all_of_it(pl, seed):
    # other use (Claude Code beside the app) is four times research brain's, between every two of its requests
    w, mine, total = _session(pl, lambda r: r.choice((50_000, 200_000, 400_000)), seed=seed)
    assert total < 0.5 and total > 3 * mine
    assert "share" not in w                                   # never "about X%": it can't know
    if "share_max" in w:
        assert w["share_max"] >= mine - 1e-6                  # a ceiling: the truth is that or less
        assert w["share_max"] < w["used"]                     # and it says something: other use is at least the rest
    else:
        assert w["share_unknown"] is True                     # or it says it can't tell: never "other use 0%"
    assert w["rb_tokens"] == round(mine * 100 * PER_PCT)      # what it does know: its own tokens


@pytest.mark.parametrize("seed", range(6))
def test_alone_on_the_plan_the_ceiling_is_close_to_the_truth(pl, seed):
    w, mine, total = _session(pl, lambda r: 0, requests=200, seed=seed)
    assert mine == pytest.approx(total) and total < 0.5
    # nothing else used the plan: the ceiling is the truth or a little over, which is all of the window
    assert w.get("share_unknown") or mine - 1e-6 <= w["share_max"] <= mine * 1.15


def test_a_sample_is_never_above_the_truth_for_a_rise_read_in_whole_percents(pl):
    # 95,000 tokens took the session from 10.5% (read as 10%... 11%) to 12.4% (read as 12%): 1.9% in truth
    assert pl._sample(95_000, 0.01) == 47_500.0       # not 95,000 per 1%, twice the truth
    assert pl._sample(95_000, 0.01) <= 95_000 / 1.9
    assert pl._upper([5000.0, 47_500.0, 300.0]) == 47_500.0   # each is a floor: the highest is the closest


def test_samples_taken_the_old_way_are_dropped_and_the_best_new_one_is_kept(pl, tmp_path):
    import json
    now = time.time()
    p = tmp_path / "data" / "plan_usage.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"snapshots": {"claude": {"seven_day": {"used": 0.09, "resets_at": now + 5 * 86400, "status": "allowed",
                                                                    "as_of": now, "source": "reported by Claude Code"}}},
                             "acks": {}, "calib": {"claude": {"seven_day": [36894.0, 493598.8, 1141977.3]}}, "pending": {}, "spend": [],
                             "tokens": {"claude": [[round(now - 3600), 4_771_498]]}}), encoding="utf-8")
    pl.reset_for_tests()
    w = {x["window"]: x for x in pl.status("claude")["windows"]}["seven_day"]
    # the owner's week: 4.8M tokens of research brain's in a week read as 9% used. It said "about 9%, other use 0%"
    assert "share" not in w and "share_max" not in w and w["rb_tokens"] == 4_771_498
    assert pl._load()["calib"] == {}
    # the best sample stays however many weaker ones follow it
    r5 = time.time() + 3 * 3600
    pl.observe(rate_event(0.10, sid="a", r5=r5), "claude")
    pl.observe(result_event(400_000, sid="a"), "claude")
    pl.observe(rate_event(0.12, sid="b", r5=r5), "claude")          # 400,000 in 2%: at least 133,333 per 1%
    for i in range(60):                                             # then other use swamps every reading
        pl.observe(result_event(1_000, sid=f"c{i}"), "claude")
        pl.observe(rate_event(min(0.99, 0.13 + i / 100), sid=f"c{i}", r5=r5), "claude")
    cal = pl._load()["calib"]["claude"]["five_hour"]
    assert len(cal) <= 40 and max(cal) == pytest.approx(133_333.3, abs=0.1)
