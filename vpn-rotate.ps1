<#
.SYNOPSIS
    Rotates the active OpenCode Router/Xray node to a new egress IP.

.DESCRIPTION
    Called by the OpenCode plugin (vpn-rotate.ts) when a free-tier 429 hits, or
    manually. Serialized with a named mutex, picks the next subscription node,
    activates it through the local router API, verifies the proxy ports and the
    new egress IP, and skips dead nodes or nodes that share the current IP.

    Prints one JSON object to stdout. Diagnostics go to rotate.log.
#>
[CmdletBinding()]
param(
    [string]$SubscriptionUrl = '',
    [string]$RouterUrl = 'http://127.0.0.1:3000',
    [string]$Hwid = 'opencode-router-windows',
    [string]$StatePath = '',
    [string]$LogPath = '',
    [int]$MaxNodesToTry = 8,
    [int]$MinIntervalMs = 1000,
    [string]$Reason = 'manual',
    [switch]$DryRun,
    [switch]$RefreshSubscription
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$OutputEncoding = [Text.Encoding]::UTF8

if (-not $StatePath) {
    $StatePath = Join-Path $env:LOCALAPPDATA 'OpenCodeVPN\rotate-state.json'
}
if (-not $LogPath) {
    $LogPath = Join-Path $env:LOCALAPPDATA 'OpenCodeVPN\rotate.log'
}
$stateDir = Split-Path -Path $StatePath -Parent
if ($stateDir -and -not (Test-Path -LiteralPath $stateDir)) {
    New-Item -ItemType Directory -Force -Path $stateDir | Out-Null
}
$script:BadNodesFile = Join-Path $stateDir 'bad-nodes.json'

# The GUI stores the active subscription here. Fall back to the environment
# variable OPENCODE_VPN_SUBSCRIPTION_URL when no state file exists.
$script:SubscriptionFile = Join-Path $env:LOCALAPPDATA 'OpenCodeVPN\subscription-active.json'
$script:ActiveConfigIds = @()
$script:SubscriptionKey = ''
$script:SubscriptionName = 'Subscription'
$activeId = ''
$activeName = ''
$activeUrl = ''
$activeUpdatedAt = ''
$activeConfigIds = @()
if (Test-Path -LiteralPath $script:SubscriptionFile) {
    try {
        $activeFile = Get-Content -LiteralPath $script:SubscriptionFile -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($activeFile.PSObject.Properties['id']) { $activeId = [string]$activeFile.id }
        if ($activeFile.PSObject.Properties['name']) { $activeName = [string]$activeFile.name }
        if ($activeFile.PSObject.Properties['url']) { $activeUrl = [string]$activeFile.url }
        if ($activeFile.PSObject.Properties['updatedAt']) { $activeUpdatedAt = [string]$activeFile.updatedAt }
        if ($activeFile.PSObject.Properties['configIds']) {
            $activeConfigIds = @($activeFile.configIds | ForEach-Object { [int]$_ })
        }
    }
    catch {
        $activeName = ''
        $activeUrl = ''
        $activeConfigIds = @()
    }
}
if (-not $SubscriptionUrl) {
    if ($activeUrl) {
        $SubscriptionUrl = $activeUrl
    }
    else {
        $SubscriptionUrl = [string]$env:OPENCODE_VPN_SUBSCRIPTION_URL
    }
}
if (-not $SubscriptionUrl) {
    @{
        ok      = $false
        rotated = $false
        error   = 'subscription URL is not configured: pass -SubscriptionUrl or add an active subscription in the GUI'
    } | ConvertTo-Json -Depth 6 -Compress
    exit 1
}
if ($activeName) {
    $script:SubscriptionName = $activeName
}
if ($activeUrl -and $activeUrl -eq $SubscriptionUrl) {
    $script:ActiveConfigIds = $activeConfigIds
    $script:SubscriptionKey = '{0}|{1}|{2}' -f $activeId, $activeUpdatedAt, $SubscriptionUrl
}
else {
    $script:SubscriptionKey = 'url|' + $SubscriptionUrl
}

function Write-Log {
    param([string]$Message)
    try {
        $line = '[{0}] [{1}] {2}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss.fff'), $Reason, $Message
        Add-Content -LiteralPath $LogPath -Value $line -Encoding UTF8
    }
    catch {
        # Logging must never break rotation.
    }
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
        TimeoutSec  = 30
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
        if ($_.ErrorDetails -and $_.ErrorDetails.Message) {
            $detail += ' ' + $_.ErrorDetails.Message
        }
        throw "router ${Method} ${Path}: $detail"
    }
}

