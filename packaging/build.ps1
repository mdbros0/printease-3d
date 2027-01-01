<#
Builds the Windows installer:  powershell -ExecutionPolicy Bypass -File packaging\build.ps1
Needs uv, Node.js and Inno Setup 6. Result: dist\PrintEase-3D-Setup-<version>.exe
-Test marks the build: Settings then says it is a test build, and the file is called PrintEase-3D-Test-<version>.exe.
-PayloadOnly stops before Inno Setup and leaves the app folder in build\app.
#>
param([switch]$PayloadOnly, [string]$PythonVersion = "3.14", [string]$OutDir, [switch]$Test)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$build = Join-Path $root "build"
$app = Join-Path $build "app"
$py = Join-Path $app "python"
if (-not $OutDir) { $OutDir = Join-Path $root "dist" }
$version = (Select-String -Path "$root\pyproject.toml" -Pattern '^version = "(.+)"').Matches[0].Groups[1].Value

$iscc = $null
if (-not $PayloadOnly) {
    $iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $iscc) { throw "Inno Setup 6 is missing: winget install JRSoftware.InnoSetup" }
}

function Invoke-Tool([scriptblock]$command) {
    & $command
    if ($LASTEXITCODE -ne 0) { throw "Failed ($LASTEXITCODE): $command" }
}

Push-Location $root
try {
    # the web app
    Push-Location web
    if (-not (Test-Path node_modules)) { Invoke-Tool { npm ci } }
    Invoke-Tool { npm run build }
    Pop-Location

    # its own Python (python-build-standalone, as uv installs it), so the PC needs none
    if (Test-Path $build) { Remove-Item -Recurse -Force $build }
    New-Item -ItemType Directory -Force $app | Out-Null
    Invoke-Tool { uv python install --quiet $PythonVersion }
    $found = & uv python find --managed-python --system --no-project $PythonVersion
    if ($LASTEXITCODE -ne 0) { throw "No Python $PythonVersion" }
    # uv's folder is a link to the exact version: copy the real one, or the clean-up below would reach into it
    $base = & $found -I -c "import os, sys; print(os.path.realpath(sys.base_prefix))"
    Copy-Item -Recurse $base $py
    if ((Get-Item $py).LinkType -or -not (Test-Path "$py\Lib\os.py")) { throw "Not a full copy of Python: $base" }
    Remove-Item -Force -ErrorAction SilentlyContinue "$py\Lib\EXTERNALLY-MANAGED"   # this copy is ours

    # the locked dependencies and the app itself
    Invoke-Tool { uv export --quiet --frozen --no-dev --no-emit-project -o "$build\requirements.txt" }
    Invoke-Tool { uv pip install --quiet --python "$py\python.exe" --require-hashes --link-mode copy -r "$build\requirements.txt" }
    Invoke-Tool { uv build --quiet --wheel -o "$build\wheel" }
    Invoke-Tool { uv pip install --quiet --python "$py\python.exe" --no-deps --link-mode copy (Get-ChildItem "$build\wheel\*.whl").FullName }

    # parts nothing here uses
    $site = "$py\Lib\site-packages"
    foreach ($p in "$py\tcl", "$py\include", "$py\libs", "$py\Lib\test", "$py\Lib\idlelib", "$py\Lib\tkinter", "$py\Lib\turtledemo",
        "$py\Lib\ensurepip", "$site\pip", "$site\pythonwin", "$site\win32comext", "$site\PyWin32.chm", "$site\win32\Demos", "$site\win32com\demos") {
        if (Test-Path $p) { Remove-Item -Recurse -Force $p }
    }
    Get-ChildItem "$py\DLLs" -Include "_tkinter*", "tcl*.dll", "tk*.dll", "_test*" -Recurse | Remove-Item -Force
    Get-ChildItem $site -Directory -Recurse -Filter tests | Where-Object { $_.FullName -match "\\numpy\\" } | Remove-Item -Recurse -Force
    Copy-Item "$py\pythonw.exe" "$py\PrintEase 3D.exe"   # so Task Manager shows the app's name
    Copy-Item "$root\LICENSE" $app
    if ($Test) { [IO.File]::WriteAllText("$site\printhub\TEST_BUILD", (Get-Date).ToString("MMM d, HH:mm", [Globalization.CultureInfo]::InvariantCulture)) }

    Invoke-Tool { & "$py\python.exe" -I -c "import printhub.desktop, printhub.app, orcaslicer_mcp.server, win32gui, win32job; from printhub.app import STATIC_DIR as s; assert (s/'index.html').is_file()" }
    Get-ChildItem $py -Directory -Recurse -Filter __pycache__ | Remove-Item -Recurse -Force
    # compiled here, or the first start on a new PC takes over ten seconds with nothing on screen
    # -s leaves this PC's folder names out of the compiled files
    Invoke-Tool { & "$py\python.exe" -I -B -m compileall -q -f -j 4 -s $app --invalidation-mode unchecked-hash "$py\Lib" }
    # unused, and they hold this PC's folder names too
    Remove-Item -Recurse -Force "$py\Scripts"
    Get-ChildItem $site -Recurse -Filter direct_url.json | Remove-Item -Force
    $me = [regex]::Escape($root)
    $left = Get-ChildItem $app -Recurse -File | Where-Object { [IO.File]::ReadAllText($_.FullName, [Text.Encoding]::GetEncoding(28591)) -match $me }
    if ($left) { throw "This PC's folder names are in: $($left.FullName -join ', ')" }
    $mb = [int]((Get-ChildItem $app -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)
    Write-Host "App folder: $app ($mb MB)"
    if ($PayloadOnly) { return }

    Invoke-Tool { & $iscc /Qp "/DVersion=$version" "/O$OutDir" "$PSScriptRoot\printease.iss" }
    $exe = Get-Item "$OutDir\PrintEase-3D-Setup-$version.exe"
    if ($Test) { $exe = Move-Item $exe "$OutDir\PrintEase-3D-Test-$version.exe" -Force -PassThru }
    Write-Host "$($exe.FullName) ($([int]($exe.Length / 1MB)) MB)"
    Write-Host "sha256 $((Get-FileHash $exe).Hash.ToLower())"
} finally { while ((Get-Location).Path -ne $root) { Pop-Location }; Pop-Location }
