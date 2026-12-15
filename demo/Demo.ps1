param(
    [ValidateSet('Start','Stop','Reset','Check','Confirm','Reject','Sale','Return','SupplierReturn','Status','Workshop')]
    [string]$Action='Start',
    [switch]$Local,
    [switch]$NoBrowser,
    [switch]$Rebuild
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
if ($Local) {
    if ($Action -notin @('Start','Stop')) { throw 'Demo commands are disabled for the local warehouse.' }
    $project = 'vkr-apteka-local'
    $envFile = Join-Path $root '.env.local.generated'
    $env:VKR_WEB_PORT = '3000'
    $env:VKR_DEMO_MODE = '0'
} else {
    $project = 'vkr-apteka-demo'
    $envFile = Join-Path $PSScriptRoot '.env.generated'
    $env:VKR_WEB_PORT = '3300'
    $env:VKR_DEMO_MODE = '1'
}
$compose = @('compose','--project-name',$project,'--env-file',$envFile,'-f',(Join-Path $root 'compose.demo.yaml'))
function Invoke-Compose { & docker @compose @args; if ($LASTEXITCODE -ne 0) { throw "Docker command failed ($LASTEXITCODE)." } }
$mutex = New-Object System.Threading.Mutex($false, 'Local\VkrAptekaDemo')
if (-not $mutex.WaitOne(0)) { throw 'Another demo action is running. Please wait.' }
try {
    & docker info --format '{{.ServerVersion}}'
    if ($LASTEXITCODE -ne 0) { throw 'Start Docker Desktop (Linux containers) first.' }
    if (-not (Test-Path $envFile)) {
        if ($Action -ne 'Start') { throw 'Run Start.cmd first.' }
        $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        $content = foreach ($key in @('DEMO_DB_PASSWORD','DEMO_SESSION_SECRET','DEMO_MDLP_KEY','DEMO_EVOTOR_KEY')) {
            $bytes = New-Object byte[] 32
            $rng.GetBytes($bytes)
            $value = -join ($bytes | ForEach-Object { $_.ToString('x2') })
            "$key=$value"
        }
        $rng.Dispose()
        [IO.File]::WriteAllLines($envFile, $content)
    }
    switch ($Action) {
        'Start' {
            $images = Invoke-Compose config --images
            $cached = & docker image ls --format '{{.Repository}}:{{.Tag}}'
            if ($LASTEXITCODE -ne 0) { throw 'Could not list Docker images.' }
            $archive = Join-Path $root 'apteka-images-1.2.tar'
            $missing = $images | Where-Object { $_ -notin $cached }
            if ($missing -and !$Rebuild -and (Test-Path -LiteralPath $archive)) {
                & docker image load --input $archive
                if ($LASTEXITCODE -ne 0) { throw 'Could not load apteka-images-1.2.tar.' }
            } else {
                if ($Rebuild -or ($missing | Where-Object { $_ -ne 'postgres:17' })) {
                    Invoke-Compose build demo-api demo-web
                }
                if ('postgres:17' -notin $cached) { Invoke-Compose pull demo-db }
            }
            Invoke-Compose up -d --no-build --pull never --wait --wait-timeout 240
            if ($Local) {
                Invoke-Compose exec demo-api python -m app.users.bootstrap --if-empty manager
                Write-Host 'Local warehouse: http://localhost:3000'
                if (!$NoBrowser) { Start-Process 'http://localhost:3000' }
                return
            }
            Invoke-Compose run --rm --pull never demo-tools seed
            $encoded = & docker @compose run --rm -T --pull never demo-tools export
            if ($LASTEXITCODE -ne 0) { throw 'Could not export invoice.' }
            $folder = Join-Path $PSScriptRoot 'generated'
            New-Item -ItemType Directory -Force $folder | Out-Null
            [IO.File]::WriteAllBytes((Join-Path $folder 'D-08.xml'), [Convert]::FromBase64String(($encoded -join '')))
            Write-Host 'Demo: http://localhost:3300   pharmacist: pharm / pharm-demo   manager: manager / manager-demo'
            if (!$NoBrowser) { Start-Process 'http://localhost:3300' }
        }
        'Stop' { Invoke-Compose stop }
        'Reset' {
            Write-Host 'This deletes ONLY the vkr-apteka-demo database and simulator history.'
            $confirmation = Read-Host 'Type RESET DEMO to confirm'
            if ($confirmation -cne 'RESET DEMO') { Write-Host 'Cancelled.'; return }
            Invoke-Compose down --volumes --remove-orphans
            Write-Host 'Demo cleared. Run Start.cmd to create a fresh scenario.'
        }
        default {
            $command = $Action.ToLowerInvariant()
            if ($Action -eq 'SupplierReturn') { $command = 'supplier-return' }
            Invoke-Compose run --rm -T --interactive=false --pull never -e PYTHONUNBUFFERED=1 demo-tools $command
        }
    }
} catch {
    Write-Host $_ -ForegroundColor Red
    exit 1
} finally {
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
