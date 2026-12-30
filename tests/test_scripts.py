"""Shell scripts: vault_backup.sh logic (run for real on a temp vault), install_launchd.sh in dry-run
mode, run.sh/launchd syntax, and the plist templates parse as XML property lists."""
import json
import os
import plistlib
import shutil
import subprocess
from pathlib import Path

import pytest

# these run the bash scripts for macOS and Linux; on Windows `research-brain backup` (tests/test_platforms.py) does the job
pytestmark = pytest.mark.skipif(os.name == "nt", reason="bash scripts for macOS and Linux")

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
BACKUP = SCRIPTS / "vault_backup.sh"
INSTALL = SCRIPTS / "install_launchd.sh"
PLISTS = sorted((SCRIPTS / "launchd").glob("*.plist"))

needs_git = pytest.mark.skipif(not shutil.which("git"), reason="git is not installed")


def _env(tmp_path, **extra):
    # A clean HOME with no global git identity, so the script's own identity is what gets used.
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(HOME=str(home), GIT_CONFIG_NOSYSTEM="1", **extra)
    env.pop("RB_VAULT", None)
    return env


def _git(vault, *args):
    return subprocess.run(["git", "-C", str(vault), *args], capture_output=True, text=True, check=True).stdout


def _backup(vault, env):
    return subprocess.run(["bash", str(BACKUP), str(vault)], capture_output=True, text=True, env=env)


def test_scripts_and_plist_templates_parse():
    """The bash scripts pass `bash -n`, and both launchd plist templates parse as XML property lists with the
    expected label, program, log path and schedule."""
    for script in (BACKUP, INSTALL, ROOT / "run.sh"):
        r = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
        assert r.returncode == 0, (script.name, r.stderr)

    assert len(PLISTS) == 2
    for plist in PLISTS:
        data = plistlib.loads(plist.read_bytes())  # XML parse, same format plutil -lint checks
        assert data["Label"] == plist.stem, plist.name
        assert data["ProgramArguments"][0] == "/bin/bash", plist.name
        assert "__HOME__/Library/Logs/" in data["StandardOutPath"], plist.name
        if plist.stem.endswith(".server"):
            assert data["RunAtLoad"] is True and data["KeepAlive"] == {"SuccessfulExit": False}
            assert data["ProgramArguments"][1] == "__REPO__/run.sh"
            assert data["StandardOutPath"].endswith("/research_brain.log")
        else:
            assert data["StartCalendarInterval"] == {"Hour": 2, "Minute": 30}, plist.name
            assert data["ProgramArguments"][1:] == ["__REPO__/scripts/vault_backup.sh", "__VAULT__"], plist.name


