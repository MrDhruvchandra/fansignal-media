# Start FanSignal on Windows

Use these PowerShell commands on the PC where FanSignal is already installed. For a new checkout, follow the [local setup in the README](README.md#run-locally) first.

## Start the dashboard and agents

Paste the block into PowerShell. It starts the dashboard, Ollama, and Paperclip, skipping services that are already listening.

```powershell
$fanSignalData = Join-Path $env:LOCALAPPDATA 'AgenticContentStudio'
$fanSignalLogs = Join-Path $fanSignalData 'logs'
$fanSignalStamp = Get-Date -Format 'yyyyMMdd-HHmmss'

& (Join-Path $fanSignalData 'Start-FanSignal.ps1')

if (-not (Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue)) {
    $ollama = (Get-Command ollama -ErrorAction Stop).Source
    Start-Process -FilePath $ollama -ArgumentList 'serve' -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $fanSignalLogs "ollama-$fanSignalStamp.stdout.log") `
        -RedirectStandardError (Join-Path $fanSignalLogs "ollama-$fanSignalStamp.stderr.log")
}

if (-not (Get-NetTCPConnection -LocalPort 3100 -State Listen -ErrorAction SilentlyContinue)) {
    $paperclipRuntime = Join-Path $fanSignalData 'paperclip-runtime'
    $paperclipCli = Join-Path $paperclipRuntime 'node_modules\paperclipai\dist\index.js'
    $env:PAPERCLIP_HOME = Join-Path $fanSignalData 'paperclip-data'
    $env:PAPERCLIP_HTTP_ADAPTER_PRIVATE_ENDPOINT_ALLOWLIST = 'http://127.0.0.1:8765'
    $node = (Get-Command node -ErrorAction Stop).Source

    Start-Process -FilePath $node -ArgumentList @('"' + $paperclipCli + '"', 'run', '--no-repair') `
        -WorkingDirectory $paperclipRuntime -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $fanSignalLogs "paperclip-$fanSignalStamp.stdout.log") `
        -RedirectStandardError (Join-Path $fanSignalLogs "paperclip-$fanSignalStamp.stderr.log")
}
```

Open the [FanSignal dashboard](http://127.0.0.1:8765/). The [Paperclip board](http://127.0.0.1:3100/) can take a couple of minutes to finish startup recovery.

## Verify startup

```powershell
(Invoke-RestMethod 'http://127.0.0.1:3100/api/health').status
(Invoke-RestMethod 'http://127.0.0.1:11434/api/tags').models | Select-Object name
(Invoke-RestMethod 'http://127.0.0.1:8765/api/studio').company | Select-Object model, next_research_at
```

Paperclip is ready when its health status is `ok`. Ollama should list the dashboard’s configured company model. If a service fails to start, check its latest log under `$env:LOCALAPPDATA\AgenticContentStudio\logs`. If Paperclip reports that the HTTP adapter rejected the local callback, stop the existing Paperclip process and rerun the startup block so it loads the callback allowlist.
