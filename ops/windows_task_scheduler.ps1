# Windows Task Scheduler setup template (run in PowerShell)
param(
  [string]$ProjectDir = (Resolve-Path "$PSScriptRoot\..").Path,
  [string]$PythonExe = "python"
)

$Days = "Monday,Tuesday,Wednesday,Thursday,Friday"
$Jobs = @(
  @{ Name = "Fund230-Precheck";  Time = "13:55"; Args = "workflows\cli.py precheck" },
  @{ Name = "Fund230-Trade";     Time = "14:15"; Args = "workflows\cli.py run --notify-writer" },
  @{ Name = "Fund230-Reconcile"; Time = "09:00"; Args = "workflows\cli.py reconcile" }
)

foreach ($j in $Jobs) {
  $action = New-ScheduledTaskAction -Execute $PythonExe -Argument $j.Args -WorkingDirectory $ProjectDir
  $trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At $j.Time
  Register-ScheduledTask -TaskName $j.Name -Action $action -Trigger $trigger -Force
  Write-Host "Registered $($j.Name) at $($j.Time)"
}
