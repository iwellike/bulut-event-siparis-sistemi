# Demo videosu senaryosu (8-10 dakika)

Bu dosya, teslim gereksinimindeki 8-10 dakikalık sesli demo videosu için
sahne sahne bir akış sunar. Önceki kaynak sürümü (`eu-north-1`, stack:
`bulut-event-siparis-sistemi`) üzerinde bir kez test edilmiştir. Atomik
transaction değişiklikleri henüz yeniden deploy edilmedi; videoda güncel
kodu deploy edip aşağıdaki canlı senaryoları tekrar çalıştırın.

## 0. Hazırlık (video başlamadan önce)

- AWS konsolunda şu sekmeleri aç: CloudFormation (stack), Lambda
  (3 iş servisi + View Service), SQS (StockQueue, NotificationQueue, StockDLQ,
  NotificationDLQ), DynamoDB (4 tablo), CloudWatch Alarms.
  Ekran kaydında sekmeler arası geçiş kolay olsun.
- Bir terminal aç (PowerShell), proje klasörüne git.
- `$env:AWS_PROFILE = "default"` ayarla.

## 1. Giriş (0:00 - 1:00)

Söylenecekler:
- Proje adı, ders, amaç: "Sipariş, stok ve bildirim servisleri
  birbirine doğrudan bağlı değil, SNS+SQS üzerinden asenkron haberleşiyor."
- Neden önemli: bir servis çökse bile diğerleri etkilenmez, mesaj kaybolmaz.

Ekranda göster: README'deki mimari diyagramı (GitHub'da render edilmiş hali).

## 2. Mimari turu (1:00 - 2:30)

- `template.yaml` dosyasını aç, sırayla göster:
  - `OrderEventsTopic` (SNS) → `StockQueue` + `NotificationQueue` (SQS, fan-out)
  - 4 Lambda fonksiyonu ve her birinin IAM `Policies`'i (least privilege)
  - `StockDLQ` / `NotificationDLQ` + `RedrivePolicy`
  - `OpsAlertsTopic` + CloudWatch Alarmları
- AWS konsolunda CloudFormation → Resources sekmesinde aynı kaynakların
  gerçekten oluştuğunu göster.
- Bütçe uyarısının `us-east-1` bölgesindeki ayrı
  `bulut-event-siparis-budget` yığınında olduğunu da göster.

## 3. Normal akış (2:30 - 4:00)

```powershell
python scripts/send_orders.py <ApiUrl> 3
```

- Terminalde 3x `201 Created` çıktısını göster.
- DynamoDB konsolunda: `Orders` tablosunda 3 yeni kayıt, `Stock`
  tablosunda `P1` adedinin düştüğünü, `Notifications` tablosunda 3 yeni
  bildirim olduğunu göster.
- Tanıtım sayfasında animasyonun `/order-status` ve `/queues` yanıtlarını
  izleyip servis kollarını yalnızca gerçek sonuç geldikten sonra tamamladığını göster.
- Vurgu: "Tek bir HTTP isteği, iki bağımsız servisi aynı anda tetikledi."

## 4. Mesaj kaybolmaz testi — asıl kanıt (4:00 - 7:30)

Bu bölüm projenin **beklenen çıktısını** doğrudan karşılıyor, en çok zaman
ayrılması gereken kısım burası.

1. Notification servisini durdur:
   ```powershell
   ./scripts/toggle_notification_service.sh disable <NotificationFunctionName>
   ```
   Lambda konsolunda ilgili fonksiyonun trigger'ının "Disabled" olduğunu göster.
2. **~60 saniye bekle** (ekranda bir sayaç veya "bekliyoruz" anlatımı —
   gerçek testte bu bekleme atlanırsa poller henüz durmamış olabileceğinden
   sonraki adım yanlış pozitif gösterebilir).
3. 5 sipariş gönder:
   ```powershell
   python scripts/send_orders.py <ApiUrl> 5
   ```
4. SQS konsolunda `NotificationQueue` → "Messages available" alanının
   **5** olduğunu göster. Aynı anda DynamoDB'de `Stock` tablosunun yine
   düştüğünü (Stock servisi hâlâ çalışıyor) göster.
   Vurgu: *"Bildirim servisi kapalı ama mesajlar silinmedi, kuyrukta
   bekliyor. Stok servisi bundan habersiz, çalışmaya devam ediyor."*
5. Notification servisini tekrar aç:
   ```powershell
   ./scripts/toggle_notification_service.sh enable <NotificationFunctionName>
   ```
6. ~30-45 saniye bekle, SQS konsolunda mesaj sayısının **0**'a düştüğünü,
   `Notifications` tablosunda 5 yeni kaydın (hiçbiri eksik olmadan)
   oluştuğunu göster.
   Vurgu: *"Kuyrukta bekleyen hiçbir mesaj kaybolmadı, hepsi işlendi."*

## 5. Dayanıklılık + gözlemlenebilirlik (7:30 - 8:30)

- CloudWatch → Alarms sekmesinde 4 alarmı göster (`StockDLQAlarm`,
  `NotificationDLQAlarm`, `StockQueueBacklogAlarm`,
  `NotificationQueueBacklogAlarm`), hepsinin `OK`/`INSUFFICIENT_DATA`
  durumunda olduğunu göster.
- Kısaca anlat: "Bir mesaj 3 kez işlenemezse DLQ'ya düşer, kuyrukta 3
  dakika boyunca 5'ten fazla mesaj birikirse e-postayla uyarılırım —
  böylece sorunu AWS konsoluna bakmadan da fark ederim."

## 6. Kapanış (8:30 - 9:30)

- Maliyet: "Kaynaklar talep üzerine ücretleniyor; maliyet hesabın Free Tier
  durumuna bağlı. Ayrı bütçe yığını aylık 5 USD Budget kuruyor; %80 gerçek ve %100
  tahmini maliyet bildirimleri gecikmeli gelebilir."
- `sam delete` ve bütçe yığını için `aws cloudformation delete-stack`
  komutlarını göster: "Proje bitince uygulama ve ayrı bütçe yığını silinecek."
- GitHub reposunun linkini ekranda göster.

---

**Not:** Bu senaryo gerçek bir çalıştırmada doğrulanmıştır (bkz.
README Bölüm 6 — "Gerçek deploy üzerinde çalıştırılmış test sonucu").
Yeni kodu deploy edip adımları tekrar çalıştır; sayılar
(stok adedi, kayıt sayısı) senin deploy'unda farklı olacaktır, önemli
olan örüntü: kuyruk birikir → servis açılınca boşalır → hiçbir kayıt
eksik kalmaz.
