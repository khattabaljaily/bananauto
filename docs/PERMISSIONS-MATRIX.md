# BananAuto: مصفوفة الصلاحيات (مسودة للمراجعة، 2026-12-01)

مأخوذة من نظام الروابط نفسه. لا تشمل لوحة المنصة (لها صلاحياتها) ولا صفحات العميل العامة ولا الدخول والتسجيل.

## 1. المسارات

| القسم | الصلاحية | ما تشمله | المسارات |
|---|---|---|---|
| الرئيسية | `open` | متاح لكل مستخدم، ومحتواه يتبع الصلاحيات | `dashboard`، `search` |
| الرئيسية | `open` | متاح لكل مستخدم (تنبيهاته الخاصة فقط) | `alerts`، `alerts_api`، `alerts_read_all`، `alert_open` |
| أوامر الشغل | `orders.view` | عرض القائمة والأمر | `orders:list`، `orders:detail` |
| أوامر الشغل | `orders.create` | إنشاء أمر واستقبال سريع (يضيف عميلاً وسيارة) | `orders:create`، `orders:quick`، `orders:quick_plate`، `orders:quick_lookup` |
| أوامر الشغل | `orders.items` | بنود العرض والأعمال الإضافية والباقة ومناطق العطل | `orders:item_add`، `orders:item_delete`، `orders:extra_add`، `orders:use_package`، `orders:save_zones`، `orders:apply_suggestions` |
| أوامر الشغل | `orders.status` | تغيير الحالة (تفصيله في «عمليات داخل الصفحة») | `orders:set_status` |
| أوامر الشغل | `orders.assign` | إسناد الفني | `orders:assign` |
| أوامر الشغل | `orders.follow` | ملاحظات وصور وفحص | `orders:note_add`، `orders:photo_add`، `orders:inspect` |
| أوامر الشغل | `orders.publish` | إظهار الصورة للعميل | `orders:photo_toggle` |
| أوامر الشغل | `orders.sign` | توقيع العميل وحذفه | `orders:sign`، `orders:sign_delete` |
| أوامر الشغل | `orders.ai` | الذكاء الاصطناعي (يستهلك حصة الورشة) | `orders:diagnose`، `orders:explain`، `orders:photo_analyze`، `orders:obd` |
| لوحة الورشة | `bays.view` | عرض | `orders:bays` |
| لوحة الورشة | `bays.manage` | المنصات والتوزيع والوقت المقدر | `orders:bay_create`، `orders:bay_assign`، `orders:bay_delete`، `orders:estimate` |
| مطالبات التأمين | `claims.view` | عرض وطباعة | `orders:claims`، `orders:claim_print` |
| مطالبات التأمين | `claims.edit` | إنشاء وتعديل (صفحة التعديل نفسها) | `orders:claim`، `orders:claim_new` |
| مطالبات التأمين | `claims.delete` | حذف | `orders:claim_delete` |
| الطوارئ | `sos.view` | عرض | `roadside:list`، `roadside:detail` |
| الطوارئ | `sos.manage` | متابعة وتحويل إلى أمر | `roadside:update`، `roadside:to_order` |
| الاستلام والتوصيل | `valet.view` | عرض | `roadside:valet_list`، `roadside:valet_detail` |
| الاستلام والتوصيل | `valet.manage` | متابعة وتحويل إلى أمر (يضيف رسم الخدمة) | `roadside:valet_update`، `roadside:valet_to_order` |
| العملاء والسيارات | `customers.view` | عرض وملصق QR | `customers:list`، `customers:detail`، `customers:vehicle_detail`، `customers:sticker` |
| العملاء والسيارات | `customers.add` | إضافة | `customers:create`، `customers:vehicle_create` |
| العملاء والسيارات | `customers.edit` | تعديل | `customers:customer_edit`، `customers:vehicle_edit` |
| العملاء والسيارات | `customers.delete` | حذف | `customers:customer_delete`، `customers:vehicle_delete` |
| الحجوزات | `bookings.view` | عرض | `customers:bookings` |
| الحجوزات | `bookings.manage` | معالجة | `customers:booking_done` |
| التذكيرات والرسائل | `messages.view` | عرض | `customers:reminders`، `notifications` |
| التذكيرات والرسائل | `messages.send` | إرسال وتجاهل | `customers:reminder_send`، `notification_send`، `notification_skip` |
| باقات الخدمة | `packages.view` | عرض (POST داخلها ينشئ باقة: packages.manage) | `customers:packages` |
| باقات الخدمة | `packages.sell` | بيع | `customers:package_sell` |
| باقات الخدمة | `packages.manage` | إيقاف وتفعيل | `customers:package_toggle` |
| باقات الخدمة | `packages.cancel` | إلغاء البيع | `customers:package_cancel` |
| الفواتير | `invoices.view` | عرض وطباعة | `invoices:list`، `invoices:detail`، `invoices:print` |
| الفواتير | `invoices.create` | إصدار | `invoices:create` |
| الفواتير | `invoices.pay` | قبض دفعة | `invoices:pay` |
| الفواتير | `invoices.edit` | تعديل وخصم ومرتجع | `invoices:edit` |
| الفواتير | `invoices.cancel_payment` | إلغاء دفعة | `invoices:payment_cancel` |
| الفواتير | `invoices.refund` | رد مبلغ | `invoices:refund` |
| الحسابات | `finance.view` | عرض وكشوف الحساب | `finance:home`، `finance:entries`، `finance:cashbox`، `finance:customer`، `finance:supplier`، `finance:employee` |
| الحسابات | `finance.voucher_add` | إضافة سند | `finance:voucher_add` |
| الحسابات | `finance.voucher_cancel` | إلغاء سند | `finance:voucher_cancel` |
| الحسابات | `finance.cashboxes` | إدارة الخزائن | `finance:cashboxes` |
| المصروفات | `expenses.view` | عرض (POST داخلها يضيف: expenses.add) | `expenses` |
| المصروفات | `expenses.delete` | حذف | `expense_delete` |
| الرواتب | `payslips.view` | عرض | `payroll:payslips`، `payroll:payslip` |
| الرواتب | `payslips.create` | إنشاء كشف | `payroll:payslip_new` |
| الرواتب | `payslips.pay` | صرف | `payroll:payslip_pay` |
| الرواتب | `payslips.cancel` | إلغاء وحذف | `payroll:payslip_cancel`، `payroll:payslip_delete` |
| السلف | `advances.view` | عرض (POST داخلها يضيف: advances.add) | `payroll:advances` |
| السلف | `advances.cancel` | إلغاء | `payroll:advance_cancel` |
| الحوافز والخصومات | `incentives.view` | عرض (POST داخلها يضيف: incentives.add) | `payroll:incentives` |
| الحوافز والخصومات | `incentives.cancel` | إلغاء | `payroll:incentive_cancel` |
| تكلفة العمالة | `labor_report.view` | عرض | `payroll:report` |
| التقارير | `reports.view` | عرض | `reports:overview` |
| المخزن | `parts.view` | عرض وحركة القطعة | `inventory:list`، `inventory:history` |
| المخزن | `parts.add` | إضافة | `inventory:create` |
| المخزن | `parts.edit` | تعديل | `inventory:edit` |
| المخزن | `parts.delete` | حذف | `inventory:delete` |
| المخزن | `stock.view` | عرض الحركات | `inventory:movements` |
| المخزن | `stock.move` | شراء مباشر / مرتجع / تالف | `inventory:move` |
| المخزن | `stock.reverse` | عكس حركة | `inventory:movement_reverse` |
| المخزن | `stock.count` | الجرد | `inventory:count` |
| المخزن | `stock.report` | تقرير المخزون (قيمته تحتاج parts.cost) | `inventory:report` |
| الموردون | `suppliers.view` | عرض | `inventory:suppliers` |
| الموردون | `suppliers.edit` | إضافة وتعديل | `inventory:supplier_new`، `inventory:supplier_edit` |
| الموردون | `suppliers.delete` | حذف | `inventory:supplier_delete` |
| أوامر الشراء | `po.view` | عرض | `inventory:po_list`، `inventory:po_detail` |
| أوامر الشراء | `po.manage` | إنشاء وتعديل (والاستلام po.receive) | `inventory:po_from_low`، `inventory:po_update` |
| الموظفون والفنيون | `staff.view` | عرض | `payroll:home`، `payroll:technicians` |
| الموظفون والفنيون | `staff.edit` | إضافة وتعديل الملف | `payroll:employee_new`، `payroll:employee_edit`، `payroll:technician_new`، `payroll:technician_edit` |
| الموظفون والفنيون | `staff.delete` | حذف | `payroll:employee_delete` |
| الموظفون والفنيون | `users.manage` | إيقاف وحذف حساب الدخول | `payroll:account_toggle`، `payroll:account_delete` |
| الإدارة | `settings.manage` | إعدادات الورشة والصفحة العامة | `workshop_settings`، `public_settings`، `public_service_add`، `public_service_delete` |
| الإدارة | `activity.view` | سجل النشاط | `activity` |
| الإدارة | `data.export` | تنزيل كل بيانات الورشة (اقتراح: للمالك وحده) | `export_data` |
| الإدارة | `owner` | الاشتراك والإيصالات: للمالك وحده | `subscription`، `my_receipt` |
| الدعم | `open` | متاح للجميع | `support`، `support_new`، `support_ticket`، `support_close`، `news` |
| شاشات الفني | `tech` | للفني وحده | `orders:mine`، `orders:take` |

