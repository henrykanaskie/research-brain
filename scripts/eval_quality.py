#!/usr/bin/env python3
"""Blind answer-quality evaluation: research brain against plain Claude (README, "Answer quality evaluation").

Three arms answer the same questions, taken from your own chats:

  A  plain Claude: the same CLI and model with Claude Code's default behaviour (your settings, its own system
     prompt, no tools). For a library question it gets the paper's text pasted in, the way you would paste a PDF
     on claude.ai, so the comparison is fair.
  B  research brain as it is (a server started from a copy of the code you name, usually a `git archive` of HEAD).
  C  research brain after a change (a server started from this checkout).

A separate Claude call (the judge) sees the question, the conversation before it, any pasted paper text and two
anonymised answers, and rates them; every pair is judged in both orders to cancel position bias. `report` prints
win, tie and loss rates per category and the tokens and time each arm used.

Nothing here touches your real library. `prepare` copies it (read only) into the output folder, and the servers
run on that copy (RB_DATA_DIR, RB_VAULT and RB_DOCUMENTS_DIR point at it) on a port other than 8765. Private items
stay out of every arm: questions whose text copies a private note are skipped, and pasted paper text is only ever
a paper the AI may see (app/privacy.py). Keep the output folder out of the repository: it holds your questions and
answers.

Every CLI call goes through a small wrapper that records its usage and the plan's 5-hour utilisation
(rate_limit_event); a run stops before a call once the plan passes --stop-at (default 0.95) or the evaluation has
used more than --budget of the window (default 0.15).

  python scripts/eval_quality.py prepare --out DIR
  python scripts/eval_quality.py check   --out DIR --questions questions.json
  python scripts/eval_quality.py answer  --out DIR --arm A
  python scripts/eval_quality.py answer  --out DIR --arm B --code BASELINE_DIR --port 8791
  python scripts/eval_quality.py answer  --out DIR --arm C --code . --port 8792
  python scripts/eval_quality.py judge   --out DIR --pair B:A --pair C:A --pair C:B
  python scripts/eval_quality.py report  --out DIR

questions.json is a list of
  {"id": "g1", "category": "general|paper|make|followup", "chat": "<chat file name in state/chats>",
   "index": <message index of the question>, "history_from": <first message index of the history sent, or omit>,
   "scope": "general" | "topics:<slug>" | "paper:<id>", "question": "<override the text, optional>",
   "make": "<Make picker kind, optional>", "paste": ["<paper id whose text arm A gets>", ...]}
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PASTE_CHARS = 80000        # pasted paper text per question for arm A (a long PDF is cut, as a chat box would)
JUDGE_PAPER_CHARS = 40000  # of that, what the judge sees
CATEGORIES = ("general", "paper", "make", "followup")
_log_lock = threading.Lock()


# ---------------------------------------------------------------- paths
def _real_data_dir() -> Path:
    sys.path.insert(0, str(ROOT / "src"))
    from research_brain import paths  # noqa: E402
    return paths.user_data_dir()


def _data(out: Path) -> dict:
    d = out / "data"
    return {"vault": d / "vault", "docs": d / "docs", "datadir": d / "datadir"}


def _guard_out(out: Path, *sources: Path) -> None:
    o = out.resolve()
    for s in sources:
        s = s.resolve()
        if o == s or s in o.parents or o in s.parents:
            sys.exit(f"--out {out} overlaps {s}: pick a scratch folder outside your library")
    if ROOT.resolve() in o.parents or o == ROOT.resolve():
        sys.exit("--out is inside the repository: keep your questions and answers out of git")


# ---------------------------------------------------------------- prepare: a copy of the library
def cmd_prepare(a) -> None:
    out = Path(a.out)
    vault = Path(a.vault) if a.vault else _real_data_dir() / "profiles" / "default"
    lib = {}
    try:
        lib = json.loads((vault / "state" / "library.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    docs = Path(a.docs) if a.docs else (Path(lib["documents"]) if lib.get("documents") else None)
    _guard_out(out, *(p for p in (vault, docs) if p))
    d = _data(out)
    if d["vault"].exists():
        sys.exit(f"{d['vault']} exists already: remove it to copy the library again")
    d["datadir"].mkdir(parents=True, exist_ok=True)
    shutil.copytree(vault, d["vault"], symlinks=True)
    if docs and docs.is_dir():
        shutil.copytree(docs, d["docs"], symlinks=True)
    else:
        d["docs"].mkdir(parents=True)
    # the chats become question material; the copy starts with none, so no stored summary or compaction of a real
    # conversation leaks into an answer (the General chat always reads the "general" thread's summary)
    src = out / "chats"
    src.mkdir(exist_ok=True)
    for f in (d["vault"] / "state" / "chats").glob("*.json"):
        shutil.move(str(f), src / f.name)
    (d["vault"] / "state" / "library.json").write_text(json.dumps({"documents": str(d["docs"])}), encoding="utf-8")
    mark = d["docs"] / ".research-brain.json"
    if mark.exists():
        m = json.loads(mark.read_text(encoding="utf-8"))
        m["library"] = str(d["vault"])
        mark.write_text(json.dumps(m), encoding="utf-8")
    print(f"copied {vault} and {docs} to {out / 'data'}; chats in {src}")


# ---------------------------------------------------------------- questions
def _load_questions(out: Path, path: str | None = None) -> list[dict]:
    p = Path(path) if path else out / "questions.checked.json"
    return json.loads(p.read_text(encoding="utf-8"))


def _materialise(out: Path, spec: dict) -> dict:
    chat = json.loads((out / "chats" / spec["chat"]).read_text(encoding="utf-8"))
    msgs = chat["messages"]
    i = int(spec["index"])
    q = spec.get("question") or msgs[i]["content"]
    start = spec.get("history_from")
    hist = [] if start is None else [{"role": m["role"], "content": m.get("content", "")} for m in msgs[int(start):i]]
    return {**spec, "question": q, "history": hist}


def _privacy(out: Path):
    """app/privacy.py on the copy, in this process (it reads only)."""
    d = _data(out)
    os.environ.update(RB_DATA_DIR=str(d["datadir"]), RB_VAULT=str(d["vault"]), RB_DOCUMENTS_DIR=str(d["docs"]))
    sys.path.insert(0, str(ROOT / "src"))
    from research_brain import privacy  # noqa: E402
    from research_brain.store import Store  # noqa: E402
    store = Store(d["vault"])
    privacy.configure(store)
    privacy.refresh()
    return privacy, store


def cmd_check(a) -> None:
    out = Path(a.out)
    privacy, store = _privacy(out)
    kept, skipped = [], []
    for spec in json.loads(Path(a.questions).read_text(encoding="utf-8")):
        q = _materialise(out, spec)
        why = ""
        text = q["question"] + "\n" + "\n".join(h["content"] for h in q["history"])
        if privacy.copies_private(text):
            why = "copies a private note"
        scope = q.get("scope", "general")
        for nid in list(q.get("paste") or []) + ([scope.split(":", 1)[1]] if scope.startswith("paper:") else []):
            try:
                n = store.get(nid)
            except Exception:
                why = why or f"{nid} is not in the library"
                continue
            if privacy.is_private(n):
                why = why or f"{nid} is private"
        (skipped if why else kept).append({**spec, **({"skip": why} if why else {})})
    (out / "questions.checked.json").write_text(json.dumps(kept, indent=1), encoding="utf-8")
    for s in skipped:
        print(f"skipped {s['id']}: {s['skip']}")
    print(f"{len(kept)} questions kept, {len(skipped)} skipped")


# ---------------------------------------------------------------- the CLI wrapper (usage + plan guard)
def _wrapper(out: Path) -> Path:
    w = out / "claude-wrapper"
    real = os.environ.get("EVAL_REAL_CLAUDE") or shutil.which("claude")
    if not real:
        sys.exit("claude CLI not found")
    w.write_text(f"#!/bin/sh\nEVAL_OUT='{out}' EVAL_REAL_CLAUDE='{real}' exec '{sys.executable}' '{Path(__file__).resolve()}' "
                 f"_wrap \"$@\"\n", encoding="utf-8")
    w.chmod(0o755)
    return w


def _tag_for(out: Path, stdin: str) -> str:
    try:
        tags = json.loads((out / "tags.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "untagged"
    at = stdin.rfind("QUESTION:")  # the question itself, not an earlier one quoted in the conversation
    where = stdin[at:] if at >= 0 else stdin
    best = ""
    for tag, q in tags.items():
        if q and q in where and len(q) > len(tags.get(best, "")):
            best = tag
    return best or "untagged"


def cmd_wrap(argv: list[str]) -> int:
    """Stands in for `claude`: runs the real one, passes everything through, records usage and the prompt."""
    out = Path(os.environ["EVAL_OUT"])
    real = os.environ["EVAL_REAL_CLAUDE"]
    interactive = "--input-format" in argv
    stdin = "" if interactive else sys.stdin.read()
    arm = os.environ.get("EVAL_ARM", "?")
    tag = os.environ.get("EVAL_TAG") or (_tag_for(out, stdin) if stdin else "untagged")
    t0 = time.time()
    p = subprocess.Popen([real, *argv], stdin=None if interactive else subprocess.PIPE, stdout=subprocess.PIPE,
                         text=True, encoding="utf-8", errors="replace")
    if not interactive:
        def feed():
            try:
                p.stdin.write(stdin)
                p.stdin.close()
            except OSError:
                pass
        threading.Thread(target=feed, daemon=True).start()
    rec = {"arm": arm, "tag": tag, "start": t0, "argv": [x if len(x) < 400 else x[:400] + "…" for x in argv],
           "stdin_chars": len(stdin), "argv_chars": sum(len(x) for x in argv)}
    for line in p.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "rate_limit_event":
            w = ((ev.get("rate_limit_info") or {}).get("unifiedWindows") or {}).get("five_hour") or {}
            if "utilization" in w:
                rec["five_hour"] = w["utilization"]
                rec["resets_at"] = w.get("resetsAt")
        elif ev.get("type") == "result":
            rec["usage"] = ev.get("usage") or {}
            rec["cost_usd"] = ev.get("total_cost_usd")
            rec["model"] = list((ev.get("modelUsage") or {}).keys())
        elif ev.get("type") == "system" and ev.get("subtype") == "init":
            rec["init_model"] = ev.get("model")
    code = p.wait()
    rec.update(code=code, seconds=round(time.time() - t0, 1))
    pdir = out / "prompts" / arm
    pdir.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha1(f"{t0}{tag}".encode()).hexdigest()[:8]
    (pdir / f"{tag}-{h}.txt").write_text("ARGV:\n" + "\n".join(argv) + "\n\nSTDIN:\n" + stdin, encoding="utf-8")
    with _log_lock, (out / "calls.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    return code


def _calls(out: Path) -> list[dict]:
    p = out / "calls.jsonl"
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def _plan_now(out: Path) -> tuple[float | None, float | None]:
    rows = [r for r in _calls(out) if "five_hour" in r]
    if not rows:
        return None, None
    last = max(rows, key=lambda r: r["start"])
    return last["five_hour"], last.get("resets_at")


class PlanStop(Exception):
    pass


def _plan_guard(out: Path, a) -> None:
    used, resets = _plan_now(out)
    if used is None:
        return
    state_p = out / "plan.json"
    try:  # several runs (arms, the judge) share it: a half-written file reads as a fresh start, never a crash
        st = json.loads(state_p.read_text())
    except (OSError, ValueError):
        st = {}
    if st.get("resets_at") != resets:  # a new window: the evaluation's share starts again from here
        st = {"resets_at": resets, "start": used, "spent_before": st.get("spent", 0.0) + st.get("spent_before", 0.0)}
    st["spent"] = max(st.get("spent", 0.0), used - st["start"])
    tmp = state_p.with_name(f"plan.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(st))
    os.replace(tmp, state_p)
    if used >= a.stop_at:
        raise PlanStop(f"the 5-hour window is at {used:.0%} (stop at {a.stop_at:.0%})")
    if st["spent"] + st["spent_before"] >= a.budget:
        raise PlanStop(f"the evaluation used {st['spent'] + st['spent_before']:.0%} of a 5-hour window (budget {a.budget:.0%})")


def _probe(out: Path, wrapper: Path) -> None:
    env = {**os.environ, "EVAL_ARM": "probe", "EVAL_TAG": "probe"}
    subprocess.run([str(wrapper), "-p", "Reply with OK.", "--output-format", "stream-json", "--verbose", "--tools", "",
                    "--setting-sources", "", "--no-session-persistence", "--strict-mcp-config", "--effort", "low"], env=env,
                   cwd=str(_empty(out)), input="", capture_output=True, text=True, timeout=120)


def _empty(out: Path) -> Path:
    e = out / "empty"
    e.mkdir(exist_ok=True)
    return e


# ---------------------------------------------------------------- answers
def _stream_text(stdout: str) -> str:
    result, parts = None, []
    for line in stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "result":
            result = ev.get("result")
        elif ev.get("type") == "assistant":
            for c in (ev.get("message") or {}).get("content") or []:
                if c.get("type") == "text":
                    parts.append(c.get("text", ""))
    return (result if isinstance(result, str) and result.strip() else "\n".join(parts)).strip()


def _paste(out: Path, ids: list[str]) -> str:
    """The paper text arm A gets, as someone would paste it: title, then the PDF's text (cut at PASTE_CHARS)."""
    d = _data(out)
    rows, room = [], PASTE_CHARS
    for nid in ids:
        p = d["vault"] / "text" / f"{nid}.txt"
        if not p.exists():
            continue
        t = p.read_text(encoding="utf-8", errors="replace")
        t = re.sub(r"\[\[page (\d+)\]\]", r"[page \1]", t)
        cut = t[: max(0, room // max(1, len(ids) - len(rows)))]
        room -= len(cut)
        title = _title(out, nid)
        rows.append(f"=== {title} ===\n{cut}" + ("\n[... text cut here ...]" if len(cut) < len(t) else ""))
    return "\n\n".join(rows)


def _title(out: Path, nid: str) -> str:
    for f in (_data(out)["docs"] / "Papers").glob("*.md"):
        try:
            head = f.read_text(encoding="utf-8", errors="replace")[:4000]
        except OSError:
            continue
        if re.search(rf"(?m)^id:\s*['\"]?{re.escape(nid)}['\"]?\s*$", head):
            m = re.search(r"(?m)^title:\s*['\"]?(.+?)['\"]?\s*$", head)
            if m:
                return m.group(1)
    return nid


def _transcript(hist: list[dict]) -> str:
    return "\n\n".join(f"{'Me' if h['role'] == 'user' else 'You'}: {h['content']}" for h in hist)


def _plain_prompt(out: Path, q: dict) -> str:
    parts = []
    if q.get("paste"):
        parts.append("Here is the text of the paper" + ("s" if len(q["paste"]) > 1 else "") + " I'm working with:\n\n"
                     + _paste(out, q["paste"]))
    if q["history"]:
        parts.append("Our conversation so far:\n\n" + _transcript(q["history"]))
    parts.append(q["question"])
    return "\n\n---\n\n".join(parts)


def _answer_plain(out: Path, wrapper: Path, q: dict) -> dict:
    env = {**os.environ, "EVAL_ARM": "A", "EVAL_TAG": q["id"]}
    t0 = time.time()
    r = subprocess.run([str(wrapper), "-p", "--output-format", "stream-json", "--verbose", "--tools", "",
                        "--no-session-persistence", "--strict-mcp-config"], input=_plain_prompt(out, q), env=env, cwd=str(_empty(out)),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1200)
    text = _stream_text(r.stdout)
    if not text:
        raise RuntimeError(f"arm A gave no answer for {q['id']}: {r.stderr[-400:]}")
    return {"answer": text, "seconds": round(time.time() - t0, 1)}


def _token(headers: dict) -> dict:
    """The server's local access token (app/localauth.py), from the data folder the run uses."""
    try:
        t = (Path(os.environ["RB_DATA_DIR"]) / "local-token").read_text(encoding="utf-8").strip()
    except (OSError, KeyError):
        t = ""
    return {**headers, "X-RB-Token": t} if t else headers


def _sse(port: int, path: str, body: dict) -> dict:
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode(),
                                 headers=_token({"Content-Type": "application/json", "Accept": "text/event-stream"}))
    done, err = None, None
    with urllib.request.urlopen(req, timeout=1500) as resp:
        ev, data = "message", []
        for raw in resp:
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if not line:
                if data:
                    try:
                        d = json.loads("\n".join(data))
                    except ValueError:
                        d = None
                    if ev == "done":
                        done = d
                    elif ev == "error":
                        err = d
                ev, data = "message", []
            elif line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].lstrip())
    if err:
        raise RuntimeError(f"server error: {err}")
    if done is None:
        raise RuntimeError("the stream ended without an answer")
    return done


