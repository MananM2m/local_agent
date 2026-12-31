[CmdletBinding()]
param([switch]$WithUno)

$ErrorActionPreference = "Stop"
$tools = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.tools"))
New-Item -ItemType Directory -Force $tools | Out-Null

function Install-DeviceArchive($name, $url, $sha, $target) {
    $archive = Join-Path $tools "$name.zip"
    if (!(Test-Path -LiteralPath $archive)) {
        curl.exe --fail --location --silent --show-error --proto '=https' --retry 2 $url -o $archive
        if ($LASTEXITCODE) {
            Remove-Item -ErrorAction SilentlyContinue -LiteralPath $archive
            throw "Failed downloading $name"
        }
    }
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $sha) {
        throw "SHA256 mismatch for $archive"
    }
    Expand-Archive -LiteralPath $archive -DestinationPath $target -Force
    Remove-Item -LiteralPath $archive
}

# Google Android SDK repository manifest and Arduino CLI GitHub release checksums.
Install-DeviceArchive "pt" "https://dl.google.com/android/repository/platform-tools_r37.0.3-win.zip" "89d108360a3bf2924d3bea837239edaccc22fd6ff5befd3787c4348a9fe4f09d" $tools
Install-DeviceArchive "arduino" "https://github.com/arduino/arduino-cli/releases/download/v1.6.1/arduino-cli_1.6.1_Windows_64bit.zip" "af2575009a30a0e7963985322857c8ec2439f8ed026c06f293219ee314f99d87" (Join-Path $tools "arduino")
Install-DeviceArchive "esp" "https://github.com/espressif/esptool/releases/download/v5.7.0/esptool-v5.7.0-windows-amd64.zip" "c97911246149141eab535b3a6dd5367cd3c16ba17098bce27ac6af780708c9e9" (Join-Path $tools "esp")
& "$tools\esp\esptool-windows-amd64\esptool.exe" version
if ($LASTEXITCODE) { throw "esptool startup failed" }
& "$tools\platform-tools\adb.exe" version
if ($LASTEXITCODE) { throw "ADB startup failed" }
& "$tools\platform-tools\fastboot.exe" --version
if ($LASTEXITCODE) { throw "Fastboot startup failed" }
& "$tools\arduino\arduino-cli.exe" version
if ($LASTEXITCODE) { throw "Arduino CLI startup failed" }

if ($WithUno) {
    # Keep the board packages private to mananbot, independent of Arduino IDE.
    $env:ARDUINO_DIRECTORIES_DATA = "$tools\arduino\data"
    $env:ARDUINO_DIRECTORIES_USER = "$tools\arduino\user"
    $env:ARDUINO_DIRECTORIES_DOWNLOADS = "$tools\arduino\staging"
    & "$tools\arduino\arduino-cli.exe" core update-index
    if ($LASTEXITCODE) { throw "Board index download failed" }
    & "$tools\arduino\arduino-cli.exe" core install arduino:avr@1.8.6
    if ($LASTEXITCODE) { throw "AVR toolchain installation failed" }
}
