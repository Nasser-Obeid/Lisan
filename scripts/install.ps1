<#
.SYNOPSIS
    Lisan installer for Windows (Windows PowerShell 5.1 or PowerShell 7).

.DESCRIPTION
    Normally started by double-clicking install.bat in the Lisan folder.
    Safe to run again at any time: finished steps are detected and skipped.

    What it does:
      1. Finds Python 3.10, 3.11 or 3.12 (offers to install 3.12 with winget).
      2. Creates the .venv folder next to install.bat and upgrades pip.
      3. Installs Lisan: Full (PyTorch + local translation models) or Light.
      4. Makes sure ffmpeg is available (winget, or a portable copy in tools\ffmpeg\bin).
      5. Optionally installs Ollama and downloads the qwen3:8b translation model.
      6. Creates a "Lisan" shortcut on the Desktop and runs a system check.

.PARAMETER Mode
    "full" or "light" to skip the install-type question.

.PARAMETER Yes
    Accept the default answer to every question (unattended install).

.NOTES
    This file must stay pure ASCII: Windows PowerShell 5.1 reads BOM-less scripts in the
    system code page, so any non-ASCII character would be garbled.
#>
param(
    [string]$Mode = "",
    [switch]$Yes
)

# Native programs (pip, winget, nvidia-smi) write to stderr; with "Stop" Windows PowerShell 5.1
# turns that into terminating errors. We check $LASTEXITCODE ourselves instead.
$ErrorActionPreference = "Continue"
$ProgressPreference = "SilentlyContinue"   # Invoke-WebRequest is very slow with a progress bar in 5.1

$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root

$VenvDir = Join-Path $Root ".venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"
$Marker = Join-Path $VenvDir "lisan-install.txt"
$ToolsFfmpeg = Join-Path $Root "tools\ffmpeg\bin"
$TorchCuda = "https://download.pytorch.org/whl/cu128"
$TorchCpu = "https://download.pytorch.org/whl/cpu"
$OllamaModel = "qwen3:8b"
$Script:StepNo = 0
$Script:Warnings = @()

# ------------------------------------------------------------------ messages
function Write-Step([string]$Text) {
    $Script:StepNo++
    Write-Host ""
    Write-Host ("[" + $Script:StepNo + "] " + $Text) -ForegroundColor Cyan
}
function Write-Ok([string]$Text) { Write-Host ("    OK  " + $Text) -ForegroundColor Green }
function Write-Info([string]$Text) { Write-Host ("        " + $Text) }
function Write-Warn([string]$Text) {
    Write-Host ("    !   " + $Text) -ForegroundColor Yellow
    $Script:Warnings += $Text
}
function Stop-Install([string]$Text, [string[]]$Fix) {
    Write-Host ""
    Write-Host ("    X   " + $Text) -ForegroundColor Red
    if ($Fix) {
        Write-Host "        How to fix it:" -ForegroundColor Yellow
        foreach ($line in $Fix) { Write-Host ("          - " + $line) -ForegroundColor Yellow }
    }
    Write-Host ""
    Write-Host "        More help: docs\TROUBLESHOOTING.md" -ForegroundColor Yellow
    exit 1
}

function Read-YesNo([string]$Question, [bool]$Default) {
    if ($Default) { $hint = "[Y/n]" } else { $hint = "[y/N]" }
    if ($Yes) {
        Write-Host ("    ?   " + $Question + " " + $hint + " (automatic: default)")
        return $Default
    }
    while ($true) {
        $ans = Read-Host ("    ?   " + $Question + " " + $hint)
        if ($null -eq $ans) { return $Default }
        $ans = $ans.Trim().ToLower()
        if ($ans -eq "") { return $Default }
        if ($ans -eq "y" -or $ans -eq "yes") { return $true }
        if ($ans -eq "n" -or $ans -eq "no") { return $false }
        Write-Host "        Please type y or n, then press Enter."
    }
}

