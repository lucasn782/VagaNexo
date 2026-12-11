$script:commandPath = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\command.ps1')).Path
$script:backendRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
. $script:commandPath

Describe 'Resume local wrapper helpers' {
    It 'resolves the executable and working directory from the script root' {
        $paths = Resolve-ResumeLocalPaths -ScriptRoot $script:backendRoot

        $paths.WorkingDirectory | Should Be $script:backendRoot
        [IO.Path]::IsPathRooted($paths.PythonPath) | Should Be $true
        $paths.PythonPath | Should Match '[\\/]\.venv[\\/]Scripts[\\/]python\.exe$'
    }

    It 'fails before invoking the child if the working directory is unavailable' {
        $secure = ConvertTo-SecureString 'synthetic-only-token' -AsPlainText -Force
        $runner = { [int]0 }
        $paths = [PSCustomObject]@{
            WorkingDirectory = Join-Path $script:backendRoot 'missing-synthetic-directory'
            PythonPath = Join-Path $script:backendRoot '.venv\Scripts\python.exe'
        }

        { Invoke-ResumeLocalProcess -Paths $paths -SecureToken $secure -EnvironmentVariableName 'VAGANEXO_TEST_MISSING_DIR' -ProcessRunner $runner } | Should Throw
    }

    It 'restores an existing process variable and returns the child exit code' {
        $name = 'VAGANEXO_TEST_' + [Guid]::NewGuid().ToString('N')
        [Environment]::SetEnvironmentVariable($name, 'synthetic-previous-value', 'Process')
        $secure = ConvertTo-SecureString 'synthetic-only-token' -AsPlainText -Force
        $expectedBackendRoot = $script:backendRoot
        $expectedPythonPath = Join-Path $expectedBackendRoot '.venv\Scripts\python.exe'
        $runner = {
            param($ExecutablePath, $ProcessArguments, $WorkingDirectory)
            if ([Environment]::GetEnvironmentVariable($name, 'Process') -ne 'synthetic-only-token') {
                throw 'The synthetic process variable was not available to the child.'
            }
            if ($ExecutablePath -ne $expectedPythonPath) {
                throw 'The process executable was not resolved from the wrapper root.'
            }
            if ($ProcessArguments -notcontains '--max-tokens' -or $ProcessArguments -notcontains '1024') {
                throw 'The bounded token argument was not forwarded.'
            }
            if ($WorkingDirectory -ne $expectedBackendRoot) {
                throw 'The process working directory was not resolved from the wrapper root.'
            }
            [int]23
        }.GetNewClosure()

        try {
            $paths = Resolve-ResumeLocalPaths -ScriptRoot $script:backendRoot
            $result = Invoke-ResumeLocalProcess -Paths $paths -SecureToken $secure -EnvironmentVariableName $name -ProcessRunner $runner
            $result | Should Be 23
            [Environment]::GetEnvironmentVariable($name, 'Process') | Should Be 'synthetic-previous-value'
        }
        finally {
            [Environment]::SetEnvironmentVariable($name, $null, 'Process')
        }
    }

    It 'removes only its synthetic process variable when none existed before' {
        $name = 'VAGANEXO_TEST_' + [Guid]::NewGuid().ToString('N')
        $secure = ConvertTo-SecureString 'synthetic-only-token' -AsPlainText -Force
        $runner = {
            param($ExecutablePath, $ProcessArguments, $WorkingDirectory)
            if ([Environment]::GetEnvironmentVariable($name, 'Process') -ne 'synthetic-only-token') {
                throw 'The synthetic process variable was not available to the child.'
            }
            [int]0
        }.GetNewClosure()

        $paths = Resolve-ResumeLocalPaths -ScriptRoot $script:backendRoot
        $result = Invoke-ResumeLocalProcess -Paths $paths -SecureToken $secure -EnvironmentVariableName $name -ProcessRunner $runner

        $result | Should Be 0
        [Environment]::GetEnvironmentVariable($name, 'Process') | Should BeNullOrEmpty
    }

    It 'cleans up after a child failure without replacing the original failure' {
        $name = 'VAGANEXO_TEST_' + [Guid]::NewGuid().ToString('N')
        $secure = ConvertTo-SecureString 'synthetic-only-token' -AsPlainText -Force
        $originalLocation = (Get-Location).Path
        $runner = {
            param($ExecutablePath, $ProcessArguments, $WorkingDirectory)
            Pop-Location -ErrorAction Stop
            throw 'synthetic runner failure'
        }
        $paths = Resolve-ResumeLocalPaths -ScriptRoot $script:backendRoot
        $previousWarningPreference = $WarningPreference

        try {
            $WarningPreference = 'Stop'
            { Invoke-ResumeLocalProcess -Paths $paths -SecureToken $secure -EnvironmentVariableName $name -ProcessRunner $runner } | Should Throw 'synthetic runner failure'
            [Environment]::GetEnvironmentVariable($name, 'Process') | Should BeNullOrEmpty
            (Get-Location).Path | Should Be $originalLocation
        }
        finally {
            $WarningPreference = $previousWarningPreference
        }
    }
}
