param([switch]$DarkOnly)

$edgePaths = @(
  "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
  "C:\Program Files\Microsoft\Edge\Application\msedge.exe"
)
$edge = $edgePaths | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $edge) {
  throw "Microsoft Edge executable not found"
}
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$logDir = Join-Path $repo "data\logs"
New-Item -ItemType Directory -Force $logDir | Out-Null
& $edge "--headless=new" "--disable-gpu" "--window-size=1600,900" "--virtual-time-budget=6000" "--screenshot=$(Join-Path $logDir 'ui_dark_1600.png')" "http://127.0.0.1:5000/"
if (-not $DarkOnly) {
  & $edge "--headless=new" "--disable-gpu" "--window-size=1600,900" "--virtual-time-budget=6000" "--screenshot=$(Join-Path $logDir 'ui_light_1600.png')" "http://127.0.0.1:5000/?theme=site-light"
  & $edge "--headless=new" "--disable-gpu" "--window-size=1366,768" "--virtual-time-budget=6000" "--enable-logging=stderr" "--v=0" "--screenshot=$(Join-Path $logDir 'ui_dark_1366.png')" "http://127.0.0.1:5000/" 2> (Join-Path $logDir "edge_stderr.log")
}