## 2. عمليات داخل الصفحة الواحدة (فحص المسار وحده لا يكفي)

| الموضع | العملية | الصلاحية |
|---|---|---|
| تغيير الحالة | تسجيل موافقة العميل نيابة عنه | `orders.approve` |
| تغيير الحالة | تسليم السيارة (يخصم المخزن) | `orders.deliver` |
| تغيير الحالة | إلغاء أمر غير مفوتر | `orders.cancel` |
| تغيير الحالة | إلغاء أمر مفوتر أو مسلَّم (اليوم للمالك) | `orders.cancel_billed` |
| تغيير الحالة | باقي الانتقالات | `orders.status` |
| توزيع المنصات | وضع أمر معتمد على منصة يحوله «قيد الإصلاح» دون المرور بقواعد الحالة | `bays.manage` ومعها `orders.status` |
| بنود العرض | كتابة سعر البند (مفتوح اليوم لموظف المكتب) | قرار 1 |
| أمر الشراء | حفظ، إضافة، إرسال، إلغاء | `po.manage` |
| أمر الشراء | استلام (يدخل المخزن ويسجل ديناً للمورد) | `po.receive` |
| حركة المخزن | شراء مباشر (قد يدفع من خزينة) / مرتجع / تالف | `stock.purchase` / `stock.return` / `stock.damage` |
| القطعة | الكمية الافتتاحية (تدخل مخزوناً) | `parts.opening` |
| القطعة | رؤية سعر التكلفة وتعديله مباشرة | `parts.cost` |
| القطعة | تعديل سعر البيع | `parts.price` |
| الباقات | إنشاء باقة (POST في صفحة العرض) | `packages.manage` |
| الباقات | تغيير سعر البيع | `packages.price` |
| المصروفات، السلف، الحوافز | الإضافة بـPOST في صفحة العرض | `*.add` |
| الخزائن | إضافة وتعديل وتعطيل ورصيد افتتاحي | `finance.cashboxes` |
| ملف الموظف | الراتب ونظام الأجر | `staff.salary` |
| ملف الموظف | إنشاء حساب دخول وتغيير كلمة المرور (داخل النموذج نفسه) | `users.manage` |
| رابط المتابعة | موافقة العميل ورفضه وتقييمه | عام (للعميل)، بلا تغيير |

