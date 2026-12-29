"""Đăng YouTube tự động (bản dùng chung).

Lấy một tập trong kho (<KHO>\\_<số>.<Tên kênh>\\<tập>\\) gồm <tên thư mục tập>.mp4, 2_THUMBNAIL.png,
3_TIEU_DE_MO_TA.txt rồi tự điền vào YouTube Studio trong một Chrome riêng (đăng nhập một lần):
tiêu đề, mô tả (+ chương), thẻ, thumbnail, "Không dành cho trẻ em", "Nội dung thay đổi/tổng hợp = Có".

Luật: MỌI kênh chỉ HẸN GIỜ CÔNG KHAI (không có đường nào bấm Công khai ngay). Luật nằm ở hàm kiem_luat.
Kênh đã bật kiếm tiền: mặc định TẮT quảng cáo cho video; đặt "tu_bat_quang_cao": true trong kenh.json để tự bật
(app tự khai "Không chứa nội dung nào ở trên" và chỉ gửi khi Studio chấm An toàn — chỉ bật nếu đúng vậy).

Không dùng YouTube API → điều khiển trình duyệt. Kho mặc định <repo>\\kho_video (đổi bằng biến môi trường KHO_DU_AN).
Hồ sơ Chrome ở <repo>\\_du_lieu\\chrome_profile (đổi bằng DU_LIEU_DANG_YOUTUBE). Không đưa thư mục này lên GitHub.

    chay.bat                                      # cửa sổ chọn tập
    python dang_youtube.py --tap "<thư mục tập>" [--kenh c1] [--chi-dien] [--xem-truoc] [--hen-gio "YYYY-MM-DD HH:MM"]
        --chi-dien   CÓ tải video lên Studio (thành bản nháp), điền hết nhưng KHÔNG bấm Lên lịch (tự bấm)
        --xong-ban-nhap  dùng bản nháp đã tải (_lam_viec\\ban_nhap_youtube.json), KHÔNG tải lại, rồi lên lịch.
                     Không ghi --hen-gio thì lấy giờ đã lưu. Ghép với --chi-dien để chỉ điền, không bấm Lên lịch.
        --xem-truoc  kiểm luật, in ra sẽ điền gì, không mở Chrome
        --doc-lai-lich  CHỈ ĐỌC: đối chiếu lịch của tập đã bấm Lên lịch và cập nhật che_do. Không bấm gì, không tải gì.
        --hen-gio    bắt buộc

Đã đăng → ghi <tập>\\_lam_viec\\da_dang_youtube.json (link, giờ, che_do, hen_gio). Không sửa 3_TIEU_DE_MO_TA.txt.
"""
import argparse
import datetime as dt
import json
import os
import queue
import random
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

GOC_APP = Path(__file__).resolve().parent
from kho_tap import KHO, tim_video, ten_video, cac_tap  # noqa: E402

DATA = Path(os.environ.get("DU_LIEU_DANG_YOUTUBE") or GOC_APP.parent / "_du_lieu")
PROFILE = DATA / "chrome_profile"
KENH_FILE = GOC_APP / "kenh.json"
THUMB, TIEU_DE = "2_THUMBNAIL.png", "3_TIEU_DE_MO_TA.txt"
DA_DANG = "da_dang_youtube.json"
BAN_NHAP = "ban_nhap_youtube.json"   # video đã tải lên Studio nhưng chưa lên lịch: không được tải lần hai
TRANG_SUA = re.compile(r"/video/([\w-]+)/edit")   # trang sửa video đã có, không phải hộp thoại tải lên
GIAY_CHO_NUT_TIEP = 120  # nút Tiếp trong hộp tải lên: chờ tối đa bấy nhiêu giây (23/12/2026)
CONG = 9333  # cổng gỡ lỗi Chrome riêng của app (chỉ máy này, 127.0.0.1)
KENH_RIENG_TU = ()   # bản dùng chung: không kênh nào chỉ-Riêng-tư


class _MoiKenh:
    """Mọi mã kênh trong kenh.json đều chỉ đăng bằng hẹn giờ công khai."""
    def __contains__(self, k): return bool(k)


KENH_HEN_GIO = _MoiKenh()
GIO_SOM, GIO_MUON = dt.time(9, 0), dt.time(18, 0)
LICH_DA_XONG = "Đã lên lịch"
LICH_CHUA_XAC_NHAN = "Chưa xác nhận lịch"
LICH_CHO_XU_LY = "Đã có lịch, chờ xử lý"
RIENG_TU_XONG = "Riêng tư"
RIENG_TU_CHO_XU_LY = "Đã lưu Riêng tư, chờ xử lý"
GIAY_NHAN_LA = 15 * 60    # chưa từng thấy số %, nhãn lạ giữ chừng này thì báo lỗi, không bấm Lưu
GIAY_HET_SO = 60          # đã thấy số %, rồi nhãn lạ không có số giữ chừng này thì coi là tải xong
RE_PHAN_TRAM = re.compile(r"\d+\s*%")
RE_XU_LY = re.compile(r"(?i)processing|xử\s*lý|checking|đang\s*kiểm\s*tra")   # 19/11/2026: % của bước YouTube kiểm tra bản quyền không phải % tải, không cần chờ
RE_XONG = re.compile(r"(?i)complete|finished|uploaded|checks?\b|hoàn tất|\bxong\b|kiểm tra|đã tải")
DANG_XU_LY = "video đang xử lý"   # doc_lai_lich trả giá trị này: dữ liệu lịch đúng, trang còn ghi đang xử lý


# ───────────────────────── đọc dữ liệu tập ─────────────────────────
def doc_kenh():
    d = json.loads(KENH_FILE.read_text(encoding="utf-8"))
    return {k: v for k, v in d.items() if not k.startswith("_")}


def ma_kenh_cua(tap_dir):
    """Thư mục kênh "_<số>.<Tên>" → mã "c<số>". "_0.…" (Shorts dùng chung) → chọn tay."""
    m = re.match(r"_(\d+)\.", Path(tap_dir).parent.name)
    return f"c{m.group(1)}" if m and m.group(1) != "0" else ""


def doc_muc(text):
    """Tách 3_TIEU_DE_MO_TA.txt thành {TÊN MỤC: nội dung}. Mục là dòng VIẾT HOA kết thúc bằng ':'."""
    muc, ten, buf = {}, None, []
    for line in text.splitlines():
        m = re.match(r"^([A-ZÀ-ỸĐ0-9 ()/,.\-]+?)\s*(\(.*\))?\s*:\s*(.*)$", line.strip())
        if m and line.strip() == line.rstrip() and line[:1] != " " and m.group(1).upper() == m.group(1) and len(m.group(1)) >= 3:
            if ten: muc[ten] = "\n".join(buf).strip()
            ten, buf = m.group(1).strip(), ([m.group(3)] if m.group(3) else [])
        elif ten:
            buf.append(line)
    if ten: muc[ten] = "\n".join(buf).strip()
    return muc


def lam_sach(s):
    return s.replace("<", "‹").replace(">", "›")  # YouTube không nhận < > trong tiêu đề/mô tả


def du_lieu_tap(tap_dir):
    d = Path(tap_dir)
    muc = doc_muc((d / TIEU_DE).read_text(encoding="utf-8"))
    td = muc.get("TIÊU ĐỀ") or muc.get("TIÊU ĐỀ CHỌN") or ""   # nhận cả "TIÊU ĐỀ CHỌN:"
    tieu_de = lam_sach(td.splitlines()[0].strip() if td else "")
    if not tieu_de or tieu_de.startswith("(chưa"):
        raise ValueError("3_TIEU_DE_MO_TA.txt chưa có TIÊU ĐỀ.")
    if len(tieu_de) > 100:
        raise ValueError(f"Tiêu đề dài {len(tieu_de)} ký tự, YouTube chỉ cho 100.")
    mo_ta = muc.get("MÔ TẢ", "").strip()
    chuong = [l.strip() for l in muc.get("CHƯƠNG", "").splitlines() if re.match(r"^\d{1,2}:\d{2}", l.strip())]
    if chuong and chuong[0].startswith(("00:00", "0:00")) and len(chuong) >= 3:
        mo_ta += "\n\n" + "\n".join(chuong)
    # dòng hashtag (#A #B) nằm dưới THẺ: đưa xuống cuối mô tả, không thành thẻ (19/11/2026)
    dong_the = muc.get("THẺ", "").splitlines()
    hashtag = [l.strip() for l in dong_the if l.strip().startswith("#")]
    if hashtag and not any(h in mo_ta for h in hashtag):
        mo_ta += "\n\n" + " ".join(hashtag)
    mo_ta = lam_sach(mo_ta)
    if len(mo_ta) > 5000:
        raise ValueError(f"Mô tả dài {len(mo_ta)} ký tự, YouTube chỉ cho 5000.")
    the, tong = [], 0
    for t in re.split(r"[,\n]", "\n".join(l for l in dong_the if not l.strip().startswith("#"))):
        t = lam_sach(t.strip().lstrip("#"))
        if not t: continue
        dai = len(t) + (2 if " " in t else 0) + (1 if the else 0)
        if tong + dai > 480: break  # YouTube: tổng thẻ ≤ 500 ký tự
        the.append(t); tong += dai
    thumb = d / THUMB
    return {"thu_muc": str(d), "video": str(tim_video(d) or d / ten_video(d)), "thumb": str(thumb) if thumb.exists() else "",
            "tieu_de": tieu_de, "mo_ta": mo_ta, "the": the, "ghim": muc.get("BÌNH LUẬN GHIM", "").strip()}


def da_dang(tap_dir):
    f = Path(tap_dir) / "_lam_viec" / DA_DANG
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except FileNotFoundError:
        pass
    except Exception as e:   # 27/11/2026: file dấu có mà hỏng/ghi dở → coi như ĐÃ đăng để khỏi đăng trùng (trước đây coi là chưa đăng)
        return {"che_do": f"không đọc được {DA_DANG} ({e}); kiểm tay trên Studio trước khi đăng lại", "loi_doc_file_dau": True}
    # tập tự đăng ngoài app không có file dấu: ghi tên thư mục tập trong kenh.json, mục tap_da_tu_dang
    for v in doc_kenh().values():
        if Path(tap_dir).name in v.get("tap_da_tu_dang", []):
            return {"che_do": "Đã tự đăng ngoài app", "kenh": v.get("channel_id", "")}
    return None


def doc_ban_nhap(tap_dir):
    f = Path(tap_dir) / "_lam_viec" / BAN_NHAP
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return None


# ───────────────────────── luật đăng theo kênh ─────────────────────────
def doc_hen_gio(chu):
    """'YYYY-MM-DD HH:MM' → datetime. Sai dạng thì báo lỗi, không đoán."""
    try:
        return dt.datetime.strptime((chu or "").strip(), "%Y-%m-%d %H:%M")
    except ValueError:
        raise ValueError(f"Giờ hẹn '{chu}' sai dạng. Phải là YYYY-MM-DD HH:MM, ví dụ 2026-11-07 10:30.")


