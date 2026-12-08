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

  ── 2004 LCD 圖示 / 動畫畫面（加分功能）──
    show_standby(alarm_time, temp, hum)  待機畫面：日期時間 + 鬧鐘時刻 + 月亮 zZz（每秒呼叫一次）
    show_alarm(task)          鬧鐘畫面：鈴鐺左右搖 + 小人伸展 + WAKE UP 閃爍（背景自動動畫）
    set_lcd_status(text)      鬧鐘畫面中間那行改字，例如倒數 "Hold... 2"（不會中斷動畫）
    show_morning(t, h)        通關畫面：太陽升起動畫 → Good Morning + 溫濕度 + 穿衣建議
    stop_animation()          停止背景動畫（update_lcd 會自動呼叫）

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
def trigger_alarm(task=None):
    """鬧鐘觸發：舉起起床告示牌 + 循環播放鬧鈴。
    有傳 task（例如 "Raise both hands"）就同時顯示動態鬧鐘畫面。"""
    if task is not None:
        show_alarm(task)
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
    """任務通過：停鬧鈴 + 告示牌放下 + 播成功提示音（也會停止鬧鐘動畫）。"""
    stop_animation()
    if AUDIO_OK:
        try:
            pygame.mixer.music.stop()
            pygame.mixer.Sound(SUCCESS_SOUND).play()
        except Exception as e:
            print(f"[hardware] 停止鬧鈴失敗：{e}")
    else:
        print("[模擬] 鬧鈴停止 ✅")
    _move_servo(SERVO_DOWN_ANGLE)


# ========= LCD 基本寫入 =========
# 自訂圖示存在 LCD 的 8 個自訂字元格（0~7），用 "\x00"~"\x07" 顯示
ICONS = {
    "bell_l": (0b01000, 0b11100, 0b11100, 0b11100, 0b11110, 0b00000, 0b00100, 0b00000),
    "bell_r": (0b00010, 0b00111, 0b00111, 0b00111, 0b01111, 0b00000, 0b00100, 0b00000),
    "man_dn": (0b00100, 0b01110, 0b10101, 0b00100, 0b01010, 0b10001, 0b00000, 0b00000),
    "man_up": (0b10101, 0b01110, 0b00100, 0b00100, 0b01010, 0b10001, 0b00000, 0b00000),
    "sun":    (0b00000, 0b10101, 0b01110, 0b11111, 0b01110, 0b10101, 0b00000, 0b00000),
    "therm":  (0b00100, 0b01010, 0b01010, 0b01010, 0b01110, 0b11111, 0b11111, 0b01110),
    "drop":   (0b00100, 0b00100, 0b01010, 0b01010, 0b10001, 0b10001, 0b01110, 0b00000),
    "moon":   (0b01100, 0b00110, 0b00011, 0b00011, 0b00011, 0b00110, 0b01100, 0b00000),
}
_ICON_SLOT = {name: i for i, name in enumerate(ICONS)}
I = {name: chr(i) for name, i in _ICON_SLOT.items()}   # 例：I["sun"] → 太陽圖示字元
_SIM_EMOJI = {"bell_l": "🔔", "bell_r": "🔔", "man_dn": "🧍", "man_up": "🙆",
              "sun": "☀", "therm": "🌡", "drop": "💧", "moon": "🌙"}

if LCD_OK:
    try:
        for name, bitmap in ICONS.items():
            _lcd.create_char(_ICON_SLOT[name], bitmap)
    except Exception as e:
        print(f"[hardware] 自訂圖示載入失敗：{e}")

_buf = [[" "] * LCD_COLS for _ in range(LCD_ROWS)]   # 模擬模式用的畫面暫存


def _write(row, col, text):
    """在 (row, col) 寫字，超出畫面的部分自動截掉。"""
    if row >= LCD_ROWS or col >= LCD_COLS:
        return
    text = str(text)[:LCD_COLS - col]
    for i, ch in enumerate(text):
        _buf[row][col + i] = ch
    if LCD_OK:
        with _lock:  # 避免動畫執行緒和主程式同時寫 LCD 造成亂碼
            try:
                _lcd.cursor_pos = (row, col)
                _lcd.write_string(text)
            except Exception as e:
                print(f"[hardware] LCD 寫入失敗：{e}")


def _line(row, text, center=False):
    text = str(text)[:LCD_COLS]
    _write(row, 0, text.center(LCD_COLS) if center else text.ljust(LCD_COLS))


def _sim_print(title):
    """模擬模式：把畫面印出來，圖示換成 emoji。"""
    if LCD_OK:
        return
    emoji = {chr(i): _SIM_EMOJI[n] for n, i in _ICON_SLOT.items()}
    print(f"[模擬 LCD] {title}")
    for r in _buf:
        print("  |" + "".join(emoji.get(c, c) for c in r) + "|")


def update_lcd(l1="", l2="", l3="", l4=""):
    """LCD 顯示多行純文字（只傳兩行也可以，跟 1602 版用法相容）。
    只能顯示英文/數字/符號，中文會變亂碼。會先停止背景動畫。"""
    stop_animation()
    for row, text in enumerate((l1, l2, l3, l4)):
        _line(row, text)
    _sim_print("文字")


