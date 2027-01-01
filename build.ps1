param(
    [switch]$SkipTests
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    throw "找不到项目虚拟环境：$python。请先运行 py -3 -m venv .venv 并安装依赖。"
}

Push-Location $root
try {
    & $python -m pip install --disable-pip-version-check -r requirements-build.txt | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "安装构建依赖失败（退出码 $LASTEXITCODE）。" }

    if (-not $SkipTests) {
        & $python -m unittest discover -s tests -v
        if ($LASTEXITCODE -ne 0) { throw "测试未通过（退出码 $LASTEXITCODE），停止打包。" }
    }

    & $python -m PyInstaller --noconfirm --clean api-drift-check.spec
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller 打包失败（退出码 $LASTEXITCODE）。" }

    $version = (& $python -c "import apidrift; print(apidrift.__version__)").Trim()
    $built = Join-Path $root "dist\api-drift-check.exe"
    if (-not (Test-Path -LiteralPath $built)) { throw "打包结束但未找到 $built。" }

    $asset = Join-Path $root "dist\api-drift-check-v$version-win64.exe"
    Copy-Item -LiteralPath $built -Destination $asset -Force
    $hash = (Get-FileHash -LiteralPath $asset -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  api-drift-check-v$version-win64.exe" |
        Set-Content -LiteralPath "$asset.sha256" -Encoding ascii

    Write-Host ""
    Write-Host "构建完成："
    Write-Host "  资产：$asset"
    Write-Host "  SHA256：$hash"
    Write-Host "  校验：$asset.sha256"
}
finally {
    Pop-Location
}
