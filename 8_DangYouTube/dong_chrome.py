r"""Đóng Chrome riêng của app (cổng 9333) sau khi đăng xong cả đợt.

    ..\.venv\Scripts\python.exe dong_chrome.py

Chỉ đóng Chrome nối qua cổng 9333, không đụng Chrome thường.
KHÔNG đóng nếu có lượt đăng khác giữ khóa, hoặc tiến trình khác đang nối vào Chrome này (đổi tiêu đề, thay thumbnail…).
"""
import msvcrt, subprocess, sys, time
from dang_youtube import CONG, DATA, Studio


def dang_co_ket_noi():
    ra = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, errors="replace").stdout
    for d in ra.splitlines():
        o = d.split()   # TCP | máy này | đầu kia | trạng thái | PID
        if len(o) >= 5 and o[2] == f"127.0.0.1:{CONG}" and o[3] == "ESTABLISHED": return True
    return False


def dong():
    s = Studio(print)
    if not s._cong_mo(): return "Chrome của app không mở, không cần đóng"
    with open(DATA / "dang_dong_lenh.lock", "a+b") as khoa:   # cùng khóa với giu_luot() nhưng không chờ
        try:
            khoa.seek(0); msvcrt.locking(khoa.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return "Để Chrome mở: có lượt đăng khác đang chạy"
        for _ in range(5):   # kết nối vừa kiểm cổng có thể chưa kịp ngắt
            if not dang_co_ket_noi(): break
            time.sleep(1)
        else:
            return "Để Chrome mở: có việc khác đang dùng"
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{CONG}")
            try:
                b.new_browser_cdp_session().send("Browser.close")
            except Exception:
                pass   # Chrome tắt trước khi kịp trả lời
        for _ in range(20):
            if not s._cong_mo(): return "Đã đóng Chrome của app"
            time.sleep(0.5)
        return "Chưa đóng được Chrome của app, bấm X để đóng"


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(dong())
