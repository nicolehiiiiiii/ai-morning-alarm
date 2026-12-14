
import os
import random
import time
from datetime import datetime

from dotenv import load_dotenv

import hardware


load_dotenv()

ALARM_TIME = os.getenv("ALARM_TIME", "07:30")
SENSOR_REFRESH_SECONDS = 30
PHOTO_PATH = "wakeup.jpg"

TASKS = (
    ("pose", "hands_up", "雙手舉高伸展", "Raise both hands overhead"),
    ("pose", "namaste", "雙手合十", "Press palms together"),
    ("pose", "arms_crossed", "雙手交叉", "Cross both arms"),
    ("pose", "squat", "深蹲 3 下", "Do 3 squats"),
    ("pose", "wave_hand", "揮手 5 次", "Wave your hand 5 times"),
    #("object", "bottle", "尋找水瓶", "Find a bottle"),
    ("object", "toothbrush", "尋找牙刷", "Find a toothbrush"),
    ("object", "book", "尋找書本", "Find a book"),
    #("object", "spoon", "尋找湯匙", "Find a spoon"),
)


def _validate_alarm_time(value: str) -> str:
    try:
        parsed = datetime.strptime(value, "%H:%M")
    except ValueError as exc:
        raise ValueError("ALARM_TIME 必須使用 24 小時制 HH:MM 格式，例如 07:30。") from exc
    if parsed.strftime("%H:%M") != value:
        raise ValueError("ALARM_TIME 必須使用 24 小時制 HH:MM 格式，例如 07:30。")
    return value


def _run_alarm() -> None:
    mode, target, task_name, prompt = random.choice(TASKS)
    print(f"\n鬧鐘響起！今日任務：{task_name}")

    hardware.trigger_alarm(prompt)

    # Import on demand so the AI models are loaded only when the alarm rings.
    from vision_ai import start_challenge

    while not start_challenge(mode, target):
        hardware.set_lcd_status("Try again")
        print("尚未完成任務，請再試一次。")

    hardware.stop_alarm()
    temperature, humidity = hardware.get_temp_humidity()
    hardware.show_morning(temperature, humidity)

    try:
        from line_notifier import send_wakeup_card

        sent = send_wakeup_card(
            image_path=PHOTO_PATH,
            wakeup_time=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            task_name=task_name,
            temp=temperature,
            humidity=humidity,
        )
    except ModuleNotFoundError as exc:
        print(f"LINE 通知功能無法載入，請安裝通知相依套件：{exc}")
    else:
        if not sent:
            print("早安打卡通知未送出；鬧鐘已解除。")


def run() -> None:
    alarm_time = _validate_alarm_time(ALARM_TIME)
    print(f"AI 晨間鬧鐘啟動，設定時間：{alarm_time}")

    temperature = None
    humidity = None
    next_sensor_read = 0.0
    last_alarm_date = None
    alarm_active = False

    try:
        while True:
            now = datetime.now()

            if time.monotonic() >= next_sensor_read:
                temperature, humidity = hardware.get_temp_humidity()
                next_sensor_read = time.monotonic() + SENSOR_REFRESH_SECONDS

            hardware.show_standby(alarm_time, temperature, humidity)

            if now.strftime("%H:%M") == alarm_time and last_alarm_date != now.date():
                last_alarm_date = now.date()
                alarm_active = True
                _run_alarm()
                alarm_active = False

            time.sleep(1)
    finally:
        try:
            if alarm_active:
                hardware.stop_alarm()
        finally:
            hardware.cleanup()


if __name__ == "__main__":
    try:
        run()
    except KeyboardInterrupt:
        print("\n已停止 AI 晨間鬧鐘。")
