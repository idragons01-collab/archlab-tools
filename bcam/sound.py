"""소리 장치: 컴퓨터에서 나는 소리(WASAPI 루프백)와 마이크."""
from __future__ import annotations

import os
import threading
import warnings
from array import array

from reccore import RecError, Track

try:
    import pyaudiowpatch as pa
except ImportError:
    pa = None


with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    import audioop  # 파이썬 3.12까지 들어 있다 (빌드가 3.12)


def fitter(t: Track, rate: int, ch: int):
    """녹화 중에 장치가 바뀌면 빠르기(rate)와 채널 수가 달라질 수 있다. 처음 것에 맞춰 바꾼다."""
    if (rate, ch) == (t.rate, t.ch):
        return lambda data: data
    st = [None]

    def fit(data):
        src = array("h", data)
        out = array("h", bytes(len(src) // ch * t.ch * 2))
        for k in range(t.ch):
            out[k::t.ch] = src[min(k, ch - 1)::ch]
        got, st[0] = audioop.ratecv(out.tobytes(), 2, t.ch, rate, t.rate, st[0])
        return got
    return fit


class Sound:
    """장치를 찾고 연다. PortAudio는 장치 목록을 켤 때 한 번만 읽으므로, 이어폰을 새로 꽂은 것도 보이게 쓸 때마다 새로 연다."""

    def __init__(self):
        self.lock = threading.Lock()

    def mics(self) -> list[str]:
        if not pa:
            return []
        with self.lock:
            p = pa.PyAudio()
            try:
                api = p.get_host_api_info_by_type(pa.paWASAPI)["index"]
                return [d["name"] for d in (p.get_device_info_by_index(i) for i in range(p.get_device_count()))
                        if d["hostApi"] == api and d["maxInputChannels"] > 0 and not d.get("isLoopbackDevice")]
            except OSError:
                return []
            finally:
                p.terminate()

    def reopen(self, tracks: list[Track], device: str = ""):
        """찍는 중에 이어폰을 꽂거나 뺐을 때 지금 장치로 다시 잇는다. 모두 닫아야 장치 목록이 새로 읽힌다."""
        for t in tracks:
            try:
                t.close_device()
            except OSError:
                pass
            t.close_device, t.alive = lambda: None, lambda: False
        for t in tracks:
            try:
                self.open(t.name, device if t.name == "mic" else "", t)
            except RecError:
                pass  # alive가 False로 남아 화면에 알리고, 조금 뒤 다시 해 본다

    def open(self, kind: str, device: str = "", into: Track | None = None) -> Track:
        """kind: "sys"(컴퓨터 소리) 또는 "mic". device가 비면 윈도우 기본 장치. into가 있으면 그 줄에 이어 적는다."""
        if os.environ.get("BCAM_FAKE_SOUND"):
            return self._fake(kind, into)
        what = "컴퓨터 소리" if kind == "sys" else "마이크"
        if not pa:
            raise RecError(f"{what}를 쓸 수 없습니다.")
        with self.lock:
            p = pa.PyAudio()
            try:
                if kind == "sys":
                    d = p.get_default_wasapi_loopback()
                else:
                    api = p.get_host_api_info_by_type(pa.paWASAPI)
                    d = next((x for x in (p.get_device_info_by_index(i) for i in range(p.get_device_count()))
                              if device and x["name"] == device and x["hostApi"] == api["index"]
                              and x["maxInputChannels"] > 0 and not x.get("isLoopbackDevice")), None)
                    d = d or p.get_device_info_by_index(api["defaultInputDevice"])
                rate, ch = int(d["defaultSampleRate"]), min(int(d["maxInputChannels"]), 8) or 2
                t = into or Track(kind, rate, ch)
                fit = fitter(t, rate, ch)

                def got(data, _n, _time, _status):
                    t.feed(fit(data))
                    return None, pa.paContinue
                s = p.open(format=pa.paInt16, channels=ch, rate=rate, input=True, input_device_index=int(d["index"]),
                           frames_per_buffer=rate // 50, stream_callback=got)
            except (OSError, LookupError, ValueError, StopIteration) as e:
                p.terminate()
                more = ("\n윈도우 설정 > 개인 정보 > 마이크에서 '데스크톱 앱이 마이크에 접근' 이 켜져 있는지도 봐 주세요."
                        if kind == "mic" else "\n스피커나 이어폰이 연결되어 있는지 봐 주세요.")
                raise RecError(f"{what}를 열 수 없습니다.{more}") from e

        def close():
            with self.lock:
                try:
                    s.stop_stream()
                    s.close()
                finally:
                    p.terminate()
        t.close_device, t.alive, t.label = close, s.is_active, d["name"]
        return t

    def _fake(self, kind, into=None) -> Track:
        """소리 장치가 없는 점검 컴퓨터용."""
        t = into or Track(kind, 48000, 2)
        stop = threading.Event()

        def go():
            while not stop.wait(0.02):
                t.feed((b"\x00\x08" * 2 + b"\x00\xf8" * 2) * 480)
        threading.Thread(target=go, daemon=True).start()
        t.close_device, t.alive, t.label = stop.set, lambda: not stop.is_set(), "점검용"
        return t
