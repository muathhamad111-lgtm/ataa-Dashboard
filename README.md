# لوحة تقارير عطاء

لوحة التقارير المتقدمة لمنصة عطاء (TTS). هي صفحة ثابتة تقرأ بيانات واجهة البيانات المفتوحة (Open Data API).

- **الموقع:** https://ataa.dashboard.ttshub.live
- **الصفحة:** `site/index.html`، ونظام التصميم في `site/ds/`.
- **البيانات المحفوظة:** في `site/data/` لبيئة التطوير، وفي `site/data/tenants/<العميل>/` لكل عميل. فهرس العملاء في `site/data/tenants.json`، ولا يحوي أي مفاتيح.
- **«الربط بمفاتيح»** (`#link`): يُدخل الزائر رابط منصة جهته ومفتاحيها، فتُسحب البيانات مباشرة في زيارته فقط. لا يُحفظ شيء في المتصفح ولا يُرسل إلى هذا الخادم.

## المزامنة (على جهاز يملك المفاتيح)

```bash
python3 tools/sync_dev.py                                    # بيئة التطوير: .env ← site/data/
python3 tools/sync_dev.py --env .env.subsc013 --id subsc013  # عميل ← site/data/tenants/subsc013/
python3 tools/server.py                                      # تشغيل محلي مع زر «تحديث الآن»
```

لكل جهة ملف مفاتيح مستقل `.env.<العميل>` فيه المتغيرات التالية:
- `ATAA_API_BASE`
- `ATAA_TENANT`: لمنصات الإنتاج فقط، وقيمته نطاق المنصة.
- `ATAA_API_KEY`
- `ATAA_API_SECRET`
- `ATAA_ENTITY_NAME`

ملفات المفاتيح مستثناة في `.gitignore` ولا تُرفع أبداً.

## النشر

يسحب الخادم فرع `main` كل دقيقة، وينشر مجلد `site/` في `/var/www/ataa-dashboard/public`. ملفات الإعداد في `deploy/`:
- `ataa-dashboard-deploy`: سكربت النشر.
- `ataa-dashboard-deploy.service` و`ataa-dashboard-deploy.timer`: خدمة systemd ومؤقّتها.
- `ataa.dashboard.ttshub.live.conf`: إعداد nginx.

أي دفع إلى `main` يظهر على الموقع خلال دقيقة تقريباً.

## «تحديث الآن» والمزامنة على الخادم

- **مكان المفاتيح:** ملف لكل جهة في `/etc/ataa-dashboard/<الجهة>.env`، مثل `dev.env` و`subsc013.env`. يقرؤه المستخدم `ataasync` وحده.
- **زر «تحديث الآن»:** يرسل الطلب إلى `/api/refresh`. تتولاه الخدمة `ataa-dashboard-refresh` (`tools/refresh_api.py serve`)، فتزامن الجهة المعروضة فقط. كل ضغطة تسحب فوراً (`ATAA_COOLDOWN=0`). لا تعمل إلا مزامنة واحدة في الوقت نفسه، ولكل عنوان 30 طلباً في الدقيقة على الأكثر.
- **المزامنة كل ساعة:** يتولاها المؤقّت `ataa-dashboard-sync.timer` (`refresh_api.py all`) لكل الجهات.
- **مكان البيانات:** تُكتب في `/var/www/ataa-dashboard/synced/data`. ويقدّمها nginx قبل نسخة المستودع، فالنشر من GitHub لا يمسحها.
- **إضافة جهة:** ضع ملف مفاتيحها في `/etc/ataa-dashboard/` بالصلاحيات `600` ومالكه `ataasync`، ثم أعد تشغيل `ataa-dashboard-refresh`.
