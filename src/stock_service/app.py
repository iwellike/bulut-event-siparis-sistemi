import json
import os

import boto3
from botocore.exceptions import ClientError

dynamodb = boto3.resource("dynamodb")
stock_table = dynamodb.Table(os.environ["STOCK_TABLE"])


def handler(event, context):
    for record in event["Records"]:
        order = json.loads(record["body"])
        product_id = order["productId"]
        quantity = order["quantity"]

        try:
            stock_table.update_item(
                Key={"productId": product_id},
                UpdateExpression="SET quantity = quantity - :q",
                ConditionExpression="quantity >= :q",
                ExpressionAttributeValues={":q": quantity},
            )
            print(f"Stok düşüldü: {product_id} -{quantity} (sipariş {order['orderId']})")
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                print(f"Yetersiz stok: {product_id} (sipariş {order['orderId']})")
            else:
                raise
