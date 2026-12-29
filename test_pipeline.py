"""Проверки от файла на диске до запроса в Telegram. Внешние сервисы заменены."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import main

HEADER = "date,sku,orders,revenue,ads,stock,note"
DAY_1 = "2026-12-25,CUP,10,5000,300,120,"
DAY_2 = "2026-12-26,CUP,10,5000,300,14,Ждём приёмку на складе."


def response(body, status=200):
    stream = io.BytesIO(json.dumps(body).encode())
    stream.status = status
    return stream


class PipelineTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.csv = Path(folder.name) / "продажи.csv"
        self.write_rows(DAY_1, DAY_2)
        self.ollama = self.mock_client("advice.HTTPConnection")
        self.telegram = self.mock_client("telegram_delivery.HTTPSConnection")
        self.telegram.getresponse.return_value = response({
            "ok": True, "result": {"message_id": 12, "chat": {"id": 7}},
        })

    def mock_client(self, target):
        client = patch(target)
        self.addCleanup(client.stop)
        return client.start().return_value

    def write_rows(self, *rows):
        self.csv.write_text("\n".join([HEADER, *rows]), encoding="utf-8-sig")

    def invoke(self, *, error=False):
        out, err = io.StringIO(), io.StringIO()
        with (
            patch("sys.argv", ["main.py", str(self.csv), "--ai", "--send"]),
            patch("telegram_delivery.credentials") as store,
            redirect_stdout(out), redirect_stderr(err),
        ):
            store.return_value.get_password.return_value = json.dumps(["1:demo", 7])
            if error:
                with self.assertRaises(SystemExit) as result:
                    main.main()
                self.assertEqual(result.exception.code, 1)
            else:
                main.main()
        return out.getvalue(), err.getvalue()

    def sent_text(self):
        self.telegram.request.assert_called_once()
        method, route, body, _ = self.telegram.request.call_args.args
        self.assertEqual(method, "POST")
        self.assertTrue(route.endswith("/sendMessage"))
        payload = json.loads(body)
        self.assertEqual(payload["chat_id"], 7)
        return payload["text"]

    def test_unordered_csv_to_telegram(self):
        self.write_rows(DAY_2, DAY_1)
        event = {"N1": {"event": "arrival", "quote": "Ждём приёмку"}}
        self.ollama.getresponse.return_value = response({
            "done": True, "message": {"content": json.dumps(event)},
        })
        _, status = self.invoke()
        text = self.sent_text()
        self.ollama.request.assert_called_once()
        self.assertIn("26.12.2026", text)
        self.assertIn("14 шт. (1,4 дня)", text)
        self.assertIn("срок приёмки", text)
        self.assertNotIn("Ждём приёмку", text)
        self.assertIn("подтвердил отправку", status)

    def test_invalid_export_stops_before_both_services(self):
        cases = [
            ([DAY_1, DAY_2, DAY_2], "повтор"),
            ([DAY_1, DAY_2, DAY_1.replace("CUP", "JAR")], "нет данных"),
            ([DAY_1, DAY_2.replace("5000", "-1")], "отрицательное"),
            ([DAY_1, DAY_2.replace("26,", "27,")], "последовательных"),
            ([DAY_1, DAY_2.replace("CUP", '"A\nB"')], "одну строку"),
            ([DAY_1, DAY_2.replace("2026-12-26", "20261226")], "ГГГГ-ММ-ДД"),
        ]
        for rows, reason in cases:
            with self.subTest(reason=reason):
                self.write_rows(*rows)
                out, err = self.invoke(error=True)
                self.assertEqual(out, "")
                self.assertIn(reason, err)
        self.ollama.request.assert_not_called()
        self.telegram.request.assert_not_called()

    def test_timeout_keeps_the_alert(self):
        self.ollama.getresponse.side_effect = TimeoutError
        _, status = self.invoke()
        self.assertIn("Применены правила", status)
        text = self.sent_text()
        self.assertIn("CUP", text)
        self.assertIn("ближайшей поставки", text)

    def test_no_alerts_no_ai(self):
        self.write_rows(DAY_1, DAY_2.replace(",14,", ",100,"))
        self.invoke()
        self.ollama.request.assert_not_called()
        text = self.sent_text()
        self.assertIn("0 из 1", text)
        self.assertNotIn("Срочно", text)
        self.assertNotIn("Проверить", text)

    def test_store_share_uses_totals_not_average_of_percentages(self):
        self.write_rows(
            "2026-12-25,A,10,1000,100,150,",
            "2026-12-25,B,10,4000,300,150,",
            "2026-12-26,A,10,1000,500,140,",
            "2026-12-26,B,10,4000,0,140,",
        )
        self.invoke()
        text = self.sent_text()
        self.assertIn("ДРР: 10%", text)  # 500 / 5000, а не среднее 50% и 0%.
        self.assertIn("ДРР 50%", text)
        self.assertIn("1 из 2", text)

    def test_rounding_does_not_hide_a_crossed_limit(self):
        self.write_rows(
            "2026-12-25,SKU,500,30000,4500,3999,",
            "2026-12-26,SKU,500,30000,4501,3499,",
        )
        self.invoke()
        text = self.sent_text()
        self.assertIn("менее 7 дней", text)
        self.assertIn("выше 15%", text)

    def test_delivery_timeout_keeps_preview_without_second_send(self):
        self.ollama.getresponse.side_effect = ConnectionRefusedError
        self.telegram.getresponse.side_effect = TimeoutError("1:demo")
        out, err = self.invoke(error=True)
        self.assertIn("CUP", out)
        self.assertIn("Нет подтверждения", err)
        self.assertNotIn("1:demo", out + err)
        self.telegram.request.assert_called_once()
