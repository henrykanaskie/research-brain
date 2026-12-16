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

3. The workflow runs the full test suite on Linux, Windows and macOS, and drives the installed app on Windows
   (`tests/windows_installed.py`, on Windows Server (Intel/AMD) and Windows 11 (Arm): installed by `install.ps1`, opened from its Start menu entry, under an ordinary user
   folder and one the code page can't spell) (pushes to a branch test on Linux only, to save
   Actions minutes: on a private repository Windows minutes count double and macOS ten times), checks the tag matches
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

For admins, `research-brain update` installs the newest release from GitHub (it needs a `GITHUB_TOKEN`
or the `gh` command signed in while the repository is private), or from a folder of release files with
`research-brain update --source <folder>`; `--to X.Y.Z` installs a specific version.

## Installers

`install.sh` / `install.ps1` get uv if it's missing (`RB_NO_UV=1` skips that): one exact version, written in both
scripts with the SHA-256 of its installer script, which is checked before it is run (to move to a newer uv, change the
version and the hash in both, from the `uv-installer.sh` and `uv-installer.ps1` of that uv release). In a release
folder they check the wheel and `constraints.txt` against the SHA-256 values in `latest.json` first. Then they install with
`uv tool install --python 3.12`: 3.12 is what the pins in `constraints.txt` are built and tested for, and
uv downloads it if the computer doesn't have it. Without uv they fall back to pipx, then to a private
virtualenv, and only apply the pins on Python 3.12 or newer, since older Pythons have no wheels for them
(the first Python 3.10 on the PATH would otherwise mean compiling numpy from source).
`research-brain update` reinstalls with whichever of these installed it; on Windows it finishes in a new
window, because the running `research-brain.exe` can't replace itself.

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
only then stops research brain. `src/research_brain/update_run.py` installs it and starts research brain again, run by the Python
underneath research brain's own. It waits for (and after 25 s ends) anything
still run from the folder being replaced, tries again when a file was in use, puts the old version back if the new one
doesn't run or doesn't answer within two minutes, and opens the window again if it was open (on a Mac the window stays
open and reloads). `update/updating.json` names
its process, so an update that died blocks nothing. `update/update.log` in the data folder says what happened, and
`window.log` what went wrong with the Windows window. A release is published only after `tests/windows_update.py` and
`tests/windows_speed.py` pass on Windows Server and Windows 11 (the windows-update job), and `tests/mac_update.py` on Apple Silicon and Intel
Macs (mac-update: it presses the button in the app's own window).

### An update that is cut short

The installer takes the installed version away before it puts the new one in, so an update cut off in the middle (the
power goes, the computer is shut down, an antivirus ends the installer) used to leave nothing that starts. Now, for an
install made with uv (what the installers make):

- Before the installer runs, the folder of the installed version is moved aside whole (one rename, to
  `research-brain-kept` beside uv's folder of tools) and stays there until the new version has started and answered.
  Putting it back is throwing away what is in its place and moving the folder back: no network, nothing reinstalled.
  The same is done when the new version doesn't install or doesn't start.
- A second small process (the guard) waits for the updating process. If that one goes before it has finished, the
  guard puts the kept version back and opens research brain, which says "The update to X was interrupted ... so
  research brain put Y back as it was".
- After a power cut nothing of the update runs. On Windows a RunOnce entry (there only while an update runs) does the
  same at the next sign-in; on a Mac the app does it when it is clicked (a line in the app's own script, added to an
  app made by an older version the first time the new version starts). A version that does start settles what nothing
  undid.
- `update/stage.json` says how far an update got. The tests end an update at a known stage: they write the stage's name
  to `update/hold` before pressing Update, and the updater waits there (`tests/windows_update.py`, `tests/mac_update.py`,
  `tests/test_update_cut_short.py`).

Not covered: `research-brain update` in a terminal (it runs the installer directly), pipx and private-virtualenv
installs (updated in place, as before), and Linux after a power cut (the guard covers an installer that was ended).
