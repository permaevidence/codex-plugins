import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from lib.telegram_history import completed_entries, user_entry


def incoming(i, text):
    return f'<channel source="telegram" chat_id="17" message_id="{i}">{text}'


def reply(i, text, tool="reply"):
    receipt = {"chat_id": "17", "message_ids": [i], "message_id": i}
    return {"type": "McpToolCall", "server": "telegram-actions", "tool": tool,
            "status": "completed", "id": f"call-{i}-{tool}", "arguments": {"text": text},
            "result": {"structuredContent": receipt}}


class TelegramMessages(unittest.TestCase):
    def test_only_confirmed_messages(self):
        for changes in ({"server": "unrelated"}, {"status": "failed"}, {"tool": "react"},
                        {"result": {"isError": True}}, {"result": {"structuredContent": {"message_ids": []}}}):
            self.assertFalse(completed_entries({**reply(1, "draft"), **changes}))
        self.assertNotEqual(completed_entries(reply(2, "yes"))[0]["telegram_event"],
                            completed_entries(reply(3, "yes"))[0]["telegram_event"])
        self.assertIsNone(user_entry('Example: ' + incoming(1, "hi")))

    def test_live_messages_stop_recovery_and_replay(self):
        with tempfile.TemporaryDirectory() as root:
            env = dict(os.environ, HOME=root)
            state = Path(root) / ".codex/long-term-memory"
            state.mkdir(parents=True)
            (state / "config.json").write_text(json.dumps({
                "enable_user_facts": False, "pending_retry_enabled": False, "enable_attachment_capture": False
            }))
            path = Path(root) / "rollout.jsonl"
            history = state / "history.jsonl"
            hook = {"transcript_path": str(path), "turn_id": "T", "session_id": "S"}
            def run(script, payload):
                subprocess.run([sys.executable, str(PLUGIN / script)], input=json.dumps(payload),
                               text=True, env=env, capture_output=True, check=True)
            def log(data, outer="event_msg"):
                with path.open("a") as out:
                    print(json.dumps({"type": outer, "payload": data}), file=out)
            def live(item):
                run("scripts/record_telegram_item.py", {"item": item, "thread_id": "S",
                    "turn_id": "T", "timestamp": "2026-12-10T12:00:00Z"})
            def contents():
                return [json.loads(line)["content"] for line in history.read_text().splitlines()]
            def user(i, text):
                return {"type": "UserMessage", "content": [{"type": "text", "text": incoming(i, text)}]}

            log({"type": "task_started", "turn_id": "other"})
            log({"type": "item_completed", "turn_id": "other", "item": reply(22, "previous turn")})
            log({"type": "task_started", "turn_id": "T"})
            live(reply(2, "not registered"))
            self.assertFalse(history.exists())
            run("hooks/user_prompt_submit.py", {**hook, "prompt": incoming(1, "start")})
            steps = [user(1, "start"), reply(2, "first reply"), user(3, "follow-up"),
                     reply(4, "final reply"), reply(4, "edited reply", "edit_message")]
            for index, item in enumerate(steps):
                log({"type": "item_completed", "turn_id": "T", "item": item})
                if index < 3:
                    live(item)
            self.assertEqual(contents(), [incoming(1, "start"), "first reply", incoming(3, "follow-up")])
            # The final reply and edit are recovered from the structured receipt
            # even if no live notification arrived, or the wrapper discarded its output.
            run("hooks/stop.py", {**hook, "last_assistant_message": "local transcript note"})
            wanted = [incoming(1, "start"), "first reply", incoming(3, "follow-up"), "final reply", "edited reply"]
            self.assertEqual(contents(), wanted)
            run("hooks/stop.py", hook)
            self.assertEqual(contents(), wanted)
            history.rename(state / "archives/test.jsonl")
            for item in steps:
                live(item)
            self.assertFalse(history.exists())
