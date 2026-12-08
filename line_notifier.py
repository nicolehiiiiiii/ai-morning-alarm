import os
import requests
from dotenv import load_dotenv

load_dotenv()

LINE_TOKEN = os.getenv("LINE_CHANNEL_ACCESS_TOKEN")
LINE_USER_ID = os.getenv("LINE_USER_ID")


def _upload_image_free(image_path: str) -> str | None:
    """免申請帳號與金鑰，將本地通關照上傳至 Catbox 取得公開 HTTPS 網址"""
    if not os.path.exists(image_path):
        print(f"[LINE Notifier] 找不到照片檔案: {image_path}")
        return None
    try:
        with open(image_path, "rb") as img_file:
            res = requests.post(
                "https://catbox.moe/user/api.php",
                data={"reqtype": "fileupload"},
                files={"fileToUpload": img_file},
                timeout=15,
            )
        res.raise_for_status()
        image_url = res.text.strip()
        if image_url.startswith("https://"):
            print(f"[LINE Notifier] 照片上傳成功: {image_url}")
            return image_url
        print(f"[LINE Notifier] 圖床回傳非網址內容: {image_url}")
        return None
    except Exception as e:
        print(f"[LINE Notifier] 圖床上傳失敗: {e}")
        return None


def send_wakeup_card(
    image_path: str,
    wakeup_time: str,
    task_name: str,
    temp: float,
    humidity: float,
) -> bool:
    """發送早安打卡 Flex Message 卡片（內建例外保護）"""
    if not LINE_TOKEN or not LINE_USER_ID:
        print("[LINE Notifier] 缺少 LINE 環境變數設定")
        return False

    image_url = _upload_image_free(image_path)
    # 若圖床上傳失敗，改用預設替代圖片網址，確保 Flex Message 仍可發送
    hero_url = image_url or "https://via.placeholder.com/800x600.png?text=Wake+Up+Success"

    flex_payload = {
        "to": LINE_USER_ID,
        "messages": [
            {
                "type": "flex",
                "altText": f"早安打卡成功！起床時間 {wakeup_time}",
                "contents": {
                    "type": "bubble",
                    "hero": {
                        "type": "image",
                        "url": hero_url,
                        "size": "full",
                        "aspectRatio": "4:3",
                        "aspectMode": "cover",
                    },
                    "body": {
                        "type": "box",
                        "layout": "vertical",
                        "contents": [
                            {
                                "type": "text",
                                "text": "早安打卡成功！",
                                "weight": "bold",
                                "size": "xl",
                                "color": "#1DB446",
                            },
                            {
                                "type": "box",
                                "layout": "vertical",
                                "margin": "lg",
                                "spacing": "sm",
                                "contents": [
                                    {
                                        "type": "text",
                                        "text": f"起床時間：{wakeup_time}",
                                        "size": "sm",
                                    },
                                    {
                                        "type": "text",
                                        "text": f"完成任務：{task_name}",
                                        "size": "sm",
                                    },
                                    {
                                        "type": "text",
                                        "text": f"室內環境：{temp:.1f}°C / {humidity:.1f}%",
                                        "size": "sm",
                                    },
                                ],
                            },
                        ],
                    },
                },
            }
        ],
    }

    try:
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {LINE_TOKEN}",
        }
        res = requests.post(
            "https://api.line.me/v2/bot/message/push",
            headers=headers,
            json=flex_payload,
            timeout=10,
        )
        res.raise_for_status()
        print("[LINE Notifier] 早安卡片推播成功")
        return True
    except Exception as e:
        print(f"[LINE Notifier] LINE 推播失敗（不影響鬧鐘解除）: {e}")
        return False