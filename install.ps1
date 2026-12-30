# Install or update research_brain on Windows into immutable side-by-side version slots under:
#   %APPDATA%\research_brain\app\
#
#   powershell -ExecutionPolicy Bypass -File .\install.ps1
#
# Your library lives in %APPDATA%\research_brain\profiles\ and is never touched.
# Options: $env:RB_EMBEDDINGS = "1" adds sentence-transformers; $env:RB_NO_UV = "1" skips uv.
$ErrorActionPreference = "Stop"

function Native([scriptblock]$Run) {
  $old = $ErrorActionPreference; $ErrorActionPreference = "Continue"
  try { & $Run } finally { $ErrorActionPreference = $old }
}
function Fail($Message) {
  Write-Host ""
  Write-Host "  $Message" -ForegroundColor Red
  Write-Host "  Your library wasn't touched. Running this installer again is always safe."
  exit 1
}

$UvVersion = "0.13.12"
$UvInstallerSha256 = "5780b29f89e4b28810b4b00e9f9d62767f069cccd1c5128f7a82675fff30c7cf"

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Src = $env:RB_SOURCE
if (-not $Src) {
  if (Test-Path (Join-Path $Here "latest.json")) { $Src = $Here }
  elseif ((Test-Path (Join-Path $Here "pyproject.toml")) -and (Test-Path (Join-Path $Here "src\research_brain"))) { $Src = $Here }
  else { Fail "Set RB_SOURCE to a research_brain wheel or release folder." }
}

$Constraints = ""
$Latest = $null
if ((Test-Path $Src -PathType Container) -and (Test-Path (Join-Path $Src "latest.json"))) {
  $UpdateSource = (Resolve-Path $Src).Path
  $Latest = Get-Content (Join-Path $UpdateSource "latest.json") -Raw | ConvertFrom-Json
  $WheelPath = Join-Path $UpdateSource $Latest.wheel
  if (-not (Test-Path $WheelPath)) { Fail "latest.json names $($Latest.wheel), which isn't there." }
  if ($Latest.sha256) {
    foreach ($Name in @([string]$Latest.wheel, "constraints.txt")) {
      $Want = $Latest.sha256.PSObject.Properties[$Name]
      $File = Join-Path $UpdateSource $Name
      if ($Want -and (Test-Path -LiteralPath $File) -and ((Get-FileHash -Algorithm SHA256 -LiteralPath $File).Hash -ne [string]$Want.Value)) {
        Fail "$Name in $UpdateSource does not match the SHA-256 in latest.json. Download the release again."
      }
    }
  }
  $Src = $WheelPath
  if (Test-Path (Join-Path $UpdateSource "constraints.txt")) { $Constraints = Join-Path $UpdateSource "constraints.txt" }
}
if (-not $Constraints -and (Test-Path (Join-Path $Here "constraints.txt"))) { $Constraints = Join-Path $Here "constraints.txt" }

function Add-UserPath($dir) {
  $cur = [Environment]::GetEnvironmentVariable("Path", "User")
  if (-not $cur) { $cur = "" }
  if (($cur -split ";") -notcontains $dir) {
    [Environment]::SetEnvironmentVariable("Path", ($cur.TrimEnd(";") + ";" + $dir).TrimStart(";"), "User")
    Write-Host "  Added $dir to your PATH. Open a new terminal to use research-brain there."
  }
  if (($env:Path -split ";") -notcontains $dir) { $env:Path = "$env:Path;$dir" }
}

# Bootstrap uv if missing
if (-not (Get-Command uv -ErrorAction SilentlyContinue) -and $env:RB_NO_UV -ne "1") {
  Write-Host "-> Installing uv $UvVersion (Astral's Python installer)"
  try {
    $UvPs1 = Join-Path ([System.IO.Path]::GetTempPath()) ("rb-uv-" + [System.Guid]::NewGuid().ToString("N").Substring(0, 8) + ".ps1")
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/astral-sh/uv/releases/download/$UvVersion/uv-installer.ps1" -OutFile $UvPs1
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $UvPs1).Hash -eq $UvInstallerSha256) {
      Native { powershell -ExecutionPolicy ByPass -NoProfile -File $UvPs1 2>&1 | Out-Null }
    }
    Remove-Item -LiteralPath $UvPs1 -Force -ErrorAction SilentlyContinue
    $UvBinDir = Join-Path $env:USERPROFILE ".local\bin"
    if (($env:Path -split ";") -notcontains $UvBinDir) { $env:Path = "$env:Path;$UvBinDir" }
  } catch { }
}

