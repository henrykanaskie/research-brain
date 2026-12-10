from research_brain import formats


def test_every_tier_tells_the_ai_to_keep_the_users_figure_style():
    for tier in ("rich", "local", "small"):
        p = formats.prompt(tier)
        if p:
            assert "rbStyle" in p and "unchanged" in p


def test_an_rbstyle_the_ai_invented_is_taken_out_and_the_users_edits_are_kept():
    import json
    # what the AI wrote in a real chat: a look pinned to the figure, so no other look ever showed on it
    ai = ('Here.\n\n```chart\n{"kind": "hbar", "data": [{"s": "A", "u": 27}], "x": {"field": "s"}, "y": {"field": "u"},\n'
          ' "rbStyle": {"look":"presentation"}}\n```\n\n```mermaid\nflowchart LR\n  A --> B\n%% rbStyle {"look": "paper"}\n```')
    out = formats.promote_blocks(ai)
    assert "rbStyle" not in out
    assert json.loads(out.split("```chart\n")[1].split("\n```")[0])["y"] == {"field": "u"}
    # a style with the user's own edits stays, word for word
    mine = '```chart\n{"kind": "bar", "data": [{"a": 1}], "rbStyle": {"look": "paper", "labelPt": 7}}\n```'
    assert formats.promote_blocks(mine) == mine
    first = '```diagram\n{"rbStyle": {"look": "minimal"}, "nodes": [{"id": "a"}], "edges": []}\n```'
    assert json.loads(formats.promote_blocks(first).split("\n", 1)[1].rsplit("\n```", 1)[0]) == {"nodes": [{"id": "a"}], "edges": []}


def test_the_chart_brief_has_the_figure_editors_checklist_and_leaves_styling_to_the_look():
    p = formats.prompt("rich")
    for must in ("unit", "never pie or 3D", "never invent data", "approx., read from Fig.", "NEVER set colours, fonts, sizes",
                 "Never write an rbStyle of your own"):
        assert must in p, must
    assert "never set colours, fonts or sizes" in formats.prompt("lite")
