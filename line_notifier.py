import os
from datetime import datetime
import boto3
from botocore.exceptions import BotoCoreError, ClientError
import requests
from dotenv import load_dotenv

load_dotenv()

def upload_image_to_s3(image_path: str) -> str | None:
    """上傳圖片到 S3 並回傳公開 HTTPS 網址"""
    bucket_name = os.getenv("S3_BUCKET_NAME")
    region = os.getenv("AWS_REGION", "ap-southeast-2")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    object_key = f"wakeups/wakeup_{timestamp}.jpg"

    try:
        s3_client = boto3.client(
            "s3",
            aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID"),
            aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY"),
            region_name=region,
        )
        s3_client.upload_file(
            Filename=image_path,
            Bucket=bucket_name,
            Key=object_key,
            ExtraArgs={"ContentType": "image/jpeg"},
        )
        return f"https://{bucket_name}.s3.{region}.amazonaws.com/{object_key}"
    except (BotoCoreError, ClientError, FileNotFoundError) as e:
        print(f"❌ S3 上傳失敗：{e}")
        return None


def send_wakeup_card(
    image_path: str,
    wakeup_time: str,
    task_name: str,
    temp: float | None,
    humidity: float | None,
) -> bool:
    """上傳通關照片並推播包含實際起床資訊的 LINE Flex Message。"""
    image_url = upload_image_to_s3(image_path)
    if image_url is None:
        return False

    token = os.getenv("LINE_CHANNEL_ACCESS_TOKEN")
    user_id = os.getenv("LINE_USER_ID")
    if not token or not user_id:
        print("❌ LINE 通知設定不完整，請設定 LINE_CHANNEL_ACCESS_TOKEN 與 LINE_USER_ID。")
        return False

    temp_text = f"{temp:.1f}°C" if temp is not None else "N/A"
    humidity_text = f"{humidity:.1f}%" if humidity is not None else "N/A"
    payload = {
        "to": user_id,
        "messages": [
            {
                "type": "flex",
                "altText": "☀️ 早安打卡成功！",
                "contents": {
                    "type": "bubble",
                    "hero": {
                        "type": "image",
                        "url": image_url,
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
                                "text": "☀️ 早安打卡成功！",
                                "weight": "bold",
                                "size": "lg",
                            },
                            {
                                "type": "text",
                                "text": f"起床時間：{wakeup_time}",
                                "size": "sm",
                                "color": "#555555",
                                "margin": "md",
                            },
                            {
                                "type": "text",
                                "text": f"完成任務：{task_name}",
                                "size": "sm",
                                "color": "#555555",
                                "margin": "sm",
                            },
                            {
                                "type": "text",
                                "text": f"室內溫濕度：{temp_text} / {humidity_text}",
                                "size": "sm",
                                "color": "#555555",
                                "margin": "sm",
                            },
                        ],
                    },
                },
            }
        ],
    }

    try:
        response = requests.post(
            "https://api.line.me/v2/bot/message/push",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            },
            json=payload,
            timeout=10,
        )
        response.raise_for_status()
    except requests.RequestException as e:
        print(f"❌ LINE 推播失敗：{e}")
        return False

    print("✅ LINE 早安打卡推播成功！")
    return True


def send_test_line_card(image_url: str):
    """發送測試版 LINE Flex Message 早安打卡卡片"""
    token = os.getenv("LINE_CHANNEL_ACCESS_TOKEN")
    user_id = os.getenv("LINE_USER_ID")

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
    }
    payload = {
        "to": user_id,
        "messages": [
            {
                "type": "flex",
                "altText": "☀️ 早安打卡測試成功！",
                "contents": {
                    "type": "bubble",
                    "hero": {
                        "type": "image",
                        "url": image_url,
                        "size": "full",
                        "aspectRatio": "4:3",
                        "aspectMode": "cover",
                    },
                    "body": {
                        "type": "box",
                        "layout": "vertical",
                        "contents": [
                            {"type": "text", "text": "☀️ 早安打卡成功！", "weight": "bold", "size": "lg"},
                            {"type": "text", "text": "任務：雙手舉高伸展 (測試)", "size": "sm", "color": "#555555", "margin": "md"},
                            {"type": "text", "text": "室內溫濕度：24.5°C / 65%", "size": "sm", "color": "#555555", "margin": "sm"},
                        ],
                    },
                },
            }
        ],
    }

    res = requests.post("https://api.line.me/v2/bot/message/push", headers=headers, json=payload, timeout=10)
    print(f"LINE API 回應狀態碼：{res.status_code}")
    if res.status_code != 200:
        print(f"❌ LINE 推播錯誤：{res.text}")
    else:
        print("✅ LINE 推播成功！請檢查手機 LINE 訊息。")

if __name__ == "__main__":
    test_img = "wakeup.jpg"
    print("1. 開始測試上傳圖片至 AWS S3...")
    url = upload_image_to_s3(test_img)

    if url:
        print(f"✅ S3 上傳成功！公開網址：\n{url}")
        print("\n2. 開始測試發送 LINE Flex Message...")
        send_test_line_card(url)
