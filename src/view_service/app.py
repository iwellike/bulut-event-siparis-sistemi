import json
import os
from decimal import Decimal

import boto3

dynamodb = boto3.resource("dynamodb")
orders_table = dynamodb.Table(os.environ["ORDERS_TABLE"])
stock_table = dynamodb.Table(os.environ["STOCK_TABLE"])
notifications_table = dynamodb.Table(os.environ["NOTIFICATIONS_TABLE"])
processed_table = dynamodb.Table(os.environ["PROCESSED_TABLE"])
sqs = boto3.client("sqs")
cloudwatch = boto3.client("cloudwatch")

TABLES = {
    "/orders": (orders_table, "createdAt"),
    "/stock": (stock_table, None),
    "/notifications": (notifications_table, "sentAt"),
}
QUEUE_URLS = {
    "stock": os.environ["STOCK_QUEUE_URL"],
    "notifications": os.environ["NOTIFICATION_QUEUE_URL"],
}
ALARM_NAMES = {
    "stockDlq": os.environ["STOCK_DLQ_ALARM"],
    "notificationDlq": os.environ["NOTIFICATION_DLQ_ALARM"],
    "stockBacklog": os.environ["STOCK_BACKLOG_ALARM"],
    "notificationBacklog": os.environ["NOTIFICATION_BACKLOG_ALARM"],
}


def handler(event, context):
    path = event.get("path", "")

    if path == "/order-status":
        params = event.get("queryStringParameters") or {}
        order_id = params.get("orderId")
        if not order_id:
            return _response(400, {"error": "orderId gerekli"})
        stock = processed_table.get_item(
            Key={"idempotencyKey": f"stock:{order_id}"},
        ).get("Item")
        notification = processed_table.get_item(
            Key={"idempotencyKey": f"notification:{order_id}"},
        ).get("Item")
        return _response(200, {
            "orderId": order_id,
            "stock": stock.get("outcome", "LEGACY_UNKNOWN") if stock else "PENDING",
            "notification": notification.get("outcome", "LEGACY_UNKNOWN") if notification else "PENDING",
        })

    if path == "/queues":
        return _response(200, {
            name: int(sqs.get_queue_attributes(
                QueueUrl=url, AttributeNames=["ApproximateNumberOfMessages"],
            )["Attributes"]["ApproximateNumberOfMessages"])
            for name, url in QUEUE_URLS.items()
        })

    if path == "/alarms":
        name_to_key = {name: key for key, name in ALARM_NAMES.items()}
        alarms = cloudwatch.describe_alarms(AlarmNames=list(ALARM_NAMES.values()))["MetricAlarms"]
        return _response(200, {
            name_to_key[a["AlarmName"]]: a["StateValue"] for a in alarms
        })

    table, sort_key = TABLES.get(path, (None, None))
    if table is None:
        return _response(404, {"error": "bilinmeyen yol"})

    items = table.scan().get("Items", [])
    if sort_key:
        items.sort(key=lambda i: i.get(sort_key, ""), reverse=True)

    return _response(200, items[:20])


def _response(status_code, body):
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"},
        "body": json.dumps(body, default=_decimal_default),
    }


def _decimal_default(value):
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    raise TypeError
