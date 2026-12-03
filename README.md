# Olay Tabanlı Sipariş Sistemi

Bulut Bilişim dersi projesi — AWS üzerinde, mesaj kuyruğu ile haberleşen
olay tabanlı (event-driven) bir sipariş/stok/bildirim sistemi.

Demo videosu: `TODO: link buraya eklenecek`
Mesaj kaybolmaz testi videosu: `TODO: link buraya eklenecek`

---

## 1. Amaç

Klasik bir e-ticaret sisteminde sipariş, stok ve bildirim servisleri
birbirine doğrudan (senkron, HTTP ile) bağlıysa, bu servislerden biri
çöktüğünde ya da yavaşladığında zincirin tamamı etkilenir ve istekler
kaybolabilir. Bu projenin amacı, bu üç servisi birbirinden **bağımsız**
hale getirmek ve aralarındaki haberleşmeyi bir **mesaj kuyruğu** üzerinden
**asenkron** olarak yürütmektir. Böylece:

- Servisler birbirini doğrudan çağırmaz, sadece olay (event) üretir/tüketir.
- Bir servis geçici olarak devre dışı kalsa bile (örn. bakım, hata, deploy),
  üretilen mesajlar kuyrukta bekler ve servis geri geldiğinde işlenir —
  **mesaj kaybı olmaz**.
- Servisler birbirinden bağımsız ölçeklenebilir (her biri kendi Lambda'sı,
  kendi DynamoDB tablosu).

## 2. Mimari

```mermaid
flowchart LR
    Client[İstemci / test scripti] -->|POST /orders| APIGW[API Gateway]
    APIGW --> OrderFn[Order Service\nLambda]
    OrderFn -->|put_item| OrdersDB[(Orders\nDynamoDB)]
    OrderFn -->|publish| Topic[[SNS Topic\nOrderEvents]]

    Topic --> StockQ[(SQS\nStockQueue)]
    Topic --> NotifQ[(SQS\nNotificationQueue)]

    StockQ --> StockFn[Stock Service\nLambda]
    StockFn -->|update_item| StockDB[(Stock\nDynamoDB)]

    NotifQ --> NotifFn[Notification Service\nLambda]
    NotifFn -->|put_item| NotifDB[(Notifications\nDynamoDB)]
```

### Bileşenler

| Bileşen | Teknoloji | Görev |
|---|---|---|
| Order Service | API Gateway + Lambda (Python) | Siparişi alır, `Orders` tablosuna yazar, `OrderEvents` SNS topic'ine yayınlar |
| Mesajlaşma | SNS (fan-out) + 2x SQS | Tek bir olayı Stock ve Notification servislerine **aynı anda, bağımsız** kopyalar olarak dağıtır |
| Stock Service | SQS trigger + Lambda | Kuyruktan siparişi okur, `Stock` tablosunda ilgili ürünün adedini düşürür |
| Notification Service | SQS trigger + Lambda | Kuyruktan siparişi okur, `Notifications` tablosuna bildirim kaydı yazar (gerçek sistemde SES/SMS olurdu) |

### Neden SNS + SQS birlikte (fan-out), neden tek SQS değil?

Sipariş olayının **iki farklı servis tarafından bağımsız olarak**
işlenmesi gerekiyor (stok düşürme ve bildirim gönderme birbirini
beklemez, birbirinin başarısından etkilenmez). Tek bir SQS kuyruğu
kullanılsaydı mesaj sadece **bir** tüketici tarafından alınabilirdi.
SNS, gelen olayı her aboneye (burada: her kuyruğa) birer kopya olarak
dağıtır; her kuyruk da kendi servisinin "gelen kutusu" gibi çalışır ve
kendi tüketme hızında, birbirinden habersiz işler.

### Neden mesaj kaybolmaz?

SQS kuyrukları **kalıcıdır**: bir mesaj kuyruğa girdikten sonra, onu
tüketen Lambda çalışmıyor/devre dışı bile olsa mesaj kuyrukta durur.
Tüketici tekrar aktif olduğunda biriken tüm mesajları sırayla işler.
Bu projede bu davranış, Notification servisinin SQS tetikleyicisi
bilerek devre dışı bırakılıp (`scripts/toggle_notification_service.sh disable`)
sipariş gönderilerek, ardından tekrar aktif edilip
(`... enable`) biriken mesajların işlendiğinin gösterilmesiyle test
edilmiştir (bkz. Bölüm 5).

## 3. Kurulum

### Ön koşullar

