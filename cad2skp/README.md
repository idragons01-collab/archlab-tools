# cad2skp · 캐드 → 스케치업 변환기

DWG · DXF · PDF 도면을 넣으면 SketchUp을 열어 `.skp`로 저장합니다.

- 사무소 레이어 규칙을 따른 도면 → 벽체·창호·기둥·캐노피·지붕·기초 3D 모델
- 규칙이 안 맞는 도면 → 캐드 레이어별 태그로 선만 실치수(mm)로 옮긴 "도면 바탕"

**쓰는 법**: `변환하기.bat`에 도면을 끌어다 놓거나 `python cad2skp.py 도면.dwg`.
자세한 내용은 [사용법.txt](사용법.txt)를 보세요.

| 파일 | 역할 |
|---|---|
| cad2skp.py | 진입점 (파일 종류 판단, 3D/도면 바탕 선택) |
| extract.py | DXF에서 시트·벽체·창호·높이 추출 → spec.json |
| geometry.py | 스펙 → 솔리드 목록 |
| emit_ruby.py | SketchUp용 model.rb 생성 |
| linework.py | 도면 바탕(선만) 생성 |
| pdf2dxf.py | 벡터 PDF → DXF |
| skp_launch.py | SketchUp 실행 후 .skp 저장 |
