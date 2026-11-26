param(
    [string]$Python = "python",
    [string]$OutputDirectory = (Join-Path $PSScriptRoot "dist"),
    [string]$BuildDirectory = (Join-Path $PSScriptRoot ".build")
)

$ErrorActionPreference = "Stop"
$outputPath = [System.IO.Path]::GetFullPath($OutputDirectory)
$buildPath = [System.IO.Path]::GetFullPath($BuildDirectory)
$executable = Join-Path $outputPath "DeckSystem.exe"
$serverExecutable = Join-Path $outputPath "DeckSystemServer.exe"

foreach ($existingExecutable in @($executable, $serverExecutable)) {
    if (Test-Path -LiteralPath $existingExecutable) {
        throw "Refusing to overwrite $existingExecutable. Move it aside or choose a different -OutputDirectory."
    }
}

& $Python -m PyInstaller --version
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller is unavailable. Run: $Python -m pip install -r `"$PSScriptRoot\requirements-build.txt`""
}

New-Item -ItemType Directory -Force -Path $outputPath, $buildPath | Out-Null
& $Python -m PyInstaller --onefile --windowed --name DeckSystem `
    --distpath $outputPath `
    --workpath (Join-Path $buildPath "work") `
    --specpath $buildPath `
    (Join-Path $PSScriptRoot "app.py")
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE."
}
if (-not (Test-Path -LiteralPath $executable -PathType Leaf)) {
    throw "Build finished without producing $executable."
}
& $Python -m PyInstaller --onefile --console --name DeckSystemServer `
    --add-data "$PSScriptRoot\web;web" `
    --distpath $outputPath `
    --workpath (Join-Path $buildPath "server-work") `
    --specpath $buildPath `
    (Join-Path $PSScriptRoot "web_server.py")
if ($LASTEXITCODE -ne 0) {
    throw "Web server build failed with exit code $LASTEXITCODE."
}
if (-not (Test-Path -LiteralPath $serverExecutable -PathType Leaf)) {
    throw "Build finished without producing $serverExecutable."
}
Write-Host "Built $executable"
Write-Host "The executable stores its database and image cache in the db folder next to it."
Write-Host "Built $serverExecutable"
