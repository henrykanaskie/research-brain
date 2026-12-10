"""A chart drawn from your own pasted table keeps the table inside its block (static/figures.js tableChart:
"table": {"text", "name", "header", "map"}). When the AI was asked for the mapping it saw only the column names and
three sample rows; the same holds for the conversation sent with later questions: an earlier answer's chart goes
to the AI with the table's first line and three rows, and the stored chat keeps the whole table."""
from __future__ import annotations

import copy
import json

from rb_app import load_server, purge_app

ROWS = [f"{i},{i * 1.5:.1f},{9000 + i}" for i in range(200)]
TABLE = "time_s,current_A,secret_reading\n" + "\n".join(ROWS)
MARK = "9150"            # row 150's third column: far past the first three rows
FIRST = ["0,0.0,9000", "1,1.5,9001", "2,3.0,9002"]


def block(table=TABLE, header=True):
    """The block as static/figures.js tableBlock writes it: a key to a line, the table on one line."""
    spec = {"type": "line", "title": "Current over time", "x": "time_s", "y": "current_A",
            "data": [{"time_s": 0, "current_A": 0.0}, {"time_s": 1, "current_A": 1.5}],
            "table": {"text": table, "name": "run 7.csv", "header": header, "map": {"kind": "line", "x": 0, "y": [1]}}}
    lines = [f' {json.dumps(k)}: {json.dumps(v, separators=(",", ":"))}' for k, v in spec.items()]  # as JSON.stringify
    return "```chart\n{\n" + ",\n".join(lines) + "\n}\n```"


def history():
    return [{"role": "user", "content": "Plot the current."},
            {"role": "assistant", "content": "Here is the run.\n\n" + block() + "\n\nThe current rises steadily."},
            {"role": "user", "content": "And without a header?"},
            {"role": "assistant", "content": block("\n".join(ROWS), header=False) + "\nDone."},
            {"role": "user", "content": "A table I typed, not in a chart:\n" + "\n".join(f"typed,{i}" for i in range(8))},
            {"role": "assistant", "content": "Noted."}]


def check(sent: str):
    assert MARK not in sent and ROWS[150] not in sent and ROWS[3] not in sent, "rows past the third went to the AI"
    assert "time_s,current_A,secret_reading" in sent and all(r in sent for r in FIRST)
    assert "197 more rows" in sent  # the AI is told the table is longer than what it sees
    assert '"title": "Current over time"' in sent and '"data": [{"time_s":0' in sent and "run 7.csv" in sent
    assert "The current rises steadily." in sent


def test_the_conversation_sent_to_the_ai_holds_three_rows_of_a_pasted_table():
    purge_app()
    from research_brain import budget, compaction
    h = history()
    before = copy.deepcopy(h)
    out = budget.trim_history(h)
    sent = "\n".join(m["content"] for m in out)
    check(sent)
    assert h == before, "the conversation itself must not be changed, only what is sent"
    # the chart is still a chart the app can read, and its table still parses as JSON
    body = out[1]["content"].split("```chart\n", 1)[1].split("\n```", 1)[0]
    spec = json.loads(body)
    assert spec["table"]["text"].splitlines()[:4] == ["time_s,current_A,secret_reading", *FIRST]
    assert spec["table"]["header"] is True and spec["table"]["map"]["y"] == [1]
    # no header line: three rows
    spec2 = json.loads(out[3]["content"].split("```chart\n", 1)[1].split("\n```", 1)[0])
    assert spec2["table"]["text"].splitlines()[:3] == FIRST and ROWS[3] not in out[3]["content"]
    # what you typed yourself in a message is yours to send: untouched
    assert out[4]["content"] == before[4]["content"]
    # a compaction's draft and the messages kept word for word go to the AI too
    check(compaction.draft_context(h, None, 4))
    comp = compaction.make(h, 4, "We plotted a run.", [1], None)
    assert ROWS[150] in comp["pinned"][0]["content"], "what is stored keeps the whole table"
    check(compaction.summary_block(comp))
    assert compaction.locate(h, comp) == 4  # and the stored compaction still matches the conversation
    # short tables, other blocks and broken blocks are left as they are
    small = block("a,b\n1,2\n3,4")
    assert budget.tables_brief(small) == small
    for text in ("```python\nx = {\"table\": {\"text\": \"a\\nb\\nc\\nd\\ne\\nf\"}}\n```", "no blocks here",
                 "```chart\n{\"table\": {\"text\": 5}}\n```", ""):
        assert budget.tables_brief(text) == text
    cut = h[1]["content"][:len(h[1]["content"]) - 40]  # an answer that was cut off inside the block
    assert ROWS[150] not in budget.tables_brief(cut)


def test_a_later_question_carries_the_short_table(tmp_path, monkeypatch):
    server = load_server(monkeypatch, tmp_path, RB_DATA_DIR=tmp_path / "data", RB_MEMORY_WATCH="0", RB_WATCH="0")
    try:
        check(server._history_text(history()))
    finally:
        purge_app()
