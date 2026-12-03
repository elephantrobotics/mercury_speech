# Run from the mercury_speech project root in Git Bash or PowerShell (Windows):
#   powershell.exe -NoProfile -ExecutionPolicy Bypass -File ./test/windows/make_huihui_wav.ps1
#   powershell.exe -NoProfile -ExecutionPolicy Bypass -File ./test/windows/make_huihui_wav.ps1 -Text "<Mandarin text>" -FileName "greeting.wav"
# To say "你好" and save test/audio/hello-Huihui.wav:
#   powershell.exe -NoProfile -ExecutionPolicy Bypass -File ./test/windows/make_huihui_wav.ps1 -Text "你好" -FileName "hello-Huihui.wav"
# Without -Text the script reads WAKEUP_KEYWORD and writes test/audio/wake-Huihui.wav by default.
# Custom text gets a timestamped English filename unless -FileName is supplied.
param(
    [ValidateNotNullOrEmpty()][string]$Text,
    [ValidateNotNullOrEmpty()][string]$FileName
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$synthType = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]
$streamType = [Windows.Media.SpeechSynthesis.SpeechSynthesisStream, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]
$voice = $synthType::AllVoices | Where-Object { $_.Language -eq 'zh-CN' -and $_.DisplayName -eq 'Microsoft Huihui' }
if (-not $voice) { throw 'Install the Windows Mandarin (zh-CN) Microsoft Huihui voice.' }

$testDir = Split-Path $PSScriptRoot -Parent
if (-not $PSBoundParameters.ContainsKey('Text')) {
    $scripts = Join-Path (Split-Path $testDir -Parent) 'scripts'
    $raw = & python -B -c "import json, sys; sys.path.insert(0, sys.argv[1]); from m240.serial_reader import WAKEUP_KEYWORD; print(json.dumps(WAKEUP_KEYWORD))" $scripts
    if ($LASTEXITCODE -ne 0) { throw 'Cannot read WAKEUP_KEYWORD (Python and pyserial required).' }
    $Text = $raw | ConvertFrom-Json
}
if ([string]::IsNullOrWhiteSpace($Text)) { throw 'Provide some text to speak.' }
if (-not $PSBoundParameters.ContainsKey('FileName')) {
    $FileName = if ($PSBoundParameters.ContainsKey('Text')) {
        "speech-$(Get-Date -Format 'yyyyMMdd-HHmmssfff')-Huihui.wav"
    } else { 'wake-Huihui.wav' }
}
if ($FileName -match '[^\x20-\x7E]' -or $FileName.IndexOfAny([IO.Path]::GetInvalidFileNameChars()) -ge 0 -or
    [IO.Path]::GetExtension($FileName) -ne '.wav' -or $FileName.Length -gt 255 -or
    $FileName -match '^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])\.') {
    throw 'Use -FileName with an ASCII WAV filename, for example -FileName "greeting.wav".'
}
$target = Join-Path (Join-Path $testDir 'audio') $FileName

# PowerShell 5.1 needs the generic AsTask overload to await this WinRT operation.
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1

$scratch = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
$rawWav = Join-Path $scratch.FullName 'speech.wav'
$readyWav = Join-Path $scratch.FullName 'padded.wav'
try {
    $synth = [Activator]::CreateInstance($synthType)
    try {
        $synth.Voice = $voice
        $task = $asTask.MakeGenericMethod($streamType).Invoke($null, @($synth.SynthesizeTextToStreamAsync($Text)))
        $speech = $task.GetAwaiter().GetResult()
        try {
            $inputStream = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($speech)
            try {
                $out = [IO.File]::Create($rawWav)
                try { $inputStream.CopyTo($out) } finally { $out.Dispose() }
            } finally { $inputStream.Dispose() }
        } finally { $speech.Dispose() }
    } finally { $synth.Dispose() }

    # Leave a second of silence for the Jetson's USB speaker to wake before speech.
    @'
import sys, wave
with wave.open(sys.argv[1], "rb") as src, wave.open(sys.argv[2], "wb") as dst:
    if (src.getnchannels(), src.getsampwidth(), src.getframerate()) != (1, 2, 16000) or not src.getnframes():
        raise ValueError("Expected nonempty mono 16-bit 16 kHz PCM")
    dst.setparams(src.getparams())
    dst.writeframes(bytes(src.getframerate() * 2))
    dst.writeframes(src.readframes(src.getnframes()))
'@ | python -B - $rawWav $readyWav
    if ($LASTEXITCODE -ne 0) { throw 'Could not prepare the test WAV.' }
    [IO.File]::Copy($readyWav, $target, $true)
    Write-Host "Microsoft Huihui / $target"
} finally {
    foreach ($part in $rawWav, $readyWav) {
        if (Test-Path -LiteralPath $part) { Remove-Item -LiteralPath $part -Force }
    }
    $scratch.Delete()
}