def _request(q: dict, question: str, history: list[dict], reads=None) -> tuple[str, dict]:
    scope = q.get("scope", "general")
    body = {"question": question, "history": history, **({"make": q["make"]} if q.get("make") else {}),
            **({"reads": reads} if reads else {})}
    if scope == "general":
        return "/api/general/stream", body
    kind, val = scope.split(":", 1)
    if kind == "topics":
        return "/api/chat/stream", {**body, "topics": [val]}
    return "/api/chat/stream", {**body, "paper": val}


def _answer_server(port: int, q: dict, round_style: str = "replace") -> dict:
    """Asks the way the page does, including the one read round when the AI asks for library text (round_style:
    "replace", the page today; "append", servers from before the round was folded into the answer)."""
    t0 = time.time()
    path, body = _request(q, q["question"], q["history"])
    done = _sse(port, path, body)
    answer = done.get("answer") or ""
    rounds = 1
    if done.get("read"):
        reads = done["read"]
        what = "; ".join((r.get("title") or "the paper")[:60] + (f", p. {r['page']}" if r.get("page") else
                                                                 f", {r['part']}" if r.get("part") else "")
                         for r in reads)
        if round_style == "append":  # older servers: the round was a message of the user's, after the first answer
            hist = q["history"] + [{"role": "user", "content": q["question"]}, {"role": "assistant", "content": answer}]
            path, body = _request(q, f"Here is what you asked to read: {what}.", hist, reads=reads)
            second = _sse(port, path, body).get("answer") or ""
            answer = answer + "\n\n[The app then sent the pages the assistant asked to read, and it continued:]\n\n" + second
        else:  # the page today: the same question again with the text, and its answer replaces the first
            path, body = _request(q, q["question"], q["history"], reads=reads)
            answer = _sse(port, path, body).get("answer") or answer
        rounds = 2
    return {"answer": answer, "seconds": round(time.time() - t0, 1), "rounds": rounds,
            "intent": done.get("intent"), "sources": len(done.get("sources") or [])}


