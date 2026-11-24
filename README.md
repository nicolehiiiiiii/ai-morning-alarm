# ⏰「醒醒吧，別再賴床！」AI 晨間伸展與尋寶解鎖系統

> **物聯網實務應用期末專案**  
> **核心技術**：Raspberry Pi 4 邊緣 AI 視覺辨識（肢體動作 + 日常物件） × 實體硬體連動 × LINE Bot 雲端早安打卡

---

## 一、專案概述與設計理念

傳統鬧鐘容易在半夢半醒間被無意識按掉，導致賴床與遲到。本系統結合 **Raspberry Pi 4 邊緣 AI 視覺辨識**、**實體機構回饋** 與 **LINE 雲端推播**，打造一套「強制清醒與離床」的智慧鬧鐘：

* **雙模態隨機解鎖任務**：
  * **模態 A｜肢體伸展辨識**：透過 MediaPipe Pose 偵測人體骨架，須做出指定動作（如雙手高舉過頭，手腕 Y 軸高於雙肩）並連續維持 **3 秒** 倒數，中途姿勢跑掉則重新計時。
  * **模態 B｜日常物品尋寶**：透過輕量化物件偵測模型辨識居家物品（支援 `cup` 馬克杯、`spoon` 湯匙、`toothbrush` 牙刷、`toilet` 馬桶等），目標物品進入畫面且信心度達標並穩定維持 **2 秒** 即判定通關。
* **實體感官提醒與環境回饋**：鬧鐘觸發時，同步驅動 SG90 伺服馬達舉起實體「起床告示牌」並透過 3.5mm 喇叭播放鬧鈴；解鎖後於 I2C 1602 LCD 顯示當前 DHT22 室內溫濕度與穿衣建議。
* **LINE Bot 雲端早安打卡**：通關瞬間自動拍攝一張晨間驗證照（`wakeup.jpg`），上傳圖床後透過 LINE Messaging API 推播 **Flex Message 早安打卡卡片**，記錄起床時間、完成任務與溫濕度數據。
* **零額外硬體成本（$0 預算）**：全面沿用課堂教材盒現有 Raspberry Pi 4 與感測器套件完成軟硬體整合。

---

## 二、系統運作流程

| 運作階段 | 功能模組 | 具體執行內容與互動邏輯 |
| :--- | :--- | :--- |
| **1. 定時待機階段** | 即時時鐘與狀態顯示 | Raspberry Pi 4 讀取系統時間，I2C 1602 LCD 每秒更新目前日期、時間與預設鬧鐘時刻（例如 `07:30`）。 |
| **2. 鬧鐘觸發階段** | 聲光與實體機構連動 | 到達設定時間後，隨機抽選一道解鎖任務（動作類或物品類），伺服馬達旋轉 90° 舉起「起床告示牌」，喇叭播放鬧鈴，LCD 顯示任務提示。 |
| **3. AI 視覺解鎖** | 模態 A / 模態 B 辨識 | 啟動相機擷取即時畫面，執行「肢體伸展 3 秒倒數」或「日常物品穩定辨識 2 秒」。 |
| **4. 解除與雲端打卡** | LINE 推播與環境感測 | 任務通過後立即停止鬧鈴、馬達復位；自動截取通關畫面並推播 LINE 早安打卡卡片；LCD 切換顯示 DHT22 溫濕度與舒適度建議。 |

---

## 三、硬體設備與腳位規劃

| 硬體名稱 | 規格 / 型號 | 系統用途 | 建議 GPIO 腳位 (BCM) |
| :--- | :--- | :--- | :--- |
| **主控開發板** | Raspberry Pi 4 Model B | 系統主排程、OpenCV 影像擷取、AI 推論與網路通訊 | - |
| **相機模組** | Pi Camera Module / USB Webcam | 擷取肢體動作與尋寶畫面，並拍攝早安打卡照 | CSI 排線 / USB 孔 |
| **顯示模組** | I2C 1602 LCD 顯示器 | 顯示時間、解鎖任務提示、倒數秒數與溫濕度 | `GPIO 2` (SDA) / `GPIO 3` (SCL) |
| **致動器** | SG90 伺服馬達 (Servo Motor) | PWM 控制旋轉 `0°–90°`，連動實體「起床告示牌」 | `GPIO 18` (PWM) |
| **環境感測器** | DHT22 (或 DHT11) 溫濕度感測器 | 讀取起床當下室內溫度與相對濕度 | `GPIO 4` (Data) |
| **音訊輸出** | 3.5mm 有源喇叭 / 耳機 | 播放鬧鈴音效與解鎖成功提示音 | 3.5mm 音源孔 |

> 💡 **備註**：若實際麵包板接線腳位有調整，請成員 A 同步更新上表與 `hardware.py` 內的常數設定。

---

## 四、專案目錄結構

```text
ai-morning-alarm/
├── main.py              # [成員C] 主控排程與狀態機整合
├── hardware.py          # [成員A] 伺服馬達、LCD、DHT22、喇叭驅動
├── vision_ai.py         # [成員B] MediaPipe 動作辨識 + 日常物件尋寶辨識
├── line_notifier.py     # [成員C] 圖片上傳與 LINE Bot Flex Message 推播
├── requirements.txt     # 共用 Python 套件清單
├── .gitignore           # 排除機密金鑰 (.env)、通關暫存照 (wakeup.jpg) 與系統快取
├── .env.example         # API 金鑰範本（LINE Token、圖床 Key）
├── README.md            # 專案說明文件與模組介面規範
└── assets/              # 存放鬧鈴音效檔 (.mp3/.wav) 與 AI 模型權重檔
```

---

## 五、環境安裝與快速啟動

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
* `LINE_CHANNEL_ACCESS_TOKEN`：LINE Developers Messaging API 權杖
* `LINE_USER_ID`：接收早安打卡卡片的目標使用者 ID
* `IMGUR_CLIENT_ID`（或 AWS S3 金鑰）：用於上傳 `wakeup.jpg` 取得公開 HTTPS 圖片網址

### 4. 啟動主程式
```bash
python main.py
```

---

## 六、三人團隊分工與模組介面規範 (API Contract)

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

## 七、三週開發里程碑

* **第 1 週（核心模組獨立開發）**：
  * 成員 A 完成麵包板接線，於 Pi 單獨測通馬達、LCD、DHT22 與喇叭。
  * 成員 B 於筆電 Webcam 跑通「舉手 3 秒」與「物品辨識 2 秒」並輸出 `wakeup.jpg`。
  * 成員 C 完成 GitHub Repo 建置、LINE Flex Message 推播測試與 `main.py` 假資料主流程。
* **第 2 週（上機合體與效能調校）**：
  * 全員程式碼 `git pull` 至 Raspberry Pi 4，調降推論解析度（如 `640×480`）提升 FPS，打通完整解鎖與推播鏈路。
* **第 3 週（實戰壓測與期末發表）**：
  * 固定硬體線路與實體告示牌、微調不同光線下的 AI 信心度門檻、補齊斷網防呆並錄製一鏡到底 Demo 影片。
