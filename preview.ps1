param([switch]$NoBrowser)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$previewUrl = 'http://127.0.0.1:4173'

function Test-PreviewReady {
    & curl.exe --noproxy '*' --fail --silent --max-time 2 --output NUL "$previewUrl/api/v1/home/games"
    return $LASTEXITCODE -eq 0
}

Push-Location -LiteralPath $PSScriptRoot
$originalDatabaseUrl = $env:DATABASE_URL
$originalInspectionBrowser = $env:INSPECTION_BROWSER_EXECUTABLE
$originalPythonUtf8 = $env:PYTHONUTF8
try {
    if (-not (Test-PreviewReady)) {
        $python = Join-Path $PSScriptRoot 'backend\.venv\Scripts\python.exe'
        $backend = Join-Path $PSScriptRoot 'backend'
        if (-not (Test-Path -LiteralPath $python)) {
            & uv sync --locked --project $backend
            if ($LASTEXITCODE -ne 0) { throw 'Backend dependency installation failed.' }
        }

        $configured = & $python -c "from dotenv import dotenv_values; values = dotenv_values('.env'); print('\n'.join(key for key in ('DATABASE_URL', 'INSPECTION_BROWSER_EXECUTABLE') if values.get(key)))"
        if ($LASTEXITCODE -ne 0) { throw 'Could not read the project .env file.' }
        if (-not $env:DATABASE_URL -and $configured -notcontains 'DATABASE_URL') {
            $pgRoot = Join-Path $env:TEMP 'playspark-pg16'
            $pgCtl = Join-Path $pgRoot 'check\package\native\bin\pg_ctl.exe'
            $pgData = Join-Path $pgRoot 'validation-ascii'
            $schemaFile = Join-Path $env:TEMP 'playspark-restart\active-schema.txt'
            if (-not (Test-Path -LiteralPath $pgCtl) -or -not (Test-Path -LiteralPath $pgData) -or -not (Test-Path -LiteralPath $schemaFile)) {
                throw 'Set DATABASE_URL in .env to point to your PostgreSQL database.'
            }
            $schema = (Get-Content -LiteralPath $schemaFile -Raw).Trim()
            if ($schema -notmatch '^preview_[a-f0-9]{32}$') { throw 'The saved preview database schema is invalid.' }
            $env:DATABASE_URL = 'postgresql+psycopg://playspark@127.0.0.1:55432/playspark?options=' +
                [Uri]::EscapeDataString("-csearch_path=$schema")
            & $pgCtl status -D $pgData | Out-Null
            if ($LASTEXITCODE -ne 0) {
                & $pgCtl start -D $pgData -l (Join-Path $pgRoot 'preview-worker.log') -o '-h 127.0.0.1 -p 55432' -w
                if ($LASTEXITCODE -ne 0) { throw 'Could not start the local PostgreSQL database.' }
            }
        }

        if (-not $env:INSPECTION_BROWSER_EXECUTABLE -and $configured -notcontains 'INSPECTION_BROWSER_EXECUTABLE') {
            $programFiles = [Environment]::GetEnvironmentVariable('ProgramFiles(x86)')
            $edge = if ($programFiles) { Join-Path $programFiles 'Microsoft\Edge\Application\msedge.exe' }
            if ($edge -and (Test-Path -LiteralPath $edge)) {
                $env:INSPECTION_BROWSER_EXECUTABLE = $edge
            } else {
                & $python -m playwright install chromium
                if ($LASTEXITCODE -ne 0) { throw 'Chromium installation failed.' }
            }
        }
        if (-not (Test-Path -LiteralPath '.\frontend\node_modules\.bin\vite.cmd')) {
            & npm --prefix .\frontend ci
            if ($LASTEXITCODE -ne 0) { throw 'Frontend dependency installation failed.' }
        }
        & npm --prefix .\frontend run build
        if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }

        $env:PYTHONUTF8 = '1'
        $logs = New-Item -ItemType Directory -Path .\logs -Force
        $stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
        $stderr = Join-Path $logs.FullName "preview-$stamp.stderr.log"
        $launch = @{
            FilePath = $python
            ArgumentList = '-m', 'scripts.preview'
            WorkingDirectory = $backend
            WindowStyle = 'Hidden'
            RedirectStandardOutput = Join-Path $logs.FullName "preview-$stamp.stdout.log"
            RedirectStandardError = $stderr
            PassThru = $true
        }
        $process = Start-Process @launch

        $deadline = (Get-Date).AddSeconds(60)
        while (-not (Test-PreviewReady)) {
            if ($process.HasExited -or (Get-Date) -ge $deadline) {
                throw "Preview did not start. See $stderr"
            }
            Start-Sleep -Milliseconds 750
        }
    }

    Write-Output "PlaySpark: $previewUrl"
    if (-not $NoBrowser) { Start-Process $previewUrl }
} finally {
    $env:DATABASE_URL = $originalDatabaseUrl
    $env:INSPECTION_BROWSER_EXECUTABLE = $originalInspectionBrowser
    $env:PYTHONUTF8 = $originalPythonUtf8
    Pop-Location
}
