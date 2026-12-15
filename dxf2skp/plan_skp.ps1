# ④ 스케치업 모델링: 지번 + 계획 조건 → 기획 매스 SketchUp(.skp)
# 실행 예: powershell -ExecutionPolicy Bypass -File plan_skp.ps1 -Addr "익산시 부송동 1287" -Use 다가구 -Area 333.1
# 결과: 바탕화면\토지이용계획원\스케치업_계획안_<동><지번>.skp (+ .rb, _요약.txt, _로그.txt). 같은 이름이 있으면 _2, _3…
param(
  [string]$Addr = "",
  [string]$Pnu = "",
  [ValidateSet("다가구", "단독", "근생", "다세대")][string]$Use = "다가구",
  [double]$Area = 0,
  [string]$Zone = "제2종일반주거지역",
  [double]$Coverage = 60,
  [double]$Far = 230,
  [int]$Floors = 4,
  [double]$Height = 15,
  [double]$Front = 0,
  [string]$FloorHeights = "",
  [string]$OutDir = "",
  [string]$SketchUp = ""
)
$py = "C:\Users\User\클로드 폴더\archidesign-mcp\.venv\Scripts\python.exe"
$tool = Join-Path $PSScriptRoot "plan_to_skp.py"
if (-not $Addr -and -not $Pnu) { $Addr = Read-Host "지번 주소 (예: 익산시 부송동 1287)" }
$a = @($tool, "--use", $Use, "--zone", $Zone, "--coverage", $Coverage, "--far", $Far, "--floors", $Floors, "--height", $Height, "--front", $Front)
if ($Pnu) { $a += @("--pnu", $Pnu) }
if ($Addr) { $a += @("--addr", $Addr) }
if ($Area -gt 0) { $a += @("--area", $Area) }
if ($FloorHeights) { $a += @("--floor-heights", $FloorHeights) }
if ($SketchUp) { $a += @("--sketchup", $SketchUp) }
$dir = Join-Path ([Environment]::GetFolderPath("Desktop")) "토지이용계획원"
if ($OutDir) { $dir = $OutDir }
$a += @("--out-dir", $dir)
$env:PYTHONIOENCODING = "utf-8"
& $py @a
if ($LASTEXITCODE -eq 0) {
  Write-Host "SketchUp 새 창에서 모델을 만들고 .skp로 저장합니다. 결과 폴더: $dir"
}
