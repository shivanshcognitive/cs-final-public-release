# Prompts once. Do not paste a key into this file.
& {
    $ErrorActionPreference = 'Stop'
    $projectRoot = Split-Path -Parent $PSScriptRoot
    $projectPython = Join-Path $projectRoot '.venv-rag\Scripts\python.exe'
    $projectRunner = Join-Path $PSScriptRoot 'test_luna_service_live.py'
    if (-not (Test-Path -LiteralPath $projectPython)) { throw 'Project Python environment is missing.' }
    $previousKey = [Environment]::GetEnvironmentVariable('OPENROUTER_API_KEY', 'Process')
    $privateKey = Read-Host 'Enter your capped OpenRouter key ONCE (hidden)' -AsSecureString
    $keyPointer = [IntPtr]::Zero
    try {
        $keyPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($privateKey)
        [Environment]::SetEnvironmentVariable('OPENROUTER_API_KEY', [Runtime.InteropServices.Marshal]::PtrToStringBSTR($keyPointer), 'Process')
        & $projectPython -B -X utf8 $projectRunner
        if ($LASTEXITCODE -ne 0) { throw 'Live check stopped. Review saved results before another attempt.' }
    }
    finally {
        [Environment]::SetEnvironmentVariable('OPENROUTER_API_KEY', $previousKey, 'Process')
        if ($keyPointer -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($keyPointer) }
        $privateKey.Dispose()
    }
}
