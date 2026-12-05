<#
.SYNOPSIS
  Writes SHA256SUMS.txt next to the built installer.

.DESCRIPTION
  Input:  <OutDir>\MemoryServes-Setup-<Version>.exe (throws if missing).
  Output: <OutDir>\SHA256SUMS.txt   "<lowercase sha256><two spaces><file name>", LF, UTF-8 no BOM,
          one line per installer, with a trailing LF.
  Default OutDir is packaging\Output; a relative -OutDir is resolved against the repository root.
  Runs under Windows PowerShell 5.1 and PowerShell 7.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Version,
    [string]$OutDir = 'packaging\Output'
)
$ErrorActionPreference = 'Stop'

if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw "Version must look like 1.2.3, got '$Version'." }

$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (-not [IO.Path]::IsPathRooted($OutDir)) { $OutDir = Join-Path $root $OutDir }

$installerName = "MemoryServes-Setup-$Version.exe"
$installer = Join-Path $OutDir $installerName
if (-not (Test-Path -LiteralPath $installer -PathType Leaf)) { throw "Installer not found: $installer" }

# Everything is read before anything is written, so a failure leaves no partial output.
# .NET, not Get-FileHash: Windows PowerShell started from a PowerShell 7 step (as on GitHub's
# runners) inherits PowerShell 7's module path and can't load Get-FileHash.
$sha = [Security.Cryptography.SHA256]::Create()
$stream = [IO.File]::OpenRead($installer)
try { $bytes = $sha.ComputeHash($stream) } finally { $stream.Dispose(); $sha.Dispose() }
$hash = -join ($bytes | ForEach-Object { $_.ToString('x2') })

$sumsPath = Join-Path $OutDir 'SHA256SUMS.txt'
$utf8 = New-Object Text.UTF8Encoding $false
[IO.File]::WriteAllText($sumsPath, "$hash  $installerName`n", $utf8)

Write-Host "Wrote $sumsPath"
