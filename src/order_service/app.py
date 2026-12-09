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
    try:
        body = json.loads(event.get("body") or "{}")
    except (TypeError, json.JSONDecodeError):
        return _response(400, {"error": "Geçersiz JSON gövdesi"})
    if not isinstance(body, dict):
        return _response(400, {"error": "JSON gövdesi nesne olmalı"})

    product_id = body.get("productId")
    quantity = body.get("quantity")
    if (
        not isinstance(product_id, str)
        or not product_id.strip()
        or isinstance(quantity, bool)
        or not isinstance(quantity, int)
        or quantity <= 0
    ):
        return _response(400, {"error": "productId ve pozitif tam sayı quantity gerekli"})

    order_id = body.get("orderId") or str(uuid.uuid4())
    order = {
        "orderId": order_id,
        "productId": product_id,
        "quantity": quantity,
        "customer": body.get("customer", "anonim"),
        "status": "CREATED",
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }

    try:
        orders_table.put_item(Item=order)
        sns.publish(TopicArn=TOPIC_ARN, Message=json.dumps(order))
    except Exception as e:
        error_type = type(e).__name__
        print(f"Sipariş kaydı/yayını başarısız: {error_type}")
        return _response(500, {"error": "Sipariş kaydı veya olay yayını başarısız", "type": error_type})

    return _response(201, order)


def _response(status_code, body):
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"},
        "body": json.dumps(body),
    }
