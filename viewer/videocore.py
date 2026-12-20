"""B급뷰 사진 영상 만들기 (화면과 분리): 사진별 시간, 전환 효과, 천천히 확대, 글씨, MP4·AVI·GIF 저장."""
from __future__ import annotations

import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

import photocore as P

SIZES = {"가로 1080p": (1920, 1080), "가로 720p": (1280, 720), "정사각형": (1080, 1080), "세로 (휴대폰)": (1080, 1920)}
TRANSITIONS = ("없음", "서서히 바뀜", "검은 화면 거치기", "옆으로 밀기")
MOTIONS = ("없음", "천천히 확대", "천천히 축소", "번갈아")
FITS = ("꽉 채우기", "전체 보이기")
FORMATS = ("MP4", "AVI", "GIF")
GIF_MAX_W = 720
K = 1.15  # 움직임 여유 (확대·축소 폭)

FFMPEG_URL = "https://github.com/idragons01-collab/archlab-tools/releases/download/view-ffmpeg/ffmpeg-win64.zip"


@dataclass
class Clip:
    path: Path
    caption: str = ""
    seconds: float = 3.0
    date: str = ""


@dataclass
class VideoSpec:
    size: str = "가로 1080p"
    fps: int = 30
    transition: str = "서서히 바뀜"
    trans_sec: float = 0.8
    motion: str = "천천히 확대"
    fit: str = "꽉 채우기"
    fade: bool = True
    title: str = ""
    subtitle: str = ""
    title_sec: float = 3.0
    end_text: str = ""
    end_sec: float = 2.5
    show_caption: bool = True
    show_date: bool = False
    office: str = ""
    fmt: str = "MP4"
    music: str = ""


# ------------------------------------------------------------------ 글꼴
_FONT_PATH: str | None = None


def font_path() -> str | None:
    global _FONT_PATH
    if _FONT_PATH is None:
        fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        cands = [os.environ.get("BVIEW_PDF_FONT", ""), str(fonts / "malgunbd.ttf"), str(fonts / "malgun.ttf"),
                 str(fonts / "gulim.ttc")]
        _FONT_PATH = next((c for c in cands if c and Path(c).exists()), "")
    return _FONT_PATH or None


def get_font(px: int) -> ImageFont.ImageFont:
    fp = font_path()
    if fp:
        try:
            return ImageFont.truetype(fp, max(8, int(px)))
        except Exception:  # noqa: BLE001
            pass
    return ImageFont.load_default(max(8, int(px)))


