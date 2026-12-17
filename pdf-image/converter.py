"""PDF ↔ 이미지 변환 핵심 기능 (GUI와 분리)."""
from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path
from typing import Callable, Iterable

import pypdfium2 as pdfium
from PIL import Image, ImageOps

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp", ".gif"}

# 용지 크기 (mm)
PAPER_SIZES_MM = {
    "원본 크기": None,
    "A4": (210, 297),
    "A3": (297, 420),
    "A2": (420, 594),
    "A1": (594, 841),
    "B4": (257, 364),
    "레터": (215.9, 279.4),
}

Progress = Callable[[int, int, str], None]

# PDFium은 여러 스레드에서 동시에 쓰면 안 되므로 모든 호출을 이 잠금으로 감싼다.
PDFIUM_LOCK = threading.RLock()


def unique_path(path: str | os.PathLike) -> Path:
    """같은 이름 파일이 있으면 '이름 (2).pdf' 식으로 바꿔 덮어쓰기를 막는다."""
    path = Path(path)
    if not path.exists():
        return path
    n = 2
    while True:
        cand = path.with_name(f"{path.stem} ({n}){path.suffix}")
        if not cand.exists():
            return cand
        n += 1


def parse_page_range(text: str, page_count: int) -> list[int]:
    """'1-3, 5, 8-' 형식을 0부터 시작하는 페이지 번호 목록으로 바꾼다. 빈 값이면 전체."""
    text = (text or "").strip().replace(" ", "")
    if not text or text in ("전체", "all"):
        return list(range(page_count))
    pages: list[int] = []
    for part in text.split(","):
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            start = int(a) if a else 1
            end = int(b) if b else page_count
        else:
            start = end = int(part)
        if start < 1 or end > page_count or start > end:
            raise ValueError(f"페이지 범위가 잘못되었습니다: {part} (전체 {page_count}쪽)")
        pages.extend(range(start - 1, end))
    seen = set()
    return [p for p in pages if not (p in seen or seen.add(p))]


def pdf_page_count(path: str | os.PathLike, password: str | None = None) -> int:
    with PDFIUM_LOCK:
        pdf = pdfium.PdfDocument(str(path), password=password)
        try:
            return len(pdf)
        finally:
            pdf.close()


