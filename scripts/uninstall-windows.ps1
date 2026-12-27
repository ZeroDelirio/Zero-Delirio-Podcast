$ErrorActionPreference = 'Stop'
Stop-ScheduledTask -TaskName 'NoticiasDiarias' -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName 'NoticiasDiarias' -Confirm:$false