# ------------------------------------------------------------------ 그리기
class Renderer:
    """시간 t(초)의 화면 한 장을 그린다. scale<1 이면 미리보기용 작은 화면."""

    def __init__(self, clips: list[Clip], spec: VideoSpec, scale: float = 1.0):
        self.clips = [c for c in clips]
        self.spec = spec
        w, h = SIZES.get(spec.size, (1920, 1080))
        if spec.fmt == "GIF" and w > GIF_MAX_W:
            h, w = round(h * GIF_MAX_W / w), GIF_MAX_W
        self.W, self.H = max(2, round(w * scale) // 2 * 2), max(2, round(h * scale) // 2 * 2)
        self._base: dict[int, Image.Image] = {}
        self._fonts: dict[int, ImageFont.ImageFont] = {}
        tr = spec.trans_sec if spec.transition != "없음" else 0.0
        self.tr = max(0.0, min(tr, min((c.seconds for c in self.clips), default=1) * 0.6))
        self.t_title = spec.title_sec if spec.title.strip() else 0.0
        self.t_end = spec.end_sec if spec.end_text.strip() else 0.0
        self.starts = []
        t = self.t_title
        for c in self.clips:
            self.starts.append(t)
            t += c.seconds
        self.t_clips_end = t
        self.total = t + self.t_end

    # 사진 바탕 (움직임 여유 K배)
    def _base_img(self, i: int) -> Image.Image:
        if i not in self._base:
            bw, bh = round(self.W * K), round(self.H * K)
            try:
                im = P.open_image(self.clips[i].path).convert("RGB")
            except Exception:  # noqa: BLE001
                im = Image.new("RGB", (bw, bh), (40, 40, 40))
            if self.spec.fit == "꽉 채우기":
                base = ImageOps.fit(im, (bw, bh), Image.Resampling.LANCZOS)
            else:  # 전체 보이기: 흐린 배경 위에 사진 전체
                bg = ImageOps.fit(im, (bw // 8 or 1, bh // 8 or 1), Image.Resampling.BILINEAR)
                bg = bg.filter(ImageFilter.GaussianBlur(3)).resize((bw, bh), Image.Resampling.BILINEAR)
                bg = Image.blend(bg, Image.new("RGB", bg.size, (0, 0, 0)), 0.35)
                fg = ImageOps.contain(im, (round(self.W * K * 0.94), round(self.H * K * 0.94)), Image.Resampling.LANCZOS)
                bg.paste(fg, ((bw - fg.width) // 2, (bh - fg.height) // 2))
                base = bg
            self._base[i] = base
            if len(self._base) > 4:  # 메모리 아끼기
                for k in list(self._base):
                    if abs(k - i) > 1:
                        del self._base[k]
        return self._base[i]

    def _font(self, px):
        px = int(px)
        if px not in self._fonts:
            self._fonts[px] = get_font(px)
        return self._fonts[px]

    def _clip_frame(self, i: int, lt: float) -> Image.Image:
        base = self._base_img(i)
        dur = self.clips[i].seconds + self.tr
        p = max(0.0, min(1.0, lt / dur)) if dur > 0 else 0.0
        mode = self.spec.motion
        if mode == "번갈아":
            mode = "천천히 확대" if i % 2 == 0 else "천천히 축소"
        if mode == "천천히 확대":
            z = 1 + (K - 1) * p
        elif mode == "천천히 축소":
            z = K - (K - 1) * p
        else:
            z = K
        cw, ch = base.width / z, base.height / z
        cx, cy = base.width / 2, base.height / 2
        if self.spec.motion == "번갈아":  # 살짝 옆으로 흐르기
            dx = (base.width - cw) / 2
            cx += dx * (p - 0.5) * (1 if i % 2 else -1)
        box = (cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2)
        if abs(z - K) < 1e-6:
            fr = base.crop(tuple(round(v) for v in box))
            if fr.size != (self.W, self.H):
                fr = fr.resize((self.W, self.H), Image.Resampling.BILINEAR)
        else:
            fr = base.resize((self.W, self.H), Image.Resampling.BILINEAR, box=box)
        self._overlay(fr, self.clips[i])
        return fr

    def _overlay(self, fr: Image.Image, clip: Clip):
        s = self.spec
        H, W = self.H, self.W
        unit = min(W, H)
        d = ImageDraw.Draw(fr, "RGBA")
        if s.show_caption and clip.caption.strip():
            f = self._font(unit * 0.05)
            text = clip.caption.strip()
            tw = d.textlength(text, font=f)
            while tw > W * 0.9 and len(text) > 1:
                text = text[:-1]
                tw = d.textlength(text + "…", font=f)
            if text != clip.caption.strip():
                text += "…"
            bh, bw = unit * 0.05 * 1.45, d.textlength(text, font=f) + unit * 0.04  # 바는 글씨보다 조금만 크게
            d.rectangle([(W - bw) / 2, H - bh - unit * 0.03, (W + bw) / 2, H - unit * 0.03], fill=(0, 0, 0, 120))
            d.text((W / 2, H - unit * 0.03 - bh / 2), text, font=f, fill="white", anchor="mm")
        small = self._font(unit * 0.032)
        if s.show_date and clip.date:
            d.text((W - unit * 0.03, unit * 0.03), clip.date, font=small, fill="white", anchor="ra",
                   stroke_width=max(1, round(unit * 0.002)), stroke_fill=(0, 0, 0))
        if s.office.strip():
            d.text((unit * 0.03, unit * 0.03), s.office.strip(), font=small, fill=(255, 255, 255, 230), anchor="la",
                   stroke_width=max(1, round(unit * 0.002)), stroke_fill=(0, 0, 0))

    def _card(self, title: str, sub: str, src: int) -> Image.Image:
        """제목·끝 화면: 사진을 흐리게 깔고 가운데 글씨."""
        if self.clips:
            bg = self._base_img(src).resize((self.W // 10 or 1, self.H // 10 or 1), Image.Resampling.BILINEAR)
            bg = bg.filter(ImageFilter.GaussianBlur(2)).resize((self.W, self.H), Image.Resampling.BILINEAR)
            bg = Image.blend(bg, Image.new("RGB", bg.size, (12, 18, 30)), 0.55)
        else:
            bg = Image.new("RGB", (self.W, self.H), (20, 28, 44))
        d = ImageDraw.Draw(bg)
        unit = min(self.W, self.H)
        lines = [x for x in title.strip().split("\n") if x.strip()]
        fs = unit * 0.085
        f = self._font(fs)
        while lines and max(d.textlength(x, font=f) for x in lines) > self.W * 0.9 and fs > 12:
            fs *= 0.9
            f = self._font(fs)
        y = self.H / 2 - (len(lines) - 1) * fs * 0.65 - (fs * 0.5 if sub.strip() else 0)
        for x in lines:
            d.text((self.W / 2, y), x, font=f, fill="white", anchor="mm")
            y += fs * 1.3
        if sub.strip():
            d.text((self.W / 2, y + fs * 0.1), sub.strip(), font=self._font(unit * 0.04), fill=(220, 226, 235), anchor="mm")
        return bg

    def frame_at(self, t: float) -> Image.Image:
        s = self.spec
        n = len(self.clips)
        if t < self.t_title:
            fr = self._card(s.title, s.subtitle, 0)
            if n and self.tr and t > self.t_title - self.tr:  # 제목 → 첫 사진
                fr = self._mix(fr, self._clip_frame(0, 0), (t - (self.t_title - self.tr)) / self.tr)
        elif t >= self.t_clips_end or not n:
            fr = self._card(s.end_text, "", max(0, n - 1))
        else:
            i = n - 1
            for k in range(n):
                if t < self.starts[k] + self.clips[k].seconds:
                    i = k
                    break
            lt = t - self.starts[i]
            fr = self._clip_frame(i, lt + (self.tr if i > 0 or self.t_title else 0))
            end_i = self.starts[i] + self.clips[i].seconds
            if self.tr and t > end_i - self.tr:
                a = (t - (end_i - self.tr)) / self.tr
                if i + 1 < n:
                    fr = self._mix(fr, self._clip_frame(i + 1, t - (end_i - self.tr)), a)
                elif self.t_end:
                    fr = self._mix(fr, self._card(s.end_text, "", i), a)
        if s.fade:
            fd = min(0.7, self.total / 6)
            k = 1.0
            if t < fd:
                k = t / fd
            elif t > self.total - fd:
                k = max(0.0, (self.total - t) / fd)
            if k < 1:
                fr = Image.blend(Image.new("RGB", fr.size, (0, 0, 0)), fr, k)
        return fr

    def _mix(self, a: Image.Image, b: Image.Image, x: float) -> Image.Image:
        x = max(0.0, min(1.0, x))
        mode = self.spec.transition
        if mode == "검은 화면 거치기":
            black = Image.new("RGB", a.size, (0, 0, 0))
            return Image.blend(a, black, x * 2) if x < 0.5 else Image.blend(black, b, (x - 0.5) * 2)
        if mode == "옆으로 밀기":
            e = 1 - (1 - x) ** 3  # 부드럽게 멈춤
            off = round(self.W * e)
            out = Image.new("RGB", a.size)
            out.paste(a, (-off, 0))
            out.paste(b, (self.W - off, 0))
            return out
        return Image.blend(a, b, x)


# ------------------------------------------------------------------ 영상 도구 (ffmpeg)
def ffmpeg_dir() -> Path:
    return P.app_data_dir() / "영상도구"


def find_ffmpeg() -> str | None:
    env = os.environ.get("BVIEW_FFMPEG")
    if env and Path(env).exists():
        return env
    for c in (ffmpeg_dir() / "ffmpeg.exe", Path(sys.executable).parent / "ffmpeg.exe"):
        if c.exists():
            return str(c)
    try:  # 개발용: imageio-ffmpeg가 있으면 (설치 파일에는 넣지 않음)
        import importlib
        return importlib.import_module("imageio_ffmpeg").get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        pass
    return shutil.which("ffmpeg")


def download_ffmpeg(progress: Callable[[int, int], None] | None = None) -> str:
    """MP4·AVI용 영상 도구를 한 번 받아 %APPDATA%\\B급뷰\\영상도구 에 둔다."""
    d = ffmpeg_dir()
    d.mkdir(parents=True, exist_ok=True)
    part = d / "ffmpeg.zip.part"
    req = urllib.request.Request(FFMPEG_URL, headers={"User-Agent": "BView"})
    with urllib.request.urlopen(req, timeout=30, context=ssl.create_default_context()) as resp, open(part, "wb") as f:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = resp.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    if total and part.stat().st_size != total:
        part.unlink(missing_ok=True)
        raise IOError("영상 도구를 끝까지 받지 못했습니다. 다시 시도해 주세요.")
    with zipfile.ZipFile(part) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".exe"))
        with z.open(name) as src, open(d / "ffmpeg.exe.part", "wb") as dst:
            shutil.copyfileobj(src, dst)
    part.unlink(missing_ok=True)
    with open(d / "ffmpeg.exe.part", "rb") as f:
        if f.read(2) != b"MZ":
            raise IOError("받은 영상 도구가 올바르지 않습니다.")
    os.replace(d / "ffmpeg.exe.part", d / "ffmpeg.exe")
    return str(d / "ffmpeg.exe")


# ------------------------------------------------------------------ 저장
def _no_window():
    return {"creationflags": 0x08000000} if os.name == "nt" else {}


def make_video(clips: list[Clip], spec: VideoSpec, out: Path, progress: Callable[[int, int], None] | None = None,
               cancel: Callable[[], bool] | None = None, ffmpeg: str | None = None) -> float:
    """영상 파일을 만든다. 영상 길이(초)를 돌려준다."""
    out = Path(out)
    fps = 10 if spec.fmt == "GIF" else spec.fps
    r = Renderer(clips, spec)
    n = max(1, round(r.total * fps))
    if spec.fmt == "GIF":
        frames = []
        for k in range(n):
            if cancel and cancel():
                raise InterruptedError
            frames.append(r.frame_at(k / fps).quantize(colors=200, method=Image.Quantize.MEDIANCUT,
                                                       dither=Image.Dither.NONE))
            if progress:
                progress(k + 1, n)
        frames[0].save(out, save_all=True, append_images=frames[1:], duration=round(1000 / fps), loop=0,
                       optimize=False, disposal=1)
        return r.total
    ff = ffmpeg or find_ffmpeg()
    if not ff:
        raise FileNotFoundError("영상 도구(ffmpeg)가 없습니다.")
    cmd = [ff, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{r.W}x{r.H}",
           "-r", str(fps), "-i", "-"]
    music = spec.music if spec.music and Path(spec.music).exists() else ""
    if music:
        cmd += ["-stream_loop", "-1", "-i", music]
    if spec.fmt == "AVI":
        cmd += ["-c:v", "mpeg4", "-q:v", "3", "-pix_fmt", "yuv420p"]
        acodec = ["-c:a", "pcm_s16le"]
    else:
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
        acodec = ["-c:a", "aac", "-b:a", "160k"]
    if music:
        st = max(0.0, r.total - 2.0)
        cmd += ["-map", "0:v", "-map", "1:a"] + acodec + ["-af", f"afade=t=out:st={st:.2f}:d=2", "-t", f"{r.total:.3f}"]
    cmd += [str(out)]
    err = tempfile.TemporaryFile()
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err, **_no_window())
    try:
        for k in range(n):
            if cancel and cancel():
                raise InterruptedError
            proc.stdin.write(r.frame_at(k / fps).tobytes())
            if progress:
                progress(k + 1, n)
        proc.stdin.close()
        code = proc.wait()
    except BrokenPipeError:
        code = proc.wait()
    except BaseException:
        proc.kill()
        proc.wait()
        out.unlink(missing_ok=True)
        raise
    if code != 0:
        err.seek(0)
        msg = err.read().decode("utf-8", "replace")[-600:]
        raise RuntimeError(f"영상 저장 중 오류 ({code})\n{msg}")
    return r.total
