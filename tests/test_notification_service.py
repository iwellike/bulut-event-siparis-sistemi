"""Notification service'in bildirim kaydı + idempotency mantığı için tek self-check.
Gerçek AWS'e bağlanmaz; boto3.resource mock'lanır. Çalıştırma: python tests/test_notification_service.py
"""
import json
import os
from importlib.util import module_from_spec, spec_from_file_location
import unittest
from unittest.mock import MagicMock, patch

from botocore.exceptions import ClientError

os.environ["NOTIFICATIONS_TABLE"] = "fake-table"
os.environ["PROCESSED_TABLE"] = "fake-processed-table"


def _sqs_event(*orders):
    return {"Records": [{"body": json.dumps(o)} for o in orders]}


class NotificationServiceTest(unittest.TestCase):
    def setUp(self):
        self.table = MagicMock()
        self.client = MagicMock()
        patcher = patch("boto3.resource")
        self.addCleanup(patcher.stop)
        mock_resource = patcher.start()
        mock_resource.return_value.Table.return_value = self.table
        self.table.meta.client = self.client

        path = os.path.join(os.path.dirname(__file__), "..", "src", "notification_service", "app.py")
        spec = spec_from_file_location("notification_service_app", path)
        self.app = module_from_spec(spec)
        spec.loader.exec_module(self.app)

    def test_her_siparis_icin_bir_bildirim_yazilir(self):
        order = {"orderId": "o1", "productId": "P1", "quantity": 2, "customer": "melike"}
        self.app.handler(_sqs_event(order), None)
        self.client.transact_write_items.assert_called_once()
        actions = self.client.transact_write_items.call_args.kwargs["TransactItems"]
        self.assertEqual(len(actions), 2)
        self.assertEqual(actions[0]["Put"]["Item"]["idempotencyKey"], {"S": "notification:o1"})
        notification = actions[1]["Put"]["Item"]
        self.assertEqual(notification["orderId"], {"S": "o1"})
        self.assertIn("P1", notification["message"]["S"])
        self.assertIn("melike", notification["message"]["S"])

    def test_batch_icindeki_tum_siparisler_islenir(self):
        orders = [
            {"orderId": "o1", "productId": "P1", "quantity": 1, "customer": "a"},
            {"orderId": "o2", "productId": "P2", "quantity": 3, "customer": "b"},
        ]
        self.app.handler(_sqs_event(*orders), None)
        self.assertEqual(self.client.transact_write_items.call_count, 2)

    def test_musteri_belirtilmezse_anonim_yazilir(self):
        order = {"orderId": "o3", "productId": "P1", "quantity": 1}
        self.app.handler(_sqs_event(order), None)
        notification = self.client.transact_write_items.call_args.kwargs["TransactItems"][1]["Put"]["Item"]
        self.assertIn("anonim", notification["message"]["S"])

    def test_ayni_siparis_ikinci_kez_gelirse_tekrar_bildirim_yazilmaz(self):
        order = {"orderId": "o4", "productId": "P1", "quantity": 1, "customer": "melike"}
        self.app.handler(_sqs_event(order), None)
        self.client.transact_write_items.assert_called_once()

        self.client.transact_write_items.side_effect = ClientError(
            {
                "Error": {"Code": "TransactionCanceledException", "Message": "x"},
                "CancellationReasons": [
                    {"Code": "ConditionalCheckFailed"}, {"Code": "None"}
                ],
            },
            "TransactWriteItems",
        )
        self.app.handler(_sqs_event(order), None)
        self.assertEqual(self.client.transact_write_items.call_count, 2)


if __name__ == "__main__":
    unittest.main()