def cac_ngay_da_hen(channel_id, bo_qua=None):
    """{ngày: tên tập} của các tập đã hẹn trên kênh, đọc từ da_dang_youtube.json trong kho."""
    ngay = {}
    if not KHO.exists(): return ngay
    for kenh in (x for x in KHO.iterdir() if x.is_dir() and x.name[:1] == "_"):
        for d in cac_tap(kenh):
            if bo_qua and d.resolve() == Path(bo_qua).resolve(): continue
            f = d / "_lam_viec" / DA_DANG
            if not f.is_file(): continue
            try: g = json.loads(f.read_text(encoding="utf-8"))
            except Exception: continue
            if g.get("kenh") == channel_id and g.get("hen_gio"):
                ngay[str(g["hen_gio"])[:10]] = d.name
    return ngay


def de_xuat_gio(channel_id, bay_gio=None):
    """Ngày trống gần nhất của kênh, giờ tự chọn trong 9:00–17:45 (bước 15 phút), cách hiện tại ít nhất 2 giờ."""
    bay_gio = bay_gio or dt.datetime.now()
    da_co = cac_ngay_da_hen(channel_id)
    for i in range(90):
        ngay = bay_gio.date() + dt.timedelta(days=i)
        if str(ngay) in da_co: continue
        phut = random.Random(f"{channel_id}{ngay}").randrange(36) * 15
        gio = dt.datetime.combine(ngay, GIO_SOM) + dt.timedelta(minutes=phut)
        if gio >= bay_gio + dt.timedelta(hours=2): return gio
    raise ValueError("90 ngày tới đều đã có tập hẹn.")


def kiem_luat(channel_id, tap, kiem_ngay=True):
    """Chốt chặn duy nhất của luật đăng, chạy TRƯỚC khi mở Studio (dòng lệnh, giao diện) và lại trước bước cuối.
    Sai thì báo lỗi, không tải gì. Trả về mã kênh."""
    kenh = doc_kenh()
    k = next((m for m, v in kenh.items() if v.get("channel_id") == channel_id and channel_id), "")
    if not k:
        raise ValueError(f"Mã kênh '{channel_id}' không có trong kenh.json.")
    hen = tap.get("hen_gio")
    if not hen:
        raise ValueError(f"{k} chỉ đăng bằng hẹn giờ công khai, cần --hen-gio. Gợi ý giờ trống: {de_xuat_gio(channel_id):%Y-%m-%d %H:%M}")
    if hen <= dt.datetime.now():
        raise ValueError(f"Giờ hẹn {hen:%Y-%m-%d %H:%M} đã qua.")
    if kiem_ngay:
        if da_dang(tap["thu_muc"]):
            raise ValueError(f"Tập {Path(tap['thu_muc']).name} đã đăng hoặc đã hẹn rồi, không đăng lại.")
        nhap = doc_ban_nhap(tap["thu_muc"])
        if tap.get("dung_ban_nhap"):
            if not nhap or not nhap.get("video_id"):
                raise ValueError(f"Tập {Path(tap['thu_muc']).name} không có bản nháp đã lưu.")
            if nhap.get("kenh") != channel_id:
                raise ValueError(f"Bản nháp của tập này thuộc kênh {nhap.get('kenh')}, không phải {channel_id}.")
        elif nhap:
            raise ValueError(f"Tập {Path(tap['thu_muc']).name} đã có bản nháp {nhap.get('video_id')} trên Studio. "
                             "Dùng --xong-ban-nhap, không tải lần hai.")
    return k


GIO_VN = dt.timezone(dt.timedelta(hours=7))   # giờ hẹn luôn là giờ Việt Nam, Studio đã đọc: (GMT+0700) Giờ địa phương


def kiem_du_lieu_lich(vd, video_id, channel_id, hen):
    """Đối chiếu dữ liệu Studio (get_creator_videos) với giờ hẹn. Trả lý do nếu sai; None nếu đúng hết.
    Thiếu trường nào cũng là chưa xác nhận, không suy đoán."""
    if not isinstance(vd, dict): return "không có dữ liệu video"
    if vd.get("videoId") != video_id: return f"dữ liệu của video khác: {vd.get('videoId')}"
    if vd.get("channelId") != channel_id: return f"video thuộc kênh {vd.get('channelId')}, không phải {channel_id}"
    hien_thi = (vd.get("visibility") or {}).get("userSetVisibility")
    if hien_thi != "VIDEO_USER_SET_VISIBILITY_SCHEDULED": return f"chế độ hiển thị là {hien_thi}, không phải đã lên lịch"
    lich = [x for x in ((vd.get("scheduledPublishingDetails") or {}).get("scheduledPublishings") or [])
            if x.get("status") == "SCHEDULED_PUBLISHING_STATUS_SCHEDULED"]
    if len(lich) != 1: return f"có {len(lich)} lịch đang chờ, cần đúng 1"
    if lich[0].get("action") != "SCHEDULED_PUBLISHING_ACTION_SET_PUBLIC": return f"lịch không phải chuyển công khai: {lich[0].get('action')}"
    try:
        gio = dt.datetime.fromtimestamp(int(lich[0]["scheduledTimeSeconds"]), GIO_VN).replace(tzinfo=None)
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return "không đọc được giờ trong lịch"
    if gio != hen: return f"giờ trên Studio là {gio:%Y-%m-%d %H:%M}, khác giờ hẹn {hen:%Y-%m-%d %H:%M}"
    return None


THANG_ANH = {t: i + 1 for i, t in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}


def phan_loai_nhan(nhan):
    """Nhãn tiến độ Studio, tiếng nào cũng đọc được: 'dang_tai', 'xong', hoặc 'la' (trống, không nhận ra).
    Còn số % là đang tải, trừ khi là số % của bước xử lý."""
    nhan = (nhan or "").strip()
    if not nhan: return "la"
    if RE_XU_LY.search(nhan): return "xong"
    if RE_PHAN_TRAM.search(nhan): return "dang_tai"
    return "xong" if RE_XONG.search(nhan) else "la"


def da_tai_xong(vd):
    """Dữ liệu Studio cho thấy file đã nhận đủ: xử lý xong hoặc đã đo được độ dài."""
    if not isinstance(vd, dict): return False
    try:
        return vd.get("status") == "VIDEO_STATUS_PROCESSED" or int(vd.get("lengthSeconds") or 0) > 0
    except (TypeError, ValueError):
        return False


def doc_ngay_studio(chu):
    """Tìm ngày trong chữ Studio: '7 thg 11, 2026', 'Nov 7, 2026', '7 tháng 11, 2026', '07/11/2026'. Không thấy thì None."""
    m = re.search(r"(\d{1,2})\s*(?:thg|tháng)\s*(\d{1,2}),?\s*(\d{4})", chu, re.I)
    if m: return dt.date(int(m[3]), int(m[2]), int(m[1]))
    m = re.search(r"\b([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})", chu)
    if m and m[1].lower() in THANG_ANH: return dt.date(int(m[3]), THANG_ANH[m[1].lower()], int(m[2]))
    m = re.search(r"\b(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?,?\s+(\d{4})", chu)   # tiếng Anh–Anh '22 Nov 2026'
    if m and m[2].lower() in THANG_ANH: return dt.date(int(m[3]), THANG_ANH[m[2].lower()], int(m[1]))
    m = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", chu)
    if m: return dt.date(int(m[3]), int(m[2]), int(m[1]))
    return None


def doc_gio_studio(chu):
    """Tìm giờ trong chữ Studio: '10:30', '10:30 SA', '3:15 CH', '3:15 PM'. Không thấy thì None."""
    m = re.search(r"\b(\d{1,2}):(\d{2})\s*(SA|CH|AM|PM)?\b", chu, re.I)
    if not m: return None
    gio, ky = int(m[1]) % 24, (m[3] or "").upper()
    if ky in ("CH", "PM") and gio < 12: gio += 12
    if ky in ("SA", "AM") and gio == 12: gio = 0
    return dt.time(gio, int(m[2]))


def danh_sach_tap():
    ds = []
    if not KHO.exists(): return ds
    for kenh in sorted(p for p in KHO.iterdir() if p.is_dir() and p.name[:1] == "_"):
        for d in sorted((x for x in cac_tap(kenh) if tim_video(x) and (x / TIEU_DE).exists()),
                        key=lambda x: x.name, reverse=True):
            ds.append(d)
    return ds


def thumb_dung_co(path, log):
    """YouTube nhận thumbnail ≤ 2 MB; to hơn thì đổi sang JPG bằng ffmpeg (để trong _lam_viec)."""
    p = Path(path)
    if not path or p.stat().st_size <= 2_000_000: return path
    out = p.parent / "_lam_viec" / "thumbnail_dang_youtube.jpg"
    for q in (2, 4, 6, 9):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(p), "-q:v", str(q), str(out)], check=True)
        if out.stat().st_size <= 2_000_000:
            log(f"Thumbnail > 2 MB → đã đổi sang JPG {out.stat().st_size // 1024} KB.")
            return str(out)
    raise ValueError("Thumbnail vẫn quá 2 MB sau khi nén.")


