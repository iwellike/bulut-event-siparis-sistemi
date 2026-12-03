"""Stock service'in koşullu stok düşürme mantığı için tek self-check.
Gerçek AWS'e bağlanmaz; boto3.resource mock'lanır. Çalıştırma: python tests/test_stock_service.py
"""
import json
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

from botocore.exceptions import ClientError

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src", "stock_service"))
os.environ["STOCK_TABLE"] = "fake-table"


def _sqs_event(order):
    return {"Records": [{"body": json.dumps(order)}]}


class StockServiceTest(unittest.TestCase):
    def setUp(self):
        self.table = MagicMock()
        patcher = patch("boto3.resource")
        self.addCleanup(patcher.stop)
        mock_resource = patcher.start()
        mock_resource.return_value.Table.return_value = self.table

        sys.modules.pop("app", None)
        import app  # noqa: E402  (mock yerleştikten sonra import edilmeli)
        self.app = app

    def test_yeterli_stok_dusurulur(self):
        self.app.handler(_sqs_event({"orderId": "o1", "productId": "P1", "quantity": 2}), None)
        self.table.update_item.assert_called_once()
        self.assertEqual(
            self.table.update_item.call_args.kwargs["ExpressionAttributeValues"][":q"], 2
        )

    def test_yetersiz_stok_hata_yutulur(self):
        self.table.update_item.side_effect = ClientError(
            {"Error": {"Code": "ConditionalCheckFailedException", "Message": "x"}}, "UpdateItem"
        )
        try:
            self.app.handler(_sqs_event({"orderId": "o2", "productId": "P1", "quantity": 999}), None)
        except ClientError:
            self.fail("Yetersiz stok durumunda ConditionalCheckFailedException yukarı fırlatılmamalı")

    def test_baska_hata_yukari_firlatilir(self):
        self.table.update_item.side_effect = ClientError(
            {"Error": {"Code": "ProvisionedThroughputExceededException", "Message": "x"}}, "UpdateItem"
        )
        with self.assertRaises(ClientError):
            self.app.handler(_sqs_event({"orderId": "o3", "productId": "P1", "quantity": 1}), None)


if __name__ == "__main__":
    unittest.main()
