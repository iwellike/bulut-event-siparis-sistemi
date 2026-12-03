#!/usr/bin/env bash
# Notification servisini "kapatıp açmak" için kullanılır (demo videosu için).
# Kullanım: ./toggle_notification_service.sh <enable|disable> <NotificationServiceFunction-adı>
set -euo pipefail

ACTION=$1          # enable | disable
FUNCTION_NAME=$2   # `sam list stack-outputs` -> NotificationFunctionName

UUID=$(aws lambda list-event-source-mappings --function-name "$FUNCTION_NAME" \
  --query 'EventSourceMappings[0].UUID' --output text)

if [ "$ACTION" = "disable" ]; then
  aws lambda update-event-source-mapping --uuid "$UUID" --no-enabled
  echo "Notification servisi DURDURULDU (mesajlar SQS kuyruğunda birikecek)"
elif [ "$ACTION" = "enable" ]; then
  aws lambda update-event-source-mapping --uuid "$UUID" --enabled
  echo "Notification servisi TEKRAR AKTİF (kuyruktaki mesajlar işlenecek)"
else
  echo "Kullanım: $0 <enable|disable> <function-name>" >&2
  exit 1
fi
