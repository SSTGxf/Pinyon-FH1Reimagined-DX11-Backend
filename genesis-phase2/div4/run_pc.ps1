# Division IV Phase II serialized PC build/test.
# Synthetic/WARP only: no game, no physical FG, no driver/VBIOS/clock/
# voltage/boot changes, no GitHub writes. Stops on first failure.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
Write-Output "== python compileall =="
python -m compileall div4 tests tools
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Output "== python unittest =="
python -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Output "== warp cmake configure =="
cmake -S warp -B warp\build -G "Visual Studio 17 2022" -A x64
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Output "== warp build Release =="
cmake --build warp\build --config Release
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Output "== warp_synth (WARP software device only) =="
& .\warp\build\Release\warp_synth.exe
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Output "DIV4_PHASE2_PC_OK"