function Test-Command([string]$Name) {
    return [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

function Update-SessionPath {
    # Re-read PATH from the registry so programs installed by winget a moment ago are found.
    $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $user = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = $machine + ";" + $user
}

# Runs a Python interpreter and returns @(major, minor, is64bit, executable) or $null.
# The code passed to -c contains no quote characters on purpose (PowerShell 5.1 mangles them).
function Get-PythonInfo([string]$Exe, [string[]]$PreArgs) {
    $code = "import sys;print(sys.version_info[0]);print(sys.version_info[1]);print(sys.maxsize > 2**32);print(sys.executable)"
    try {
        $out = & $Exe @PreArgs -c $code 2>$null
    } catch {
        return $null
    }
    if ($LASTEXITCODE -ne 0 -or $null -eq $out) { return $null }
    $lines = @($out)
    if ($lines.Count -lt 4) { return $null }
    $major = 0; $minor = 0
    if (-not [int]::TryParse(([string]$lines[0]).Trim(), [ref]$major)) { return $null }
    if (-not [int]::TryParse(([string]$lines[1]).Trim(), [ref]$minor)) { return $null }
    return @($major, $minor, (([string]$lines[2]).Trim() -eq "True"), ([string]$lines[3]).Trim())
}

function Test-SupportedPython($Info) {
    if ($null -eq $Info) { return $false }
    return ($Info[0] -eq 3 -and $Info[1] -ge 10 -and $Info[1] -le 12 -and $Info[2])
}

# ------------------------------------------------------------------ banner
Write-Host ""
Write-Host "  ==============================================" -ForegroundColor Cyan
Write-Host "   Lisan installer - AI subtitles and translation" -ForegroundColor Cyan
Write-Host "  ==============================================" -ForegroundColor Cyan
Write-Host ("   Folder: " + $Root)
Write-Host "   You can run this installer again at any time; it skips finished steps."

if ($Root.Length -gt 150) {
    Write-Warn "The Lisan folder path is very long. If installing fails, move the folder to e.g. C:\Lisan."
}

# Files from a downloaded ZIP carry a 'downloaded from the internet' mark; remove it from our own
# scripts so double-clicking run.bat does not show a security prompt every time.
try {
    Get-ChildItem -LiteralPath $Root, (Join-Path $Root "scripts") -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Extension -eq ".bat" -or $_.Extension -eq ".ps1" } |
        Unblock-File -ErrorAction SilentlyContinue
} catch { }

# ------------------------------------------------------------------ 1. Python
Write-Step "Looking for Python 3.10 - 3.12"

$PyExe = $null
$PyInfo = $null

# Re-use an existing working .venv (idempotent re-runs).
if (Test-Path -LiteralPath $VenvPy) {
    $venvInfo = Get-PythonInfo $VenvPy @()
    if (Test-SupportedPython $venvInfo) {
        Write-Ok ("Existing environment .venv uses Python " + $venvInfo[0] + "." + $venvInfo[1] + " - keeping it.")
        $PyInfo = $venvInfo
    } else {
        Write-Warn "The existing .venv folder is broken or uses an unsupported Python. It will be rebuilt."
        Remove-Item -LiteralPath $VenvDir -Recurse -Force -ErrorAction SilentlyContinue
        if (Test-Path -LiteralPath $VenvDir) {
            Stop-Install "Could not delete the old .venv folder." @(
                "Close Lisan and any terminal windows that use it, then run install.bat again.",
                "Or delete the .venv folder by hand.")
        }
    }
}

if ($null -eq $PyInfo) {
    $candidates = @()
    if (Test-Command "py") {
        foreach ($v in @("3.12", "3.11", "3.10")) { $candidates += , @("py", ("-" + $v)) }
    }
    foreach ($n in @("python", "python3")) {
        if (Test-Command $n) { $candidates += , @($n) }
    }
    foreach ($c in $candidates) {
        $exe = $c[0]
        $pre = @()
        if ($c.Count -gt 1) { $pre = @($c[1..($c.Count - 1)]) }
        $info = Get-PythonInfo $exe $pre
        if ($null -eq $info) { continue }     # e.g. the Microsoft Store "python" stub, which does not run
        $label = "" + $info[0] + "." + $info[1]
        if (-not (Test-SupportedPython $info)) {
            if (-not $info[2]) {
                Write-Info ("Skipping 32-bit Python " + $label + " at " + $info[3])
            } else {
                Write-Info ("Skipping Python " + $label + " at " + $info[3] + " (Lisan needs 3.10, 3.11 or 3.12)")
            }
            continue
        }
        $PyExe = $info[3]
        $PyInfo = $info
        break
    }

    if ($null -eq $PyExe) {
        Write-Warn "No suitable Python (64-bit, version 3.10 to 3.12) was found."
        if (Test-Command "winget") {
            if (Read-YesNo "Install Python 3.12 now with winget (about 30 MB)?" $true) {
                & winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
                Write-Host ""
                Write-Host "    Python was installed (or winget reported a problem above)." -ForegroundColor Green
                Write-Host "    IMPORTANT: close this window and double-click install.bat again," -ForegroundColor Yellow
                Write-Host "    so Windows picks up the new Python." -ForegroundColor Yellow
                exit 2
            }
        }
        Stop-Install "Python 3.12 is required." @(
            "Download it from https://www.python.org/downloads/windows/ (Windows installer, 64-bit).",
            "In the installer, tick 'Add python.exe to PATH'.",
            "Then double-click install.bat again.")
    }
    Write-Ok ("Found Python " + $PyInfo[0] + "." + $PyInfo[1] + " at " + $PyExe)
}

# ------------------------------------------------------------------ 2. virtual environment
Write-Step "Preparing the private Python environment (.venv)"
if (-not (Test-Path -LiteralPath $VenvPy)) {
    & $PyExe -m venv $VenvDir
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $VenvPy)) {
        Stop-Install "Could not create the .venv folder." @(
            "Make sure the Lisan folder is not read-only (do not run it from inside the ZIP file: extract it first).",
            "Antivirus software sometimes blocks this; try again or add an exception for the Lisan folder.")
    }
    Write-Ok "Created .venv"
} else {
    Write-Ok ".venv already exists"
}