# ========= 2004 圖示 / 動畫畫面 =========
_anim_thread = None
_anim_stop = threading.Event()
_status_text = ""


def stop_animation():
    """停止背景動畫執行緒。"""
    global _anim_thread
    if _anim_thread and _anim_thread.is_alive():
        _anim_stop.set()
        _anim_thread.join(timeout=2)
    _anim_thread = None


def _start_animation(loop_func):
    global _anim_thread
    stop_animation()
    _anim_stop.clear()
    _anim_thread = threading.Thread(target=loop_func, daemon=True)
    _anim_thread.start()


def show_standby(alarm_time="07:30", temp=None, hum=None):
    """待機畫面（main.py 每秒呼叫一次就會動）：
       2026-12-08  Tue
            14:20:05
       🔔 Alarm 07:30
       🌙 zZz      26C 50%
    """
    stop_animation()
    sec = int(time.time())
    _line(0, time.strftime("%Y-%m-%d  %a"), center=True)
    _line(1, time.strftime("%H:%M:%S"), center=True)
    _line(2, f"{I['bell_l']} Alarm {alarm_time}")
    zz = ["z   ", "zZ  ", "zZz ", "    "][sec % 4]        # 月亮旁邊的 zZz 慢慢長出來
    right = f"{temp:.0f}C {hum:.0f}%" if temp is not None and hum is not None else ""
    _line(3, f"{I['moon']} {zz}".ljust(LCD_COLS - len(right)) + right)
    _sim_print("待機")


def set_lcd_status(text):
    """鬧鐘畫面第 3 行（小人中間）改字，例如 B 的倒數：set_lcd_status("Hold... 2")"""
    global _status_text
    _status_text = str(text)
    _write(2, 1, _status_text[:LCD_COLS - 2].center(LCD_COLS - 2))


def show_alarm(task="Raise both hands"):
    """鬧鐘畫面，背景執行緒每 0.4 秒換一格動畫：
       🔔   WAKE UP !!!   🔔    ← 鈴鐺左右搖、字閃爍
       Raise both hands
       🙆  Stretch time!  🙆    ← 小人手舉上舉下（字可用 set_lcd_status 改）
            07:30:12
    """
    global _status_text
    _status_text = "Stretch time!"
    _line(1, task, center=True)
    set_lcd_status(_status_text)

    def loop():
        frame = 0
        while not _anim_stop.is_set():
            bell = I["bell_l"] if frame % 2 == 0 else I["bell_r"]
            man = I["man_up"] if (frame // 2) % 2 == 0 else I["man_dn"]
            msg = "WAKE UP !!!" if (frame // 2) % 2 == 0 else ""
            _write(0, 0, bell + msg.center(LCD_COLS - 2) + bell)
            _write(2, 0, man)
            _write(2, LCD_COLS - 1, man)
            _line(3, time.strftime("%H:%M:%S"), center=True)
            if frame == 0:
                _sim_print("鬧鐘（動畫中）")
            frame += 1
            _anim_stop.wait(0.4)

    _start_animation(loop)


def show_morning(temp=None, hum=None, duration=2.0):
    """通關畫面：先播太陽從右下角升起的動畫，再顯示
       ☀  Good Morning!  ☀
       Wake up at 07:31
       🌡 26.0C   💧 50.6%
       Long sleeves ok
    """
    stop_animation()
    for r in range(LCD_ROWS):
        _line(r, "")
    # 太陽沿著弧線從右下升到左上，像日出
    path = [(3, 19), (3, 16), (2, 13), (1, 10), (1, 7), (0, 4), (0, 1)]
    if LCD_OK:
        prev = None
        for pos in path:
            if prev:
                _write(prev[0], prev[1], " ")
            _write(pos[0], pos[1], I["sun"])
            prev = pos
            time.sleep(duration / len(path))
        _write(prev[0], prev[1], " ")
    t = f"{temp:.1f}C" if temp is not None else "--.-C"
    h = f"{hum:.1f}%" if hum is not None else "--.-%"
    _write(0, 0, I["sun"] + "Good Morning!".center(LCD_COLS - 2) + I["sun"])
    _line(1, time.strftime("Wake up at %H:%M"), center=True)
    _line(2, f"{I['therm']} {t}".ljust(10) + f"{I['drop']} {h}")
    _line(3, get_clothing_advice(temp), center=True)
    _sim_print("早安")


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
        stop_animation()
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
        print("1. 待機畫面 4 秒（月亮 zZz）")
        t, h = get_temp_humidity()
        print(f"   溫度={t}°C  濕度={h}%")
        for _ in range(4):
            show_standby("07:30", t, h)
            time.sleep(1)

        print("2. 鬧鐘觸發：馬達舉牌 + 鬧鈴 + 動態畫面 6 秒")
        trigger_alarm("Raise both hands")
        time.sleep(3)
        for n in (3, 2, 1):                     # 模擬 B 的倒數
            set_lcd_status(f"Hold... {n}")
            time.sleep(1)

        print("3. 鬧鐘解除 + 日出動畫")
        stop_alarm()
        show_morning(t, h)
        time.sleep(4)
        print("=== 測試完成 ===")
    finally:
        cleanup()
