# Registers a Windows scheduled task that starts the Ubuntu WSL distribution when Windows
# starts, before anyone logs on, so the factory's systemd services come up unattended.
# Run from an elevated PowerShell:
#     powershell -ExecutionPolicy Bypass -File ops\phase0\register_boot_task.ps1
# Remove with:  Unregister-ScheduledTask -TaskName SoftwareFactory-StartWSL
#
# The task runs as the current user with an S4U logon, so no password is stored.
# `instanceIdleTimeout=-1` in %USERPROFILE%\.wslconfig keeps the distribution running
# afterwards; the task itself exits at once.
param([string]$Distro = "Ubuntu", [string]$TaskName = "SoftwareFactory-StartWSL")

$ErrorActionPreference = "Stop"
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name

$action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\wsl.exe" `
    -Argument "-d $Distro --exec /bin/true"
$atStartup = New-ScheduledTaskTrigger -AtStartup
$atStartup.Delay = "PT30S"
# A second chance if the start-up run happened before WSL was ready.
$atLogon = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType S4U -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 10)

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $atStartup, $atLogon `
    -Principal $principal -Settings $settings -Force -ErrorAction Stop `
    -Description "Starts the $Distro WSL distribution at boot for the software factory." | Out-Null

$task = Get-ScheduledTask -TaskName $TaskName
"registered $($task.TaskName): state $($task.State), logon type $($task.Principal.LogonType)"
