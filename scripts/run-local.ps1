<#
.SYNOPSIS
  Runs a test from tests/ on this machine with Apache JMeter and builds the HTML report.
  Use it for a quick smoke run before pushing; real load runs happen in Azure Load Testing.
  Per-machine values (JMeter location, test, environment, load parameters) can be kept in
  local.settings.json at the repo root. Copy local.settings.example.json to create it.
  Precedence, highest first: command-line arguments, local.settings.json, JMETER_HOME / defaults.
.EXAMPLE
  ./scripts/run-local.ps1
.EXAMPLE
  ./scripts/run-local.ps1 -Test sample-website -Environment staging -Override @{ threads = 3 }
#>
param(
    [string] $Test,
    [string] $Environment,
    [string] $JMeterHome,
    [hashtable] $Override = @{},
    [string] $SettingsFile
)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent

$local = $null
$explicitSettings = [bool]$SettingsFile
if (-not $SettingsFile) { $SettingsFile = Join-Path $root 'local.settings.json' }
if (Test-Path $SettingsFile) {
    $local = Get-Content $SettingsFile -Raw | ConvertFrom-Json
    Write-Host "Using settings from $SettingsFile"
} elseif ($explicitSettings) {
    throw "Settings file not found: $SettingsFile"
}

if (-not $Test -and $local.test) { $Test = $local.test }
if (-not $Environment) { $Environment = if ($local.environment) { $local.environment } else { 'dev' } }
if (-not $JMeterHome) { $JMeterHome = if ($local.jmeterHome) { $local.jmeterHome } else { $env:JMETER_HOME } }
if (-not $Test) { throw "No test selected. Pass -Test <folder under tests/> or set 'test' in local.settings.json." }

# Parameters from the settings file sit below -Override.
$overrides = [ordered]@{}
if ($local.parameters) { $local.parameters.PSObject.Properties | ForEach-Object { $overrides[$_.Name] = $_.Value } }
foreach ($key in $Override.Keys) { $overrides[$key] = $Override[$key] }

$testDir = Join-Path $root "tests/$Test"
$jmeter = if ($JMeterHome) { Join-Path $JMeterHome 'bin/jmeter.bat' } else { 'jmeter' }
if ($IsLinux -or $IsMacOS) { $jmeter = $jmeter -replace '\.bat$', '' }
if (-not (Get-Command $jmeter -ErrorAction SilentlyContinue)) {
    throw "JMeter not found. Install Apache JMeter 5.6+, then set 'jmeterHome' in local.settings.json, pass -JMeterHome <folder>, or set JMETER_HOME."
}

# config.yaml defaults < environment file < local.settings.json parameters < -Override.
$settings = [ordered]@{}
$config = Get-Content (Join-Path $testDir 'config.yaml') -Raw
foreach ($m in [regex]::Matches($config, "(?m)^\s*-\s+name:\s*(\S+)\s*\r?\n\s+value:\s*['""]?([^'""\r\n]*)")) {
    $settings[$m.Groups[1].Value] = $m.Groups[2].Value.Trim()
}
$envFile = Join-Path $testDir "environments/$Environment.json"
if (-not (Test-Path $envFile)) { throw "Environment file not found: $envFile" }
(Get-Content $envFile -Raw | ConvertFrom-Json).env.PSObject.Properties | ForEach-Object { $settings[$_.Name] = "$($_.Value)" }
foreach ($key in $overrides.Keys) { $settings[$key] = "$($overrides[$key])" }

$plan = Join-Path $testDir ([regex]::Match($config, '(?m)^testPlan:\s*(\S+)').Groups[1].Value)
$out = Join-Path $root "results/$Test-$Environment"
Remove-Item $out -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $out | Out-Null

$jprops = $settings.GetEnumerator() | ForEach-Object { "-J$($_.Key)=$($_.Value)" }
# JVM warnings on stderr must not abort the script.
$ErrorActionPreference = 'Continue'
& $jmeter -n -t $plan -l (Join-Path $out 'results.csv') @jprops
$ErrorActionPreference = 'Stop'
if ($LASTEXITCODE -ne 0) { throw "JMeter exited with $LASTEXITCODE" }

python (Join-Path $PSScriptRoot 'generate_report.py') --results-dir $out --output (Join-Path $out 'report.html') `
    --title "$Test ($Environment)" --subtitle 'Local run'
Write-Host "Report: $(Join-Path $out 'report.html')"
