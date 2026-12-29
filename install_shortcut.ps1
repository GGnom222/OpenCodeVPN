$ErrorActionPreference = 'Stop'
$target = Join-Path $PSScriptRoot 'dist\OpenCode VPN.exe'
$desktop = [Environment]::GetFolderPath('Desktop')
$shortcut = Join-Path $desktop 'OpenCode VPN.lnk'
if (-not (Test-Path -LiteralPath $target -PathType Leaf)) {
    throw "Собранный exe не найден: $target"
}
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($shortcut)
$link.TargetPath = $target
$link.WorkingDirectory = Split-Path -Parent $target
$link.Description = 'OpenCode VPN: серверы, TCP-пинг, переключение и логи'
$link.Save()
Write-Output $shortcut
