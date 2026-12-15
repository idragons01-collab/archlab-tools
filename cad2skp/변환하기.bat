@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
rem 캐드(DWG/DXF/PDF) → 스케치업(.skp). 더블클릭하면 파일 선택, 도면 파일을 이 아이콘 위에 끌어다 놓아도 됩니다.
"C:\Users\User\클로드 폴더\archidesign-mcp\.venv\Scripts\python.exe" "%~dp0cad2skp.py" %*
pause
