#!/usr/bin/env bash
# Bir servisin SQS tetikleyicisini "kapatıp açmak" için kullanılır (demo videosu için).
# Herhangi bir fonksiyon adıyla çalışır; bkz. README Bölüm 6 (Notification) ve 6.1 (Stock).
# Kullanım: ./toggle_notification_service.sh <enable|disable> <StockServiceFunction veya NotificationServiceFunction adı>
set -euo pipefail

ACTION=$1          # enable | disable
FUNCTION_NAME=$2   # `sam list stack-outputs` -> NotificationFunctionName

UUID=$(aws lambda list-event-source-mappings --function-name "$FUNCTION_NAME" \
  --query 'EventSourceMappings[0].UUID' --output text)

if [ "$ACTION" = "disable" ]; then
  aws lambda update-event-source-mapping --uuid "$UUID" --no-enabled
  # AWS, "disabled" durumuna gectikten sonra bile pollerin tamamen durmasi
  # icin birkac saniye alabilir (dokumante edilmis davranis). Demo sirasinda
  # "disable" ile ardindan siparis gondermek arasinda en az 60 sn birak,
  # yoksa son birkac mesaj yine islenip kuyrukta hic birikme gormeyebilirsin.
  echo "Notification servisi DURDURULDU (mesajlar SQS kuyruğunda birikecek)"
  echo "UYARI: Poller'ın tamamen durması ~60 sn sürebilir, sipariş göndermeden önce bekle."
elif [ "$ACTION" = "enable" ]; then
  aws lambda update-event-source-mapping --uuid "$UUID" --enabled
  echo "Notification servisi TEKRAR AKTİF (kuyruktaki mesajlar işlenecek)"
else
  echo "Kullanım: $0 <enable|disable> <function-name>" >&2
  exit 1
fi
