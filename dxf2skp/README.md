# dxf2skp – 도면(DXF)을 넣으면 스케치업 모델까지

## 하는 일
1. **extract.py**: DXF 한 장(모델공간에 평면, 입면, 단면 시트가 함께 있는 실시도면)에서
   도곽 속성값(1층평면도, 정면도 등)으로 시트를 찾고, 벽체/창호/기둥/캐노피/지붕/높이를 읽어
   `spec.json`(건물 스펙)을 만듭니다.
   - 입면의 재질 해치(징크패널 줄눈 등)는 읽지 않습니다.
   - 창호 폭과 멀리언은 평면에서, 높이와 트랜섬은 입면에서 가져와 짝을 맞춥니다(입면 미러 자동 판단).
2. **geometry.py**: 스펙을 솔리드(프리즘) 목록으로 바꿉니다.
   - 창호 프레임: 보이는 폭 60 × 깊이 150, 벽 중심에 맞춰 외부·내부로 돌출 (외부/내부 모두 보임)
   - 유리 24mm, 멀리언/트랜섬도 60 × 150
   - 재질 색상은 지정하지 않고 태그만 붙입니다: 기초, 벽체, 창호-프레임, 창호-유리, 기둥, 캐노피, 지붕, 슬래브
3. **emit_ruby.py**: SketchUp 데스크톱용 `model.rb`를 만듭니다.
4. **emit_connector.py**: Claude의 Trimble SketchUp 커넥터용 코드를 만듭니다(클ㅋㅋ가 바로 .skp 생성).
5. **planning_bridge.py**: 기획업무 프로그램의 기획안 JSON을 같은 스펙으로 바꿔 스케치업을 만듭니다.
6. **skp_launch.py**: 설치된 SketchUp을 새 창으로 열어(-RubyStartup) .rb를 실행하고 **.skp로 저장**합니다.
   .skp는 SketchUp 전용 형식이라 파이썬만으로는 쓸 수 없어서 SketchUp 자체로 저장합니다. 열어 둔 다른 모델은 건드리지 않고, 같은 이름이 있으면 _2, _3…을 붙입니다.
7. **plan_to_skp.py / plan_skp.ps1 / plan_mass.py**: 토지이용계획 프로그램의 **④ 스케치업 모델링** 단추.
   ③ 지적도(계획안)와 같은 계산(최대 매스·정북 일조·주차)의 층별 다각형으로 벽체·창호·슬래브·필로티 기둥·대지·주차를 만들고 .skp로 저장합니다.

## 사용법
```
pip install ezdxf
python dxf2skp.py 도면.dxf -o out          # out/spec.json, model.rb, connector.py, report.txt
python dxf2skp.py --spec out/spec.json -o out2   # spec.json을 고친 뒤 다시 생성
python planning_bridge.py scheme.json -o out3    # 기획안 → 스케치업
python dxf2skp.py 도면.dxf -o out --skp out/결과.skp   # 도면 → .skp 바로 저장
python skp_launch.py out/model.rb 결과.skp             # 이미 만든 .rb → .skp
powershell -ExecutionPolicy Bypass -File plan_skp.ps1 -Addr "익산시 부송동 1287" -Use 다가구 -Area 333.1 -Coverage 60 -Far 230 -Floors 4 -Height 15
```
- ④ 결과: 바탕화면\토지이용계획원\스케치업_계획안_<동><지번>.skp (+ .rb, _요약.txt, _로그.txt)
- SketchUp 경로를 못 찾으면 `-SketchUp "C:\Program Files\SketchUp\SketchUp 2026\SketchUp.exe"` 또는 환경변수 SKETCHUP_EXE
SketchUp 데스크톱: 창 > Ruby 콘솔에서 `load "C:/경로/out/model.rb"` 를 실행하면 모델이 생성됩니다.

## 도면 작성 규칙(레이어) – config.json으로 바꿀 수 있음
| 항목 | 기본 레이어 |
|---|---|
| 평면 벽체 외곽선 | COL, WALL-PANEL, A-벽체 |
| 평면 창호 | A-창호, A-도어 |
| 평면 기둥(해치 블록) | HAT2 (100각) |
| 평면 캐노피 외곽 | HAT2 폴리라인 |
| 입면 창호 | WID |
| 입면 외곽/지붕 | STEEL_1, 0 |
| 입면 GL | WALL |

## 현재 한계
- 단층, 직사각형 평면, 맞배/평지붕 기준입니다. 다층/ㄱ자 평면은 다음 단계.
- 문짝(도어 리프)은 창호 프레임과 유리로만 표현합니다.
