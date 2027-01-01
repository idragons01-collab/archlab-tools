"""빌드한 실행 파일이 제대로 도는지 스스로 점검한다: 창을 띄워 실제로 녹화하고, 그리고, 저장하고, 자른다."""
from __future__ import annotations

import os
import sys
import tempfile
import time
import traceback
from pathlib import Path


def run(out_file: str) -> None:
    lines = []
    try:
        tmp = Path(tempfile.mkdtemp(prefix="bcam_self_"))
        for k in ("APPDATA", "LOCALAPPDATA"):  # 사람의 설정과 녹화에 섞이지 않게
            os.environ[k] = str(tmp / "설정")
        os.environ.setdefault("BCAM_FAKE_SOUND", "1")
        for part in (env, ui):
            try:
                lines.append(part(tmp))
            except Exception:  # noqa: BLE001
                lines.append("ERROR\n" + traceback.format_exc())
    finally:
        Path(out_file).write_text("\n".join(lines), encoding="utf-8")


def env(tmp) -> str:
    import tkinter as tk
    import reccore as R
    import sound
    import winapi
    root = tk.Tk()
    root.withdraw()
    ms = winapi.monitors()
    dpi = ""
    if sys.platform == "win32":
        import ctypes
        dpi = ctypes.windll.user32.GetAwarenessFromDpiAwarenessContext(ctypes.c_void_p(ctypes.windll.user32.GetThreadDpiAwarenessContext()))
    text = f"env=ok monitors={[(m.rect, m.output) for m in ms]} dpi={dpi} encoder={R.find_encoder()} cams={R.cameras()} mics={sound.Sound().mics()} wasapi={sound.pa is not None} ears={winapi.sound_ids()}"
    root.destroy()
    return text


