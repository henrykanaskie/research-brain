"""The privacy check (app/privacy.py) still knows a private item's words after the ways text really changes on its
way into a prompt: line wrapping, hyphenation, ligatures and other Unicode forms, markup, LaTeX, a language written
without spaces, links in their longer forms. And what it does not know, said plainly: a paraphrase, a translation.
No network, no real AI.
"""
from __future__ import annotations

import textwrap
import time
import unicodedata
import urllib.parse

import pytest

from fake_ai import FakeAI as FakeBackend
from test_privacy import lib  # noqa: F401  (lib: a bare library with the check pointed at it)

IDEA = ("Bombarding the sacrificial graphite collimator with modulated xenon ions reveals a characteristic "
        "fluorescence signature whose amplitude follows the coefficient of secondary emission, efficiently "
        "separating reflected flux from sputtered flux without interrupting the discharge")


def refused(P, text) -> bool:
    try:
        P.guard_prompt("Some passages.\n\n" + text + "\n\nWhat follows from this?", FakeBackend())
        return False
    except P.PrivacyError:
        return True


def hyphenated(text: str, width: int) -> str:
    """`text` set in a column of `width` characters whose lines all end in a broken word, as in a printed column."""
    out, line = [], ""
    for w in text.split():
        if len(line) + len(w) + 1 > width and len(w) > 5:
            cut = max(2, min(len(w) - 2, width - len(line) - 1))
            out.append(f"{line} {w[:cut]}-".strip())
            line = w[cut:]
        else:
            line = f"{line} {w}".strip()
    return "\n".join([*out, line])


CHANGES = {
    "wrapped": lambda t: textwrap.fill(t, 30),
    "quoted in an email": lambda t: textwrap.fill(t, 40, initial_indent="> ", subsequent_indent="> "),
    "hyphenated column": lambda t: hyphenated(t, 38),
    "hyphenated, wraps turned into spaces": lambda t: hyphenated(t, 38).replace("\n", " "),
    "hyphenated and quoted": lambda t: "> " + hyphenated(t, 38).replace("\n", "\n> "),
    "ligatures": lambda t: t.replace("ffi", "\ufb03").replace("fl", "\ufb02").replace("fi", "\ufb01").replace("ff", "\ufb00"),
    "soft hyphens": lambda t: " ".join(w[:3] + "\u00ad" + w[3:] if len(w) > 6 else w for w in t.split()),
    "zero-width spaces": lambda t: " ".join(w[:4] + "\u200b" + w[4:] if len(w) > 6 else w for w in t.split()),
    "no-break spaces": lambda t: t.replace(" ", "\u00a0"),
    "full-width letters": lambda t: "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else c for c in t),
    "markdown emphasis": lambda t: " ".join(f"_{w}_" if i % 5 == 0 else w for i, w in enumerate(t.split())),
    "LaTeX emphasis": lambda t: " ".join(rf"\textit{{{w}}}" if i % 5 == 0 else w for i, w in enumerate(t.split())),
    "newlines written as \\n": lambda t: textwrap.fill(t, 40).replace("\n", "\\n"),
    "capitals": str.upper,
    "HTML emphasis": lambda t: " ".join(f"<em>{w}</em>" if i % 5 == 0 else w for i, w in enumerate(t.split())),
    "HTML link and span": lambda t: " ".join(f'<a href="https://example.org/{i}" class=x>{w[:2]}<b>{w[2:]}</b></a>' if i % 5 == 0 else w for i, w in enumerate(t.split())),
    "HTML line breaks": lambda t: textwrap.fill(t, 40).replace("\n", "<br/>"),
    "HTML spaces": lambda t: t.replace(" ", "&nbsp;"),
    "HTML shown as text": lambda t: " ".join(f"&lt;em&gt;{w}&lt;/em&gt;" if i % 5 == 0 else w for i, w in enumerate(t.split())),
    "citation numbers": lambda t: " ".join(w + (" [12, 14]" if i % 6 == 5 else "") for i, w in enumerate(t.split())),
    "footnote numbers": lambda t: " ".join(w + ("<sup>3</sup>" if i % 6 == 5 else "") for i, w in enumerate(t.split())),
    "line numbers": lambda t: "\n".join(f"{i + 12} {ln}" for i, ln in enumerate(textwrap.wrap(t, 50))),
    "timestamps": lambda t: "\n".join(f"[00:{i + 10}:07.5] {ln}" for i, ln in enumerate(textwrap.wrap(t, 50))),
    "an address": urllib.parse.quote,
    "a form": urllib.parse.quote_plus,
    "JSON escapes": lambda t: t.replace(" ", "\\u0020"),
    "TeX break points": lambda t: " ".join(w[:4] + r"\-" + w[4:] if len(w) > 6 else w for w in t.split()),
    "Cyrillic look-alikes": lambda t: t.translate(str.maketrans("aeopcyxB", "\u0430\u0435\u043e\u0440\u0441\u0443\u0445\u0412")),
}