$Arch = (Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Environment").PROCESSOR_ARCHITECTURE
$UvPython = if ($Arch -eq "ARM64") { "cpython-3.12-windows-x86_64-none" } else { "3.12" }
$UvCmd = Get-Command uv -ErrorAction SilentlyContinue
$UvBin = if ($UvCmd) { $UvCmd.Source } else { "" }
$BootPy = ""
if ($UvBin) {
  Native { & $UvBin python install $UvPython 2>&1 | Out-Null }
  $WasEnc = [Console]::OutputEncoding
  try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch { }  # uv writes the path in UTF-8
  $BootPy = ((Native { & $UvBin python find $UvPython 2>$null }) -join "").Trim()
  try { [Console]::OutputEncoding = $WasEnc } catch { }
}
if (-not $BootPy) {
  foreach ($exe in @("python", "python3")) {
    $c = Get-Command $exe -ErrorAction SilentlyContinue
    if ($c) {
      Native { & $c.Source -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>$null }
      if ($LASTEXITCODE -eq 0) { $BootPy = $c.Source; break }
    }
  }
}
if (-not $BootPy) { Fail "Couldn't find Python 3.10+ or install uv. Connect to the internet and run this again." }

$RbTmp = Join-Path ([System.IO.Path]::GetTempPath()) ("rb-install-" + [System.Guid]::NewGuid().ToString("N").Substring(0, 8))
New-Item -ItemType Directory -Path $RbTmp -Force | Out-Null
try {
  $Wheel = $Src
  if ((Test-Path $Src -PathType Container) -and (Test-Path (Join-Path $Src "pyproject.toml"))) {
    Write-Host "-> Building wheel from $Src"
    if ($UvBin) { Native { & $UvBin build --wheel --out-dir $RbTmp $Src 2>&1 | Out-Null } }
    else { Native { & $BootPy -m build --wheel --outdir $RbTmp $Src 2>&1 | Out-Null } }
    if ($LASTEXITCODE -ne 0) { Fail "Couldn't build the wheel from $Src." }
    $Wheel = (Get-ChildItem $RbTmp -Filter "research_brain-*.whl" | Select-Object -First 1).FullName
  }
  if (-not (Test-Path $Wheel -PathType Leaf)) { Fail "Wheel not found: $Wheel" }

  Write-Host "-> Installing into side-by-side slot layout"
  $StageDir = Join-Path $RbTmp "unpacked"
  $BootScript = Join-Path $RbTmp "bootstrap.py"
  $PyCode = @'
import os, sys, zipfile
from pathlib import Path
wheel = Path(os.environ["RB_INST_WHEEL"])
stage = Path(os.environ["RB_INST_STAGE"])
cons = os.environ.get("RB_INST_CONS", "")
uv_bin = os.environ.get("RB_INST_UV", "")
uv_py = os.environ.get("RB_INST_UVPY", "3.12")
emb = os.environ.get("RB_INST_EMB", "0") == "1"
with zipfile.ZipFile(wheel, "r") as zf:
    zf.extractall(stage)
sys.path.insert(0, str(stage))
from research_brain import __version__, slots
cons_path = Path(cons) if cons and Path(cons).is_file() else None
try:
    staged = slots.stage_update(wheel, __version__, cons_path, uv_bin=uv_bin or None, uv_python=uv_py, embeddings=emb)
except slots.SlotError as e:
    sys.exit(f"  {e}")
slots.activate(staged["version"], staged["deps_hash"])
slots.write_shim()
slots.cleanup_old()
'@
  [System.IO.File]::WriteAllText($BootScript, $PyCode, [System.Text.Encoding]::ASCII)
  $env:RB_INST_WHEEL = $Wheel
  $env:RB_INST_STAGE = $StageDir
  $env:RB_INST_CONS = $Constraints
  $env:RB_INST_UV = $UvBin
  $env:RB_INST_UVPY = $UvPython
  $env:RB_INST_EMB = if ($env:RB_EMBEDDINGS -eq "1") { "1" } else { "0" }
  Native { & $BootPy $BootScript }
  if ($LASTEXITCODE -ne 0) { Fail "Installing didn't finish (what went wrong is above)." }
} finally {
  Remove-Item -LiteralPath $RbTmp -Recurse -Force -ErrorAction SilentlyContinue
}

$DataDir = if ($env:RB_DATA_DIR) { $env:RB_DATA_DIR } else { Join-Path $env:APPDATA "research_brain" }
$BinDir = Join-Path $env:USERPROFILE ".local\bin"
New-Item -ItemType Directory -Path $BinDir -Force | Out-Null
$CmdPath = Join-Path $BinDir "research-brain.cmd"
# versions before 2.9 were put there with `uv tool install`: that copy goes, or its research-brain.exe is run instead of this one
if ($UvBin) {
  $Tools = ((Native { & $UvBin tool dir 2>$null }) -join "").Trim()
  if ($Tools -and (Test-Path (Join-Path $Tools "research-brain"))) { Native { & $UvBin tool uninstall research-brain 2>&1 | Out-Null } }
}
$ShimPath = Join-Path $DataDir "app\bin\shim.py"
# (cmd.exe reads this file in the PC's own code page: a user name in other letters came out as ?, so these folders go in by name)
function ByVar($p) {
  foreach ($v in "APPDATA", "LOCALAPPDATA", "USERPROFILE") {
    $b = [Environment]::GetEnvironmentVariable($v)
    if ($b -and $p.StartsWith("$b\", [StringComparison]::OrdinalIgnoreCase)) { return "%$v%" + $p.Substring($b.Length) }
  }
  $p
}
$CmdBody = "@echo off`r`n`"$(ByVar $BootPy)`" `"$(ByVar $ShimPath)`" %*`r`n"
[System.IO.File]::WriteAllText($CmdPath, $CmdBody, [System.Text.Encoding]::ASCII)
Add-UserPath $BinDir

$Have = (Native { & $CmdPath --version 2>$null }) -join " "
Write-Host "-> Installed: $Have"
if ($Latest -and $Latest.version -and ($Have -notmatch [regex]::Escape([string]$Latest.version))) {
  Fail "This installer has version $($Latest.version), but $Have is installed."
}
Native { & $CmdPath install-app 2>&1 | ForEach-Object { Write-Host "  $_" } }
Write-Host "  Start it with: research-brain        (or 'research brain' in the Start menu)"
