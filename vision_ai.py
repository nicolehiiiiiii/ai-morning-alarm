import math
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

# 優先載入 assets/ 內的模型，若不存在則自動下載至根目錄
YOLO_PATH = "assets/yolov8n.pt" if os.path.exists("assets/yolov8n.pt") else "yolov8n.pt"
yolo_model = YOLO(YOLO_PATH)

# MediaPipe 33 個骨架關鍵點索引
LEFT_SHOULDER, RIGHT_SHOULDER = 11, 12
LEFT_ELBOW, RIGHT_ELBOW = 13, 14
LEFT_WRIST, RIGHT_WRIST = 15, 16
LEFT_HIP, RIGHT_HIP = 23, 24
LEFT_KNEE, RIGHT_KNEE = 25, 26
LEFT_ANKLE, RIGHT_ANKLE = 27, 28

POSE_CONNECTIONS = [
    (11, 12), (11, 13), (13, 15), (12, 14), (14, 16),  # 手臂與肩膀
    (11, 23), (12, 24), (23, 24),                      # 軀幹
    (23, 25), (25, 27), (24, 26), (26, 28),            # 大腿與小腿
]

# 動作提示對照表
POSE_INSTRUCTIONS = {
    "hands_up": "Raise both hands overhead (Hold 3s)",
    "namaste": "Press palms together at chest (Hold 3s)",
    "arms_crossed": "Cross both arms in front of chest (Hold 3s)",
    "squat": "Do 3 Squats (Full body in frame)",
    "wave_hand": "Raise one hand & Wave left-right 5 times",
}


def _calc_angle(a, b, c) -> float:
    """計算三點夾角（以 b 為頂點，回傳 0~180 度）"""
    radians = math.atan2(c.y - b.y, c.x - b.x) - math.atan2(a.y - b.y, a.x - b.x)
    angle = abs(radians * 180.0 / math.pi)
    return 360.0 - angle if angle > 180.0 else angle


def _calc_distance(a, b) -> float:
    """計算兩關鍵點在歸一化座標上的歐氏距離"""
    return math.hypot(a.x - b.x, a.y - b.y)


def _draw_skeleton(frame, landmarks) -> None:
    """繪製骨架關鍵點與連線"""
    h, w, _ = frame.shape
    points = {}
    for idx in range(11, 29):
        lm = landmarks[idx]
        if lm.visibility >= 0.4:
            px, py = int(lm.x * w), int(lm.y * h)
            points[idx] = (px, py)
            cv2.circle(frame, (px, py), 5, (0, 255, 255), -1)

    for start_idx, end_idx in POSE_CONNECTIONS:
        if start_idx in points and end_idx in points:
            cv2.line(frame, points[start_idx], points[end_idx], (255, 255, 0), 2)


# ==========================================
# 靜態姿勢判斷函式（需維持 3 秒）
# ==========================================
def _check_hands_up(lm) -> bool:
    """1. 雙手高舉過頭：雙手腕 Y 軸高於雙肩"""
    l_sh, r_sh = lm[LEFT_SHOULDER], lm[RIGHT_SHOULDER]
    l_wr, r_wr = lm[LEFT_WRIST], lm[RIGHT_WRIST]
    if min(l_sh.visibility, r_sh.visibility, l_wr.visibility, r_wr.visibility) < 0.5:
        return False
    return (l_wr.y < l_sh.y) and (r_wr.y < r_sh.y)


def _check_namaste(lm) -> bool:
    """2. 雙手合十：雙手腕距離極近（< 肩寬 0.35 倍）且位於胸口高度"""
    l_sh, r_sh = lm[LEFT_SHOULDER], lm[RIGHT_SHOULDER]
    l_wr, r_wr = lm[LEFT_WRIST], lm[RIGHT_WRIST]
    l_hip = lm[LEFT_HIP]
    if min(l_sh.visibility, r_sh.visibility, l_wr.visibility, r_wr.visibility) < 0.5:
        return False

    shoulder_width = max(0.05, _calc_distance(l_sh, r_sh))
    wrist_dist = _calc_distance(l_wr, r_wr)
    avg_wrist_y = (l_wr.y + r_wr.y) / 2

    is_close = wrist_dist < (shoulder_width * 0.35)
    is_chest_height = (l_sh.y - 0.05) < avg_wrist_y < (l_hip.y + 0.05)
    return is_close and is_chest_height


