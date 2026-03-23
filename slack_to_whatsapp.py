#!/usr/bin/env python3
"""
Slack → WhatsApp Bridge
Ogni 5 minuti controlla tutti i canali Slack Fusolab
e manda i nuovi messaggi come link al gruppo WhatsApp Fusolab Core.
"""

import os
import sys
import json
import time
import logging
import requests
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

# --- Config ---
ENV_FILE = Path(__file__).parent / ".env"
load_dotenv(ENV_FILE)

SLACK_TOKEN     = os.getenv("SLACK_TOKEN")
WA_BRIDGE_URL   = os.getenv("WA_BRIDGE_URL", "http://localhost:8080/api/send")
WA_GROUP_JID    = os.getenv("WA_GROUP_JID")
SLACK_WORKSPACE = os.getenv("SLACK_WORKSPACE", "fusolab")

STATE_FILE = Path(__file__).parent / "last_check.json"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(Path(__file__).parent / "slack_to_whatsapp.log", encoding="utf-8"),
        logging.StreamHandler(stream=open(sys.stdout.fileno(), mode='w', encoding='utf-8', closefd=False))
    ]
)
log = logging.getLogger(__name__)

client = WebClient(token=SLACK_TOKEN)


def load_state() -> dict:
    if STATE_FILE.exists():
        with open(STATE_FILE, "r") as f:
            return json.load(f)
    return {}


def save_state(state: dict):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


def get_all_channels() -> list:
    channels = []
    cursor = None
    while True:
        try:
            resp = client.conversations_list(
                types="public_channel,private_channel",
                limit=200,
                cursor=cursor
            )
            channels.extend(resp["channels"])
            cursor = resp.get("response_metadata", {}).get("next_cursor")
            if not cursor:
                break
        except SlackApiError as e:
            log.error(f"Errore nel recupero canali: {e.response['error']}")
            break
    return channels


def get_new_messages(channel_id: str, oldest: str) -> list:
    try:
        resp = client.conversations_history(
            channel=channel_id,
            oldest=oldest,
            inclusive=False,
            limit=50
        )
        return [
            m for m in resp.get("messages", [])
            if m.get("type") == "message" and not m.get("subtype")
        ]
    except SlackApiError as e:
        log.warning(f"Canale {channel_id} non accessibile: {e.response['error']}")
        return []


def get_user_name(user_id: str) -> str:
    try:
        resp = client.users_info(user=user_id)
        profile = resp["user"]["profile"]
        return profile.get("display_name") or profile.get("real_name", user_id)
    except SlackApiError:
        return user_id


def send_to_whatsapp(message: str):
    try:
        resp = requests.post(WA_BRIDGE_URL, json={
            "recipient": WA_GROUP_JID,
            "message": message
        }, timeout=10)
        if resp.ok:
            log.info(f"Inviato: {message[:60]}...")
        else:
            log.error(f"Errore WA bridge: {resp.text}")
    except requests.RequestException as e:
        log.error(f"Connessione bridge fallita: {e}")


def run():
    log.info("Slack -> WhatsApp avviato")

    state = load_state()
    now_ts = str(datetime.now(timezone.utc).timestamp())

    channels = get_all_channels()
    log.info(f"{len(channels)} canali trovati")

    for ch in channels:
        ch_id   = ch["id"]
        ch_name = ch["name"]
        oldest  = state.get(ch_id, str(time.time() - 3600))

        messages = get_new_messages(ch_id, oldest)

        for msg in reversed(messages):
            ts        = msg["ts"]
            full_text = msg.get("text", "")
            text      = full_text[:80] + ("..." if len(full_text) > 80 else "")
            user_name = get_user_name(msg.get("user", ""))

            wa_message = (
                f"*#{ch_name}*\n"
                f"*{user_name}*\n"
                f"{text}"
            )
            send_to_whatsapp(wa_message)
            time.sleep(2)

        state[ch_id] = now_ts

    save_state(state)
    log.info("Controllo completato")


if __name__ == "__main__":
    run()