def pdf_to_images(
    pdf_path: str | os.PathLike,
    out_dir: str | os.PathLike,
    fmt: str = "PNG",
    dpi: int = 200,
    page_range: str = "",
    jpg_quality: int = 92,
    password: str | None = None,
    progress: Progress | None = None,
) -> list[Path]:
    """PDF 각 페이지를 이미지 파일로 저장하고 저장된 경로 목록을 돌려준다."""
    pdf_path = Path(pdf_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fmt = fmt.upper()
    ext = {"PNG": ".png", "JPG": ".jpg", "JPEG": ".jpg", "TIFF": ".tif", "BMP": ".bmp"}[fmt]
    pdf = pdfium.PdfDocument(str(pdf_path), password=password)
    saved: list[Path] = []
    try:
        pages = parse_page_range(page_range, len(pdf))
        width = len(str(len(pdf)))
        scale = dpi / 72.0
        for i, idx in enumerate(pages, 1):
            if progress:
                progress(i - 1, len(pages), f"{pdf_path.name} {idx + 1}쪽 변환 중")
            page = pdf[idx]
            bitmap = page.render(scale=scale, fill_color=(255, 255, 255, 255))
            img = bitmap.to_pil()
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            target = out_dir / f"{pdf_path.stem}_{str(idx + 1).zfill(width)}{ext}"
            if fmt in ("JPG", "JPEG"):
                img.save(target, "JPEG", quality=jpg_quality, dpi=(dpi, dpi), optimize=True)
            elif fmt == "TIFF":
                img.save(target, "TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
            else:
                img.save(target, fmt, dpi=(dpi, dpi))
            saved.append(target)
            page.close()
        if progress:
            progress(len(pages), len(pages), f"{pdf_path.name} 완료")
    finally:
        pdf.close()
    return saved


def _load_frames(path: Path) -> list[Image.Image]:
    """이미지 파일을 열어 페이지(프레임) 목록으로 돌려준다. 여러 장짜리 TIFF도 지원."""
    frames = []
    with Image.open(path) as im:
        n = getattr(im, "n_frames", 1)
        if path.suffix.lower() == ".gif":
            n = 1
        for f in range(n):
            im.seek(f)
            frame = ImageOps.exif_transpose(im.copy())
            frame.info["dpi"] = im.info.get("dpi", (0, 0))
            frames.append(frame)
    return frames


def _to_rgb(img: Image.Image) -> Image.Image:
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        return bg
    if img.mode not in ("RGB", "L"):
        return img.convert("RGB")
    return img


def _place_on_paper(img: Image.Image, paper_mm: tuple[float, float], margin_mm: float,
                    orientation: str, dpi: int = 300) -> Image.Image:
    w_mm, h_mm = paper_mm
    landscape = orientation == "가로" or (orientation == "자동" and img.width > img.height)
    if landscape:
        w_mm, h_mm = h_mm, w_mm
    pw, ph = round(w_mm / 25.4 * dpi), round(h_mm / 25.4 * dpi)
    m = round(margin_mm / 25.4 * dpi)
    box_w, box_h = max(1, pw - 2 * m), max(1, ph - 2 * m)
    ratio = min(box_w / img.width, box_h / img.height)
    new_size = (max(1, round(img.width * ratio)), max(1, round(img.height * ratio)))
    resized = img.resize(new_size, Image.LANCZOS)
    page = Image.new("RGB" if resized.mode != "L" else "L", (pw, ph), "white")
    page.paste(resized, ((pw - new_size[0]) // 2, (ph - new_size[1]) // 2))
    page.info["dpi"] = (dpi, dpi)
    return page


def images_to_pdf(
    image_paths: Iterable[str | os.PathLike],
    out_pdf: str | os.PathLike,
    paper: str = "원본 크기",
    orientation: str = "자동",
    margin_mm: float = 0,
    default_dpi: int = 200,
    progress: Progress | None = None,
) -> Path:
    """여러 이미지를 하나의 PDF로 합친다."""
    paths = [Path(p) for p in image_paths]
    if not paths:
        raise ValueError("이미지를 하나 이상 선택하세요.")
    out_pdf = Path(out_pdf)
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    paper_mm = PAPER_SIZES_MM.get(paper)
    pages: list[Image.Image] = []
    for i, p in enumerate(paths):
        if progress:
            progress(i, len(paths), f"{p.name} 불러오는 중")
        for frame in _load_frames(p):
            dpi = frame.info.get("dpi") or (0, 0)
            dpi_x = int(round(dpi[0])) if dpi and dpi[0] and dpi[0] > 1 else default_dpi
            img = _to_rgb(frame)
            if paper_mm:
                img = _place_on_paper(img, paper_mm, margin_mm, orientation)
            else:
                img.info["dpi"] = (dpi_x, dpi_x)
            pages.append(img)
    if progress:
        progress(len(paths), len(paths), "PDF 저장 중")
    first, rest = pages[0], pages[1:]
    res = first.info.get("dpi", (default_dpi, default_dpi))[0]
    # Pillow는 한 문서에 하나의 해상도만 쓰므로 페이지별 dpi가 다르면 크기를 맞춘다.
    normalized = []
    for img in rest:
        d = img.info.get("dpi", (res, res))[0]
        if d != res:
            img = img.resize((max(1, round(img.width * res / d)), max(1, round(img.height * res / d))),
                             Image.LANCZOS)
        normalized.append(img)
    first.save(out_pdf, "PDF", resolution=float(res), save_all=True, append_images=normalized)
    return out_pdf


def is_image(path: str | os.PathLike) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXTS


def is_pdf(path: str | os.PathLike) -> bool:
    return Path(path).suffix.lower() == ".pdf"


# ---------------- PDF 합치기 / 분리 ----------------

def merge_pdfs(
    pdf_paths: Iterable[str | os.PathLike],
    out_pdf: str | os.PathLike,
    ranges: dict[str, str] | None = None,
    progress: Progress | None = None,
) -> Path:
    """여러 PDF를 목록 순서대로 하나로 합친다. ranges로 파일별 페이지 범위 지정 가능."""
    paths = [Path(p) for p in pdf_paths]
    if not paths:
        raise ValueError("PDF를 하나 이상 선택하세요.")
    out_pdf = Path(out_pdf)
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    dest = pdfium.PdfDocument.new()
    try:
        for i, p in enumerate(paths):
            if progress:
                progress(i, len(paths), f"{p.name} 합치는 중")
            src = pdfium.PdfDocument(str(p))
            try:
                rng = (ranges or {}).get(str(p), "")
                pages = parse_page_range(rng, len(src))
                dest.import_pages(src, pages, index=len(dest))
            finally:
                src.close()
        if progress:
            progress(len(paths), len(paths), "PDF 저장 중")
        dest.save(str(out_pdf))
    finally:
        dest.close()
    return out_pdf


def split_pdf(
    pdf_path: str | os.PathLike,
    out_dir: str | os.PathLike,
    mode: str = "each",
    page_range: str = "",
    every_n: int = 1,
    progress: Progress | None = None,
) -> list[Path]:
    """PDF 분리.
    mode="each"   : 범위 안의 페이지를 한 쪽씩 각각 PDF로
    mode="extract": 범위 안의 페이지를 모아 PDF 하나로
    mode="every"  : every_n 쪽마다 나눠 여러 PDF로
    """
    pdf_path = Path(pdf_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    src = pdfium.PdfDocument(str(pdf_path))
    saved: list[Path] = []
    try:
        total = len(src)
        pages = parse_page_range(page_range, total)
        width = len(str(total))
        if mode == "extract":
            groups = [pages]
        elif mode == "every":
            n = max(1, int(every_n))
            groups = [pages[i:i + n] for i in range(0, len(pages), n)]
        else:
            groups = [[p] for p in pages]
        for gi, group in enumerate(groups):
            if progress:
                progress(gi, len(groups), f"{pdf_path.name} 분리 중 ({gi + 1}/{len(groups)})")
            a, b = group[0] + 1, group[-1] + 1
            if mode == "extract":
                label = (page_range or "전체").replace(" ", "").replace(",", "_")
                name = f"{pdf_path.stem}_추출_{label}.pdf"
            elif len(group) == 1:
                name = f"{pdf_path.stem}_{str(a).zfill(width)}.pdf"
            else:
                name = f"{pdf_path.stem}_{str(a).zfill(width)}-{str(b).zfill(width)}.pdf"
            target = out_dir / name
            dest = pdfium.PdfDocument.new()
            try:
                dest.import_pages(src, group)
                dest.save(str(target))
            finally:
                dest.close()
            saved.append(target)
        if progress:
            progress(len(groups), len(groups), f"{pdf_path.name} 완료")
    finally:
        src.close()
    return saved


# ---------------- 화면(미리보기)에서 고른 페이지 번호로 작업 ----------------
# pages 는 0부터 시작하는 페이지 번호 목록

_EXT = {"PNG": ".png", "JPG": ".jpg", "JPEG": ".jpg", "TIFF": ".tif", "BMP": ".bmp"}


def _save_image(img: Image.Image, target: Path, fmt: str, dpi: int, quality: int) -> None:
    fmt = fmt.upper()
    if fmt in ("JPG", "JPEG"):
        _to_rgb(img).save(target, "JPEG", quality=quality, dpi=(dpi, dpi), optimize=True)
    elif fmt == "TIFF":
        img.save(target, "TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
    elif fmt == "BMP":
        _to_rgb(img).save(target, "BMP")
    else:
        img.save(target, "PNG", dpi=(dpi, dpi))


def open_pdf(path, password=None):
    with PDFIUM_LOCK:
        return pdfium.PdfDocument(str(path), password=password)


def export_pages_as_images(path, pages, out_dir, fmt="PNG", dpi=200, quality=92,
                           password=None, progress: Progress | None = None) -> list[Path]:
    """PDF 또는 이미지 파일의 지정 페이지를 이미지로 저장."""
    path, out_dir = Path(path), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ext = _EXT[fmt.upper()]
    saved = []
    if is_pdf(path):
        with PDFIUM_LOCK:
            pdf = pdfium.PdfDocument(str(path), password=password)
            try:
                width = len(str(len(pdf)))
                for i, idx in enumerate(pages):
                    if progress:
                        progress(i, len(pages), f"{path.name} {idx + 1}쪽 → 이미지")
                    page = pdf[idx]
                    img = page.render(scale=dpi / 72.0, fill_color=(255, 255, 255, 255)).to_pil()
                    page.close()
                    if img.mode not in ("RGB", "L"):
                        img = img.convert("RGB")
                    target = unique_path(out_dir / f"{path.stem}_{str(idx + 1).zfill(width)}{ext}")
                    _save_image(img, target, fmt, dpi, quality)
                    saved.append(target)
            finally:
                pdf.close()
    else:
        frames = _load_frames(path)
        for i, idx in enumerate(pages):
            if progress:
                progress(i, len(pages), f"{path.name} 변환 중")
            img = frames[idx]
            d = img.info.get("dpi") or (dpi, dpi)
            fdpi = int(round(d[0])) if d and d[0] and d[0] > 1 else dpi
            suffix = f"_{idx + 1}" if len(frames) > 1 else ""
            target = unique_path(out_dir / f"{path.stem}{suffix}{ext}")
            _save_image(img if fmt.upper() in ("PNG", "TIFF") else _to_rgb(img), target, fmt, fdpi, quality)
            saved.append(target)
    if progress:
        progress(len(pages), len(pages), "완료")
    return saved


def _frames_to_pdf(frames, out_pdf, paper="원본 크기", orientation="자동", margin_mm=0, default_dpi=200):
    paper_mm = PAPER_SIZES_MM.get(paper)
    pages = []
    for frame in frames:
        dpi = frame.info.get("dpi") or (0, 0)
        dpi_x = int(round(dpi[0])) if dpi and dpi[0] and dpi[0] > 1 else default_dpi
        img = _to_rgb(frame)
        if paper_mm:
            img = _place_on_paper(img, paper_mm, margin_mm, orientation)
        else:
            img.info["dpi"] = (dpi_x, dpi_x)
        pages.append(img)
    res = pages[0].info.get("dpi", (default_dpi, default_dpi))[0]
    rest = []
    for img in pages[1:]:
        d = img.info.get("dpi", (res, res))[0]
        if d != res:
            img = img.resize((max(1, round(img.width * res / d)), max(1, round(img.height * res / d))),
                             Image.LANCZOS)
        rest.append(img)
    pages[0].save(out_pdf, "PDF", resolution=float(res), save_all=True, append_images=rest)


def extract_pages_to_pdf(path, pages, out_pdf, password=None, paper="원본 크기",
                         orientation="자동", margin_mm=0) -> Path:
    """지정 페이지만 모아 PDF 하나로 저장."""
    path, out_pdf = Path(path), Path(out_pdf)
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    if is_pdf(path):
        with PDFIUM_LOCK:
            src = pdfium.PdfDocument(str(path), password=password)
            dest = pdfium.PdfDocument.new()
            try:
                dest.import_pages(src, list(pages))
                dest.save(str(out_pdf))
            finally:
                dest.close()
                src.close()
    else:
        frames = _load_frames(path)
        _frames_to_pdf([frames[i] for i in pages], out_pdf, paper, orientation, margin_mm)
    return out_pdf


def split_pages_to_pdfs(path, groups, out_dir, password=None, progress: Progress | None = None,
                        paper="원본 크기", orientation="자동", margin_mm=0) -> list[Path]:
    """groups(페이지 번호 묶음 목록)마다 PDF 하나씩 저장."""
    path, out_dir = Path(path), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    total = pdf_page_count(path, password) if is_pdf(path) else len(_load_frames(path))
    width = len(str(total))
    saved = []
    for gi, group in enumerate(groups):
        if progress:
            progress(gi, len(groups), f"{path.name} 나누는 중 ({gi + 1}/{len(groups)})")
        a, b = group[0] + 1, group[-1] + 1
        label = str(a).zfill(width) if len(group) == 1 else f"{str(a).zfill(width)}-{str(b).zfill(width)}"
        target = unique_path(out_dir / f"{path.stem}_{label}.pdf")
        extract_pages_to_pdf(path, group, target, password, paper, orientation, margin_mm)
        saved.append(target)
    if progress:
        progress(len(groups), len(groups), "완료")
    return saved


def merge_files(paths, out_pdf, passwords: dict | None = None, paper="원본 크기", orientation="자동",
                margin_mm=0, progress: Progress | None = None) -> Path:
    """PDF와 이미지를 섞어서 목록 순서대로 PDF 하나로 합친다."""
    paths = [Path(p) for p in paths]
    out_pdf = Path(out_pdf)
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, PDFIUM_LOCK:
        dest = pdfium.PdfDocument.new()
        try:
            for i, p in enumerate(paths):
                if progress:
                    progress(i, len(paths), f"{p.name} 합치는 중")
                if is_pdf(p):
                    src_path, pwd = p, (passwords or {}).get(str(p))
                else:
                    src_path, pwd = Path(tmp) / f"{i}.pdf", None
                    _frames_to_pdf(_load_frames(p), src_path, paper, orientation, margin_mm)
                src = pdfium.PdfDocument(str(src_path), password=pwd)
                try:
                    dest.import_pages(src, index=len(dest))
                finally:
                    src.close()
            if progress:
                progress(len(paths), len(paths), "PDF 저장 중")
            dest.save(str(out_pdf))
        finally:
            dest.close()
    return out_pdf


# ---------------- 영역 캡처 ----------------
def capture_region(src_pdf, page_index: int, rect, out_path, password=None, as_pdf=True,
                   fmt="PNG", dpi=300, quality=92) -> Path:
    """페이지의 일부(rect: 화면 기준 pt, 왼쪽 위 원점)를 PDF(벡터 그대로) 또는 이미지로 저장."""
    x0, y0, x1, y1 = rect
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if as_pdf:
        from pypdf import PdfReader, PdfWriter
        from pypdf.generic import RectangleObject
        rd = PdfReader(str(src_pdf))
        if rd.is_encrypted:
            rd.decrypt(password or "")
        w = PdfWriter()
        page = w.add_page(rd.pages[page_index])
        if (page.get("/Rotate") or 0) % 360:
            page.transfer_rotation_to_content()
        cb = page.cropbox
        L, T = float(cb.left), float(cb.top)
        box = RectangleObject((L + x0, T - y1, L + x1, T - y0))
        page.mediabox = box
        page.cropbox = box
        with open(out_path, "wb") as f:
            w.write(f)
        return out_path
    # 이미지: 먼저 그 부분만 남긴 임시 PDF를 만든 뒤 해상도에 맞춰 그린다 (회전된 쪽도 정확)
    with tempfile.TemporaryDirectory() as tmp:
        part = capture_region(src_pdf, page_index, rect, Path(tmp) / "part.pdf", password, as_pdf=True)
        with PDFIUM_LOCK:
            pdf = pdfium.PdfDocument(str(part))
            try:
                page = pdf[0]
                img = page.render(scale=dpi / 72, fill_color=(255, 255, 255, 255)).to_pil()
                page.close()
            finally:
                pdf.close()
    img = img.convert("RGB")
    fmt = fmt.upper()
    kw = {"dpi": (dpi, dpi)}
    if fmt in ("JPG", "JPEG"):
        img.save(out_path, "JPEG", quality=int(quality), **kw)
    elif fmt in ("TIF", "TIFF"):
        img.save(out_path, "TIFF", compression="tiff_lzw", **kw)
    else:
        img.save(out_path, {"PNG": "PNG", "BMP": "BMP"}.get(fmt, "PNG"), **kw)
    return out_path


# ---------------- PDF 글자·그림 알아보기 ----------------
def _disp_mapper(page):
    """PDF 좌표 → 화면 좌표(pt, 왼쪽 위 원점, 회전 반영) 변환 함수."""
    cl, cb, cr, ct = page.get_cropbox()
    W, H = cr - cl, ct - cb
    rot = page.get_rotation() % 360

    def m(px, py):
        u, v = px - cl, ct - py
        if rot == 90:
            return H - v, u
        if rot == 180:
            return W - u, H - v
        if rot == 270:
            return v, W - u
        return u, v

    def box(l, b, r, t):
        xs, ys = zip(m(l, b), m(r, t))
        return min(xs), min(ys), max(xs), max(ys)
    box.point = m
    return box


class Ch(str):
    """글자 하나 (+ PDF 글꼴 정보: size 크기 pt, font 글꼴 이름, ox·oy 기준선 시작점 화면 좌표)."""
    size = 0.0
    font = ""
    ox = oy = 0.0


class LineText(str):
    """알아본 글자 줄 (+ 가장 많이 쓴 글꼴·크기, 기준선 y, 시작 x)."""
    size = 0.0
    font = ""
    base = 0.0
    left = 0.0


def _font_info(tp, i):
    import ctypes
    r = pdfium.raw
    try:
        size = float(r.FPDFText_GetFontSize(tp.raw, i))
    except Exception:  # noqa: BLE001
        size = 0.0
    name = ""
    try:
        flags = ctypes.c_int()
        n = r.FPDFText_GetFontInfo(tp.raw, i, None, 0, ctypes.byref(flags))
        if n:
            buf = ctypes.create_string_buffer(n)
            r.FPDFText_GetFontInfo(tp.raw, i, buf, n, ctypes.byref(flags))
            raw = buf.value
            try:
                name = raw.decode("utf-8")
            except UnicodeDecodeError:
                name = raw.decode("cp949", "replace")  # 한글 글꼴 이름
    except Exception:  # noqa: BLE001
        pass
    try:  # 글자 크기는 글꼴 크기(Tf) × 글자 행렬 세로 배율 (CAD 도면 PDF는 Tf 1 + 행렬로 크기를 주는 일이 많음)
        m = r.FS_MATRIX()
        if r.FPDFText_GetMatrix(tp.raw, i, ctypes.byref(m)):
            vs = (m.c * m.c + m.d * m.d) ** 0.5
            if vs > 1e-6:
                size *= vs
    except Exception:  # noqa: BLE001
        pass
    ox = oy = None
    try:
        x, y = ctypes.c_double(), ctypes.c_double()
        if r.FPDFText_GetCharOrigin(tp.raw, i, ctypes.byref(x), ctypes.byref(y)):
            ox, oy = x.value, y.value
    except Exception:  # noqa: BLE001
        pass
    return size, name, ox, oy


def page_rotation(pdf, index: int) -> int:
    with PDFIUM_LOCK:
        page = pdf[index]
        try:
            return page.get_rotation() % 360
        finally:
            page.close()


def page_chars(pdf, index: int) -> list[tuple[str, float, float, float, float]]:
    """페이지의 글자 [(글자, x0, y0, x1, y1)] 화면 좌표. 글자가 없는(스캔) 페이지는 빈 목록."""
    out = []
    with PDFIUM_LOCK:
        page = pdf[index]
        try:
            box = _disp_mapper(page)
            tp = page.get_textpage()
            try:
                n = tp.count_chars()
                for i in range(n):
                    code = pdfium.raw.FPDFText_GetUnicode(tp.raw, i)
                    if not code:
                        continue
                    ch = chr(code)
                    l, b, r, t = tp.get_charbox(i)
                    if r <= l or t <= b:
                        if ch == " " and out:  # 띄어쓰기는 위치가 없어도 글자 사이에 남긴다
                            out.append((" ",) + out[-1][1:])
                        continue
                    c = Ch(ch)
                    if ch.strip():
                        size, name, ox, oy = _font_info(tp, i)
                        c.size, c.font = size, name
                        if ox is not None:
                            c.ox, c.oy = box.point(ox, oy)
                        else:
                            c.ox, c.oy = box(l, b, r, t)[0], box(l, b, r, t)[3]
                    out.append((c,) + box(l, b, r, t))
            finally:
                tp.close()
        finally:
            page.close()
    return out


def page_images(pdf, index: int) -> list[tuple[float, float, float, float]]:
    """페이지 안 그림(이미지)의 자리 [(x0, y0, x1, y1)] 화면 좌표."""
    out = []
    with PDFIUM_LOCK:
        page = pdf[index]
        try:
            box = _disp_mapper(page)
            for obj in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE], max_depth=3):
                try:
                    pos = obj.get_bounds() if hasattr(obj, "get_bounds") else obj.get_pos()
                    out.append(box(*pos))
                except Exception:  # noqa: BLE001
                    continue
        finally:
            page.close()
    return out


def chars_in_rect(chars, rect, vertical=False):
    """끌어 고른 상자 안(글자 가운데 기준)의 글자를 줄별로 [(줄 글자, x0, y0, x1, y1)].
    vertical: 페이지가 90·270도 돌아가 글줄이 세로인 경우."""
    if vertical:  # x·y를 바꿔 같은 방식으로 묶은 뒤 되돌린다
        sw = [(ch, b, a, d, c) for ch, a, b, c, d in chars]
        x0, y0, x1, y1 = rect
        res = chars_in_rect(sw, (y0, x0, y1, x1))
        return [(t, b, a, d, c) for t, a, b, c, d in res]
    x0, y0, x1, y1 = rect
    # 가로는 글자 가운데가 범위 안, 세로는 글자 상자가 범위에 조금이라도 걸치면 고른 것으로
    sel = [(ch, a, b, c, d) for ch, a, b, c, d in chars
           if x0 <= (a + c) / 2 <= x1 and b <= y1 and d >= y0]
    if not sel:
        return []
    # 1) 보통 크기 글자로 줄을 만든다 (세로로 겹치면 같은 줄, 내용 순서와 상관없이)
    # 2) 쉼표·소수점·㎡ 같은 작은 글자는 세로로 가장 많이 겹치는 줄에 넣는다
    hs = sorted(d - b for _ch, a, b, c, d in sel if d > b and _ch.strip())
    mh = hs[len(hs) // 2] if hs else 10.0
    big = [t for t in sel if (t[4] - t[2]) >= 0.6 * mh and t[0].strip()]
    small = [t for t in sel if t not in big]
    groups: list[list] = []  # [윗변, 아랫변, 글자들]

    def overlap(g, t):
        return min(g[1], t[4]) - max(g[0], t[2])
    for t in sorted(big, key=lambda t: t[2]):
        g = groups[-1] if groups else None
        if g and overlap(g, t) > 0.4 * min(t[4] - t[2], g[1] - g[0]):
            g[2].append(t)
            g[0], g[1] = min(g[0], t[2]), max(g[1], t[4])
        else:
            groups.append([t[2], t[4], [t]])
    for t in small:
        best = max(groups, key=lambda g: overlap(g, t) - abs((g[0] + g[1]) / 2 - (t[2] + t[4]) / 2) * 0.01,
                   default=None)
        if best is not None and overlap(best, t) > -0.5 * mh:
            best[2].append(t)
        elif t[0].strip():
            groups.append([t[2], t[4], [t]])
    groups = [(g[0], g[2]) for g in groups]
    res = []
    for _cy, items in groups:
        items.sort(key=lambda t: t[1])
        text = ""
        prev_r = None
        for ch, a, b, c, d in items:
            if prev_r is not None and ch != " " and not text.endswith(" ") and ch not in ".,:;)]}%" and a - prev_r > mh * 0.4:
                text += " "  # 글자 사이가 벌어져 있으면 띄어쓰기로
            text += ch
            prev_r = c
        text = " ".join(text.split())
        if not text:
            continue
        real = [t for t in items if t[0].strip()]
        core = [t for t in real if (t[4] - t[2]) >= 0.6 * mh] or real  # 줄 높이는 보통 글자로
        lt = LineText(text)
        metas = [t[0] for t in core if getattr(t[0], "size", 0)]
        if metas:
            from collections import Counter
            lt.size = Counter(round(m.size, 1) for m in metas).most_common(1)[0][0]
            lt.font = Counter(m.font for m in metas).most_common(1)[0][0]
            lt.base = sorted(m.oy for m in metas)[len(metas) // 2]
            lt.left = min(getattr(t[0], "ox", t[1]) or t[1] for t in real)
        res.append((lt, min(t[1] for t in real), min(t[2] for t in core),
                    max(t[3] for t in real), max(t[4] for t in core)))
    return res
