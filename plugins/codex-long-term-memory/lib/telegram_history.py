"""Read user messages and confirmed Telegram deliveries for one Codex turn."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ENVELOPE = re.compile(r'^<channel source="telegram" chat_id="(-?\d+)" message_id="(\d+)"')


def user_entry(text: str) -> dict | None:
    match = ENVELOPE.match(text)
    if not match:
        return None
    chat_id, message_id = match.groups()
    return {"role": "user", "content": text, "telegram_event": f"{chat_id}:user:{message_id}"}


def completed_entries(item: dict) -> list[dict]:
    kind = str(item.get("type", "")).lower()
    if kind == "usermessage":
        return user_blocks(item.get("content", []))
    if kind != "mcptoolcall" or item.get("server") != "telegram-actions":
        return []
    tool = item.get("tool")
    if tool not in ("reply", "edit_message") or item.get("status") != "completed":
        return []
    result = item.get("result") or {}
    if result.get("isError"):
        return []
    receipt = result.get("structuredContent")
    if not isinstance(receipt, dict):
        # Some app-server versions expose MCP content blocks only.
        blocks = result.get("content") or []
        if len(blocks) != 1 or blocks[0].get("type") != "text":
            return []
        try:
            receipt = json.loads(blocks[0]["text"])
        except (ValueError, KeyError, TypeError):
            return []
        if not isinstance(receipt, dict):
            return []
    chat = receipt.get("chat_id")
    ids = receipt.get("message_ids") if tool == "reply" else [receipt.get("message_id")]
    if not chat or not isinstance(ids, list) or not ids or not all(type(i) is int for i in ids):
        return []
    text = (item.get("arguments") or {}).get("text")
    if not isinstance(text, str) or not text.strip():
        return []
    key = f"{chat}:{tool}:{ids[0]}"
    if tool == "edit_message":
        if not item.get("id"):
            return []
        key += ":" + item["id"]
    return [{"role": "assistant", "content": text, "telegram_event": key,
             "telegram_action": tool, "telegram_message_ids": ids}]


def user_blocks(blocks: list) -> list[dict]:
    entries = []
    for block in blocks:
        if isinstance(block, dict) and block.get("type") in ("text", "input_text"):
            entry = user_entry(str(block.get("text", "")))
            if entry:
                entries.append(entry)
    return entries


def turn_entries(payload: dict[str, Any]) -> list[dict]:
    path = payload.get("transcript_path") or payload.get("transcriptPath")
    target = payload.get("turn_id") or payload.get("turnId")
    if not path or not target or not Path(path).is_file():
        return []
    entries = []
    seen = set()
    active = False
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if "task_started" not in line and "telegram" not in line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            data = row.get("payload") or {}
            kind = data.get("type")
            if row.get("type") == "event_msg" and kind == "task_started":
                if active and data.get("turn_id") != target:
                    break
                active = data.get("turn_id") == target
            if row.get("type") == "event_msg" and kind == "item_completed" and data.get("turn_id") == target:
                batch = completed_entries(data.get("item") or {})
            elif active and row.get("type") == "response_item" and data.get("role") == "user":
                batch = user_blocks(data.get("content", []))
            else:
                continue
            for entry in batch:
                if entry["telegram_event"] in seen:
                    continue
                seen.add(entry["telegram_event"])
                if row.get("timestamp"):
                    entry["timestamp"] = row["timestamp"]
                entries.append(entry)
    return entries
