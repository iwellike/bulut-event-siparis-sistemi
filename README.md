# Olay Tabanlı Sipariş Sistemi

**Ders:** Bulut Bilişim — Proje 15: Olay tabanlı sipariş sistemi
**Öğrenci:** Melike TIKIR (231118022)
**Mimari:** AWS Serverless (API Gateway, Lambda, SNS, SQS, DynamoDB) — SAM (Infrastructure as Code)

Sipariş, stok ve bildirim servislerinin birbirine doğrudan bağlı olmadığı,
aralarındaki haberleşmenin tamamen SNS (fan-out) + SQS (kuyruk) üzerinden
asenkron yürütüldüğü bir sistem. Bir servis geçici olarak durdurulduğunda
(bakım, hata, deploy) üretilen olaylar kuyrukta kalıcı olarak bekler ve
servis geri döndüğünde kaybolmadan işlenir.

Demo videosu: `TODO: link buraya eklenecek` (çekim senaryosu: [docs/demo_video_script.md](docs/demo_video_script.md))
Proje raporu (PDF): [docs/rapor.pdf](docs/rapor.pdf)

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
11. [Ekler: AWS Konsolu Ekran Görüntüleri ve Maliyet Özeti](#11-ekler-aws-konsolu-ekran-görüntüleri-ve-maliyet-özeti)
12. [Yapay Zeka Kullanım Beyanı](#yapay-zeka-kullanım-beyanı)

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
| Bulut fonksiyonları | ✅ AWS Lambda (3 iş servisi + salt okunur View Service) |
| Bir servis kapalıyken mesajların kaybolmadığını gösteren test | ✅ Bölüm 6 — güncel transaction kodu üzerinde gerçek deploy'da doğrulandı |
| GitHub deposu + README | ✅ bu depo |
| Mimari diyagramı | ✅ Bölüm 2 (mermaid) |
| 5-10 sayfalık proje raporu (README'ye gömülü) | ✅ bu dosyanın tamamı |
| 8-10 dk sesli demo videosu | ⏳ [docs/demo_video_script.md](docs/demo_video_script.md) hazır, kayıt bekliyor |
| Bütçe uyarısı | ✅ `template-budget.yaml` ile ayrı `us-east-1` yığınında aylık 5 USD bütçe; %80 gerçek / %100 tahmini maliyette e-posta |
| Proje bitince kaynakların silinmesi | ✅ Bölüm 5 — uygulama için `sam delete`, bütçe için ayrı CloudFormation yığınını silme |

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
    StockFn -->|transaction: stok + idempotency| StockDB[(Stock\nDynamoDB)]
    StockFn -->|aynı transaction| ProcessedDB[(ProcessedOrders\nDynamoDB)]
    StockQ -.3 başarısız deneme.-> StockDLQ[(SQS\nStockDLQ)]

    NotifQ --> NotifFn[Notification Service\nLambda]
    NotifFn -->|transaction: bildirim + idempotency| NotifDB[(Notifications\nDynamoDB)]
    NotifFn -->|aynı transaction| ProcessedDB
    NotifQ -.3 başarısız deneme.-> NotifDLQ[(SQS\nNotificationDLQ)]

    StockQ -.kuyruk derinliği.-> Alarms{{CloudWatch\nAlarmlar}}
    NotifQ -.kuyruk derinliği.-> Alarms
    StockDLQ -.en az 1 mesaj.-> Alarms
    NotifDLQ -.en az 1 mesaj.-> Alarms
    Alarms --> OpsTopic[[SNS Topic\nOpsAlerts]]
    OpsTopic -->|email| Dev([Geliştirici])
```

### Bileşenler

| Bileşen | Teknoloji | Görev |
|---|---|---|
| Order Service | API Gateway + Lambda (Python) | Siparişi alır, `Orders` tablosuna yazar, `OrderEvents` SNS topic'ine yayınlar |
| Mesajlaşma | SNS (fan-out) + 2x SQS | Tek bir olayı Stock ve Notification servislerine **aynı anda, bağımsız** kopyalar olarak dağıtır |
| Stock Service | SQS trigger + Lambda | Kuyruktan siparişi okur, `Stock` tablosundaki stok düşümünü ve `orderId` kaydını tek DynamoDB transaction'ında yazar |
| Notification Service | SQS trigger + Lambda | Bildirim kaydı ile `orderId` idempotency kaydını tek DynamoDB transaction'ında yazar (gerçek sistemde SES/SMS olurdu) |
| View Service | API Gateway (GET) + Lambda | Tabloları salt okunur sunar ve `/order-status` ile her siparişin stok/bildirim sonucunu döner; sunum animasyonu gerçek durumu izler |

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
4. Stock Service, kendi kuyruğundan mesajı okur; `ProcessedOrdersTable`
   kaydını ve `Stock` tablosundaki koşullu stok düşümünü **tek DynamoDB
   transaction'ında** yazar. Herhangi bir geçici hata iki yazımı da geri
   alır; SQS mesajı tekrar teslim ettiğinde iş atlanmaz. Aynı sipariş
   ikinci kez teslim edilirse idempotency koşulu transaction'ı iptal eder.
   Stok yetersizse koşullu bir transaction sonucu `INSUFFICIENT_STOCK`
   kaydı bırakır ve stoğu değiştirmez (`src/stock_service/app.py`).
5. Notification Service, kendi kuyruğundan **bağımsız olarak** aynı
   mesajı okur; `ProcessedOrdersTable` idempotency kaydını ve
   `Notifications` kaydını **tek transaction** içinde yazar.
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
edilmiştir (bkz. Bölüm 6).

### Dayanıklılık: Dead Letter Queue (DLQ)

Kuyruk kalıcılığı, bir tüketicinin **geçici** olarak kapalı olduğu
durumu kapsar. Peki ya mesaj işlenirken **kalıcı** bir hata oluşursa
(örn. kod hatası, bozuk veri)? Bu durumda Lambda mesajı sürekli yeniden
dener ve mesaj sonsuza kadar kuyrukta döner, hiç görünmez olmaz ama fark
edilmez de. Bunu önlemek için her kuyruğa (`StockQueue`,
`NotificationQueue`) bir **Dead Letter Queue** (`StockDLQ`,
`NotificationDLQ`) ve `RedrivePolicy` (`maxReceiveCount: 3`)
tanımlanmıştır: bir mesaj 3 kez işlenmeyi başaramazsa otomatik olarak
DLQ'ya taşınır, orada 14 gün saklanır ve **kaybolmadan** manuel
incelemeye hazır bekler.

### Gözlemlenebilirlik: CloudWatch Alarmları + e-posta uyarısı

Mesajların kaybolmadığını göstermek, sorunu **fark etmeyi** de
gerektirir — aksi halde kuyrukta sessizce biriken mesajlar kimse
bakmadıkça görünmez kalır. Bu yüzden `OpsAlertsTopic` adlı bir SNS
topic'e (sipariş olaylarını taşıyan `OrderEventsTopic`'ten farklı,
sadece operasyonel uyarılar için) e-posta aboneliği tanımlanmış ve dört
CloudWatch Alarmı bu topic'e bağlanmıştır:

| Alarm | Tetiklenme koşulu | Anlamı |
|---|---|---|
| `StockDLQAlarm` | StockDLQ'da ≥1 mesaj | Stok mesajı kalıcı olarak başarısız oldu |
| `NotificationDLQAlarm` | NotificationDLQ'da ≥1 mesaj | Bildirim mesajı kalıcı olarak başarısız oldu |
| `StockQueueBacklogAlarm` | StockQueue'da 3 dakika boyunca ≥5 mesaj | Stock servisi muhtemelen çalışmıyor |
| `NotificationQueueBacklogAlarm` | NotificationQueue'da 3 dakika boyunca ≥5 mesaj | Notification servisi muhtemelen çalışmıyor |

Böylece Bölüm 6'daki testte elle AWS konsolundan kuyruk derinliğine
bakmak yerine, gerçek bir üretim ortamında bu durum otomatik olarak
e-posta ile bildirilir.

## 3. Güvenlik

IAM izinleri, SAM'in hazır izin şablonları (`Policies`) ile **en az
yetki (least privilege)** prensibiyle tanımlanmıştır — her fonksiyon
sadece kendi ihtiyacı olan kaynağa erişir:

| Fonksiyon | İzin | Kapsam |
|---|---|---|
| Order Service | `DynamoDBCrudPolicy` | sadece `OrdersTable` |
| Order Service | `SNSPublishMessagePolicy` | sadece `OrderEventsTopic`, sadece `Publish` |
| Stock Service | `dynamodb:TransactWriteItems` | yalnızca `StockTable` + `ProcessedOrdersTable` |
| Notification Service | `dynamodb:TransactWriteItems` | yalnızca `NotificationsTable` + `ProcessedOrdersTable` |
| View Service | `DynamoDBReadPolicy` ×4 | `OrdersTable`, `StockTable`, `NotificationsTable`, `ProcessedOrdersTable` — **yazma izni yok**, sadece okuma |

Stock Service ve Notification Service, SNS'i veya birbirinin tablosunu
göremez; sadece kendi SQS kuyruğunu tüketebilir (SAM'in otomatik ürettiği
SQS trigger izni ile). SQS kuyruklarına mesaj yazma izni de kuyruk
politikasında (`StockQueuePolicy`, `NotificationQueuePolicy`) sadece
`OrderEventsTopic`'in ARN'i ile sınırlandırılmıştır — başka hiçbir kaynak
bu kuyruklara doğrudan mesaj yazamaz. View Service, sunum sayfasının
tabloları canlı göstermesi için eklendi; `DynamoDBReadPolicy` sayesinde
hiçbir tabloya yazamaz, sadece okuyabilir (AWS kimlik bilgisi tarayıcıya
hiç gömülmez). API Gateway, herkese açık `POST /orders` ve `GET`
uç noktaları dışında bir şey sunmaz; kimlik doğrulama bu projenin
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
Tier limitlerinin çok altındadır; beklenen maliyet **$0**'dır. Ek güvence
olarak ayrı bütçe şablonu aylık uyarı da oluşturur (bkz. Bölüm 5). Proje
tamamlandığında kaynakların silinmesi (`sam delete`, Bölüm 5) hem maliyet
hem hijyen açısından zorunludur.

## 5. Kurulum

### Ön koşullar

- AWS hesabı (Free Tier yeterli — AWS Educate de olur)
- [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) kurulu ve `aws configure` ile yapılandırılmış
- [AWS SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html) kurulu
- Python 3.12

### Maliyet güvenliği (önemli)

Önce `template-budget.yaml` dosyasını `us-east-1` bölgesinde dağıtın; AWS
Budgets bu bölgede yönetilir. Şablon aylık **5 USD** bütçe oluşturur; gerçek harcama
%80'i geçtiğinde ve tahmini harcama %100'ü aşacak görünüyorsa e-posta gönderir.
AWS Budgets bildirimleri gecikmeli olabilir; bu eşikler anlık harcama alarmı
değildir. Bu proje tamamen
**pay-per-request** servisler kullanır (Lambda, API Gateway, SNS, SQS,
DynamoDB on-demand); Free Tier limitleri içinde kalındığı sürece
maliyet oluşmaz. Budget e-posta uyarıları AWS hesabı seviyesindedir ve ana
uygulama yığınından bağımsız silinir.

### Deploy

```bash
git clone <bu-repo>
cd bulut-event-siparis-sistemi

aws cloudformation deploy --template-file template-budget.yaml --stack-name bulut-event-siparis-budget --parameter-overrides BudgetAlertEmail=mail-adresin@ornek.com --region us-east-1

sam build
sam deploy --guided
# Stack adı: bulut-event-siparis-sistemi
# Region: eu-north-1 (veya tercih ettiğiniz region)
# Confirm changes before deploy: Y
# Allow SAM CLI IAM role creation: Y
# Save arguments to configuration file: Y
# BudgetAlertEmail: operasyon e-postası (SNS alarm aboneliği)
```

Komuttaki örnek e-posta adresini kendi adresinle değiştir.

Deploy bitince çıktıda `ApiUrl` görünür. Bu URL'i not edin.

### Stok verisini yükle

```bash
pip install boto3   # zaten kuruluysa atlayın
python scripts/seed_stock.py bulut-event-siparis-sistemi
```

### Test siparişi gönder

Komut satırından:

```bash
python scripts/send_orders.py <ApiUrl> 5
```

Veya tarayıcıdan: `web/test-arayuzu.html` dosyasını aç (örn. `python -m http.server`
ile yerelde servis et), API URL alanına deploy çıktısındaki `ApiUrl`'i
yapıştır, formu doldurup "Sipariş Gönder"e bas. API Gateway CORS
(`AllowOrigin: '*'`) ile yapılandırıldığı için tarayıcıdan doğrudan istek
atılabilir.

Her sipariş için: `Orders` tablosuna kayıt düşer, SNS'e yayın yapılır,
Stock tablosunda P1 adedi düşer, Notifications tablosuna bildirim yazılır.
Sonuçları AWS konsolu → DynamoDB → ilgili tablolardan görebilirsiniz.

### Kaynakları silme (proje bitince ZORUNLU)

```bash
sam delete
aws cloudformation delete-stack --stack-name bulut-event-siparis-budget --region us-east-1
aws cloudformation wait stack-delete-complete --stack-name bulut-event-siparis-budget --region us-east-1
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

### Gerçek deploy üzerinde çalıştırılmış test sonucu

Bu senaryo, `eu-north-1` bölgesinde gerçekten deploy edilmiş **güncel
transaction tabanlı kod** üzerinde AWS CLI ile çalıştırılmış ve çıktılar
aşağıdaki gibi doğrulanmıştır (`Notifications` sayısı tam DynamoDB
`Scan` ile sayılmıştır):

| Adım | NotificationQueue `ApproximateNumberOfMessages` | Notifications tablosu kayıt sayısı | Stock tablosu P1 adedi |
|---|---|---|---|
| Notification servisi kapatılır (`update-event-source-mapping --no-enabled`), poller'ın tamamen durması için 60+15 sn beklenir | 0 | 24 | 64 |
| 5 yeni sipariş gönderilir (`send_orders.py`) | **5** (kuyrukta birikti, işlenmedi) | **24** (değişmedi) | **59** (Stock servisi bağımsız çalışmaya devam etti) |
| Notification servisi tekrar açılır (`--enabled`), kuyruk saniyeler içinde boşaldı | **0** (tamamen boşaldı) | **29** (5 yeni kayıt eklendi, hiçbiri kaybolmadı) | 59 |

Not: Lambda'nın SQS poller'ı, event source mapping "disabled" durumuna
geçtikten sonra bile birkaç saniye daha çalışmaya devam edebilir (AWS'nin
dokümante edilmiş davranışı); bu yüzden devre dışı bırakma ile sipariş
gönderme arasında yeterli süre (bu testte 60 sn) beklenmiştir. Aynı
şekilde `ApproximateNumberOfMessages` metriği de "yaklaşık" olduğu için
güncellenmesi ~30-60 saniye gecikebilir — bu nedenle tabloda metriğin
gerçek işlemden sonra okunduğu an not edilmiştir.

Bu sonuç, mesajların Notification servisi kapalıyken **silinmediğini**,
sadece kuyrukta beklediğini ve servis geri geldiğinde **tam ve kayıpsız**
işlendiğini kanıtlar.

### 6.1. Aynı senaryo Stock Service üzerinde (ders rehberinin orijinal testi)

Ders rehberi bu testi "stok servisi kapalıyken mesajın kuyrukta beklemesi"
olarak tarif eder ve kanıt olarak SQS konsolundaki `Number of messages
available` değerini bekler. Aynı test, bu projede **Stock Service**
üzerinde tekrarlanmış ve `eu-north-1`'deki gerçek deploy'da doğrulanmıştır:

| Adım | StockQueue `Number of messages available` | Stock tablosu P1 adedi | Notifications kayıt sayısı |
|---|---|---|---|
| Stock servisi kapatılır (`update-event-source-mapping --no-enabled`), poller'ın tamamen durması için 60+15 sn beklenir | 0 | 59 | 29 |
| 5 yeni sipariş gönderilir (`send_orders.py`) | **5** (kuyrukta birikti, işlenmedi) | **59** (değişmedi, stok düşmedi) | **34** (+5 — Notification servisi bağımsız çalışmaya devam etti) |
| Stock servisi tekrar açılır (`--enabled`), kuyruk saniyeler içinde boşaldı | **0** (tamamen boşaldı) | **54** (tam 5 adet düştü, kayıpsız) | 34 (değişmedi) |

Bu sonuç, Stock servisi kapalıyken bile Notification servisinin ondan
habersiz çalışmaya devam ettiğini (bağımsızlık) ve Stock servisi geri
geldiğinde bekleyen 5 mesajın da kaybolmadan, tam olarak işlendiğini
(59 → 54) kanıtlar — Bölüm 6'daki Notification testinin simetriği.

## 7. Sonuçlar

- Sipariş isteği ortalama olarak API Gateway → Lambda → DynamoDB + SNS
  yayınını birkaç yüz ms içinde tamamlar.
- Stock ve Notification servisleri **birbirinden bağımsız** olarak,
  paralel şekilde aynı olayı işler (ikisi de aynı SNS mesajından
  beslenir, biri diğerini beklemez).
- Devre dışı bırakılan tüketici testinde (Bölüm 6), kuyrukta biriken
  mesaj sayısı AWS konsolu veya CLI → SQS → `NotificationQueue` →
  `ApproximateNumberOfMessages` metriğinden izlenebilir; tüketici tekrar
  açıldığında bu sayı sıfıra düşer ve tüm `Notifications` kayıtları
  eksiksiz oluşur. Bu, `eu-north-1` üzerinde gerçek bir deploy'da
  doğrulanmıştır (Bölüm 6).
- Yetersiz stok durumunda (`tests/test_stock_service.py` ile mock'lanarak
  doğrulanmıştır) `ConditionalCheckFailedException` yutulur ve mesaj
  kuyruktan düşer — stok asla negatife düşmez, ama sipariş de sonsuza
  kadar yeniden denenmez. Kalıcı bir hata (3 başarısız deneme) durumunda
  mesaj artık sessizce kaybolmaz; `StockDLQ`'ya taşınır ve
  `StockDLQAlarm` e-posta ile uyarır (bkz. Bölüm 2 — Dayanıklılık/
  Gözlemlenebilirlik alt başlıkları).

## 8. Kısıtlar ve Öğrenilenler

- **At-least-once teslimat → atomik idempotency:** SQS varsayılan olarak
  bir mesajı birden fazla teslim edebilir. Stok düşümü ile
  `ProcessedOrdersTable` kaydı aynı DynamoDB transaction'ında; bildirim
  kaydı ile kendi idempotency kaydı da ayrı bir transaction'da yazılır.
  Geçici hata transaction'ın tamamını geri alır; mesaj yeniden
  denendiğinde iş yapılabilir. Aynı `orderId` ikinci kez gelirse koşullu
  yazma tüm transaction'ı iptal eder ve yan etki tekrarlanmaz (bkz.
  `src/stock_service/app.py`, `src/notification_service/app.py`).
  `eu-north-1`'deki gerçek deploy'da aynı `orderId` ile iki kez sipariş
  gönderilerek doğrulanmıştır: stok tam olarak bir kez düştü (-3), tek bir
  bildirim kaydı oluştu. Ayrıca yetersiz stok durumu (`ConditionCheck`
  ile) ve servis kapalıyken mesajların kuyrukta beklemesi (Bölüm 6 ve
  6.1) de bu kod üzerinde canlı doğrulanmıştır.
  Geliştirme notu: `table.meta.client.transact_write_items` çağrısı,
  resource katmanının otomatik tip dönüştürmesinden geçer — parametrelere
  elle `TypeSerializer` uygulamak (örn. `{"N": "2"}` gibi) çifte
  serileştirmeye yol açar ve DynamoDB'nin `ConditionExpression`
  değerlendirmesini "Map" tipiyle karşılaşmış gibi reddetmesine (yanıltıcı
  bir `ValidationException`) neden olur; düz Python değerleri (`int`,
  `str`) geçirmek yeterlidir.
- **Sıra garantisi yok:** Standart SQS kuyrukları mesaj sırasını garanti
  etmez. Bu projede sipariş işleme sırası önemli olmadığından (her
  sipariş bağımsız işlenir) bu bir sorun değildir; sıra önemli olsaydı
  FIFO SQS kuyruğu gerekirdi.
- **Bütçe uyarısı:** `template-budget.yaml` aylık 5 USD AWS Budget oluşturur; gerçek
  maliyet %80'e çıktığında ve ay sonu tahmini %100'ü aştığında e-posta
  yollar. Adres deploy sırasında `BudgetAlertEmail` parametresinden alınır.
- **Gözlemlenebilirlik:** İlk sürümde sadece AWS konsolu/CLI ile manuel
  izleme vardı; ikinci iterasyonda DLQ + CloudWatch Alarm + SNS e-posta
  uyarısı eklendi (bkz. Bölüm 2). Alarmların `ApproximateNumberOfMessages`
  gibi "yaklaşık" CloudWatch metriklerine dayanması nedeniyle tetiklenme
  gecikmesi (~1 dakikaya kadar) olabileceği gözlemlenmiştir — kritik bir
  sistemde bu, alarm eşiklerinin biraz daha toleranslı seçilmesini
  gerektirir.
- **SNS e-posta aboneliği manuel onay ister:** `OpsAlertsTopic`'e
  eklenen e-posta aboneliği, CloudFormation tarafından otomatik
  aktifleştirilemez; AWS, abonenin gerçekten o e-postanın sahibi
  olduğunu doğrulamak için bir onay linki gönderir ve alarm e-postaları
  bu link tıklanana kadar iletilmez. Bu, IaC ile tam otomatikleştirilemeyen,
  insan onayı gerektiren tek adımdır.

## 9. Proje yapısı

```
template.yaml                  # AWS SAM — uygulama altyapısı (IaC)
template-budget.yaml           # AWS Budgets — ayrı us-east-1 yığını
src/order_service/app.py       # POST /orders -> DynamoDB + SNS publish
src/stock_service/app.py       # SQS -> stok düşürme (idempotency kontrollü)
src/notification_service/app.py# SQS -> bildirim kaydı (idempotency kontrollü)
src/view_service/app.py        # GET tablo sorguları, kuyruklar, alarmlar ve /order-status
scripts/seed_stock.py          # başlangıç stok verisi
scripts/send_orders.py         # test siparişi gönderici
scripts/toggle_notification_service.sh  # demo için servisi aç/kapat (her iki servis için de kullanılabilir)
tests/test_order_service.py    # doğrulama + SNS yayını için mock'lu unit test
tests/test_stock_service.py    # stok düşürme + idempotency mantığı için mock'lu unit test
tests/test_notification_service.py  # bildirim kaydı + idempotency mantığı için mock'lu unit test
tests/test_view_service.py     # salt okunur sorgu mantığı için mock'lu unit test
docs/demo_video_script.md      # 8-10 dk demo videosu için sahne sahne senaryo
web/test-arayuzu.html          # bağımsız, tek dosyalık tarayıcı test arayüzü
web/tanitim.html                # sunum/demo sayfası — mimari, test sonuçları, canlı test + tablo görünümü
```

Testleri çalıştırmak için: `python tests/test_order_service.py`,
`python tests/test_stock_service.py`, `python tests/test_notification_service.py`,
`python tests/test_view_service.py`
(hiçbiri gerçek AWS'e bağlanmaz, boto3 mock'lanır).

## 10. Olası geliştirmeler

- Notification servisinin gerçekten SES ile e-posta göndermesi (şu anda
  sadece DynamoDB'ye kayıt + log).
- Sipariş durumu güncellemelerinin (CREATED → STOCK_RESERVED →
  NOTIFIED) ayrı bir "order status" SQS kuyruğu ile Order Service'e
  geri bildirilmesi (saga pattern).
- API Gateway'e bir yetkilendirici (API Key veya Cognito) eklenmesi.
- DLQ'ya düşen mesajların otomatik yeniden işlenmesi için bir
  "redrive" Lambda'sı (şu an manuel inceleme + `aws sqs start-message-move-task` gerekiyor).

## 11. Ekler: AWS Konsolu Ekran Görüntüleri ve Maliyet Özeti

Aşağıdaki ekran görüntüleri, `eu-north-1` bölgesinde gerçekten deploy edilmiş
sistemden, bu raporun hazırlandığı tarihte (Aralık 2026) alınmıştır.

**DynamoDB — 4 tablo (Orders, Stock, Notifications, ProcessedOrders), hepsi Active**

![DynamoDB tabloları](screenshots/01-dynamodb-tables.png)

**CloudWatch — 4 alarm, hepsi OK durumunda**

![CloudWatch alarmları](screenshots/02-cloudwatch-alarms.png)

**SQS — 4 kuyruk (StockQueue, NotificationQueue + DLQ'ları), boş/sağlıklı**

![SQS kuyrukları](screenshots/03-sqs-queues.png)

**Lambda — 4 fonksiyon (Order, Stock, Notification, View Service), Python 3.12**

![Lambda fonksiyonları](screenshots/04-lambda-functions.png)

**Faturalama özeti — ödenecek tutar $0.00, bu ay gerçek proje harcaması $0.02**

![Faturalama özeti](screenshots/05-billing-overview.png)

**AWS Budget — $1 aylık limit, $0.00 kullanılmış, durum TAMAM**

![Bütçe durumu](screenshots/06-budget.png)

| Kalem | Değer |
|---|---|
| Hesap | 608853812132 (eu-north-1) |
| Bu ayki gerçek harcama | $0.02 |
| Ödenecek bakiye | $0.00 |
| Kurulu bütçe uyarısı | $1.00/ay, eşik aşımında e-posta |
| Sabit ücretli kaynak | Yok (tamamı pay-per-request) |

## Kaynaklar

- [AWS SAM Developer Guide](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/what-is-sam.html)
- [Amazon SNS fan-out pattern](https://docs.aws.amazon.com/sns/latest/dg/sns-common-scenarios.html)
- [Amazon SQS visibility timeout ve kuyruk kalıcılığı](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-visibility-timeout.html)

---

## Yapay Zeka Kullanım Beyanı

Bu projenin geliştirilmesinde Anthropic'in Claude (Claude Code) yapay zeka
asistanından önemli ölçüde yararlanılmıştır. Şeffaflık için kullanım
kapsamı aşağıda belirtilmiştir:

- **Mimari kararlar**: SNS fan-out + SQS, DLQ, CloudWatch alarm, en az
  yetki (least privilege) IAM yapısı gibi mimari kararlar dersin
  gereksinimleri doğrultusunda öğrenci tarafından yönlendirildi; Claude bu
  kararların AWS SAM şablonuna ve Lambda koduna dökülmesinde kullanıldı.
- **Kod yazımı**: `template.yaml`, üç servis Lambda'sı (`order_service`,
  `stock_service`, `notification_service`), salt okunur `view_service`,
  birim testler ve DynamoDB transaction tabanlı idempotency mantığı
  büyük ölçüde Claude ile birlikte yazıldı.
- **Hata ayıklama**: Idempotency kodunda yaşanan bir çifte serileştirme
  hatası (manuel `TypeSerializer` ile `table.meta.client`'ın otomatik tip
  dönüştürmesinin çakışması) Claude tarafından CloudWatch logları ve canlı
  AWS testleri incelenerek teşhis edilip düzeltildi.
- **Test ve doğrulama**: Bölüm 6'daki "mesaj kaybolmaz" senaryoları gerçek
  AWS deploy'u üzerinde Claude tarafından komut satırından çalıştırılarak
  test edildi; sonuçlar öğrenci tarafından gözden geçirildi.
- **Sunum materyali**: `web/tanitim.html` (mimari diyagramı, canlı test
  formu, canlı tablo/kuyruk/alarm görünümü) tamamen Claude ile geliştirildi.
- **Rapor ve dokümantasyon**: Bu README'nin büyük kısmı, demo video
  senaryosu (`docs/demo_video_script.md`) ve bu beyan metni Claude ile
  birlikte yazıldı.

Öğrenci olarak projenin mimarisini, her bileşenin neden seçildiğini ve
olası arıza senaryolarını (örn. Stock veya Notification servisinin
çökmesi durumunda mesajların kuyrukta beklemesi, DLQ'ya düşme koşulları,
idempotency'nin neden gerekli olduğu) açıklayabilecek düzeyde
anladığımı beyan ederim.
