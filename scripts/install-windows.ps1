$ErrorActionPreference = 'Stop'
$Project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Python = (Get-Command python -ErrorAction Stop).Source
$Action = New-ScheduledTaskAction -Execute $Python -Argument '-m noticias schedule' -WorkingDirectory $Project
$Trigger = New-ScheduledTaskTrigger -AtLogOn
$Settings = New-ScheduledTaskSettingsSet -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5) -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable
Register-ScheduledTask -TaskName 'NoticiasDiarias' -Action $Action -Trigger $Trigger -Settings $Settings -Description 'Noticias a las 06:00 de Madrid' -Force
Start-ScheduledTask -TaskName 'NoticiasDiarias'