def _server_env(out: Path, wrapper: Path, arm: str, port: int) -> dict:
    d = _data(out)
    env = {**os.environ, "RB_DATA_DIR": str(d["datadir"]), "RB_VAULT": str(d["vault"]),
           "RB_DOCUMENTS_DIR": str(d["docs"]), "RB_PORT": str(port), "RB_CLAUDE_BIN": str(wrapper),
           "EVAL_ARM": arm, "RB_NO_OPEN": "1", "RB_IDLE_EXIT": "0",
           # nothing in the background calls the AI or the network during an evaluation
           "RB_ACQUIRE": "0", "RB_METADATA": "0", "RB_DETAILS_AUTO": "0", "RB_REGION_AI": "0", "RB_RECS_AUTO": "0",
           "RB_UPDATE_CHECK": "0", "RB_CITES_ON_IMPORT": "0", "RB_MEMORY_WATCH": "0", "RB_QUESTIONS_MATCH": "0",
           "RB_LIVE_CHAT": "0", "RB_WATCH": "0", "RB_CARDS_MAX_CALLS": "0", "RB_AGENT": "claude"}
    env.pop("RB_FAKE_CLAUDE", None)
    return env


def _start_server(out: Path, code: Path, wrapper: Path, arm: str, port: int):
    if port == 8765:
        sys.exit("use a port other than 8765 (the app you use every day)")
    log = (out / f"server-{arm}.log").open("w", encoding="utf-8")
    py = os.environ.get("EVAL_PYTHON") or sys.executable
    proc = subprocess.Popen([py, "-m", "research_brain.cli", "serve", "--host", "127.0.0.1", "--port", str(port), "--no-open"],
                            cwd=str(code), env=_server_env(out, wrapper, arm, port), stdout=log, stderr=subprocess.STDOUT,
                            start_new_session=True)
    for _ in range(240):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=2)
            return proc
        except Exception:
            if proc.poll() is not None:
                sys.exit(f"the {arm} server stopped; see {out / f'server-{arm}.log'}")
            time.sleep(0.5)
    proc.kill()
    sys.exit("the server did not start")


