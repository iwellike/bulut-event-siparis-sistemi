import json
import os
import uuid
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError

dynamodb = boto3.resource("dynamodb")
notifications_table = dynamodb.Table(os.environ["NOTIFICATIONS_TABLE"])
processed_table = dynamodb.Table(os.environ["PROCESSED_TABLE"])


def handler(event, context):
    for record in event["Records"]:
        order = json.loads(record["body"])
        order_id = order["orderId"]

        if _already_processed(order_id):
            print(f"Zaten işlenmiş, atlanıyor (idempotent): sipariş {order_id}")
            continue

        message = (
            f"Sipariş {order_id} alındı: "
            f"{order['quantity']}x {order['productId']} (müşteri: {order.get('customer', 'anonim')})"
        )

        notifications_table.put_item(
            Item={
                "notificationId": str(uuid.uuid4()),
                "orderId": order_id,
                "message": message,
                "sentAt": datetime.now(timezone.utc).isoformat(),
            }
        )
        # Gerçek sistemde burada SES/SMS/push gönderimi yapılır; demo için log + DynamoDB kaydı yeterli.
        print(message)


def _already_processed(order_id):
    """SQS en az bir kez teslim eder; aynı sipariş ikinci kez gelirse tekrar
    bildirim kaydı oluşturmamak için orderId üzerinden tek seferlik işleme garantisi."""
    try:
        processed_table.put_item(
            Item={"idempotencyKey": f"notification:{order_id}"},
            ConditionExpression="attribute_not_exists(idempotencyKey)",
        )
        return False
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return True
        raise
