# archlab-tools

일상과 건축 실무에서 쓰는 작은 도구 모음.

## office-move · 사무실 이전 주소변경 도우미

`office-move/index.html` 파일 하나로 동작합니다. 브라우저로 열면 바로 쓸 수 있고, 설치나 서버가 필요 없습니다.

- 이전 정보(사무소명, 신·구 주소, 이전일 등) 입력
- 건축사사무소 기준 체크리스트 35개 항목: 법정 신고, 협회·공공 시스템, 금융·보험, 통신·우편, 도면 표제란·양식, 거래처 안내
- 법인·직원·공공입찰·엔지니어링·시도 이동 여부에 따라 항목 자동 조정
- 이전일 기준 D-day와 일정표
- 각 기관 바로가기 링크, 완료 체크, 메모, 직접 항목 추가
- 건축주용·협력업체용·문자용·공문 이전 안내문 자동 작성, 복사, 메일 열기
- 입력 내용은 브라우저(localStorage)에만 저장

## bzip · B급zip

압축 풀기와 압축하기 윈도우 프로그램. 받는 곳은 [릴리스](https://github.com/idragons01-collab/archlab-tools/releases)의 `B-zip-Setup-x.y.z.exe`.

- `zipcore.py` 핵심 기능(화면과 분리), `app.py` 화면, `explorer.py` 왼쪽 탐색기, `fileui.py`·`fileops.py` 파일 기능(B급뷰에서 가져와 고침), `launch.py` 시작점과 오른쪽 클릭 모으기, `selftest.py` 빌드 점검
- 시험: `BZIP_TOOLS=<7z, unalz, unegg 가 있는 폴더> python bzip/tests/test_zipcore.py`
- `bzip/**`를 올리면 GitHub Actions가 설치 파일을 만들어 `zip-v<버전>` 릴리스에 넣는다
- 함께 쓰는 공개 프로그램은 `bzip/THIRD_PARTY.txt`
