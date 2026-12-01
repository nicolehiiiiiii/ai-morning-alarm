import os
import time
import urllib.request
import cv2
import mediapipe as mp
from mediapipe.tasks import python
from mediapipe.tasks.python import vision
from ultralytics import YOLO

# ==========================================
# 模型路徑與自動下載設定
# ==========================================
os.makedirs("assets", exist_ok=True)
POSE_MODEL_PATH = os.path.join("assets", "pose_landmarker_lite.task")
POSE_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/"
    "pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task"
)

if not os.path.exists(POSE_MODEL_PATH):
    print("正在下載 MediaPipe Pose 模型至 assets/ ...")
    urllib.request.urlretrieve(POSE_MODEL_URL, POSE_MODEL_PATH)

# 載入輕量化 YOLOv8n 模型
yolo_model = YOLO("assets/yolov8n.pt")


# MediaPipe 33 個骨架關鍵點索引與連線定義
LEFT_SHOULDER, RIGHT_SHOULDER = 11, 12
LEFT_WRIST, RIGHT_WRIST = 15, 16
POSE_CONNECTIONS = [
    (11, 12), (11, 13), (13, 15), (12, 14), (14, 16),
    (11, 23), (12, 24), (23, 24),
]


def _draw_skeleton(frame, landmarks) -> None:
    """在畫面上繪製上半身關鍵點與連線"""
    h, w, _ = frame.shape
    points = {}
    for idx in {11, 12, 13, 14, 15, 16, 23, 24}:
        lm = landmarks[idx]
        if lm.visibility >= 0.5:
            px, py = int(lm.x * w), int(lm.y * h)
            points[idx] = (px, py)
            cv2.circle(frame, (px, py), 5, (0, 255, 255), -1)

    for start_idx, end_idx in POSE_CONNECTIONS:
        if start_idx in points and end_idx in points:
            cv2.line(frame, points[start_idx], points[end_idx], (255, 255, 0), 2)


def _check_hands_up(landmarks) -> bool:
    """
    判斷雙手是否高舉過頭：
    在影像座標系中，畫面越上方 Y 值越小。
    當雙手手腕 Y 座標 < 雙肩 Y 座標，代表雙手舉高過肩。
    """
    l_sh = landmarks[LEFT_SHOULDER]
    r_sh = landmarks[RIGHT_SHOULDER]
    l_wr = landmarks[LEFT_WRIST]
    r_wr = landmarks[RIGHT_WRIST]

    if (
        l_wr.visibility < 0.5
        or r_wr.visibility < 0.5
        or l_sh.visibility < 0.5
        or r_sh.visibility < 0.5
    ):
        return False

    return (l_wr.y < l_sh.y) and (r_wr.y < r_sh.y)


def _run_pose_challenge(cap, target: str, hold_seconds: float = 3.0) -> bool:
    """模態 A：肢體伸展辨識（維持指定姿勢 3 秒）"""
    base_options = python.BaseOptions(model_asset_path=POSE_MODEL_PATH)
    options = vision.PoseLandmarkerOptions(
        base_options=base_options,
        running_mode=vision.RunningMode.VIDEO,
        min_pose_detection_confidence=0.5,
        min_tracking_confidence=0.5,
    )

    start_hold_time = None
    start_ts_ms = int(time.time() * 1000)

    with vision.PoseLandmarker.create_from_options(options) as landmarker:
        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                continue

            frame = cv2.flip(frame, 1)
            clean_frame = frame.copy()

            rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
            timestamp_ms = int(time.time() * 1000) - start_ts_ms

            result = landmarker.detect_for_video(mp_image, timestamp_ms)

            is_matched = False
            if result.pose_landmarks:
                landmarks = result.pose_landmarks[0]
                _draw_skeleton(frame, landmarks)
                if target == "hands_up":
                    is_matched = _check_hands_up(landmarks)

            if is_matched:
                if start_hold_time is None:
                    start_hold_time = time.time()
                elapsed = time.time() - start_hold_time
                remaining = max(0.0, hold_seconds - elapsed)

                cv2.putText(
                    frame,
                    f"HOLD POSE! {remaining:.1f}s",
                    (20, 50),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    1.1,
                    (0, 255, 0),
                    3,
                )

                if elapsed >= hold_seconds:
                    cv2.imwrite("wakeup.jpg", clean_frame)
                    return True
            else:
                start_hold_time = None
                cv2.putText(
                    frame,
                    f"TASK: {target} (Raise both hands)",
                    (20, 50),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.8,
                    (0, 0, 255),
                    2,
                )

            cv2.imshow("AI Morning Alarm - Vision Unlock", frame)
            if cv2.waitKey(1) & 0xFF == 27:
                break

    return False


