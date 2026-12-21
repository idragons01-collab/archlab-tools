"""사진대지 양식: 사무소 양식(PDF·이미지·한글·엑셀)을 그대로 두고, 그어 둔 칸에 사진과 설명을 얹어 PDF로 만든다.

양식은 %APPDATA%\\B급뷰\\사진대지 양식\\<이름>\\ 에 form.pdf(한 쪽)와 form.json(칸 자리)으로 둔다.
칸 자리는 종이 왼쪽 위에서 잰 mm.
"""
from __future__ import annotations

import io
import json
import math
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from PIL import Image

import markform as M
import photocore as P

PT = 72 / 25.4  # mm → pt
KINDS = {"photo": "사진", "caption": "설명", "no": "번호", "project": "공사명", "page": "쪽 번호"}
NUMBERED = ("photo", "caption", "no")          # 사진마다 하나씩 (같은 번호끼리 짝)
PDF_EXTS = {".pdf"}
HWP_EXTS = {".hwp", ".hwpx"}
XLS_EXTS = {".xls", ".xlsx", ".xlsm", ".xlsb"}
IMG_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif", ".webp"}
FORM_EXTS = PDF_EXTS | HWP_EXTS | XLS_EXTS | IMG_EXTS


@dataclass
class Box:
    kind: str
    x: float
    y: float
    w: float
    h: float
    n: int = 1  # 사진·설명·번호 칸의 번호 (쪽 안에서 몇 번째 사진인지)

    def label(self) -> str:
        return f"{KINDS[self.kind]} {self.n}" if self.kind in NUMBERED else KINDS[self.kind]


