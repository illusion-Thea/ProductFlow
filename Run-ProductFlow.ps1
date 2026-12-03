param(
    [Parameter(Mandatory=$true)][string]$StateRoot,
    [Parameter(Mandatory=$true)][ValidateSet('start','status','stop','prepare','migrate','rebind','list','dependencies')]
    [string]$Action,
    [string]$Environment
)
$ErrorActionPreference = 'Stop'
$config = Get-Content -LiteralPath (Join-Path $StateRoot 'tools.json') -Raw | ConvertFrom-Json
if (-not $config.controller_entry -or -not $config.controller_python) {
    throw 'Install the committed controller with scripts/environment.py install-controller first.'
}
$arguments = @($config.controller_entry, '--state-root', $StateRoot, $Action)
if ($Action -notin @('list','dependencies')) {
    if (-not $Environment) { throw 'Environment is required.' }
    $arguments += $Environment
}
& $config.controller_python @arguments
if ($LASTEXITCODE -ne 0) { throw "ProductFlow runtime failed ($LASTEXITCODE)." }
