param([switch]$DarkOnly)

$edgePaths = @(
  "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
  "C:\Program Files\Microsoft\Edge\Application\msedge.exe"
)
$edge = $edgePaths | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $edge) { throw "Microsoft Edge executable not found" }
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$logDir = Join-Path $repo "data\logs"
New-Item -ItemType Directory -Force $logDir | Out-Null
$profileDir = Join-Path $env:TEMP "wasp-edge-shot"

function Shot([string]$Name, [string]$Url, [int]$W, [int]$H) {
  $png = Join-Path $logDir "$Name.png"
  $log = Join-Path $logDir "$Name.console.log"
  if (Test-Path $png) { Remove-Item $png }
  $argList = @("--headless=new", "--disable-gpu", "--hide-scrollbars", "--user-data-dir=$profileDir",
    "--window-size=$W,$H", "--virtual-time-budget=8000", "--enable-logging=stderr", "--v=0", "--screenshot=$png", $Url)
  $p = Start-Process -FilePath $edge -ArgumentList $argList -PassThru -WindowStyle Hidden -RedirectStandardError $log
  if (-not $p.WaitForExit(60000)) {
    Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
    Write-Host "TIMEOUT $Name"
    return $false
  }
  $made = Test-Path $png
  Write-Host ("{0}: {1}" -f $Name, $made)
  return $made
}

$shots = @(
  @("ui_dark_1600", "http://127.0.0.1:5000/", 1600, 900),
  @("ui_dark_1600_camera", "http://127.0.0.1:5000/?layout=camera", 1600, 900),
  @("ui_dark_1366", "http://127.0.0.1:5000/", 1366, 768),
  @("ui_classic_1600", "http://127.0.0.1:5000/classic", 1600, 900)
)
if (-not $DarkOnly) { $shots += ,@("ui_light_1600", "http://127.0.0.1:5000/?theme=site-light", 1600, 900) }
foreach ($s in $shots) {
  if (-not (Shot $s[0] $s[1] $s[2] $s[3])) {
    $sep = if ($s[1].Contains("?")) { "&" } else { "?" }
    [void](Shot ($s[0] + "_camoff") ($s[1] + $sep + "cam=off") $s[2] $s[3])
  }
}