@dataclass
class Form:
    name: str
    w: float                # 종이 mm
    h: float
    boxes: list[Box] = field(default_factory=list)
    source: str = ""
    folder: Path | None = None
    mode: str = "box"       # box: 양식 위에 칸 긋기 → PDF, mark: 한글·엑셀 칸의 {사진1} 표시 글자 채우기
    tpl: str = ""           # mark: 폴더 안의 양식 파일 이름 (form.hwpx·form.xlsx)
    per: int = 0            # mark: 한 쪽 사진 수
    marks: list[str] = field(default_factory=list)

    @property
    def pdf(self) -> Path:
        return self.folder / "form.pdf"

    @property
    def template(self) -> Path:
        return self.folder / self.tpl

    @property
    def photos(self) -> list[Box]:
        return sorted((b for b in self.boxes if b.kind == "photo"), key=lambda b: b.n)

    @property
    def per_page(self) -> int:
        return self.per if self.mode == "mark" else len(self.photos)

    @property
    def out_ext(self) -> str:
        return Path(self.tpl).suffix.lower() if self.mode == "mark" else ".pdf"

    @property
    def out_fmt(self) -> str:
        """만드는 형식: PDF·한글·엑셀"""
        return M.NATIVE.get(self.out_ext, "PDF")

    def summary(self) -> str:
        if self.mode == "mark":
            return f"{self.out_fmt} 표시 글자 양식 · 한 쪽에 사진 {self.per_page}장 · {self.out_fmt} 파일({self.out_ext})"
        return f"{self.paper()} · 한 쪽에 사진 {self.per_page}장 · PDF"

    def paper(self) -> str:
        """A4 세로 같은 짧은 이름 (맞는 것이 없으면 mm)."""
        a, b = sorted((self.w, self.h))
        side = "가로" if self.w > self.h else "세로"
        for nm, (pa, pb) in {"A4": (210, 297), "A3": (297, 420), "B4": (257, 364), "B5": (182, 257), "A5": (148, 210)}.items():
            if abs(a - pa) < 3 and abs(b - pb) < 3:
                return f"{nm} {side}"
        return f"{self.w:.0f}×{self.h:.0f}mm"

    def save(self) -> None:
        d = {"name": self.name, "w": self.w, "h": self.h, "source": self.source, "boxes": [asdict(b) for b in self.boxes]}
        if self.mode == "mark":
            d.update(mode="mark", tpl=self.tpl, per=self.per, marks=self.marks)
        (self.folder / "form.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def forms_dir() -> Path:
    d = P.app_data_dir() / "사진대지 양식"
    d.mkdir(parents=True, exist_ok=True)
    return d


def load(folder: Path) -> Form | None:
    try:
        d = json.loads((folder / "form.json").read_text(encoding="utf-8"))
        boxes = [Box(**{k: b[k] for k in ("kind", "x", "y", "w", "h", "n") if k in b}) for b in d.get("boxes", [])]
        f = Form(d["name"], float(d["w"]), float(d["h"]), [b for b in boxes if b.kind in KINDS], d.get("source", ""), folder)
        if d.get("mode") == "mark":
            f.mode, f.tpl, f.per, f.marks = "mark", str(d["tpl"]), int(d["per"]), list(d.get("marks", []))
            return f if f.tpl and f.template.exists() and f.per > 0 else None
        return f if f.pdf.exists() else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def all_forms() -> list[Form]:
    got = [load(d) for d in sorted(forms_dir().iterdir(), key=lambda p: p.stat().st_mtime) if d.is_dir()]
    return [f for f in got if f]


def find(name: str) -> Form | None:
    return next((f for f in all_forms() if f.name == name), None)


def delete(form: Form) -> None:
    shutil.rmtree(form.folder, ignore_errors=True)


def unique_name(name: str) -> str:
    have = {f.name for f in all_forms()}
    base, k = name.strip() or "양식", 2
    while name in have or not name.strip():
        name = f"{base} ({k})"
        k += 1
    return name


def rename(form: Form, name: str) -> None:
    form.name = name
    form.save()


# ------------------------------------------------------------------ 양식 넣기
FormError = M.MarkError   # 사람에게 그대로 보여 줄 말


def convert(src: Path, work: Path) -> tuple[Path, Path | None]:
    """한글·엑셀 양식을 (PDF, 표시 글자를 찾을 hwpx·xlsx)로. hwpx·xlsx는 그 파일을 그대로 돌려준다.
    .hwp·.xls처럼 옛 형식은 같은 프로그램 실행 한 번에 PDF와 새 형식을 함께 만든다."""
    ext = src.suffix.lower()
    if ext in M.NATIVE:
        return to_pdf(src, work), src
    native = work / ("변환.hwpx" if ext in HWP_EXTS else "변환.xlsx")
    native.unlink(missing_ok=True)
    pdf = to_pdf(src, work, native)
    return pdf, native if native.exists() else None


def to_pdf(src: Path, work: Path, native: Path | None = None) -> Path:
    """양식 파일을 PDF로. 한글·엑셀은 이 PC의 그 프로그램으로 바꾼다."""
    ext = src.suffix.lower()
    if ext in PDF_EXTS:
        return src
    out = work / "변환.pdf"
    if ext in HWP_EXTS | XLS_EXTS:
        _office_pdf(src, out, "hwp" if ext in HWP_EXTS else "xls", native)
        return out
    if ext in IMG_EXTS:
        return src  # 그림은 import_form에서 용지를 정해 PDF로 만든다
    raise FormError(f"{src.suffix} 파일은 양식으로 쓸 수 없습니다.\nPDF, 그림(JPG·PNG), 한글(hwp·hwpx), 엑셀(xls·xlsx)을 넣어 주세요.")


_PS = r"""
$ErrorActionPreference = 'Stop'
$src = $env:BVIEW_FORM_SRC; $out = $env:BVIEW_FORM_OUT; $nat = $env:BVIEW_FORM_NATIVE
if ($env:BVIEW_FORM_KIND -eq 'hwp') {
  $h = New-Object -ComObject HWPFrame.HwpObject
  try { [void]$h.RegisterModule('FilePathCheckDLL', 'FilePathCheckerModule') } catch {}
  try {
    if (-not $h.Open($src, '', 'forceopen:true;suspendpassword:true')) { throw 'open failed' }
    [void]$h.SaveAs($out, 'PDF', '')
    if ($nat) { try { [void]$h.SaveAs($nat, 'HWPX', '') } catch {} }
  } finally { try { $h.Clear(1) } catch {}; $h.Quit() }
} else {
  $x = New-Object -ComObject Excel.Application
  $x.Visible = $false; $x.DisplayAlerts = $false
  try {
    $wb = $x.Workbooks.Open($src, 0, $true)
    $wb.ActiveSheet.ExportAsFixedFormat(0, $out)
    if ($nat) { try { $wb.SaveAs($nat, 51) } catch {} }
    $wb.Close($false)
  } finally { $x.Quit() }
}
"""


def _office_pdf(src: Path, out: Path, kind: str, native: Path | None = None) -> None:
    app = "한글" if kind == "hwp" else "엑셀"
    env = dict(os.environ, BVIEW_FORM_SRC=str(src.resolve()), BVIEW_FORM_OUT=str(out.resolve()), BVIEW_FORM_KIND=kind,
               BVIEW_FORM_NATIVE=str(native.resolve()) if native else "")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    since = time.time()
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _PS],
                           env=env, capture_output=True, timeout=180, creationflags=flags)
    except (OSError, subprocess.TimeoutExpired) as e:
        if isinstance(e, subprocess.TimeoutExpired):
            _end_automation(kind, since)
        raise FormError(f"{app}(으)로 PDF를 만들지 못했습니다.\n{app}에서 [PDF로 저장]한 뒤 그 PDF를 넣어 주세요.\n\n({e})") from e
    if not out.exists() or out.stat().st_size == 0:
        err = (r.stderr or b"").decode("utf-8", "replace") + (r.stdout or b"").decode("utf-8", "replace")
        why = f"이 PC에 {app} 프로그램이 없거나 파일을 열지 못했습니다." if "ComObject" in err or "80040154" in err else "파일을 열지 못했습니다."
        raise FormError(f"{why}\n{app}에서 [PDF로 저장]한 뒤 그 PDF를 넣어 주세요.")