def _check_arms_crossed(lm) -> bool:
    """3. 雙手胸前交叉：左右手腕 X 座標互相越過身體中線，且位於胸前"""
    l_sh, r_sh = lm[LEFT_SHOULDER], lm[RIGHT_SHOULDER]
    l_wr, r_wr = lm[LEFT_WRIST], lm[RIGHT_WRIST]
    if min(l_sh.visibility, r_sh.visibility, l_wr.visibility, r_wr.visibility) < 0.5:
        return False

    sh_diff = l_sh.x - r_sh.x
    wr_diff = l_wr.x - r_wr.x
    is_crossed = (sh_diff * wr_diff) < 0

    avg_wrist_y = (l_wr.y + r_wr.y) / 2
    avg_sh_y = (l_sh.y + r_sh.y) / 2
    is_upper_body = abs(avg_wrist_y - avg_sh_y) < 0.25
    return is_crossed and is_upper_body


# ==========================================
# 模態 A 主迴圈（支援靜態維持 ＆ 動態計次）
# ==========================================
def _run_pose_challenge(cap, target: str) -> bool:
    base_options = python.BaseOptions(model_asset_path=POSE_MODEL_PATH)
    options = vision.PoseLandmarkerOptions(
        base_options=base_options,
        running_mode=vision.RunningMode.VIDEO,
        min_pose_detection_confidence=0.5,
        min_tracking_confidence=0.5,
    )

    # 靜態姿勢狀態變數
    hold_seconds = 3.0
    start_hold_time = None

    # 動態計次狀態變數
    rep_count = 0
    target_reps = 3 if target == "squat" else 5
    stage = "up" if target == "squat" else None  # squat: up/down; wave_hand: left/right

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
            landmarks = result.pose_landmarks[0] if result.pose_landmarks else None

            if landmarks:
                _draw_skeleton(frame, landmarks)

            # ------------------------------------------
            # 分支 1：動態計次類動作（深蹲 3 下 / 手揮動 5 下）
            # ------------------------------------------
            if target in ("squat", "wave_hand"):
                if landmarks:
                    if target == "squat":
                        hip, knee, ankle = landmarks[LEFT_HIP], landmarks[LEFT_KNEE], landmarks[LEFT_ANKLE]
                        if min(hip.visibility, knee.visibility, ankle.visibility) >= 0.5:
                            angle = _calc_angle(hip, knee, ankle)
                            if angle < 105:
                                stage = "down"
                            elif angle > 160 and stage == "down":
                                stage = "up"
                                rep_count += 1

                    elif target == "wave_hand":
                        l_sh, r_sh = landmarks[LEFT_SHOULDER], landmarks[RIGHT_SHOULDER]
                        l_wr, r_wr = landmarks[LEFT_WRIST], landmarks[RIGHT_WRIST]
                        sh_width = max(0.05, _calc_distance(l_sh, r_sh))
                        margin = sh_width * 0.18  # 擺動幅度門檻，避免微小手抖誤判

                        # 自動偵測使用者舉起左手或右手（手腕高於肩膀）
                        active_wr, active_sh = None, None
                        if l_wr.visibility >= 0.5 and l_wr.y < l_sh.y:
                            active_wr, active_sh = l_wr, l_sh
                        elif r_wr.visibility >= 0.5 and r_wr.y < r_sh.y:
                            active_wr, active_sh = r_wr, r_sh

                        if active_wr is not None:
                            # 判斷手腕在該側肩膀的左邊或右邊
                            if active_wr.x < active_sh.x - margin:
                                if stage == "right":
                                    rep_count += 1
                                stage = "left"
                            elif active_wr.x > active_sh.x + margin:
                                if stage == "left":
                                    rep_count += 1
                                stage = "right"
                        else:
                            # 手放下時重置擺動方向，避免放下瞬間誤算次數
                            stage = None

                cv2.putText(
                    frame,
                    f"{target.upper()}: {rep_count} / {target_reps}",
                    (20, 50),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    1.1,
                    (0, 255, 0) if rep_count > 0 else (0, 165, 255),
                    3,
                )
                cv2.putText(
                    frame,
                    POSE_INSTRUCTIONS.get(target, ""),
                    (20, 90),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.65,
                    (255, 255, 255),
                    2,
                )

                if rep_count >= target_reps:
                    cv2.imwrite("wakeup.jpg", clean_frame)
                    return True

            # ------------------------------------------
            # 分支 2：靜態維持類動作（舉手 / 合十 / 交叉）
            # ------------------------------------------
            else:
                is_matched = False
                if landmarks:
                    if target == "hands_up":
                        is_matched = _check_hands_up(landmarks)
                    elif target == "namaste":
                        is_matched = _check_namaste(landmarks)
                    elif target == "arms_crossed":
                        is_matched = _check_arms_crossed(landmarks)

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
                        POSE_INSTRUCTIONS.get(target, f"TASK: {target}"),
                        (20, 50),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.75,
                        (0, 0, 255),
                        2,
                    )

            cv2.imshow("AI Morning Alarm - Vision Unlock", frame)
            if cv2.waitKey(1) & 0xFF == 27:
                break

    return False