& $VenvPy -m pip install --upgrade pip --disable-pip-version-check --quiet
if ($LASTEXITCODE -ne 0) {
    Stop-Install "Could not update pip (the Python package installer)." @(
        "Check your internet connection (and proxy/VPN), then run install.bat again.")
}
Write-Ok "pip is up to date"

# ------------------------------------------------------------------ 3. GPU + install type
Write-Step "Checking your graphics card"
$HasNvidia = $false
if (Test-Command "nvidia-smi") {
    # Quoted: an unquoted a,b argument would be split into an array by PowerShell.
    $gpu = & nvidia-smi "--query-gpu=name,memory.total" "--format=csv,noheader" 2>$null
    if ($LASTEXITCODE -eq 0 -and $gpu) {
        $HasNvidia = $true
        foreach ($g in @($gpu)) { Write-Ok ("NVIDIA GPU: " + ([string]$g).Trim()) }
    }
}
if (-not $HasNvidia) {
    Write-Info "No NVIDIA GPU found (or its driver is not installed). Lisan will use the CPU for transcription."
    Write-Info "If you DO have an NVIDIA card, install the latest driver from nvidia.com first."
}

$Mode = $Mode.Trim().ToLower()
if ($Mode -ne "full" -and $Mode -ne "light") {
    if ($HasNvidia) { $defaultChoice = "1" } else { $defaultChoice = "2" }
    # On a re-run, default to the type chosen last time.
    if (Test-Path -LiteralPath $Marker) {
        $prev = Get-Content -LiteralPath $Marker -ErrorAction SilentlyContinue
        if ($prev -contains "type=full") { $defaultChoice = "1" }
        if ($prev -contains "type=light") { $defaultChoice = "2" }
    }
    Write-Host ""
    Write-Host "    Which kind of install do you want?" -ForegroundColor White
    Write-Host "      [1] Full  - recommended for NVIDIA GPU users. Local transcription AND local"
    Write-Host "                  translation models (Hugging Face, NLLB) with PyTorch. Download: about 4-5 GB."
    Write-Host "      [2] Light - local transcription, translation through Ollama or a cloud API."
    Write-Host "                  No PyTorch, much smaller download (about 0.3-1.5 GB)."
    if ($Yes) {
        $choice = $defaultChoice
    } else {
        while ($true) {
            $choice = Read-Host ("    ?   Type 1 or 2 and press Enter (Enter = " + $defaultChoice + ")")
            if ($null -eq $choice) { $choice = "" }
            $choice = $choice.Trim()
            if ($choice -eq "") { $choice = $defaultChoice }
            if ($choice -eq "1" -or $choice -eq "2") { break }
            Write-Host "        Please type 1 or 2."
        }
    }
    if ($choice -eq "1") { $Mode = "full" } else { $Mode = "light" }
}
Write-Ok ("Install type: " + $Mode)