# ───────────────────────── điều khiển YouTube Studio ─────────────────────────
class Studio:
    def __init__(self, log):
        self.log, self.pw, self.ctx = log, None, None

    # Google chặn đăng nhập trong Chrome do Playwright tự mở (cờ --no-sandbox, --enable-automation): trang đăng nhập
    # đứng mãi. Nên: đăng nhập = Chrome THƯỜNG (không cờ gì); đăng video = Chrome thường + cổng gỡ lỗi, Playwright
    # chỉ nối vào (connect_over_cdp). Cookie nằm chung hồ sơ PROFILE.
    def _chrome(self):
        for c in (Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
                  Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
                  Path.home() / r"AppData\Local\Google\Chrome\Application\chrome.exe"):
            if c.exists(): return str(c)
        raise RuntimeError("Không tìm thấy Google Chrome.")

    def _cong_mo(self):
        import urllib.request
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{CONG}/json/version", timeout=2).read(); return True
        except Exception:
            return False

    def _profile_dang_mo(self):
        """Chrome đang chạy giữ khóa file 'lockfile'; xóa được = khóa cũ còn sót, Chrome không mở."""
        f = PROFILE / "lockfile"
        if not f.exists(): return False
        try:
            f.unlink(); return False
        except OSError:
            return True

    def mo(self):
        if self.ctx:
            try:
                self.ctx.pages; return
            except Exception:
                self.ctx = None
        from playwright.sync_api import sync_playwright
        PROFILE.mkdir(parents=True, exist_ok=True)
        if not self._cong_mo():
            if self._profile_dang_mo():
                raise RuntimeError("Cửa sổ Chrome đăng nhập của app đang mở. Đóng hết cửa sổ Chrome đó (nút X) rồi bấm Đăng lại.")
            subprocess.Popen([self._chrome(), f"--user-data-dir={PROFILE}", f"--remote-debugging-port={CONG}",
                              "--start-maximized", "--no-first-run", "--no-default-browser-check", "about:blank"])
            for _ in range(40):
                if self._cong_mo(): break
                time.sleep(0.5)
            else:
                raise RuntimeError("Không nối được Chrome. Đóng hết cửa sổ Chrome của app rồi thử lại.")
        if not self.pw: self.pw = sync_playwright().start()
        for lan in range(4):   # 22/12/2026: máy đang nặng, Chrome vừa mở có lúc từ chối kết nối (ECONNREFUSED)
            try:
                self.ctx = self.pw.chromium.connect_over_cdp(f"http://127.0.0.1:{CONG}").contexts[0]; break
            except Exception:
                if lan == 3: raise
                time.sleep(5)

    def trang(self):
        return self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()

    def mo_dang_nhap(self):
        if self._cong_mo() or self._profile_dang_mo():
            self.log("Chrome của app đang mở sẵn: đăng nhập trong cửa sổ đó (vào studio.youtube.com).")
            return
        PROFILE.mkdir(parents=True, exist_ok=True)
        subprocess.Popen([self._chrome(), f"--user-data-dir={PROFILE}", "--no-first-run", "--no-default-browser-check",
                          "https://studio.youtube.com/"])
        self.log("Đã mở Chrome THƯỜNG để đăng nhập Google (mọi tài khoản sở hữu các kênh). "
                 "Đăng nhập xong thì ĐÓNG cửa sổ Chrome đó, rồi mới bấm Đăng.")

    def cho_dang_nhap(self, p, url):
        if "accounts.google.com" not in p.url: return
        self.log("Chưa đăng nhập: hãy đăng nhập Google trong cửa sổ Chrome vừa mở (chờ tối đa 10 phút)…")
        het = time.time() + 600
        while "accounts.google.com" in p.url:
            if time.time() > het: raise RuntimeError("Hết 10 phút chờ đăng nhập.")
            p.wait_for_timeout(2000)
        p.goto(url, wait_until="domcontentloaded", timeout=60000)

    def dang(self, tap, channel_id, chi_dien=False):
        return self._dang(tap, channel_id, chi_dien)

    def _dang(self, tap, channel_id, chi_dien=False):
        kiem_luat(channel_id, tap)  # chốt chặn: sai luật thì dừng trước khi mở Studio, không tải gì
        if tap.get("dung_ban_nhap"):
            return self.xong_ban_nhap(tap, channel_id, chi_dien)
        self.mo()
        p = self.trang()
        p.bring_to_front()
        au = self.tim_tai_khoan(p, channel_id)
        url = f"https://studio.youtube.com/channel/{channel_id}/videos/upload?d=ud" + (f"&authuser={au}" if au != "" else "")
        p.goto(url, wait_until="domcontentloaded", timeout=90000)
        p.wait_for_timeout(4000)
        chon_file = p.locator('input[type="file"][name="Filedata"]')
        try:
            chon_file.wait_for(state="attached", timeout=30000)
        except Exception:
            p.locator("#create-icon").click(); p.wait_for_timeout(800)
            p.locator("#text-item-0").click()
            chon_file.wait_for(state="attached", timeout=30000)
        self.log("Đang gửi video lên (" + f"{Path(tap['video']).stat().st_size / 1e6:.0f} MB)…")
        self.dat_file(p, 'input[type="file"][name="Filedata"]', tap["video"])
        return self.dien_va_luu(p, tap, channel_id, chi_dien)

    def xong_ban_nhap(self, tap, channel_id, chi_dien=False):
        """Mở lại bản nháp đã tải rồi lên lịch. Không bao giờ tải file. Không chắc đúng video thì dừng, không bấm gì."""
        nhap = doc_ban_nhap(tap["thu_muc"])
        ma = nhap["video_id"]
        self.mo()
        p = self.trang()
        p.bring_to_front()
        hop = p.locator("ytcp-uploads-dialog").first
        if not (channel_id in p.url and hop.count() and hop.get_attribute("video-id") == ma):
            self.tim_tai_khoan(p, channel_id)
            p.goto(f"https://studio.youtube.com/channel/{channel_id}/videos/upload", wait_until="domcontentloaded", timeout=90000)
            p.wait_for_timeout(5000)
            if channel_id not in p.url:
                raise RuntimeError(f"Không mở được kênh {channel_id}. Chưa làm gì với bản nháp {ma}.")
            # 02/12/2026 (sửa lần 2): tìm ở CẢ tab Video lẫn tab Shorts; mỗi tab thử theo tiêu đề, rồi mã video,
            # rồi tên tạm Studio đặt theo tên file ("c1_t01_Ten-Tap" → "c1 t01 Ten Tap"). Lần 1 chỉ tìm mã/tên tạm ở tab Shorts nên trượt video dài.
            ten_tam = re.sub(r"[_-]+", " ", Path(tap["thu_muc"]).name).strip()
            dien_lai = False
            for tab in ("upload", "short"):
                if tab != "upload":
                    p.goto(f"https://studio.youtube.com/channel/{channel_id}/videos/{tab}", wait_until="domcontentloaded", timeout=90000)
                    p.wait_for_timeout(5000)
                hang = p.locator("ytcp-video-row").filter(has_text=tap["tieu_de"])
                if hang.count() == 1: break
                hang = p.locator("ytcp-video-row").filter(has=p.locator(f'[src*="{ma}"], [href*="{ma}"]'))
                if hang.count() != 1:
                    hang = p.locator("ytcp-video-row").filter(has_text=ten_tam)
                if hang.count() == 1:
                    dien_lai = True; break
            if hang.count() != 1:
                raise RuntimeError(f"Tìm thấy {hang.count()} dòng có tiêu đề này, cần đúng 1. Chưa làm gì với bản nháp {ma}.")
            tiep = hang.first.locator("ytcp-button").filter(has_text=re.compile(r"resume upload|tiếp tục tải|tải lên tiếp", re.I))
            hang.first.hover(); p.wait_for_timeout(800)
            # 23/12/2026: Studio luôn để sẵn nút Resume upload ở dạng ẨN, chỉ hiện khi video thật sự đứt lúc tải → phải kiểm có hiện không
            if tiep.count() and tiep.first.is_visible(): return self.tai_tiep(p, hang.first, tiep.first, tap, channel_id, ma, chi_dien)
            nut = hang.first.locator("ytcp-button").filter(has_text=re.compile(r"Chỉnh sửa bản nháp|Edit draft"))
            if nut.count() != 1:
                raise RuntimeError(f"Không thấy nút Chỉnh sửa bản nháp. Bản nháp {ma} có thể đã lên lịch hoặc bị xóa; không tải lại.")
            hang.first.hover(); p.wait_for_timeout(800)   # 02/12/2026: nút chỉ hiện khi rê chuột qua dòng
            nut.click(timeout=8000)
            p.wait_for_timeout(4000)
            hop = p.locator("ytcp-uploads-dialog").first
        if hop.get_attribute("video-id") != ma:
            raise RuntimeError(f"Hộp thoại đang mở là video {hop.get_attribute('video-id')}, không phải bản nháp {ma}. Dừng, chưa lưu gì.")
        self.log(f"✓ Đã mở lại bản nháp {ma}, không tải lại")
        if nhap.get("link"): tap = {**tap, "link_ban_nhap": nhap["link"]}
        if locals().get("dien_lai"):
            self.log("… bản nháp còn tên tạm: điền lại tiêu đề, mô tả, thẻ")
            return self.dien_va_luu(p, tap, channel_id, chi_dien)
        return self.buoc_cuoi(p, tap, channel_id, chi_dien)

    def tai_tiep(self, p, hang, nut, tap, channel_id, ma, chi_dien=False):
        """22/12/2026: bản nháp báo 'Upload interrupted'. Bấm Resume upload, đưa lại đúng file video của tập; không tạo video mới.
        Hộp thoại mở ra phải đúng mã bản nháp mới điền tiếp."""
        self.log(f"Bản nháp {ma} bị đứt lúc tải: tải tiếp file cũ")
        cdp = p.context.new_cdp_session(p); bat = []
        try:
            cdp.on("Page.fileChooserOpened", lambda e: bat.append(e))
            cdp.send("Page.enable"); cdp.send("Page.setInterceptFileChooserDialog", {"enabled": True})
            hang.hover(); p.wait_for_timeout(800); nut.click(timeout=15000)
            for _ in range(20):
                if bat: break
                p.wait_for_timeout(500)
            if not bat or not bat[0].get("backendNodeId"): raise RuntimeError("Bấm tải tiếp nhưng Studio không mở ô chọn file. Chưa làm gì với bản nháp.")
            cdp.send("DOM.setFileInputFiles", {"files": [str(Path(tap["video"]).resolve())], "backendNodeId": bat[0]["backendNodeId"]})
            p.wait_for_timeout(5000)
        finally:
            try: cdp.send("Page.setInterceptFileChooserDialog", {"enabled": False})
            finally: cdp.detach()
        hop = p.locator("ytcp-uploads-dialog").first
        for _ in range(60):
            if hop.count() and hop.get_attribute("video-id") == ma: break
            p.wait_for_timeout(1000)
        else:
            raise RuntimeError(f"Đã đưa file tải tiếp nhưng không thấy hộp thoại của bản nháp {ma}. Chưa lên lịch; để tab mở cho tải xong rồi chạy lại.")
        return self.dien_va_luu(p, tap, channel_id, chi_dien)

    def dien_va_luu(self, p, tap, channel_id, chi_dien=False):
        """Điền hộp thoại tải lên đang mở (dùng được cả cho hộp thoại đang dở)."""
        o_tieu_de = p.locator("#title-textarea #textbox")
        self.cho_hop_thoai_tai(p, o_tieu_de)
        p.wait_for_timeout(2500)
        self.chan_trang_sua(p)   # Studio có thể chuyển trang ngay sau khi hộp thoại vừa hiện
        if tap.get("hen_gio"): self.ghi_ban_nhap(p, tap, channel_id)  # ghi ngay: bước sau có lỗi vẫn không tải trùng
        self.go_vao(p, o_tieu_de, tap["tieu_de"])
        self.log("✓ Tiêu đề")
        self.go_vao(p, p.locator("#description-textarea #textbox"), tap["mo_ta"])
        self.log("✓ Mô tả" + (" (có chương)" if "\n00:00" in tap["mo_ta"] or "\n0:00" in tap["mo_ta"] else ""))
        if tap["thumb"]:
            try:
                self.dat_file(p, "input#file-loader", thumb_dung_co(tap["thumb"], self.log))
                p.wait_for_timeout(3000)
                self.log("✓ Thumbnail")
            except Exception as e:
                self.log(f"⚠ Không gắn được thumbnail ({str(e)[:120]}). Kênh chưa xác minh số điện thoại thì YouTube không cho thumbnail riêng; tự gắn sau trong Studio.")
        self.bam(p, 'tp-yt-paper-radio-button[name="VIDEO_MADE_FOR_KIDS_NOT_MFK"]', "Không dành cho trẻ em")
        hien_them = p.locator("ytcp-video-metadata-editor #toggle-button, #toggle-button").first
        try:
            if not p.locator('tp-yt-paper-radio-button[name="VIDEO_HAS_ALTERED_CONTENT_YES"]').first.is_visible():  # chưa mở thì mới bấm
                hien_them.scroll_into_view_if_needed(); hien_them.click(); p.wait_for_timeout(1200)
        except Exception:
            self.log("⚠ Không thấy nút Hiện thêm")
        self.bam(p, 'tp-yt-paper-radio-button[name="VIDEO_HAS_ALTERED_CONTENT_YES"]', "Nội dung thay đổi/tổng hợp = Có")
        if tap["the"]:
            try:
                # Kênh có thẻ mặc định cũ (vd Tiểu Mãn: thẻ món ăn) → cộng dồn vượt 500 ký tự, nút Tiếp bị khóa. Xóa hết trước.
                xoa = p.locator("#tags-container #clear-button").first
                try:
                    if xoa.is_visible(): xoa.click(); p.wait_for_timeout(600)
                except Exception: pass
                o = p.locator("#tags-container #text-input, ytcp-form-input-container#tags-container input").first
                o.scroll_into_view_if_needed(); o.click()
                p.keyboard.insert_text(", ".join(tap["the"]) + ",")
                p.wait_for_timeout(800)
                self.log(f"✓ {len(tap['the'])} thẻ")
            except Exception as e:
                self.log(f"⚠ Không điền được thẻ ({str(e)[:100]})")
        return self.buoc_cuoi(p, tap, channel_id, chi_dien)

    def chan_trang_sua(self, p):
        """Chọn lại file từng tải dở: Studio nối vào video cũ và mở trang sửa của nó, trang đó cũng có ô tiêu đề.
        Gặp là dừng: không điền, không lưu gì lên video cũ."""
        m = TRANG_SUA.search(p.url or "")
        if m:
            raise RuntimeError(f"Studio đã nối file này vào video cũ {m[1]} (lần tải trước còn dở) và mở trang sửa của video đó, không mở hộp thoại tải lên. "
                               f"Chưa lưu gì. Đừng bấm Lưu trên tab đó. Xem video {m[1]} trong Studio rồi quyết dùng tiếp hay tải lại.")

    def cho_hop_thoai_tai(self, p, o_tieu_de):
        """Chỉ đi tiếp khi đúng hộp thoại tải lên đang mở. Ô tiêu đề thôi chưa đủ, vì trang sửa video cũng có ô này."""
        hop, het = p.locator("ytcp-uploads-dialog"), time.time() + 180
        while time.time() < het:
            self.chan_trang_sua(p)
            try:
                if hop.count() and o_tieu_de.first.is_visible(): return
            except Exception: pass
            p.wait_for_timeout(1000)
        raise RuntimeError("Sau 3 phút chưa thấy hộp thoại tải lên. Chưa điền, chưa lưu gì. Mở Chrome của app xem video có đang tải không.")

    def buoc_cuoi(self, p, tap, channel_id, chi_dien=False):
        """Từ bước bất kỳ của hộp thoại: qua Kiếm tiền (Tắt, nếu có), tới Chế độ hiển thị, rồi Riêng tư hoặc hẹn giờ."""
        self.chan_trang_sua(p)
        k = kiem_luat(channel_id, tap, kiem_ngay=False)
        self.tu_qc = bool(doc_kenh().get(k, {}).get("tu_bat_quang_cao"))
        # Kênh đã bật kiếm tiền có thêm bước "Kiếm tiền" (5 bước) → bấm Tiếp tới khi thấy ô Riêng tư.
        rieng_tu = p.locator('tp-yt-paper-radio-button[name="PRIVATE"]')
        for i in range(8):
            if rieng_tu.count() and rieng_tu.first.is_visible(): break
            if p.locator('ytcp-uploads-dialog[workflow-step="REVIEW"]').count(): break   # đã ở bước cuối (bản nháp mở lại)
            buoc = self.buoc_hien_tai(p)
            self.chon_kiem_tien(p)   # mặc định Tắt; kenh.json "tu_bat_quang_cao": true thì Bật
            if self.tu_qc: self.danh_gia_quang_cao(p)
            self.cho_nut_tiep(p, tap, buoc)
            p.locator("#next-button").first.click(); p.wait_for_timeout(2000)
        if k in KENH_HEN_GIO or tap.get("hen_gio"):
            return self.len_lich(p, tap, channel_id, chi_dien)
        self.bam(p, 'tp-yt-paper-radio-button[name="PRIVATE"]', "Chế độ RIÊNG TƯ", bat_buoc=True)
        link = ""
        try:
            link = p.locator("ytcp-video-info a, .video-url-fadeable a").first.get_attribute("href", timeout=5000) or ""
        except Exception:
            pass
        if chi_dien:
            self.log("Đã điền xong, CHƯA bấm Lưu (chế độ chỉ điền). Bạn xem lại trong Chrome rồi tự bấm Lưu.")
            return {"link": link, "da_luu": False}
        self.cho_tai_xong(p)
        p.locator("#done-button").click()
        p.wait_for_timeout(4000)
        self.bam_da_hieu(p)
        for nut in ("ytcp-video-share-dialog #close-button", "#close-button"):
            try: p.locator(nut).first.click(timeout=3000); break
            except Exception: pass
        Path(tap["thu_muc"], "_lam_viec").mkdir(exist_ok=True)
        # Đã bấm Lưu: ghi dấu ngay để không đăng trùng, rồi đọc Studio ở tab mới mới báo xong
        ghi = {"link": link, "kenh": channel_id, "luc": f"{dt.datetime.now():%Y-%m-%d %H:%M}", "che_do": RIENG_TU_CHO_XU_LY,
               "tieu_de": tap["tieu_de"]}
        self.ghi_da_dang(tap, ghi)
        if not self.xac_nhan_da_tai(link, channel_id):
            self.log(f"⏳ {RIENG_TU_CHO_XU_LY}: Studio chưa có độ dài. Chạy --doc-lai-lich sau để xác nhận: {link or '(xem trong Studio)'}")
            return {"link": link, "da_luu": True, "cho_xu_ly": True}
        ghi["che_do"] = RIENG_TU_XONG
        self.ghi_da_dang(tap, ghi)
        self.log(f"✅ Đã lưu RIÊNG TƯ: {link or '(xem trong Studio)'}")
        return {"link": link, "da_luu": True}

    def buoc_hien_tai(self, p):
        try: return p.locator("ytcp-uploads-dialog").first.get_attribute("workflow-step", timeout=3000) or ""
        except Exception: return ""

    def cho_nut_tiep(self, p, tap, buoc=""):
        """23/12/2026: chờ nút Tiếp mở khóa, tối đa GIAY_CHO_NUT_TIEP giây (trước chỉ chờ 3 giây nên hay báo lỗi oan khi Studio chậm).
        Trong lúc chờ thử lại bước Kiếm tiền, vì ô này có lúc hiện chậm nên lượt đầu bị bỏ qua (đã chọn rồi thì hàm tự bỏ qua).
        Hết giờ thì chụp màn hình, ghi rõ đang ở bước nào."""
        nut = p.locator("#next-button").first
        khoa = lambda: nut.get_attribute("disabled") is not None or nut.get_attribute("aria-disabled") == "true"
        if not khoa(): return
        dau = time.time(); self.log("… Nút Tiếp đang khóa, chờ Studio")
        while time.time() - dau < GIAY_CHO_NUT_TIEP:
            p.wait_for_timeout(3000)
            if not khoa():
                self.log(f"✓ Nút Tiếp đã mở sau {time.time() - dau:.0f} giây"); return
            self.chon_kiem_tien(p)
            moi = self.buoc_hien_tai(p)
            if moi != buoc:   # bước này chưa được xử lý lượt đầu; mỗi bước chỉ tự đánh giá một lần
                buoc = moi
                if self.tu_qc: self.danh_gia_quang_cao(p)
        anh = Path(tap["thu_muc"], "_lam_viec", "ket_nut_tiep.png")
        try: anh.parent.mkdir(exist_ok=True); p.screenshot(path=str(anh), timeout=8000)
        except Exception: anh = "(không chụp được)"
        raise RuntimeError(f"Nút Tiếp bị khóa quá {GIAY_CHO_NUT_TIEP} giây ở bước '{self.buoc_hien_tai(p) or 'không rõ'}'. "
                           f"Video vẫn là bản nháp, chạy lại bằng --xong-ban-nhap, đừng tải lại. Ảnh màn hình: {anh}")

    def len_lich(self, p, tap, channel_id, chi_dien=False):
        """Chọn Lên lịch đúng ngày giờ. Điền sai hoặc đọc không ra thì dừng, không bấm nút nào để lưu.
        Đọc lại Studio thấy đúng kênh, 'Đã lên lịch', đúng giờ mới báo thành công."""
        hen = tap["hen_gio"]
        self.kiem_khai_bao(p)
        # Studio thật (đọc 06/11/2026): mở mục thứ hai chính là chọn Lên lịch, không có nút chọn riêng.
        # Mục này tự điền sẵn NGÀY MAI 00:00 và nút cuối bấm được ngay, nên phải đặt giờ và kiểm trước khi bấm.
        mo_rong = p.locator("#second-container-expand-button").first
        if mo_rong.count() and mo_rong.is_visible():
            mo_rong.click(timeout=8000); p.wait_for_timeout(1000)
        if p.locator("ytcp-video-visibility-select").first.get_attribute("second-container-style") != "selected":
            raise RuntimeError("Không mở được mục Lên lịch. Dừng, chưa lưu gì; Studio có thể đã đổi giao diện.")
        self.log("✓ Chọn Lên lịch")
        self.dat_ngay(p, hen)
        self.dat_gio(p, hen)
        self.kiem_truoc_khi_luu(p, hen)
        self.log(f"✓ Hẹn giờ công khai: {hen:%Y-%m-%d %H:%M}")
        link = tap.get("link_ban_nhap") or self.lay_link(p, 15)
        if chi_dien:
            self.log("Đã điền xong, CHƯA bấm Lên lịch (chế độ chỉ điền). Video đang là BẢN NHÁP trên Studio: "
                     + (link or "(xem trong Studio)"))
            return {"link": link, "da_luu": False}
        self.cho_tai_xong(p)
        if hen <= dt.datetime.now() + dt.timedelta(minutes=5):
            raise RuntimeError("Giờ hẹn đã quá gần sau khi tải lên. Chưa bấm Lên lịch; video vẫn là bản nháp, chọn giờ khác trong Studio.")
        self.kiem_truoc_khi_luu(p, hen)   # kiểm lại ngay trước khi bấm
        p.locator("#done-button").click()
        p.wait_for_timeout(4000)
        self.bam_da_hieu(p)
        for nut in ("ytcp-video-share-dialog #close-button", "#close-button"):
            try: p.locator(nut).first.click(timeout=3000); break
            except Exception: pass
        # Đã bấm Lên lịch: ghi dấu ngay để không đăng trùng, kể cả khi bước đọc lại không xác nhận được
        ghi = {"link": link, "kenh": channel_id, "luc": f"{dt.datetime.now():%Y-%m-%d %H:%M}",
               "che_do": LICH_CHUA_XAC_NHAN, "hen_gio": f"{hen:%Y-%m-%d %H:%M}", "tieu_de": tap["tieu_de"]}
        self.ghi_da_dang(tap, ghi)
        q = self.ctx.new_page()   # tab mới: không chuyển trang trên tab vừa tải
        try:
            ly_do = self.doc_lai_lich(q, link, channel_id, hen)
        finally:
            q.close()
        if ly_do == DANG_XU_LY:
            ghi["che_do"] = LICH_CHO_XU_LY
            self.ghi_da_dang(tap, ghi)
            self.log(f"⏳ {LICH_CHO_XU_LY}: lịch {hen:%Y-%m-%d %H:%M} đúng trên Studio, video chưa xử lý xong. Chạy --doc-lai-lich sau để xác nhận: {link}")
            return {"link": link, "da_luu": True, "cho_xu_ly": True}
        if ly_do:
            raise RuntimeError(f"Đã bấm Lên lịch nhưng CHƯA xác nhận được ({ly_do}). Vào Studio kiểm: {link or '(không có link)'}")
        ghi["che_do"] = LICH_DA_XONG
        self.ghi_da_dang(tap, ghi)
        self.log(f"✅ Đã lên lịch công khai {hen:%Y-%m-%d %H:%M}: {link}")
        return {"link": link, "da_luu": True}

    def lay_link(self, p, cho_giay=60):
        """Link video trong hộp thoại tải lên; Studio hiện link sau khi tải bắt đầu một lúc."""
        het = time.time() + cho_giay
        while True:
            try:
                link = p.locator("ytcp-video-info a, .video-url-fadeable a").first.get_attribute("href", timeout=3000) or ""
                if link: return link
            except Exception:
                pass
            if time.time() > het: return ""
            p.wait_for_timeout(2000)

    def bam_da_hieu(self, p):
        """Kênh chính: sau khi bấm Lưu/Lên lịch, Studio có thể hiện hộp "Chúng tôi vẫn đang kiểm tra nội dung"
        chỉ có nút Got it / Đã hiểu; chưa bấm thì video vẫn là bản nháp (gặp 19/11/2026)."""
        try:
            n = p.get_by_role("button", name=re.compile(r"^\s*(Got it|Đã hiểu|Tôi hiểu)\s*$", re.I))
            if n.count() and n.first.is_visible():
                n.first.click(timeout=8000); p.wait_for_timeout(4000)
                self.log("✓ Bấm Got it (hộp YouTube vẫn đang kiểm tra nội dung)")
        except Exception as e:
            self.log(f"⚠ Hộp kiểm tra nội dung: {str(e)[:100]}")

    def kiem_khai_bao(self, p):
        """Bắt buộc trước khi lên lịch: Không dành cho trẻ em, Nội dung tổng hợp = Có. Đặt nếu thiếu, không đặt được thì dừng."""
        p.locator("#step-badge-0").first.click(timeout=8000); p.wait_for_timeout(1500)
        tre_em = p.locator('tp-yt-paper-radio-button[name="VIDEO_MADE_FOR_KIDS_NOT_MFK"]').first
        if tre_em.get_attribute("aria-checked", timeout=8000) != "true":
            tre_em.scroll_into_view_if_needed(timeout=8000); tre_em.click(timeout=8000); p.wait_for_timeout(500)
        ai = p.locator('tp-yt-paper-radio-button[name="VIDEO_HAS_ALTERED_CONTENT_YES"]').first
        if not ai.count() or not ai.is_visible():   # nằm trong mục Hiện thêm
            nut = p.locator("ytcp-video-metadata-editor #toggle-button, #toggle-button").first
            nut.scroll_into_view_if_needed(timeout=8000); nut.click(timeout=8000); p.wait_for_timeout(1200)
        if ai.get_attribute("aria-checked", timeout=8000) != "true":
            ai.scroll_into_view_if_needed(timeout=8000); ai.click(timeout=8000); p.wait_for_timeout(500)
        if tre_em.get_attribute("aria-checked") != "true" or ai.get_attribute("aria-checked") != "true":
            raise RuntimeError("Không đặt được khai báo trẻ em hoặc nội dung tổng hợp. Dừng, chưa lưu gì.")
        self.log("✓ Khai báo: không dành cho trẻ em, nội dung tổng hợp = Có")
        # bước cuối (Chế độ hiển thị): kênh phụ là badge 3; kênh đã bật kiếm tiền có thêm bước Kiếm tiền nên là badge 4 (19/11/2026)
        for so in (6, 5, 4, 3):
            b = p.locator(f"#step-badge-{so}").first
            if b.count() and b.is_visible():
                b.click(timeout=8000); p.wait_for_timeout(1500)
                if p.locator('ytcp-uploads-dialog[workflow-step="REVIEW"]').count(): break
        if not p.locator('ytcp-uploads-dialog[workflow-step="REVIEW"]').count():
            raise RuntimeError("Không về được bước Chế độ hiển thị. Dừng, chưa lưu gì.")

    def ghi_ban_nhap(self, p, tap, channel_id):
        link = self.lay_link(p)
        m = re.search(r"(?:youtu\.be/|v=|shorts/)([\w-]{6,})", link)
        ghi = {"video_id": m[1] if m else "", "link": link, "kenh": channel_id, "luc": f"{dt.datetime.now():%Y-%m-%d %H:%M}",
               "hen_gio": f"{tap['hen_gio']:%Y-%m-%d %H:%M}", "tieu_de": tap["tieu_de"]}
        Path(tap["thu_muc"], "_lam_viec").mkdir(exist_ok=True)
        Path(tap["thu_muc"], "_lam_viec", BAN_NHAP).write_text(json.dumps(ghi, ensure_ascii=False, indent=2), encoding="utf-8")
        self.log(f"✓ Đã có bản nháp: {link or '(chưa lấy được link)'}")

    def ghi_da_dang(self, tap, ghi):
        Path(tap["thu_muc"], "_lam_viec").mkdir(exist_ok=True)
        Path(tap["thu_muc"], "_lam_viec", DA_DANG).write_text(json.dumps(ghi, ensure_ascii=False, indent=2), encoding="utf-8")

    def dat_ngay(self, p, hen):
        o = p.locator("ytcp-date-picker input").locator("visible=true").first
        cac_chu = [f"{hen.day} thg {hen.month}, {hen.year}", f"{hen:%b} {hen.day}, {hen.year}", f"{hen.day} {hen:%b} {hen.year}"]
        # 22/12/2026: Studio tiếng Anh mà gõ kiểu Việt trước thì ô lịch kẹt, Esc đóng luôn hộp thoại tải
        if not str(p.evaluate("document.documentElement.lang") or "").lower().startswith("vi"): cac_chu = cac_chu[1:] + cac_chu[:1]
        for chu in cac_chu:
            if not o.count():   # ô lịch đang đóng thì mở; đang mở sẵn thì bấm nút sẽ bị lớp phủ chặn
                p.locator("#datepicker-trigger").first.click(timeout=8000); p.wait_for_timeout(800)
            try:
                o.click(timeout=5000)
            except Exception:   # 23/11/2026: ô nhập còn trong DOM nhưng đã ẩn (lịch đóng) thì mở lại rồi bấm
                p.locator("#datepicker-trigger").first.click(timeout=8000); p.wait_for_timeout(1500); o.click(timeout=8000)
            p.keyboard.press("Control+A"); p.keyboard.insert_text(chu); p.keyboard.press("Enter")
            p.wait_for_timeout(1000)
            dung = doc_ngay_studio(self.chu_cua(p, "#datepicker-trigger")) == hen.date()
            if o.count():   # ngày không đổi thì ô lịch vẫn mở: Esc chỉ đóng lớp trên cùng là ô lịch
                p.keyboard.press("Escape"); p.wait_for_timeout(600)
            if dung:
                for _ in range(4):   # 28/11/2026: ngày trùng ngày mặc định (vd ngày mai) thì ô lịch có khi chưa đóng sau một lần Esc
                    if not o.count(): break
                    p.keyboard.press("Escape"); p.wait_for_timeout(800)
                if o.count(): raise RuntimeError("Không đóng được ô chọn ngày. Dừng, chưa lưu gì.")
                return
        raise RuntimeError(f"Không đặt được ngày {hen:%Y-%m-%d}. Chưa lưu gì; Studio có thể đã đổi giao diện.")

    def dat_gio(self, p, hen):
        o = p.locator("#time-of-day-container input").first
        o.click(timeout=8000); p.keyboard.press("Control+A"); p.keyboard.insert_text(f"{hen:%H:%M}"); p.keyboard.press("Enter")
        p.wait_for_timeout(800)
        p.keyboard.press("Tab")   # rời ô giờ để Studio nhận giờ; không dùng Esc vì có thể đóng cả hộp thoại
        p.wait_for_timeout(500)

    def chu_cua(self, p, sel):
        try:
            return p.locator(sel).first.inner_text(timeout=3000)
        except Exception:
            return ""

    def kiem_truoc_khi_luu(self, p, hen):
        """Chỉ cho bấm khi: đang ở mục Lên lịch, Công khai KHÔNG chọn, không Công chiếu, đúng ngày giờ, nút ghi Lên lịch."""
        chon = p.locator("ytcp-video-visibility-select").first
        if chon.get_attribute("second-container-style") != "selected" or chon.get_attribute("first-container-style") == "selected":
            raise RuntimeError("Chưa chọn được Lên lịch. Dừng, chưa lưu gì.")
        cong_chieu = p.locator("#schedule-type-checkbox").first
        if cong_chieu.count() and cong_chieu.get_attribute("aria-checked") == "true":
            raise RuntimeError("Đang bật Công chiếu. Dừng, chưa lưu gì.")
        cong_khai = p.locator('tp-yt-paper-radio-button[name="PUBLIC"]').first
        if cong_khai.count() and (cong_khai.get_attribute("aria-checked") == "true"):
            raise RuntimeError("Studio đang chọn Công khai. Dừng, chưa lưu gì.")
        ngay = doc_ngay_studio(self.chu_cua(p, "#datepicker-trigger"))
        if ngay != hen.date():
            raise RuntimeError(f"Ngày trên Studio ({ngay}) khác giờ hẹn ({hen:%Y-%m-%d}). Dừng, chưa lưu gì.")
        o = p.locator("#time-of-day-container input").first
        gio = doc_gio_studio(o.input_value(timeout=3000))
        if gio != hen.time():
            raise RuntimeError(f"Giờ trên Studio ({gio}) khác giờ hẹn ({hen:%H:%M}). Dừng, chưa lưu gì.")
        nhan = self.chu_cua(p, "#done-button")
        if not re.search(r"(?i)lên lịch|schedule", nhan):
            raise RuntimeError(f"Nút cuối ghi '{nhan.strip()}', không phải Lên lịch. Dừng, chưa lưu gì.")

    def doc_lai_lich(self, p, link, channel_id, hen):
        """Mở trang video, đọc dữ liệu Studio tự trả về và chữ trên trang. Trả lý do nếu chưa xác nhận được; None nếu đúng hết.
        Ô Chế độ hiển thị chỉ ghi 'Đã lên lịch', không có giờ, nên giờ lấy từ dữ liệu (đọc thật 06/11/2026).
        Chỉ có thể mở mục Hiện thêm để đọc ô nội dung tổng hợp; không chọn ô nào, không lưu."""
        m = re.search(r"(?:youtu\.be/|v=|shorts/)([\w-]{6,})", link or "")
        if not m: return "không lấy được link video"
        vd, chu, loi = self.doc_trang_video(p, m[1], channel_id)
        if not vd: return loi
        ly_do = kiem_du_lieu_lich(vd, m[1], channel_id, hen)
        if ly_do: return ly_do
        if not da_tai_xong(vd): return DANG_XU_LY   # dữ liệu chưa có độ dài thì chưa xác nhận, dù chữ trên trang ghi gì
        if re.search(r"(?i)đang chờ xử lý|đang xử lý|processing", chu): return DANG_XU_LY   # chưa kiểm hết, không tính là đã xác nhận
        if not re.search(r"(?i)đã lên lịch|scheduled", chu): return f"trang video ghi: '{chu.strip()[:60]}'"
        ly_do = self.doc_tong_hop(p)
        if ly_do: return ly_do
        self.log(f"Đọc lại Studio: {' / '.join(chu.split())} | video {m[1]} | kênh {vd['channelId']} | "
                 f"lịch {hen:%Y-%m-%d %H:%M} (giờ VN), {vd['scheduledPublishingDetails']['scheduledPublishings'][0]['status']} | nội dung tổng hợp = Có")
        return None

    def doc_trang_video(self, p, ma, channel_id):
        """Mở trang video (chỉ đọc), trả (dữ liệu Studio, chữ ô Chế độ hiển thị, lý do nếu không có dữ liệu)."""
        # Thử mở bằng địa chỉ trước (?c= và authuser); không được thì mới chuyển kênh bằng menu (bên dưới).
        vd, chu, loi = None, "", "không có dữ liệu video"
        vd, chu, loi = self._doc_trang_video(p, ma, channel_id, vd, chu, loi)
        if not vd:
            # 20/11/2026: kênh thương hiệu không mở được bằng ?c=/authuser khi Chrome đang ở kênh khác.
            # Chuyển kênh như lúc đăng (menu Chuyển đổi tài khoản) rồi đọc lại một lần. Chỉ chuyển kênh, không lưu gì.
            try:
                self.tim_tai_khoan(p, channel_id)
                vd, chu, loi = self._doc_trang_video(p, ma, channel_id, vd, chu, loi, chi_url_tron=True)
            except Exception as e:
                loi = f"{loi}; chuyển kênh lỗi: {str(e)[:80]}"
        return vd, chu, loi

    def _doc_trang_video(self, p, ma, channel_id, vd, chu, loi, chi_url_tron=False):
        cac_hau_to = [""] if chi_url_tron else ["", f"?c={channel_id}"] + [f"?c={channel_id}&authuser={n}" for n in range(6)]
        for hau_to in cac_hau_to:
            ve = []
            nghe = lambda r, ve=ve: ve.append(r) if "/creator/get_creator_videos" in r.url else None
            p.on("response", nghe)
            try:
                p.goto(f"https://studio.youtube.com/video/{ma}/edit{hau_to}", wait_until="domcontentloaded", timeout=90000)
                p.wait_for_timeout(6000)
                for r in ve:
                    try:
                        moi = next((v for v in r.json().get("videos", []) if v.get("videoId") == ma), None)
                        if moi: vd = {**(vd or {}), **moi}   # 22/12/2026: Studio trả nhiều lần, bản sau có khi thiếu trường: gộp, đừng đè mất
                    except Exception:
                        continue
                if vd:
                    chu = p.locator("ytcp-video-metadata-visibility").first.inner_text(timeout=15000)
                    break
            except Exception as e:
                loi = f"không đọc được trang video: {str(e)[:80]}"
            finally:
                p.remove_listener("response", nghe)
        return vd, chu, loi

    def xac_nhan_da_tai(self, link, channel_id, so_lan=3, nghi=60000):
        """Đọc Studio ở tab mới, chỉ True khi đúng video, đúng kênh, có độ dài hoặc đã xử lý xong. Không bấm gì. Đọc lỗi thì False, không báo xong."""
        m = re.search(r"(?:youtu\.be/|v=|shorts/)([\w-]{6,})", link or "")
        if not m:
            self.log("⚠ Không có link video để đọc lại.")
            return False
        q = self.ctx.new_page()
        try:
            for lan in range(so_lan):
                if lan: q.wait_for_timeout(nghi)
                vd, _, _ = self.doc_trang_video(q, m[1], channel_id)
                if vd and vd.get("channelId") == channel_id and da_tai_xong(vd):
                    self.log(f"Đọc lại Studio: video {m[1]}, {vd.get('status')}, dài {vd.get('lengthSeconds')} giây")
                    return True
            return False
        except Exception as e:
            self.log(f"⚠ Chưa đọc lại được Studio: {str(e)[:100]}")
            return False
        finally:
            q.close()

    def doc_tong_hop(self, p):
        """Đọc ô Nội dung tổng hợp trên trang video. Trả lý do nếu không phải Có hoặc không đọc được; None nếu đúng."""
        co = p.locator('tp-yt-paper-radio-button[name="VIDEO_HAS_ALTERED_CONTENT_YES"]').first
        try:
            if not co.count() or not co.is_visible():   # nằm trong mục Hiện thêm: mở ra để đọc, không chọn gì
                nut = p.locator("ytcp-video-metadata-editor #toggle-button, #toggle-button").first
                nut.scroll_into_view_if_needed(timeout=8000); nut.click(timeout=8000); p.wait_for_timeout(1200)
            gia_tri = co.get_attribute("aria-checked", timeout=8000)
        except Exception as e:
            return f"không đọc được ô nội dung tổng hợp: {str(e)[:80]}"
        return None if gia_tri == "true" else f"nội dung tổng hợp không phải Có (aria-checked = {gia_tri})"

    def chi_doc_lai(self, thu_muc, channel_id):
        """Tập đã bấm Lên lịch: đọc lại ở tab mới rồi cập nhật che_do, giữ bản cũ của file. Không mở hộp thoại, không chọn gì, không lưu."""
        f = Path(thu_muc, "_lam_viec", DA_DANG)
        ghi = json.loads(f.read_text(encoding="utf-8"))   # không có file thì báo lỗi: tập này chưa bấm Lên lịch
        if ghi.get("kenh") != channel_id:
            raise ValueError(f"File dấu ghi kênh {ghi.get('kenh')}, không phải {channel_id}.")
        self.mo()
        if not ghi.get("hen_gio"):   # tập Riêng tư: chỉ kiểm đã tải và xử lý xong
            if not self.xac_nhan_da_tai(ghi.get("link"), channel_id, so_lan=1):
                raise RuntimeError("CHƯA xác nhận được: Studio chưa có độ dài của video. Không đổi file. Không có gì được chọn hay lưu.")
            if ghi.get("che_do") == RIENG_TU_CHO_XU_LY:
                shutil.copy2(f, f.with_name(f"da_dang_youtube_cu_{dt.datetime.now():%Y%m%d_%H%M%S}.json"))
                ghi.update(che_do=RIENG_TU_XONG, doc_lai_luc=f"{dt.datetime.now():%Y-%m-%d %H:%M}")
                f.write_text(json.dumps(ghi, ensure_ascii=False, indent=2), encoding="utf-8")
            self.log(f"✅ Đã xác nhận trên Studio: đã tải và xử lý. che_do = {ghi.get('che_do')}")
            return ghi
        hen = doc_hen_gio(ghi.get("hen_gio"))
        p = self.ctx.new_page()
        try:
            ly_do = self.doc_lai_lich(p, ghi.get("link"), channel_id, hen)
        finally:
            p.close()
        if ly_do == DANG_XU_LY:
            if ghi.get("che_do") == LICH_CHUA_XAC_NHAN:
                shutil.copy2(f, f.with_name(f"da_dang_youtube_cu_{dt.datetime.now():%Y%m%d_%H%M%S}.json"))
                ghi["che_do"] = LICH_CHO_XU_LY
                f.write_text(json.dumps(ghi, ensure_ascii=False, indent=2), encoding="utf-8")
            self.log(f"⏳ {LICH_CHO_XU_LY}: lịch đúng, video chưa xử lý xong. che_do = {ghi.get('che_do')}. Chạy lại --doc-lai-lich sau.")
            return ghi
        if ly_do:
            raise RuntimeError(f"CHƯA xác nhận được ({ly_do}). Không đổi file. Không có gì được chọn hay lưu.")
        if ghi.get("che_do") != LICH_DA_XONG:
            shutil.copy2(f, f.with_name(f"da_dang_youtube_cu_{dt.datetime.now():%Y%m%d_%H%M%S}.json"))
            ghi.update(che_do=LICH_DA_XONG, doc_lai_luc=f"{dt.datetime.now():%Y-%m-%d %H:%M}")
            f.write_text(json.dumps(ghi, ensure_ascii=False, indent=2), encoding="utf-8")
        self.log(f"✅ Đã xác nhận trên Studio: {LICH_DA_XONG} {hen:%Y-%m-%d %H:%M}. che_do = {ghi['che_do']}")
        return ghi

    def tim_tai_khoan(self, p, channel_id):
        """3 tài khoản Google, 4 kênh: Studio chỉ mở được kênh khi đúng tài khoản/kênh đang chọn.
        Hai cách cho mỗi tài khoản số au (thứ tự đăng nhập):
          "au"  : studio.youtube.com/channel/<ID>?authuser=au  (kênh chính của tài khoản)
          "rau" : vào trang chủ studio.youtube.com/?authuser=au, Studio tự chọn kênh mặc định (kênh thương hiệu như
                  có kênh chỉ mở được kiểu này) → sau đó dùng URL không có authuser.
        Nhớ cách đúng vào DATA/tai_khoan.json. Trả về giá trị authuser để ghép URL ("" = không ghép)."""
        f = DATA / "tai_khoan.json"
        try: nho = json.loads(f.read_text(encoding="utf-8"))
        except Exception: nho = {}
        cach = [f"{a}" for a in range(6)] + [f"r{a}" for a in range(6)]
        if str(nho.get(channel_id, "")) in cach: cach.remove(str(nho[channel_id])); cach.insert(0, str(nho[channel_id]))
        self.log("Mở YouTube Studio, tìm đúng tài khoản của kênh…")
        # Cách chắc nhất: menu ảnh đại diện → Chuyển đổi tài khoản → bấm đúng tên kênh (như người bấm tay).
        ten_kenh = next((v["ten"] for v in doc_kenh().values() if v.get("channel_id") == channel_id), "")
        for lan in range(3 if ten_kenh else 0):   # 22/12/2026: trang chậm hoặc Studio tự chuyển trang thì thử lại, đừng báo nhầm 'chưa đăng nhập'
            try:
                p.goto("https://studio.youtube.com/", wait_until="domcontentloaded", timeout=90000)  # đóng hộp thoại cũ nếu còn
                self.cho_dang_nhap(p, "https://studio.youtube.com/")
                p.locator("#avatar-btn").first.click(timeout=45000); p.wait_for_timeout(1500)
                p.get_by_text("Chuyển đổi tài khoản").or_(p.get_by_text("Switch account")).first.click(timeout=20000)
                p.wait_for_timeout(2000)
                p.get_by_text(ten_kenh, exact=True).last.click(timeout=20000)
                for _ in range(20):
                    p.wait_for_timeout(1000)
                    if channel_id in p.url: break
                p.goto(f"https://studio.youtube.com/channel/{channel_id}", wait_until="domcontentloaded", timeout=90000)
                ten = p.locator("#entity-name").first.inner_text(timeout=30000).strip()
                if channel_id in p.url:
                    self.log(f"✓ Kênh: {ten} (chuyển bằng menu)")
                    return ""
            except Exception as e:
                self.log(f"… chuyển bằng menu chưa được, lần {lan + 1} ({str(e)[:80]})"); p.wait_for_timeout(6000)
        for c in cach:
            goc = c.startswith("r"); au = int(c.lstrip("r"))
            url = f"https://studio.youtube.com/?authuser={au}" if goc else f"https://studio.youtube.com/channel/{channel_id}?authuser={au}"
            try:
                p.goto(url, wait_until="domcontentloaded", timeout=90000)
            except Exception:   # Studio tự chuyển trang chen ngang
                p.wait_for_timeout(4000); continue
            self.cho_dang_nhap(p, url)
            try:
                ten = p.locator("#entity-name").first.inner_text(timeout=12000).strip()
            except Exception:
                continue
            p.wait_for_timeout(1500)
            if channel_id in p.url:
                nho[channel_id] = c
                f.write_text(json.dumps(nho, indent=2), encoding="utf-8")
                self.log(f"✓ Kênh: {ten} (tài khoản thứ {au + 1}{', kênh mặc định' if goc else ''})")
                return "" if goc else au
        raise RuntimeError("Không tài khoản nào đang đăng nhập mở được kênh này. Bấm 'Mở Chrome / đăng nhập', "
                           "thêm tài khoản sở hữu kênh (ảnh đại diện → Thêm tài khoản), đóng Chrome rồi Đăng lại.")

    tu_qc = False

    def chon_kiem_tien(self, p):
        (self.bat_kiem_tien if self.tu_qc else self.tat_kiem_tien)(p)

    def tat_kiem_tien(self, p):
        """Kênh đã bật kiếm tiền: bước Kiếm tiền bắt chọn quảng cáo cho từng video.
        Chọn TẮT (mặc định): mở ô chọn → Tắt (radio name=OFF) → Xong. Bước khác thì bỏ qua.
        Kênh chưa bật kiếm tiền không có bước này: không thấy ô thì về luôn, không báo lỗi."""
        try:
            o = p.locator("ytcp-video-monetization ytcp-icon-button, ytcp-video-monetization #child-input, ytcp-video-monetization").first
            if not o.count() or not o.is_visible(): return
            chu = p.locator("ytcp-video-monetization").first.inner_text(timeout=3000)
            if not re.search(r"(?m)^\s*(Chọn|Select)\s*$", chu): return   # đã chọn (Đang tắt/Bật) → không đụng
            if p.locator('tp-yt-paper-radio-button[name="OFF"]').first.is_visible() is False:
                o.click(timeout=5000); p.wait_for_timeout(1200)
            tat = p.locator('tp-yt-paper-radio-button[name="OFF"]').first
            if not tat.is_visible(): return
            tat.click(); p.wait_for_timeout(500)
            luu = p.locator("ytcp-video-monetization-edit-dialog #save-button").first
            if luu.get_attribute("aria-disabled") == "true" or luu.get_attribute("disabled") is not None:
                p.keyboard.press("Escape")   # đã Tắt sẵn → nút Xong mờ, chỉ cần đóng hộp chọn
            else:
                luu.click(timeout=5000)
            p.wait_for_timeout(1500)
            self.log("✓ Kiếm tiền: Tắt quảng cáo")
        except Exception as e:
            self.log(f"⚠ Bước Kiếm tiền: {str(e)[:100]}")

    def bat_kiem_tien(self, p):
        """kenh.json "tu_bat_quang_cao": true: kênh đã bật kiếm tiền → chọn BẬT quảng cáo. Studio bắt khai bảng
        "Tell us what's in your video": chọn "None of the above" và chỉ Gửi khi Studio chấm "Safe for ads"
        (nội dung kênh theo luật không tục, không bạo lực). Có trục trặc gì thì đóng hộp, quay về TẮT như cũ và báo
        để tự bật trong Studio. Kênh không có bước Kiếm tiền thì về luôn."""
        try:
            o = p.locator("ytcp-video-monetization ytcp-icon-button, ytcp-video-monetization #child-input, ytcp-video-monetization").first
            if not o.count() or not o.is_visible(): return
            chu = p.locator("ytcp-video-monetization").first.inner_text(timeout=3000)
            if not re.search(r"(?m)^\s*(Chọn|Select)\s*$", chu): return   # đã chọn rồi → không đụng
            bat = p.locator('tp-yt-paper-radio-button[name="ON"]').first
            if not bat.is_visible():
                o.click(timeout=5000); p.wait_for_timeout(1200)
            bat.click(timeout=5000); p.wait_for_timeout(600)
            p.locator("ytcp-video-monetization-edit-dialog #save-button").first.click(timeout=5000)   # Next / Tiếp
            p.wait_for_timeout(3000)
            hop = p.get_by_role("dialog").filter(has_text=re.compile(r"Tell us what's in your video|Thông tin về video")).last
            if hop.count():
                n = hop.get_by_text(re.compile(r"^\s*(None of the above|Không chứa nội dung nào ở trên)\s*$")).first
                n.scroll_into_view_if_needed(timeout=5000); n.click(timeout=5000); p.wait_for_timeout(1500)
                if not re.search(r"Safe for ads|An toàn cho quảng cáo", hop.inner_text(timeout=5000)):
                    raise RuntimeError("Studio không chấm 'An toàn cho quảng cáo', không gửi")
                hop.get_by_role("button", name=re.compile(r"^\s*(Submit|Gửi)\s*$")).first.click(timeout=5000)
                p.wait_for_timeout(3000)
            chu = p.locator("ytcp-video-monetization").first.inner_text(timeout=5000)
            if re.search(r"(?m)^\s*(Chọn|Select|Off|Đang tắt)\s*$", chu):
                raise RuntimeError(f"ô Kiếm tiền vẫn ghi '{chu.strip()[:40]}'")
            self.log("✓ Kiếm tiền: Bật quảng cáo (tự đánh giá: không có mục nào, An toàn cho quảng cáo)")
        except Exception as e:
            self.log(f"⚠ Chưa bật được quảng cáo ({str(e)[:100]}). Để TẮT, tự bật trong Studio sau.")
            try:   # đóng hộp tự đánh giá bằng Hủy (không Esc bừa: Esc có thể đụng hộp thoại tải lên)
                huy = p.get_by_role("dialog").filter(has_text=re.compile(r"Tell us what's in your video|Thông tin về video")).last
                if huy.count() and huy.is_visible():
                    huy.get_by_role("button", name=re.compile(r"^\s*(Cancel|Hủy)\s*$")).first.click(timeout=5000)
                    p.wait_for_timeout(1500)
            except Exception: pass
            self.tat_kiem_tien(p)

    def danh_gia_quang_cao(self, p):
        """Bước "Mức độ phù hợp để chạy quảng cáo" (workflow-step CONTENT_RATINGS, Studio tách thành bước riêng 19/11/2026):
        tích "Không chứa nội dung nào ở trên", chỉ Gửi khi Studio chấm phù hợp/an toàn cho quảng cáo. Không đúng thì dừng,
        chưa gửi (gửi rồi không sửa được). Chỉ chạy khi kenh.json "tu_bat_quang_cao": true."""
        d = p.locator('ytcp-uploads-dialog[workflow-step="CONTENT_RATINGS"]').first
        if not d.count(): return
        if re.search(r"questionnaire is locked|bảng câu hỏi.{0,40}(đã bị )?khóa", d.inner_text(timeout=8000), re.I):
            return   # 30/11/2026: đã gửi đánh giá từ lần trước, bảng khóa; bấm vào bảng sẽ bị chặn → để nút Tiếp tự đi
        nut_gui = d.get_by_role("button", name=re.compile(r"Gửi thông tin đánh giá|Submit rating", re.I)).first
        if not nut_gui.count() or not nut_gui.is_visible():
            return   # đã gửi rồi (bản nháp mở lại) → để nút Tiếp tự đi
        n = d.get_by_text(re.compile(r"^\s*(Không chứa nội dung nào ở trên|None of the above)\s*$")).first
        n.scroll_into_view_if_needed(timeout=8000); n.click(timeout=8000); p.wait_for_timeout(2000)
        chu = d.inner_text(timeout=8000)
        i = max(chu.find("Nhìn chung"), chu.find("Overall"))
        doan = chu[i:i + 300] if i >= 0 else chu[-600:]
        if (not re.search(r"An toàn|Phù hợp|Safe for ads|Suitable", doan, re.I)
                or re.search(r"Không phù hợp|Hạn chế|Giới hạn|Not suitable|Limited", doan, re.I)):
            raise RuntimeError(f"Studio chưa chấm an toàn cho quảng cáo ({doan[:120]!r}). Chưa gửi tự đánh giá.")
        nut_gui.click(timeout=8000); p.wait_for_timeout(4000)
        self.log("✓ Tự đánh giá quảng cáo: Không chứa nội dung nào ở trên (đã gửi)")

    def dat_file(self, p, sel, path):
        """Gắn file vào ô chọn file bằng lệnh Chrome DOM.setFileInputFiles: Chrome tự đọc file trên máy.
        (set_input_files của Playwright khi nối qua CDP không gửi được file > 50 MB.)"""
        js = ("(()=>{const q=(r,s)=>{let e=r.querySelector(s);if(e)return e;for(const n of r.querySelectorAll('*'))"
              "if(n.shadowRoot){e=q(n.shadowRoot,s);if(e)return e}return null};return q(document," + json.dumps(sel) + ")})()")
        cdp = p.context.new_cdp_session(p)
        try:
            r = cdp.send("Runtime.evaluate", {"expression": js})
            oid = r.get("result", {}).get("objectId")
            if not oid: raise RuntimeError(f"Không thấy ô chọn file {sel}")
            cdp.send("DOM.setFileInputFiles", {"files": [str(Path(path).resolve())], "objectId": oid})
        finally:
            cdp.detach()

    def go_vao(self, p, o, text):
        o.click(); p.keyboard.press("Control+A"); p.keyboard.press("Delete")
        for i, line in enumerate(text.split("\n")):
            if i: p.keyboard.press("Enter")
            if line: p.keyboard.insert_text(line)

    def bam(self, p, sel, ten, bat_buoc=False):
        try:
            o = p.locator(sel).first
            o.scroll_into_view_if_needed(timeout=8000); o.click(timeout=8000)
            self.log(f"✓ {ten}")
        except Exception:
            if bat_buoc: raise RuntimeError(f"Không bấm được: {ten}. Giao diện Studio có thể đã đổi.")
            self.log(f"⚠ Không bấm được: {ten} (tự chọn trong Studio)")

    def cho_tai_xong(self, p):
        """Chờ video gửi lên xong mới bấm Lưu (đóng Chrome giữa chừng là mất). Nhãn lạ thì chờ tiếp, không coi là xong.
        Luôn ghi nhãn lúc thoát vào log."""
        het, cu, thay_so, moc = time.time() + 3 * 3600, "", False, time.time()
        while time.time() < het:
            try:
                nhan = p.locator("ytcp-video-upload-progress .progress-label").first.inner_text(timeout=3000).strip()
            except Exception:
                nhan = ""
            if nhan != cu:
                if nhan: self.log(f"… {nhan}")
                cu, moc = nhan, time.time()
            loai = phan_loai_nhan(nhan)
            if loai == "xong":
                self.log(f"Nhãn lúc thoát: '{nhan}'")
                return
            if loai == "dang_tai":
                thay_so = True
            elif thay_so and time.time() - moc >= GIAY_HET_SO:
                self.log(f"Nhãn lúc thoát: '{nhan}' (đã hết số %, giữ nguyên {GIAY_HET_SO} giây, coi là tải xong)")
                return
            elif not thay_so and time.time() - moc >= GIAY_NHAN_LA:
                raise RuntimeError(f"Không nhận ra nhãn tiến độ '{nhan}' sau {GIAY_NHAN_LA // 60} phút. Chưa bấm Lưu; video vẫn là bản nháp, xem Chrome của app.")
            p.wait_for_timeout(5000)
        raise RuntimeError("Quá 3 giờ video vẫn chưa gửi xong.")


