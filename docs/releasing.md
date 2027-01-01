# Releasing and rolling out updates

Releases are versioned (`vX.Y.Z`, from `__version__` in `src/research_brain/__init__.py`) and published by
`.github/workflows/release.yml`. People can install and update from a shared folder, so nobody needs
access to the private GitHub repository.

## Publish a release

1. Bump `__version__` in `src/research_brain/__init__.py` (and `version` in `extension/manifest.json` if the extension
   changed). Use a new minor version when the library format changes (`SCHEMA_VERSION` in
   `src/research_brain/migrate.py`).
2. Commit, then tag and push:

   ```bash
   git tag v3.0.0 && git push origin main v3.0.0
   ```

3. The workflow runs the full test suite on Linux, Windows and macOS, and installs on Windows with `install.ps1`, for an
   ordinary user folder and one the code page can't spell. (Pushes to a branch run the unit tests on Linux and Windows, and
   a short browser suite.) Nothing opens the installed app from its Start menu entry or presses Update there: run
   `tests/windows_installed.py` and `tests/windows_update.py` on a Windows computer for that. It checks the tag matches
   `__version__`, builds the wheel, installs it in a clean environment as a smoke test, and creates a
   GitHub release with:

   | File | What it is |
   | --- | --- |
   | `research_brain-X.Y.Z-py3-none-any.whl` | the app |
   | `latest.json` | the version, the wheel's file name, the notes and the SHA-256 of every other file here; what `research-brain update` reads |
   | `latest.json.sig` | the signature of `latest.json` (Ed25519); the app installs an update only when it is by a key it ships |
   | `install.sh`, `install.ps1` | the installers (they install the wheel `latest.json` names) |
   | `Install-research-brain.command`, `Install-research-brain.cmd` | double-click installers for macOS and Windows: they run the installer above, then open the app |
   | `constraints.txt` | the exact dependency versions the release was tested with |
   | `research_brain-X.Y.Z.tar.gz` | the source archive |

   The notes are the commit subjects since the previous tag, so write commit subjects for people.

## Roll it out

Upload `research-brain-installer-X.Y.Z.zip` to a shared folder (OneDrive, SharePoint, Google Drive, Box:
in the browser is fine) and tell people. It holds the installers (the Mac one with its executable bit kept: single
files downloaded in a browser lose it), the wheel, `latest.json` and `latest.json.sig`, `constraints.txt`, README.md and
`READ ME FIRST.txt`. People download it, unzip it and run the installer; running a newer one later updates them in
place. To go back, they run an older installer.

```bash
gh release download vX.Y.Z --pattern "research-brain-installer-*"
```

The installers copy the wheel to a temporary folder before installing, because shared-drive paths have spaces
("My Drive", "OneDrive - University") that uv would otherwise split.

**Library format changes.** A release that migrates the library is one-way: the old version refuses to
open a migrated library rather than damage it (a zip backup is made before every migration, in the
profile's `backups/`). Say so in the notes, and don't roll back past it.

**A lab update folder.** People who can't reach GitHub can update from a shared folder
(`research-brain update --source <folder>`). Copy the release's files into it as they are: the wheel,
`constraints.txt`, `latest.json` and `latest.json.sig` (unzipping the installer zip there does it). The app checks
the signature and the hashes of what is in the folder, so a file changed, replaced or left out there is refused, and
a folder without `latest.json.sig` is refused as unsigned. For files you built yourself there is an override, off by
default: `RB_ALLOW_UNSIGNED_UPDATES=1`, or `research-brain update --allow-unsigned on` on each computer.

## Updates

Once installed, people don't need a new zip. The app reads the latest release's `latest.json` from GitHub (the
repository is public, so no account is needed) each time it's opened and about every hour while it's
open (sooner again after a check that failed), and when there's a newer version an
**Update** button appears in the top bar. **Update now** downloads the wheel and `constraints.txt` into the
data folder's `update/`, starts a small installer on its own and quits; the installer waits for research brain to
stop, reinstalls with whatever installed it, and starts it again. The window stays open, says what's happening
and reloads on the new version, which says "Updated to X" (or shows what went wrong, with the end of
`update/update.log`). Settings › About shows the version, Check now and the same button. Details:
`src/research_brain/updates.py`, `src/research_brain/updates_api.py`, `static/updates.js`. So publishing a release is all it takes:
the zip is only for first installs.

The browser extension isn't updated this way (it's loaded unpacked): when it changes, say so in the notes.

For admins, `research-brain update` installs the newest release from GitHub, or from a folder of release files with
`research-brain update --source <folder>`; `--to X.Y.Z` installs a specific version.

## Installers

`install.sh` / `install.ps1` get uv if it's missing (`RB_NO_UV=1` skips that): one exact version, written in both
scripts with the SHA-256 of its installer script, which is checked before it is run (to move to a newer uv, change the
version and the hash in both, from the `uv-installer.sh` and `uv-installer.ps1` of that uv release). In a release
folder they check the wheel and `constraints.txt` against the SHA-256 values in `latest.json` first. Then they put the
version in a folder of its own under the data folder's `app/`, with a Python 3.12 environment for its packages
(`src/research_brain/slots.py`), and write the `research-brain` command to `~/.local/bin`. `install.sh` downloads uv with
curl or wget. Before anything is downloaded it looks whether files can be written and programs run in the home folder and the
data folder; both installers say so when the disk is full, whatever the program that failed called it. Without uv the installers use a Python 3.10 or newer that is there, and stop with what to install when
there is none that can make an environment. A copy from before 2.9 (`uv tool install`) is removed.