function ConvertTo-Hash {
    param($Object)
    $hash = @{}
    if ($null -eq $Object) { return $hash }
    if ($Object -is [hashtable]) { return $Object }
    foreach ($property in $Object.PSObject.Properties) {
        $hash[$property.Name] = $property.Value
    }
    return $hash
}

function Read-State {
    if (-not (Test-Path -LiteralPath $StatePath)) { return @{} }
    try {
        $raw = Get-Content -LiteralPath $StatePath -Raw -Encoding UTF8 | ConvertFrom-Json
        $state = @{}
        foreach ($property in $raw.PSObject.Properties) {
            $state[$property.Name] = $property.Value
        }
        $state['nodeIps'] = ConvertTo-Hash $state['nodeIps']
        $state['failures'] = ConvertTo-Hash $state['failures']
        if ($null -eq $state['candidates']) { $state['candidates'] = @() }
        if ($null -eq $state['history']) { $state['history'] = @() }
        return $state
    }
    catch {
        Write-Log ("state read failed, starting clean: " + $_.Exception.Message)
        return @{ candidates = @(); nodeIps = @{}; failures = @{}; history = @() }
    }
}

function Save-State {
    param([hashtable]$State)
    try {
        $json = $State | ConvertTo-Json -Depth 8
        $tmp = $StatePath + '.tmp'
        Set-Content -LiteralPath $tmp -Value $json -Encoding UTF8
        Move-Item -LiteralPath $tmp -Destination $StatePath -Force
    }
    catch {
        Write-Log ("state save failed: " + $_.Exception.Message)
    }
}

function Get-BadNodes {
    $result = @{}
    if (-not (Test-Path -LiteralPath $script:BadNodesFile)) { return $result }
    try {
        $raw = Get-Content -LiteralPath $script:BadNodesFile -Raw -Encoding UTF8 | ConvertFrom-Json
        $nowUnix = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
        if ($raw.PSObject.Properties['nodes']) {
            foreach ($property in $raw.nodes.PSObject.Properties) {
                try {
                    $until = [double]$property.Value
                }
                catch {
                    continue
                }
                if ($until -gt $nowUnix) {
                    $result[[string]$property.Name] = $until
                }
            }
        }
    }
    catch {
        # A malformed cache must never block rotation.
    }
    return $result
}

function Test-Port {
    param([int]$Port)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $async = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
        if (-not $async.AsyncWaitHandle.WaitOne(250)) { return $false }
        $client.EndConnect($async)
        return $true
    }
    catch {
        return $false
    }
    finally {
        $client.Close()
    }
}

function Get-ProxyIp {
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if (-not $curl) { return $null }
    for ($attempt = 1; $attempt -le 2; $attempt++) {
        try {
            $ip = & $curl.Source --silent --show-error `
                --proxy 'http://127.0.0.1:10809' --noproxy '' `
                --connect-timeout 3 --max-time 5 'https://api.ipify.org' 2>$null
            if ($LASTEXITCODE -eq 0) {
                $ip = ([string]($ip | Out-String)).Trim()
                if ($ip -match '^(\d{1,3}\.){3}\d{1,3}$' -or $ip -match '^[0-9a-fA-F:]+$') {
                    return $ip
                }
            }
        }
        catch {
            # transient reset while xray is starting
        }
        if ($attempt -lt 2) { Start-Sleep -Milliseconds 250 }
    }
    return $null
}

function Stop-RouterXray {
    try {
        $null = Invoke-Router -Method Post -Path '/api/vpn/disconnect' -Body @{}
    }
    catch {
        # process cleanup below still handles a stale router state
    }

    $processes = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object {
            [string]$_.Name -like 'xray*' -and
            [string]$_.ExecutablePath -like '*OpenCode-Router*xray.exe' -and
            [string]$_.CommandLine -like '*OpenCode-Router*active-xray-config.json*'
        })
    foreach ($process in $processes) {
        Write-Log ("killing stale xray PID {0}" -f $process.ProcessId)
        & taskkill.exe /PID $process.ProcessId /T /F 2>$null | Out-Null
    }

    $deadline = [DateTime]::UtcNow.AddSeconds(5)
    do {
        if (-not (Test-Port 10808) -and -not (Test-Port 10809)) { return }
        Start-Sleep -Milliseconds 100
    } while ([DateTime]::UtcNow -lt $deadline)
    throw 'local xray ports 10808/10809 are still busy; rotation aborted'
}

