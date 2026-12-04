import json
import os
import uuid
from datetime import datetime, timezone

import boto3

dynamodb = boto3.resource("dynamodb")
sns = boto3.client("sns")

orders_table = dynamodb.Table(os.environ["ORDERS_TABLE"])
TOPIC_ARN = os.environ["TOPIC_ARN"]


def handler(event, context):
    body = json.loads(event.get("body") or "{}")

    product_id = body.get("productId")
    quantity = body.get("quantity")
    if not product_id or not isinstance(quantity, (int, float)) or quantity <= 0:
        return _response(400, {"error": "productId ve pozitif quantity gerekli"})

    order_id = body.get("orderId") or str(uuid.uuid4())
    order = {
        "orderId": order_id,
        "productId": product_id,
        "quantity": int(quantity),
        "customer": body.get("customer", "anonim"),
        "status": "CREATED",
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }

    orders_table.put_item(Item=order)
    sns.publish(TopicArn=TOPIC_ARN, Message=json.dumps(order))

    return _response(201, order)


def _response(status_code, body):
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"},
        "body": json.dumps(body),
    }