## 3. أماكن تعرض بيانات خارج صفحاتها

| الموضع | ما يظهر | يتبع |
|---|---|---|
| الرئيسية | تحصيل اليوم، رسم الإيراد، المستحقات | `reports.view` أو `finance.view` |
| الرئيسية | الأعداد (حجوزات، مخزون منخفض، طوارئ، تذكيرات)، التقييم، الاختصارات | صلاحية عرض كل قسم |
| البحث العام | الأوامر، العملاء وهواتفهم | `orders.view`، `customers.view` |
| القائمة الجانبية وشارات الأعداد ولوحة البحث | الروابط والأعداد | صلاحية عرض كل قسم |
| صفحة الأمر | الأسعار والإجمالي، أزرار الفاتورة، الفني، التأمين، التوقيع، الذكاء | صلاحية كل عملية |
| صفحة السيارة | مجموع الصرف وأسعار البنود، كشف الحساب | `invoices.view`، `finance.view` |
| صفحة العميل | أوامره، كشف الحساب | `orders.view`، `finance.view` |
| المخزن وحركة القطعة وأمر الشراء والتقرير | التكلفة وقيمة المخزون | `parts.cost` |
| صفحة الفنيين | أجرة العمل المفوترة، كشف الحساب | `reports.view`، `finance.view` |
| قوائم الخزائن (دفع، رد، شراء، سلفة، راتب) | الخزائن المتاحة | صلاحية العملية نفسها |
| تنبيهات ملاحظات الفني (الجرس) | تذهب اليوم لكل مالك وموظف مكتب | من عنده `orders.view` |
| شاشة الاشتراك | يصلها كل مستخدم عند قفل الاشتراك، والدفعات للمالك | بلا تغيير |

