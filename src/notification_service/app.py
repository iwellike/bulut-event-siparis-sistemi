import json
import os
import uuid
from datetime import datetime, timezone

import boto3

dynamodb = boto3.resource("dynamodb")
notifications_table = dynamodb.Table(os.environ["NOTIFICATIONS_TABLE"])


def handler(event, context):
    for record in event["Records"]:
        order = json.loads(record["body"])
        message = (
            f"Sipariş {order['orderId']} alındı: "
            f"{order['quantity']}x {order['productId']} (müşteri: {order.get('customer', 'anonim')})"
        )

        notifications_table.put_item(
            Item={
                "notificationId": str(uuid.uuid4()),
                "orderId": order["orderId"],
                "message": message,
                "sentAt": datetime.now(timezone.utc).isoformat(),
            }
        )
        # Gerçek sistemde burada SES/SMS/push gönderimi yapılır; demo için log + DynamoDB kaydı yeterli.
        print(message)
