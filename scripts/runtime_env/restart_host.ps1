# Deploy under the private runtime's launchers directory.
param(
    [Parameter(Mandatory=$true)][string]$LauncherPath,
    [Parameter(Mandatory=$true)][ValidatePattern('^[a-z0-9-]+$')][string]$StateName,
    [string]$EnvironmentId = '',
    [ValidateRange(1,3600)][int]$RetryDelaySeconds = 60,
    [ValidateRange(0,10)][int]$MaxRestarts = 3
)
$ErrorActionPreference = 'Stop'
$runtimeRoot = Split-Path $PSScriptRoot
$resolvedLauncher = [System.IO.Path]::GetFullPath($LauncherPath)
if (-not $resolvedLauncher.StartsWith($runtimeRoot + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw 'Launcher must be inside the registered runtime directory'
}
$recordPath = Join-Path $PSScriptRoot ($StateName + '-restarts.jsonl')
for ($attempt = 0; $attempt -le $MaxRestarts; $attempt++) {
    $runtimeTools = Get-Content -LiteralPath (Join-Path $runtimeRoot 'tools.json') -Raw | ConvertFrom-Json
    $exitCode = 1
    if ($EnvironmentId) {
        & $runtimeTools.controller_python (Join-Path (Split-Path $runtimeTools.controller_entry) 'runtime_env/restart_preflight.py') $runtimeRoot $EnvironmentId
        $exitCode = $LASTEXITCODE
    } else { $exitCode = 0 }
    if ($exitCode -eq 0) {
        $startInfo = New-Object System.Diagnostics.ProcessStartInfo
        $startInfo.FileName = 'C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe'
        $startInfo.Arguments = '-NoProfile -NonInteractive -WindowStyle Hidden -File "' + $resolvedLauncher + '"'
        $startInfo.WorkingDirectory = $runtimeRoot
        $startInfo.UseShellExecute = $false
        $startInfo.CreateNoWindow = $true
        $startInfo.RedirectStandardInput = $true
        $startInfo.RedirectStandardOutput = $true
        $startInfo.RedirectStandardError = $true
        $child = New-Object System.Diagnostics.Process
        $child.StartInfo = $startInfo
        try {
            [void]$child.Start()
            $child.StandardInput.Close()
            $outputDrain = $child.StandardOutput.BaseStream.CopyToAsync([System.IO.Stream]::Null)
            $errorDrain = $child.StandardError.BaseStream.CopyToAsync([System.IO.Stream]::Null)
            $child.WaitForExit()
            $outputDrain.GetAwaiter().GetResult()
            $errorDrain.GetAwaiter().GetResult()
            $exitCode = $child.ExitCode
        } catch { $exitCode = 1 } finally { $child.Dispose() }
    }
    $record = @{at=(Get-Date).ToString('o');host_pid=$PID;attempt=($attempt+1);exit_code=$exitCode;environment=$EnvironmentId}
    $line = ($record | ConvertTo-Json -Compress) + "`n"
    $writeDeadline = (Get-Date).AddSeconds(3)
    while ($true) {
        try {
            [System.IO.File]::AppendAllText($recordPath,$line,(New-Object System.Text.UTF8Encoding($false)))
            break
        } catch [System.IO.IOException] {
            if ((Get-Date) -ge $writeDeadline) { throw }
            Start-Sleep -Milliseconds 50
        }
    }
    if ($exitCode -eq 0) { exit 0 }
    if ($attempt -lt $MaxRestarts) { Start-Sleep -Seconds $RetryDelaySeconds }
}
exit $exitCode
