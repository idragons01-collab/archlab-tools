"""소리 장치: 컴퓨터에서 나는 소리(WASAPI 루프백)와 마이크."""
from __future__ import annotations

import os
import threading

from reccore import RecError, Track

try:
    import pyaudiowpatch as pa
except ImportError:
    pa = None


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

    def open(self, kind: str, device: str = "") -> Track:
        """kind: "sys"(컴퓨터 소리) 또는 "mic". device가 비면 윈도우 기본 장치."""
        if os.environ.get("BCAM_FAKE_SOUND"):
            return self._fake(kind)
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
                t = Track(kind, int(d["defaultSampleRate"]), min(int(d["maxInputChannels"]), 8) or 2)

                def got(data, _n, _time, _status):
                    t.feed(data)
                    return None, pa.paContinue
                s = p.open(format=pa.paInt16, channels=t.ch, rate=t.rate, input=True, input_device_index=int(d["index"]),
                           frames_per_buffer=t.rate // 50, stream_callback=got)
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

    def _fake(self, kind) -> Track:
        """소리 장치가 없는 점검 컴퓨터용."""
        t = Track(kind, 48000, 2)
        stop = threading.Event()

        def go():
            while not stop.wait(0.02):
                t.feed((b"\x00\x08" * 2 + b"\x00\xf8" * 2) * 480)
        threading.Thread(target=go, daemon=True).start()
        t.close_device, t.alive, t.label = stop.set, lambda: not stop.is_set(), "점검용"
        return t
