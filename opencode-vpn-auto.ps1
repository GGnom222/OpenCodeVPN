<#
.SYNOPSIS
    Запуск OpenCode через временный локальный Xray-прокси с ограниченным повтором при лимите.

.DESCRIPTION
    Не меняет системный VPN, системный IP, zapret2-gui и исходные настройки OpenCode.
    HTTP_PROXY/HTTPS_PROXY/ALL_PROXY устанавливаются только для дочернего процесса
    OpenCode и восстанавливаются после каждого запроса. Для переключения IP используется
    локальный Xray на 127.0.0.1:10808/10809 через OpenCode Router.

    Конфигурация OpenCode копируется во временную папку; основная база используется
    для авторизации и обычных сессий. Каждый запуск получает отдельный state/cache,
    а --standalone не даёт запрос уйти в уже работающий фоновый сервер.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\opencode-vpn-auto.ps1 `
        -OpenCodeBin "$env:APPDATA\rune-opencode.stable\cli\2.6.7-x64-28499b3e75ea\opencode-cli.exe" `
        -Model 'opencode/deepseek-v4.1-flash-free'

.EXAMPLE
    .\opencode-vpn-auto.ps1 -Prompt 'Reply with: OK' -MaxAttempts 3 -CooldownSeconds 60
#>
[CmdletBinding()]
param(
    [string]$SubscriptionUrl = '',
    [string]$Prompt = 'Reply with: OK',
    [string]$Model = '',
    [string]$OpenCodeBin = '',
    [string]$ConfigIds = '',
    [string]$RouterUrl = 'http://127.0.0.1:3000',
    [string]$Hwid = 'opencode-router-windows',
    [int]$MaxAttempts = 4,
    [int]$CooldownSeconds = 300,
    [int]$RequestTimeoutSeconds = 180,
    [string]$SessionTitle = 'opencode-vpn-auto',
    [switch]$SkipSubscriptionImport,
    [switch]$SkipIpCheck,
    [switch]$KeepTempData
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$OutputEncoding = [Text.Encoding]::UTF8

$script:IsolationRoot = $null

# Use the active GUI subscription when the caller did not pass one explicitly.
if (-not $SubscriptionUrl) {
    $activeSubFile = Join-Path $env:LOCALAPPDATA 'OpenCodeVPN\subscription-active.json'
    if (Test-Path -LiteralPath $activeSubFile) {
        try {
            $activeSub = Get-Content -LiteralPath $activeSubFile -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($activeSub.PSObject.Properties['url'] -and $activeSub.url) {
                $SubscriptionUrl = [string]$activeSub.url
            }
        }
        catch {
            # A malformed state file should not hide the explicit URL fallback below.
        }
    }
}
if (-not $SubscriptionUrl) {
    $SubscriptionUrl = [string]$env:OPENCODE_VPN_SUBSCRIPTION_URL
}
if (-not $SubscriptionUrl) {
    throw 'Subscription URL is not configured: pass -SubscriptionUrl or add an active subscription in the GUI'
}

function Write-Log {
    param([string]$Message)
    Write-Host ('[{0}] {1}' -f (Get-Date -Format 'HH:mm:ss'), $Message)
}

function Set-ProcessEnvironment {
    param([string]$Name, [string]$Value)
    [Environment]::SetEnvironmentVariable($Name, $Value, 'Process')
    [Environment]::SetEnvironmentVariable($Name.ToLowerInvariant(), $Value, 'Process')
}

function Restore-ProcessEnvironment {
    param([hashtable]$Snapshot)
    foreach ($name in $Snapshot.Keys) {
        $value = $Snapshot[$name]
        [Environment]::SetEnvironmentVariable($name, $value, 'Process')
        [Environment]::SetEnvironmentVariable($name.ToLowerInvariant(), $value, 'Process')
    }
}

function Normalize-Host {
    param([string]$Value)
    $result = $Value.Trim()
    if ($result.StartsWith('[') -and $result.EndsWith(']')) {
        $result = $result.Substring(1, $result.Length - 2)
    }
    return $result
}

function Invoke-Router {
    param(
        [string]$Method,
        [string]$Path,
        [hashtable]$Body
    )

    $parameters = @{
        Uri         = $RouterUrl.TrimEnd('/') + $Path
        Method      = $Method
        TimeoutSec  = 45
        ErrorAction = 'Stop'
    }
    if ($null -ne $Body) {
        $parameters.Body = ($Body | ConvertTo-Json -Depth 8 -Compress)
        $parameters.ContentType = 'application/json'
    }

    try {
        return Invoke-RestMethod @parameters
    }
    catch {
        $detail = $_.Exception.Message
        $errorDetails = $_.ErrorDetails
        if ($null -ne $errorDetails -and $errorDetails.Message) {
            $detail += ' ' + $errorDetails.Message
        }
        throw "OpenCode Router API ${Method} ${Path}: $detail"
    }
}

function Resolve-OpenCodeBinary {
    if ($OpenCodeBin) {
        if (Test-Path -LiteralPath $OpenCodeBin -PathType Leaf) {
            return (Resolve-Path -LiteralPath $OpenCodeBin).ProviderPath
        }
        throw "Указанный OpenCodeBin не существует: $OpenCodeBin"
    }

    foreach ($commandName in @('opencode-cli', 'opencode')) {
        $command = Get-Command $commandName -ErrorAction SilentlyContinue
        if ($command) {
            return $command.Source
        }
    }

    # Rune OpenCode CLI often has a newer, standalone-capable binary even when
    # the opencode command is not present in PATH.
    $runeRoot = Join-Path $env:APPDATA 'rune-opencode.stable\cli'
    if (Test-Path -LiteralPath $runeRoot) {
        $runeBinary = Get-ChildItem -LiteralPath $runeRoot -Recurse -Filter 'opencode-cli.exe' -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending |
            Select-Object -First 1
        if ($runeBinary) {
            return $runeBinary.FullName
        }
    }

    $candidates = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\opencode\opencode.exe'),
        (Join-Path $env:APPDATA 'npm\node_modules\opencode-ai\bin\opencode.exe'),
        (Join-Path $env:APPDATA 'npm\opencode.exe'),
        (Join-Path $env:LOCALAPPDATA 'Temp\opencode\opencode-cli\node_modules\opencode-ai\bin\opencode.exe'),
        (Join-Path $env:LOCALAPPDATA 'Temp\opencode\opencode-cli\node_modules\opencode-ai\bin\opencode'),
        (Join-Path $env:LOCALAPPDATA 'Temp\opencode\opencode-cli\node_modules\.bin\opencode.cmd')
    )
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            return $candidate
        }
    }

    throw 'OpenCode CLI не найден. Установите opencode-ai или передайте путь через -OpenCodeBin.'
}

