"""윈도우 인쇄 (PDFium으로 페이지를 그려 프린터로 보낸다)."""
from __future__ import annotations

import os
import sys
from typing import Callable

import pypdfium2 as pdfium

import converter as cv


def available() -> bool:
    if not sys.platform.startswith("win"):
        return False
    try:
        import win32print  # noqa: F401
        import win32ui  # noqa: F401
        return True
    except Exception:
        return False


def printers() -> tuple[list[str], str | None]:
    import win32print
    flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
    names = [p[2] for p in win32print.EnumPrinters(flags)]
    try:
        default = win32print.GetDefaultPrinter()
    except Exception:
        default = names[0] if names else None
    return names, default


def printer_properties(name: str, hwnd: int = 0) -> None:
    """프린터 자체 설정 창(용지, 양면, 컬러 등)을 연다."""
    import win32print
    h = win32print.OpenPrinter(name)
    try:
        win32print.DocumentProperties(hwnd, h, name, None, None, 0x4 | 0x2)  # DM_IN_PROMPT | DM_OUT_BUFFER
    finally:
        win32print.ClosePrinter(h)


def print_pdf(pdf_path, pages: list[int], printer: str, copies: int = 1, fit: str = "맞춤",
              gray: bool = False, password: str | None = None, doc_name: str = "PDF",
              progress: Callable[[int, int, str], None] | None = None) -> int:
    """pages(0부터) 를 printer 로 인쇄. 인쇄한 장 수를 돌려준다.
    fit: '맞춤' = 용지 인쇄 영역에 맞춰 확대·축소, '실제 크기' = 100%로 가운데 정렬
    """
    import win32con
    import win32ui
    from PIL import ImageWin

    hdc = win32ui.CreateDC()
    hdc.CreatePrinterDC(printer)
    try:
        pw, ph = hdc.GetDeviceCaps(win32con.HORZRES), hdc.GetDeviceCaps(win32con.VERTRES)
        dpi_x, dpi_y = hdc.GetDeviceCaps(win32con.LOGPIXELSX), hdc.GetDeviceCaps(win32con.LOGPIXELSY)
        render_dpi = min(300, dpi_x)
        hdc.StartDoc(doc_name)
        printed = 0
        with cv.PDFIUM_LOCK:
            pdf = pdfium.PdfDocument(str(pdf_path), password=password)
        try:
            total = len(pages) * copies
            for c in range(copies):
                for i, idx in enumerate(pages):
                    if progress:
                        progress(printed, total, f"인쇄 중 {printed + 1}/{total}쪽")
                    with cv.PDFIUM_LOCK:
                        page = pdf[idx]
                        w_pt, h_pt = page.get_size()
                        rotate = (w_pt > h_pt) != (pw > ph)  # 용지 방향에 맞춰 90° 돌림
                        img = page.render(scale=render_dpi / 72, rotation=90 if rotate else 0,
                                          fill_color=(255, 255, 255, 255), grayscale=gray).to_pil()
                        page.close()
                    if img.mode != "RGB":
                        img = img.convert("RGB")
                    if rotate:
                        w_pt, h_pt = h_pt, w_pt
                    if fit == "실제 크기":
                        tw, th = round(w_pt / 72 * dpi_x), round(h_pt / 72 * dpi_y)
                        x, y = (pw - tw) // 2, (ph - th) // 2
                    else:
                        ratio = min(pw / img.width, ph / img.height)
                        tw, th = int(img.width * ratio), int(img.height * ratio)
                        x, y = (pw - tw) // 2, (ph - th) // 2
                    hdc.StartPage()
                    ImageWin.Dib(img).draw(hdc.GetHandleOutput(), (x, y, x + tw, y + th))
                    hdc.EndPage()
                    printed += 1
        finally:
            with cv.PDFIUM_LOCK:
                pdf.close()
        hdc.EndDoc()
        if progress:
            progress(printed, printed, "인쇄를 보냈습니다")
        return printed
    except Exception:
        try:
            hdc.AbortDoc()
        except Exception:
            pass
        raise
    finally:
        hdc.DeleteDC()


def print_with_default_app(pdf_path) -> None:
    """윈도우에 설정된 기본 PDF 프로그램으로 인쇄 (대체 방법)."""
    os.startfile(str(pdf_path), "print")  # type: ignore[attr-defined]
