"""
pi_camera.py — 讓 OpenCV 程式也能讀「排線式 Pi Camera」（例如 OV5647）

用法（只要改 vision_ai.py 兩行）：
    from pi_camera import open_camera
    cap = open_camera(0)          # 取代原本的 cv2.VideoCapture(0)

    ok, frame = cap.read()        # 之後用法跟 cv2.VideoCapture 完全一樣
    cap.release()

原理：背景執行系統內建的 rpicam-vid，輸出 MJPEG 串流，再用 OpenCV 解碼成畫面。
跟 Python 版本無關，venv312 也能用。
在 Windows 筆電上（沒有 rpicam-vid）會自動改用 cv2.VideoCapture，B 在筆電測試不受影響。
"""

import shutil
import subprocess
import threading
import time

import cv2
from pi_camera import open_camera
import numpy as np


class PiCamCapture:
    """模仿 cv2.VideoCapture 介面的排線相機讀取器。"""

    def __init__(self, width=640, height=480, fps=15):
        self.width, self.height, self.fps = width, height, fps
        cmd = [
            "rpicam-vid", "-t", "0", "-n",          # 一直錄、不開預覽視窗
            "--codec", "mjpeg",
            "--width", str(width), "--height", str(height),
            "--framerate", str(fps),
            "-o", "-",                               # 輸出到 stdout
        ]
        self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, bufsize=0)
        self._frame = None
        self._lock = threading.Lock()
        self._running = True
        self._thread = threading.Thread(target=self._reader, daemon=True)
        self._thread.start()

    def _reader(self):
        buf = bytearray()
        while self._running:
            chunk = self._proc.stdout.read(65536)
            if not chunk:
                break
            buf += chunk
            # 從串流中切出一張張 JPEG（FFD8 開頭、FFD9 結尾）
            while True:
                start = buf.find(b"\xff\xd8")
                end = buf.find(b"\xff\xd9", start + 2) if start != -1 else -1
                if start == -1 or end == -1:
                    break
                jpg = bytes(buf[start:end + 2])
                del buf[:end + 2]
                img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
                if img is not None:
                    with self._lock:
                        self._frame = img
            if len(buf) > 4_000_000:  # 防止異常資料塞爆記憶體
                del buf[:-500_000]

    def isOpened(self):
        return self._proc.poll() is None

    def read(self):
        """回傳 (成功與否, 畫面)。第一張畫面最多等 5 秒（相機暖機）。"""
        deadline = time.time() + 5
        while time.time() < deadline:
            with self._lock:
                if self._frame is not None:
                    return True, self._frame.copy()
            if not self.isOpened():
                break
            time.sleep(0.02)
        return False, None

    def get(self, prop):
        return {cv2.CAP_PROP_FRAME_WIDTH: self.width,
                cv2.CAP_PROP_FRAME_HEIGHT: self.height,
                cv2.CAP_PROP_FPS: self.fps}.get(prop, 0)

    def set(self, prop, value):
        return False  # 解析度請在 open_camera() 指定

    def release(self):
        self._running = False
        if self.isOpened():
            self._proc.terminate()
            try:
                self._proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._proc.kill()


def open_camera(index=0, width=640, height=480, fps=15):
    """樹莓派上有 rpicam-vid 就用排線相機，否則（筆電）用一般 Webcam。"""
    if shutil.which("rpicam-vid"):
        return PiCamCapture(width, height, fps)
    return cv2.VideoCapture(index)


if __name__ == "__main__":
    cap = open_camera()
    ok, frame = cap.read()
    print("拍照成功，已存成 test_cam.jpg" if ok else "讀不到畫面")
    if ok:
        cv2.imwrite("test_cam.jpg", frame)
    cap.release()
