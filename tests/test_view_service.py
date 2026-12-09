"""View service'in salt-okunur GET mantığı için tek self-check.
Gerçek AWS'e bağlanmaz; boto3 mock'lanır. Çalıştırma: python tests/test_view_service.py
"""
import json
import os
from importlib.util import module_from_spec, spec_from_file_location
import unittest
from decimal import Decimal
from unittest.mock import MagicMock, patch

os.environ["ORDERS_TABLE"] = "fake-orders"
os.environ["STOCK_TABLE"] = "fake-stock"
os.environ["NOTIFICATIONS_TABLE"] = "fake-notifications"
os.environ["PROCESSED_TABLE"] = "fake-processed"
os.environ["STOCK_QUEUE_URL"] = "https://sqs.fake/stock-queue"
os.environ["NOTIFICATION_QUEUE_URL"] = "https://sqs.fake/notification-queue"
os.environ["STOCK_DLQ_ALARM"] = "fake-StockDLQAlarm"
os.environ["NOTIFICATION_DLQ_ALARM"] = "fake-NotificationDLQAlarm"
os.environ["STOCK_BACKLOG_ALARM"] = "fake-StockQueueBacklogAlarm"
os.environ["NOTIFICATION_BACKLOG_ALARM"] = "fake-NotificationQueueBacklogAlarm"


class ViewServiceTest(unittest.TestCase):
    def setUp(self):
        self.orders_table = MagicMock()
        self.stock_table = MagicMock()
        self.notifications_table = MagicMock()
        self.processed_table = MagicMock()
        patcher = patch("boto3.resource")
        self.addCleanup(patcher.stop)
        mock_resource = patcher.start()
        mock_resource.return_value.Table.side_effect = [
            self.orders_table, self.stock_table, self.notifications_table, self.processed_table,
        ]

        self.sqs = MagicMock()
        patcher_sqs = patch("boto3.client")
        self.addCleanup(patcher_sqs.stop)
        mock_client = patcher_sqs.start()
        mock_client.return_value = self.sqs

        path = os.path.join(os.path.dirname(__file__), "..", "src", "view_service", "app.py")
        spec = spec_from_file_location("view_service_app", path)
        self.app = module_from_spec(spec)
        spec.loader.exec_module(self.app)

    def test_orders_en_yeniden_eskiye_siralanir(self):
        self.orders_table.scan.return_value = {"Items": [
            {"orderId": "1", "createdAt": "2026-01-01T00:00:00"},
            {"orderId": "2", "createdAt": "2026-01-02T00:00:00"},
        ]}
        resp = self.app.handler({"path": "/orders"}, None)
        self.assertEqual(resp["statusCode"], 200)
        body = json.loads(resp["body"])
        self.assertEqual(body[0]["orderId"], "2")

    def test_decimal_json_serilestirilebilir(self):
        self.stock_table.scan.return_value = {"Items": [
            {"productId": "P1", "quantity": Decimal("85")},
        ]}
        resp = self.app.handler({"path": "/stock"}, None)
        body = json.loads(resp["body"])
        self.assertEqual(body[0]["quantity"], 85)

    def test_bilinmeyen_yol_404_doner(self):
        resp = self.app.handler({"path": "/nope"}, None)
        self.assertEqual(resp["statusCode"], 404)

    def test_queues_her_kuyruk_icin_mesaj_sayisini_doner(self):
        self.sqs.get_queue_attributes.return_value = {
            "Attributes": {"ApproximateNumberOfMessages": "3"}
        }
        resp = self.app.handler({"path": "/queues"}, None)
        body = json.loads(resp["body"])
        self.assertEqual(body["stock"], 3)
        self.assertEqual(body["notifications"], 3)

    def test_alarms_isimden_anahtara_dogru_eslenir(self):
        self.sqs.describe_alarms.return_value = {"MetricAlarms": [
            {"AlarmName": "fake-StockDLQAlarm", "StateValue": "OK"},
            {"AlarmName": "fake-NotificationDLQAlarm", "StateValue": "ALARM"},
            {"AlarmName": "fake-StockQueueBacklogAlarm", "StateValue": "OK"},
            {"AlarmName": "fake-NotificationQueueBacklogAlarm", "StateValue": "INSUFFICIENT_DATA"},
        ]}
        resp = self.app.handler({"path": "/alarms"}, None)
        body = json.loads(resp["body"])
        self.assertEqual(body["stockDlq"], "OK")
        self.assertEqual(body["notificationDlq"], "ALARM")
        self.assertEqual(body["stockBacklog"], "OK")
        self.assertEqual(body["notificationBacklog"], "INSUFFICIENT_DATA")

    def test_order_status_servis_islemlerini_doner(self):
        self.processed_table.get_item.side_effect = [
            {"Item": {"outcome": "STOCK_DECREMENTED"}},
            {"Item": {"outcome": "NOTIFICATION_CREATED"}},
        ]
        resp = self.app.handler({"path": "/order-status", "queryStringParameters": {"orderId": "o1"}}, None)
        self.assertEqual(resp["statusCode"], 200)
        self.assertEqual(json.loads(resp["body"]), {
            "orderId": "o1",
            "stock": "STOCK_DECREMENTED",
            "notification": "NOTIFICATION_CREATED",
        })

    def test_order_status_orderid_yoksa_400_doner(self):
        resp = self.app.handler({"path": "/order-status", "queryStringParameters": {}}, None)
        self.assertEqual(resp["statusCode"], 400)


if __name__ == "__main__":
    unittest.main()