function Get-SubscriptionLines {
    $agents = @(
        @{ UserAgent = 'v2raytun/android'; Hwid = $Hwid },
        @{ UserAgent = 'v2rayNG/1.8.5'; Hwid = '' },
        @{ UserAgent = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'; Hwid = '' }
    )
    $lastError = 'subscription returned no working links'
    foreach ($agent in $agents) {
        $headers = @{
            'User-Agent' = $agent.UserAgent
            'Accept'     = 'text/plain, */*'
        }
        if ($agent.Hwid) { $headers['X-HWID'] = $agent.Hwid }
        try {
            $response = Invoke-WebRequest -Uri $SubscriptionUrl -Headers $headers -UseBasicParsing -TimeoutSec 30
            $content = [string]$response.Content
        }
        catch {
            $lastError = $_.Exception.Message
            continue
        }
        if ($content -notmatch '://' -and $content.Length -gt 30) {
            try {
                $clean = ($content.Trim() -replace '\s', '').Replace('-', '+').Replace('_', '/')
                switch ($clean.Length % 4) {
                    2 { $clean += '==' }
                    3 { $clean += '=' }
                }
                $decoded = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($clean))
                if ($decoded -match '://') { $content = $decoded }
            }
            catch {
                # leave as-is; the filter below reports an empty list
            }
        }
        $links = @($content -split '[\r\n]+' |
            ForEach-Object { $_.Trim() } |
            Where-Object {
                $_ -match '^(vless|vmess|trojan|ss)://' -and
                $_ -notmatch '0\.0\.0\.0:1' -and
                $_ -notmatch '00000000-0000-0000-0000-000000000000'
            })
        if ($links.Count -gt 0) { return $links }
        $lastError = 'subscription returned no working links for ' + $agent.UserAgent
    }
    throw $lastError
}

function Resolve-CandidateIds {
    param([string[]]$Lines)
    $ids = New-Object System.Collections.Generic.List[int]
    $seen = @{}
    foreach ($line in $Lines) {
        try { $uri = [Uri]$line } catch { continue }
        if ($uri.Scheme -notin @('vless', 'trojan')) { continue }
        $hostName = $uri.Host.Trim('[', ']')
        $port = $uri.Port
        if ($port -le 0 -or -not $hostName) { continue }
        $key = '{0}|{1}' -f $hostName, $port
        if ($seen.ContainsKey($key)) { continue }
        $seen[$key] = $true

        $path = '/api/configs?limit=100&search=' + [Uri]::EscapeDataString($hostName)
        try { $result = Invoke-Router -Method Get -Path $path } catch { continue }
        foreach ($item in @($result.items)) {
            $itemHost = ([string]$item.address).Trim('[', ']')
            if ($itemHost -ieq $hostName -and [int]$item.port -eq $port) {
                $id = [int]$item.id
                if (-not $ids.Contains($id)) { $ids.Add($id) }
                break
            }
        }
    }
    return $ids.ToArray()
}

