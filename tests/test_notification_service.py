"""Notification service'in bildirim kaydı + idempotency mantığı için tek self-check.
Gerçek AWS'e bağlanmaz; boto3.resource mock'lanır. Çalıştırma: python tests/test_notification_service.py
"""
import json
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

from botocore.exceptions import ClientError

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src", "notification_service"))
os.environ["NOTIFICATIONS_TABLE"] = "fake-table"
os.environ["PROCESSED_TABLE"] = "fake-processed-table"


def _sqs_event(*orders):
    return {"Records": [{"body": json.dumps(o)} for o in orders]}


class NotificationServiceTest(unittest.TestCase):
    def setUp(self):
        self.table = MagicMock()
        self.processed_table = MagicMock()
        patcher = patch("boto3.resource")
        self.addCleanup(patcher.stop)
        mock_resource = patcher.start()
        mock_resource.return_value.Table.side_effect = [self.table, self.processed_table]

        sys.modules.pop("app", None)
        import app  # noqa: E402
        self.app = app

    def test_her_siparis_icin_bir_bildirim_yazilir(self):
        order = {"orderId": "o1", "productId": "P1", "quantity": 2, "customer": "melike"}
        self.app.handler(_sqs_event(order), None)
        self.table.put_item.assert_called_once()
        item = self.table.put_item.call_args.kwargs["Item"]
        self.assertEqual(item["orderId"], "o1")
        self.assertIn("P1", item["message"])
        self.assertIn("melike", item["message"])

    def test_batch_icindeki_tum_siparisler_islenir(self):
        orders = [
            {"orderId": "o1", "productId": "P1", "quantity": 1, "customer": "a"},
            {"orderId": "o2", "productId": "P2", "quantity": 3, "customer": "b"},
        ]
        self.app.handler(_sqs_event(*orders), None)
        self.assertEqual(self.table.put_item.call_count, 2)

    def test_musteri_belirtilmezse_anonim_yazilir(self):
        order = {"orderId": "o3", "productId": "P1", "quantity": 1}
        self.app.handler(_sqs_event(order), None)
        item = self.table.put_item.call_args.kwargs["Item"]
        self.assertIn("anonim", item["message"])

    def test_ayni_siparis_ikinci_kez_gelirse_tekrar_bildirim_yazilmaz(self):
        order = {"orderId": "o4", "productId": "P1", "quantity": 1, "customer": "melike"}
        self.app.handler(_sqs_event(order), None)
        self.table.put_item.assert_called_once()

        self.processed_table.put_item.side_effect = ClientError(
            {"Error": {"Code": "ConditionalCheckFailedException", "Message": "x"}}, "PutItem"
        )
        self.app.handler(_sqs_event(order), None)
        self.table.put_item.assert_called_once()  # ikinci teslimde hâlâ 1


if __name__ == "__main__":
    unittest.main()
