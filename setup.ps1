[CmdletBinding()]
param([switch]$SkipModels,[switch]$WithDevices)
$ErrorActionPreference = "Stop"
Push-Location $PSScriptRoot
function Assert-SetupResult {
    if ($LASTEXITCODE -ne 0) { throw "Setup command failed ($LASTEXITCODE)" }
}
try {
    if (!(Test-Path -LiteralPath .tools\uv.exe)) {
        $uv = (Get-Command uv.exe -CommandType Application -ErrorAction Stop).Source
    } else {
        $uv = Join-Path $PSScriptRoot ".tools\uv.exe"
    }
    if (!(Test-Path -LiteralPath .venv\Scripts\python.exe)) {
        & $uv venv --managed-python --python 3.12.16
        Assert-SetupResult
    }
    & $uv pip install --python .venv\Scripts\python.exe -r requirements.txt
    Assert-SetupResult
    .venv\Scripts\python.exe -I scripts\bundle.py
    Assert-SetupResult
    if (!$SkipModels) {
        .\mananbot.cmd download
        Assert-SetupResult
    }
    if ($WithDevices) { .\scripts\install-devices.ps1 -WithUno }
    Write-Host 'Ready. Start with .\mananbot.cmd gui'
} finally { Pop-Location }