@needs_git
def test_backup_inits_ignores_and_commits(tmp_path):
    """The first backup makes a git repo with the ignore rules and commits notes and text as research_brain (no
    AI attribution); no changes make no commit; edits, deletions and new notes make one more commit; a user's own
    .gitignore lines are kept and the missing rules put back."""
    vault = tmp_path / "vault"
    for d in ("notes", "pdfs", "text", ".index", ".trash", "exports/2026"):
        (vault / d).mkdir(parents=True)
    (vault / "notes" / "a.md").write_text("---\ntitle: A\n---\nbody\n")
    (vault / "text" / "a.txt").write_text("full text")
    (vault / "pdfs" / "a.pdf").write_bytes(b"%PDF-1.4")
    (vault / ".index" / "emb.npy").write_bytes(b"x")
    (vault / ".trash" / "old.md").write_text("gone")
    (vault / "exports" / "2026" / "index.html").write_text("<html>")
    env = _env(tmp_path)

    r = _backup(vault, env)
    assert r.returncode == 0, r.stderr
    assert (vault / ".git").is_dir()
    ignore = (vault / ".gitignore").read_text(encoding="utf-8").splitlines()
    for pat in ("pdfs/", ".index/", ".trash/", "exports/"):
        assert pat in ignore
    files = set(_git(vault, "ls-files").split())
    assert files == {".gitignore", "notes/a.md", "text/a.txt"}
    log = _git(vault, "log", "--format=%an <%ae>|%cn <%ce>|%s").strip().splitlines()
    assert len(log) == 1
    author, committer, subject = log[0].split("|")
    assert author == committer == "research_brain <research_brain@localhost>"
    assert subject.startswith("vault snapshot 20")
    full = _git(vault, "log", "--format=%B%an%ae%cn%ce").lower()
    assert "claude" not in full and "anthropic" not in full and "co-authored" not in full

    # no changes -> no new commit
    r = _backup(vault, env)
    assert r.returncode == 0 and "no changes" in r.stdout
    assert len(_git(vault, "log", "--oneline").splitlines()) == 1

    # edit + delete + new note -> one more commit capturing all of it
    (vault / "notes" / "a.md").write_text("---\ntitle: A2\n---\nbody\n")
    (vault / "text" / "a.txt").unlink()
    (vault / "notes" / "b.md").write_text("---\ntitle: B\n---\n")
    r = _backup(vault, env)
    assert r.returncode == 0, r.stderr
    assert len(_git(vault, "log", "--oneline").splitlines()) == 2
    assert set(_git(vault, "ls-files").split()) == {".gitignore", "notes/a.md", "notes/b.md"}
    assert _git(vault, "status", "--porcelain") == ""

    (vault / ".gitignore").write_text("*.tmp\n")  # user trimmed it
    assert _backup(vault, env).returncode == 0
    ignore = (vault / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ignore[0] == "*.tmp" and {"pdfs/", ".index/", ".trash/"} <= set(ignore)


def test_backup_missing_vault_fails_and_nested_vault_gets_its_own_repo(tmp_path):
    """A vault that does not exist is an error; a vault inside another git repo gets a repo of its own."""
    r = _backup(tmp_path / "nope", _env(tmp_path))
    assert r.returncode != 0 and "no vault" in r.stderr
    if not shutil.which("git"):
        pytest.skip("git is not installed")
    outer = tmp_path / "outer"
    vault = outer / "vault"
    (vault / "notes").mkdir(parents=True)
    (vault / "notes" / "a.md").write_text("x")
    subprocess.run(["git", "init", "-q", str(outer)], check=True)
    r = _backup(vault, _env(tmp_path))
    assert r.returncode == 0, r.stderr
    assert (vault / ".git").is_dir()
    assert _git(vault, "rev-parse", "--show-toplevel").strip() == str(vault.resolve())


@needs_git
def test_backup_finds_the_library_and_its_documents_as_the_app_does(tmp_path):
    """With no folder named, the library the app opens is saved, and so is its documents folder kept elsewhere: from
    a checkout, and from an installed copy (paths.py beside scripts/)."""
    data, vault, docs = tmp_path / "data", tmp_path / "Lab" / "vault", tmp_path / "Documents" / "research brain"
    for d in (data, vault / "state", docs / "Notes"):
        d.mkdir(parents=True)
    (data / "settings.json").write_text(json.dumps({"active_profile": "lab", "profile_paths": {"lab": str(vault)}}))
    (vault / "state" / "library.json").write_text(json.dumps({"documents": str(docs)}))
    (docs / "Notes" / "idea.md").write_text("mine")
    installed = tmp_path / "site-packages" / "research_brain"
    (installed / "scripts").mkdir(parents=True)
    shutil.copy(BACKUP, installed / "scripts")
    shutil.copy(ROOT / "src" / "research_brain" / "paths.py", installed)
    env = _env(tmp_path, RB_DATA_DIR=str(data))
    env.pop("RB_PROFILE", None)
    for n, script in enumerate((BACKUP, installed / "scripts" / BACKUP.name), 1):
        (docs / "Notes" / f"{n}.md").write_text("more")
        r = subprocess.run(["bash", str(script)], capture_output=True, text=True, env=env)
        assert r.returncode == 0, r.stderr
        assert f"Notes/{n}.md" in _git(docs, "ls-files") and "state/library.json" in _git(vault, "ls-files")


def test_the_scripts_stop_when_they_cannot_find_the_library(tmp_path):
    """No guess at a folder: nothing saved, nothing installed, and it says so."""
    lost = tmp_path / "repo" / "scripts"
    lost.mkdir(parents=True)
    shutil.copy(BACKUP, lost)
    shutil.copy(INSTALL, lost)
    vault = tmp_path / "vault"
    vault.mkdir()
    env = _env(tmp_path, RB_LAUNCHD_DRY_RUN="1")
    for args in ([str(lost / BACKUP.name)], [str(lost / BACKUP.name), str(vault)]):
        r = subprocess.run(["bash", *args], capture_output=True, text=True, env=env)
        assert r.returncode != 0 and "Nothing was saved" in r.stderr, args
    assert not (vault / ".git").exists()
    r = subprocess.run(["bash", str(lost / INSTALL.name)], capture_output=True, text=True, env=env)
    assert r.returncode != 0 and "Nothing was installed" in r.stderr
    assert not (tmp_path / "home" / "Library").exists() and not (tmp_path / "repo" / "vault").exists()


def test_install_launchd_dry_run(tmp_path):
    """install_launchd.sh (dry run) writes both agents with escaped paths, the server serving the same vault the
    backup snapshots, and --uninstall removes them."""
    home = tmp_path / "H & <me>"  # characters that need XML and sed escaping
    vault = tmp_path / "my|vault"
    env = dict(os.environ, HOME=str(home), RB_VAULT=str(vault), RB_LAUNCHD_DRY_RUN="1")
    r = subprocess.run(["bash", str(INSTALL)], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    agents = home / "Library" / "LaunchAgents"
    server = plistlib.loads((agents / "com.research_brain.server.plist").read_bytes())
    backup = plistlib.loads((agents / "com.research_brain.backup.plist").read_bytes())
    assert server["ProgramArguments"] == ["/bin/bash", f"{ROOT}/run.sh"]
    assert server["WorkingDirectory"] == str(ROOT)
    assert server["StandardOutPath"] == f"{home}/Library/Logs/research_brain.log"
    assert server["EnvironmentVariables"]["RB_NO_OPEN"] == "1"
    # regression: the server agent must serve the same vault the backup agent snapshots
    assert server["EnvironmentVariables"]["RB_VAULT"] == str(vault)
    assert backup["ProgramArguments"] == ["/bin/bash", f"{ROOT}/scripts/vault_backup.sh", str(vault)]
    assert f"launchctl bootstrap gui/{os.getuid()} {agents}/com.research_brain.server.plist" in r.stdout
    assert "__" not in (agents / "com.research_brain.server.plist").read_text(encoding="utf-8")

    r = subprocess.run(["bash", str(INSTALL), "--uninstall"], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    assert "launchctl bootout" in r.stdout or "Removed" in r.stdout
    assert not list(agents.glob("*.plist"))


@pytest.fixture()
def release(tmp_path):
    """A release folder in a folder with spaces, and run(...): its install.sh, for a home of its own."""
    import sys
    import zipfile
    if os.name == "nt" or not shutil.which("bash"):
        pytest.skip("bash installer")
    root = Path(__file__).resolve().parent.parent
    lab = tmp_path / "Lab Drive" / "research brain"
    lab.mkdir(parents=True)
    shutil.copy(root / "install.sh", lab / "install.sh")
    (lab / "constraints.txt").write_text("", encoding="utf-8")
    whl = lab / "research_brain-9.9.9-py3-none-any.whl"
    with zipfile.ZipFile(whl, "w") as zf:
        zf.writestr("research_brain/__init__.py", '__version__ = "9.9.9"\n')
        for mod in ("paths.py", "fsio.py", "slots.py", "diskspace.py"):
            zf.write(root / "src" / "research_brain" / mod, f"research_brain/{mod}")
        zf.writestr("research_brain/server.py", "")
        zf.writestr("research_brain/cli.py", "import sys; print('research_brain 9.9.9'); sys.exit(0)\n")
        zf.writestr("research_brain-9.9.9.dist-info/METADATA", "Metadata-Version: 2.1\nName: research-brain\nVersion: 9.9.9\n")
    (lab / "latest.json").write_text('{"version": "9.9.9", "wheel": "research_brain-9.9.9-py3-none-any.whl"}', encoding="utf-8")
    home, data, tdir, tools = tmp_path / "home", tmp_path / "data dir", tmp_path / "t", tmp_path / "tools"
    for d in (home, data, tdir, tools):
        d.mkdir()
    for name in ("sh", "bash", "dirname", "sed", "head", "tr", "cut", "sha256sum", "shasum", "mktemp", "rm", "uname", "mkdir", "cat", "chmod", "grep", "ls", "tail"):
        if found := shutil.which(name):
            (tools / name).symlink_to(found)

    class Release:
        env = {"HOME": str(home), "RB_DATA_DIR": str(data), "RB_NO_UV": "1", "RB_NO_DESKTOP": "1", "SHELL": "/bin/bash",
               "PATH": f"{Path(sys.executable).parent}:/usr/bin:/bin", "TMPDIR": str(tdir)}
        folder, home_, data_, tools_ = lab, home, data, tools

        def run(self, **env):
            return subprocess.run([shutil.which("bash"), str(lab / "install.sh")], cwd=lab, env={**self.env, **env}, capture_output=True, text=True, timeout=60)
    return Release()


def _program(path, script):
    path.write_text("#!/bin/sh\n" + script, encoding="utf-8")
    path.chmod(0o755)


def test_install_sh_from_a_shared_folder_with_spaces(release):
    """install.sh installs cleanly from a folder with spaces into the side-by-side slot layout."""
    r = release.run()
    assert r.returncode == 0, r.stderr + "\n" + r.stdout
    assert "9.9.9" in r.stdout and not r.stderr
    assert (release.data_ / "app" / "current.json").is_file()
    v = subprocess.run([str(release.home_ / ".local" / "bin" / "research-brain"), "--version"], env=release.env, capture_output=True, text=True, check=True)
    assert "9.9.9" in v.stdout


def test_install_sh_says_what_to_install_when_nothing_can_download_uv(release):
    """Neither curl nor wget, and a Python without ensurepip, as Ubuntu's: that is said before anything is begun."""
    _program(release.tools_ / "python3", 'case "$2" in *ensurepip*) exit 1;; esac; exit 0\n')
    r = release.run(PATH=str(release.tools_), RB_NO_UV="")
    assert r.returncode == 1 and "Traceback" not in r.stderr and not (release.data_ / "app").exists()
    assert "curl or wget" in r.stderr and "apt install curl" in r.stderr and "run this installer again" in r.stderr
    # with wget it is wget that fetches it
    _program(release.tools_ / "wget", f'echo "$@" >"{release.home_}/asked"; exit 4\n')
    r = release.run(PATH=str(release.tools_), RB_NO_UV="")
    assert r.returncode == 1 and "uv-installer.sh" in (release.home_ / "asked").read_text() and "internet connection" in r.stderr


def test_install_sh_says_in_a_sentence_why_it_could_not_install(release):
    (release.folder / "constraints.txt").write_text("numpy==0\n", encoding="utf-8")
    _program(release.home_ / "uv", 'case "$1 $2" in "python find") command -v python3;; "tool dir") echo /none;; venv*) echo "error: no room for it" >&2; exit 2;; esac\n')
    r = release.run(PATH=f"{release.home_}:{release.env['PATH']}")
    assert r.returncode == 1 and "Traceback" not in r.stderr
    assert "is not installed. Couldn't create Python runtime: error: no room for it" in r.stderr


def test_install_sh_says_that_the_disk_is_full_and_not_that_the_internet_is_gone(release):
    _program(release.tools_ / "python3", "exit 1\n")
    _program(release.tools_ / "curl", "echo 'curl: (23) Failure writing output to destination' >&2; exit 23\n")
    r = release.run(PATH=str(release.tools_), RB_NO_UV="")
    assert r.returncode == 1 and "The disk is full" in r.stderr and "internet" not in r.stderr
    (release.folder / "constraints.txt").write_text("numpy==0\n", encoding="utf-8")
    _program(release.home_ / "uv", 'case "$1 $2" in "python find") command -v python3;; "tool dir") echo /none;; venv*) echo "No space left on device (os error 28)" >&2; exit 2;; esac\n')
    r = release.run(PATH=f"{release.home_}:{release.env['PATH']}")
    assert r.returncode == 1 and "The disk is full" in r.stderr and "Traceback" not in r.stderr


def test_install_sh_says_when_programs_may_not_run_in_the_home_folder(release):
    """A disk mounted with noexec, played: chmod makes nothing a program."""
    (release.tools_ / "chmod").unlink()
    _program(release.tools_ / "chmod", "exit 0\n")
    r = release.run(PATH=f"{release.tools_}:{release.env['PATH']}")
    assert r.returncode == 1 and "lets no programs run" in r.stderr and not (release.data_ / "app").exists()
    assert not list((release.home_ / ".local" / "bin").iterdir())


def test_the_command_opens_the_install_it_was_made_with(release):
    """RB_DATA_DIR given only to the installer, with a slash at its end; one that is set when the command runs still counts."""
    import zipfile
    whl = release.folder / "research_brain-9.9.9-py3-none-any.whl"
    with zipfile.ZipFile(whl) as z:
        files = {n: z.read(n) for n in z.namelist()}
    files["research_brain/cli.py"] = b"import os; print('research_brain 9.9.9', os.environ.get('RB_DATA_DIR'))\n"
    with zipfile.ZipFile(whl, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    command = release.home_ / ".local" / "bin" / "research-brain"
    plain = {k: v for k, v in release.env.items() if k != "RB_DATA_DIR"} | {"XDG_DATA_HOME": str(release.home_ / "share")}

    def says(**env):
        return subprocess.run([str(command), "--version"], env={**plain, **env}, capture_output=True, text=True).stdout.strip()
    assert release.run(RB_DATA_DIR=f"{release.data_}/").returncode == 0
    assert says() == f"research_brain 9.9.9 {release.data_}" and f'"{release.data_}/app"' in command.read_text(encoding="utf-8")
    # a second one takes the command, and keeps the first one's for uninstall; again by the same one, that stays
    second = release.home_ / "second"
    for _ in range(2):
        r = release.run(RB_DATA_DIR=str(second))
        assert r.returncode == 0 and says() == f"research_brain 9.9.9 {second}", r.stderr
        assert f'"{release.data_}/app"' in command.with_name(".research-brain.other").read_text(encoding="utf-8")
    assert says(RB_DATA_DIR=str(release.data_)) == f"research_brain 9.9.9 {release.data_}"


def test_a_second_copy_that_can_not_be_finished_leaves_the_first_ones_command(release):
    """And one that is finished says that a nightly backup set up by an earlier version would now be its own."""
    command = release.home_ / ".local" / "bin" / "research-brain"
    assert release.run().returncode == 0
    first, second = command.read_text(encoding="utf-8"), str(release.home_ / "second")
    real = shutil.which("chmod")
    _program(release.home_ / "chmod", f'case "$*" in *research-brain.new) echo "chmod: no" >&2; exit 1;; esac; exec {real} "$@"\n')
    r = release.run(RB_DATA_DIR=second, PATH=f"{release.home_}:{release.env['PATH']}")
    assert r.returncode == 1 and command.read_text(encoding="utf-8") == first and "It can't write" in r.stderr
    assert [p.name for p in command.parent.iterdir()] == ["research-brain"]
    units = release.home_ / ".config" / "systemd" / "user"
    units.mkdir(parents=True)
    (units / "research-brain-backup.service").write_text(f"[Service]\nExecStart={command} backup\n", encoding="utf-8")
    r = release.run(RB_DATA_DIR=second)
    assert r.returncode == 0 and f'RB_DATA_DIR="{release.data_}" research-brain backup --schedule' in r.stdout, r.stderr
    assert "first update that one" in r.stdout and "Its nightly backup" not in r.stdout  # (whose it was is not known)


@pytest.mark.parametrize("whose", ["its own", "the other's", "its own, off"])
def test_running_the_installer_again_puts_its_nightly_backup_right(release, whose):
    """The timer names the Python too, and an upgrade of the system can take that one away."""
    import zipfile
    whl = release.folder / "research_brain-9.9.9-py3-none-any.whl"
    with zipfile.ZipFile(whl) as z:
        files = {n: z.read(n) for n in z.namelist()}
    files["research_brain/cli.py"] = b"import os, sys; open(os.environ['HOME'] + '/asked', 'a').write(' '.join(sys.argv[1:]) + ';'); print('research_brain 9.9.9')\n"
    with zipfile.ZipFile(whl, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    units = release.home_ / ".config" / "systemd" / "user"
    units.mkdir(parents=True)
    data = release.home_ / "50% done"
    app = str(release.home_ / "elsewhere" if whose == "the other's" else data).replace("%", "%%")
    (units / "research-brain-backup.service").write_text(f'[Service]\nExecStart="/gone/python3.12" "{app}/app/bin/shim.py" "backup"\n', encoding="utf-8")
    if whose != "its own, off":
        (units / "timers.target.wants").mkdir()
        (units / "timers.target.wants" / "research-brain-backup.timer").symlink_to("../research-brain-backup.timer")
    r = release.run(RB_DATA_DIR=str(data))
    assert r.returncode == 0, r.stderr
    assert ("backup --schedule" in (release.home_ / "asked").read_text(encoding="utf-8")) == (whose == "its own")
    assert "If research brain is open" not in r.stdout and "If research brain is open" in release.run(RB_DATA_DIR=str(data)).stdout


def test_install_sh_refuses_a_folder_that_its_command_can_not_name(release):
    r = release.run(RB_DATA_DIR=str(release.home_ / "my $lab"))
    assert r.returncode == 1 and "Set RB_DATA_DIR to another folder" in r.stderr and not (release.home_ / "my $lab" / "app").exists()


def test_install_sh_says_why_the_downloaded_source_could_not_be_built(release):
    (release.folder / "latest.json").unlink()
    for whl in release.folder.glob("*.whl"):
        whl.unlink()
    (release.folder / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    (release.folder / "src" / "research_brain").mkdir(parents=True)
    _program(release.home_ / "uv", 'case "$1 $2" in "python find") command -v python3;; "tool dir") echo /none;; build*) echo "error: dns failed" >&2; exit 2;; esac\n')
    r = release.run(PATH=f"{release.home_}:{release.env['PATH']}")
    assert r.returncode == 1 and "is not installed. Building it" in r.stderr and "dns failed" in r.stderr and "internet connection" in r.stderr


@pytest.mark.parametrize("named_in, says", [(".bashrc", "open a new one"), (".profile", "logged out"), ("", "not in your PATH"), ("PATH", "")])
def test_install_sh_says_how_the_command_is_found(release, named_in, says):
    import sys
    path = release.env["PATH"]
    if named_in == "PATH":
        path = f"{release.home_}/.local/bin:{path}"
    elif named_in:
        (release.home_ / named_in).write_text('PATH="$HOME/.local/bin:$PATH"\n', encoding="utf-8")
    if sys.platform == "darwin" and named_in == ".profile":
        says = "open a new one"  # there a new terminal logs in
    r = release.run(PATH=path)
    assert r.returncode == 0, r.stderr
    assert (says in r.stdout and "~/.local/bin/research-brain open" in r.stdout) if says else "~/.local/bin" not in r.stdout


def test_install_sh_takes_the_place_of_a_copy_that_uv_put_there(release):
    """The command was a link into that copy: writing through it put the new one in the old one's folder."""
    old = release.home_ / "tools" / "research-brain" / "bin" / "research-brain"
    old.parent.mkdir(parents=True)
    old.write_text("old", encoding="utf-8")
    command = release.home_ / ".local" / "bin" / "research-brain"
    command.parent.mkdir(parents=True)
    command.symlink_to(old)
    r = release.run()
    assert r.returncode == 0, r.stderr
    assert not command.is_symlink() and "shim.py" in command.read_text(encoding="utf-8") and old.read_text(encoding="utf-8") == "old"
