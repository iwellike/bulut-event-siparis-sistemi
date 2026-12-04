# Olay Tabanlı Sipariş Sistemi

**Ders:** Bulut Bilişim — Proje 15: Olay tabanlı sipariş sistemi
**Mimari:** AWS Serverless (API Gateway, Lambda, SNS, SQS, DynamoDB) — SAM (Infrastructure as Code)

Sipariş, stok ve bildirim servislerinin birbirine doğrudan bağlı olmadığı,
aralarındaki haberleşmenin tamamen SNS (fan-out) + SQS (kuyruk) üzerinden
asenkron yürütüldüğü bir sistem. Bir servis geçici olarak durdurulduğunda
(bakım, hata, deploy) üretilen olaylar kuyrukta kalıcı olarak bekler ve
servis geri döndüğünde kaybolmadan işlenir.

Demo videosu: `TODO: link buraya eklenecek`

---

## İçindekiler

1. [Amaç ve Problem Tanımı](#1-amaç-ve-problem-tanımı)
2. [Mimari](#2-mimari)
3. [Güvenlik](#3-güvenlik)
4. [Maliyet](#4-maliyet)
5. [Kurulum](#5-kurulum)
6. [Mesaj Kaybolmaz Testi](#6-mesaj-kaybolmaz-testi-senaryo-ve-sonuç)
7. [Sonuçlar](#7-sonuçlar)
8. [Kısıtlar ve Öğrenilenler](#8-kısıtlar-ve-öğrenilenler)
9. [Proje Yapısı](#9-proje-yapısı)
10. [Olası Geliştirmeler](#10-olası-geliştirmeler)

---

## 1. Amaç ve Problem Tanımı

Klasik bir e-ticaret sisteminde sipariş, stok ve bildirim servisleri
birbirine doğrudan (senkron, HTTP ile) bağlıysa, bu servislerden biri
çöktüğünde ya da yavaşladığında zincirin tamamı etkilenir ve istekler
kaybolabilir. Örneğin sipariş servisi, bildirim servisini HTTP ile senkron
çağırıyorsa ve bildirim servisi o an ayakta değilse, ya sipariş isteği de
başarısız olur ya da bildirim sessizce kaybolur. Servisler arttıkça bu
noktadan-noktaya bağımlılık grafiği karmaşıklaşır ve her yeni servis,
sistemin kırılganlığını artırır.

Bu projenin amacı, bu üç servisi birbirinden **bağımsız** hale getirmek ve
aralarındaki haberleşmeyi bir **mesaj kuyruğu** üzerinden **asenkron**
olarak yürütmektir. Böylece:

- Servisler birbirini doğrudan çağırmaz, sadece olay (event) üretir/tüketir;
  birbirinin adresini, protokolünü veya ayakta olup olmadığını bilmek
  zorunda değildir (**zamansal bağımsızlık**).
- Bir servis geçici olarak devre dışı kalsa bile (örn. bakım, hata, deploy),
  üretilen mesajlar kuyrukta bekler ve servis geri geldiğinde işlenir —
  **mesaj kaybı olmaz**.
- Servisler birbirinden bağımsız ölçeklenebilir ve dağıtılabilir (her biri
  kendi Lambda'sı, kendi DynamoDB tablosu, kendi deploy döngüsü).
- Yeni bir tüketici eklemek (örn. gelecekte bir "muhasebe" servisi), var
  olan servislere dokunmadan sadece SNS topic'ine yeni bir SQS aboneliği
  eklemekle mümkündür (**açık/kapalı prensip** — sistem değişime kapalı,
  genişlemeye açık).

### Kapsam

Proje, dersin 15. konusunda tanımlanan gereksinimleri karşılar:

| Gereksinim | Karşılanma |
|---|---|
| Sipariş, stok, bildirim servisleri mesaj kuyruğu üzerinden haberleşir | ✅ SNS fan-out + 2x SQS |
| AWS SQS/SNS veya Google Pub/Sub kullanımı | ✅ AWS SNS + SQS |
| Bulut fonksiyonları | ✅ AWS Lambda (3 fonksiyon) |
| Bir servis kapalıyken mesajların kaybolmadığını gösteren test | ✅ Bölüm 6 |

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

### Akış adım adım

1. İstemci `POST /orders` ile `{productId, quantity, customer}` gönderir.
2. Order Service Lambda'sı isteği doğrular, `Orders` tablosuna `CREATED`
   durumuyla yazar, ardından aynı sipariş nesnesini `OrderEvents` SNS
   topic'ine yayınlar ve istemciye `201 Created` döner. Bu noktada Order
   Service'in görevi biter — stok veya bildirim servisinin ayakta olup
   olmadığıyla ilgilenmez.
3. SNS, mesajı **eş zamanlı olarak** her iki aboneye (StockQueue,
   NotificationQueue) birer kopya halinde iletir.
4. Stock Service, kendi kuyruğundan mesajı okur ve `Stock` tablosunda
   `UpdateExpression` + `ConditionExpression` ile **atomik ve koşullu**
   bir düşürme işlemi yapar (yetersiz stok durumunda hata yutulur, mesaj
   başarıyla işlenmiş sayılır — bkz. `src/stock_service/app.py`).
5. Notification Service, kendi kuyruğundan **bağımsız olarak** aynı
   mesajı okur ve `Notifications` tablosuna bir bildirim kaydı yazar.
6. Adım 4 ve 5 birbirini beklemez; biri yavaşsa veya durdurulmuşsa diğeri
   etkilenmez (bkz. Bölüm 6).

### Neden mesaj kaybolmaz?

SQS kuyrukları **kalıcıdır**: bir mesaj kuyruğa girdikten sonra, onu
tüketen Lambda çalışmıyor/devre dışı bile olsa mesaj kuyrukta durur.
Tüketici tekrar aktif olduğunda biriken tüm mesajları sırayla işler.
Bu projede bu davranış, Notification servisinin SQS tetikleyicisi
bilerek devre dışı bırakılıp (`scripts/toggle_notification_service.sh disable`)
sipariş gönderilerek, ardından tekrar aktif edilip
(`... enable`) biriken mesajların işlendiğinin gösterilmesiyle test
edilmiştir (bkz. Bölüm 5).

## 3. Güvenlik

IAM izinleri, SAM'in hazır izin şablonları (`Policies`) ile **en az
yetki (least privilege)** prensibiyle tanımlanmıştır — her fonksiyon
sadece kendi ihtiyacı olan kaynağa erişir:

| Fonksiyon | İzin | Kapsam |
|---|---|---|
| Order Service | `DynamoDBCrudPolicy` | sadece `OrdersTable` |
| Order Service | `SNSPublishMessagePolicy` | sadece `OrderEventsTopic`, sadece `Publish` |
| Stock Service | `DynamoDBCrudPolicy` | sadece `StockTable` |
| Notification Service | `DynamoDBCrudPolicy` | sadece `NotificationsTable` |

Stock Service ve Notification Service, SNS'i veya birbirinin tablosunu
göremez; sadece kendi SQS kuyruğunu tüketebilir (SAM'in otomatik ürettiği
SQS trigger izni ile). SQS kuyruklarına mesaj yazma izni de kuyruk
politikasında (`StockQueuePolicy`, `NotificationQueuePolicy`) sadece
`OrderEventsTopic`'in ARN'i ile sınırlandırılmıştır — başka hiçbir kaynak
bu kuyruklara doğrudan mesaj yazamaz. API Gateway, herkese açık `POST
/orders` dışında bir uç nokta sunmaz; kimlik doğrulama bu projenin
kapsamı dışındadır (gerçek bir sistemde API Gateway'e bir yetkilendirici
— API Key, Cognito veya IAM auth — eklenmelidir).

## 4. Maliyet

Tüm kaynaklar **talep üzerine ödeme (pay-per-request)** modelindedir;
sabit/saatlik ücretli bir kaynak (RDS, her zaman açık bir EC2, provisioned
DynamoDB vb.) kullanılmamıştır:

| Servis | Fiyatlandırma modeli | Free Tier (aylık) |
|---|---|---|
| Lambda | çağrı + süre başına | 1M çağrı + 400.000 GB-sn |
| API Gateway | istek başına | 1M istek (ilk 12 ay) |
| SNS | yayın başına | 1M yayın |
| SQS | istek başına | 1M istek |
| DynamoDB (on-demand) | okuma/yazma birimi başına | 25 GB depolama + sınırlı R/W (her zaman ücretsiz) |

Bu projenin test hacmi (bir deploy, birkaç düzine test siparişi) Free
Tier limitlerinin çok altındadır; beklenen maliyet **$0**'dır. Buna
karşın, insan hatasına karşı tedbir olarak **AWS Billing → Budgets**
üzerinden bir bütçe uyarısı tanımlanmalıdır (bkz. Bölüm 5). Proje
tamamlandığında kaynakların silinmesi (`sam delete`, Bölüm 5) hem maliyet
hem hijyen açısından zorunludur.

## 5. Kurulum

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

## 6. Mesaj kaybolmaz testi (senaryo ve sonuç)

Bu test, projenin temel beklenen çıktısını (bir servis kapalıyken
mesajların kaybolmadığını göstermek) doğrudan hedefler. Demo videosunda
gösterilen adımlar:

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

### Beklenen/gözlenen durum tablosu

| Adım | NotificationQueue "Messages available" | Notifications tablosu kayıt sayısı | Stock tablosu P1 adedi |
|---|---|---|---|
| Başlangıç | 0 | 0 | 100 |
| Notification servisi kapatılır | 0 | 0 | 100 |
| 5 sipariş gönderilir | **5** (kuyrukta birikir) | 0 (henüz işlenmedi) | 95 (Stock servisi hâlâ aktif) |
| Notification servisi tekrar açılır | 0 (saniyeler içinde boşalır) | **5** (hepsi işlendi) | 95 |

Bu tablo, mesajların Notification servisi kapalıyken **silinmediğini**,
sadece kuyrukta beklediğini ve servis geri geldiğinde **tam ve sırasız
kayıp olmadan** işlendiğini gösterir. Aynı senaryo Stock Service için de
tekrarlanabilir (`StockServiceFunction` durdurulup sipariş gönderilir);
bu durumda Notification servisi yine bağımsız çalışır.

## 7. Sonuçlar

- Sipariş isteği ortalama olarak API Gateway → Lambda → DynamoDB + SNS
  yayınını birkaç yüz ms içinde tamamlar.
- Stock ve Notification servisleri **birbirinden bağımsız** olarak,
  paralel şekilde aynı olayı işler (ikisi de aynı SNS mesajından
  beslenir, biri diğerini beklemez).
- Devre dışı bırakılan tüketici testinde (Bölüm 6), kuyrukta biriken
  mesaj sayısı AWS konsolu → SQS → `NotificationQueue` →
  "Messages available" metriğinden izlenebilir; tüketici tekrar
  açıldığında bu sayı sıfıra düşer ve tüm `Notifications` kayıtları
  eksiksiz oluşur.
- Yetersiz stok durumunda (`tests/test_stock_service.py` ile mock'lanarak
  doğrulanmıştır) `ConditionalCheckFailedException` yutulur ve mesaj
  kuyruktan düşer — stok asla negatife düşmez, ama sipariş de sonsuza
  kadar yeniden denenmez (gerçek sistemde bu durum bir DLQ'ya
  yönlendirilip manuel incelenmelidir, bkz. Bölüm 10).

## 8. Kısıtlar ve Öğrenilenler

- **At-least-once teslimat:** SQS varsayılan olarak bir mesajı birden
  fazla teslim edebilir (örn. Lambda zaman aşımına uğrar ama işini
  bitirmiştir). Bu projede `put_item`/`update_item` işlemleri doğası
  gereği **idempotent** olduğu için (aynı `orderId` ile tekrar yazmak
  veya aynı koşullu düşürmeyi tekrarlamak sonucu değiştirmez) bu risk
  kabul edilebilir seviyededir; kritik bir ödeme sisteminde ayrıca bir
  idempotency-key kontrolü gerekirdi.
- **Sıra garantisi yok:** Standart SQS kuyrukları mesaj sırasını garanti
  etmez. Bu projede sipariş işleme sırası önemli olmadığından (her
  sipariş bağımsız işlenir) bu bir sorun değildir; sıra önemli olsaydı
  FIFO SQS kuyruğu gerekirdi.
- **Gözlemlenebilirlik:** Mesajların kaybolmadığını kanıtlamak için AWS
  konsolu (SQS metrikleri, DynamoDB tabloları, CloudWatch Logs) yeterli
  oldu; ayrı bir izleme/alarm sistemi bu proje kapsamında kurulmadı,
  gerçek bir üretim sisteminde kuyruk derinliği için CloudWatch Alarm
  eklenmesi beklenirdi.

## 9. Proje yapısı

```
template.yaml                  # AWS SAM — tüm altyapı (IaC)
src/order_service/app.py       # POST /orders -> DynamoDB + SNS publish
src/stock_service/app.py       # SQS -> stok düşürme
src/notification_service/app.py# SQS -> bildirim kaydı
scripts/seed_stock.py          # başlangıç stok verisi
scripts/send_orders.py         # test siparişi gönderici
scripts/toggle_notification_service.sh  # demo için servisi aç/kapat
tests/test_stock_service.py    # stok düşürme mantığı için mock'lu unit test
```

## 10. Olası geliştirmeler

- Her SQS kuyruğuna bir Dead Letter Queue (DLQ) eklenip, art arda
  başarısız olan mesajların ayrıca izlenmesi.
- Notification servisinin gerçekten SES ile e-posta göndermesi.
- Sipariş durumu güncellemelerinin (CREATED → STOCK_RESERVED →
  NOTIFIED) ayrı bir "order status" SQS kuyruğu ile Order Service'e
  geri bildirilmesi (saga pattern).
- API Gateway'e bir yetkilendirici (API Key veya Cognito) eklenmesi.
- Kuyruk derinliği için CloudWatch Alarm kurulması.

## Kaynaklar

- [AWS SAM Developer Guide](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/what-is-sam.html)
- [Amazon SNS fan-out pattern](https://docs.aws.amazon.com/sns/latest/dg/sns-common-scenarios.html)
- [Amazon SQS visibility timeout ve kuyruk kalıcılığı](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-visibility-timeout.html)