function Get-OpenCodeCapabilities {
    param([string]$Binary)

    $help = ''
    $runHelp = ''
    try { $help = (& $Binary --help 2>&1 | Out-String) } catch {}
    try { $runHelp = (& $Binary run --help 2>&1 | Out-String) } catch {}
    $combined = $help + [Environment]::NewLine + $runHelp
    return [pscustomobject]@{
        Standalone = ($combined -match '--standalone')
        Pure       = ($combined -match '--pure')
        Title      = ($combined -match '--title')
        Port       = ($combined -match '--port')
    }
}

function Get-SubscriptionContent {
    # Many subscription servers return real nodes only for a client User-Agent together with X-HWID.
    # Без них сервер возвращает две заглушки 0.0.0.0:1.
    $headers = @{
        'User-Agent' = 'v2raytun/android'
        'X-HWID'     = $Hwid
        'Accept'     = 'text/plain, */*'
    }
    $response = Invoke-WebRequest `
        -Uri $SubscriptionUrl `
        -Headers $headers `
        -UseBasicParsing `
        -TimeoutSec 45
    $content = [string]$response.Content

    # Стандартная подписка может быть base64; HAPP/INCY могут вернуть JSON.
    if ($content -notmatch '://' -and $content.Length -gt 30) {
        try {
            $decoded = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($content.Trim()))
            if ($decoded -match '://') {
                $content = $decoded
            }
        }
        catch {
            # Оставляем исходный ответ и ниже покажем понятную ошибку.
        }
    }
    return $content
}

