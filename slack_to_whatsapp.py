#!/usr/bin/env python3
"""
Slack → WhatsApp Bridge
Ogni 5 minuti controlla tutti i canali Slack Fusolab
e manda i nuovi messaggi come link al gruppo WhatsApp Fusolab Core.
"""

import os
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
load_dotenv()

SLACK_TOKEN     = os.getenv("SLACK_TOKEN")
WA_BRIDGE_URL   = os.getenv("WA_BRIDGE_URL", "http://localhost:8080/api/send")
WA_GROUP_JID    = os.getenv("WA_GROUP_JID")
SLACK_WORKSPACE = os.getenv("SLACK_WORKSPACE", "fusolab")

STATE_FILE = Path(__file__).parent / "last_check.json"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("slack_to_whatsapp.log"),
        logging.StreamHandler()
    ]
)
log = logging.getLogger(__name__)

client = WebClient(token=SLACK_TOKEN)


def load_state() -> dict:
    """Carica lo stato dell'ultimo controllo per canale."""
    if STATE_FILE.exists():
        with open(STATE_FILE, "r") as f:
            return json.load(f)
    return {}


def save_state(state: dict):
    """Salva lo stato aggiornato."""
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


def get_all_channels() -> list:
    """Recupera tutti i canali pubblici e privati del workspace."""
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
            log.error(f"Errore nel recupero canali: {e}")
            break
    return channels


def get_new_messages(channel_id: str, oldest: str) -> list:
    """Recupera messaggi nuovi in un canale dall'ultimo controllo."""
    try:
        resp = client.conversations_history(
            channel=channel_id,
            oldest=oldest,
            inclusive=False,
            limit=50
        )
        # Filtra solo messaggi normali (no bot, no join/leave)
        msgs = [
            m for m in resp.get("messages", [])
            if m.get("type") == "message" and not m.get("subtype")
        ]
        return msgs
    except SlackApiError as e:
        log.warning(f"Canale {channel_id} non accessibile: {e.response['error']}")
        return []


def build_slack_link(channel_id: str, ts: str) -> str:
    """Costruisce il link diretto al messaggio Slack."""
    ts_clean = ts.replace(".", "")
    return f"https://{SLACK_WORKSPACE}.slack.com/archives/{channel_id}/p{ts_clean}"


def send_to_whatsapp(message: str):
    """Manda un messaggio al gruppo WhatsApp tramite il bridge."""
    try:
        resp = requests.post(WA_BRIDGE_URL, json={
            "recipient": WA_GROUP_JID,
            "message": message
        }, timeout=10)
        if resp.ok:
            log.info(f"✅ Inviato: {message[:60]}...")
        else:
            log.error(f"❌ Errore WA bridge: {resp.text}")
    except requests.RequestException as e:
        log.error(f"❌ Connessione bridge fallita: {e}")


def run():
    """Ciclo principale."""
    log.info("🚀 Slack → WhatsApp avviato")

    state = load_state()
    now_ts = str(datetime.now(timezone.utc).timestamp())

    channels = get_all_channels()
    log.info(f"📋 {len(channels)} canali trovati")

    for ch in channels:
        ch_id   = ch["id"]
        ch_name = ch["name"]
        oldest  = state.get(ch_id, str(time.time() - 300))  # default: ultimi 5 min

        messages = get_new_messages(ch_id, oldest)

        for msg in reversed(messages):  # dal più vecchio al più nuovo
            ts   = msg["ts"]
            user = msg.get("user", "sconosciuto")
            text = msg.get("text", "")[:80]
            link = build_slack_link(ch_id, ts)

            wa_message = (
                f"💬 *#{ch_name}*\n"
                f"{text}{'...' if len(msg.get('text','')) > 80 else ''}\n"
                f"🔗 {link}"
            )
            send_to_whatsapp(wa_message)
            time.sleep(2)  # piccola pausa tra messaggi

        # Aggiorna lo stato con l'ultimo timestamp
        state[ch_id] = now_ts

    save_state(state)
    log.info("✅ Controllo completato")


if __name__ == "__main__":
    run()
