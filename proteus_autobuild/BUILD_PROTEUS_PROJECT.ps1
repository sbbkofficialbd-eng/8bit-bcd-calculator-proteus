param(
    [ValidateSet("all", "phase_a_sim", "phase_a_pcb", "full_abc", "sheets")]
    [string]$Target = "all",
    [switch]$Open,
    [switch]$Preview,
    [switch]$InspectLibs,
    [switch]$NoStrict
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$pyCmd = $null
$pyArgs = @()
if (Get-Command py -ErrorAction SilentlyContinue) {
    try {
        & py -3 -c "import sys; assert sys.version_info >= (3, 9)" 2>$null
        if ($LASTEXITCODE -eq 0) {
            $pyCmd = "py"
            $pyArgs = @("-3")
        }
    } catch {}
}
if (-not $pyCmd -and (Get-Command python -ErrorAction SilentlyContinue)) {
    & python -c "import sys; assert sys.version_info >= (3, 9)" 2>$null
    if ($LASTEXITCODE -eq 0) {
        $pyCmd = "python"
        $pyArgs = @()
    }
}
if (-not $pyCmd) {
    Write-Host "[ERROR] Python 3.9+ not found. Install from https://www.python.org/downloads/ and check 'Add to PATH'." -ForegroundColor Red
    exit 1
}

$scriptArgs = @("$PSScriptRoot\build_proteus.py")
if ($InspectLibs) {
    $scriptArgs += "--inspect-libs"
} else {
    $scriptArgs += @("--target", $Target)
    if ($Preview) { $scriptArgs += "--preview" }
    if ($Open) { $scriptArgs += "--open" }
    if ($NoStrict) { $scriptArgs += "--no-strict" }
}

Write-Host "Running: $pyCmd $($pyArgs -join ' ') $($scriptArgs -join ' ')" -ForegroundColor Cyan
& $pyCmd @pyArgs @scriptArgs
exit $LASTEXITCODE
