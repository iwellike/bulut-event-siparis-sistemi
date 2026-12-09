import json
import os

import boto3
from botocore.exceptions import ClientError

dynamodb = boto3.resource("dynamodb")
stock_table = dynamodb.Table(os.environ["STOCK_TABLE"])
STOCK_TABLE = os.environ["STOCK_TABLE"]
PROCESSED_TABLE = os.environ["PROCESSED_TABLE"]


def handler(event, context):
    for record in event["Records"]:
        order = json.loads(record["body"])
        order_id = order["orderId"]
        product_id = order["productId"]
        quantity = order["quantity"]

        try:
            _transact_stock_update(order_id, product_id, quantity)
            print(f"Stok düşüldü: {product_id} -{quantity} (sipariş {order_id})")
        except ClientError as e:
            if e.response["Error"]["Code"] != "TransactionCanceledException":
                raise
            reasons = e.response.get("CancellationReasons", [])
            if reasons and reasons[0].get("Code") == "ConditionalCheckFailed":
                print(f"Zaten işlenmiş, atlanıyor (idempotent): sipariş {order_id}")
            elif len(reasons) > 1 and reasons[1].get("Code") == "ConditionalCheckFailed":
                _record_insufficient_stock(order_id, product_id, quantity)
                print(f"Yetersiz stok: {product_id} (sipariş {order_id})")
            else:
                raise


def _transact_stock_update(order_id, product_id, quantity):
    # table.meta.client zaten Python değerlerini DynamoDB tipine otomatik
    # çevirir (resource katmanının event hook'ları); burada TypeSerializer
    # ile elle serileştirmek çifte dönüşüme (örn. sayı -> Map) yol açar.
    stock_table.meta.client.transact_write_items(TransactItems=[
        {"Put": {
            "TableName": PROCESSED_TABLE,
            "Item": {"idempotencyKey": f"stock:{order_id}", "outcome": "STOCK_DECREMENTED"},
            "ConditionExpression": "attribute_not_exists(idempotencyKey)",
        }},
        {"Update": {
            "TableName": STOCK_TABLE,
            "Key": {"productId": product_id},
            "UpdateExpression": "SET quantity = quantity - :q",
            "ConditionExpression": "quantity >= :q",
            "ExpressionAttributeValues": {":q": quantity},
        }},
    ])


def _record_insufficient_stock(order_id, product_id, quantity):
    try:
        stock_table.meta.client.transact_write_items(TransactItems=[
            {"Put": {
                "TableName": PROCESSED_TABLE,
                "Item": {"idempotencyKey": f"stock:{order_id}", "outcome": "INSUFFICIENT_STOCK"},
                "ConditionExpression": "attribute_not_exists(idempotencyKey)",
            }},
            {"ConditionCheck": {
                "TableName": STOCK_TABLE,
                "Key": {"productId": product_id},
                "ConditionExpression": "attribute_not_exists(quantity) OR quantity < :q",
                "ExpressionAttributeValues": {":q": quantity},
            }},
        ])
    except ClientError as e:
        reasons = e.response.get("CancellationReasons", [])
        if e.response["Error"]["Code"] == "TransactionCanceledException" and reasons:
            if reasons[0].get("Code") == "ConditionalCheckFailed":
                return  # Another delivery already recorded this order.
        raise