- AWS hesabı (Free Tier yeterli — AWS Educate de olur)
- [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) kurulu ve `aws configure` ile yapılandırılmış
- [AWS SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html) kurulu
- Python 3.12

### Maliyet güvenliği (önemli)

AWS konsolu → **Billing → Budgets** üzerinden bir bütçe uyarısı
tanımlayın (örn. 5 $ eşik, e-posta bildirimi). Bu proje tamamen
**pay-per-request** servisler kullanır (Lambda, API Gateway, SNS, SQS,
DynamoDB on-demand); Free Tier limitleri içinde kalındığı sürece
maliyet oluşmaz, ama tedbir olarak bütçe uyarısı kurulmalıdır.

### Deploy

```bash
git clone <bu-repo>
cd bulut-event-siparis-sistemi

sam build
sam deploy --guided
# Stack adı: bulut-event-siparis-sistemi
# Region: eu-central-1 (veya tercih ettiğiniz region)
# Confirm changes before deploy: Y
# Allow SAM CLI IAM role creation: Y
# Save arguments to configuration file: Y
```

Deploy bitince çıktıda `ApiUrl` görünür. Bu URL'i not edin.

### Stok verisini yükle

```bash
pip install boto3   # zaten kuruluysa atlayın
python scripts/seed_stock.py bulut-event-siparis-sistemi
```

### Test siparişi gönder

```bash
python scripts/send_orders.py <ApiUrl> 5
```

Her sipariş için: `Orders` tablosuna kayıt düşer, SNS'e yayın yapılır,
Stock tablosunda P1 adedi düşer, Notifications tablosuna bildirim yazılır.
Sonuçları AWS konsolu → DynamoDB → ilgili tablolardan görebilirsiniz.

### Kaynakları silme (proje bitince ZORUNLU)

```bash
sam delete
```

## 4. Sonuçlar

- Sipariş isteği ortalama olarak API Gateway → Lambda → DynamoDB + SNS
  yayınını birkaç yüz ms içinde tamamlar.
- Stock ve Notification servisleri **birbirinden bağımsız** olarak,
  paralel şekilde aynı olayı işler (ikisi de aynı SNS mesajından
  beslenir, biri diğerini beklemez).
- Devre dışı bırakılan tüketici testinde (Bölüm 5), kuyrukta biriken
  mesaj sayısı AWS konsolu → SQS → `NotificationQueue` →
  "Messages available" metriğinden izlenebilir; tüketici tekrar
  açıldığında bu sayı sıfıra düşer ve tüm `Notifications` kayıtları
  eksiksiz oluşur.

## 5. Mesaj kaybolmaz testi (senaryo)

Demo videosunda gösterilen adımlar:

1. `scripts/toggle_notification_service.sh disable <NotificationServiceFunction>`
   ile Notification servisinin SQS tetikleyicisi kapatılır (servis "çökmüş" gibi davranır).
2. `scripts/send_orders.py <ApiUrl> 5` ile 5 sipariş gönderilir.
3. AWS konsolu → SQS → `NotificationQueue` üzerinde "Messages available"
   değerinin 5 olduğu gösterilir (mesajlar kuyrukta bekliyor, kaybolmadı).
   Buna karşın Stock servisi hâlâ aktif olduğu için `Stock` tablosunda
   adetlerin düştüğü de gösterilir — yani servisler birbirinden bağımsız.
4. `scripts/toggle_notification_service.sh enable <NotificationServiceFunction>`
   ile servis tekrar aktif edilir.
5. Kuyruktaki mesajların saniyeler içinde işlendiği ve
   `Notifications` tablosunda 5 kaydın oluştuğu gösterilir.

## 6. Proje yapısı

```
template.yaml                  # AWS SAM — tüm altyapı (IaC)
src/order_service/app.py       # POST /orders -> DynamoDB + SNS publish
src/stock_service/app.py       # SQS -> stok düşürme
src/notification_service/app.py# SQS -> bildirim kaydı
scripts/seed_stock.py          # başlangıç stok verisi
scripts/send_orders.py         # test siparişi gönderici
scripts/toggle_notification_service.sh  # demo için servisi aç/kapat
```

## 7. Olası geliştirmeler

- Her SQS kuyruğuna bir Dead Letter Queue (DLQ) eklenip, art arda
  başarısız olan mesajların ayrıca izlenmesi.
- Notification servisinin gerçekten SES ile e-posta göndermesi.
- Sipariş durumu güncellemelerinin (CREATED → STOCK_RESERVED →
  NOTIFIED) ayrı bir "order status" SQS kuyruğu ile Order Service'e
  geri bildirilmesi (saga pattern).
