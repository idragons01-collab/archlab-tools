"""녹화 핵심 점검: 실제로 화면을 찍어 길이·소리 자리·일시정지·되살리기·자르기를 확인한다."""
import array
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import reccore as R  # noqa: E402
import winapi  # noqa: E402


class Fake:
    """1초마다 0.1초 '삐' 하는 가짜 소리 장치. quiet면 삐 소리 사이에는 자료를 아예 주지 않는다 (윈도우 컴퓨터 소리처럼)."""

    def __init__(self, name, quiet=False, rate=48000, ch=2):
        self.t = R.Track(name, rate, ch)
        self.on, self.beeps = True, []
        self.t.close_device = lambda: setattr(self, "on", False)
        n = rate // 100
        loud = array.array("h", [int(12000 * math.sin(i * 2 * math.pi * 1000 / rate)) for i in range(n) for _ in range(ch)]).tobytes()

        def go():
            start = nxt = time.perf_counter()
            while self.on:
                nxt += 0.01
                time.sleep(max(0, nxt - time.perf_counter()))
                beep = (nxt - start) % 1 < 0.1
                if beep and (not self.beeps or nxt - self.beeps[-1] > 0.5):
                    self.beeps.append(nxt - 0.01)
                if beep:
                    self.t.feed(loud)
                elif not quiet:
                    self.t.feed(bytes(n * 2 * ch))
        threading.Thread(target=go, daemon=True).start()


def heard(p):
    """파일에서 '삐'가 시작하는 시각들."""
    err = subprocess.run([R.ffmpeg(), "-i", str(p), "-af", "highpass=f=500,silencedetect=n=-30dB:d=0.3", "-f", "null", "-"], capture_output=True,
                         encoding="utf-8", errors="replace").stderr
    return [float(x) for x in re.findall(r"silence_end: ([\d.]+)", err)]


FLASH = """
import sys, time, tkinter as tk
if sys.platform == 'win32':
    import ctypes; ctypes.windll.shcore.SetProcessDpiAwareness(2)
w = tk.Tk(); w.overrideredirect(True); w.geometry('700x420+0+0'); w.attributes('-topmost', True); w.configure(bg='black')
def on():
    w.configure(bg='white'); w.update(); print(time.time(), flush=True); w.after(200, off)
def off():
    w.configure(bg='black'); w.update(); w.after(800, on)
w.after(700, on); w.mainloop()
"""


class Flash:
    """1초마다 0.2초 하얗게 번쩍이는 창. 화면이 찍힌 시각을 견주는 데 쓴다."""

    def __init__(self):
        self.at = []
        self.p = subprocess.Popen([sys.executable, "-c", FLASH], stdout=subprocess.PIPE, text=True)
        skew = time.time() - time.perf_counter()
        threading.Thread(target=lambda: [self.at.append(float(x) - skew) for x in self.p.stdout], daemon=True).start()


def seen(p):
    """영상에서 하얗게 바뀌는 시각들."""
    err = subprocess.run([R.ffmpeg(), "-i", str(p), "-vf", "negate,blackdetect=d=0.05:pix_th=0.3", "-an", "-f", "null", "-"],
                         capture_output=True, encoding="utf-8", errors="replace").stderr
    return [float(x) for x in re.findall(r"black_start:([\d.]+)", err)]


def near(got, want, tol, what):
    assert abs(got - want) <= tol, f"{what}: {got} != {want} (±{tol})"


def test_track():
    t = R.Track("x", 1000, 1)
    p = Path(tempfile.mkdtemp()) / "a.pcm"
    t.begin(p, 100.0)
    one = array.array("h", [1000] * 100).tobytes()
    t.feed(one, 100.5)            # 처음 0.4초는 조용했다
    t.feed(one, 100.62)           # 조금 늦은 것은 그대로 잇는다
    t.feed(one, 103.0)            # 오래 조용했다
    t.end(104.0)
    a = array.array("h", p.read_bytes())
    assert len(a) == 4000 and a[399] == 0 and a[400] == 1000 and a[599] == 1000 and a[600] == 0 and a[2900] == 1000, len(a)


def test_fit():
    """녹화 중 장치가 44.1kHz 1채널로 바뀌어도 48kHz 2채널 줄에 같은 높이·길이로 들어가는지."""
    import math
    import sound
    t = R.Track("sys", 48000, 2)
    fit = sound.fitter(t, 44100, 1)
    src = array.array("h", [int(9000 * math.sin(i * 2 * math.pi * 500 / 44100)) for i in range(44100)]).tobytes()
    out = array.array("h", b"".join(fit(src[i:i + 1764]) for i in range(0, len(src), 1764)))
    left, right = out[::2], out[1::2]
    assert left == right and abs(len(left) - 48000) < 60, len(left)
    ups = sum(1 for a, b in zip(left, left[1:]) if a < 0 <= b)
    assert 498 <= ups <= 501 and 8500 < max(left) < 9100, (ups, max(left))


def fast():
    """빠른 방식(ddagrab)으로 찍어 번쩍임 시각을 견준다. 못 쓰는 컴퓨터에서는 예비 방식으로 넘어가는지 본다."""
    m = winapi.monitors()[0]
    print("monitors", winapi.monitors())
    fl = Flash()
    time.sleep(1)
    r = R.Recorder(Path(tempfile.mkdtemp()), R.Options(rect=(0, 0, 640, 360), output=winapi.output_for((0, 0, 640, 360), [m]), fps=30), [])
    r.start()
    time.sleep(4)
    n, v0, slow = r.seconds(), r.meta["segs"][0]["v0"], r.slow
    out = R.finish(r.stop(), Path(tempfile.mkdtemp()) / "빠름.mp4")
    fl.p.kill()
    flash = seen(out)
    off = [round(min(flash, key=lambda g: abs(g - (b - v0))) - (b - v0), 3) for b in fl.at if 0.1 < b - v0 < n - 0.3]
    print("fast slow=", slow, r.meta.get("why_slow"), "flash", off, R.info(out), n)
    assert off and max(map(abs, off)) < 0.12
    near(R.info(out).seconds, n, 0.5, "빠른 방식 길이")


