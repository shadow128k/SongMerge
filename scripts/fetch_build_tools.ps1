$ErrorActionPreference = 'Stop'
# Keep native stderr separate from PowerShell's error stream. FFmpeg prints
# normal version and configuration text to stderr on Windows PowerShell.

$repoRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$lockPath = Join-Path $repoRoot 'build-tools.lock.json'
$toolsRoot = [System.IO.Path]::GetFullPath((Join-Path $repoRoot 'tools'))
$lock = Get-Content -LiteralPath $lockPath -Raw | ConvertFrom-Json
$workRoot = Join-Path $env:TEMP ('songmerge-tools-' + [guid]::NewGuid().ToString('N'))

function Get-VerifiedArchive($dependency, $destination) {
    Invoke-WebRequest -Uri $dependency.url -OutFile $destination
    $actualHash = (Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualHash -ne $dependency.sha256.ToLowerInvariant()) {
        throw "SHA256 mismatch for $($dependency.version): $actualHash"
    }
}

function Get-NativeToolOutput($executable, $arguments, $label, $allowFailure = $false) {
    $stdoutPath = Join-Path $workRoot ($label + '.stdout')
    $stderrPath = Join-Path $workRoot ($label + '.stderr')
    $startParams = @{
        FilePath = $executable
        PassThru = $true
        Wait = $true
        WindowStyle = 'Hidden'
        RedirectStandardOutput = $stdoutPath
        RedirectStandardError = $stderrPath
    }
    if (-not [string]::IsNullOrWhiteSpace($arguments)) {
        $startParams.ArgumentList = $arguments
    }
    $process = Start-Process @startParams
    $stdout = if (Test-Path -LiteralPath $stdoutPath) { Get-Content -LiteralPath $stdoutPath -Raw } else { '' }
    $stderr = if (Test-Path -LiteralPath $stderrPath) { Get-Content -LiteralPath $stderrPath -Raw } else { '' }
    if ($process.ExitCode -ne 0 -and -not $allowFailure) {
        throw "$label exited with code $($process.ExitCode): $stderr"
    }
    return ($stdout + [Environment]::NewLine + $stderr)
}

try {
    New-Item -ItemType Directory -Force -Path $workRoot | Out-Null

    $ffArchive = Join-Path $workRoot 'ffmpeg.zip'
    $vgArchive = Join-Path $workRoot 'vgmstream.zip'
    $ffExtract = Join-Path $workRoot 'ffmpeg'
    $vgExtract = Join-Path $workRoot 'vgmstream'
    Get-VerifiedArchive $lock.ffmpeg $ffArchive
    Get-VerifiedArchive $lock.vgmstream $vgArchive
    Expand-Archive -LiteralPath $ffArchive -DestinationPath $ffExtract
    Expand-Archive -LiteralPath $vgArchive -DestinationPath $vgExtract

    $ffRoot = Get-ChildItem -LiteralPath $ffExtract -Directory | Select-Object -First 1
    if (-not $ffRoot) { throw 'FFmpeg archive has no expected package folder.' }
    $ffBin = Join-Path $ffRoot.FullName 'bin'
    $ffmpeg = Join-Path $ffBin 'ffmpeg.exe'
    $ffLicense = Join-Path $ffRoot.FullName 'LICENSE.txt'
    if (-not (Test-Path -LiteralPath $ffmpeg) -or -not (Test-Path -LiteralPath $ffLicense)) {
        throw 'FFmpeg archive is missing its executable or license bundle.'
    }
    $env:PATH = $ffBin + [IO.Path]::PathSeparator + $env:PATH
    $ffVersion = Get-NativeToolOutput $ffmpeg '-version' 'ffmpeg-version'
    if ($ffVersion -notmatch [regex]::Escape($lock.ffmpeg.version)) {
        throw 'FFmpeg executable version does not match build-tools.lock.json.'
    }
    $ffConfig = Get-NativeToolOutput $ffmpeg '-buildconf' 'ffmpeg-buildconf'
    if ($ffConfig -match '--enable-gpl|--enable-nonfree') {
        throw 'The selected FFmpeg build enables GPL or nonfree components.'
    }
    $ffLicenseText = Get-NativeToolOutput $ffmpeg '-L' 'ffmpeg-license'
    if ($ffLicenseText -notmatch 'GNU Lesser General Public License') {
        throw 'FFmpeg did not report the expected LGPL license.'
    }
    if ((Get-NativeToolOutput $ffmpeg '-filters' 'ffmpeg-filters') -notmatch 'loudnorm') {
        throw 'FFmpeg is missing the loudnorm filter used by SongMerge.'
    }
    if ((Get-NativeToolOutput $ffmpeg '-encoders' 'ffmpeg-encoders') -notmatch 'libvorbis') {
        throw 'FFmpeg is missing the Vorbis encoder used for FeedPak audio.'
    }

    $vgExe = Join-Path $vgExtract 'vgmstream-cli.exe'
    $vgOutput = Get-NativeToolOutput $vgExe '' 'vgmstream-version' $true
    if ($vgOutput -notmatch "vgmstream CLI decoder $([regex]::Escape($lock.vgmstream.version))") {
        throw 'vgmstream executable version does not match build-tools.lock.json.'
    }
    New-Item -ItemType Directory -Force -Path $toolsRoot | Out-Null
    Copy-Item -LiteralPath $ffmpeg -Destination (Join-Path $toolsRoot 'ffmpeg.exe') -Force
    Get-ChildItem -LiteralPath $ffBin -Filter '*.dll' -File | Copy-Item -Destination $toolsRoot -Force
    Copy-Item -LiteralPath $ffLicense -Destination (Join-Path $toolsRoot 'ffmpeg-LICENSE.txt') -Force

    $vgTarget = [System.IO.Path]::GetFullPath((Join-Path $toolsRoot 'vgmstream'))
    if (-not $vgTarget.StartsWith($toolsRoot + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Refusing to replace a vgmstream path outside the tools folder.'
    }
    if (Test-Path -LiteralPath $vgTarget) {
        Remove-Item -LiteralPath $vgTarget -Recurse -Force
    }
    New-Item -ItemType Directory -Force -Path $vgTarget | Out-Null
    Get-ChildItem -LiteralPath $vgExtract -File | Copy-Item -Destination $vgTarget -Force

    Write-Output "Installed FFmpeg $($lock.ffmpeg.version) and vgmstream $($lock.vgmstream.version)."
} finally {
    if (Test-Path -LiteralPath $workRoot) {
        Remove-Item -LiteralPath $workRoot -Recurse -Force
    }
}
