# 천천면 공공임대 외부 모델 생성

천천면 공공임대 101동·102동 외부 투시도용 SketchUp 모델(`model.rb`)을 만드는 스크립트입니다.
도면 치수를 해독한 값과 입면에서 뽑은 창호·줄눈 좌표를 사용합니다.

- `build_cheoncheon.py` : 모델 생성 (`../cad2skp/emit_ruby.py` 사용)
- `joints_from_elev.json` : 입면에서 추출한 줄눈 좌표
- `siding_zones.json`, `brick_zones.json` : 사이딩·점토벽돌 구간

실행: `python build_cheoncheon.py` (필요: `shapely`). 원본 DWG와 결과 .skp는 저장소에 넣지 않았습니다.