# ------------------------------------------------------------------ 4. packages
Write-Step "Installing Lisan's Python packages (this can take a while the first time)"

if ($Mode -eq "full") {
    if ($HasNvidia) { $TorchIndex = $TorchCuda } else { $TorchIndex = $TorchCpu }
    $torchNow = & $VenvPy -c "import torch;print(torch.__version__);print(torch.version.cuda)" 2>$null
    $torchOk = ($LASTEXITCODE -eq 0 -and $torchNow)
    $forceTorch = $false
    if ($torchOk) {
        $tl = @($torchNow)
        $cudaVer = ""
        if ($tl.Count -ge 2) { $cudaVer = ([string]$tl[1]).Trim() }
        if ($HasNvidia -and ($cudaVer -eq "None" -or $cudaVer -eq "")) {
            Write-Warn "PyTorch is installed without GPU support; replacing it with the CUDA build."
            $forceTorch = $true
        } else {
            Write-Ok ("PyTorch " + ([string]$tl[0]).Trim() + " already installed")
        }
    }
    if (-not $torchOk -or $forceTorch) {
        if ($HasNvidia) {
            Write-Info "Downloading PyTorch with CUDA 12.8 (about 3 GB)..."
        } else {
            Write-Info "Downloading PyTorch for CPU (about 250 MB)..."
        }
        if ($forceTorch) {
            & $VenvPy -m pip install --upgrade --force-reinstall torch --index-url $TorchIndex
        } else {
            & $VenvPy -m pip install torch --index-url $TorchIndex
        }
        if ($LASTEXITCODE -ne 0) {
            Stop-Install "PyTorch could not be installed." @(
                "Check your internet connection and free disk space (about 10 GB is needed), then run install.bat again.",
                "Or choose the Light install [2], which does not need PyTorch.")
        }
        Write-Ok "PyTorch installed"
    }
    & $VenvPy -m pip install -r (Join-Path $Root "requirements-full.txt")
    if ($LASTEXITCODE -ne 0) {
        Stop-Install "Some packages could not be installed (see the messages above)." @(
            "Check your internet connection, then run install.bat again.",
            "If the error mentions a specific package, search docs\TROUBLESHOOTING.md for it.")
    }
} else {
    $pipArgs = @("-m", "pip", "install", "-r", (Join-Path $Root "requirements.txt"))
    if ($HasNvidia) {
        Write-Info "Adding the NVIDIA cuBLAS and cuDNN 9 libraries for GPU transcription (about 1 GB)..."
        $pipArgs += @("nvidia-cublas-cu12", "nvidia-cudnn-cu12==9.*")
    }
    & $VenvPy @pipArgs
    if ($LASTEXITCODE -ne 0) {
        Stop-Install "Some packages could not be installed (see the messages above)." @(
            "Check your internet connection, then run install.bat again.")
    }
}

# Register Lisan itself (gives the lisan-cli command inside .venv). No dependencies are touched.
& $VenvPy -m pip install --no-deps --quiet -e $Root
if ($LASTEXITCODE -ne 0) {
    Write-Warn "Could not register the lisan-cli command. The app still works through run.bat."
}

