# Runtime smoke test on a disposable Windows ARM64 machine; never changes a release.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$ApplicationRoot,
    [Parameter(Mandatory = $true)][string]$ExpectedVersion,
    [Parameter(Mandatory = $true)][string]$DiagnosticsDirectory,
    [switch]$Installed
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
# Capture native output and check its exit code ourselves, including on hosts
# that opt into PowerShell's native-command error preference.
$PSNativeCommandUseErrorActionPreference = $false
$ApplicationRoot = (Resolve-Path $ApplicationRoot).Path
New-Item -ItemType Directory -Force $DiagnosticsDirectory | Out-Null
$DiagnosticsDirectory = (Resolve-Path $DiagnosticsDirectory).Path
$manifestPath = Join-Path $ApplicationRoot 'windows-arm64-build.json'
$manifest = Get-Content -Raw $manifestPath | ConvertFrom-Json
if ($manifest.schema_version -ne 1 -or $manifest.version -ne $ExpectedVersion -or
    $manifest.platform -ne 'windows' -or $manifest.architecture -ne 'arm64') {
    throw 'Unexpected Windows build manifest'
}

function Assert-Arm64PE([System.IO.Stream]$Stream, [string]$Name) {
    $reader = [System.IO.BinaryReader]::new($Stream)
    try {
        if ($reader.ReadUInt16() -ne 0x5A4D) { throw "Missing MZ header: $Name" }
        $Stream.Position = 0x3C
        $headerOffset = $reader.ReadUInt32()
        $Stream.Position = $headerOffset
        if ($reader.ReadUInt32() -ne 0x4550 -or $reader.ReadUInt16() -ne 0xAA64) {
            throw "Not an ARM64 PE executable: $Name"
        }
    } finally { $reader.Dispose() }
}

