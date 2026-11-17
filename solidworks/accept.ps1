param(
  [Parameter(Mandatory=$true)][string]$Config,
  [string]$Spec = "specs/assemblies/kerosene_cooler.yaml",
  [string]$Python = ".venv/Scripts/python.exe"
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$Config = (Resolve-Path $Config).Path
$Spec = (Resolve-Path $Spec).Path
$Python = (Resolve-Path $Python).Path
if ($env:OS -ne "Windows_NT") { throw "Real Windows + SW 2024 required" }
$Run = Join-Path (Get-Location) ("outputs/sw-accept-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory $Run | Out-Null
Start-Transcript -Path (Join-Path $Run "acceptance.log")
try {
  & dotnet build solidworks/csharp/Cooler.csproj -c Release
  if ($LASTEXITCODE) { throw "C# build failed" }
  # A second run changes length, diameter, pitch, count and shell size through
  # the SAME YAML schema. Keep original spec and all CAD output untouched.
  $Variant = Join-Path $Run "modified.yaml"
  # A file avoids Windows PowerShell 5.1 stripping Python's quoted dictionary keys.
  $VariantScript = Join-Path $Run "make_variant.py"
  @'
import sys, yaml
from pathlib import Path
s = yaml.safe_load(Path(sys.argv[1]).read_text(encoding="utf-8"))
p = s["kerosene_cooler"]["mechanical"]
p.update(tube_length=p["tube_length"]+100, tube_od=p["tube_od"]+1,
         tube_pitch=p["tube_pitch"]+2, tube_count=p["tube_count"]+4,
         shell_id=p["shell_id"]+20, flange_od=p["flange_od"]+20)
if "flange_bolt_circle" in p: p["flange_bolt_circle"] += 20
Path(sys.argv[2]).write_text(yaml.safe_dump(s, sort_keys=False), encoding="utf-8")
'@ | Set-Content -LiteralPath $VariantScript -Encoding UTF8
  & $Python $VariantScript $Spec $Variant
  if ($LASTEXITCODE) { throw "Variant creation failed" }
  $index = 0
  foreach ($InputSpec in @($Spec,$Variant)) {
    $index++
    $Geometry = Join-Path $Run ("geometry-" + $index)
    & $Python scripts/prepare_solidworks.py $InputSpec --output $Geometry
    if ($LASTEXITCODE) { throw "Geometry preparation failed" }
    $Bundle = @(Get-ChildItem $Geometry -Recurse -Filter build.json)
    if ($Bundle.Count -ne 1) { throw "Expected one validated bundle" }
    $Native = Join-Path $Run ("native-" + $index)
    & dotnet solidworks/csharp/bin/Release/net8.0/Cooler.dll $Bundle[0].FullName $Config $Native
    if ($LASTEXITCODE) { throw "Real SolidWorks integration failed; see native result JSON" }
    & $Python solidworks/validators/check_native.py $InputSpec $Bundle[0].FullName $Native
    if ($LASTEXITCODE) { throw "Native exported geometry/drawing validation failed" }
  }
  "PASS: two real SW 2024 builds and reopens; evidence: $Run"
} finally { Stop-Transcript }