_END_PS = r"""
$t = [DateTime]::FromFileTimeUtc([long]$env:BVIEW_FORM_SINCE).ToLocalTime().AddSeconds(-2)
Get-CimInstance Win32_Process -Filter "Name='$env:BVIEW_FORM_EXE'" |
  Where-Object { $_.CommandLine -match '[-/]Automation' -and $_.CreationDate -ge $t } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
"""


def _end_automation(kind: str, since: float) -> None:
    """시간 안에 끝나지 않으면, 이 일로 몰래 켠 한글·엑셀(자동화로 켠 것)만 끈다. 사용자가 직접 연 창은 건드리지 않는다."""
    exe = "Hwp.exe" if kind == "hwp" else "EXCEL.EXE"
    filetime = int((since + 11644473600) * 10_000_000)
    env = dict(os.environ, BVIEW_FORM_EXE=exe, BVIEW_FORM_SINCE=str(filetime))
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _END_PS],
                       env=env, capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        pass


def page_count(pdf: Path) -> int:
    from pypdf import PdfReader
    try:
        return len(PdfReader(str(pdf)).pages)
    except Exception as e:  # noqa: BLE001
        raise FormError(f"PDF를 열 수 없습니다.\n({e})") from e


def import_form(src: Path, name: str, page: int = 0, paper: str = "A4", converted: Path | None = None) -> Form:
    """양식 파일에서 한 쪽을 가져와 새 양식으로 둔다. 그림은 paper 크기(방향은 그림을 따름) 한 쪽이 된다."""
    from pypdf import PdfReader, PdfWriter, Transformation
    from pypdf.generic import RectangleObject

    src = Path(src)
    folder = Path(tempfile.mkdtemp(prefix="양식_", dir=forms_dir()))
    try:
        target = folder / "form.pdf"
        if src.suffix.lower() in IMG_EXTS:
            w, h = _image_pdf(src, target, paper)
        else:
            pdf = converted or to_pdf(src, folder)
            wr = PdfWriter()
            try:
                rd = PdfReader(str(pdf))
                pg = wr.add_page(rd.pages[page])   # 고치기 전에 새 파일에 붙여야 한다
            except Exception as e:  # noqa: BLE001
                raise FormError(f"PDF를 열 수 없습니다.\n({e})") from e
            if pg.get("/Rotate"):
                pg.transfer_rotation_to_content()
            box = pg.cropbox
            x0, y0, wpt, hpt = float(box.left), float(box.bottom), float(box.width), float(box.height)
            if x0 or y0:
                pg.add_transformation(Transformation().translate(-x0, -y0))
            full = RectangleObject((0, 0, wpt, hpt))
            pg.mediabox = full
            pg.cropbox = full
            for k in ("/TrimBox", "/BleedBox", "/ArtBox"):
                if k in pg:
                    del pg[k]
            with open(target, "wb") as f:
                wr.write(f)
            w, h = wpt / PT, hpt / PT
            if pdf != src:
                Path(pdf).unlink(missing_ok=True)
        form = Form(unique_name(name), round(w, 2), round(h, 2), [], src.name, folder)
        form.save()
        return form
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def import_mark(native: Path, name: str, source: str = "") -> Form:
    """표시 글자({사진1}…)가 있는 hwpx·xlsx 양식을 새 양식으로 둔다."""
    native = Path(native)
    marks = M.scan(native)
    if not marks.per:
        raise FormError("양식에 {사진1} 같은 표시 글자가 없습니다.")
    folder = Path(tempfile.mkdtemp(prefix="양식_", dir=forms_dir()))
    try:
        tpl = "form" + native.suffix.lower()
        shutil.copyfile(native, folder / tpl)
        form = Form(unique_name(name), 0, 0, [], source or native.name, folder, "mark", tpl, marks.per, marks.names())
        form.save()
        return form
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def _image_pdf(src: Path, out: Path, paper: str) -> tuple[float, float]:
    from reportlab.pdfgen import canvas
    try:
        im = P.open_image(src)
    except Exception as e:  # noqa: BLE001
        raise FormError(f"그림을 열 수 없습니다.\n({e})") from e
    if "A" in im.getbands():
        bg = Image.new("RGB", im.size, "white")
        bg.paste(im, mask=im.getchannel("A"))
        im = bg
    im = im.convert("RGB")
    a, b = {"A3": (297, 420)}.get(paper, (210, 297))
    w, h = (b, a) if im.width > im.height else (a, b)
    buf = io.BytesIO()
    if src.suffix.lower() in (".jpg", ".jpeg"):
        im.save(buf, "JPEG", quality=92)
    else:
        im.save(buf, "PNG", optimize=True)
    buf.seek(0)
    from reportlab.lib.utils import ImageReader
    c = canvas.Canvas(str(out), pagesize=(w * PT, h * PT))
    s = min(w / im.width, h / im.height)
    iw, ih = im.width * s, im.height * s
    c.drawImage(ImageReader(buf), (w - iw) / 2 * PT, (h - ih) / 2 * PT, iw * PT, ih * PT)
    c.showPage()
    c.save()
    return w, h


