from app import formats


def test_every_tier_tells_the_ai_to_keep_the_users_figure_style():
    for tier in ("rich", "local", "small"):
        p = formats.prompt(tier)
        if p:
            assert "rbStyle" in p and "unchanged" in p
