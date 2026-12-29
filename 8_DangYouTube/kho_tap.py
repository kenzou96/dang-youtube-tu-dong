r"""Kho tập: <KHO>\_<số>.<Tên kênh>\<tập>\ gồm <tên thư mục tập>.mp4, 2_THUMBNAIL.png, 3_TIEU_DE_MO_TA.txt."""
import os
from pathlib import Path

KHO = Path(os.environ.get("KHO_DU_AN") or Path(__file__).resolve().parent.parent / "kho_video")
VIDEO_CU = "1_VIDEO.mp4"   # tên cũ, vẫn nhận


def ten_video(d):
    """Tên video của tập: <tên thư mục tập>.mp4."""
    return Path(d).name + ".mp4"


def tim_video(d):
    """Video của tập: <tên thư mục>.mp4, hoặc 1_VIDEO.mp4. Có cả hai thì lấy bản mới hơn. Không có thì None."""
    d = Path(d); moi, cu = d / ten_video(d), d / VIDEO_CU
    if moi.is_file() and cu.is_file():
        return cu if cu.stat().st_mtime > moi.stat().st_mtime else moi
    return moi if moi.is_file() else cu if cu.is_file() else None


def cac_tap(kenh):
    """Các thư mục tập trong một thư mục kênh (bỏ thư mục tên bắt đầu bằng "_")."""
    return [d for d in Path(kenh).iterdir() if d.is_dir() and not d.name.startswith("_")]