function Update-Candidates {
    param([hashtable]$State, [bool]$Force)
    $now = [DateTime]::UtcNow
    if ([string]$State['subscriptionKey'] -ne $script:SubscriptionKey) {
        $State['subscriptionKey'] = $script:SubscriptionKey
        $State['subscriptionName'] = $script:SubscriptionName
        if ($script:ActiveConfigIds.Count -gt 0) {
            $State['candidates'] = @($script:ActiveConfigIds)
            $State['candidatesAt'] = $now.ToString('o')
            Write-Log ("candidates loaded from active subscription: {0} nodes" -f $script:ActiveConfigIds.Count)
        }
        else {
            $State['candidates'] = @()
            $State['candidatesAt'] = $null
        }
    }
    $needRefresh = $Force -or -not $State['candidates'] -or $State['candidates'].Count -eq 0
    if (-not $needRefresh -and $State['candidatesAt']) {
        try {
            $age = ($now - [DateTime]::Parse([string]$State['candidatesAt']).ToUniversalTime()).TotalHours
            if ($age -gt 12) { $needRefresh = $true }
        }
        catch { $needRefresh = $true }
    }
    if (-not $needRefresh) { return }

    try {
        $lines = Get-SubscriptionLines
        if ($lines.Count -eq 0) { throw 'subscription returned no working links' }
        $importName = if ($script:SubscriptionName) { $script:SubscriptionName + ' auto' } else { 'Subscription auto' }
        $import = Invoke-Router -Method Post -Path '/api/configs/import' -Body @{
            rawText = ($lines -join "`n")
            name    = $importName
        }
        $ids = @(Resolve-CandidateIds -Lines $lines)
        if ($ids.Count -eq 0 -and $script:ActiveConfigIds.Count -gt 0) {
            $ids = @($script:ActiveConfigIds)
        }
        if ($ids.Count -eq 0) { throw 'no imported subscription nodes found in router' }
        $State['candidates'] = $ids
        $State['candidatesAt'] = $now.ToString('o')
        Write-Log ("candidates refreshed for {0}: {1} nodes (imported={2}, duplicates={3})" -f $script:SubscriptionName, $ids.Count, $import.imported, $import.duplicates)
    }
    catch {
        Write-Log ("subscription refresh failed: " + $_.Exception.Message)
        if (-not $State['candidates'] -or $State['candidates'].Count -eq 0) { throw }
    }
}

$started = [DateTime]::UtcNow
$mutex = New-Object System.Threading.Mutex($false, 'Local\OpenCodeVpnRotate')
$hasLock = $false
$state = $null
$output = $null