function Get-Endpoint {
    param([string]$Line)
    try {
        $uri = [Uri]$Line
        if ($uri.Scheme -in @('vless', 'trojan') -and $uri.Port -gt 0) {
            return ('{0}|{1}' -f (Normalize-Host $uri.Host), $uri.Port)
        }
    }
    catch {
        # Некорректная ссылка будет отклонена при импорте в роутер.
    }
    return $null
}

function Get-CandidateIds {
    param([string[]]$Lines)

    $endpoints = @()
    foreach ($line in $Lines) {
        $endpoint = Get-Endpoint $line
        if ($endpoint) {
            $endpoints += $endpoint
        }
    }
    $endpoints = @($endpoints | Sort-Object -Unique)

    if ($endpoints.Count -eq 0) {
        # Для VMess/SS нет простого address:port в исходной ссылке.
        # В этом случае используем уже импортированные публичные конфигурации.
        $fallback = Invoke-Router -Method Get -Path '/api/configs?limit=100'
        return @($fallback.items |
            Where-Object { $_.address -ne '127.0.0.1' } |
            Select-Object -ExpandProperty id |
            ForEach-Object { [int]$_ } |
            Sort-Object -Unique)
    }

    $ids = @()
    foreach ($endpoint in $endpoints) {
        $parts = $endpoint.Split('|')
        $hostName = $parts[0]
        $port = [int]$parts[1]
        $path = '/api/configs?limit=100&search=' + [Uri]::EscapeDataString($hostName)
        $result = Invoke-Router -Method Get -Path $path
        foreach ($item in @($result.items)) {
            $itemHost = Normalize-Host ([string]$item.address)
            if ($itemHost -ieq $hostName -and [int]$item.port -eq $port) {
                $ids += [int]$item.id
            }
        }
    }

    $ids = @($ids | Sort-Object -Unique)
    if ($ids.Count -eq 0) {
        throw 'Не удалось найти импортированные узлы подписки в OpenCode Router.'
    }
    return $ids
}

function Stop-RouterXray {
    # Some router builds leave a detached Xray alive when ownership verification
    # fails. It would otherwise keep 10808/10809 busy and the next node would
    # silently reuse the old IP. Only kill Xray belonging to this router copy.
    try {
        $null = Invoke-Router -Method Post -Path '/api/vpn/disconnect' -Body @{}
    }
    catch {
        # The explicit process cleanup below still handles a stale router state.
    }

    $processes = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object {
            [string]$_.Name -like 'xray*' -and
            [string]$_.ExecutablePath -like '*OpenCode-Router*xray.exe' -and
            [string]$_.CommandLine -like '*OpenCode-Router*active-xray-config.json*'
        })
    foreach ($process in $processes) {
        Write-Log ("Завершаю старый Xray роутера (PID {0})." -f $process.ProcessId)
        & taskkill.exe /PID $process.ProcessId /T /F 2>$null | Out-Null
    }

    $deadline = [DateTime]::UtcNow.AddSeconds(5)
    do {
        $listeners = @(Get-NetTCPConnection -LocalPort 10808, 10809 -State Listen -ErrorAction SilentlyContinue)
        if ($listeners.Count -eq 0) {
            return
        }
        Start-Sleep -Milliseconds 100
    } while ([DateTime]::UtcNow -lt $deadline)

    throw 'Порты локального Xray 10808/10809 всё ещё заняты; переключение узла безопасно отменено.'
}

