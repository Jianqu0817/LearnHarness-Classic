# Export the standalone device-size preview without an SDK, Android storage or credentials.
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$version = (Get-Content "$PSScriptRoot/ui/package.json" -Raw | ConvertFrom-Json).version
$dest = Join-Path $PSScriptRoot "dist/LearnHarness-Android-UI-$version.zip"
New-Item -ItemType Directory -Path "$PSScriptRoot/dist" -Force | Out-Null
$root = "$repo/web/public/assets/personas/zhipu_xiaoz/langcore"
$rig = Get-Content -LiteralPath "$root/rig.json" -Raw | ConvertFrom-Json
$files = @(
    foreach ($file in 'README.md','index.html','package.json','package-lock.json','tsconfig.json','vite.config.ts','tools/assets.mjs') {
        Get-Item -LiteralPath "$PSScriptRoot/ui/$file"
    }
    foreach ($dir in 'src','dev','tests') {
        Get-ChildItem -LiteralPath "$PSScriptRoot/ui/$dir" -File -Recurse |
            Where-Object Extension -in '.ts','.tsx','.css','.mjs'
    }
    Get-Item "$repo/web/src/theme/langcoreAvatar.ts", "$repo/web/src/theme/live2dBridge.ts", "$repo/web/src/components/markdownMath.ts"
    Get-ChildItem -LiteralPath "$repo/web/src/theme/langcore-upstream" -File -Recurse -Filter '*.ts'
    Get-ChildItem -LiteralPath "$repo/web/public/assets/langcore-notices" -File
    foreach ($file in @('pack.json','rig.json','neutral.png','characters/nemuri/avatar.png') + $rig.parts.src) {
        Get-Item -LiteralPath "$root/$file"
    }
)
Add-Type -AssemblyName System.IO.Compression.FileSystem
$stream = [IO.File]::Create("$dest.partial")
try {
    $zip = [IO.Compression.ZipArchive]::new($stream, [IO.Compression.ZipArchiveMode]::Create)
    foreach ($file in ($files | Sort-Object FullName -Unique)) {
        $path = [IO.Path]::GetRelativePath($repo, $file.FullName).Replace('\','/')
        if ($path -notmatch '^(android/ui/|web/(public/assets|src)/)') { throw "Unexpected source: $path" }
        [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip,$file.FullName,$path) | Out-Null
    }
} finally {
    if ($zip) { $zip.Dispose() }
    $stream.Dispose()
}
Move-Item -LiteralPath "$dest.partial" -Destination $dest -Force
Write-Host "UI: $dest"