The command opens the copy it was made with, also when `RB_DATA_DIR` was given only to the installer (`app/bin/shim.py` knows
its own folder). `RB_DATA_DIR` set when it runs names another copy. There is one command for all copies of one person: the last
installed one's. The one it replaces is kept as `~/.local/bin/.research-brain.other`: one only, so with three copies the
installer says that the command will not go back to the oldest.

`research-brain uninstall` (`src/research_brain/uninstall.py`) takes all of that away again. What it may delete is a list
of names in `src/research_brain/uninstall_run.py`: a new kind of file in `app/` has to be added there. It writes no file, so it
works on a full disk. When there is another copy, the command goes back to it, and the app's entry stays.
The nightly backup runs the launcher of the copy that set it up (`app/bin/shim.py`), so it goes and stays with that one.

## The update signing key

Every release is signed so that the app can tell an update was published by this project (SECURITY.md, "Updates").

- **Where the key is.** The private key is the repository secret `UPDATE_SIGNING_KEY` (Settings, Secrets and
  variables, Actions), read only by the "Hash and sign latest.json" step of `release.yml`, and the owner's copy in
  `~/.config/research-brain-signing/update-signing-key.pem` (readable by the owner only). Keep a second copy
  somewhere safe and offline: GitHub never shows a secret again. It is never committed, and never needed on any
  computer that only installs.
- **What the workflow does.** `python scripts/sign_release.py dist` writes the SHA-256 of every file in `dist/` into
  `latest.json` and signs it into `latest.json.sig`; `python scripts/sign_release.py --verify dist` then checks the
  folder with the keys in `src/research_brain/update_keys.py`, the way the app will. A missing secret, or a secret that doesn't
  match a shipped key, fails the release before anything is published.
- **The public keys** are in `src/research_brain/update_keys.py`. The app accepts a release signed by any key in that list.

**Replacing the key** (planned, or because the old one may have leaked). Apps only learn a new key from an update
signed with a key they already accept, so it takes two releases:

1. Make the new key, outside the repository:
   `python scripts/sign_release.py --new-key ~/.config/research-brain-signing/update-signing-key-2.pem`
   It prints the public key.
2. Add that public key to `KEYS` in `src/research_brain/update_keys.py`, after the old one, and release. This release is still
   signed with the old key; everyone who installs it now accepts both.
3. Switch the secrets: `gh secret set UPDATE_SIGNING_KEY < update-signing-key-2.pem`, and keep the old key as
   `gh secret set UPDATE_SIGNING_KEY_OLD < update-signing-key.pem`. Releases now carry both signatures, so an app
   that skipped step 2's release (it knows only the old key) still updates, and gets the new key with it.
4. When nobody is left on a version from before step 2, remove the old key from `KEYS` and delete the
   `UPDATE_SIGNING_KEY_OLD` secret. From that release on, nothing signed with the old key is accepted.

If the old key leaked, do steps 1 to 3 at once and step 4 in the very next release: until an app has a version
without the old key, whoever holds it can still sign an update for that app (they would also have to put it
where the app looks: GitHub's release, or your update folder). An app that never got step 2's release and only knows
a removed key refuses every later update and says so; it is updated by running a newer installer.

**If the key is lost** (no secret, no copy): nothing can be signed that installed apps accept. Make a new key, ship it
in `KEYS`, and tell people to run the new installer once.

**Testing.** `tests/fake_releases.py` signs its made-up releases with a key of the tests' own (`tests/signing.py`)
and writes that key into the builds it makes, which is why the update jobs in CI can update between them. The app
as released holds only the keys in `src/research_brain/update_keys.py` (`tests/test_update_signing.py` checks).

## Signing the app itself (not done)

There are no native app bundles, so there's nothing to sign or notarize: people run an installer script
and a Python command. A double-click app (PyApp or Briefcase) would need an Apple Developer ID and a
Windows code-signing service to avoid Gatekeeper and SmartScreen warnings. Worth it only for people who
won't use a terminal.

## How updating from the app works

`POST /api/update/install` (the Update button) downloads the release, tries it out beside the installed one with uv, and
only then switches to it: each version is a folder of its own (`app/versions/`), its packages are in `app/runtimes/`
(shared by versions with the same `constraints.txt`), and `app/current.json` names the one that runs
(`src/research_brain/slots.py`). `src/research_brain/update_run.py`, run by the Python underneath research brain's own,
waits for the old version to stop (and ends what is left of it), starts the new one, and points `current.json` back at
the old one, and starts that, if the new one doesn't answer within 30 seconds. `update/updating.json` names
its process, so an update that died blocks nothing. `update/update.log` in the data folder says what happened, and
`window.log` what went wrong with the Windows window. A release is published only after the slot install (`slot-install-smoke`) and the Windows
installer (`windows-installer`) jobs pass; `tests/windows_update.py`, `tests/windows_speed.py` and `tests/mac_update.py`
press the button on a real computer and are not part of CI.

### An update that is cut short

Nothing of the installed version is moved or changed, so an update cut off while it downloads, unpacks or installs
packages leaves the old version as it was, and the next try starts again. `current.json` is replaced in one step, last.
Everything else the switch needs is written before it, so a disk that fills up on the way changes nothing either.

If the computer goes off after that and before the new version has answered, the new version (which passed its startup
check) is the one that starts next. `app/back.json`, written before the switch, names the version that ran before, and is
deleted as soon as the new one is up. As long as it is there and the new version stops at its start, that start goes back:
`back.json` takes the place of `current.json` (a rename, which a full disk doesn't stop) and the version before is started.
A version that started once is never gone back from by itself.

The startup check compiles the new version's Python files and reads them back, and loads its server on an empty library in a
temporary folder. Installing a version that is there already compares every file with the release and replaces a version
that was damaged. On macOS and Linux everything, and on Windows the app's own files, are flushed to the disk before the switch.
