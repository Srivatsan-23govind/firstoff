# Builds the standalone program into ..\dist\Firstoff-app. Your settings and rule sets in its user folder are kept.
# Windows ignores upper and lower case in names, so the output must never be called "Firstoff" next to the source folder "firstoff".
$root = Split-Path $PSScriptRoot
$out = "$root\dist\Firstoff-app"
if ((Test-Path $out) -and -not (Test-Path "$out\Firstoff.exe")) { throw "$out is not an earlier build, so it will not be overwritten." }
$env:TEMP = $env:TMP = "$root\_build"
$env:PYINSTALLER_CONFIG_DIR = "$root\_build\cache"
New-Item -ItemType Directory -Force "$root\_build", "$root\backup" | Out-Null
Compress-Archive -Force "$root\firstoff", "$root\tests", "$root\packaging", "$root\SPEC.md", "$root\README.html" "$root\backup\source_$(Get-Date -Format yyyy-MM-dd_HHmm).zip"
& "$root\.venv\Scripts\python.exe" -m PyInstaller --noconfirm --workpath "$root\_build\work" --distpath "$root\_build\stage" "$PSScriptRoot\firstoff.spec"
if ($LASTEXITCODE -ne 0) { throw "The build failed." }
New-Item -ItemType Directory -Force $out | Out-Null
robocopy "$root\_build\stage\Firstoff" $out /MIR /XD "$out\user" /NFL /NDL /NJH /NJS | Out-Null
Copy-Item "$root\README.html" "$out\README.html" -Force
"{0:N0} MB in {1}" -f ((Get-ChildItem $out -Recurse | Measure-Object Length -Sum).Sum / 1MB), $out