def ui(tmp: Path) -> str:
    import app as A
    import draw
    import reccore as R
    import winapi
    ok, said = {}, []
    A.messagebox.showinfo = A.messagebox.showwarning = lambda *a, **k: said.append(a[1])
    import ui_common
    ui_common.messagebox.showerror = lambda *a, **k: said.append(a[1])
    w = A.App(offer=False)
    w.folder = tmp / "녹화 파일"
    w.cfg["encoder"], w.cfg["enc_ver"] = "libx264", A.APP_VERSION

    def pump(until, sec=25.0):
        t = time.monotonic()
        while time.monotonic() - t < sec:
            w.update()
            if until():
                return True
            time.sleep(0.01)
        return False

    def rest(sec):
        pump(lambda: False, sec)
    shots = os.environ.get("BCAM_SHOTS")

    def snap(name):
        if shots:
            rest(0.4)
            draw.grab(winapi.whole(winapi.monitors())).convert("RGB").save(Path(shots) / f"{name}.png")
    rest(0.5)
    snap("0_start")
    w.set_use("현장 협의")
    ok["use"] = w.v["fps"].get() == 30 and w.v["use"].get() == "현장 협의"
    w.v["fps"].set(15)
    ok["unuse"] = w.v["use"].get() == ""
    w.set_use("직원 교육")
    w.v["count"].set(1)
    w.v["site"].set("익산 근생/1층")
    w.toggle_rec()
    ok["start"] = pump(lambda: w.phase == "rec" and w.bar is not None)
    if not ok["start"]:
        return f"ui=FAIL start phase={w.phase} said={said}"
    slow = w.rec.slow
    rest(1.5)
    w.toggle_draw()
    rest(0.3)
    p = w.pen

    class E:
        state = 0

        def __init__(self, x, y):
            self.x, self.y = x, y

    def drag(tool, a, b):
        w.bar.tool(tool)
        p._press(E(*a))
        for i in range(1, 9):
            p._move(E(a[0] + (b[0] - a[0]) * i // 8, a[1] + (b[1] - a[1]) * i // 8))
        p._release(E(*b))
    W, H = p.rect[2:]
    drag("box", (W // 8, H // 8), (W // 3, H // 3))
    drag("arrow", (W // 2, H // 2), (W // 3, H // 3))
    w.bar.color("#ffd400")
    drag("marker", (W // 8, H // 2), (W // 3, H // 2))
    w.bar.color("#e3261b")
    drag("number", (W // 8, H // 8), (W // 8, H // 8))
    w.bar.tool("text")
    p._press(E(W // 2, H // 4))
    p.entry.insert(0, "창호 위치 확인")
    p._text_end(True)
    drag("pen", (W // 2, H // 3), (W * 2 // 3, H // 3))
    w.bar.paint()
    ok["draw"] = len(p.done) == 6
    rest(0.8)
    mark_at = w.rec.seconds()
    snap("1_draw")
    w.bar.zoom()
    rest(0.5)
    ok["zoom"] = p.zoom == 2.0
    snap("2_zoom")
    w.bar.clear()
    w.toggle_draw()
    w.shot()
    w.toggle_pause()
    ok["pause"] = pump(lambda: w.rec.state == "pause")
    rest(0.5)
    snap("3_pause")
    w.toggle_pause()
    ok["resume"] = pump(lambda: w.rec.state == "rec" and not w.busy)
    rest(1.5)
    want = w.rec.seconds()
    w.stop_rec()
    ok["save"] = pump(lambda: not w.phase and w.cur is not None and w.inf.seconds > 0)
    if not ok["save"]:
        return f"ui=FAIL save {ok} said={said}"
    f = w.cur
    ok["name"] = f.name.startswith("익산 근생 1층_") and f.suffix == ".mp4"
    ok["length"] = abs(w.inf.seconds - want) < 0.7 and w.inf.audio
    ok["clean"] = not list(A.sessions_dir().iterdir())
    im = R.frame(f, mark_at - 0.2, 4000)
    edge = im.crop((W // 8 + 30, H // 8 - 3, W // 3 - 30, H // 8 + 4)).getdata()
    red = sum(1 for r, g, b in edge if r > 170 and g < 110 and b < 110) / len(edge)
    ok["drawn"] = red > 0.25  # 그린 네모의 윗변이 영상에 있는지
    bar = None
    if sys.platform == "win32":  # 단추 줄은 영상에 안 찍혀야 한다
        bar = w_hidden[0] if (w_hidden := [winapi.hide_from_video(w)]) else None
        import ctypes
        ctypes.windll.user32.SetWindowDisplayAffinity(winapi.hwnd(w), 0)
    rest(0.8)
    snap("4_done")
    w.seek(1)
    w.mark(a=w.pos)
    w.seek(3)
    w.mark(b=w.pos)
    w.do_trim()
    ok["trim"] = pump(lambda: not w._job and w.cur != f and w.inf.seconds > 0) and abs(w.inf.seconds - 2) < 0.15
    w.do_gif()
    ok["gif"] = pump(lambda: not w._job and w.cur.suffix == ".gif")
    w._load(f)
    pump(lambda: w.inf.seconds > 0)
    w.do_sound()
    ok["sound"] = pump(lambda: not w._job and w.cur.suffix == ".mp3")
    w.rename()
    w._choice.v.set("회의 녹음")
    w._choice.ok()
    ok["rename"] = pump(lambda: w.cur and w.cur.name == "회의 녹음.mp3", 3)
    # 소리만
    w.v["mode"].set("audio")
    w.v["count"].set(0)
    w.toggle_rec()
    pump(lambda: w.phase == "rec" and not w.busy)
    rest(1.2)
    was, ears = w.rec.tracks[0].close_device, winapi.sound_ids
    winapi.sound_ids = lambda: ("새 이어폰", "새 마이크")  # 찍는 중에 이어폰을 꽂은 것처럼
    ok["ears"] = pump(lambda: w.rec.tracks[0].close_device is not was and not w.busy, 6) and all(t.alive() for t in w.rec.tracks)
    winapi.sound_ids = ears
    rest(0.5)
    w.stop_rec()
    ok["audio"] = pump(lambda: not w.phase and w.cur is not None and w.cur.suffix == ".mp3" and w.cur.name != "회의 녹음.mp3")
    # 영역: 지난번 자리로 (Enter)
    w.v["mode"].set("region")
    w.v["sys"].set(False)
    w.v["mic"].set(False)
    w.cfg["region"] = [100, 100, 501, 401]
    w.after(600, lambda: w._region.event_generate("<Return>"))
    w.toggle_rec()
    ok["region"] = pump(lambda: w.phase == "rec" and w.edge is not None)
    rest(1)
    w.stop_rec()
    ok["region"] &= pump(lambda: not w.phase and w.inf.w == 500 and w.inf.h == 400) and not w.inf.audio
    # 창: 옮기고 키우면 따라가고, 작게 줄이면 멈추고, 닫으면 끝난다
    import tkinter as tk
    t = tk.Toplevel(w, bg="#1060d0")
    t.title("찍을 창")
    t.geometry("420x300+60+60")
    rest(0.5)
    h, real = winapi.hwnd(t), winapi.window_now
    if sys.platform != "win32":
        def near():
            if not t.winfo_exists():
                return None
            return "min" if t.state() == "iconic" else (t.winfo_rootx(), t.winfo_rooty(), t.winfo_width(), t.winfo_height())
        winapi.window_now = lambda _h: near()
        winapi.window_rect = lambda _h: near()
    w.v["mode"].set("window")
    w._ask_window = lambda: h
    w.toggle_rec()
    pump(lambda: w.phase == "rec" and not w.busy)
    w.iconify()
    t.deiconify()
    t.lift()
    size = w.rec.shape
    going = lambda n: w.rec and w.rec.state == "rec" and not w.busy and len(w.rec.meta["segs"]) == n  # noqa: E731
    rest(1)
    t.geometry("520x340+200+150")
    ok["follow"] = pump(lambda: going(2)) and w.rec.opt.rect[0] > 150 and w.rec.opt.rect[2] > 500
    rest(1)
    t.iconify()
    ok["min"] = pump(lambda: w.rec.state == "pause" and not w.busy)
    rest(1)
    ok["min"] &= w.rec.state == "pause"
    t.deiconify()
    ok["min"] &= pump(lambda: going(3))
    rest(1)
    snap("5_window")
    t.destroy()
    ok["closed"] = pump(lambda: not w.phase and w.cur is not None and w.inf.w == size[0]) and w.inf.h == size[1]
    im = R.frame(w.cur, 0.4, 400)
    ok["blue"] = im.getpixel((im.width // 2, im.height * 2 // 3))[2] > 150
    winapi.window_now = real
    # 갑자기 꺼진 녹화 되살리기
    w.v["mode"].set("screen")
    w.toggle_rec()
    if not pump(lambda: w.phase == "rec"):
        return f"ui=FAIL rescue start {ok} phase={w.phase} busy={w.busy} job={w._job} said={said}"
    rest(2.5)
    w.rec._kill()
    w.rec.lock.close()
    w.rec.lock = None
    w.rec = None
    w._idle()
    n = len(w.files)

    def press():
        c = getattr(w, "_choice", None)
        if c is not None and c.winfo_exists() and "save" in getattr(c, "buttons", {}):
            c.buttons["save"].invoke()
        else:
            w.after(50, press)
    w._choice = None
    w.after(100, press)
    w._leftovers()
    ok["rescue"] = pump(lambda: not w.phase and len(w.files) == n + 1)
    fails = w.hot.failed
    w._close()
    bad = [k for k, v in ok.items() if not v]
    return f"ui={'ok' if not bad and not said else 'FAIL'} {len(ok)} bad={bad} said={said} slow={slow} hide={bar} red={red:.2f} keys={fails}"


if __name__ == "__main__":
    import winapi
    winapi.dpi_aware()
    run(sys.argv[1])
    print(Path(sys.argv[1]).read_text(encoding="utf-8"))