def _stop_server(proc) -> None:
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=20)
    except Exception:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except Exception:
            pass


def cmd_answer(a) -> None:
    out = Path(a.out)
    qs = [_materialise(out, s) for s in _load_questions(out, a.questions)]
    if a.only:
        qs = [q for q in qs if q["id"] in a.only.split(",")]
    wrapper = _wrapper(out)
    tags = {}
    try:
        tags = json.loads((out / "tags.json").read_text())
    except (OSError, ValueError):
        pass
    tags.update({q["id"]: q["question"] for q in qs})
    (out / "tags.json").write_text(json.dumps(tags))
    if _plan_now(out)[0] is None:
        _probe(out, wrapper)
    adir = out / "answers" / a.arm
    adir.mkdir(parents=True, exist_ok=True)
    todo = [q for q in qs if a.redo or not (adir / f"{q['id']}.json").exists()]
    proc = None
    if a.arm != "A":
        if not a.code:
            sys.exit("--code: the research brain checkout this arm runs")
        proc = _start_server(out, Path(a.code).resolve(), wrapper, a.arm, a.port)
    stop = threading.Event()

    def one(q):
        if stop.is_set():
            return
        try:
            _plan_guard(out, a)
        except PlanStop as e:
            stop.set()
            print(f"STOP: {e}", flush=True)
            return
        for attempt in range(2):
            try:
                r = _answer_plain(out, wrapper, q) if a.arm == "A" else _answer_server(a.port, q, a.round_style)
                break
            except Exception as e:  # noqa: BLE001
                print(f"{a.arm} {q['id']}: {e}", flush=True)
                if attempt:
                    return
        (adir / f"{q['id']}.json").write_text(json.dumps({"id": q["id"], **r}, indent=1), encoding="utf-8")
        print(f"{a.arm} {q['id']}: {len(r['answer'])} chars in {r['seconds']} s", flush=True)

    try:
        with cf.ThreadPoolExecutor(a.workers) as ex:
            list(ex.map(one, todo))
    finally:
        if proc:
            _stop_server(proc)
    used, _ = _plan_now(out)
    print(f"5-hour window now at {used:.0%}" if used is not None else "plan usage unknown")