@pytest.mark.parametrize("change", CHANGES)
def test_a_private_note_is_known_after_the_text_changed_form(lib, change):  # noqa: F811
    s, P = lib
    s.create({"type": "note", "title": "Collimator idea", "body": IDEA})
    P.refresh()
    changed = CHANGES[change](IDEA)
    assert changed != IDEA
    assert refused(P, changed), changed


@pytest.mark.parametrize("change", CHANGES)
def test_a_private_note_kept_in_the_changed_form_is_known_when_written_plainly(lib, change):  # noqa: F811
    s, P = lib
    s.create({"type": "note", "title": "Collimator idea", "body": CHANGES[change](IDEA)})
    P.refresh()
    assert refused(P, IDEA)


def test_accents_match_in_every_unicode_form(lib):  # noqa: F811
    """macOS file names and some PDFs hold an accented letter as two characters; TeX writes it as three."""
    s, P = lib
    body = ("Étudier l'émission électronique secondaire près d'une paroi céramique révèle une instabilité "
            "azimutale inédite, dominée par des électrons énergétiques réfléchis vers la région d'accélération")
    s.create({"type": "note", "title": "Idée céramique", "body": body})
    P.refresh()
    assert refused(P, body)
    assert refused(P, unicodedata.normalize("NFD", body))
    tex = body
    for a, b in (("é", r"\'e"), ("è", r"\`e"), ("É", r"\'{E}")):
        tex = tex.replace(a, b)
    assert refused(P, tex)


def test_an_equation_in_the_text_does_not_hide_the_words_around_it(lib):  # noqa: F811
    s, P = lib
    body = (r"Raising $T_e$ above threshold doubles $\gamma_{eff}$ along graphite edges, while $n_e$ stays pinned near "
            r"$10^{17}$ because $\nabla p$ balances magnetic tension throughout the converging nozzle throat")
    s.create({"type": "note", "title": "Threshold idea", "body": body})
    P.refresh()
    other = (r"Raising \(T_{e}\) above threshold doubles \(\gamma_{\mathrm{eff}}\) along graphite edges, while \(n_{e}\) "
             r"stays pinned near \(10^{17}\) because \(\nabla p\) balances magnetic tension throughout the converging nozzle throat")
    assert refused(P, other)


def test_a_note_in_chinese_is_known(lib):  # noqa: F811
    """No spaces between words: a whole clause counted as one word, so a copied note was never recognised."""
    s, P = lib
    body = "用脉冲氙离子轰击牺牲石墨准直器，可以在不中断放电的情况下区分反射通量与溅射通量，并由荧光幅度推出二次电子发射系数的变化"
    s.create({"type": "note", "title": "准直器想法", "body": body})
    P.refresh()
    assert refused(P, "资料：" + body.replace("，", ",\n"))
    assert not refused(P, "本文提出了一种新的方法，用于研究等离子体与壁面的相互作用。")


def test_text_split_across_two_chunks_of_one_prompt_is_known(lib):  # noqa: F811
    s, P = lib
    s.create({"type": "note", "title": "Collimator idea", "body": IDEA})
    P.refresh()
    w = IDEA.split()
    assert refused(P, f"[1] {' '.join(w[:12])}\n\n---\n[2] {' '.join(w[12:24])}")


def test_words_that_two_private_items_share_count_for_both(lib):  # noqa: F811
    """A highlight or a second draft holding half of the passage took those words for itself, so the passage counted
    as one short copy of each and was let through."""
    s, P = lib
    w = IDEA.split()
    passage = " ".join(w[:16])
    s.create({"type": "note", "title": "A first scrap", "body": " ".join(w[:8])})
    s.create({"type": "note", "title": "Collimator idea", "body": passage})
    P.refresh()
    assert refused(P, passage)


def test_a_note_changed_in_another_program_is_known_by_its_new_words(lib):  # noqa: F811
    """Obsidian doesn't touch the `updated` property: a summary added there, or a body that kept its length, left
    the old fingerprints in use."""
    s, P = lib
    n = s.create({"type": "note", "title": "Collimator idea", "body": "nothing here yet", "summary": "to do"})
    P.refresh()
    p = s.note_path(n["id"])
    raw = p.read_text(encoding="utf-8")
    assert "to do" in raw
    p.write_text(raw.replace("to do", IDEA), encoding="utf-8")
    P.refresh()
    assert refused(P, IDEA)


def test_the_end_of_a_long_private_paper_is_known_too(lib):  # noqa: F811
    s, P = lib
    n = s.create({"type": "paper", "title": "Internal report", "private": True})
    s.text_path(n["id"]).parent.mkdir(parents=True, exist_ok=True)
    s.text_path(n["id"]).write_text("filler sentence about chambers. " * 12_000 + IDEA, encoding="utf-8")
    P.refresh()
    assert refused(P, IDEA)


@pytest.mark.parametrize("link", ["[[{id}#The method]]", "[[{id}#The method|see here]]", "[[{id}.md]]", "![[{id}]]",
                                  "[[notes/{id}]]", "[[Pulsed cathode#^a1b2]]", "[[PULSED  cathode]]"])