# ───────────────────────── cửa sổ ─────────────────────────
def chay_giao_dien():
    import tkinter as tk
    from tkinter import ttk, messagebox

    kenh = doc_kenh()
    root = tk.Tk(); root.title("Đăng YouTube tự động"); root.geometry("980x680")
    try: root.iconbitmap(str(GOC_APP / "icon.ico"))
    except Exception: pass
    viec, tin = queue.Queue(), queue.Queue()
    log = lambda s: tin.put(s)
    taps = []

    top = ttk.Frame(root, padding=8); top.pack(fill="x")
    ttk.Label(top, text="Chọn tập trong kho → Đăng. Mọi kênh: HẸN GIỜ công khai, không đăng ngay.").pack(anchor="w")
    lb = tk.Listbox(root, height=16, font=("Segoe UI", 10), exportselection=False); lb.pack(fill="both", expand=True, padx=8)
    hang = ttk.Frame(root, padding=8); hang.pack(fill="x")
    ttk.Label(hang, text="Kênh:").pack(side="left")
    chon_kenh = ttk.Combobox(hang, state="readonly", width=34, values=[f"{k} · {v['ten']}" for k, v in kenh.items()])
    chon_kenh.pack(side="left", padx=4)
    chi_dien = tk.BooleanVar(value=False)
    ttk.Checkbutton(hang, text="Chỉ điền, để mình tự bấm Lưu", variable=chi_dien).pack(side="left", padx=10)
    ttk.Button(hang, text="Mở Chrome / đăng nhập", command=lambda: viec.put(("mo", None))).pack(side="right")
    nut_dang = ttk.Button(hang, text="▶ Đăng tập đã chọn")
    nut_dang.pack(side="right", padx=6)
    ttk.Button(hang, text="↻ Làm mới", command=lambda: nap()).pack(side="right")
    hang_gio = ttk.Frame(root, padding=(8, 0)); hang_gio.pack(fill="x")
    ttk.Label(hang_gio, text="Hẹn giờ công khai, dạng YYYY-MM-DD HH:MM:").pack(side="left")
    o_gio = ttk.Entry(hang_gio, width=20, state="disabled"); o_gio.pack(side="left", padx=6)
    nk = tk.Text(root, height=10, font=("Consolas", 10), bg="#101827", fg="#e7edf6"); nk.pack(fill="x", padx=8, pady=(0, 8))

    def nap():
        taps[:] = danh_sach_tap(); lb.delete(0, "end")
        for d in taps:
            try: td = du_lieu_tap(d)["tieu_de"]
            except Exception as e: td = f"(⚠ {e})"
            dd = da_dang(d)
            lb.insert("end", f"{'✅ ĐÃ ĐĂNG  ' if dd else ''}{d.parent.name} / {d.name} — {td}")

    def khi_chon(_=None):
        s = lb.curselection()
        if not s: return
        m = ma_kenh_cua(taps[s[0]])
        chon_kenh.set("")
        for i, k in enumerate(kenh):
            if k == m: chon_kenh.current(i)
        doi_kenh()
        nhap = doc_ban_nhap(taps[s[0]])
        if nhap and nhap.get("hen_gio") and m in KENH_HEN_GIO:   # đã có bản nháp: hiện đúng giờ đã lưu
            o_gio.delete(0, "end"); o_gio.insert(0, nhap["hen_gio"])

    def doi_kenh(_=None):
        """Mở ô giờ và điền sẵn giờ trống gợi ý."""
        k = chon_kenh.get().split(" · ")[0]
        o_gio.config(state="normal"); o_gio.delete(0, "end")
        if k in KENH_HEN_GIO and kenh[k].get("channel_id"):
            try: o_gio.insert(0, f"{de_xuat_gio(kenh[k]['channel_id']):%Y-%m-%d %H:%M}")
            except Exception: pass
        else:
            o_gio.config(state="disabled")

    def bam_dang():
        s = lb.curselection()
        if not s: return messagebox.showinfo("Đăng YouTube", "Chọn một tập trước.")
        d = taps[s[0]]
        if not chon_kenh.get(): return messagebox.showinfo("Đăng YouTube", "Chọn kênh sẽ đăng (Shorts phải chọn tay).")
        k = chon_kenh.get().split(" · ")[0]
        cid = kenh[k]["channel_id"]
        if not cid: return messagebox.showinfo("Đăng YouTube", f"Chưa có mã kênh {k} trong kenh.json.")
        if da_dang(d) and k in KENH_RIENG_TU and not messagebox.askyesno("Đăng YouTube", "Tập này đã đăng rồi. Đăng thêm một bản nữa?"): return
        try:
            tap = du_lieu_tap(d)
            if k in KENH_HEN_GIO:
                tap["hen_gio"] = doc_hen_gio(o_gio.get())
                if doc_ban_nhap(d): tap["dung_ban_nhap"] = True   # dùng tiếp bản nháp, không tải lần hai
            kiem_luat(cid, tap)   # báo lỗi luật ngay, trước khi mở Studio
        except Exception as e: return messagebox.showerror("Đăng YouTube", str(e))
        hoi = (f"HẸN GIỜ CÔNG KHAI lúc {tap['hen_gio']:%Y-%m-%d %H:%M}" if k in KENH_HEN_GIO else "RIÊNG TƯ")
        if tap.get("dung_ban_nhap"): hoi += ", dùng bản nháp đã có, không tải lại"
        if not messagebox.askyesno("Đăng YouTube", f"Đăng lên kênh {kenh[k]['ten']} ({hoi})?\n\n{tap['tieu_de']}"): return
        viec.put(("dang", (tap, cid, chi_dien.get())))

    nut_dang.config(command=bam_dang); lb.bind("<<ListboxSelect>>", khi_chon); chon_kenh.bind("<<ComboboxSelected>>", doi_kenh)

    def tho():
        st = Studio(log)
        while True:
            lenh, arg = viec.get()
            try:
                if lenh == "mo": st.mo_dang_nhap()
                elif lenh == "dang":
                    tap, cid, cd = arg
                    kq = st.dang(tap, cid, cd)
                    if kq["da_luu"]:
                        if tap["ghim"]: log("Nhớ: khi công khai, đăng và ghim bình luận: " + tap["ghim"][:200])
                    tin.put(("NAP",))
            except Exception as e:
                log(f"❌ {e}")

    threading.Thread(target=tho, daemon=True).start()

    def bom():
        while not tin.empty():
            m = tin.get()
            if m == ("NAP",): nap(); continue
            nk.insert("end", f"{dt.datetime.now():%H:%M:%S} {m}\n"); nk.see("end")
        root.after(300, bom)

    nap(); bom(); root.mainloop()


