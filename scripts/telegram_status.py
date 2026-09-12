import json
import os
import sys
import urllib.error
import urllib.request


def _target():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_REPLY_CHAT_ID", "").strip()
    message_id = os.getenv("TELEGRAM_STATUS_MESSAGE_ID", "").strip()
    jm_id = os.getenv("JM_ALBUM_IDS", "").strip()

    if not token or not chat_id or not message_id:
        return None

    return token, chat_id, message_id, jm_id


def edit_status(status: str) -> bool:
    target = _target()

    if target is None:
        print("Telegram status feedback is disabled for this run.")
        return False

    token, chat_id, message_id, jm_id = target

    prefix = f"JM{jm_id}\n" if jm_id else ""
    text = f"{prefix}状态：{status}"

    url = f"https://api.telegram.org/bot{token}/editMessageText"
    payload = json.dumps(
        {
            "chat_id": chat_id,
            "message_id": int(message_id),
            "text": text,
            "disable_web_page_preview": True,
        },
        ensure_ascii=False,
    ).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = response.read().decode("utf-8", errors="replace")
            print(f"Telegram status updated: {body[:300]}")
            return True
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        if "message is not modified" in body:
            print("Telegram status unchanged.")
            return True
        print(f"Warning: Telegram status update failed: HTTP {exc.code}: {body[:500]}")
        return False
    except Exception as exc:
        print(f"Warning: Telegram status update failed: {exc}")
        return False


def main():
    if len(sys.argv) < 2:
        print("Usage: telegram_status.py <status text>")
        return

    edit_status(" ".join(sys.argv[1:]))


if __name__ == "__main__":
    main()
