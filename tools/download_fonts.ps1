$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$fontDir = Join-Path $repo "backend\wasp\web\static\fonts"
New-Item -ItemType Directory -Force $fontDir | Out-Null

$downloads = @(
  @{
    Url = "https://raw.githubusercontent.com/google/fonts/main/ofl/sairastencilone/SairaStencilOne-Regular.ttf"
    Name = "SairaStencilOne-Regular.ttf"
    Family = "sairastencilone"
    Pattern = "^SairaStencilOne-Regular\.ttf$"
  },
  @{
    Url = "https://raw.githubusercontent.com/google/fonts/main/ofl/saira/Saira%5Bwdth,wght%5D.ttf"
    Name = "Saira-Variable.ttf"
    Family = "saira"
    Pattern = "^Saira\[.*\]\.ttf$"
  },
  @{
    Url = "https://raw.githubusercontent.com/google/fonts/main/ofl/saira/OFL.txt"
    Name = "OFL.txt"
    Family = "saira"
    Pattern = "^OFL\.txt$"
  }
)

foreach ($download in $downloads) {
  $destination = Join-Path $fontDir $download.Name
  try {
    Invoke-WebRequest -Uri $download.Url -OutFile $destination -UseBasicParsing
  } catch {
    $status = $null
    if ($_.Exception.Response) {
      $status = [int]$_.Exception.Response.StatusCode
    }
    if ($status -ne 404) {
      throw
    }
    $api = "https://api.github.com/repos/google/fonts/contents/ofl/$($download.Family)"
    $contents = Invoke-RestMethod -Uri $api -Headers @{ "User-Agent" = "WASP-font-setup" }
    $match = $contents | Where-Object { $_.name -match $download.Pattern } | Select-Object -First 1
    if (-not $match) {
      throw "No matching font file found in google/fonts/ofl/$($download.Family)"
    }
    Invoke-WebRequest -Uri $match.download_url -OutFile $destination -UseBasicParsing
  }
}

Get-ChildItem -Path $fontDir -File | Select-Object Name, Length
