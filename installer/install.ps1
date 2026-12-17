<#
RockWizard installer: the heavy part. RockWizard-Setup.exe copies the app into -Dir, then runs this
(you can also run it by hand on a folder that already holds the app):

  powershell -ExecutionPolicy Bypass -File install.ps1 -Dir "D:\RockWizard" -Game yarg

It needs Windows 10 or 11 and an internet connection, and no admin rights. It can be stopped and run
again: each step leaves a marker in <Dir>\.install and is skipped next time. -DryRun lists the steps
without doing them. What it fetches (about 8 GB in all):
  Python 3.14, unless this PC already has one (then that one is used; otherwise from python.org, kept in <Dir>\python),
  PyTorch with CUDA 12.6 for an NVIDIA card, or the CPU build without one (download.pytorch.org),
  the app's Python packages at the exact versions it was built with (pypi.org),
  and the speech, Demucs and stem-separator models (OpenAI, Meta, GitHub), so the first chart is quick.
#>
param(
  [Parameter(Mandatory = $true)][string]$Dir,
  [ValidateSet('yarg', 'clonehero', 'both', 'none')][string]$Game = 'none',
  [switch]$Cpu,            # use the CPU build of PyTorch even with an NVIDIA card
  [switch]$SkipModels,     # don't download the big models now (the app fetches them when first needed)
  [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is many times faster without its progress bar
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$PyVer = '3.14.7'
$PyUrl = "https://www.python.org/ftp/python/$PyVer/python-$PyVer-amd64.exe"
$TorchPins = @('torch==2.14.1', 'torchaudio==2.11.0')
$NeedGB = 12

$Dir = [IO.Path]::GetFullPath($Dir)
$Marks = Join-Path $Dir '.install'
$Py = Join-Path $Dir 'python\python.exe'
$VenvPy = Join-Path $Dir '.venv\Scripts\python.exe'
$SepPy = Join-Path $Dir 'tools\sepenv\Scripts\python.exe'
$Total = 6
$script:n = 0

function Step($text) { $script:n++; Write-Host ""; Write-Host "[$script:n/$Total] $text" -ForegroundColor Cyan }
function Done($name) { if (-not $DryRun) { New-Item -ItemType Directory -Force $Marks | Out-Null; Set-Content (Join-Path $Marks $name) (Get-Date -Format s) } }
function Have($name) { Test-Path (Join-Path $Marks $name) }
function Run($what, [scriptblock]$do) {
  if ($DryRun) { Write-Host "  would: $what"; return }
  Write-Host "  $what"
  & $do
  if ($LASTEXITCODE -ne 0) { throw "That step failed (exit code $LASTEXITCODE): $what" }
}

# ---- 0. checks ----
if (-not $DryRun) {   # a log next to the app, for when something goes wrong
  New-Item -ItemType Directory -Force (Join-Path $Dir 'logs') | Out-Null
  try { Start-Transcript -Path (Join-Path $Dir 'logs\install.log') -Append | Out-Null } catch { }
}
Write-Host "RockWizard installer" -ForegroundColor Green
Write-Host "Installing to: $Dir"
if (-not [Environment]::Is64BitOperatingSystem) { throw "RockWizard needs 64-bit Windows." }
if ([Environment]::OSVersion.Version.Major -lt 10) { throw "RockWizard needs Windows 10 or 11." }
if (-not (Test-Path (Join-Path $Dir 'chc\server.py'))) { throw "The app's files aren't in $Dir (chc\server.py is missing)." }
$drive = (Split-Path $Dir -Qualifier).TrimEnd(':')
$freeGB = [math]::Round((Get-PSDrive -Name $drive).Free / 1GB, 1)
Write-Host "Free space on ${drive}: $freeGB GB (needs about $NeedGB GB)"
if ($freeGB -lt $NeedGB -and -not $DryRun) { throw "Not enough free space on ${drive}: $freeGB GB free, about $NeedGB GB needed. Pick another folder or drive." }

# an NVIDIA card makes charting minutes, not hours; the CUDA 12.6 build of PyTorch needs driver 560 or newer
$gpuName = ''; $driver = 0
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
  try {
    $line = (& nvidia-smi --query-gpu=name,driver_version --format=csv,noheader | Select-Object -First 1)
    if ($line) { $gpuName = ($line -split ',')[0].Trim(); $driver = [int](($line -split ',')[1].Trim().Split('.')[0]) }
  } catch { }
}
$useGpu = ($gpuName -ne '') -and (-not $Cpu)
if ($useGpu) {
  Write-Host "Graphics card: $gpuName (driver $driver)" -ForegroundColor Green
  if ($driver -lt 560) { Write-Warning "Your NVIDIA driver ($driver) is older than 560, so RockWizard can't use the card yet. Update it from nvidia.com/drivers. Installing anyway." }
} else {
  Write-Warning "No NVIDIA graphics card found (or -Cpu was used). RockWizard will work, but charting a song will take much longer on the processor."
}
$torchIndex = if ($useGpu) { 'https://download.pytorch.org/whl/cu126' } else { 'https://download.pytorch.org/whl/cpu' }

# A working Python 3.14 that Windows already knows about. Never run Python's own installer over one: it is
# the same install to Windows, so it MOVES or removes the existing copy (this broke a real PC during testing).
function Find-Python314 {
  foreach ($k in 'HKCU:\Software\Python\PythonCore\3.14\InstallPath', 'HKLM:\Software\Python\PythonCore\3.14\InstallPath',
                 'HKLM:\Software\WOW6432Node\Python\PythonCore\3.14\InstallPath') {
    $v = Get-ItemProperty $k -ErrorAction SilentlyContinue
    if ($v -and $v.ExecutablePath -and (Test-Path $v.ExecutablePath)) {
      try { if ((& $v.ExecutablePath --version) -match '^Python 3\.14\.') { return $v.ExecutablePath } } catch { }
    }
  }
  return $null
}
function Python314Registered {   # registered, but its files are gone: a broken install that Python's installer would "repair" over
  foreach ($k in 'HKCU:\Software\Python\PythonCore\3.14\InstallPath', 'HKLM:\Software\Python\PythonCore\3.14\InstallPath',
                 'HKLM:\Software\WOW6432Node\Python\PythonCore\3.14\InstallPath') { if (Test-Path $k) { return $true } }
  return $false
}

# ---- 1. Python ----
Step "Python 3.14"
$found = Find-Python314
if ($found) { $Py = $found; Write-Host "  Using the Python 3.14 already on this PC: $found" }
if (Have 'python.ok') { Write-Host "  already done" }
elseif (-not $found -and (Python314Registered)) {
  throw "Windows lists a Python 3.14 that is missing or broken. Repair or uninstall it in Settings > Apps, then run this again. (Installing over it could remove it.)"
}
else {
  if ($found) { Write-Host "  no download needed" }
  else {
  Run "download $PyUrl (about 28 MB)" {
    $exe = Join-Path $env:TEMP "python-$PyVer-amd64.exe"
    Invoke-WebRequest -Uri $PyUrl -OutFile $exe -UseBasicParsing
    $global:LASTEXITCODE = 0
  }
  Run "install it to $Dir\python" {
    $exe = Join-Path $env:TEMP "python-$PyVer-amd64.exe"
    $p = Start-Process -FilePath $exe -ArgumentList @('/quiet', 'InstallAllUsers=0', "TargetDir=$Dir\python", 'PrependPath=0', 'Include_launcher=0',
        'Include_test=0', 'Include_doc=0', 'Shortcuts=0', 'AssociateFiles=0') -Wait -PassThru
    $global:LASTEXITCODE = $p.ExitCode
  }
  if (-not $DryRun -and -not (Test-Path $Py)) { throw "Python didn't install to $Dir\python." }
  }
  Run "make the app's environment ($Dir\.venv)" { & $Py -m venv (Join-Path $Dir '.venv') }
  Done 'python.ok'
}
if (-not (Test-Path $Py) -and (Test-Path $VenvPy)) { $Py = $VenvPy }   # a re-run: the second environment is made from the first's Python

# ---- 2. PyTorch ----
Step ("PyTorch, " + $(if ($useGpu) { "with NVIDIA CUDA (about 2.7 GB)" } else { "processor-only build (about 0.3 GB)" }))
if (Have 'torch.ok') { Write-Host "  already done" }
else {
  Run "pip install $($TorchPins -join ' ') from $torchIndex" { & $VenvPy -m pip install --upgrade pip; & $VenvPy -m pip install @TorchPins --index-url $torchIndex }
  Done 'torch.ok'
}

# ---- 3. the app's packages ----
Step "The app's Python packages"
if (Have 'deps.ok') { Write-Host "  already done" }
else {
  $lock = Join-Path $Dir 'installer\requirements.lock.txt'
  Run "pip install -r requirements.lock.txt" { & $VenvPy -m pip install -r $lock }
  Run "basic-pitch (its model file only)" { & $VenvPy -m pip install --no-deps basic-pitch==0.4.0 }
  Done 'deps.ok'
}

# ---- 4. the stem separator's own environment ----
Step "The stem separator's environment"
if (Have 'sep.ok') { Write-Host "  already done" }
else {
  # a second venv that borrows the main one's packages (for torch) through a .pth file; the versions below
  # matter: with a newer rotary-embedding-torch the separator runs without error but gives near-silent stems
  Run "make tools\sepenv" { & $Py -m venv (Join-Path $Dir 'tools\sepenv') }
  if (-not $DryRun) {
    $site = Join-Path $Dir 'tools\sepenv\Lib\site-packages'
    Set-Content -Path (Join-Path $site '_main_env.pth') -Value (Join-Path $Dir '.venv\Lib\site-packages') -Encoding ascii
  }
  $sepPins = @('audio-separator==0.48.0', 'audioread==3.1.0', 'ml-collections==1.1.0', 'pydub==0.25.1', 'rotary-embedding-torch==0.6.5',
               'beartype==0.23.1', 'absl-py==2.5.1', 'audioop-lts==0.2.2', 'standard-aifc==3.13.0', 'standard-chunk==3.13.0', 'standard-sunau==3.13.0')
  Run "pip install --no-deps (the separator and what it needs)" { & $SepPy -m pip install --no-deps @sepPins }
  Done 'sep.ok'
}

# ---- 5. the big models ----
Step "Speech, Demucs and separator models (about 3 GB)"
if ($SkipModels) { Write-Host "  skipped: the app downloads each one the first time it needs it" }
elseif (Have 'models.ok') { Write-Host "  already done" }
else {
  Push-Location $Dir
  try {
    try { Run "speech model and Demucs" { & $VenvPy tools\prefetch.py main }; Run "stem separator" { & $SepPy tools\prefetch.py sep }; Done 'models.ok' }
    catch { Write-Warning "A model didn't download ($($_.Exception.Message)). That's fine: the app fetches it when it first needs it." }
  } finally { Pop-Location }
}

# ---- 6. your game and folders ----
Step "Finding your game and making the song folders"
Push-Location $Dir
try { Run "tools\first_run.py --game $Game" { & $VenvPy tools\first_run.py --game $Game } } finally { Pop-Location }

Write-Host ""
Write-Host "RockWizard is installed." -ForegroundColor Green
if ($DryRun) { Write-Host "(That was a dry run: nothing was changed.)" } else { try { Stop-Transcript | Out-Null } catch { } }