def render(form: Form, max_w: int, max_h: int) -> Image.Image:
    """양식 쪽을 화면에 보일 그림으로 (max_w × max_h 안에 맞춤)."""
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(str(form.pdf))
    try:
        pg = doc[0]
        wpt, hpt = pg.get_size()
        scale = min(max_w / wpt, max_h / hpt)
        return pg.render(scale=scale).to_pil().convert("RGB")
    finally:
        doc.close()


# ------------------------------------------------------------------ 사진대지 만들기
def _wrap(text: str, width: float, size: float, measure: Callable[[str, float], float]) -> list[str]:
    """칸 너비에 맞춰 줄을 나눈다. 띄어쓰기에서 먼저 나누고, 그래도 길면 글자 단위로."""
    lines: list[str] = []
    for para in text.splitlines() or [""]:
        cur = ""
        for word in para.split(" "):
            cand = f"{cur} {word}" if cur else word
            if measure(cand, size) <= width:
                cur = cand
                continue
            if cur:
                lines.append(cur)
            cur = ""
            for ch in word:
                if measure(cur + ch, size) <= width or not cur:
                    cur += ch
                else:
                    lines.append(cur)
                    cur = ch
        lines.append(cur)
    return lines


def fit_text(text: str, w_mm: float, h_mm: float, measure, top: float = 11.0, one_line: bool = False) -> tuple[float, list[str]]:
    """칸에 들어가는 가장 큰 글자 크기와 줄들. (5pt까지 줄여도 넘치면 넘치는 줄은 뺀다)"""
    width, height = max(1.0, (w_mm - 3) * PT), max(1.0, (h_mm - 1.5) * PT)
    size = max(5.0, min(top, height / 1.25))
    while True:
        lines = [text] if one_line else _wrap(text, width, size, measure)
        if len(lines) * size * 1.25 <= height and all(measure(t, size) <= width for t in lines):
            return size, lines
        if size <= 5:
            break
        size = max(5.0, size - 0.5)
    lines = lines[:max(1, int(height / (size * 1.25)))]   # 그래도 넘치면 넘치는 줄·글자는 뺀다
    lines = [t if measure(t, size) <= width else next(t[:k] for k in range(len(t), -1, -1) if measure(t[:k], size) <= width)
             for t in lines]
    return size, lines


