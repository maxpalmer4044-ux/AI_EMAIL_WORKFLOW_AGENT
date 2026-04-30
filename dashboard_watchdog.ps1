$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$stdoutLog = Join-Path $projectRoot "outputs\dashboard_stdout.log"
$stderrLog = Join-Path $projectRoot "outputs\dashboard_stderr.log"
$serverScript = Join-Path $projectRoot "dashboard_server.py"

function Get-DashboardProcess {
    Get-CimInstance Win32_Process |
        Where-Object { $_.Name -like "python*" -and $_.CommandLine -like "*dashboard_server.py*" }
}

function Get-PythonPath {
    $appx = Get-AppxPackage -Name "PythonSoftwareFoundation.Python.3.13" -ErrorAction SilentlyContinue |
        Select-Object -First 1 -ExpandProperty InstallLocation
    if ($appx) {
        $pythonFromAppx = Join-Path $appx "python3.13.exe"
        if (Test-Path $pythonFromAppx) {
            return $pythonFromAppx
        }
    }

    $runningPython = Get-Process python3.13 -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Path
    if ($runningPython) {
        return $runningPython
    }

    $command = Get-Command python -ErrorAction SilentlyContinue
    if ($command -and $command.Source -and $command.Source -notlike '*\WindowsApps\python.exe') {
        return $command.Source
    }

    $fallbacks = @(
        "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe",
        "$env:ProgramFiles\WindowsApps\PythonSoftwareFoundation.Python.3.13_3.13.3568.0_x64__qbz5n2kfra8p0\python3.13.exe",
        "$env:LOCALAPPDATA\Microsoft\WindowsApps\python3.13.exe"
    )

    foreach ($candidate in $fallbacks) {
        if (Test-Path $candidate) {
            return $candidate
        }
    }

    throw "Python executable not found."
}

if (-not (Test-Path (Split-Path -Parent $stdoutLog))) {
    New-Item -ItemType Directory -Path (Split-Path -Parent $stdoutLog) | Out-Null
}

$python = Get-PythonPath
Write-Output ("Watchdog using Python at " + $python)

while ($true) {
    $existing = Get-DashboardProcess
    if ($existing) {
        Start-Sleep -Seconds 15
        continue
    }

    $process = Start-Process `
        -FilePath $python `
        -ArgumentList ('-u -B "' + $serverScript + '"') `
        -WorkingDirectory $projectRoot `
        -RedirectStandardOutput $stdoutLog `
        -RedirectStandardError $stderrLog `
        -WindowStyle Hidden `
        -PassThru

    Wait-Process -Id $process.Id
    Start-Sleep -Seconds 2
}
