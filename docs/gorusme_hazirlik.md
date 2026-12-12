# Özgünlük Görüşmesi Hazırlığı (Zoom, 5 dk)

Bu doküman, "Bu servisi neden seçtin?" / "Şu bileşen çökerse ne olur?" tarzı
soruları kendi cümlelerinle, kodu açarak cevaplayabilmen için hazırlanmıştır.
Ezberlemek yerine mantığı kavra — soru farklı kelimelerle gelebilir.

## 1. "Neden SNS + SQS birlikte? Neden tek bir SQS yetmedi?"

Sipariş olayının **iki farklı servis tarafından bağımsız olarak** işlenmesi
gerekiyordu (stok düşürme ve bildirim gönderme birbirini beklemiyor,
birbirinin başarısından etkilenmiyor). Tek bir SQS kuyruğu kullansaydım,
mesaj kuyruktan okunduğu anda sadece **bir** tüketici tarafından alınabilirdi
— yani Stock mesajı okursa Notification hiç göremezdi. SNS, gelen olayı her
aboneye (burada: her kuyruğa) birer **kopya** olarak dağıtıyor; `template.yaml`
içinde `OrderEventsTopic`'e iki ayrı SQS aboneliği (`StockQueueSubscription`,
`NotificationQueueSubscription`) tanımlı — bu "fan-out" deseni.

## 2. "Neden DynamoDB, neden RDS/MySQL değil?"

Her tablo tek bir anahtarla (`productId`, `orderId`, `notificationId`,
`idempotencyKey`) erişiliyor, karmaşık JOIN sorgusu yok — bu tam olarak
DynamoDB'nin güçlü olduğu kullanım şekli. `BillingMode: PAY_PER_REQUEST`
(on-demand) seçtim çünkü trafik düzensiz/öngörülemez (test ortamı); sabit
kapasiteli (provisioned) bir RDS, kullanılmadığı saatlerde bile ücret
yaratır. DynamoDB'de kullanmadığım an maliyet sıfır.

## 3. "Neden Lambda, neden EC2 veya container (ECS/Fargate)?"

Sipariş hacmi düzensiz ve çoğu zaman sıfıra yakın (bir öğrenci projesi).
Lambda **sadece çalıştığı süre kadar** ücretlendiriliyor; EC2 7/24 açık
kalsa bile ücret yaratırdı. Ayrıca SQS→Lambda tetikleyicisi (`Events:
StockQueueEvent`) hazır/yönetilen bir entegrasyon — kendi polling
mekanizması yazmama gerek kalmadı.

## 4. "Order Service çökerse/yavaşlarsa ne olur?"

