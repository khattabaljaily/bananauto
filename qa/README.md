# سكربتات اختبار خطاب (Khattab Test) لـ BananAuto

تعمل على قاعدة تجريبية فقط (`test_<الاسم>`)، ولا تلمس قاعدة التطوير ولا الإنتاج. كلمات المرور فيها وهمية.
**مساراتها تشير إلى `/tmp/ba_qa`**، فانسخها إليه أولاً: `mkdir -p /tmp/ba_qa/shots && cp qa/* /tmp/ba_qa/ && echo '[]' > /tmp/ba_qa/empty.json`

```bash
# 1) الخادم التجريبي (ينشئ قاعدة فارغة)
PYTHONPATH=/tmp/ba_qa .venv/bin/python manage.py testserver /tmp/ba_qa/empty.json --settings=qa_settings --addrport 127.0.0.1:8765 --noinput
# 2) من /tmp/ba_qa وبالترتيب
python s00_setup.py ; python s01_order.py ; python s02_pay.py ; ... s12.py     # (unlock.py بعد s07: تجربة التخمين تقفل الدخول)
```

| الملف | الطبقة |
|---|---|
| `s00`–`s12` | دورات المال والمخزن والرواتب والأدوار والصفحات العامة |
| `t_once.py` | النموذج نفسه 6 مرات متزامنة (مفتاح `_once`) |
| `dbl_prep.py` ثم `dbl.mjs` ثم `dbl_after.py` | النقر المزدوج و Enter مرتين في Chrome |
| `ui_prep.py` ثم `ui.mjs` | أزرار المراحل، رفض العميل، الفني، رد المبلغ، الحذف (على 390) |
| `states.py` | كل انتقال حالة × كل دور (الجدول المتوقع مكتوب فيه من قرارات المالك) |
| `randops.py <بذرة> <عدد>` | عمليات عشوائية ومطابقة من المستندات بعد كل خطوة |
| `matrix.py` | كل رابط × GET/POST × كل دور، ومعه ورشة أخرى |
| `numbers_of.py` + `restore_settings.py` | مطابقة قبل النسخ وبعد الاسترجاع في قاعدة فارغة |
| `reset.py` | استعادة كلمة المرور حتى الدخول بالجديدة (الخادم بإعدادات `qa_mail_settings`: البريد يُكتب في ملفات) |
| `subs.py` | دفعات الاشتراك وإلغاؤها وصلاحيات طاقم المنصة (يلزم مستخدم `root`) |
| `admin_flows.py` | «الدخول كورشة» وحذف ورشة كاملة. **ينشئ نسخة في `backups/deleted-workshops/` تُحذف بعدها** |
| `volume.py` | سنة من البيانات: الزمن وعدد الاستعلامات لكل صفحة |
| `urls.py` / `console_pages.py` ثم `crawl.mjs` (`W1024=1` لعرض 1024) ثم `sheets.py` | تصوير الصفحات ومراجعتها بالعين |

- `manage.py test` يستخدم القاعدة التجريبية نفسها ويمسحها، فلا يُشغَّل أثناء التجارب.
- الخادم لا يعيد تحميل القوالب وحده: أعد تشغيله بعد أي تعديل (`runserver --settings=db_settings --noreload` يحفظ البيانات).
- `console_pages.py` ينشئ نسخة احتياطية في مجلد `backups/` المحلي؛ احذفها بعد التجربة.

## اختبار خطاب 2026-12-01 (المنهج: `/home/khattab/LocalServer/Khattab-Test/`، التقرير: `docs/KHATTAB-TEST-2026-12-01.md`)

القاعدة التجريبية صارت `test_kt_bananauto` (لا تتعارض مع `manage.py test`). الخادم:
`PYTHONPATH=/tmp/ba_qa .venv/bin/python manage.py testserver /tmp/ba_qa/empty.json --settings=kt_settings --addrport 127.0.0.1:8765 --noinput`
ثم `s00_setup.py`، ومنح `desk` الصلاحيات من صفحة الصلاحيات (الحسابات الجديدة تبدأ بلا صلاحيات).

| الملف | الطبقة |
|---|---|
| `perm_matrix.py` | كل مسار ورشة: بلا مفتاحه (GET وPOST → 403، ولا تغيير في القاعدة)، وبمفتاحه وحده، وروابط الصفحة؛ ثم ورشة أخرى على كل مسار |
| `inpage.py` | الصلاحيات داخل الصفحات: التكلفة، السعر، الكمية الافتتاحية، الراتب، مبالغ الرئيسية، سعر الباقة، ما يراه الفني |
| `sec_live.py` | التخمين وتزييف العنوان، إغراق الحجز، خصوصية التواقيع، التصعيد، معرّفات ورشة أخرى في الحقول، CSRF، الجلسات، الاستعادة، إعادة التوجيه، XSS |
| `ripple.py` | أثر كل عملية بفرق القاعدة كاملة (`Khattab-Test/tools/dbdiff.py`) |
| `get_nochange.py` | كل صفحة GET لا تغيّر القاعدة |
| `uploads.py` | ملفات سليمة ومعادية في رفع الصور |
| `cross.py` | الرقم نفسه في الشاشات المختلفة |
| `fingerprint.py` + `kt_backupsrc.py` + `kt_restore.py` | بصمة كل جدول قبل النسخ وبعد الاسترجاع في قاعدة فارغة |
| `mock_ai.py` + `kt_ai.py` | خدمة ذكاء وهمية محلية (نجاح، 401، 429، 500، رد فاسد، بطء) |
| `load.py` | حمل متزامن على gunicorn (`kt_live.py`) |
| `build_sweep.py` | قائمة الصفحات وجلسات الأدوار لـ`Khattab-Test/tools/ui_sweep.py` (خادم `DEBUG=False` على 8766 بـ`kt_live.py` بعد `collectstatic`) |
| `kt_live_log.py` | `DEBUG=False` مع سجل الأخطاء على الشاشة (لتتبع أخطاء 500) |
| `kt_cov.py` | خادم تحت قياس التغطية |

- **لا تُشغَّل `admin_flows.py` أثناء مسح الواجهات**: يحذف «ورشة المراجعة».
- `s06_roles.py` و`s07_adv.py` كُتبا قبل الصلاحيات الجديدة؛ يحل محلهما `perm_matrix.py` و`inpage.py`.
