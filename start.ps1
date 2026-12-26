# Thin wrapper: all startup logic lives in bootstrap.py (single source of
# truth; see README quick start). Keeps -Port / -NoOpen compatibility with
# the previous script and forwards the work to bootstrap.py.
param(
  [int]$Port = 8000,
  [switch]$NoOpen
)

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$BootstrapArgs = @('--init', '--start', '--port', "$Port")
if ($NoOpen) { $BootstrapArgs += '--no-open' }

if (Get-Command py -ErrorAction SilentlyContinue) {
  & py -3 "$Root\bootstrap.py" @BootstrapArgs
} else {
  & python "$Root\bootstrap.py" @BootstrapArgs
}
exit $LASTEXITCODE
