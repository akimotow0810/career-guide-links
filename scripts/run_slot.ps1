<#
  タスクスケジューラから呼ばれる定期実行スクリプト。
  Claude Code の非対話モード（claude -p）に、固定コマンドだけを許可して投稿させる。

  使い方:  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_slot.ps1 -Slot morning
#>
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("morning", "night")]
    [string]$Slot,

    # 時間帯チェックを無視して今すぐ実行する（手動テスト用）
    [switch]$IgnoreWindow
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = New-Object System.Text.UTF8Encoding $false
$env:PYTHONUTF8 = "1"

$logDir = Join-Path $root "logs"
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir ("{0}_{1}.log" -f $Slot, (Get-Date -Format "yyyyMMdd_HHmmss"))

function Write-Log([string]$message) {
    $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $message
    $line | Out-File -FilePath $log -Append -Encoding utf8
}

# PCがスリープ等で起動が遅れた場合、時間帯を外れた投稿はしない
$hour = (Get-Date).Hour + (Get-Date).Minute / 60
$window = @{ morning = @(7.0, 10.0); night = @(20.0, 23.5) }[$Slot]
if (-not $IgnoreWindow -and ($hour -lt $window[0] -or $hour -ge $window[1])) {
    Write-Log "投稿時間帯（$($window[0])〜$($window[1])時）の外なのでスキップしました。"
    exit 0
}

# claude の場所：環境変数 CLAUDE_EXE → PATH → 公式インストーラーの既定の場所 の順に探す
$claude = $null
foreach ($candidate in @($env:CLAUDE_EXE, "claude", (Join-Path $env:USERPROFILE ".local\bin\claude.exe"))) {
    if ($candidate -and (Get-Command $candidate -ErrorAction SilentlyContinue)) { $claude = $candidate; break }
}
if (-not $claude) {
    Write-Log "claude コマンドが見つかりません。Claude Code CLI をインストールするか、環境変数 CLAUDE_EXE にパスを設定してください。"
    exit 1
}

if ($Slot -eq "morning") {
    $draft = "data/morning_draft.txt"
    $base = "python src/cli.py post --post-type empathy --from-topic --text-file $draft"
    $allowed = @(
        "Read",
        "Edit(./$draft)",
        "Bash(python src/cli.py pick-morning-topic)",
        "Bash($base --dry-run)",
        "Bash($base)"
    )
} else {
    $draft = "data/night_draft.txt"
    $base = "python src/cli.py post --post-type offer --from-offer --text-file $draft --reply-link"
    $allowed = @(
        "Read",
        "Edit(./$draft)",
        "Bash(python src/cli.py pick-offer)",
        "Bash($base --dry-run)",
        "Bash($base)"
    )
}

# 日本語プロンプトをコマンド引数で渡すと文字化けするため、英語の短い指示でプロンプトファイルを読ませる
$instruction = "Read prompts/$Slot.md and follow its instructions exactly. Reply in Japanese."

Write-Log "開始: slot=$Slot"
$claudeArgs = @("-p", $instruction, "--max-turns", "20", "--allowedTools") + $allowed
& $claude @claudeArgs *>&1 | ForEach-Object { "$_" } | Out-File -FilePath $log -Append -Encoding utf8
$code = $LASTEXITCODE
Write-Log "終了: exit=$code"
exit $code
