# Đăng YouTube tự động

Tự điền YouTube Studio bằng một Chrome riêng (Playwright, không dùng YouTube API): tải video, tiêu đề, mô tả, thẻ, thumbnail, rồi **hẹn giờ công khai**. App không có nút đăng ngay.

## Cài trên máy Windows
1. Cài **Python 3.11+** (python.org, tick "Add python.exe to PATH"), **Google Chrome**, **Git**. Nên có **ffmpeg** (để tự thu nhỏ thumbnail trên 2 MB).
2. `git clone https://github.com/kenzou96/dang-youtube-tu-dong.git`
3. Bấm đúp `CAI_DAT.bat`. Nó tạo `.venv`, thư mục `kho_video` và `8_DangYouTube\kenh.json` (bản mẫu).
4. Sửa `8_DangYouTube\kenh.json`: mỗi kênh một mã `c1`, `c2`… với `ten` và `channel_id` (UC…, ở YouTube Studio > Cài đặt > Kênh > Cài đặt nâng cao).
5. Bấm đúp `8_DangYouTube\chay.bat` → bấm **Mở Chrome / đăng nhập** → đăng nhập Google sở hữu các kênh (chỉ lần đầu).

## Kho video
```
kho_video\
  _1.Ten Kenh 1\          ← thư mục kênh: "_<số>." ứng với mã c<số> trong kenh.json
    tap01_Ten-Tap\        ← một tập
      tap01_Ten-Tap.mp4   ← video, cùng tên thư mục
      2_THUMBNAIL.png     ← ảnh bìa (không bắt buộc)
      3_TIEU_DE_MO_TA.txt
  _0.Shorts\              ← dùng chung, chọn kênh bằng tay khi đăng
```
Đổi chỗ kho: đặt biến môi trường `KHO_DU_AN`. Hồ sơ Chrome nằm ở `_du_lieu\` (đổi bằng `DU_LIEU_DANG_YOUTUBE`).

`3_TIEU_DE_MO_TA.txt` (tên mục VIẾT HOA, có dấu `:`, nội dung ở các dòng dưới):
```
TIÊU ĐỀ:
Tiêu đề video (tối đa 100 ký tự)

MÔ TẢ:
Mô tả video...

THẺ:
thẻ 1, thẻ 2, thẻ 3
#hashtag1 #hashtag2

CHƯƠNG:
00:00 Mở đầu
01:10 Phần 2
02:30 Kết
```
`CHƯƠNG` và hashtag không bắt buộc. Dòng `#...` dưới THẺ được chuyển xuống cuối mô tả.

## Đăng
- Cửa sổ: chọn tập → kênh → giờ hẹn (`YYYY-MM-DD HH:MM`, giờ Việt Nam) → **▶ Đăng tập đã chọn**. Tick "Chỉ điền" để xem lại rồi tự bấm.
- Dòng lệnh (trong `8_DangYouTube`):
  `..\.venv\Scripts\python.exe dang_youtube.py --tap "<thư mục tập>" --hen-gio "2027-01-05 18:00" [--xem-truoc] [--chi-dien]`
- App luôn chọn "Không dành cho trẻ em" và "Nội dung thay đổi/tổng hợp = Có" (nhãn nội dung AI). Kênh không làm video AI thì sửa trong `dang_youtube.py`.
- Kênh đã bật kiếm tiền: mặc định TẮT quảng cáo. `"tu_bat_quang_cao": true` trong `kenh.json` thì tự bật và tự khai "Không chứa nội dung nào ở trên" — chỉ bật khi video thật sự như vậy.
- Đã đăng → `<tập>\_lam_viec\da_dang_youtube.json`, app không đăng trùng.
- Studio để tiếng Việt hoặc tiếng Anh.

Không đưa `_du_lieu\`, `kenh.json`, cookie, mật khẩu lên GitHub (đã có `.gitignore`).
