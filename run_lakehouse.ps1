param([switch]$SkipMetadata)
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
python lakehouse/init_env.py
if ($LASTEXITCODE -ne 0) {throw 'Cannot create local lakehouse configuration'}
$services=@('rustfs','polaris','trino')
if (-not $SkipMetadata) {$services+= 'openmetadata'}
docker compose -f lakehouse/compose.yaml up -d @services
if ($LASTEXITCODE -ne 0) {throw 'Cannot start lakehouse'}
docker compose -f lakehouse/compose.yaml run --build --rm tools load
if ($LASTEXITCODE -ne 0) {throw 'Cannot load lakehouse'}
if (-not $SkipMetadata) {
 docker compose -f lakehouse/compose.yaml run --rm tools publish
 if ($LASTEXITCODE -ne 0) {throw 'Cannot publish OpenMetadata catalogue'}
}
docker compose -f lakehouse/compose.yaml run --rm tools verify
if ($LASTEXITCODE -ne 0) {throw 'Cannot read lakehouse marts'}
