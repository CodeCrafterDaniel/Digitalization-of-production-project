param([string]$TrinoHost = '127.0.0.1', [int]$TrinoPort = 8081)
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$env:TRINO_HOST=$TrinoHost
$env:TRINO_PORT=[string]$TrinoPort
python -m streamlit run app.py