if ($HasNvidia) { $cudaLibs = "1" } else { $cudaLibs = "0" }
$markerText = "type=" + $Mode + "`r`nnvidia=" + $cudaLibs + "`r`n"
if ($Mode -eq "full") { $markerText += "torch_index=" + $TorchIndex + "`r`n" }
if ($Mode -eq "light" -and $HasNvidia) { $markerText += "cuda_libs=1`r`n" }
Set-Content -LiteralPath $Marker -Value $markerText -Encoding ASCII -NoNewline
Write-Ok "Python packages installed"

# ------------------------------------------------------------------ 5. ffmpeg
Write-Step "Checking ffmpeg (needed to read and write video)"

function Test-Ffmpeg {
    if ((Test-Path -LiteralPath (Join-Path $ToolsFfmpeg "ffmpeg.exe")) -and
        (Test-Path -LiteralPath (Join-Path $ToolsFfmpeg "ffprobe.exe"))) { return "tools" }
    if ((Test-Command "ffmpeg") -and (Test-Command "ffprobe")) { return "path" }
    return ""
}

$ff = Test-Ffmpeg
if ($ff -eq "") {
    if (Test-Command "winget") {
        Write-Info "Installing ffmpeg with winget..."
        & winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
        Update-SessionPath
        $ff = Test-Ffmpeg
    }
}
if ($ff -eq "") {
    Write-Info "Downloading a portable ffmpeg into tools\ffmpeg\bin (about 100 MB)..."
    $zip = Join-Path $env:TEMP "lisan-ffmpeg-essentials.zip"
    $tmpDir = Join-Path $env:TEMP "lisan-ffmpeg-extract"
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" -OutFile $zip -UseBasicParsing -ErrorAction Stop
        if (Test-Path -LiteralPath $tmpDir) { Remove-Item -LiteralPath $tmpDir -Recurse -Force -ErrorAction SilentlyContinue }
        Expand-Archive -LiteralPath $zip -DestinationPath $tmpDir -Force -ErrorAction Stop
        $exe = Get-ChildItem -LiteralPath $tmpDir -Recurse -Filter "ffmpeg.exe" -ErrorAction Stop | Select-Object -First 1
        if ($null -eq $exe) { throw "ffmpeg.exe was not found inside the downloaded ZIP." }
        New-Item -ItemType Directory -Path $ToolsFfmpeg -Force | Out-Null
        Copy-Item -Path (Join-Path $exe.DirectoryName "*.exe") -Destination $ToolsFfmpeg -Force -ErrorAction Stop
        $ff = Test-Ffmpeg
    } catch {
        Write-Warn ("ffmpeg download failed: " + $_.Exception.Message)
    } finally {
        Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $tmpDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}
if ($ff -eq "tools") {
    Write-Ok ("ffmpeg found in " + $ToolsFfmpeg)
} elseif ($ff -eq "path") {
    Write-Ok "ffmpeg found"
} else {
    Write-Warn "ffmpeg is still missing. Lisan cannot process videos without it."
    Write-Info "Fix: download https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip,"
    Write-Info ("     open it and copy ffmpeg.exe and ffprobe.exe from its bin folder into " + $ToolsFfmpeg)
}

# ------------------------------------------------------------------ 6. Ollama (optional)
Write-Step "Ollama (free app that runs translation models on your PC)"

function Get-OllamaExe {
    $cmd = Get-Command "ollama" -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $p = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
    if (Test-Path -LiteralPath $p) { return $p }
    return $null
}

function Test-OllamaServer {
    try {
        $r = Invoke-WebRequest -Uri "http://localhost:11434/api/version" -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
        return ($r.StatusCode -eq 200)
    } catch {
        return $false
    }
}

