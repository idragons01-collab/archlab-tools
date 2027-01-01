"""BCAM 녹화 핵심 (화면과 분리): 화면·소리를 따로 받아 두었다가 끝날 때 하나의 MP4로 합친다.

왜 이렇게 하나
  - 일시정지할 때마다 토막(v001.mkv, v002.mkv …)으로 나눈다. MKV는 쓰다가 끊겨도 그때까지 찍은 것이 남으므로,
    PC가 꺼지거나 프로그램이 멈춰도 다음에 켤 때 되살릴 수 있다.
  - 소리는 시계에 맞춰 적는다(Track). 아무 소리도 안 나는 동안에는 윈도우가 소리 자료를 주지 않으므로,
    그 빈 시간을 채우지 않으면 뒤쪽 소리가 앞으로 밀린다.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path

from PIL import Image

WIN = sys.platform == "win32"
VIDEO_EXT, AUDIO_EXT = (".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm"), (".mp3", ".m4a", ".wav")
QUALITY = ("작게", "보통", "또렷하게")
RATE = 48000


class RecError(Exception):
    """사람에게 그대로 보여 줄 수 있는 오류."""


class Cancelled(Exception):
    pass


class Job:
    """오래 걸리는 일 하나. step(0~1, 글)으로 알리고, stop()이 불리면 돌던 ffmpeg를 끝낸다."""

    def __init__(self):
        self.stopped, self.proc, self._step = False, None, lambda part, text: None

    def step(self, part, text=""):
        if self.stopped:
            raise Cancelled
        self._step(part, text)

    def stop(self):
        self.stopped = True
        p = self.proc
        if p and p.poll() is None:
            p.kill()


# ------------------------------------------------------------------ ffmpeg
def ffmpeg() -> str:
    name = "ffmpeg.exe" if WIN else "ffmpeg"
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "engine" / name
    return os.environ.get("BCAM_FFMPEG") or (str(base) if base.exists() else shutil.which("ffmpeg") or name)


def _popen(args: list, **kw) -> subprocess.Popen:
    if WIN:
        kw["creationflags"] = kw.get("creationflags", 0) | 0x08000000  # 검은 창이 뜨지 않게
    return subprocess.Popen([ffmpeg(), "-hide_banner", *map(str, args)], **kw)


def _run(args: list, timeout: float = 30, cwd=None) -> tuple[int, str, bytes]:
    p = _popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        return -1, "timeout", b""
    return p.returncode, err.decode("utf-8", "replace"), out


def work(args: list, total: float, job: Job | None, text: str, cwd=None):
    """ffmpeg를 돌리면서 얼마나 됐는지 알린다."""
    p = _popen(["-nostats", "-progress", "pipe:1", "-y", *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
               stderr=subprocess.PIPE, cwd=cwd)
    tail: deque[str] = deque(maxlen=30)
    th = threading.Thread(target=lambda: [tail.append(x.decode("utf-8", "replace")) for x in p.stderr], daemon=True)
    th.start()
    if job:
        job.proc = p
    for line in p.stdout:
        m = re.match(rb"out_time_us=(\d+)", line)
        if m and job and not job.stopped:
            job._step(min(0.99, int(m[1]) / 1e6 / total) if total > 0 else None, text)
    p.wait()
    th.join(2)
    if job:
        job.proc = None
        if job.stopped:
            raise Cancelled
    if p.returncode:
        last = [x.strip() for x in tail if x.strip()]
        full = any("No space left" in x for x in last)
        raise RecError("저장할 공간이 부족합니다. 디스크를 비우고 다시 해 주세요." if full else
                       "영상을 만들지 못했습니다.\n" + "\n".join(last[-3:]))


@dataclass
class Info:
    seconds: float = 0
    w: int = 0
    h: int = 0
    fps: float = 0
    audio: bool = False


def info(path: Path) -> Info:
    _c, err, _o = _run(["-i", path])
    r = Info()
    if m := re.search(r"Duration: (\d+):(\d+):([\d.]+)", err):
        r.seconds = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    if m := re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", err):
        r.w, r.h = int(m[1]), int(m[2])
    if m := re.search(r"([\d.]+) fps", err):
        r.fps = float(m[1])
    r.audio = "Audio:" in err
    return r


def real_seconds(path: Path) -> float:
    """토막 길이. 끝맺지 못한 파일은 처음부터 끝까지 훑어 잰다."""
    i = info(path)
    if i.seconds:
        return i.seconds
    _c, err, _o = _run(["-i", path, "-map", "0:v:0", "-c", "copy", "-f", "null", "-"], 600)
    t = re.findall(r"time=(\d+):(\d+):([\d.]+)", err)
    return int(t[-1][0]) * 3600 + int(t[-1][1]) * 60 + float(t[-1][2]) + 1 / (i.fps or 30) if t else 0.0


def frame(path: Path, at: float, width: int = 1280) -> Image.Image | None:
    _c, _e, out = _run(["-ss", f"{max(0, at):.3f}", "-i", path, "-frames:v", "1", "-vf", f"scale='min({width},iw)':-2",
                        "-f", "image2pipe", "-c:v", "bmp", "-"])
    try:
        return Image.open(io.BytesIO(out)).convert("RGB")
    except Exception:  # noqa: BLE001  소리만 있는 파일, 끝을 지난 시각
        return None


# ------------------------------------------------------------------ 압축 방식
_Q = {"작게": 0, "보통": 1, "또렷하게": 2}


def enc_args(enc: str, quality: str, w: int = 1920, h: int = 1080, fps: int = 30) -> list[str]:
    q = _Q.get(quality, 1)
    gop = ["-g", str(fps * 2), "-bf", "0"]  # B프레임이 없어야 끊긴 파일의 길이도 정확히 잰다
    if enc == "h264_nvenc":
        return ["-c:v", enc, "-preset", "p4", "-rc", "vbr", "-cq", ("32", "26", "20")[q], "-b:v", "0", *gop]
    if enc == "h264_qsv":
        return ["-c:v", enc, "-global_quality", ("31", "25", "20")[q], *gop]
    if enc == "h264_amf":
        v = ("30", "24", "19")[q]
        return ["-c:v", enc, "-rc", "cqp", "-qp_i", v, "-qp_p", v, "-qp_b", v, *gop]
    big = w * h * fps > 2560 * 1440 * 31
    return ["-c:v", "libx264", "-preset", "ultrafast" if big else "veryfast", "-crf", ("28", "23", "18")[q], *gop]


def find_encoder() -> str:
    """그래픽 카드로 압축할 수 있으면 그것을 쓴다 (CPU를 덜 써서 캐드와 같이 돌려도 덜 느려진다)."""
    for enc in ("h264_nvenc", "h264_qsv", "h264_amf") if WIN else ():
        code, _e, _o = _run(["-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=0.4", "-pix_fmt", "yuv420p", *enc_args(enc, "보통"),
                             "-f", "null", "-"], 15)
        if code == 0:
            return enc
    return "libx264"


def pick_encoder(enc: str, w: int, h: int) -> str:
    """그래픽 카드 압축은 너무 작거나 폭이 4096을 넘는 화면을 못 다룬다."""
    return enc if 256 <= w <= 4096 and 256 <= h <= 4096 else "libx264"


def cameras() -> list[str]:
    if not WIN:
        return []
    _c, err, _o = _run(["-list_devices", "true", "-f", "dshow", "-i", "dummy"])
    return re.findall(r'"([^"]+)" \((?:video|none)\)', err)


# ------------------------------------------------------------------ 소리 한 줄
class Track:
    """소리 장치 하나. 시계에 맞춰 적는다. 쉬는 동안에는 빈 소리를 넣고, 앞서 나가면 버린다."""
    SLACK = 0.15

    def __init__(self, name: str, rate: int, ch: int):
        self.name, self.rate, self.ch = name, rate, ch
        self.level = 0.0
        self.f = None
        self.lock = threading.Lock()
        self.close_device = lambda: None

    def begin(self, path: Path, now: float | None = None) -> float:
        with self.lock:
            self.t0, self.done, self.fresh = now or time.perf_counter(), 0, True
            self.f = open(path, "wb")
            return self.t0

    def _pad(self, n: int):
        self.done += n
        block = bytes(self.ch * 2 * self.rate)
        while n > 0:
            self.f.write(block[:min(n, self.rate) * self.ch * 2])
            n -= self.rate

    def feed(self, data: bytes, now: float | None = None):
        now = now or time.perf_counter()
        n = len(data) // (2 * self.ch)
        part = memoryview(data)[:len(data) // 2 * 2].cast("h")[::max(1, n // 200)]
        peak = max((abs(v) for v in part), default=0) / 32768
        self.level = max(peak, self.level * 0.8)
        with self.lock:
            if not self.f:
                return
            lag = round((now - self.t0) * self.rate) - (self.done + n)
            slack = round(self.SLACK * self.rate)
            if lag > (0 if self.fresh else slack):
                self._pad(lag)
            elif lag < -slack:
                return
            self.fresh = False
            self.f.write(data)
            self.done += n

    def end(self, now: float | None = None):
        with self.lock:
            if self.f:
                lag = round(((now or time.perf_counter()) - self.t0) * self.rate) - self.done
                if lag > 0:
                    self._pad(lag)
                self.f.close()
                self.f = None


# ------------------------------------------------------------------ 녹화
@dataclass
class Options:
    mode: str = "screen"                 # screen, region, window, camera, audio
    rect: tuple = (0, 0, 0, 0)           # 왼쪽, 위, 폭, 높이 (모니터 전체 좌표)
    output: tuple | None = None          # (ddagrab 번호, 그 모니터의 왼쪽, 위). 없으면 gdigrab
    fps: int = 30
    quality: str = "보통"
    encoder: str = "libx264"
    mouse: bool = True
    camera: str = ""                     # 얼굴 넣기 또는 카메라 녹화에 쓸 카메라
    cam_corner: str = "오른쪽 아래"
    cam_size: int = 20                   # 화면 폭의 %
    denoise: bool = True
    mic_gain: float = 1.0


CORNERS = {"오른쪽 아래": "W-w-M:H-h-M", "왼쪽 아래": "M:H-h-M", "오른쪽 위": "W-w-M:M", "왼쪽 위": "M:M"}
COLOR = "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p"


class Recorder:
    """start → pause/resume → stop. 그다음 finish(폴더, 저장할 파일)."""

    def __init__(self, root: Path, opt: Options, tracks: list[Track]):
        if opt.mode == "audio" and not tracks:
            raise RecError("녹음할 소리가 없습니다. 컴퓨터 소리나 마이크를 켜 주세요.")
        x, y, w, h = opt.rect
        opt.rect = (x, y, w // 2 * 2, h // 2 * 2)  # 영상 크기는 짝수여야 한다
        if opt.mode not in ("audio", "camera") and min(opt.rect[2:]) < 32:
            raise RecError("녹화할 영역이 너무 작습니다.")
        self.opt, self.tracks = opt, tracks
        self.dir = root / time.strftime("%Y%m%d_%H%M%S")
        while self.dir.exists():
            self.dir = self.dir.with_name(self.dir.name + "_")
        self.dir.mkdir(parents=True)
        self.lock = _lock(self.dir)
        self.meta = {"made": time.time(), "opt": asdict(opt), "segs": [],
                     "tracks": [{"name": t.name, "rate": t.rate, "ch": t.ch} for t in tracks]}
        self.proc = None
        self.tail: deque[str] = deque(maxlen=40)
        self.state = "ready"
        self.past, self.t0 = 0.0, None
        self.shape = opt.rect[2:]  # 완성 영상의 크기. 찍던 창의 크기가 바뀌어도 그대로 둔다
        self.slow = not (WIN and opt.output and not opt.camera)  # 예비 방식(gdigrab)으로 찍는지
        self.breaks = 0

    # ---- 명령
    def _grab(self) -> tuple[list, str]:
        """(입력, 거르개). 거르개 끝은 [v]. showinfo는 첫 장면이 찍힌 순간을 알려 준다."""
        o = self.opt
        x, y, w, h = o.rect
        see = "showinfo=checksum=0"
        zero = f"setpts=PTS-STARTPTS,{COLOR}[v]"
        W, H = self.shape
        fit = "" if (w, h) == (W, H) else f",scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:-1:-1"
        cam = ["-use_wallclock_as_timestamps", "1", "-f", "dshow", "-rtbufsize", "256M", "-i", f"video={o.camera}"]
        if os.environ.get("BCAM_FAKE_CAMERA"):  # 카메라가 없는 점검 컴퓨터용
            cam = ["-use_wallclock_as_timestamps", "1", "-f", "lavfi", "-i", "color=c=0x00ff00:s=640x480:r=30,realtime"]
        if o.mode == "camera":
            return cam, f"[0:v]{see},scale=trunc(iw/2)*2:trunc(ih/2)*2,{zero}"
        if not self.slow:
            n, left, top = o.output
            return [], (f"ddagrab=output_idx={n}:framerate={o.fps}:draw_mouse={int(o.mouse)}:video_size={w}x{h}:offset_x={x - left}:"
                        f"offset_y={y - top}:output_fmt=8bit,hwdownload,format=bgra,{see}{fit},{zero}")
        if WIN:
            scr = ["-f", "gdigrab", "-framerate", o.fps, "-draw_mouse", int(o.mouse), "-offset_x", x, "-offset_y", y,
                   "-video_size", f"{w}x{h}", "-i", "desktop"]
        else:
            scr = ["-f", "x11grab", "-framerate", o.fps, "-draw_mouse", int(o.mouse), "-video_size", f"{w}x{h}",
                   "-i", f"{os.environ.get('DISPLAY', ':0')}+{x},{y}"]
        if not o.camera:
            return scr, f"[0:v]{see}{fit},{zero}"
        cw, m = max(64, W * o.cam_size // 100) // 2 * 2, max(8, W // 80)
        pos = CORNERS[o.cam_corner].replace("M", str(m))
        return cam + scr, (f"[0:v]scale={cw}:-2,pad=iw+6:ih+6:3:3:white[c];[1:v]{see}{fit}[s];"
                           f"[s][c]overlay={pos}:eof_action=pass:repeatlast=1,{zero}")

    def _launch(self, path: Path) -> float:
        """ffmpeg를 켜고 첫 장면이 찍힌 시각(perf_counter)을 돌려준다."""
        o = self.opt
        src, flt = self._grab()
        enc = pick_encoder(o.encoder, *(self.shape if o.mode != "camera" else (1280, 720)))
        args = ["-loglevel", "info", "-nostats", "-copyts", *src, "-filter_complex", flt, "-map", "[v]",
                *enc_args(enc, o.quality, self.shape[0] or 1280, self.shape[1] or 720, o.fps), "-fps_mode", "cfr", "-r", o.fps,
                "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-cluster_time_limit", "1000",
                "-flush_packets", "1", "-y", path]
        ready, first, base = threading.Event(), [], [1e-6]
        p = self.proc = _popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        tail = self.tail
        tail.clear()

        def listen():
            for raw in p.stderr:
                if m := re.search(rb"config in time_base: (\d+)/(\d+)", raw):
                    base[0] = int(m[1]) / int(m[2])
                elif b"pts_time:" in raw:
                    if not first:
                        now, wall = time.perf_counter(), time.time()
                        m = re.search(rb"pts:\s*(\d+)", raw)  # pts_time은 자릿수가 잘려 나온다
                        pts = int(m[1]) * base[0] if m else 0
                        # 화면을 받은 시각이 적혀 있으면 그것을, 아니면 지금을 쓴다
                        late = next((c - pts for c in (wall, now) if pts > 100 and 0 <= c - pts < 20), 0.0)
                        first.append(now - late)
                        ready.set()
                elif b"Parsed_showinfo" not in raw:
                    tail.append(raw.decode("utf-8", "replace").strip())
            ready.set()
        threading.Thread(target=listen, daemon=True).start()
        ready.wait(20 if o.camera or o.mode == "camera" else 10)
        if not first:
            self._kill()
            raise RecError("화면을 받지 못했습니다.\n" + "\n".join([x for x in tail if x][-3:]))
        return first[0]

    def _kill(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(5)

    def _begin(self):
        i = len(self.meta["segs"]) + 1
        seg = {"video": None, "v0": None, "audio": []}
        for k, t in enumerate(self.tracks):
            name = f"a{i:03}_{k}.pcm"
            seg["audio"].append({"file": name, "t0": t.begin(self.dir / name)})
        try:
            if self.opt.mode == "audio":
                seg["v0"] = time.perf_counter()
            else:
                seg["video"] = f"v{i:03}.mkv"
                try:
                    seg["v0"] = self._launch(self.dir / seg["video"])
                except RecError as e:
                    if self.slow or self.opt.mode == "camera":
                        raise
                    self.meta["why_slow"] = f"{e}\n" + "\n".join(self.tail)
                    self.slow = True  # 빠른 방식이 안 되면 어디서나 되는 방식으로
                    seg["v0"] = self._launch(self.dir / seg["video"])
        except RecError:
            for t in self.tracks:
                t.end()
            raise
        self.meta["segs"].append(seg)
        self._save()
        self.t0, self.state = seg["v0"], "rec"

    def _finish_seg(self, cut: float = 0.0):
        """cut: 끝에서 버릴 길이(초). 창이 움직인 걸 알아채기 전에 찍힌 남의 화면을 남기지 않으려고."""
        now = time.perf_counter()
        p = self.proc
        if p and p.poll() is None:
            try:
                p.stdin.write(b"q")
                p.stdin.flush()
                p.wait(15)
            except (OSError, subprocess.TimeoutExpired):
                self._kill()
        self.proc = None
        for t in self.tracks:
            t.end()
        if self.t0 is not None:
            n = max(0.0, now - self.t0 - cut)
            self.past += n
            if self.meta["segs"]:
                self.meta["segs"][-1]["len"] = n
        self.t0 = None
        self._save()

    def _save(self):
        tmp = self.dir / "녹화.tmp"
        tmp.write_text(json.dumps(self.meta, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.dir / "녹화.json")

    # ---- 밖에서 부르는 것
    def start(self):
        try:
            self._begin()
        except Exception:
            self.close()
            shutil.rmtree(self.dir, ignore_errors=True)
            raise

    def pause(self, cut: float = 0.0):
        if self.state == "rec":
            self.state = "busy"
            self._finish_seg(cut)
            self.state = "pause"

    def move(self, rect: tuple, output: tuple | None):
        """쉬는 동안 찍을 자리를 바꾼다. 크기가 달라지면 처음 크기 안에 맞춰 넣는다."""
        x, y, w, h = rect
        self.opt.rect, self.opt.output = (x, y, w // 2 * 2, h // 2 * 2), output
        self.slow = self.slow or not output

    def resume(self):
        if self.state == "pause":
            self.state = "busy"
            try:
                self._begin()
            except RecError:
                self.state = "pause"
                raise

    def broken(self) -> bool:
        """화면 받기가 저절로 끝났는지 (해상도 바뀜, 관리자 확인 창, 원격 접속 등)."""
        return self.state == "rec" and self.proc is not None and self.proc.poll() is not None

    def mend(self):
        """끊긴 자리부터 이어서 찍는다."""
        self.breaks += 1
        if self.breaks > 8:
            raise RecError("화면 받기가 자꾸 끊겨 녹화를 마칩니다.")
        self.state = "busy"
        self._finish_seg()
        if self.breaks > 1 and self.opt.mode != "camera":
            self.slow = True
        time.sleep(0.4)
        self._begin()

    def stop(self, cut: float = 0.0) -> Path:
        if self.state in ("rec", "busy"):
            self._finish_seg(cut)
        self.state = "done"
        self.close()
        return self.dir

    def close(self):
        self._kill()
        for t in self.tracks:
            t.end()
            try:
                t.close_device()
            except Exception:  # noqa: BLE001
                pass
        if self.lock:
            self.lock.close()
            self.lock = None

    def seconds(self) -> float:
        return self.past + (time.perf_counter() - self.t0 if self.t0 is not None and self.state == "rec" else 0)

    def size(self) -> int:
        return sum(f.stat().st_size for f in self.dir.glob("*.*"))


# ------------------------------------------------------------------ 되살리기
def _lock(d: Path):
    f = open(d / "쓰는중", "w")
    if not WIN:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return f


def leftovers(root: Path) -> list[Path]:
    """끝맺지 못한 녹화 폴더. 지금 다른 BCAM이 쓰고 있는 것은 뺀다."""
    out = []
    for d in sorted(root.glob("*")) if root.is_dir() else []:
        if not (d / "녹화.json").exists():
            continue
        mark = d / "쓰는중"
        try:
            if WIN:
                mark.unlink(missing_ok=True)  # 쓰는 중이면 윈도우가 지우지 못하게 막는다
            elif mark.exists():
                import fcntl
                with open(mark) as f:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            continue
        out.append(d)
    return out


def _join_audio(d: Path, meta: dict, k: int, lens: list[float], job: Job | None) -> Path | None:
    """토막 소리를 영상에 맞춰 자르고 채워 하나로 잇는다."""
    t = meta["tracks"][k]
    size = 2 * t["ch"]
    out, any_ = d / f"소리{k}.pcm", False
    with open(out, "wb") as f:
        for seg, sec in zip(meta["segs"], lens):
            want = round(sec * t["rate"]) * size
            a = seg["audio"][k]
            skip = round((seg["v0"] - a["t0"]) * t["rate"]) * size
            if skip < 0:
                f.write(bytes(min(-skip, want)))
                want -= min(-skip, want)
                skip = 0
            try:
                with open(d / a["file"], "rb") as src:
                    src.seek(skip)
                    while want > 0 and (buf := src.read(min(want, 1 << 20))):
                        f.write(buf)
                        want -= len(buf)
                        any_ = True
                        if job:
                            job.step(None, "소리 맞추는 중")
            except OSError:
                pass
            while want > 0:
                f.write(bytes(min(want, 1 << 20)))
                want -= 1 << 20
    return out if any_ else None


def seg_seconds(d: Path, s: dict) -> float:
    """영상 토막에서 쓸 길이. 멈춤을 누른 뒤 도구가 꺼지기까지 더 찍힌 것은 버린다."""
    f = d / s["video"]
    n = real_seconds(f) if f.exists() else 0
    return min(n, s.get("len", n))


def finish(d: Path, out: Path, job: Job | None = None) -> Path:
    """녹화 폴더를 하나의 파일로. 다 되면 녹화 폴더를 지운다."""
    meta = json.loads((d / "녹화.json").read_text(encoding="utf-8"))
    o = meta["opt"]
    only = o["mode"] == "audio"
    segs, lens = [], []
    for s in meta["segs"]:
        if only:
            a = s["audio"][0]
            f = d / a["file"]
            n = f.stat().st_size / (2 * meta["tracks"][0]["ch"] * meta["tracks"][0]["rate"]) if f.exists() else 0
            sec = s.get("len") or n
        else:
            sec = seg_seconds(d, s)
        if sec > 0.05:
            segs.append(s)
            lens.append(sec)
    if not segs:
        raise RecError("녹화된 내용이 없습니다.")
    meta["segs"] = segs
    total = sum(lens)
    args, flt, mix = [], [], []
    if not only:
        (d / "목록.txt").write_text("".join(f"file '{s['video']}'\noutpoint {n:.6f}\nduration {n:.6f}\n" for s, n in zip(segs, lens)), encoding="utf-8")
        args += ["-f", "concat", "-safe", "0", "-i", "목록.txt"]
    for k, t in enumerate(meta["tracks"]):
        pcm = _join_audio(d, meta, k, lens, job)
        if not pcm:
            continue
        i = len(mix) + (0 if only else 1)
        args += ["-f", "s16le", "-ar", t["rate"], "-ac", t["ch"], "-i", pcm.name]
        clean = "highpass=f=70,afftdn=nr=12:nf=-40:tn=1," if t["name"] == "mic" and o["denoise"] else ""
        gain = f"volume={o['mic_gain']}," if t["name"] == "mic" and o["mic_gain"] != 1 else ""
        flt.append(f"[{i}:a]{clean}{gain}aresample={RATE},aformat=sample_fmts=fltp:channel_layouts=stereo[m{k}]")
        mix.append(f"[m{k}]")
    if mix:
        joined = f"{''.join(mix)}amix=inputs={len(mix)}:normalize=0," if len(mix) > 1 else f"{mix[0]}"
        flt.append(joined + "alimiter=limit=0.95:level=disabled[a]")
        args += ["-filter_complex", ";".join(flt)]
    elif only:
        raise RecError("녹음된 소리가 없습니다.")
    args += [] if only else ["-map", "0:v", "-c:v", "copy"]
    if mix:
        args += ["-map", "[a]", *(["-c:a", "libmp3lame", "-b:a", "192k"] if only else ["-c:a", "aac", "-b:a", "192k"])]
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name("." + out.stem + ".만드는중" + out.suffix)
    try:
        work([*args, *([] if only else ["-movflags", "+faststart"]), part.resolve()], total, job, "저장하는 중", cwd=d)
        out = unique(out)
        os.replace(part, out)
    finally:
        part.unlink(missing_ok=True)
    shutil.rmtree(d, ignore_errors=True)
    return out


def unique(p: Path) -> Path:
    n, q = 2, p
    while q.exists():
        q = p.with_name(f"{p.stem} ({n}){p.suffix}")
        n += 1
    return q


# ------------------------------------------------------------------ 녹화한 다음
def _make(out: Path, args: list, total: float, job: Job | None, text: str) -> Path:
    out = unique(out)
    part = out.with_name("." + out.stem + ".만드는중" + out.suffix)
    try:
        work([*args, part], total, job, text)
        os.replace(part, out)
    finally:
        part.unlink(missing_ok=True)
    return out


def trim(src: Path, a: float, b: float, job: Job | None = None) -> Path:
    """a~b초만 남긴 새 파일. 고른 장면에서 정확히 잘리도록 다시 압축한다."""
    if b - a < 0.1:
        raise RecError("남길 길이가 너무 짧습니다.")
    cut = ["-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", src]
    if src.suffix.lower() in AUDIO_EXT:
        return _make(src.with_name(src.stem + "_자름.mp3"), [*cut, "-c:a", "libmp3lame", "-b:a", "192k"], b - a, job, "자르는 중")
    return _make(src.with_name(src.stem + "_자름.mp4"), [*cut, "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt",
                 "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"], b - a, job, "자르는 중")


def shrink(src: Path, mb: int, job: Job | None = None) -> Path:
    """mb 안에 들어오게 줄인다. 글씨를 읽을 수 있게 화면 크기와 초당 장면 수부터 알맞게 낮춘다."""
    i = info(src)
    if not i.seconds or not i.w:
        raise RecError("영상 길이를 읽지 못했습니다.")
    if src.stat().st_size <= mb * 1e6:
        raise RecError(f"이미 {mb}MB보다 작습니다.")
    voice = 64 if i.audio else 0
    kbps = mb * 8000 * 0.93 / i.seconds - voice
    if kbps < 60:
        raise RecError(f"{mb}MB에 담기에는 영상이 너무 깁니다. 앞뒤를 자르거나 더 큰 크기를 골라 주세요.")
    high = 1080 if kbps >= 1200 else 720 if kbps >= 350 else 540
    fps = min(i.fps or 30, 30 if kbps >= 1200 else 15)
    vf = f"scale=-2:'min({high},ih)',fps={fps:g}"
    args = ["-i", src, "-vf", vf, "-c:v", "libx264", "-preset", "medium", "-b:v", f"{kbps:.0f}k", "-maxrate", f"{kbps * 1.3:.0f}k",
            "-bufsize", f"{kbps * 4:.0f}k", "-pix_fmt", "yuv420p"]
    args += ["-c:a", "aac", "-b:a", f"{voice}k", "-ac", "1"] if voice else ["-an"]
    return _make(src.with_name(f"{src.stem}_{mb}MB.mp4"), [*args, "-movflags", "+faststart"], i.seconds, job, "크기 줄이는 중")


GIF_MAX = 60


def gif(src: Path, a: float, b: float, job: Job | None = None, width: int = 900, fps: int = 10) -> Path:
    if b - a > GIF_MAX:
        raise RecError(f"GIF는 {GIF_MAX}초까지 만들 수 있습니다. 아래 막대에서 [여기부터], [여기까지]로 짧게 골라 주세요.")
    vf = f"fps={fps},scale='min({width},iw)':-2:flags=lanczos,split[x][y];[x]palettegen=stats_mode=diff[p];[y][p]paletteuse=dither=bayer:bayer_scale=4"
    return _make(src.with_suffix(".gif"), ["-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", src, "-filter_complex", vf], b - a, job, "GIF 만드는 중")


def sound_only(src: Path, job: Job | None = None) -> Path:
    i = info(src)
    if not i.audio:
        raise RecError("이 영상에는 소리가 없습니다.")
    return _make(src.with_suffix(".mp3"), ["-i", src, "-vn", "-c:a", "libmp3lame", "-b:a", "160k"], i.seconds, job, "소리 뽑는 중")


def clock(sec: float) -> str:
    s = int(sec)
    return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60:02}:{s % 60:02}"


def human(n: float) -> str:
    for u in ("B", "KB", "MB"):
        if n < 1024:
            return f"{n:.0f}{u}" if u != "MB" else f"{n:.1f}MB"
        n /= 1024
    return f"{n:.2f}GB"