# ==========================================
# 模態 B：日常物品尋寶辨識（維持 2 秒）
# ==========================================
def _run_object_challenge(
    cap, target: str, hold_seconds: float = 2.0, conf_threshold: float = 0.4
) -> bool:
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
    :param mode: "pose" 或 "object"
    :param target:
        - mode="pose" 支援: "hands_up", "namaste", "arms_crossed", "squat", "wave_hand"
        - mode="object" 支援: "bottle", "toothbrush", "book", "spoon" 等 COCO 標籤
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
            success = _run_pose_challenge(cap, target)
        elif mode == "object":
            success = _run_object_challenge(cap, target, hold_seconds=2.0)
        else:
            raise ValueError(f"不支援的解鎖模式: {mode}")
    finally:
        cap.release()
        cv2.destroyAllWindows()

    return success


# ==========================================
# 成員 B 單機測試區
# ==========================================
if __name__ == "__main__":
    TESTS = {
        "1": ("pose", "hands_up", "雙手舉高 (3秒)"),
        "2": ("pose", "namaste", "雙手合十 (3秒)"),
        "3": ("pose", "arms_crossed", "雙手交叉 (3秒)"),
        "4": ("pose", "squat", "深蹲 (3下)"),
        "5": ("pose", "wave_hand", "手揮動 (5下)"),
        "6": ("object", "bottle", "水壺尋寶 (2秒)"),
        "7": ("object", "toothbrush", "牙刷尋寶 (2秒)"),
        "8": ("object", "book", "書本尋寶 (2秒)"),
        "9": ("object", "spoon", "湯匙尋寶 (2秒)"),
    }

    while True:
        print("\n=== 成員 B 視覺辨識測試選單 ===")
        for key, (_, _, desc) in TESTS.items():
            print(f"  [{key}] {desc}")
        print("  [q] 結束測試")

        choice = input("請輸入測試編號：").strip().lower()
        if choice == "q":
            break
        if choice in TESTS:
            mode, target, desc = TESTS[choice]
            print(f"\n>>> 開始測試：{desc}（按 ESC 可中途跳出）")
            result = start_challenge(mode, target)
            print(f">>> 測試結果：{result}（通關時已自動更新 wakeup.jpg）")
        else:
            print("輸入無效，請重新選擇。")