def make(items: list[P.SheetItem], out: Path, form: Form, project: str = "", progress: P.Progress = None) -> int:
    """양식 쪽마다 사진 칸 수만큼 넣어 PDF로(표시 글자 양식은 한글·엑셀 파일로). 쪽 수를 돌려준다."""
    if form.mode == "mark":
        return M.fill(form.template, items, out, project, progress)
    from pypdf import PdfReader, PdfWriter
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    photos = form.photos
    if not photos:
        raise FormError(f"[{form.name}] 양식에 사진 칸이 없습니다. [칸 고치기]에서 사진 칸을 그어 주세요.")
    font = P._pdf_font()
    per = len(photos)
    pages = max(1, math.ceil(len(items) / per))
    W, H = form.w * PT, form.h * PT
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(W, H))
    measure = lambda t, s: c.stringWidth(t, font, s)

    def text(b: Box, s: str, align: str, one_line=False, top=11.0):
        if not s:
            return
        size, lines = fit_text(s, b.w, b.h, measure, top, one_line)
        c.setFont(font, size)
        lead = size * 1.25
        y0 = H - (b.y + b.h / 2) * PT + (len(lines) * lead) / 2 - size * 0.95
        for k, ln in enumerate(lines):
            y = y0 - k * lead
            if align == "left":
                c.drawString((b.x + 1.5) * PT, y, ln)
            else:
                c.drawCentredString((b.x + b.w / 2) * PT, y, ln)

    for pg in range(pages):
        slot = {b.n: pg * per + k for k, b in enumerate(photos)}   # 칸 번호 → 사진 순서
        for b in form.boxes:
            if b.kind == "project":
                text(b, project, "left", one_line=True)
            elif b.kind == "page":
                text(b, f"{pg + 1} / {pages}", "center", one_line=True, top=10)
            elif b.n in slot and slot[b.n] < len(items):
                i = slot[b.n]
                it = items[i]
                if b.kind == "no":
                    text(b, str(i + 1), "center", one_line=True, top=10)
                elif b.kind == "caption":
                    text(b, it.caption, "left")
                else:
                    _draw_photo(c, it.path, b, H, font, ImageReader)
                    if progress:
                        progress(i + 1, len(items))
        c.showPage()
    c.save()
    buf.seek(0)

    base = PdfReader(str(form.pdf)).pages[0]
    over = PdfReader(buf)
    wr = PdfWriter()
    for p in over.pages:
        np = wr.add_page(p)
        np.merge_page(base, over=False)   # 양식을 밑에 깐다 (양식 속 그림은 모든 쪽이 함께 쓴다)
    try:
        wr.compress_identical_objects()   # 같은 글꼴·그림은 한 번만 넣는다
    except Exception:  # noqa: BLE001
        pass
    out = Path(out)
    part = out.with_name(out.name + ".part")
    try:
        with open(part, "wb") as f:
            wr.write(f)
        os.replace(part, out)
    except Exception:
        part.unlink(missing_ok=True)
        raise
    return pages


def _draw_photo(c, path: Path, b: Box, H: float, font: str, ImageReader) -> None:
    pad = 1.0
    bw, bh = max(1.0, b.w - 2 * pad), max(1.0, b.h - 2 * pad)
    try:
        im = P.open_image(path)
        if "A" in im.getbands():
            bg = Image.new("RGB", im.size, "white")
            bg.paste(im, mask=im.getchannel("A"))
            im = bg
        im = im.convert("RGB")
        long_px = max(600, min(2400, round(max(bw, bh) / 25.4 * 220)))   # 칸 크기에 맞는 해상도 (약 220dpi)
        im.thumbnail((long_px, long_px), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=88)
        buf.seek(0)
        s = min(bw / im.width, bh / im.height)
        iw, ih = im.width * s, im.height * s
        c.drawImage(ImageReader(buf), (b.x + (b.w - iw) / 2) * PT, H - (b.y + (b.h + ih) / 2) * PT, iw * PT, ih * PT)
    except Exception:  # noqa: BLE001
        c.setFont(font, 9)
        c.drawCentredString((b.x + b.w / 2) * PT, H - (b.y + b.h / 2) * PT, "사진을 열 수 없습니다")
