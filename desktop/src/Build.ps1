param([Parameter(Mandatory=$true)][string]$WorkDir)
$ErrorActionPreference='Stop'
$root = Split-Path -Parent $PSScriptRoot
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$iconTool = Join-Path $WorkDir 'MakeIcon.exe'
$icon = Join-Path $root 'AccountHelper.ico'
& $compiler /nologo /target:exe /platform:x64 /optimize+ /r:System.Drawing.dll "/out:$iconTool" (Join-Path $PSScriptRoot 'MakeIcon.cs')
if ($LASTEXITCODE -ne 0) { throw 'Icon compilation failed' }
& $iconTool $icon
if ($LASTEXITCODE -ne 0) { throw 'Icon build failed' }
$refs = @('System.Windows.Forms.dll', 'System.Drawing.dll','System.Web.Extensions.dll',
    (Join-Path $root 'Microsoft.Web.WebView2.Core.dll'), (Join-Path $root 'Microsoft.Web.WebView2.WinForms.dll'))
$src = @('Program.cs','LocalService.cs','ManagerWindow.cs') | ForEach-Object {Join-Path $PSScriptRoot $_}
$buildArgs = @('/nologo','/target:winexe','/platform:x64','/optimize+','/warn:4',"/win32icon:$icon",('/win32manifest:'+(Join-Path $PSScriptRoot 'App.manifest')))
foreach($ref in $refs){ $buildArgs += "/r:$ref" }
$out = Join-Path $root 'CodexAccountHelper.exe'
& $compiler @buildArgs "/out:$out" @src
if ($LASTEXITCODE -ne 0) { throw 'Desktop compilation failed' }
Get-Item -LiteralPath $out | Select-Object Name,Length
