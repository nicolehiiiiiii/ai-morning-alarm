
"""
hardware.py — 成員 A：硬體電路與驅動控制
AI 晨間伸展與尋寶解鎖系統

對外提供的函式（給 main.py 呼叫）：
    trigger_alarm()          鬧鐘響：馬達舉牌 + 播放鬧鈴（循環）
    stop_alarm()             關鬧鐘：停止鬧鈴 + 馬達復位 + 播放成功音
    update_lcd(l1, l2, l3, l4)  LCD 顯示文字（2004：每行最多 20 字、4 行，只能英數；l3/l4 可省略）
    get_temp_humidity()      回傳 (溫度°C, 濕度%)，讀取失敗回傳 (None, None)
    get_clothing_advice(t)   (加分) 依溫度回傳英文穿衣建議，可直接丟給 LCD
    cleanup()                程式結束時釋放 GPIO

沒有接樹莓派時（例如在 Windows 筆電上），會自動進入「模擬模式」，
只用 print 印出動作，讓成員 C 也能直接 import 測 main.py。
"""

import os
import time
import math
import wave
import struct
import threading

# ========= 腳位與參數設定（接線改了就改這裡） =========
SERVO_PIN = 18          # SG90 訊號線 → GPIO18（實體 Pin 12）
DHT_PIN_NAME = "D4"     # DHT22 資料線 → GPIO4（實體 Pin 7）
LCD_ADDRESS = 0x27      # 用 `i2cdetect -y 1` 查，常見 0x27 或 0x3F
LCD_COLS = 20           # 2004 LCD = 20 字 × 4 行（換回 1602 就改成 16、2）
LCD_ROWS = 4
SERVO_UP_ANGLE = 90     # 舉牌角度
SERVO_DOWN_ANGLE = 0    # 復位角度
DHT_RETRY = 5           # DHT22 讀取失敗重試次數
DHT_RETRY_DELAY = 2.0   # DHT22 兩次讀取至少間隔 2 秒

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SOUND_DIR = os.path.join(BASE_DIR, "sounds")
ALARM_SOUND = os.path.join(SOUND_DIR, "alarm.wav")
SUCCESS_SOUND = os.path.join(SOUND_DIR, "success.wav")

# ========= 嘗試載入硬體函式庫，失敗就用模擬模式 =========
_lock = threading.Lock()

try:
    from gpiozero import AngularServo
    _servo = AngularServo(
        SERVO_PIN,
        min_angle=0, max_angle=180,
        min_pulse_width=0.0005, max_pulse_width=0.0025,  # SG90 常用 0.5~2.5ms
    )
    _servo.detach()  # 開機先不送 PWM，避免抖動
    SERVO_OK = True
except Exception as e:
    print(f"[hardware] 伺服馬達模擬模式：{e}")
    _servo = None
    SERVO_OK = False

try:
    from RPLCD.i2c import CharLCD
    _lcd = CharLCD("PCF8574", LCD_ADDRESS, port=1, cols=LCD_COLS, rows=LCD_ROWS,
                   charmap="A00", auto_linebreaks=False)
    _lcd.clear()
    LCD_OK = True
except Exception as e:
    print(f"[hardware] LCD 模擬模式：{e}")
    _lcd = None
    LCD_OK = False

try:
    import board
    import adafruit_dht
    _dht = adafruit_dht.DHT22(getattr(board, DHT_PIN_NAME), use_pulseio=False)
    DHT_OK = True
except Exception as e:
    print(f"[hardware] DHT22 模擬模式：{e}")
    _dht = None
    DHT_OK = False

try:
    # 新版 Pi OS 的 PipeWire 抓不到喇叭，所以讓 pygame 直接走 ALSA 的 3.5mm 耳機孔
    # （在 Windows 筆電上不影響，pygame 會用預設音效）
    if os.name != "nt":
        os.environ.setdefault("SDL_AUDIODRIVER", "alsa")
        os.environ.setdefault("AUDIODEV", "plughw:Headphones")
    import pygame
    # buffer 加大，避免 CPU 忙（如 DHT22 讀取、AI 辨識）時出現 ALSA underrun 爆音
    pygame.mixer.init(frequency=22050, size=-16, channels=1, buffer=4096)
    AUDIO_OK = True
except Exception as e:
    print(f"[hardware] 音訊模擬模式：{e}")
    AUDIO_OK = False


