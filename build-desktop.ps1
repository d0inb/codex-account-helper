# Build the optional Windows x64 tray application. The web UI needs no SDK.
[CmdletBinding()]
param([string]$SdkPackage)
$ErrorActionPreference = 'Stop'
$desktop = Join-Path $PSScriptRoot 'desktop'
$version = '1.0.4370.26'
$name = "microsoft.web.webview2.$version.nupkg"
$sha256 = '1c0dacac84b70109b3fd42f90c53a0ba942abc3a87590d7a4e0ccd86e4a06cf4'
$work = Join-Path $PSScriptRoot 'work\desktop-build'
New-Item -ItemType Directory -Force -Path $work | Out-Null
if (-not $SdkPackage) {
    $SdkPackage = Join-Path $work $name
    if (-not (Test-Path -LiteralPath $SdkPackage)) {
        $url = "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$version/$name"
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile "$SdkPackage.part"
        if ((Get-FileHash -LiteralPath "$SdkPackage.part" -Algorithm SHA256).Hash -ne $sha256) {
            throw 'Downloaded WebView2 SDK checksum mismatch.'
        }
        Move-Item -LiteralPath "$SdkPackage.part" -Destination $SdkPackage
    }
}
$SdkPackage = (Resolve-Path -LiteralPath $SdkPackage).Path
if ((Get-FileHash -LiteralPath $SdkPackage -Algorithm SHA256).Hash -ne $sha256) {
    throw "Expected the original Microsoft.Web.WebView2 $version NuGet package."
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [IO.Compression.ZipFile]::OpenRead($SdkPackage)
try {
    foreach ($entry in @('lib/net462/Microsoft.Web.WebView2.Core.dll',
                           'lib/net462/Microsoft.Web.WebView2.WinForms.dll',
                           'runtimes/win-x64/native/WebView2Loader.dll',
                           'LICENSE.txt', 'NOTICE.txt')) {
        $item = $archive.GetEntry($entry)
        if (-not $item) { throw "Missing WebView2 SDK file: $entry" }
        [IO.Compression.ZipFileExtensions]::ExtractToFile($item, (Join-Path $desktop $item.Name), $true)
    }
} finally { $archive.Dispose() }
& (Join-Path $desktop 'src\Build.ps1') -WorkDir $work
