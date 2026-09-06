<#
    Registers the tracker as a Windows scheduled task that runs every 30
    minutes, quietly, in the background.

    Run this ONCE, from the project folder, in PowerShell:

        .\deploy\install-task-windows.ps1

    To stop it later:
        Unregister-ScheduledTask -TaskName "NSE Announcement Tracker" -Confirm:$false
#>

$ErrorActionPreference = "Stop"

$taskName = "NSE Announcement Tracker"
$repo     = Split-Path -Parent $PSScriptRoot

if (-not (Test-Path (Join-Path $repo "tracker\__main__.py"))) {
    throw "Run this from inside the project folder. Looked in: $repo"
}
if (-not (Test-Path (Join-Path $repo ".env"))) {
    Write-Warning "No .env file found in $repo"
    Write-Warning "A scheduled run has no terminal to read settings from, so it needs .env."
    Write-Warning "Copy .env.example to .env and fill it in first."
}

# pythonw runs without opening a console window, so nothing flashes on screen
# every half hour.
$pythonw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (-not $pythonw) {
    $pythonw = (Get-Command python.exe).Source
    Write-Warning "pythonw.exe not found; using python.exe (a window may appear briefly)."
}

$action = New-ScheduledTaskAction -Execute $pythonw -Argument "-m tracker" -WorkingDirectory $repo

# Repeat every 30 minutes, indefinitely, starting a minute from now.
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes 30)

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 15) `
    -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger `
    -Settings $settings -Description "Checks NSE for new corporate announcements." -Force | Out-Null

Write-Host ""
Write-Host "Installed. '$taskName' now runs every 30 minutes." -ForegroundColor Green
Write-Host ""
Write-Host "  See it:      Get-ScheduledTask -TaskName '$taskName'"
Write-Host "  Run it now:  Start-ScheduledTask -TaskName '$taskName'"
Write-Host "  Last result: (Get-ScheduledTaskInfo -TaskName '$taskName').LastTaskResult"
Write-Host "  Remove it:   Unregister-ScheduledTask -TaskName '$taskName' -Confirm:`$false"
Write-Host ""
Write-Host "It only runs while your laptop is on and awake." -ForegroundColor Yellow
