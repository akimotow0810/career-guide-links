<#
  Windowsタスクスケジューラに朝・夜の自動投稿タスクを登録する（現在のユーザー権限・ログオン中のみ実行）。
    朝: 毎日 7:30 + 0〜30分のランダム遅延（7:30〜8:00）
    夜: 毎日 21:00 + 0〜60分のランダム遅延（21:00〜22:00）

  登録:  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\register_tasks.ps1
  削除:  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\register_tasks.ps1 -Unregister
#>
param([switch]$Unregister)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$script = Join-Path $root "scripts\run_slot.ps1"
$folder = "\ThreadsCareerAutopost\"

$tasks = @(
    @{ Name = "Morning"; Slot = "morning"; At = "07:30"; Delay = "PT30M" },
    @{ Name = "Night";   Slot = "night";   At = "21:00"; Delay = "PT60M" }
)

foreach ($t in $tasks) {
    $existing = Get-ScheduledTask -TaskPath $folder -TaskName $t.Name -ErrorAction SilentlyContinue
    if ($existing) {
        Unregister-ScheduledTask -TaskPath $folder -TaskName $t.Name -Confirm:$false
    }
    if ($Unregister) { Write-Output "削除しました: $folder$($t.Name)"; continue }

    $action = New-ScheduledTaskAction -Execute "powershell.exe" `
        -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`" -Slot $($t.Slot)" `
        -WorkingDirectory $root
    $trigger = New-ScheduledTaskTrigger -Daily -At $t.At
    $trigger.RandomDelay = $t.Delay
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 30) `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskPath $folder -TaskName $t.Name -Action $action -Trigger $trigger `
        -Settings $settings -Description "Threads転職アカウント自動投稿 ($($t.Slot))" | Out-Null
    Write-Output "登録しました: $folder$($t.Name)（毎日 $($t.At) + 最大 $($t.Delay) のランダム遅延）"
}