## 4. الفني (ثابت)

أوامره فقط: عرض، استلام أمر غير مسند، بدء الإصلاح وإكماله، ملاحظات وصور وفحص، لوحة الورشة (عرض)، التنبيهات، الدعم.
يصل اليوم أيضاً إلى `orders:obd` (يستهلك حصة الذكاء): قرار 3.

## 5. خارج صلاحيات الشاشات

- **ملفات الرفع `/media/`:** يقدمها nginx (`deploy/nginx-bananauto.conf`) بلا أي تحقق. اسم ملف توقيع العميل متوقع (`signatures/سنة/شهر/sig-<رقم الأمر>-in.png`) ورقم الأمر الداخلي متسلسل. من قراءة الكود والإعداد، ولم يُجرَّب على الإنتاج. صور الأوامر تحتفظ باسم الملف المرفوع. صور تذاكر الدعم كذلك.
- **البريد الآلي للورشة:** يذهب لأول مالك (بلا تغيير).
- **لوحة المنصة والدخول كورشة:** تدخل بصفة المالك (بلا تغيير).

## 6. طريقة الإثبات بعد التنفيذ

- المنع افتراضي: أي مسار ورشة بلا صلاحية معلنة يُرفض، واختبار آلي يفشل إذا أضيف مسار غير مصنف.
- لكل مسار وعملية: مستخدم بلا الصلاحية (403 ولا تغيير في البيانات)، ومستخدم بها (ينجح).
- لكل صلاحية وحدها: لا تظهر في الصفحات روابط أو أزرار تؤدي إلى 403.
- عزل الورش، والفني، ومنع الترقية الذاتية.

## 7. ما تغيّر أثناء التنفيذ (المرجع النهائي: `apps/accounts/perms.py`)

- مسارات الفنيين المتعددين: `orders:unassign` و`orders:item_technician` بصلاحية إسناد الفني، و`orders:items_delete` ببنود العرض، و`customers:suggest` لمن يرى العملاء أو يضيفهم أو ينشئ أمراً.
- جديد: `permissions` (صفحة الصلاحيات) بصلاحية حسابات الدخول، و`/sig/` لعرض التوقيع بعد التحقق من المستخدم أو رابط العميل.
- `payroll:technician_new` تحتاج صلاحيتين: ملف الموظف وحسابات الدخول.
- تقييم العملاء في الرئيسية يراه كل من ليس فنياً.
