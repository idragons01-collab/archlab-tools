# archlab-tools · 건축실험실 프로그램 모음

건축실험실(건축과 AI 실험)에서 AI와 함께 만든 건축 실무용 프로그램들입니다.

| 폴더 | 내용 |
|---|---|
| [cad2skp/](cad2skp/) | 캐드 → 스케치업 변환기 (DWG · DXF · PDF → .skp). 끌어다 놓기로 쓰는 최신판 |
| [dxf2skp/](dxf2skp/) | DXF 실시도면 → 건물 스펙(spec.json) → 스케치업 모델. 기획안·토지이용계획 연결 포함 |
| [sketchup-round-corner/](sketchup-round-corner/) | 스케치업 루비 확장 "라운드 코너" v1.1 (모서리 라운드/베벨) |
| [cheoncheon-rental/](cheoncheon-rental/) | 천천면 공공임대 101·102동 외부 투시도용 모델 생성 스크립트 (줄눈 포함) |

## 공통 모델링 규칙
- 입면 재질 해치는 넣지 않음, 색·재질 지정 없이 태그로 구분
- 창호만 재질 지정: `창호_유리`(반투명 하늘색), `창호_창틀`(회색)
- 창호 프레임 60 × 150, 유리 24

## 참고
- 대용량 도면(dwg/skp)·영상·한글 문서는 저장소에 넣지 않았습니다.
- `.bat`, `.ps1` 안의 파이썬 경로(`C:\Users\User\클로드 폴더\archidesign-mcp\.venv\...`)는 작성자 PC 기준이니 다른 PC에서는 고쳐 쓰세요.
- 필요 패키지: `pip install ezdxf shapely` (PDF 변환은 `pymupdf`)