def _run_object_challenge(
    cap, target: str, hold_seconds: float = 2.0, conf_threshold: float = 0.5
) -> bool:
    """模態 B：日常物品尋寶辨識（目標物品穩定維持 2 秒）"""
    start_hold_time = None

    while cap.isOpened():
        ret, frame = cap.read()
        if not ret:
            continue

        clean_frame = frame.copy()
        results = yolo_model(frame, verbose=False)

        detected = False
        for r in results:
            for box in r.boxes:
                cls_id = int(box.cls[0])
                label = yolo_model.names[cls_id]
                conf = float(box.conf[0])

                if label == target and conf >= conf_threshold:
                    detected = True
                    x1, y1, x2, y2 = map(int, box.xyxy[0])
                    cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 255, 0), 2)
                    cv2.putText(
                        frame,
                        f"{label} {conf:.2f}",
                        (x1, max(20, y1 - 10)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.7,
                        (0, 255, 0),
                        2,
                    )

        if detected:
            if start_hold_time is None:
                start_hold_time = time.time()
            elapsed = time.time() - start_hold_time
            remaining = max(0.0, hold_seconds - elapsed)

            cv2.putText(
                frame,
                f"FOUND {target.upper()}! {remaining:.1f}s",
                (20, 50),
                cv2.FONT_HERSHEY_SIMPLEX,
                1.0,
                (0, 255, 0),
                3,
            )

            if elapsed >= hold_seconds:
                cv2.imwrite("wakeup.jpg", clean_frame)
                return True
        else:
            start_hold_time = None
            cv2.putText(
                frame,
                f"FIND OBJECT: {target}",
                (20, 50),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.9,
                (0, 165, 255),
                2,
            )

        cv2.imshow("AI Morning Alarm - Vision Unlock", frame)
        if cv2.waitKey(1) & 0xFF == 27:
            break

    return False


def start_challenge(mode: str, target: str) -> bool:
    """
    對外統一入口函式（供 main.py 呼叫）
    :param mode: "pose"（肢體伸展）或 "object"（日常物品尋寶）
    :param target: 動作名稱（如 "hands_up"）或 COCO 物品標籤（如 "cup", "spoon", "toothbrush", "toilet"）
    :return: 通關回傳 True 並自動儲存 wakeup.jpg
    """
    cap = cv2.VideoCapture(0)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

    if not cap.isOpened():
        raise RuntimeError("無法開啟攝影機，請檢查 Webcam 或 Pi Camera 連線。")

    success = False
    try:
        if mode == "pose":
            success = _run_pose_challenge(cap, target, hold_seconds=3.0)
        elif mode == "object":
            success = _run_object_challenge(cap, target, hold_seconds=2.0)
        else:
            raise ValueError(f"不支援的解鎖模式: {mode}")
    finally:
        cap.release()
        cv2.destroyAllWindows()

    return success


# ==========================================
# 成員 B 單機測試區（被 main.py import 時不會執行）
# ==========================================
if __name__ == "__main__":
    print("=== 測試模態 B：日常物品尋寶 2 秒 ===")
    result = start_challenge("object", "cup")   # 也可試 "bottle"、"cell phone"、"toothbrush"
    print(f"任務結果：{result}")

