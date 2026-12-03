"""Stok tablosuna başlangıç verisi yazar. Kullanım: python seed_stock.py <stack-name>"""
import sys

import boto3


def main():
    stack_name = sys.argv[1] if len(sys.argv) > 1 else "bulut-event-siparis-sistemi"
    cf = boto3.client("cloudformation")
    resources = cf.describe_stack_resources(StackName=stack_name)["StackResources"]
    table_name = next(
        r["PhysicalResourceId"] for r in resources if r["LogicalResourceId"] == "StockTable"
    )

    table = boto3.resource("dynamodb").Table(table_name)
    table.put_item(Item={"productId": "P1", "quantity": 100})
    print(f"{table_name} -> P1: 100 adet stok yazıldı")


if __name__ == "__main__":
    main()
