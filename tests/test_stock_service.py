"""Stock service'in koşullu stok düşürme + idempotency mantığı için tek self-check.
Gerçek AWS'e bağlanmaz; boto3.resource mock'lanır. Çalıştırma: python tests/test_stock_service.py
"""
import json
import os
from importlib.util import module_from_spec, spec_from_file_location
import unittest
from unittest.mock import MagicMock, patch

from botocore.exceptions import ClientError

os.environ["STOCK_TABLE"] = "fake-table"
os.environ["PROCESSED_TABLE"] = "fake-processed-table"


def _sqs_event(order):
    return {"Records": [{"body": json.dumps(order)}]}


def _transaction_canceled(*codes):
    return ClientError(
        {
            "Error": {"Code": "TransactionCanceledException", "Message": "x"},
            "CancellationReasons": [{"Code": code} for code in codes],
        },
        "TransactWriteItems",
    )


class StockServiceTest(unittest.TestCase):
    def setUp(self):
        self.table = MagicMock()
        self.client = MagicMock()
        patcher = patch("boto3.resource")
        self.addCleanup(patcher.stop)
        mock_resource = patcher.start()
        mock_resource.return_value.Table.return_value = self.table
        self.table.meta.client = self.client

        path = os.path.join(os.path.dirname(__file__), "..", "src", "stock_service", "app.py")
        spec = spec_from_file_location("stock_service_app", path)
        self.app = module_from_spec(spec)
        spec.loader.exec_module(self.app)

    def test_yeterli_stok_dusurulur(self):
        self.app.handler(_sqs_event({"orderId": "o1", "productId": "P1", "quantity": 2}), None)
        self.client.transact_write_items.assert_called_once()
        actions = self.client.transact_write_items.call_args.kwargs["TransactItems"]
        self.assertEqual(len(actions), 2)
        self.assertEqual(actions[0]["Put"]["Item"]["idempotencyKey"], {"S": "stock:o1"})
        self.assertEqual(actions[1]["Update"]["ExpressionAttributeValues"][":q"], {"N": "2"})

    def test_yetersiz_stok_hata_yutulur(self):
        self.client.transact_write_items.side_effect = [
            _transaction_canceled("None", "ConditionalCheckFailed"), None
        ]
        try:
            self.app.handler(_sqs_event({"orderId": "o2", "productId": "P1", "quantity": 999}), None)
        except ClientError:
            self.fail("Yetersiz stok durumu SQS yeniden denemesine neden olmamalı")

    def test_baska_hata_yukari_firlatilir(self):
        self.client.transact_write_items.side_effect = ClientError(
            {"Error": {"Code": "ProvisionedThroughputExceededException", "Message": "x"}},
            "TransactWriteItems",
        )
        with self.assertRaises(ClientError):
            self.app.handler(_sqs_event({"orderId": "o3", "productId": "P1", "quantity": 1}), None)

    def test_ayni_siparis_ikinci_kez_gelirse_stok_tekrar_dusmez(self):
        order = {"orderId": "o4", "productId": "P1", "quantity": 2}
        self.app.handler(_sqs_event(order), None)
        self.client.transact_write_items.assert_called_once()

        self.client.transact_write_items.side_effect = _transaction_canceled(
            "ConditionalCheckFailed", "None"
        )
        self.app.handler(_sqs_event(order), None)
        self.assertEqual(self.client.transact_write_items.call_count, 2)


if __name__ == "__main__":
    unittest.main()
