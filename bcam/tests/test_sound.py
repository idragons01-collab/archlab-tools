"""진짜 소리 장치로: 스피커로 '삐' 소리를 내면서 화면과 함께 녹음해, 소리가 제자리에 들어갔는지 본다. 장치가 없으면 건너뛴다."""
import math
import sys
import tempfile
import threading
import time
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import reccore as R  # noqa: E402
import sound  # noqa: E402
from test_reccore import heard  # noqa: E402


def main():
    s = sound.Sound()
    print("mics", s.mics())
    try:
        t = s.open("sys")
    except R.RecError as e:
        print("SKIPPED 소리 장치 없음:", e)
        return
    print("loopback", t.label, t.rate, t.ch)
    r = R.Recorder(Path(tempfile.mkdtemp()), R.Options(rect=(0, 0, 640, 360), fps=20), [t])
    r.start()
    at = []

    def play():
        p = sound.pa.PyAudio()
        d = p.get_default_wasapi_device(d_out=True)
        rate, ch = int(d["defaultSampleRate"]), d["maxOutputChannels"]
        beep = array("h", [int(14000 * math.sin(i * 2 * math.pi * 1000 / rate)) for i in range(rate // 5) for _ in range(ch)]).tobytes()
        for wait in (1.0, 1.5):  # 사이에는 아무 소리도 내지 않는다
            time.sleep(wait)
            o = p.open(format=sound.pa.paInt16, channels=ch, rate=rate, output=True, output_device_index=d["index"])
            at.append(time.perf_counter() + o.get_output_latency())
            o.write(beep)
            time.sleep(0.3)
            o.close()
        p.terminate()
    th = threading.Thread(target=play)
    th.start()
    th.join()
    time.sleep(0.5)
    v0 = r.meta["segs"][0]["v0"]
    got = heard(R.finish(r.stop(), Path(tempfile.mkdtemp()) / "소리.mp4"))
    want = [a - v0 for a in at]
    print("heard", got, "want", want)
    assert got, "소리가 안 들어옴"
    for x in want:
        assert min(abs(x - g) for g in got) < 0.2, "소리 자리"
    print("sound ok")


if __name__ == "__main__":
    main()
