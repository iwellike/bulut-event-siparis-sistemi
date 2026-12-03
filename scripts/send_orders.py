"""Test siparişleri gönderir. Kullanım: python send_orders.py <api-url> [adet]"""
import json
import sys
import urllib.request


def send_order(api_url, i):
    payload = json.dumps({"productId": "P1", "quantity": 1, "customer": f"test-musteri-{i}"}).encode()
    req = urllib.request.Request(api_url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req) as resp:
        print(i, resp.status, resp.read().decode())


def main():
    api_url = sys.argv[1]
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 5
    for i in range(1, count + 1):
        send_order(api_url, i)


if __name__ == "__main__":
    main()
