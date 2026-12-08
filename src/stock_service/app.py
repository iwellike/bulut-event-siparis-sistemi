import json
import os

import boto3
from botocore.exceptions import ClientError

dynamodb = boto3.resource("dynamodb")
stock_table = dynamodb.Table(os.environ["STOCK_TABLE"])
processed_table = dynamodb.Table(os.environ["PROCESSED_TABLE"])


def handler(event, context):
    for record in event["Records"]:
        order = json.loads(record["body"])
        order_id = order["orderId"]
        product_id = order["productId"]
        quantity = order["quantity"]

        if _already_processed(order_id):
            print(f"Zaten işlenmiş, atlanıyor (idempotent): sipariş {order_id}")
            continue

        try:
            stock_table.update_item(
                Key={"productId": product_id},
                UpdateExpression="SET quantity = quantity - :q",
                ConditionExpression="quantity >= :q",
                ExpressionAttributeValues={":q": quantity},
            )
            print(f"Stok düşüldü: {product_id} -{quantity} (sipariş {order_id})")
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                print(f"Yetersiz stok: {product_id} (sipariş {order_id})")
            else:
                raise


def _already_processed(order_id):
    """SQS en az bir kez teslim eder; aynı sipariş ikinci kez gelirse stoğu
    tekrar düşürmemek için orderId üzerinden tek seferlik işleme garantisi."""
    try:
        processed_table.put_item(
            Item={"idempotencyKey": f"stock:{order_id}"},
            ConditionExpression="attribute_not_exists(idempotencyKey)",
        )
        return False
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return True
        raise
