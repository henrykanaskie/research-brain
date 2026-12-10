"""Research brain's share of the plan isn't inflated by other use of the same plan (Claude Code, claude.ai)."""
from research_brain import planlimits


def test_the_share_uses_the_cleanest_calibration_not_the_median():
    # samples are lower bounds: other use between readings makes tokens per 1% look smaller
    real = [282535.2, 12595.7, 19935.1, 22993.7, 21140.3, 37860.6, 83850.1, 3019.4, 113448.5, 16454.0,
            16622.8, 113693.0, 19855.0, 26724.3, 8133.3]
    assert planlimits._upper(real) >= 100000  # the median (~21,000) made the share 5x too big
    assert planlimits._upper(real) < max(real)  # one rounded outlier doesn't decide it
    assert planlimits._upper([5000.0]) == 5000.0
