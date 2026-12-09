"""Order service'in doğrulama + SNS yayını mantığı için tek self-check.
Gerçek AWS'e bağlanmaz; boto3 mock'lanır. Çalıştırma: python tests/test_order_service.py
"""
import json
import os
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from unittest.mock import MagicMock, patch

os.environ["ORDERS_TABLE"] = "fake-table"
os.environ["TOPIC_ARN"] = "arn:aws:sns:eu-north-1:000000000000:fake-topic"


def _api_event(body):
    return {"body": json.dumps(body)}


class OrderServiceTest(unittest.TestCase):
    def setUp(self):
        self.table = MagicMock()
        self.sns = MagicMock()
        patcher_ddb = patch("boto3.resource")
        patcher_sns = patch("boto3.client")
        self.addCleanup(patcher_ddb.stop)
        self.addCleanup(patcher_sns.stop)
        mock_resource = patcher_ddb.start()
        mock_resource.return_value.Table.return_value = self.table
        mock_client = patcher_sns.start()
        mock_client.return_value = self.sns

        path = os.path.join(os.path.dirname(__file__), "..", "src", "order_service", "app.py")
        spec = spec_from_file_location("order_service_app", path)
        self.app = module_from_spec(spec)
        spec.loader.exec_module(self.app)

    def test_gecerli_siparis_201_doner_ve_yayinlanir(self):
        resp = self.app.handler(_api_event({"productId": "P1", "quantity": 2}), None)
        self.assertEqual(resp["statusCode"], 201)
        self.table.put_item.assert_called_once()
        self.sns.publish.assert_called_once()
        body = json.loads(resp["body"])
        self.assertEqual(body["productId"], "P1")
        self.assertEqual(body["status"], "CREATED")

    def test_productid_eksikse_400_doner_ve_yayinlanmaz(self):
        resp = self.app.handler(_api_event({"quantity": 2}), None)
        self.assertEqual(resp["statusCode"], 400)
        self.table.put_item.assert_not_called()
        self.sns.publish.assert_not_called()

    def test_negatif_quantity_400_doner(self):
        resp = self.app.handler(_api_event({"productId": "P1", "quantity": -1}), None)
        self.assertEqual(resp["statusCode"], 400)
        self.sns.publish.assert_not_called()

    def test_kesirli_quantity_400_doner(self):
        resp = self.app.handler(_api_event({"productId": "P1", "quantity": 1.5}), None)
        self.assertEqual(resp["statusCode"], 400)
        self.table.put_item.assert_not_called()

    def test_gecersiz_json_400_ve_cors_basligi_doner(self):
        resp = self.app.handler({"body": "{"}, None)
        self.assertEqual(resp["statusCode"], 400)
        self.assertEqual(resp["headers"]["Access-Control-Allow-Origin"], "*")
        self.sns.publish.assert_not_called()

    def test_yayin_hatasi_500_ve_cors_basligi_doner(self):
        self.sns.publish.side_effect = RuntimeError("publish failed")
        resp = self.app.handler(_api_event({"productId": "P1", "quantity": 1}), None)
        self.assertEqual(resp["statusCode"], 500)
        self.assertEqual(resp["headers"]["Access-Control-Allow-Origin"], "*")
        self.assertEqual(json.loads(resp["body"])["type"], "RuntimeError")


if __name__ == "__main__":
    unittest.main()