def test_a_link_to_a_private_note_is_taken_out_in_every_form(lib, link):  # noqa: F811
    s, P = lib
    n = s.create({"type": "note", "title": "Pulsed cathode", "body": "short"})
    P.refresh()
    text = "As noted in " + link.format(id=n["id"]) + " before."
    out = P.scrub(text)
    assert "cathode" not in out.lower() and "the method" not in out.lower() and P.REDACTED in out, out
    assert P.find_leaks(text) == [n["id"]]


def test_a_link_by_an_accented_title_is_taken_out_in_every_unicode_form(lib):  # noqa: F811
    s, P = lib
    s.create({"type": "note", "title": "Idée céramique", "body": "short"})
    P.refresh()
    assert P.scrub(unicodedata.normalize("NFD", "See [[Idée céramique]].")) == f"See {P.REDACTED}."


def test_a_send_approved_a_moment_ago_is_checked_again_once_the_note_is_private(lib):  # noqa: F811
    """The check remembers what it approved for five seconds. Making the note private in between, in the app or in
    another program, has to end that."""
    s, P = lib
    n = s.create({"type": "note", "title": "Collimator idea", "body": IDEA, "private": False})
    P.refresh()
    cloud = FakeBackend()
    P.check_send(cloud, "chat", ["Context: " + IDEA])
    s.update(n["id"], {"private": True})
    with pytest.raises(P.PrivacyError):
        P.check_send(cloud, "chat", ["Context: " + IDEA])


def test_what_the_check_does_not_know(lib):  # noqa: F811
    """The honest limit, kept as a test so that no text claims more: other words for the same idea pass, and so
    does the idea in another language."""
    s, P = lib
    s.create({"type": "note", "title": "Collimator idea", "body": IDEA})
    P.refresh()
    assert not refused(P, "If you hit a carbon aperture you can afford to lose with a pulsed xenon beam, the light it "
                          "gives off tells you how many electrons come out, so you can tell bounced ions from eroded atoms.")
    assert not refused(P, "Le bombardement du collimateur en graphite sacrificiel par des ions xénon modulés révèle une "
                          "signature de fluorescence caractéristique dont l'amplitude suit l'émission secondaire.")


@pytest.mark.parametrize("change", [
    lambda t: t.replace(" ", ""), " ".join, lambda t: " ".join(w + ("x" if i % 7 == 6 else "") for i, w in enumerate(t.split())),
    lambda t: " ".join(w + (" (Smith et al., 2020)" if i % 6 == 5 else "") for i, w in enumerate(t.split())),
    lambda t: "\n".join(f"{ln}    other words of the next column" for ln in textwrap.wrap(t, 40)),
    lambda t: t.replace("o", "\u03bf")], ids=["no spaces", "spaced letters", "typos", "names and years", "two columns", "Greek letters"])
def test_what_securitys_limits_name_is_still_so(lib, change):  # noqa: F811
    """SECURITY.md lists these as not known. One that is caught some day is taken off the list there."""
    s, P = lib
    s.create({"type": "note", "title": "Collimator idea", "body": IDEA})
    P.refresh()
    assert not refused(P, change(IDEA))


@pytest.mark.parametrize("text", ["<a " + "b " * 60_000, "<a b=" * 20_000, "&" * 100_000, "%2" * 50_000, "[a](" * 25_000, "[a]:" * 25_000, "[" * 100_000, "](" * 50_000])
def test_the_check_is_quick_on_any_text(lib, text):  # noqa: F811
    s, P = lib
    s.create({"type": "note", "title": "Collimator idea", "body": IDEA})
    P.refresh()
    t0 = time.process_time()
    P.guard_prompt(P.scrub(text), FakeBackend())
    assert time.process_time() - t0 < 2


def test_a_private_paper_whose_text_cannot_be_read_stops_every_send(lib, monkeypatch):  # noqa: F811
    """Its words can't be told apart then, and the check fails closed, as it does when the notes can't be read. A
    paper with no text file is not such a case."""
    from pathlib import Path
    s, P = lib
    n = s.create({"type": "paper", "title": "Internal report", "private": True})
    P.refresh()
    assert not refused(P, "A harmless question.")
    s.text_path(n["id"]).parent.mkdir(parents=True, exist_ok=True)
    s.text_path(n["id"]).write_text(IDEA, encoding="utf-8")
    real = Path.read_text

    def read_text(self, *a, **kw):
        if self.parent.name == "text":
            raise PermissionError(13, "held by another program")
        return real(self, *a, **kw)
    with monkeypatch.context() as m:
        m.setattr(Path, "read_text", read_text)
        P.refresh()
        assert refused(P, "A harmless question.")
    monkeypatch.setattr(P, "RECHECK_SECONDS", 0)  # the next look, a moment later, with nothing changed in the library
    assert not refused(P, "A harmless question.") and refused(P, IDEA)