# ---------------------------------------------------------------- judging
JUDGE_SYSTEM = (
    "You are an expert reviewer comparing two AI answers to a graduate student's research question (plasma physics, "
    "atomic collisions, machine learning). Judge them as the student would experience them, strictly and fairly. "
    "Both come from apps that render some syntax: [[note-id]] or [[note-id]] p. N are clickable citations to papers "
    "in the student's library; ```chart, ```diagram, ```mermaid, ```svg and ```slides blocks are drawn as figures "
    "or slides; a line like [[read: ...]] asks the app for pages, which it then sends, and the answer continues. "
    "Neither credit nor penalise that syntax itself: judge the content. Neither answer's length is a virtue in "
    "itself: prefer the one that serves the question better. Reply with JSON only.")

JUDGE_FORMAT = (
    'Rate each answer from 1 to 10 on: "correctness" (physics and facts right, no invented claims), "depth" (insight, '
    'explains why, anticipates what the student needs), "paper_use" (uses the paper(s) specifically and cites them '
    'accurately; when no paper is involved, rate how well it stays grounded), "helpfulness" (clear structure, '
    'answers what was asked, right length). Then "preference": "1", "2" or "tie" (tie only when they are truly '
    'equivalent), and "rationale": two to four sentences naming the concrete differences that decided it.\n'
    'JSON: {"1": {"correctness": n, "depth": n, "paper_use": n, "helpfulness": n}, "2": {...}, "preference": "...", '
    '"rationale": "..."}')