$OllamaExe = Get-OllamaExe
if ($null -eq $OllamaExe) {
    $wantOllama = Read-YesNo "Install Ollama now (about 1 GB)?" ($Mode -eq "light")
    if ($wantOllama) {
        if (Test-Command "winget") {
            & winget install -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements
            Update-SessionPath
            $OllamaExe = Get-OllamaExe
        }
        if ($null -eq $OllamaExe) {
            Write-Warn "Ollama could not be installed automatically. Get it from https://ollama.com/download"
        } else {
            Write-Ok "Ollama installed"
        }
    } else {
        Write-Info "Skipped. You can install it later from https://ollama.com/download"
    }
} else {
    Write-Ok "Ollama is already installed"
}

if ($null -ne $OllamaExe) {
    if (-not (Test-OllamaServer)) {
        Write-Info "Starting Ollama..."
        $app = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama app.exe"
        if (Test-Path -LiteralPath $app) {
            Start-Process -FilePath $app | Out-Null
        } else {
            Start-Process -FilePath $OllamaExe -ArgumentList "serve" -WindowStyle Hidden | Out-Null
        }
        for ($i = 0; $i -lt 20; $i++) {
            Start-Sleep -Seconds 1
            if (Test-OllamaServer) { break }
        }
    }
    if (Test-OllamaServer) {
        $list = & $OllamaExe list 2>$null
        $have = $false
        foreach ($l in @($list)) { if (([string]$l).StartsWith($OllamaModel + " ")) { $have = $true } }
        if ($have) {
            Write-Ok ("Translation model " + $OllamaModel + " is already downloaded")
        } elseif (Read-YesNo ("Download the recommended translation model " + $OllamaModel + " now (about 5.2 GB)?") $true) {
            & $OllamaExe pull $OllamaModel
            if ($LASTEXITCODE -eq 0) {
                Write-Ok ("Downloaded " + $OllamaModel)
            } else {
                Write-Warn ("Download failed. Later, open a terminal and run: ollama pull " + $OllamaModel)
            }
        } else {
            Write-Info ("Skipped. Later, run: ollama pull " + $OllamaModel)
        }
    } else {
        Write-Warn ("Ollama is installed but not running. Start it from the Start menu, then run: ollama pull " + $OllamaModel)
    }
}

# ------------------------------------------------------------------ 7. shortcut
Write-Step "Creating the Desktop shortcut"
try {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $shell = New-Object -ComObject WScript.Shell
    $lnk = $shell.CreateShortcut((Join-Path $desktop "Lisan.lnk"))
    $lnk.TargetPath = Join-Path $Root "run.bat"
    $lnk.WorkingDirectory = $Root
    $lnk.WindowStyle = 7          # start minimised: run.bat closes its console immediately anyway
    $lnk.Description = "Lisan - AI subtitles and translation"
    $ico = Join-Path $Root "assets\lisan.ico"
    if (Test-Path -LiteralPath $ico) { $lnk.IconLocation = $ico + ",0" }
    $lnk.Save()
    Write-Ok ("Shortcut 'Lisan' created on the Desktop (" + $desktop + ")")
} catch {
    Write-Warn ("Could not create the Desktop shortcut: " + $_.Exception.Message + " - you can start Lisan with run.bat.")
}

# ------------------------------------------------------------------ 8. system check
Write-Step "Checking that everything works"
& $VenvPy -m lisan cli --check
if ($LASTEXITCODE -ne 0) {
    Write-Warn "The system check reported a problem (see above). Lisan may still work; see docs\TROUBLESHOOTING.md."
}

Write-Host ""
Write-Host "  ==============================================" -ForegroundColor Green
Write-Host "   Lisan is installed." -ForegroundColor Green
Write-Host "   Start it with the 'Lisan' shortcut on your Desktop, or double-click run.bat." -ForegroundColor Green
Write-Host "   Your first video: QUICKSTART.md" -ForegroundColor Green
Write-Host "  ==============================================" -ForegroundColor Green
if ($Script:Warnings.Count -gt 0) {
    Write-Host ""
    Write-Host "   Things to look at:" -ForegroundColor Yellow
    foreach ($w in $Script:Warnings) { Write-Host ("    - " + $w) -ForegroundColor Yellow }
}
exit 0
