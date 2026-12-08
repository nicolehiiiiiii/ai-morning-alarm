#  「醒醒吧，別再賴床！」AI 晨間伸展與尋寶解鎖系統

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
├── .gitignore           # 排除機密金鑰 (.env)、通關暫存照 (wakeup.jpg) 與系統快取
├── .env.example         # API 金鑰範本（LINE Token、圖床 Key）
├── README.md            # 專案說明與模組介面規範
└── assets/              # 存放鬧鈴音效檔 (.mp3/.wav) 與 AI 模型權重檔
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

為避免多人同時開發產生 Git Merge Conflict，團隊採 **「一員一檔、介面先行、軟硬解耦」** 原則。在合體上機前，成員 B 與成員 C 可直接在 Windows 筆電使用 Webcam 與假函式（Mocking）獨立測試。

### 1. 成員 A｜硬體電路與驅動控制 (`hardware.py`)
* `trigger_alarm() -> None`：啟動鬧鈴音效播放，並驅動伺服馬達旋轉至 `90°` 舉起起床告示牌。
* `stop_alarm() -> None`：停止鬧鈴音效，將伺服馬達復位至 `0°`，並關閉 PWM 訊號避免馬達抖動。
* `update_lcd(line1: str, line2: str) -> None`：更新 1602 LCD 兩行顯示文字（每行上限 16 字元）。
* `get_temp_humidity() -> tuple[float, float]`：讀取 DHT22 溫濕度（內建失敗重試機制），回傳 `(溫度, 濕度)`，例如 `(24.5, 65.0)`。

### 2. 成員 B｜邊緣 AI 視覺辨識 (`vision_ai.py`)
* `start_challenge(mode: str, target: str) -> bool`：
  * **參數說明**：
    * `mode`：`'pose'`（肢體動作）或 `'object'`（日常物品尋寶）。
    * `target`：動作名稱（如 `'hands_up'`）或物品英文類別標籤（如 `'cup'`, `'spoon'`, `'toothbrush'`, `'toilet'`）。
  * **執行邏輯**：開啟相機畫面進行即時推論並計算倒數秒數；達標瞬間自動將畫面儲存為根目錄下的 `wakeup.jpg` 並回傳 `True`。

### 3. 成員 C｜LINE Bot 推播與主系統整合 (`line_notifier.py` & `main.py`)
* `send_wakeup_card(image_path: str, wakeup_time: str, task_name: str, temp: float, humidity: float) -> bool`：
  * 將 `wakeup.jpg` 上傳至圖床取得 HTTPS 網址，並呼叫 LINE Messaging API 發送 Flex Message 早安打卡卡片（內建斷網例外保護，推播失敗不影響鬧鐘解除）。
* `main.py`：負責系統狀態機排程、隨機抽題、串接上述三大模組與例外防呆處理。

---

## 五、環境安裝與執行步驟

### 1. 下載專案至本機
```bash
git clone https://github.com/nicolehiiiiiii/ai-morning-alarm-.git
cd ai-morning-alarm-
```

### 2. 建立虛擬環境並安裝相依套件
```bash
python3 -m venv venv
source venv/bin/activate        # Windows 請改用: venv\Scripts\activate
pip install -r requirements.txt
```

### 3. 設定環境變數（API 金鑰）
複製範本檔案並填入團隊共用的金鑰資訊（`.env` 已加入 `.gitignore`，不會被推送至 GitHub）：
```bash
cp .env.example .env
```
請在 `.env` 中填入以下欄位：
* `ALARM_TIME`：鬧鐘時間，使用 24 小時制 `HH:MM`，預設為 `07:30`
* `LINE_CHANNEL_ACCESS_TOKEN`：LINE Developers Messaging API 權杖
* `LINE_USER_ID`：接收早安打卡卡片的目標使用者 ID
* `IMGUR_CLIENT_ID`（或 AWS S3 金鑰）：用於上傳 `wakeup.jpg` 取得公開 HTTPS 圖片網址

### 4. 啟動主程式
```bash
python main.py
```

---