function Activate-Node {
    param([int]$Id)
    Stop-RouterXray
    $result = Invoke-Router -Method Post -Path "/api/configs/$Id/activate" -Body @{}
    if (-not $result.success) {
        throw "Не удалось активировать конфигурацию $Id"
    }

    # The router can return active=null in testing mode even though its Xray
    # child is running and the egress IP has changed. Verify the actual ports.
    $deadline = [DateTime]::UtcNow.AddSeconds(4)
    do {
        $httpListener = @(Get-NetTCPConnection -LocalPort 10809 -State Listen -ErrorAction SilentlyContinue)
        $socksListener = @(Get-NetTCPConnection -LocalPort 10808 -State Listen -ErrorAction SilentlyContinue)
        if ($httpListener.Count -gt 0 -and $socksListener.Count -gt 0) {
            break
        }
        Start-Sleep -Milliseconds 100
    } while ([DateTime]::UtcNow -lt $deadline)
    if ($httpListener.Count -eq 0 -or $socksListener.Count -eq 0) {
        throw "Узел $Id активирован API, но локальные порты Xray не открылись."
    }

    if ($null -ne $result.active) {
        $active = $result.active
        Write-Log ("Активирован узел {0}: {1}:{2}" -f $Id, $active.address, $active.port)
    }
    else {
        Write-Log ("Узел {0} активирован; проверены порты локального Xray." -f $Id)
    }
    return $result.active
}

function Get-ProxyIp {
    # curl получает прокси явно через --proxy; системные настройки не меняются.
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if (-not $curl) {
        return $null
    }
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        try {
            $ip = & $curl.Source --silent --show-error `
                --proxy 'http://127.0.0.1:10809' --noproxy '' `
                --connect-timeout 5 --max-time 15 'https://api.ipify.org' 2>$null
            if ($LASTEXITCODE -eq 0) {
                $ip = ([string]($ip | Out-String)).Trim()
                if ($ip -match '^(\d{1,3}\.){3}\d{1,3}$' -or $ip -match '^[0-9a-fA-F:]+$') {
                    return $ip
                }
            }
        }
        catch {
            # Retry a transient Xray connection reset below.
        }
        if ($attempt -lt 3) {
            Start-Sleep -Milliseconds 400
        }
    }
    return $null
}

function New-Isolation {
    $tempBase = if ($env:LOCALAPPDATA) {
        Join-Path $env:LOCALAPPDATA 'Temp\opencode'
    }
    else {
        [IO.Path]::GetTempPath()
    }
    $root = Join-Path $tempBase ("opencode-vpn-auto-{0}" -f [guid]::NewGuid().ToString('N'))
    $configTarget = Join-Path $root 'xdg-config\opencode'
    $stateTarget = Join-Path $root 'state'
    $cacheTarget = Join-Path $root 'cache'
    New-Item -ItemType Directory -Force -Path $configTarget, $stateTarget, $cacheTarget | Out-Null

    # OPENCODE_CONFIG_DIR and XDG_CONFIG_HOME both point to this same copy.
    # This prevents OpenCode from rewriting the user's config/package files.
    $configSource = [Environment]::GetEnvironmentVariable('OPENCODE_CONFIG_DIR', 'Process')
    if (-not $configSource) {
        $xdgConfigHome = [Environment]::GetEnvironmentVariable('XDG_CONFIG_HOME', 'Process')
        if ($xdgConfigHome) {
            $configSource = Join-Path $xdgConfigHome 'opencode'
        }
        else {
            $configSource = Join-Path $HOME '.config\opencode'
        }
    }
    if (Test-Path -LiteralPath $configSource) {
        $sourceFiles = Get-ChildItem -LiteralPath $configSource -File -ErrorAction SilentlyContinue |
            Where-Object { $_.Extension -in @('.json', '.jsonc') }
        foreach ($file in $sourceFiles) {
            Copy-Item -LiteralPath $file.FullName -Destination $configTarget -Force
        }
    }

    $script:IsolationRoot = $root
    return [pscustomobject]@{
        Root         = $root
        ConfigDir    = $configTarget
        XdgConfigHome = (Split-Path $configTarget -Parent)
        StateDir     = $stateTarget
        CacheDir     = $cacheTarget
    }
}

function Read-TextFile {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) {
        return ''
    }
    try {
        return [IO.File]::ReadAllText($Path)
    }
    catch {
        return ''
    }
}

function ConvertTo-ProcessArgument {
    param([string]$Value)
    if ($Value.Length -eq 0) {
        return '""'
    }
    if ($Value -notmatch '[\s"]') {
        return $Value
    }
    return '"' + ($Value -replace '"', '\"') + '"'
}

