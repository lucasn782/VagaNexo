function Resolve-ResumeLocalPaths {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)]
        [string]$ScriptRoot
    )

    $resolvedRoot = Resolve-Path -LiteralPath $ScriptRoot -ErrorAction Stop
    $rootItem = Get-Item -LiteralPath $resolvedRoot.Path -ErrorAction Stop
    if (-not $rootItem.PSIsContainer) {
        throw 'The wrapper root is not a directory.'
    }

    $pythonPath = Join-Path -Path $rootItem.FullName -ChildPath '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
        throw 'The local Python executable is unavailable.'
    }

    [PSCustomObject]@{
        WorkingDirectory = $rootItem.FullName
        PythonPath       = (Resolve-Path -LiteralPath $pythonPath -ErrorAction Stop).Path
    }
}

function Invoke-ResumeLocalProcess {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)]
        [PSCustomObject]$Paths,

        [Parameter(Mandatory)]
        [Security.SecureString]$SecureToken,

        [string]$EnvironmentVariableName = 'AI_API_KEY',

        [scriptblock]$ProcessRunner = {
            param($ExecutablePath, $ProcessArguments, $WorkingDirectory)
            $process = Start-Process `
                -FilePath $ExecutablePath `
                -ArgumentList $ProcessArguments `
                -WorkingDirectory $WorkingDirectory `
                -Wait `
                -PassThru `
                -NoNewWindow `
                -ErrorAction Stop
            [int]$process.ExitCode
        }
    )

    $previousValue = [Environment]::GetEnvironmentVariable($EnvironmentVariableName, 'Process')
    $hadPreviousValue = $null -ne $previousValue

    $arguments = @(
        '-m', 'examples.resume_local',
        '--base-url', 'http://127.0.0.1:1234/v1',
        '--model', 'prism-ml/bonsai-27b',
        '--run-local',
        '--disable-thinking',
        '--max-tokens', '1024',
        '--timeout-seconds', '180'
    )
    $pointer = [IntPtr]::Zero
    $plainToken = $null
    $environmentChanged = $false
    $locationPushed = $false
    $exitCode = 1
    $originalError = $null
    $cleanupFailures = [System.Collections.Generic.List[string]]::new()

    try {
        Push-Location -LiteralPath $Paths.WorkingDirectory -ErrorAction Stop
        $locationPushed = $true

        $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecureToken)
        $plainToken = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
        [Environment]::SetEnvironmentVariable($EnvironmentVariableName, $plainToken, 'Process')
        $environmentChanged = $true
        $plainToken = $null

        $runnerResult = & $ProcessRunner $Paths.PythonPath $arguments $Paths.WorkingDirectory
        if ($null -eq $runnerResult -or $runnerResult -isnot [int]) {
            throw 'The local process did not return an exit code.'
        }
        $exitCode = $runnerResult
    }
    catch {
        $originalError = $_
    }
    finally {
        $plainToken = $null

        if ($pointer -ne [IntPtr]::Zero) {
            try {
                [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
            }
            catch {
                $cleanupFailures.Add('native secret buffer')
            }
        }

        if ($environmentChanged) {
            try {
                if ($hadPreviousValue) {
                    [Environment]::SetEnvironmentVariable($EnvironmentVariableName, $previousValue, 'Process')
                }
                else {
                    [Environment]::SetEnvironmentVariable($EnvironmentVariableName, $null, 'Process')
                }
            }
            catch {
                $cleanupFailures.Add('process environment')
            }
        }

        if ($locationPushed) {
            try {
                Pop-Location -ErrorAction Stop
            }
            catch {
                $cleanupFailures.Add('working directory')
            }
        }

        try {
            $SecureToken.Dispose()
        }
        catch {
            $cleanupFailures.Add('secure input')
        }
    }

    if ($cleanupFailures.Count -gt 0) {
        $failedParts = $cleanupFailures -join ', '
        try {
            Write-Warning "Local wrapper cleanup reported a failure in: $failedParts."
        }
        catch {
            # Warning preferences must not replace the child exit code or original error.
        }
    }

    if ($null -ne $originalError) {
        throw $originalError
    }

    $exitCode
}

if ($MyInvocation.InvocationName -ne '.') {
    $secureToken = $null
    $exitCode = 1

    try {
        $paths = Resolve-ResumeLocalPaths -ScriptRoot $PSScriptRoot
        $secureToken = Read-Host 'Token local do LM Studio' -AsSecureString
        $exitCode = Invoke-ResumeLocalProcess -Paths $paths -SecureToken $secureToken
    }
    catch {
        [Console]::Error.WriteLine('Resume local execution failed.')
    }

    "RESUME_EXIT_CODE=$exitCode"
    exit $exitCode
}
