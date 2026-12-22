# Borg UI setup - run once: right-click > Run with PowerShell (or: powershell -ExecutionPolicy Bypass -File setup.ps1)
$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'; Set-Location $PSScriptRoot
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    'Installing uv (Python manager)...'; Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}
'Installing Python libraries...'; uv sync
if (-not (Test-Path config.json)) { Copy-Item config.example.json config.json }      # your settings (look, voice, colours)
if (-not (Test-Path context)) { Copy-Item starter\context context -Recurse }         # your memory, projects, to-do list
New-Item -ItemType Directory voices -Force | Out-Null
foreach ($f in 'kokoro-v1.0.onnx', 'voices-v1.0.bin') {                             # local voice, ~340 MB once
    if (-not (Test-Path "voices\$f")) { "Downloading voice $f ..."; Invoke-WebRequest "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/$f" -OutFile "voices\$f" -UseBasicParsing }
}
if (-not (Test-Path "$env:LOCALAPPDATA\Borg\bin\borg.exe")) { 'WARNING: Borg Agent not found - install it first: https://github.com/borg-ml/agent' }
'Done. Start Borg with: .venv\Scripts\pythonw.exe borg_ui.py --open'
