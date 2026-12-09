import json
import os
import uuid
from datetime import datetime, timezone

import boto3
from boto3.dynamodb.types import TypeSerializer
from botocore.exceptions import ClientError

dynamodb = boto3.resource("dynamodb")
notifications_table = dynamodb.Table(os.environ["NOTIFICATIONS_TABLE"])
NOTIFICATIONS_TABLE = os.environ["NOTIFICATIONS_TABLE"]
PROCESSED_TABLE = os.environ["PROCESSED_TABLE"]
serializer = TypeSerializer()
serializer = TypeSerializer()


def handler(event, context):
    for record in event["Records"]:
        order = json.loads(record["body"])
        order_id = order["orderId"]
        message = (
            f"Sipariş {order_id} alındı: "
            f"{order['quantity']}x {order['productId']} (müşteri: {order.get('customer', 'anonim')})"
        )
        notification = {
            "notificationId": str(uuid.uuid4()),
            "orderId": order_id,
            "message": message,
            "sentAt": datetime.now(timezone.utc).isoformat(),
        }

        try:
            notifications_table.meta.client.transact_write_items(TransactItems=[
                {"Put": {
                    "TableName": PROCESSED_TABLE,
                    "Item": _serialize_item({
                        "idempotencyKey": f"notification:{order_id}",
                        "outcome": "NOTIFICATION_CREATED",
                    }),
                    "ConditionExpression": "attribute_not_exists(idempotencyKey)",
                }},
                {"Put": {
                    "TableName": NOTIFICATIONS_TABLE,
                    "Item": _serialize_item(notification),
                }},
            ])
            print(message)
        except ClientError as e:
            reasons = e.response.get("CancellationReasons", [])
            if (
                e.response["Error"]["Code"] == "TransactionCanceledException"
                and reasons
                and reasons[0].get("Code") == "ConditionalCheckFailed"
            ):
                print(f"Zaten işlenmiş, atlanıyor (idempotent): sipariş {order_id}")
                continue
            raise


def _serialize_item(item):
    return {key: serializer.serialize(value) for key, value in item.items()}
