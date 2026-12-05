"""Sets the WhatsApp bot's profile: the picture (assets/logo/yardbird-whatsapp.jpg), About,
description and category, as students see them when they tap the chat's name.

    cd backend && uv run python dev/set_whatsapp_profile.py

Reads WHATSAPP_TOKEN and WHATSAPP_PHONE_NUMBER_ID from the environment, else from the root
.env. Run once per number (Meta's test number, then a real one, docs/notifications-setup.md
step 9). The display name is not set here: a test number is always "Test Number", and a real
number's name goes through Meta's review in WhatsApp Manager.

The picture is the app icon on its ink tile, 640 px, with room for WhatsApp's circle crop;
Meta takes it through the Resumable Upload API (a handle), not as a URL.
"""
import os
import re
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
PICTURE = ROOT / "assets/logo/yardbird-whatsapp.jpg"
GRAPH = os.environ.get("WHATSAPP_API_BASE", "https://graph.facebook.com/v23.0").rstrip("/")
PROFILE = {
    "about": "Campus events, picked for you 🐦",
    "description": "Yardbird finds Harvard events you'll like. Ask what's on, tap I'll go, "
                   "get a reminder before it starts.",
    "vertical": "EDU",
}


def setting(name: str) -> str:
    if os.environ.get(name):
        return os.environ[name].strip()
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        match = re.match(rf"\s*{name}\s*=\s*(.*)", line)
        if match:
            return match.group(1).strip().strip("'\"")
    sys.exit(f"{name} is not set (environment or the root .env)")


def main() -> int:
    token, phone = setting("WHATSAPP_TOKEN"), setting("WHATSAPP_PHONE_NUMBER_ID")
    bearer = {"Authorization": f"Bearer {token}"}
    with httpx.Client(timeout=60) as client:
        app_id = client.get(f"{GRAPH}/debug_token", params={"input_token": token},
                            headers=bearer).raise_for_status().json()["data"]["app_id"]
        blob = PICTURE.read_bytes()
        session = client.post(f"{GRAPH}/{app_id}/uploads", headers=bearer, params={
            "file_name": PICTURE.name, "file_length": len(blob), "file_type": "image/jpeg"}).raise_for_status()
        handle = client.post(f"{GRAPH}/{session.json()['id']}", content=blob, headers={
            "Authorization": f"OAuth {token}", "file_offset": "0"}).raise_for_status().json()["h"]
        client.post(f"{GRAPH}/{phone}/whatsapp_business_profile", headers=bearer, json={
            "messaging_product": "whatsapp", "profile_picture_handle": handle, **PROFILE}).raise_for_status()
        now = client.get(f"{GRAPH}/{phone}/whatsapp_business_profile", headers=bearer,
                         params={"fields": "about,description,vertical"}).raise_for_status().json()["data"][0]
    print(f"set: {now.get('about')} | {now.get('vertical')} | picture uploaded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
