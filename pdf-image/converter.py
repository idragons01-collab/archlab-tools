"""PDF ↔ 이미지 변환 핵심 기능 (GUI와 분리)."""
from __future__ import annotations

import os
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


def pdf_page_count(path: str | os.PathLike) -> int:
    pdf = pdfium.PdfDocument(str(path))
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
