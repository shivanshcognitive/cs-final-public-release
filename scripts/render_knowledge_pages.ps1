param([string]$ProjectRoot = (Join-Path $PSScriptRoot '..'), [string]$ConfigPath = '')
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null
[Windows.Data.Pdf.PdfDocument,Windows.Data.Pdf,ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime] | Out-Null
function Await-Result($Operation, [Type]$ResultType) {
    $method = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1
    $task = $method.MakeGenericMethod($ResultType).Invoke($null,@($Operation))
    $task.GetAwaiter().GetResult()
}
function Await-Action($Operation) {
    $method = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and -not $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction'
    } | Select-Object -First 1
    $task = $method.Invoke($null,@($Operation))
    $task.GetAwaiter().GetResult() | Out-Null
}
$root = (Resolve-Path -LiteralPath $ProjectRoot).Path
$destination = Join-Path $root 'artifacts/knowledge/corpus-review-v2/previews'
New-Item -ItemType Directory -Path $destination -Force | Out-Null
$specs = @(
    @{Id='IFRC-02';Path='knowledge/sources/public/ifrc/pape-key-messages-2018.pdf';Pages=@(68..75)+@(99..105)},
    @{Id='WB-01';Path='knowledge/sources/public/worldbank/lifelines-resilient-infrastructure-2019.pdf';Pages=@(48)},
    @{Id='IFRC-01';Path='knowledge/sources/public/ifrc/contingency-planning-guide-2025.pdf';Pages=@(16,21,26,28,30)}
)
function Contained-Path([string]$Relative) {
    $resolved = [IO.Path]::GetFullPath((Join-Path $root $Relative))
    if (-not $resolved.StartsWith($root + [IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)) {
        throw 'Configured path escapes project root'
    }
    return $resolved
}
if ($ConfigPath) {
    $configFile = Contained-Path $ConfigPath
    $config = Get-Content -LiteralPath $configFile -Raw | ConvertFrom-Json
    $destination = Contained-Path ($config.output_directory + '/previews')
    $specs = @($config.render_sources | ForEach-Object {
        @{Id=$_.document_id;Path=$_.source_path;Pages=@($_.pages)}
    })
    foreach ($spec in $specs) { Contained-Path $spec.Path | Out-Null }
    New-Item -ItemType Directory -Path $destination -Force | Out-Null
}
if (Test-Path -LiteralPath (Join-Path $destination '../preview-manifest.json')) {
    throw 'Refusing to overwrite existing preview manifest'
}
$records = @()
foreach ($spec in $specs) {
    $source = Join-Path $root $spec.Path
    $file = Await-Result ([Windows.Storage.StorageFile]::GetFileFromPathAsync($source)) ([Windows.Storage.StorageFile])
    $pdf = Await-Result ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($file)) ([Windows.Data.Pdf.PdfDocument])
    $hash = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash.ToLowerInvariant()
    foreach ($number in $spec.Pages) {
        $target = Join-Path $destination ($spec.Id + '-page-' + $number + '.png')
        if (Test-Path -LiteralPath $target) { throw "Refusing to overwrite preview: $target" }
        $page = $pdf.GetPage([uint32]($number-1))
        $stream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
        try {
            Await-Action ($page.RenderToStreamAsync($stream))
            $stream.Seek(0)
            $inputStream = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($stream)
            $outputStream = [System.IO.File]::Open($target,[System.IO.FileMode]::CreateNew)
            try { $inputStream.CopyTo($outputStream) } finally { $outputStream.Dispose() }
        } finally { $page.Dispose(); $stream.Dispose() }
        $records += [pscustomobject]@{document_id=$spec.Id;pdf_page=$number;source_path=$spec.Path;source_sha256=$hash;preview_path=('previews/'+[IO.Path]::GetFileName($target));preview_sha256=(Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLowerInvariant()}
        Write-Output ($spec.Id + ' PDF page ' + $number)
    }
}
$records | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $destination '../preview-manifest.json') -Encoding UTF8
