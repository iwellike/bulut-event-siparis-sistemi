import json
import os
from decimal import Decimal

import boto3

dynamodb = boto3.resource("dynamodb")
orders_table = dynamodb.Table(os.environ["ORDERS_TABLE"])
stock_table = dynamodb.Table(os.environ["STOCK_TABLE"])
notifications_table = dynamodb.Table(os.environ["NOTIFICATIONS_TABLE"])

TABLES = {
    "/orders": (orders_table, "createdAt"),
    "/stock": (stock_table, None),
    "/notifications": (notifications_table, "sentAt"),
}


def handler(event, context):
    path = event.get("path", "")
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
