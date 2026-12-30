"""Every file swap in the app goes through fsio.replace, which retries on Windows while a scanner, sync client or
reader holds the file. A raw os.replace / Path.replace failed releases with "Access is denied" (settings, memory)."""
import re
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "src" / "research_brain"
RAW = re.compile(r"\bos\.replace\(|\b\w+\.replace\(\s*\w+\s*\)\s*(?:#.*)?$")
ALLOWED = {("paths.py", "tmp.replace(dst)"), ("paths.py", "src.replace(old)"),  # paths.py: its fallbacks when loaded outside the package
           # update_run.py runs by itself while the package is being replaced (standard library only, it must not
           # import the package), and its write_json tries the swap again for three seconds itself
           ("update_run.py", "os.replace(tmp, path)"),
           # uninstall_run.py too: the package is what it deletes. put_back tries again for ten seconds
           ("uninstall_run.py", "return os.replace(new, old)")}


def test_no_raw_file_replace_outside_fsio():
    bad = []
    for f in sorted(APP.rglob("*.py")):
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("#", 1)[0].strip()
            if f.name == "fsio.py" or not RAW.search(code):
                continue
            if "fsio.replace(" in code or (f.name, code) in ALLOWED:
                continue
            if re.search(r"\.replace\(\s*['\"]", code):  # str.replace
                continue
            bad.append(f"{f.relative_to(APP.parent)}:{n}: {code}")
    assert not bad, "use fsio.replace for file swaps:\n" + "\n".join(bad)