def main():
    if R.WIN:
        winapi.dpi_aware()
        fast()
    test_track()
    test_fit()
    tmp = Path(tempfile.mkdtemp(prefix="bcam_"))
    root = tmp / "녹화중"
    opt = lambda **k: R.Options(rect=(10, 10, 641, 361), fps=20, **k)  # noqa: E731
    fl = Flash()
    time.sleep(1)
    s, m = Fake("sys", quiet=True), Fake("mic", ch=1, rate=44100)
    r = R.Recorder(root, opt(), [s.t, m.t])
    r.start()
    time.sleep(3)
    r.pause()
    a = r.seconds()
    time.sleep(1.5)
    near(r.seconds(), a, 0.01, "쉬는 동안 시간")
    assert not R.leftovers(root), "쓰는 중인 녹화"
    r.resume()
    time.sleep(2.2)
    segs = r.meta["segs"]
    d = r.stop()
    want = r.seconds()
    lens = [R.seg_seconds(d, x) for x in segs]
    out = R.finish(d, tmp / "결과 영상.mp4", R.Job())
    i = R.info(out)
    near(i.seconds, want, 0.3, "길이")
    assert (i.w, i.h, i.audio) == (640, 360, True) and not d.exists(), i
    # 소리 자리: 첫 토막과 둘째 토막의 '삐'가 제자리에 있는지
    exp, vis, base = [], [], 0
    for x, n in zip(segs, lens):
        exp += [b - x["v0"] + base for b in s.beeps if 0.05 < b - x["v0"] < n - 0.1]
        vis += [b - x["v0"] + base for b in fl.at if 0.1 < b - x["v0"] < n - 0.3]
        base += n
    fl.p.kill()
    flash = seen(out)
    print("flash", [round(min(flash, key=lambda g: abs(g - e)) - e, 3) for e in vis])
    for e in vis:
        near(min(flash, key=lambda g: abs(g - e)), e, 0.11, f"화면 자리 {flash} {vis}")
    got = heard(out)
    for e in exp:
        near(min(got, key=lambda g: abs(g - e)), e, 0.06, f"소리 자리 {got} {exp}")
    # 되살리기: 쓰던 프로그램이 갑자기 죽은 것처럼
    r = R.Recorder(root, opt(), [])
    r.start()
    time.sleep(2.5)
    r._kill()
    r.lock.close()
    left = R.leftovers(root)
    assert left == [r.dir], left
    back = R.finish(left[0], tmp / "되살림.mp4")
    assert R.info(back).seconds > 1, "되살리기"
    # 화면 받기가 끊기면 이어서
    r = R.Recorder(root, opt(), [])
    r.start()
    time.sleep(1)
    r.proc.kill()
    r.proc.wait()
    assert r.broken()
    r.mend()
    time.sleep(1)
    R.finish(r.stop(), tmp / "이어짐.mp4")
    # 찍던 창이 옮겨지고 커지면: 끝을 버리고, 자리를 바꿔 처음 크기에 맞춰 이어서
    r = R.Recorder(root, opt(), [])
    r.start()
    time.sleep(2)
    r.pause(0.5)
    r.move((50, 60, 701, 301), None)
    r.resume()
    time.sleep(1)
    want = r.seconds()
    j = R.info(R.finish(r.stop(), tmp / "따라감.mp4"))
    assert (j.w, j.h) == (640, 360), j
    near(j.seconds, want, 0.3, "따라간 길이")
    # 얼굴 넣기 (가짜 초록 카메라)
    os.environ["BCAM_FAKE_CAMERA"] = "1"
    r = R.Recorder(root, opt(camera="가짜"), [])
    r.start()
    time.sleep(2)
    c = R.finish(r.stop(), tmp / "얼굴.mp4")
    g = R.frame(c, 1).getpixel((640 - 8 - 60, 360 - 8 - 40))
    assert g[1] > 180 and g[0] < 90, g
    del os.environ["BCAM_FAKE_CAMERA"]
    # 소리만
    s = Fake("sys")
    r = R.Recorder(root, R.Options(mode="audio"), [s.t])
    r.start()
    time.sleep(2)
    near(R.info(R.finish(r.stop(), tmp / "소리.mp3")).seconds, 2, 0.3, "소리만")
    # 다음 작업
    near(R.info(R.trim(out, 1, 3.5)).seconds, 2.5, 0.12, "자르기")
    near(R.info(R.sound_only(out)).seconds, i.seconds, 0.2, "소리 뽑기")
    assert R.gif(out, 0, 2).stat().st_size > 1000
    assert R.frame(out, 0.5).size == (640, 360)
    noisy = tmp / "큰 영상.mp4"
    R.work(["-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=20,noise=alls=40:allf=t", "-c:v", "libx264", "-preset", "ultrafast", noisy], 20, None, "")
    sm = R.shrink(noisy, 5)
    assert sm.stat().st_size <= 5.0e6, sm.stat().st_size
    print("core ok")


if __name__ == "__main__":
    main()