function Invoke-OpenCodeRequest {
    param(
        [string]$Binary,
        [string]$Text,
        [bool]$UseStandalone,
        [bool]$UsePure,
        [bool]$UseTitle,
        [bool]$UsePort,
        [string]$Model,
        [string]$SessionTitle,
        [object]$Isolation,
        [int]$Attempt,
        [int]$TimeoutSeconds
    )

    # Windows env names are case-insensitive; snapshot canonical upper-case keys.
    $oldEnv = @{}
    $environmentNames = @(
        'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY',
        'OPENCODE_CONFIG_DIR', 'XDG_CONFIG_HOME', 'XDG_STATE_HOME', 'XDG_CACHE_HOME',
        'OPENCODE_PURE', 'OPENCODE_DISABLE_AUTOUPDATE'
    )
    foreach ($name in $environmentNames) {
        $oldEnv[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
    }

    $stdoutPath = Join-Path $Isolation.Root ("attempt-{0}-stdout.log" -f $Attempt)
    $stderrPath = Join-Path $Isolation.Root ("attempt-{0}-stderr.log" -f $Attempt)
    $process = $null
    try {
        Set-ProcessEnvironment 'HTTP_PROXY' 'http://127.0.0.1:10809'
        Set-ProcessEnvironment 'HTTPS_PROXY' 'http://127.0.0.1:10809'
        Set-ProcessEnvironment 'ALL_PROXY' 'socks5://127.0.0.1:10808'
        Set-ProcessEnvironment 'NO_PROXY' 'localhost,127.0.0.1,::1,192.168.0.0/16,10.0.0.0/8,172.16.0.0/12,192.168.18.1'
        Set-ProcessEnvironment 'OPENCODE_CONFIG_DIR' $Isolation.ConfigDir
        Set-ProcessEnvironment 'XDG_CONFIG_HOME' $Isolation.XdgConfigHome
        Set-ProcessEnvironment 'XDG_STATE_HOME' $Isolation.StateDir
        Set-ProcessEnvironment 'XDG_CACHE_HOME' $Isolation.CacheDir
        Set-ProcessEnvironment 'OPENCODE_PURE' '1'
        Set-ProcessEnvironment 'OPENCODE_DISABLE_AUTOUPDATE' '1'

        $arguments = @('run')
        if ($UseStandalone) {
            $arguments += '--standalone'
        }
        elseif ($UsePort) {
            # Old CLI fallback: an isolated state plus a random private port.
            $arguments += @('--port', '0')
        }
        if ($UsePure) {
            $arguments += '--pure'
        }
        if ($Model) {
            $arguments += @('--model', $Model)
        }
        if ($UseTitle -and $SessionTitle) {
            $arguments += @('--title', $SessionTitle)
        }
        $arguments += $Text
        $argumentList = ($arguments | ForEach-Object { ConvertTo-ProcessArgument $_ }) -join ' '

        $process = Start-Process `
            -FilePath $Binary `
            -ArgumentList $argumentList `
            -NoNewWindow `
            -PassThru `
            -RedirectStandardOutput $stdoutPath `
            -RedirectStandardError $stderrPath
        $timeoutMs = [Math]::Max(1000, $TimeoutSeconds * 1000)
        $timedOut = -not $process.WaitForExit($timeoutMs)
        if ($timedOut) {
            Write-Log ("Тайм-аут запроса ({0} сек); завершаю процесс и его дочерние процессы." -f $TimeoutSeconds)
            & taskkill.exe /PID $process.Id /T /F 2>$null | Out-Null
            $process.WaitForExit(5000) | Out-Null
        }
        $exitCode = if ($timedOut) { 1 } else { [int]$process.ExitCode }
        $stdout = Read-TextFile $stdoutPath
        $stderr = Read-TextFile $stderrPath
        $output = $stdout
        if ($stderr) {
            if ($output) { $output += [Environment]::NewLine }
            $output += $stderr
        }
        return [pscustomobject]@{
            ExitCode  = $exitCode
            Output    = [string]$output
            TimedOut  = [bool]$timedOut
        }
    }
    finally {
        if ($null -ne $process -and -not $process.HasExited) {
            try {
                & taskkill.exe /PID $process.Id /T /F 2>$null | Out-Null
                $process.WaitForExit(5000) | Out-Null
            }
            catch {}
        }
        if ($null -ne $process) {
            $process.Dispose()
        }
        Restore-ProcessEnvironment $oldEnv
    }
}

function Test-RateLimit {
    param([string]$Output)
    return ($Output -match 'FreeUsageLimitError|free usage limit reached|free models work in opencode|HTTP\s*429|Too Many Requests|rate limit|quota exceeded|Retry-After')
}

function Test-AccountQuota {
    param([string]$Output)
    return ($Output -match 'insufficient_quota|credit limit|plan and billing details|account.{0,20}quota')
}

function Test-NetworkError {
    param([string]$Output)
    return ($Output -match 'ECONNREFUSED|ECONNRESET|EPIPE|ECONNABORTED|ETIMEDOUT|ENOTFOUND|EAI_AGAIN|socket hang up|network timeout|connection refused|failed to fetch|proxy error')
}

if ($MaxAttempts -lt 1) { throw '-MaxAttempts должен быть не меньше 1.' }
if ($CooldownSeconds -lt 0) { throw '-CooldownSeconds не может быть отрицательным.' }
if ($RequestTimeoutSeconds -lt 1) { throw '-RequestTimeoutSeconds должен быть не меньше 1.' }

$exitCode = 1
$finished = $false
try {
    Write-Log 'Проверка OpenCode Router и OpenCode CLI...'
    $null = Invoke-Router -Method Get -Path '/api/status'
    $binary = Resolve-OpenCodeBinary
    Write-Log ("OpenCode: {0}" -f $binary)
    $capabilities = Get-OpenCodeCapabilities $binary
    $isolation = New-Isolation
    if ($KeepTempData) {
        Write-Log ("Временные файлы: {0}" -f $isolation.Root)
    }

    if ($ConfigIds) {
        # Preserve the user-supplied order: it defines the rotation order.
        $candidateIds = @($ConfigIds -split ',' | ForEach-Object { [int]$_.Trim() } | Select-Object -Unique)
    }
    elseif ($SkipSubscriptionImport) {
        $status = Invoke-Router -Method Get -Path '/api/status'
        $active = $status.activeConnection
        if ($null -eq $active) {
            throw 'Активный узел отсутствует. Запустите workflow в OpenCode Router или передайте -ConfigIds.'
        }
        $candidateIds = @([int]$active.id)
    }
    else {
        Write-Log 'Получение реальных узлов из подписки...'
        $content = Get-SubscriptionContent
        $lines = @($content -split '[\r\n]+' |
            ForEach-Object { $_.Trim() } |
            Where-Object {
                $_ -match '^(vless|vmess|trojan|ss)://' -and
                $_ -notmatch '0\.0\.0\.0:1' -and
                $_ -notmatch '00000000-0000-0000-0000-000000000000'
            })
        if ($lines.Count -eq 0) {
            throw 'Подписка не вернула рабочие VLESS/Trojan/SS-ссылки (возможно, пришли заглушки или HTML).'
        }

        $rawText = $lines -join [Environment]::NewLine
        $import = Invoke-Router -Method Post -Path '/api/configs/import' -Body @{
            rawText = $rawText
            name    = 'Subscription auto'
        }
        Write-Log ("Импорт подписки: imported={0}, duplicates={1}, invalid={2}" -f $import.imported, $import.duplicates, $import.invalid)
        $candidateIds = @(Get-CandidateIds -Lines $lines)
    }

    if ($candidateIds.Count -eq 0) {
        throw 'Список узлов пуст. Передайте ID через -ConfigIds или проверьте подписку.'
    }
    Write-Log ("Доступно узлов: {0}; максимум запросов: {1}; cooldown: {2} сек; тайм-аут: {3} сек." -f $candidateIds.Count, $MaxAttempts, $CooldownSeconds, $RequestTimeoutSeconds)

    $previousIp = $null
    $nodeIndex = 0
    for ($attempt = 1; $attempt -le $MaxAttempts; $attempt++) {
        $activated = $false
        # Try every node if one fails, then continue cyclically on later attempts.
        for ($offset = 0; $offset -lt $candidateIds.Count; $offset++) {
            $index = ($nodeIndex + $offset) % $candidateIds.Count
            $id = [int]$candidateIds[$index]
            try {
                $null = Activate-Node $id
                $nodeIndex = ($index + 1) % $candidateIds.Count
                $activated = $true
                break
            }
            catch {
                Write-Log ("Узел {0} не запустился: {1}" -f $id, $_.Exception.Message)
            }
        }
        if (-not $activated) {
            throw 'Не удалось запустить ни одного узла из подписки.'
        }

        if (-not $SkipIpCheck) {
            $currentIp = Get-ProxyIp
            if ($currentIp) {
                if ($previousIp -and $currentIp -eq $previousIp) {
                    Write-Log 'Предупреждение: внешний IP не изменился, но узел переключён.'
                }
                else {
                    Write-Log ("IP через прокси OpenCode: {0}" -f $currentIp)
                }
                $previousIp = $currentIp
            }
        }

        Write-Log ("Запрос OpenCode, попытка {0}/{1}" -f $attempt, $MaxAttempts)
        $result = Invoke-OpenCodeRequest `
            -Binary $binary `
            -Text $Prompt `
            -UseStandalone $capabilities.Standalone `
            -UsePure $capabilities.Pure `
            -UseTitle $capabilities.Title `
            -UsePort $capabilities.Port `
            -Model $Model `
            -SessionTitle $SessionTitle `
            -Isolation $isolation `
            -Attempt $attempt `
            -TimeoutSeconds $RequestTimeoutSeconds
        $output = $result.Output

        $isRateLimit = Test-RateLimit $output
        $isAccountQuota = Test-AccountQuota $output
        $isNetworkError = Test-NetworkError $output

        if ($result.ExitCode -eq 0 -and -not $isRateLimit -and -not $result.TimedOut) {
            Write-Host $output
            $exitCode = 0
            $finished = $true
            break
        }

        if ($result.TimedOut) {
            Write-Log 'Запрос не завершился за отведённое время; переключаю IP и повторяю.'
            if ($attempt -lt $MaxAttempts) {
                Write-Log ("Cooldown: {0} сек." -f $CooldownSeconds)
                Start-Sleep -Seconds $CooldownSeconds
                continue
            }
        }
        elseif ($isRateLimit -and -not $isAccountQuota) {
            Write-Log 'OpenCode free-лимит/HTTP 429: переключаю IP и повторяю запрос.'
            if ($attempt -lt $MaxAttempts) {
                Write-Log ("Cooldown: {0} сек." -f $CooldownSeconds)
                Start-Sleep -Seconds $CooldownSeconds
                continue
            }
        }
        elseif ($isNetworkError -and $attempt -lt $MaxAttempts) {
            Write-Log 'Сетевая ошибка через узел: переключаю IP и повторяю запрос.'
            Write-Log ("Cooldown: {0} сек." -f $CooldownSeconds)
            Start-Sleep -Seconds $CooldownSeconds
            continue
        }

        Write-Host $output
        if ($isAccountQuota) {
            Write-Log 'Это квота аккаунта/баланса, а не IP-лимит; смена VPN её не обнулит.'
        }
        $exitCode = if ($result.ExitCode -eq 0) { 2 } else { [int]$result.ExitCode }
        $finished = $true
        break
    }

    if (-not $finished) {
        Write-Log 'Исчерпано максимальное число попыток; бесконечного цикла нет.'
        $exitCode = 2
    }
    if ($exitCode -ne 0) {
        Write-Log 'Если лимит остался после смены IP, это server-side дневной лимит; смена VPN не гарантирует его обнуление.'
    }
}
catch {
    Write-Host ("[opencode-vpn] ОШИБКА: {0}" -f $_.Exception.Message) -ForegroundColor Red
    $exitCode = 1
}
finally {
    if ($script:IsolationRoot) {
        if ($KeepTempData) {
            Write-Log ("Сохранены временные файлы: {0}" -f $script:IsolationRoot)
        }
        else {
            Remove-Item -LiteralPath $script:IsolationRoot -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}
exit $exitCode
