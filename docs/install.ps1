# PrintForge installer for Windows.
#
#   powershell -ExecutionPolicy ByPass -c "irm https://printforge.nathan-longhurst.com/install.ps1 | iex"
#
# Installs what PrintForge needs (uv, OpenSCAD, and cloudflared if you use
# ChatGPT), connects it to Claude Desktop, and on request puts a
# "PrintForge for ChatGPT" launcher on your Desktop. Asks before each install.
#
# Non-interactive: $env:PRINTFORGE_YES = "1", $env:PRINTFORGE_CHATGPT = "1" or "0".
# Testing: $env:PRINTFORGE_FROM = <path or spec> installs that instead of PyPI's printforge.

$ErrorActionPreference = "Stop"

function Step($text) { Write-Host ""; Write-Host "==> $text" -ForegroundColor White }
function Ok($text) { Write-Host "  OK  $text" -ForegroundColor Green }
function Say($text) { Write-Host $text }

function Ask($question, $default) {
    if ($env:PRINTFORGE_YES -eq "1" -or -not [Environment]::UserInteractive) { return $default }
    $hint = if ($default) { "Y/n" } else { "y/N" }
    $reply = Read-Host "$question [$hint]"
    if ([string]::IsNullOrWhiteSpace($reply)) { return $default }
    return $reply.Trim().ToLower().StartsWith("y")
}

function Refresh-Path {
    $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $user = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = "$env:USERPROFILE\.local\bin;$user;$machine"
}

function Have-Winget { return [bool](Get-Command winget -ErrorAction SilentlyContinue) }

function Winget-Install($id) {
    winget install --id $id --exact --silent --accept-source-agreements --accept-package-agreements
    Refresh-Path
}

Write-Host "PrintForge installer" -ForegroundColor White
Say "Lets Claude (and ChatGPT) design 3D-printable models on this computer."

# ---------------------------------------------------------------- uv
Step "1/4  uv (runs PrintForge)"
Refresh-Path
if (Get-Command uvx -ErrorAction SilentlyContinue) {
    Ok "uv is already installed"
} else {
    Say "Installing uv from astral.sh..."
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
    Refresh-Path
    if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw "uv did not install. See https://docs.astral.sh/uv/" }
    Ok "uv installed"
}
$uvx = (Get-Command uvx).Source

# ---------------------------------------------------------------- OpenSCAD
Step "2/4  OpenSCAD (builds the 3D models)"
$openscadPaths = @(
    "$env:ProgramFiles\OpenSCAD\openscad.com",
    "${env:ProgramFiles(x86)}\OpenSCAD\openscad.com",
    "$env:ProgramFiles\OpenSCAD (Nightly)\openscad.com",
    "${env:ProgramFiles(x86)}\OpenSCAD (Nightly)\openscad.com"
)
$haveOpenscad = (Get-Command openscad -ErrorAction SilentlyContinue) -or ($openscadPaths | Where-Object { Test-Path $_ })
$haveNightly = $openscadPaths | Where-Object { ($_ -like "*(Nightly)*") -and (Test-Path $_) }
if ($haveOpenscad -and -not $haveNightly -and (Have-Winget)) {
    Ok "OpenSCAD is already installed"
    if (Ask "Add the newer OpenSCAD too? It builds models much faster than the 2021 version." $true) {
        Winget-Install "OpenSCAD.OpenSCAD.Nightly"
    }
} elseif ($haveOpenscad) {
    Ok "OpenSCAD is already installed"
} elseif (Have-Winget) {
    if (Ask "Install OpenSCAD now?" $true) {
        # Nightly: the stable release is from 2021 and builds models far more slowly.
        Winget-Install "OpenSCAD.OpenSCAD.Nightly"
        if (-not ($openscadPaths | Where-Object { Test-Path $_ })) { Winget-Install "OpenSCAD.OpenSCAD" }
        if ($openscadPaths | Where-Object { Test-Path $_ }) {
            Ok "OpenSCAD installed"
        } else {
            Say "OpenSCAD did not install. Get it from https://openscad.org/downloads.html"
        }
    } else {
        Say "Skipped. Install it later from https://openscad.org/downloads.html"
    }
} else {
    Say "Please install OpenSCAD from https://openscad.org/downloads.html (opening it now),"
    Say "then run this installer again."
    Start-Process "https://openscad.org/downloads.html"
}

# ---------------------------------------------------------------- ChatGPT
Step "3/4  ChatGPT / claude.ai in the browser (optional)"
Say "Claude Desktop works without this. ChatGPT and claude.ai on the web need a"
Say "free Cloudflare tunnel (cloudflared) and a launcher you start when you use them."
$wantChatgpt = switch ($env:PRINTFORGE_CHATGPT) {
    "1" { $true }
    "0" { $false }
    default { Ask "Set up PrintForge for ChatGPT / claude.ai too?" $false }
}
$launcher = $null
if ($wantChatgpt) {
    $haveCloudflared = (Get-Command cloudflared -ErrorAction SilentlyContinue) -or
        (Test-Path "${env:ProgramFiles(x86)}\cloudflared\cloudflared.exe") -or
        (Test-Path "$env:ProgramFiles\cloudflared\cloudflared.exe")
    if ($haveCloudflared) {
        Ok "cloudflared is already installed"
    } elseif (Have-Winget) {
        Winget-Install "Cloudflare.cloudflared"
        Ok "cloudflared installed"
    } else {
        Say "Install cloudflared: https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/"
    }
    $desktop = [Environment]::GetFolderPath("Desktop")
    $launcher = Join-Path $desktop "PrintForge for ChatGPT.bat"
    $from = if ($env:PRINTFORGE_FROM) { "--from `"$env:PRINTFORGE_FROM`" " } else { "" }
    $lines = @(
        "@echo off",
        "title PrintForge for ChatGPT",
        "rem Starts PrintForge for ChatGPT / claude.ai. Keep this window open while you use it.",
        "`"$uvx`" ${from}printforge --http --tunnel",
        "pause"
    )
    Set-Content -Path $launcher -Value $lines -Encoding ASCII
    Ok "Added launcher: $launcher"
} else {
    Say "Skipped."
}

# ---------------------------------------------------------------- Claude
Step "4/4  Connect to Claude Desktop"
if ($env:PRINTFORGE_FROM) {
    & $uvx --from $env:PRINTFORGE_FROM printforge setup --yes
} else {
    & $uvx printforge@latest setup --yes
}

# ---------------------------------------------------------------- done
Write-Host ""
Write-Host "All done." -ForegroundColor White
Say ""
Say "Claude Desktop:  quit it completely (right-click its tray icon > Quit) and open it"
Say "                 again, then ask: `"Use PrintForge to design a wall hook for a 20 mm rail.`""
if ($launcher) {
    Say ""
    Say "ChatGPT:         double-click `"PrintForge for ChatGPT`" on your Desktop, wait for"
    Say "                 the link (it is copied for you), then add it in ChatGPT."
    Say "                 Steps: https://printforge.nathan-longhurst.com/#chatgpt"
}
Say ""
