# Install (or update) Elakku with one line on Windows, then start it and open it in the browser.
# In PowerShell (Start menu -> type PowerShell -> open it), paste:
#
#   irm https://raw.githubusercontent.com/Yusufi8/elakku-app/main/install/install.ps1 | iex
#
# It downloads the newest release from GitHub into your user folder (Elakku-app; your data stays in Elakku), adds an
# "Elakku" shortcut to the desktop and the Start menu, and runs the double-click launcher, which gets Python if needed.
# Nothing needs admin rights.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # much faster downloads
$Repo = if ($env:ELAKKU_REPO) { $env:ELAKKU_REPO } else { 'Yusufi8/elakku-app' }
$Dest = if ($env:ELAKKU_APP_DIR) { $env:ELAKKU_APP_DIR } else { Join-Path $HOME 'Elakku-app' }

function Get-LatestTag {
  # The release page sends you on to /releases/tag/vX.Y.Z. That isn't GitHub's API, so there's no hourly limit (the
  # API allows 60 an hour per address without signing in). The API stays as the fallback.
  try {
    $r = Invoke-WebRequest "https://github.com/$Repo/releases/latest" -UseBasicParsing
    $uri = if ($r.BaseResponse.ResponseUri) { $r.BaseResponse.ResponseUri } else { $r.BaseResponse.RequestMessage.RequestUri }
    if ("$uri" -match '/releases/tag/([^/?#]+)$') { return $Matches[1] }
  } catch { }
  try {
    return (Invoke-RestMethod "https://api.github.com/repos/$Repo/releases/latest" -Headers @{ 'User-Agent' = 'elakku-installer' }).tag_name
  } catch { return '' }
}

Write-Host "Elakku: getting the newest version from github.com/$Repo ..."
$tag = Get-LatestTag
if (-not $tag) { Write-Host "Couldn't find a release. Check the internet connection and try again."; exit 1 }
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("elakku-" + [Guid]::NewGuid())
New-Item -ItemType Directory -Path $tmp | Out-Null
try {
  $zip = Join-Path $tmp 'elakku.zip'
  Invoke-WebRequest "https://github.com/$Repo/releases/download/$tag/Elakku-$($tag.TrimStart('v')).zip" -OutFile $zip -UseBasicParsing
  Expand-Archive $zip -DestinationPath (Join-Path $tmp 'x') -Force
  $src = Get-ChildItem (Join-Path $tmp 'x') -Directory | Select-Object -First 1
  New-Item -ItemType Directory -Force -Path $Dest | Out-Null
  Copy-Item (Join-Path $src.FullName '*') $Dest -Recurse -Force   # an update keeps .venv and tools already there
  Get-ChildItem $Dest -Recurse -File | Unblock-File               # files from the internet: no SmartScreen prompt per file
} finally { Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue }
Write-Host "Installed $tag in $Dest."

$launcher = Join-Path $Dest 'Elakku-Windows.cmd'
if ($env:ELAKKU_NO_SHORTCUT -ne '1') {
$shell = New-Object -ComObject WScript.Shell
foreach ($folder in @([Environment]::GetFolderPath('Desktop'), (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'))) {
  if ($folder -and (Test-Path $folder)) {
    $link = $shell.CreateShortcut((Join-Path $folder 'Elakku.lnk'))
    $link.TargetPath = $launcher
    $link.WorkingDirectory = $Dest
    $link.Description = 'Your free job-search assistant'
    $link.Save()
  }
}
Write-Host "Added an Elakku shortcut to the desktop and the Start menu."
}
Write-Host "Starting Elakku (the first start takes a few minutes)..."
& $launcher