def _judge_prompt(out: Path, q: dict, first: str, second: str) -> str:
    parts = []
    if q.get("paste"):
        parts.append("PAPER TEXT AVAILABLE TO THE ASSISTANTS (may be cut):\n\n" + _paste(out, q["paste"])[:JUDGE_PAPER_CHARS])
    if q["history"]:
        parts.append("EARLIER CONVERSATION:\n\n" + _transcript(q["history"])[-24000:])
    parts.append("THE STUDENT'S QUESTION:\n\n" + q["question"])
    parts.append("ANSWER 1:\n\n" + first)
    parts.append("ANSWER 2:\n\n" + second)
    parts.append(JUDGE_FORMAT)
    return "\n\n=====\n\n".join(parts)


def _judge_once(out: Path, wrapper: Path, q: dict, first: str, second: str, tag: str) -> dict:
    env = {**os.environ, "EVAL_ARM": "judge", "EVAL_TAG": tag}
    r = subprocess.run([str(wrapper), "-p", "--output-format", "stream-json", "--verbose", "--tools", "",
                        "--setting-sources", "", "--no-session-persistence", "--strict-mcp-config", "--system-prompt", JUDGE_SYSTEM,
                        "--effort", "medium"], input=_judge_prompt(out, q, first, second), env=env,
                       cwd=str(_empty(out)), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    text = _stream_text(r.stdout)
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        raise RuntimeError(f"judge gave no JSON: {text[:300]}")
    return json.loads(m.group(0))


def cmd_judge(a) -> None:
    out = Path(a.out)
    qs = {q["id"]: q for q in (_materialise(out, s) for s in _load_questions(out, a.questions))}
    wrapper = _wrapper(out)
    jdir = out / "judgments"
    jdir.mkdir(exist_ok=True)
    jobs = []
    for pair in a.pair:
        x, y = pair.split(":")
        for qid, q in qs.items():
            if a.only and qid not in a.only.split(","):
                continue
            fx, fy = out / "answers" / x / f"{qid}.json", out / "answers" / y / f"{qid}.json"
            if not (fx.exists() and fy.exists()):
                continue
            for order in (0, 1):
                f = jdir / f"{x}-vs-{y}-{qid}-{order}.json"
                if f.exists() and not a.redo:
                    continue
                jobs.append((x, y, q, order, f, json.loads(fx.read_text())["answer"], json.loads(fy.read_text())["answer"]))
    random.Random(7).shuffle(jobs)
    stop = threading.Event()

    def one(job):
        x, y, q, order, f, ax, ay = job
        if stop.is_set():
            return
        try:
            _plan_guard(out, a)
        except PlanStop as e:
            stop.set()
            print(f"STOP: {e}", flush=True)
            return
        first, second = (ax, ay) if order == 0 else (ay, ax)
        try:
            j = _judge_once(out, wrapper, q, first, second, f"{x}v{y}:{q['id']}:{order}")
        except Exception as e:  # noqa: BLE001
            print(f"judge {f.name}: {e}", flush=True)
            return
        pref = str(j.get("preference", "tie")).strip()
        winner = "tie" if pref not in ("1", "2") else ((x if pref == "1" else y) if order == 0 else (y if pref == "1" else x))
        sx, sy = (j.get("1"), j.get("2")) if order == 0 else (j.get("2"), j.get("1"))
        f.write_text(json.dumps({"x": x, "y": y, "id": q["id"], "order": order, "winner": winner,
                                 "scores": {x: sx, y: sy}, "rationale": j.get("rationale", "")}, indent=1))
        print(f"{x} vs {y} {q['id']} ({order}): {winner}", flush=True)

    with cf.ThreadPoolExecutor(a.workers) as ex:
        list(ex.map(one, jobs))
    used, _ = _plan_now(out)
    print(f"5-hour window now at {used:.0%}" if used is not None else "plan usage unknown")


# ---------------------------------------------------------------- report
def _verdicts(out: Path, x: str, y: str) -> dict[str, list[dict]]:
    by: dict[str, list[dict]] = {}
    for f in sorted((out / "judgments").glob(f"{x}-vs-{y}-*.json")):
        j = json.loads(f.read_text())
        by.setdefault(j["id"], []).append(j)
    return by


def _pair_result(js: list[dict], x: str) -> str:
    """Both orders together: win when the votes favour x, loss when they favour the other, tie otherwise."""
    s = sum(1 if j["winner"] == x else 0 if j["winner"] == "tie" else -1 for j in js)
    return "win" if s > 0 else "loss" if s < 0 else "tie"


def cmd_report(a) -> None:
    out = Path(a.out)
    qs = {q["id"]: q for q in _load_questions(out, a.questions)}
    lines = []
    for pair in a.pair:
        x, y = pair.split(":")
        by = _verdicts(out, x, y)
        if not by:
            continue
        lines.append(f"\n## {x} vs {y} (from {x}'s side; each question judged in both orders)\n")
        lines.append("| category | n | win | tie | loss | win or tie |")
        lines.append("|---|---|---|---|---|---|")
        rows = {}
        for qid, js in by.items():
            cat = qs.get(qid, {}).get("category", "?")
            rows.setdefault(cat, []).append(_pair_result(js, x))
            rows.setdefault("all", []).append(_pair_result(js, x))
        for cat in list(CATEGORIES) + ["all"]:
            r = rows.get(cat)
            if not r:
                continue
            n = len(r)
            w, t, l = r.count("win"), r.count("tie"), r.count("loss")
            lines.append(f"| {cat} | {n} | {w} | {t} | {l} | {(w + t) / n:.0%} |")
        crit = {}
        for js in by.values():
            for j in js:
                for arm in (x, y):
                    for k, v in (j["scores"].get(arm) or {}).items():
                        if isinstance(v, (int, float)):
                            crit.setdefault(arm, {}).setdefault(k, []).append(v)
        lines.append("\nMean scores: " + "; ".join(
            f"{arm}: " + ", ".join(f"{k} {sum(v) / len(v):.1f}" for k, v in crit.get(arm, {}).items()) for arm in (x, y)))
        if a.rationales:
            for qid, js in sorted(by.items()):
                lines.append(f"\n**{qid}** ({qs.get(qid, {}).get('category')}): {_pair_result(js, x)}")
                for j in js:
                    lines.append(f"- order {j['order']}, winner {j['winner']}: {j['rationale']}")
    calls = _calls(out)
    lines.append("\n## Cost per arm\n")
    lines.append("| arm | calls | input tokens (incl. cache) | output tokens | seconds per question |")
    lines.append("|---|---|---|---|---|")
    for arm in ("A", "B", "C", "judge"):
        rs = [r for r in calls if r.get("arm") == arm]
        if not rs:
            continue
        inp = sum((r.get("usage") or {}).get(k, 0) or 0 for r in rs
                  for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        outp = sum((r.get("usage") or {}).get("output_tokens", 0) or 0 for r in rs)
        secs = [json.loads(f.read_text()).get("seconds", 0) for f in (out / "answers" / arm).glob("*.json")] \
            if (out / "answers" / arm).exists() else []
        lines.append(f"| {arm} | {len(rs)} | {inp:,} | {outp:,} | {(sum(secs) / len(secs)) if secs else 0:.0f} |")
    st = json.loads((out / "plan.json").read_text()) if (out / "plan.json").exists() else {}
    if st:
        lines.append(f"\nPlan: this evaluation used about {st.get('spent', 0) + st.get('spent_before', 0):.0%} of a 5-hour window "
                     f"(last reading {_plan_now(out)[0]:.0%}).")
    text = "\n".join(lines)
    (out / "report.md").write_text(text, encoding="utf-8")
    print(text)


# ---------------------------------------------------------------- main
def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["_wrap"]:
        sys.exit(cmd_wrap(argv[1:]))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, plan=False):
        p.add_argument("--out", required=True, help="the scratch folder (outside the repository)")
        p.add_argument("--questions", help="default: OUT/questions.checked.json")
        if plan:
            p.add_argument("--stop-at", type=float, default=0.95, help="stop when the 5-hour window reaches this")
            p.add_argument("--budget", type=float, default=0.15, help="stop when the evaluation used this much of it")
            p.add_argument("--workers", type=int, default=2)
            p.add_argument("--only", help="comma-separated question ids")
            p.add_argument("--redo", action="store_true")
        return p
    p = sub.add_parser("prepare")
    p.add_argument("--out", required=True)
    p.add_argument("--vault", help="default: the default profile in the app's data folder")
    p.add_argument("--docs", help="default: the documents folder the library records")
    p = common(sub.add_parser("check"))
    p = common(sub.add_parser("answer"), plan=True)
    p.add_argument("--arm", required=True, choices=["A", "B", "C"])
    p.add_argument("--code", help="the research brain checkout to serve (arms B and C)")
    p.add_argument("--port", type=int, default=8791)
    p.add_argument("--round-style", choices=["replace", "append"], default="replace",
                   help="how the page answers a [[read:]] request: append for servers older than the folded round")
    p = common(sub.add_parser("judge"), plan=True)
    p.add_argument("--pair", action="append", required=True, help="X:Y, e.g. B:A")
    p = common(sub.add_parser("report"))
    p.add_argument("--pair", action="append", default=None)
    p.add_argument("--rationales", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "report" and not a.pair:
        a.pair = ["B:A", "C:A", "C:B"]
    {"prepare": cmd_prepare, "check": cmd_check, "answer": cmd_answer, "judge": cmd_judge, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    main()