try {
    $hasLock = $mutex.WaitOne(120000)
    if (-not $hasLock) { throw 'rotation mutex timeout (another rotation is still running)' }

    $state = Read-State
    $now = [DateTime]::UtcNow

    # Coalesce duplicate 429 hooks from two servers/plugin instances.
    if (-not $DryRun -and $state['lastRotateAt'] -and $state['lastResult']) {
        try {
            $lastAt = [DateTime]::Parse([string]$state['lastRotateAt']).ToUniversalTime()
            $lastResult = ConvertTo-Hash $state['lastResult']
            if ((($now - $lastAt).TotalMilliseconds -lt $MinIntervalMs) -and $lastResult['ok']) {
                $lastResult['shared'] = $true
                Write-Log ("coalesced with rotation {0} ms ago" -f [int](($now - $lastAt).TotalMilliseconds))
                $lastResult | ConvertTo-Json -Depth 6 -Compress
                return
            }
        }
        catch {
            # ignore malformed lastResult
        }
    }

    $status = Invoke-Router -Method Get -Path '/api/status'
    $active = $status.activeConnection
    $activeId = if ($null -ne $active) { [int]$active.id } else { 0 }
    Write-Log ("start: activeId={0} reason={1} dryRun={2}" -f $activeId, $Reason, [bool]$DryRun)

    Update-Candidates -State $state -Force ([bool]$RefreshSubscription)
    if ($activeId -gt 0 -and ($state['candidates'] -notcontains $activeId)) {
        Update-Candidates -State $state -Force $true
    }
    $candidates = @($state['candidates'] | ForEach-Object { [int]$_ })
    if ($candidates.Count -eq 0) { throw 'candidate list is empty' }

    $currentIp = Get-ProxyIp
    if (-not $currentIp) { $currentIp = [string]$state['currentIp'] }
    if ($currentIp) { $state['currentIp'] = $currentIp }

    $startIndex = [Array]::IndexOf([int[]]$candidates, $activeId)
    if ($startIndex -lt 0) { $startIndex = -1 }

    if ($DryRun) {
        $plan = @()
        for ($step = 1; $step -le $candidates.Count; $step++) {
            $idx = ($startIndex + $step) % $candidates.Count
            $plan += [int]$candidates[$idx]
        }
        $output = @{
            ok         = $true
            dryRun     = $true
            activeId   = $activeId
            currentIp  = $currentIp
            candidates = $candidates
            plan       = $plan
        }
        $output | ConvertTo-Json -Depth 6 -Compress
        return
    }

    $tried = @{}
    $attempts = 0
    $result = $null
    $count = $candidates.Count
    $badNodes = Get-BadNodes
    $skipBad = ($badNodes.Count -gt 0 -and $badNodes.Count -lt $count)

    for ($step = 1; $step -le $count -and $attempts -lt $MaxNodesToTry; $step++) {
        $idx = ($startIndex + $step) % $count
        $id = [int]$candidates[$idx]
        if ($id -eq $activeId) { continue }
        if ($tried.ContainsKey($id)) { continue }
        $tried[$id] = $true

        if ($state['failures'].ContainsKey([string]$id)) {
            try {
                $failedAt = [DateTime]::Parse([string]$state['failures'][[string]$id]).ToUniversalTime()
                if (($now - $failedAt).TotalMinutes -lt 10) {
                    Write-Log ("skip node {0}: failed recently" -f $id)
                    continue
                }
            }
            catch {
                $state['failures'].Remove([string]$id)
            }
        }

        if ($skipBad -and $badNodes.ContainsKey([string]$id)) {
            Write-Log ("skip node {0}: recent egress failure" -f $id)
            continue
        }

        if ($currentIp -and $state['nodeIps'].ContainsKey([string]$id) -and [string]$state['nodeIps'][[string]$id] -eq $currentIp) {
            Write-Log ("skip node {0}: known same egress IP {1}" -f $id, $currentIp)
            continue
        }

        $attempts++
        try {
            Stop-RouterXray
            $activate = Invoke-Router -Method Post -Path ("/api/configs/{0}/activate" -f $id) -Body @{}
            if (-not $activate.success) { throw 'activate returned success=false' }

            $deadline = [DateTime]::UtcNow.AddSeconds(5)
            do {
                if ((Test-Port 10808) -and (Test-Port 10809)) { break }
                Start-Sleep -Milliseconds 100
            } while ([DateTime]::UtcNow -lt $deadline)
            if (-not ((Test-Port 10808) -and (Test-Port 10809))) {
                throw 'ports 10808/10809 did not open'
            }

            $newIp = Get-ProxyIp
            if (-not $newIp) { throw 'egress IP check failed through proxy' }

            if ($currentIp -and $newIp -eq $currentIp) {
                $state['nodeIps'][[string]$id] = $newIp
                Write-Log ("node {0} gives the same egress IP {1}; trying next" -f $id, $newIp)
                continue
            }

            $state['currentId'] = $id
            $state['currentIp'] = $newIp
            $state['nodeIps'][[string]$id] = $newIp
            if ($state['failures'].ContainsKey([string]$id)) { $state['failures'].Remove([string]$id) }
            $state['lastRotateAt'] = [DateTime]::UtcNow.ToString('o')

            $history = @($state['history'])
            $history += @{
                at     = [DateTime]::UtcNow.ToString('o')
                fromId = $activeId
                toId   = $id
                fromIp = $currentIp
                toIp   = $newIp
                reason = $Reason
            }
            if ($history.Count -gt 50) { $history = @($history | Select-Object -Last 50) }
            $state['history'] = $history

            $result = @{
                ok       = $true
                rotated  = $true
                fromId   = $activeId
                toId     = $id
                fromIp   = $currentIp
                toIp     = $newIp
                attempts = $attempts
                ms       = [int](([DateTime]::UtcNow - $started).TotalMilliseconds)
            }
            $state['lastResult'] = $result
            Write-Log ("rotated {0} -> {1} | IP {2} -> {3} | attempts={4} | {5} ms" -f $activeId, $id, $currentIp, $newIp, $attempts, $result['ms'])
            break
        }
        catch {
            $state['failures'][[string]$id] = [DateTime]::UtcNow.ToString('o')
            Write-Log ("node {0} failed: {1}" -f $id, $_.Exception.Message)
        }
    }

    if ($null -eq $result) {
        $result = @{
            ok       = $false
            rotated  = $false
            fromId   = $activeId
            fromIp   = $currentIp
            attempts = $attempts
            error    = 'no working node with a fresh egress IP found'
            ms       = [int](([DateTime]::UtcNow - $started).TotalMilliseconds)
        }
        $state['lastResult'] = $result
        Write-Log ("rotation failed after {0} attempts" -f $attempts)
    }
    $output = $result
}
catch {
    $message = $_.Exception.Message
    Write-Log ("error: " + $message)
    $output = @{ ok = $false; rotated = $false; error = $message }
}
finally {
    if ($null -ne $state) { Save-State -State $state }
    if ($hasLock) { try { $mutex.ReleaseMutex() } catch {} }
    $mutex.Dispose()
}

if ($null -ne $output) {
    $output | ConvertTo-Json -Depth 6 -Compress
}
