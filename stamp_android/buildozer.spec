[app]
# 휴대폰에 보이는 이름
title = B급stamp
# 패키지 이름 = 도메인.이름 → io.github.idragons01collab.bstamp (Play에 한 번 올리면 바꿀 수 없음)
package.name = bstamp
package.domain = io.github.idragons01collab

source.dir = .
# afm·pfb 는 함께 묶는 reportlab 의 기본 글꼴 자료
source.include_exts = py,ttf,txt,png,afm,pfb
source.exclude_dirs = tests,store,_workflow,tools,bin,.buildozer,__pycache__
source.exclude_patterns = README*,*.md,buildozer.spec

# 앱 버전은 main.py 의 __version__ 에서 읽는다
version.regex = __version__ = ['"](.*)['"]
version.filename = %(source.dir)s/main.py

# reportlab(PDF)은 순수 파이썬이라 GitHub 빌드 때 앱 폴더에 직접 넣는다 (p4a 의 옛 reportlab 설치법은 주소가 막혀 실패함)
requirements = python3,kivy,pillow,pyjnius,android

icon.filename = %(source.dir)s/assets/icon.png
presplash.filename = %(source.dir)s/assets/presplash.png
android.presplash_color = #2F64AD

orientation = portrait
fullscreen = 0

# Play 규칙: 2026-08-31부터 API 36 목표
android.api = 36
# 안드로이드 10 이상 (사진·다운로드 폴더에 권한 없이 저장)
android.minapi = 29
# 빌드 도구는 안정판으로 고정 (최신 시험판 rc 를 고르면 설치가 실패함)
android.build_tools_version = 36.0.0
android.ndk = 28c
android.ndk_api = 29
android.archs = arm64-v8a, armeabi-v7a
android.allow_backup = True
android.accept_sdk_license = True
# 저장 권한을 묻지 않는다 (MediaStore 사용). 인터넷도 쓰지 않는다.
# android.permissions = (비워 둠)
android.release_artifact = aab
android.debug_artifact = apk
# Play 업로드 번호. 올릴 때마다 커져야 한다 (GitHub 빌드가 버전에서 자동 계산해 바꿔 넣음)
android.numeric_version = 10000

# 16KB 페이지 정렬이 고쳐진 python-for-android 개발판
p4a.branch = develop

[buildozer]
log_level = 2
warn_on_root = 1