# ========= 音效：沒有音檔就自動產生嗶嗶聲 =========
def _make_beep_wav(path, freqs, beep_len=0.25, gap=0.1, repeat=1, rate=22050):
    """用 Python 內建 wave 產生簡單嗶聲 wav，免去找音檔的麻煩。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    frames = bytearray()
    for _ in range(repeat):
        for f in freqs:
            for i in range(int(rate * beep_len)):
                v = int(12000 * math.sin(2 * math.pi * f * i / rate))
                frames += struct.pack("<h", v)
            frames += b"\x00\x00" * int(rate * gap)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))


if not os.path.exists(ALARM_SOUND):
    _make_beep_wav(ALARM_SOUND, [880, 880, 880], repeat=2)
if not os.path.exists(SUCCESS_SOUND):
    _make_beep_wav(SUCCESS_SOUND, [523, 659, 784], beep_len=0.15, gap=0.02)


# ========= 伺服馬達 =========
def _move_servo(angle):
    """轉到指定角度，0.6 秒後停止送 PWM（防止 SG90 持續抖動、發熱）。"""
    if not SERVO_OK:
        print(f"[模擬] 馬達轉到 {angle}°")
        return
    _servo.angle = angle
    time.sleep(0.6)
    _servo.detach()


# ========= 對外介面 =========
def trigger_alarm():
    """鬧鐘觸發：舉起起床告示牌 + 循環播放鬧鈴。"""
    _move_servo(SERVO_UP_ANGLE)
    if AUDIO_OK:
        try:
            pygame.mixer.music.load(ALARM_SOUND)
            pygame.mixer.music.play(loops=-1)  # -1 = 無限循環，直到 stop_alarm()
        except Exception as e:
            print(f"[hardware] 播放鬧鈴失敗：{e}")
    else:
        print("[模擬] 鬧鈴響起 🔔")


def stop_alarm():
    """任務通過：停鬧鈴 + 告示牌放下 + 播成功提示音。"""
    if AUDIO_OK:
        try:
            pygame.mixer.music.stop()
            pygame.mixer.Sound(SUCCESS_SOUND).play()
        except Exception as e:
            print(f"[hardware] 停止鬧鈴失敗：{e}")
    else:
        print("[模擬] 鬧鈴停止 ✅")
    _move_servo(SERVO_DOWN_ANGLE)


def update_lcd(l1="", l2="", l3="", l4=""):
    """LCD 顯示多行（只傳兩行也可以，跟 1602 版用法相容）。
    只能顯示英文/數字/符號，中文會變亂碼。"""
    lines = [str(x)[:LCD_COLS].ljust(LCD_COLS) for x in (l1, l2, l3, l4)][:LCD_ROWS]
    if not LCD_OK:
        print("[模擬 LCD]\n" + "\n".join(f"  |{x}|" for x in lines))
        return
    with _lock:  # 避免主程式和倒數同時寫 LCD 造成亂碼
        try:
            for row, text in enumerate(lines):
                _lcd.cursor_pos = (row, 0)
                _lcd.write_string(text)
        except Exception as e:
            print(f"[hardware] LCD 寫入失敗：{e}")


def get_temp_humidity():
    """讀 DHT22，失敗會自動重試。回傳 (溫度, 濕度)；全部失敗回傳 (None, None)。"""
    if not DHT_OK:
        return 24.5, 65.0  # 模擬數據
    for attempt in range(1, DHT_RETRY + 1):
        try:
            t = _dht.temperature
            h = _dht.humidity
            if t is not None and h is not None:
                return round(t, 1), round(h, 1)
        except RuntimeError as e:
            # DHT 系列很常讀失敗（時序問題），屬正常現象，重試就好
            print(f"[hardware] DHT22 第 {attempt} 次讀取失敗：{e}")
        except Exception as e:
            print(f"[hardware] DHT22 嚴重錯誤：{e}")
            break
        time.sleep(DHT_RETRY_DELAY)
    return None, None


def get_clothing_advice(temp):
    """(加分功能) 依溫度給 16 字以內的英文穿衣建議（1602、2004 都放得下）。"""
    if temp is None:
        return "Sensor error"
    if temp < 15:
        return "Wear a coat!"
    if temp < 20:
        return "Bring a jacket"
    if temp < 26:
        return "Long sleeves ok"
    return "T-shirt weather"


def cleanup():
    """程式結束時呼叫，釋放資源。"""
    try:
        if AUDIO_OK:
            pygame.mixer.music.stop()
        if SERVO_OK:
            _servo.close()
        if LCD_OK:
            _lcd.clear()
            _lcd.close(clear=True)
        if DHT_OK:
            _dht.exit()
    except Exception:
        pass


# ========= 單獨執行此檔 = 硬體自我測試 =========
if __name__ == "__main__":
    print("=== 硬體自我測試開始 ===")
    print(f"馬達:{SERVO_OK}  LCD:{LCD_OK}  DHT22:{DHT_OK}  音訊:{AUDIO_OK}")
    try:
        print("1. LCD 測試")
        update_lcd("Hello Team", time.strftime("%Y-%m-%d %H:%M:%S"),
                   "Line 3 OK", "Line 4 OK")
        time.sleep(2)

        print("2. 溫濕度測試")
        t, h = get_temp_humidity()
        print(f"   溫度={t}°C  濕度={h}%")
        update_lcd("Temp / Humidity", f"T:{t}C  H:{h}%", get_clothing_advice(t))
        time.sleep(2)

        print("3. 鬧鐘觸發（馬達舉牌 + 鬧鈴）5 秒")
        update_lcd("WAKE UP!", "Task:", "Raise both hands", "and hold 3 sec")
        trigger_alarm()
        time.sleep(5)

        print("4. 鬧鐘解除（停鈴 + 馬達復位）")
        stop_alarm()
        update_lcd("Good morning!", "Unlocked :)", time.strftime("Wake up at %H:%M"))
        time.sleep(2)
        print("=== 測試完成 ===")
    finally:
        cleanup()