def giu_luot():
    """22/12/2026: hai lượt chạy cùng lúc giành một tab Chrome. Lượt sau chờ lượt trước xong (Windows tự nhả khóa khi tiến trình chết)."""
    import msvcrt
    DATA.mkdir(parents=True, exist_ok=True)
    f, bao = open(DATA / "dang_dong_lenh.lock", "a+b"), False
    while True:
        try:
            f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1); return f
        except OSError:
            if not bao: print("Đang có lượt đăng khác, chờ tới lượt…", flush=True); bao = True
            time.sleep(5)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tap"); ap.add_argument("--kenh"); ap.add_argument("--chi-dien", action="store_true")
    ap.add_argument("--xem-truoc", action="store_true")
    ap.add_argument("--doc-lai-lich", action="store_true", help="chỉ đọc lại lịch của tập đã bấm Lên lịch, không bấm gì")
    ap.add_argument("--xong-ban-nhap", action="store_true", help="dùng bản nháp đã tải, không tải lại")
    ap.add_argument("--hen-gio", help='"YYYY-MM-DD HH:MM"')
    a = ap.parse_args()
    if not a.tap: return chay_giao_dien()
    sys.stdout.reconfigure(encoding="utf-8")
    khoa = None if a.xem_truoc else giu_luot()   # giữ biến tới hết chương trình; kiểm đã đăng/bản nháp SAU khi tới lượt
    tap = du_lieu_tap(a.tap)
    k = a.kenh or ma_kenh_cua(a.tap)
    cid = doc_kenh().get(k, {}).get("channel_id", "")
    if not cid: sys.exit(f"Chưa có mã kênh cho '{k}' (thêm --kenh c<số> hoặc sửa kenh.json).")
    if a.doc_lai_lich:   # đi riêng, không qua đường đăng nào
        try:
            Studio(print).chi_doc_lai(a.tap, cid)
        except (OSError, ValueError, RuntimeError) as e:
            sys.exit(f"KHÔNG XÁC NHẬN: {e}")
        return
    try:
        if a.xong_ban_nhap:
            tap["dung_ban_nhap"] = True
            nhap = doc_ban_nhap(a.tap)
            if not a.hen_gio and nhap and nhap.get("hen_gio"): a.hen_gio = nhap["hen_gio"]
        if a.hen_gio: tap["hen_gio"] = doc_hen_gio(a.hen_gio)
        kiem_luat(cid, tap)   # sai luật thì dừng ở đây: chưa mở Chrome, chưa tải gì
    except ValueError as e:
        sys.exit(f"TỪ CHỐI: {e}")
    if a.xem_truoc:
        print(json.dumps({**tap, "kenh": k, "channel_id": cid}, ensure_ascii=False, indent=2, default=str)); return
    Studio(print).dang(tap, cid, a.chi_dien)
    if a.chi_dien and sys.stdin and sys.stdin.isatty():
        try: input("Xong thì bấm Enter để đóng Chrome…")
        except EOFError: pass


if __name__ == "__main__":
    main()
