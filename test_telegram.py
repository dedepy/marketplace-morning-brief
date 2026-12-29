"""Доставка без обращения к Telegram и без чтения реальных секретов."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from unittest.mock import patch

import main
import telegram_delivery as tg


def incoming(text, chat_id=7, kind="private"):
    return {"message": {
        "from": {"id": chat_id, "is_bot": False},
        "chat": {"type": kind, "id": chat_id},
        "text": text,
    }}


class TelegramTests(unittest.TestCase):
    def test_only_confirmed_private_chat(self):
        updates = [incoming("abc", 9, "group"), incoming("abc"), incoming("другое", 50)]
        self.assertEqual(tg.private_chat(updates, "abc"), 7)
        for invalid in [[], [incoming("abc", 7, "group")], [incoming("abc"), incoming("abc", 9)]]:
            with self.assertRaises(tg.TelegramError):
                tg.private_chat(invalid, "abc")

    @patch("telegram_delivery.credentials")
    @patch("telegram_delivery.api")
    def test_setup_pairs_without_sending(self, api, credentials):
        api.side_effect = [{"username": "sample_bot"}, [incoming("brief-abc")]]
        with patch("telegram_delivery.getpass", return_value="1:test"), \
             patch("telegram_delivery.secrets.token_hex", return_value="abc"), \
             patch("builtins.input", return_value=""), redirect_stdout(io.StringIO()) as out:
            tg.setup()
        self.assertNotIn("1:test", out.getvalue())
        self.assertEqual([call.args[1] for call in api.call_args_list], ["getMe", "getUpdates"])
        saved = credentials.return_value.set_password.call_args.args[2]
        self.assertEqual(json.loads(saved), ["1:test", 7])

    @patch("telegram_delivery.HTTPSConnection")
    def test_api_error_does_not_expose_token(self, connection):
        reply = io.BytesIO(b'{"ok":false,"error_code":401,"description":"1:test"}')
        reply.status = 401
        connection.return_value.getresponse.return_value = reply
        with self.assertRaises(tg.TelegramError) as error:
            tg.api("1:test", "getMe")
        self.assertNotIn("1:test", str(error.exception))

    @patch("telegram_delivery.credentials")
    @patch("telegram_delivery.api")
    def test_send_requires_positive_confirmation_and_never_retries(self, api, credentials):
        credentials.return_value.get_password.return_value = json.dumps(["1:test", 7])
        api.return_value = {"message_id": 1, "chat": {"id": 8}}
        with self.assertRaises(tg.TelegramError):
            tg.send_brief("Проверка")
        api.assert_called_once()

    @patch("telegram_delivery.credentials")
    @patch("telegram_delivery.api")
    def test_reject_oversized_message(self, api, credentials):
        credentials.return_value.get_password.return_value = json.dumps(["1:test", 7])
        with self.assertRaises(tg.TelegramError):
            tg.send_brief("Я" * 4097)
        api.assert_not_called()

    @patch("telegram_delivery.credentials")
    @patch("telegram_delivery.api")
    def test_preview_then_explicit_delivery(self, api, credentials):
        credentials.return_value.get_password.return_value = json.dumps(["1:test", 7])
        api.return_value = {"message_id": 1, "chat": {"id": 7}}
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            with patch("sys.argv", ["main.py"]):
                main.main()
            credentials.assert_not_called()
            api.assert_not_called()
            with patch("sys.argv", ["main.py", "--send"]):
                main.main()
        api.assert_called_once()
        self.assertEqual(api.call_args.args[1], "sendMessage")
        self.assertEqual(api.call_args.kwargs["chat_id"], 7)
        self.assertIn("4 из 12", api.call_args.kwargs["text"])

    def test_telegram_escapes_the_sku(self):
        history = main.load_sales(main.SAMPLE)
        item = main.select_alerts(history)[0]
        sku = "A&B</code>"
        item = replace(item, latest=replace(item.latest, sku=sku))
        text = main.build_brief(history, [item], {sku: "A < B"}, telegram=True)
        self.assertIn("A&amp;B&lt;/code&gt;", text)
        self.assertIn("A &lt; B", text)
