"""The links in the security pages lead somewhere: a statement there rests on the code or test it names."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _anchors(path: Path) -> set[str]:
    heads = re.findall(r"^#+ (.+)$", path.read_text(encoding="utf-8"), re.M)
    return {re.sub(r"[^\w\- ]", "", h.strip().lower()).replace(" ", "-") for h in heads}


@pytest.mark.parametrize("name", ["SECURITY.md", "docs/security-for-labs.md", "docs/agents.md"])
def test_every_link_of_the_security_pages_leads_somewhere(name):
    page = ROOT / name
    bad = []
    text = re.sub(r"`+[^`\n]*`*", "", page.read_text(encoding="utf-8"))  # (a link in code is an example)
    for link in re.findall(r"\]\((?!https?:)([^)\s]+)\)", text):
        file, _, anchor = link.partition("#")
        to = (page.parent / file) if file else page
        if not to.exists() or (anchor and anchor not in _anchors(to)):
            bad.append(link)
    assert not bad