$uninstaller = Join-Path $ApplicationRoot 'Uninstall.exe'
if ($Installed -and -not (Test-Path -LiteralPath $uninstaller -PathType Leaf)) {
    throw 'Setup did not create its uninstaller'
}
$files = @(Get-ChildItem $ApplicationRoot -Recurse -File | Where-Object {
    $_.FullName -ne $manifestPath -and (-not $Installed -or $_.FullName -ne $uninstaller)
})
if ($files.Count -ne @($manifest.files.PSObject.Properties).Count) {
    throw 'Payload file count differs from build manifest'
}
$nativeCount = 0
foreach ($file in $files) {
    $relative = [System.IO.Path]::GetRelativePath($ApplicationRoot, $file.FullName).Replace('\', '/')
    $expected = $manifest.files.PSObject.Properties[$relative]
    if ($null -eq $expected -or (Get-FileHash $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected.Value) {
        throw "Payload hash mismatch: $relative"
    }
    if ($file.Extension -in '.exe', '.dll') {
        Assert-Arm64PE ([System.IO.File]::OpenRead($file.FullName)) $relative
        $nativeCount++
    }
}
# Check embedded JNI binaries too, including Skiko, QuickJS and JNA.
Add-Type -AssemblyName System.IO.Compression.FileSystem
$extracted = @{}
foreach ($jar in Get-ChildItem (Join-Path $ApplicationRoot 'app') -Filter '*.jar') {
    $archive = [System.IO.Compression.ZipFile]::OpenRead($jar.FullName)
    try {
        foreach ($entry in $archive.Entries) {
            # Universal dependency JARs retain inert binaries for other platforms.
            # Check the exact Windows ARM64 resources selected by their loaders.
            if ($entry.FullName -notmatch '(windows_aarch64/.*\.dll$|win32-aarch64/.*\.dll$|skiko-windows-arm64\.dll$)') { continue }
            $memory = [System.IO.MemoryStream]::new()
            $stream = $entry.Open()
            try { $stream.CopyTo($memory) } finally { $stream.Dispose() }
            $memory.Position = 0
            $bytes = $memory.ToArray()
            Assert-Arm64PE $memory "$($jar.Name)!$($entry.FullName)"
            $nativeCount++
            if ($entry.Name -in 'skiko-windows-arm64.dll', 'jnidispatch.dll') {
                $target = Join-Path $DiagnosticsDirectory $entry.Name
                [System.IO.File]::WriteAllBytes($target, $bytes)
                $extracted[$entry.Name] = $target
            }
        }
    } finally { $archive.Dispose() }
}
"Verified payload hashes and $nativeCount ARM64 PE files" | Tee-Object -FilePath (Join-Path $DiagnosticsDirectory 'static-checks.txt')

$java = Join-Path $ApplicationRoot 'runtime/bin/java.exe'
$runtimeOutput = & $java '-XshowSettings:properties' '-version' 2>&1 | Out-String
$runtimeExitCode = $LASTEXITCODE
$runtimeOutput | Set-Content (Join-Path $DiagnosticsDirectory 'runtime.txt')
if ($runtimeExitCode -ne 0 -or $runtimeOutput -notmatch 'os.arch\s*=\s*(aarch64|arm64)') {
    throw 'Bundled ARM64 JVM failed to start'
}
# The compiler may run in emulation; generated class files are architecture independent.
$compilerOutput = & javac '--release' '17' '-cp' (Join-Path $ApplicationRoot 'app/*') '-d' $DiagnosticsDirectory (Join-Path $PSScriptRoot 'NativeSmoke.java') 2>&1 | Out-String
$compilerExitCode = $LASTEXITCODE
$compilerOutput | Set-Content (Join-Path $DiagnosticsDirectory 'compiler.txt')
if ($compilerExitCode -ne 0) { throw 'Could not compile native-load smoke helper; see compiler.txt' }
$native = Join-Path $ApplicationRoot 'app/resources/native/windows'
$env:PATH = "$native;$(Join-Path $ApplicationRoot 'runtime/bin');$env:PATH"
$libraries = @('WebView2Loader.dll', 'vulkan-1.dll', 'libmpv-2.dll', 'player_bridge.dll', 'nuvio_engine.dll', 'libquickjs.dll') |
    ForEach-Object { Join-Path $native $_ }
foreach ($name in 'skiko-windows-arm64.dll', 'jnidispatch.dll') {
    if (-not $extracted.ContainsKey($name)) { throw "Missing bundled JNI binary: $name" }
    $libraries += $extracted[$name]
}
$nativeOutput = & $java '--enable-native-access=ALL-UNNAMED' "-XX:ErrorFile=$(Join-Path $DiagnosticsDirectory 'hs_err_pid%p-native.log')" '-cp' "$DiagnosticsDirectory;$(Join-Path $ApplicationRoot 'app/*')" 'NativeSmoke' @libraries 2>&1 | Out-String
$nativeExitCode = $LASTEXITCODE
$nativeOutput | Set-Content (Join-Path $DiagnosticsDirectory 'native-loads.txt')
if ($nativeExitCode -ne 0) { throw 'A bundled native DLL failed loading or its native API smoke test' }

function Invoke-GuiFailureDiagnostics([string]$FailureMessage) {
    # This launch is diagnostic evidence only and can never make the real
    # native-launcher test pass. Keep its state separate from that first run.
    $diagnosticProfile = Join-Path $DiagnosticsDirectory 'diagnostic-profile'
    $diagnosticRoaming = Join-Path $diagnosticProfile 'AppData/Roaming'
    $diagnosticLocal = Join-Path $diagnosticProfile 'AppData/Local'
    New-Item -ItemType Directory -Force $diagnosticRoaming, $diagnosticLocal | Out-Null
    $startInfo = [System.Diagnostics.ProcessStartInfo]::new()
    $startInfo.FileName = $java
    $startInfo.WorkingDirectory = $ApplicationRoot
    $startInfo.UseShellExecute = $false
    $startInfo.CreateNoWindow = $true
    $startInfo.RedirectStandardOutput = $true
    $startInfo.RedirectStandardError = $true
    $startInfo.Environment['APPDATA'] = $diagnosticRoaming
    $startInfo.Environment['LOCALAPPDATA'] = $diagnosticLocal
    $startInfo.Environment['USERPROFILE'] = $diagnosticProfile
    $startInfo.Environment['JAVA_TOOL_OPTIONS'] = ''
    foreach ($argument in @(
        '--enable-native-access=ALL-UNNAMED',
        '--add-opens=java.desktop/java.awt=ALL-UNNAMED',
        '--add-opens=java.desktop/java.awt.event=ALL-UNNAMED',
        '--add-opens=java.desktop/sun.awt.windows=ALL-UNNAMED',
        '-Dnuvio.updates.disabled=true',
        "-Dcompose.application.home=$(Join-Path $ApplicationRoot 'app')",
        "-Dcompose.application.resources.dir=$(Join-Path $ApplicationRoot 'app/resources')",
        "-Djava.library.path=$native",
        "-Duser.home=$diagnosticProfile",
        "-XX:ErrorFile=$(Join-Path $DiagnosticsDirectory 'hs_err_pid%p-diagnostic.log')",
        '-cp', (Join-Path $ApplicationRoot 'app/*'), 'com.nuvio.app.MainKt'
    )) { $startInfo.ArgumentList.Add($argument) }
    $process = [System.Diagnostics.Process]::new()
    $process.StartInfo = $startInfo
    $timedOut = $false
    $started = $false
    try {
        if (-not $process.Start()) { throw 'Could not start diagnostic JVM' }
        $started = $true
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit(15000)) {
            $timedOut = $true
            $process.Kill($true)
            [void]$process.WaitForExit(5000)
        }
        foreach ($capture in @(
            @{ Task = $stdout; Name = 'diagnostic-stdout.txt' },
            @{ Task = $stderr; Name = 'diagnostic-stderr.txt' }
        )) {
            if ($capture.Task.Wait(5000)) {
                $capture.Task.Result | Set-Content (Join-Path $DiagnosticsDirectory $capture.Name)
            } else {
                'Output capture did not finish after process termination.' | Set-Content (Join-Path $DiagnosticsDirectory $capture.Name)
            }
        }
        [ordered]@{
            launcher_test = 'failed'
            launcher_failure = $FailureMessage
            diagnostic_only = $true
            diagnostic_process_timed_out = $timedOut
            diagnostic_exit_code = $(if ($process.HasExited) { $process.ExitCode } else { $null })
        } | ConvertTo-Json | Set-Content (Join-Path $DiagnosticsDirectory 'gui-failure.json')
    } finally {
        if ($started -and -not $process.HasExited) { $process.Kill($true) }
        $process.Dispose()
    }
}

# Launch through the actual native launcher, with a disposable Windows user profile.
$profileRoot = Join-Path $DiagnosticsDirectory 'profile'
$env:APPDATA = Join-Path $profileRoot 'AppData/Roaming'
$env:LOCALAPPDATA = Join-Path $profileRoot 'AppData/Local'
$env:USERPROFILE = $profileRoot
New-Item -ItemType Directory -Force $env:APPDATA, $env:LOCALAPPDATA | Out-Null
$env:JAVA_TOOL_OPTIONS = "-Duser.home=`"$profileRoot`" -XX:ErrorFile=`"$(Join-Path $DiagnosticsDirectory 'hs_err_pid%p.log')`""
$child = $null
try {
    $launcher = Start-Process (Join-Path $ApplicationRoot 'Nuvio.exe') -WorkingDirectory $ApplicationRoot -PassThru
    $deadline = [DateTime]::UtcNow.AddSeconds(60)
    $windowSeen = $false
    do {
        Start-Sleep -Seconds 2
        $javaProcess = Get-CimInstance Win32_Process -Filter "Name = 'javaw.exe'" |
            Where-Object { $_.ParentProcessId -eq $launcher.Id -and $_.ExecutablePath -eq (Join-Path $ApplicationRoot 'runtime/bin/javaw.exe') } |
            Select-Object -First 1
        if ($null -ne $javaProcess) {
            $child = Get-Process -Id $javaProcess.ProcessId -ErrorAction SilentlyContinue
            if ($null -ne $child -and $child.MainWindowHandle -ne 0 -and $child.Responding -and $child.MainWindowTitle -like '*Nuvio*') {
                $windowSeen = $true
                break
            }
        }
    } while ([DateTime]::UtcNow -lt $deadline)
    if (-not $windowSeen) { throw 'The native launcher did not create a responsive Nuvio window within 60 seconds' }
    Start-Sleep -Seconds 8
    $child.Refresh()
    if ($child.HasExited -or -not $child.Responding) { throw 'Nuvio exited or stopped responding after opening its window' }
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $bounds = [System.Windows.Forms.SystemInformation]::VirtualScreen
    $bitmap = [System.Drawing.Bitmap]::new($bounds.Width, $bounds.Height)
    $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
    try {
        $graphics.CopyFromScreen($bounds.Left, $bounds.Top, 0, 0, $bounds.Size)
        $bitmap.Save((Join-Path $DiagnosticsDirectory 'startup.png'), [System.Drawing.Imaging.ImageFormat]::Png)
    } finally { $graphics.Dispose(); $bitmap.Dispose() }
    [ordered]@{
        version = $manifest.version
        source_commit = $manifest.source_commit
        architecture = 'arm64'
        native_loads = 'passed'
        engine_version_api = 'passed'
        quickjs_evaluation = 'passed'
        local_pcm_decode_to_eof = 'passed'
        startup_window = $child.MainWindowTitle
        playback_tested = $false
        hdr_tested = $false
    } | ConvertTo-Json | Set-Content (Join-Path $DiagnosticsDirectory 'result.json')
} catch {
    $launcherFailure = $_
    if ($null -ne $child -and -not $child.HasExited) {
        $child.Kill($true)
        [void]$child.WaitForExit(5000)
    }
    $launcherFailure.ToString() | Set-Content (Join-Path $DiagnosticsDirectory 'launcher-failure.txt')
    try {
        Invoke-GuiFailureDiagnostics $launcherFailure.ToString()
    } catch {
        $_.ToString() | Set-Content (Join-Path $DiagnosticsDirectory 'diagnostic-failure.txt')
    }
    throw $launcherFailure
} finally {
    if ($null -ne $child -and -not $child.HasExited) {
        [void]$child.CloseMainWindow()
        if (-not $child.WaitForExit(5000)) { $child.Kill($true) }
    }
}
