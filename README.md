# ⏰ 「醒醒吧，別再賴床！」AI 晨間伸展與尋寶解鎖系統

本專案為「物聯網實務應用」期末專題，結合 **Raspberry Pi 4 邊緣 AI 視覺辨識**、**實體硬體機構連動** 與 **LINE Bot 雲端早安打卡**，打造一款必須起身伸展或尋找指定物品才能關閉的智慧鬧鐘。

---

## 一、系統運作流程與核心功能

1. **定時待機階段**
   - 讀取系統時間，透過 I2C 1602 LCD 每秒更新顯示目前日期、時間與預設鬧鐘時刻。
2. **鬧鐘觸發階段**
   - 到達設定時間後，系統隨機指派一項解鎖任務（肢體動作類或日常物品類）。
   - 同步驅動 SG90 伺服馬達旋轉 90° 舉起實體「起床告示牌」，透過 3.5mm 喇叭播放鬧鈴，並於 LCD 顯示任務提示。
3. **AI 視覺解鎖（雙模態隨機任務）**
   - **模態 A — 肢體動作辨識**：透過 MediaPipe Pose 偵測人體骨架關節點（如雙手腕 Y 軸高於雙肩），符合姿勢後啟動 3 秒連續倒數（中途姿勢跑掉則重置計時）。
   - **模態 B — 日常物品尋寶**：透過輕量化物件偵測模型辨識居家物品（支援馬克杯 `cup`、湯匙 `spoon`、牙刷 `toothbrush`、馬桶 `toilet` 等），目標進入畫面且信心度達標並穩定維持 2 秒即判定通關。
4. **解除與雲端早安打卡**
   - 任務通過後立即停止鬧鈴並將伺服馬達復位。
   - 自動拍攝通關驗證照（`wakeup.jpg`）上傳圖床，呼叫 LINE Messaging API 推播 **早安打卡 Flex Message 卡片**（含照片、起床時間、完成任務與室內溫濕度）。
   - LCD 切換顯示 DHT22 感測到的室內溫濕度與穿衣建議。

---

## 二、專案目錄結構

```text
ai-morning-alarm/
├── main.py              # [成員C] 主控排程與狀態機整合
├── hardware.py          # [成員A] 伺服馬達、LCD、DHT22、喇叭驅動
├── vision_ai.py         # [成員B] MediaPipe 動作辨識 + 日常物件尋寶辨識
├── line_notifier.py     # [成員C] 圖片上傳與 LINE Bot Flex Message 推播
├── requirements.txt     # 共用 Python 套件清單
├── .gitignore           # 排除機密金鑰 (.env) 與通關暫存照 (wakeup.jpg)
├── .env.example         # API 金鑰範本
├── README.md            # 專案說明與模組介面規範
└── assets/              # 存放鬧鈴音效檔與 AI 模型權重檔
```

---

## 三、硬體設備與腳位規劃

| 硬體名稱 | 規格 / 型號 | 腳位 / 連接方式 | 系統用途 |
| :--- | :--- | :--- | :--- |
| **主控開發板** | Raspberry Pi 4 Model B | — | 系統排程、影像擷取、AI 推論與網路通訊 |
| **相機模組** | Pi Camera Module / USB Webcam | CSI / USB | 擷取肢體動作、日常物品影像並拍攝打卡照 |
| **顯示模組** | I2C 1602 LCD | `SDA` (GPIO 2) / `SCL` (GPIO 3) | 顯示時間、任務提示、倒數秒數與溫濕度 |
| **致動器** | SG90 伺服馬達 | `PWM` (GPIO 18，可依接線調整) | 旋轉 0°–90° 連動實體「起床告示牌」 |
| **環境感測器** | DHT22（或 DHT11） | `DATA` (GPIO 4，可依接線調整) | 讀取室內溫度與相對濕度 |
| **音訊輸出** | 3.5mm 有源喇叭 / 耳機 | 3.5mm 音源孔 | 播放鬧鈴音效與解鎖成功提示音 |

*(註：若實體接線調整 GPIO 編號，請成員 A 同步更新上表與 `hardware.py` 參數。)*

---

## 四、三人分工與模組介面規範

為避免 Git 合併衝突並支援無樹莓派環境下的平行開發，各模組對外介面約定如下：

### 1. 成員 A — 硬體驅動 (`hardware.py`)
* `trigger_alarm()`：啟動鬧鈴音效循環播放，並控制 SG90 馬達舉起告示牌。
* `stop_alarm()`：停止鬧鈴音效，將 SG90 馬達復位並停止 PWM 訊號避免抖動。
* `update_lcd(line1: str, line2: str)`：更新 1602 LCD 兩行顯示文字。
* `get_temp_humidity() -> tuple[float, float]`：讀取並回傳 `(溫度, 濕度)`，內建讀取失敗重試機制。

### 2. 成員 B — 邊緣 AI 視覺 (`vision_ai.py`)
* `start_challenge(mode: str, target: str) -> bool`：
  * `mode` 為 `"pose"`（肢體動作）或 `"object"`（物品尋寶）；`target` 為指定動作或物品標籤。
  * 任務達成時自動將當下畫面存為 `wakeup.jpg` 並回傳 `True`。

### 3. 成員 C — LINE 推播與主控 (`line_notifier.py` & `main.py`)
* `send_wakeup_card(image_path: str, task_name: str, temp: float, humidity: float) -> bool`：上傳圖片取得公開 HTTPS 網址並推播 LINE Flex Message（含斷網例外保護，不影響鬧鐘解除）。
* `main.py`：整合待機時鐘、隨機抽題、呼叫 AI 辨識、停止鬧鐘與推播打卡完整狀態機。

---

## 五、環境安裝與執行步驟

```bash
# 1. 下載專案至本機或 Raspberry Pi
git clone [https://github.com/nicolehiiiiiii/ai-morning-alarm.git](https://github.com/nicolehiiiiiii/ai-morning-alarm.git)
cd ai-morning-alarm

# 2. 建立並啟動虛擬環境（建議）
python3 -m venv venv
source venv/bin/activate      # Linux / macOS / Raspberry Pi
# venv\Scripts\activate       # Windows

# 3. 安裝共用相依套件
pip install -r requirements.txt

# 4. 設定環境變數（填入 LINE Channel Access Token、User ID 與圖床金鑰）
cp .env.example .env

# 5. 啟動主程式
python main.py
```
