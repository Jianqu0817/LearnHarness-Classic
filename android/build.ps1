# Run from PowerShell: .\build.ps1 [-DebugApk] [-Test]
[CmdletBinding()]
param([switch]$DebugApk, [switch]$Test)

$ErrorActionPreference = 'Stop'
$prior = @{}
function ProcessEnv([string]$Name, $Value) {
    $prior[$Name] = [Environment]::GetEnvironmentVariable($Name, 'Process')
    if ($null -eq $Value) { Remove-Item -LiteralPath "Env:$Name" -ErrorAction SilentlyContinue }
    else { [Environment]::SetEnvironmentVariable($Name, $Value, 'Process') }
}
Push-Location $PSScriptRoot
try {
    $tools = Join-Path $PSScriptRoot '.tools'
    if (Test-Path -LiteralPath "$tools\sdk\platforms\android-35") {
        ProcessEnv ANDROID_HOME "$tools\sdk"
        ProcessEnv ANDROID_SDK_ROOT "$tools\sdk"
        ProcessEnv ANDROID_USER_HOME "$tools\android-home"
        ProcessEnv ANDROID_SDK_HOME $null
        ProcessEnv GRADLE_USER_HOME "$tools\gradle-cache"
    }
    $gradle = '.\gradlew.bat'
    if (Test-Path -LiteralPath "$tools\gradle-8.10.2\bin\gradle.bat") {
        $gradle = "$tools\gradle-8.10.2\bin\gradle.bat"
    }
    if (!(Test-Path -LiteralPath 'ui\node_modules\.bin\vite.cmd')) {
        npm.cmd --prefix ui ci --no-fund --no-audit
        if ($LASTEXITCODE) { throw 'npm ci failed.' }
    }
    $variant = if ($DebugApk) { 'debug' } else { 'preview' }
    $tasks = @(":app:assemble$($variant.Substring(0,1).ToUpper())$($variant.Substring(1))")
    if ($Test) {
        npm.cmd --prefix ui test
        if ($LASTEXITCODE) { throw 'Classroom tests failed.' }
        $tasks += ':app:testDebugUnitTest'
    }
    & $gradle @tasks --console plain
    if ($LASTEXITCODE) { throw 'Android build failed.' }
    $apk = "app\build\outputs\apk\$variant\app-$variant.apk"
    $metadata = Get-Content "app\build\outputs\apk\$variant\output-metadata.json" -Raw | ConvertFrom-Json
    $output = Join-Path $PSScriptRoot "dist\LearnHarness-Android-$($metadata.elements[0].versionName).apk"
    New-Item -ItemType Directory -Force -Path 'dist' | Out-Null
    Copy-Item -LiteralPath $apk -Destination $output
    Write-Host "APK: $output"
} finally {
    foreach ($name in $prior.Keys) {
        if ($null -eq $prior[$name]) { Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue }
        else { [Environment]::SetEnvironmentVariable($name, $prior[$name], 'Process') }
    }
    Pop-Location
}
