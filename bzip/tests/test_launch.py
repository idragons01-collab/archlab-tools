"""탐색기가 파일마다 띄운 프로그램들이 한곳으로 모이는지: 하나만 모두 받고 나머지는 빈손이어야 한다."""
import subprocess
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
CODE = "import sys; sys.path.insert(0, sys.argv[1]); import launch; print(len(launch.gather(sys.argv[2], sys.argv[3:])))"
for n in (1, 12):
    mode = "test_" + uuid.uuid4().hex[:6]
    ps = [subprocess.Popen([sys.executable, "-c", CODE, str(HERE), mode, f"C:\\도면\\{i}.dwg"], stdout=subprocess.PIPE, text=True)
          for i in range(n)]
    got = sorted(int(p.communicate(timeout=60)[0]) for p in ps)
    assert sum(got) == n and got[-1] == n, got
print("ok")