İstemci `201` yerine hata alır, sipariş hiç oluşturulmaz. Ama bu senkron bir
HTTP isteği olduğu için istemci bunu **anında** görür ve tekrar deneyebilir
— sessiz veri kaybı yok. `src/order_service/app.py`'de `put_item` veya
`sns.publish` başarısız olursa `try/except` ile yakalanıp `500` dönülüyor
(Bölüm 7, `tests/test_order_service.py`'deki `test_yayin_hatasi_500...`).

## 5. "Stock Service çökerse ne olur?" (gerçek test var, README Bölüm 6.1)

Bunu gerçekten test ettim: Stock servisinin SQS tetikleyicisini kapatıp
(`toggle_notification_service.sh disable`) 5 sipariş gönderdim.
- `StockQueue`'da **5 mesaj birikti**, kaybolmadı.
- `Stock` tablosu **değişmedi** (94'ten düşmedi).
- `Notifications` tablosu **bağımsız çalışmaya devam etti** (+5 kayıt) —
  çünkü Notification Service ayrı bir kuyruktan, Stock'tan habersiz okuyor.
- Servisi tekrar açınca kuyruk saniyeler içinde boşaldı, stok **tam 5 adet**
  düştü — hiçbir sipariş kaybolmadı.

## 6. "Notification Service çökerse ne olur?"

Simetrik durum (README Bölüm 6): `NotificationQueue`'da mesajlar birikir,
Stock servisi bağımsız çalışmaya devam eder. Gerçek müşteriye bildirim biraz
gecikir ama **kaybolmaz** — servis geri geldiğinde kuyruktaki her mesaj
işlenir.

## 7. "Aynı mesaj iki kez işlenirse ne olur? (SQS 'en az bir kez' teslim eder)"

Bu riski fark ettim ve **idempotency** ekledim: `ProcessedOrdersTable`
adında bir tabloya her servis kendi `orderId`'sini yazıyor, ama bunu
**gerçek işiyle (stok düşürme / bildirim yazma) aynı DynamoDB
transaction'ında** yapıyor (`stock_table.meta.client.transact_write_items`,
bkz. `src/stock_service/app.py`). Yani ya ikisi birden olur ya hiçbiri —
yarıda kalamaz. Aynı mesaj ikinci kez gelirse, `attribute_not_exists`
koşulu transaction'ı iptal eder, iş tekrarlanmaz. Bunu canlıda da test
ettim: aynı `orderId` ile 2 kez sipariş gönderdim, stok **tek sefer** düştü.

## 8. "Bir mesaj sürekli hata verirse (kalıcı hata) ne olur?"

3 başarısız denemeden sonra (`RedrivePolicy: maxReceiveCount: 3`) mesaj
otomatik olarak **Dead Letter Queue**'ya (`StockDLQ`/`NotificationDLQ`)
taşınıyor, orada 14 gün bekliyor. Böylece mesaj sonsuza kadar yeniden
denenip gizlice kaybolmuyor; biri inceleyebiliyor. Ayrıca DLQ'da ≥1 mesaj
olduğunda CloudWatch alarmı e-posta ile beni uyarıyor — konsola bakmama
gerek kalmıyor.

## 9. "Maliyeti nasıl kontrol ediyorsun?"

Tüm servisler **pay-per-request** (Lambda, API Gateway, SNS, SQS, DynamoDB
on-demand) — sabit ücretli hiçbir kaynak yok. Ek olarak AWS Budgets'ta
$1/ay bütçe uyarısı kurulu; eşik aşılırsa e-posta geliyor. Gerçek bu ayki
harcama $0.02 (ekran görüntüsü raporda).

## 10. "Sıra garantisi (FIFO) yok, sorun olur mu?"

Standart SQS mesaj sırasını garanti etmiyor. Bu projede siparişler
**bağımsız** işlendiği için (biri diğerinin sırasını beklemiyor) bu sorun
değil. Sıra önemli olsaydı (örn. aynı ürünün siparişleri mutlaka geliş
sırasına göre işlenmeli olsaydı) FIFO SQS kuyruğu gerekirdi.

## 11. "IAM izinleri nasıl kısıtlı?"

Her Lambda sadece kendi ihtiyacı olan kaynağa erişiyor (`template.yaml` →
`Policies`): Order Service sadece `OrdersTable` + SNS `Publish`; Stock
Service sadece `StockTable` + `ProcessedOrdersTable` üzerinde
`TransactWriteItems`; View Service ise **hiçbir tabloya yazamaz**, sadece
`DynamoDBReadPolicy` ile okuyabilir. Stock ve Notification servisleri
birbirinin tablosunu veya SNS'i hiç göremez.

## 12. "Projeyi büyütsen, yeni bir servis (örn. muhasebe) eklesen ne yaparsın?"

Var olan hiçbir servise dokunmadan, `OrderEventsTopic`'e yeni bir SQS
aboneliği eklerim — SNS zaten olayı otomatik olarak yeni kuyruğa da
kopyalar. Bu "açık/kapalı prensip": sistem değişime kapalı, genişlemeye
açık (README Bölüm 1).

---

**Son hatırlatma:** Soruları cevaplarken somut sayı/dosya adı kullan
("StockQueue'da 5 mesaj birikti", "`src/stock_service/app.py`'de
`transact_write_items`") — bu, projeyi gerçekten senin yaptığını/anladığını
gösterir.
