# لوحة تقارير عطاء

لوحة التقارير المتقدمة لمنصة عطاء (TTS). هي صفحة ثابتة تقرأ بيانات واجهة البيانات المفتوحة (Open Data API).

- **الموقع:** https://ataa.dashboard.ttshub.live
- **الصفحة:** `site/index.html`، ونظام التصميم في `site/ds/`.
- **البيانات المحفوظة:** في `site/data/` لبيئة التطوير، وفي `site/data/tenants/<العميل>/` لكل عميل. فهرس العملاء في `site/data/tenants.json`، ولا يحوي أي مفاتيح.
- **«الربط بمفاتيح»** (`#link`): يُدخل الزائر رابط منصة جهته ومفتاحيها، فتُسحب البيانات مباشرة في زيارته فقط. لا يُحفظ شيء في المتصفح ولا يُرسل إلى هذا الخادم.

## المزامنة (على جهاز يملك المفاتيح)

```bash
python3 tools/sync_dev.py                                    # بيئة التطوير: .env ← site/data/
python3 tools/sync_dev.py --env .env.moath --id moath  # عميل ← site/data/tenants/moath/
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

- **مكان المفاتيح:** ملف لكل جهة في `/etc/ataa-dashboard/<الجهة>.env`، مثل `dev.env` و`moath.env`. يقرؤه المستخدم `ataasync` وحده.
- **زر «تحديث الآن»:** يرسل الطلب إلى `/api/refresh`. تتولاه الخدمة `ataa-dashboard-refresh` (`tools/refresh_api.py serve`)، فتزامن الجهة المعروضة فقط. كل ضغطة تسحب فوراً (`ATAA_COOLDOWN=0`). لا تعمل إلا مزامنة واحدة في الوقت نفسه، ولكل عنوان 30 طلباً في الدقيقة على الأكثر.
- **المزامنة كل ساعة:** يتولاها المؤقّت `ataa-dashboard-sync.timer` (`refresh_api.py all`) لكل الجهات.
- **مكان البيانات:** تُكتب في `/var/www/ataa-dashboard/synced/data`. ويقدّمها nginx قبل نسخة المستودع، فالنشر من GitHub لا يمسحها.
- **إضافة جهة:** ضع ملف مفاتيحها في `/etc/ataa-dashboard/` بالصلاحيات `600` ومالكه `ataasync`، ثم أعد تشغيل `ataa-dashboard-refresh`.

## صفحة المدير وروابط العملاء

يقدّم الخادم `tools/app.py` كل الصفحات والبيانات بعد التحقق من الجلسة، وnginx يقدّم ملفات `ds/` و`img/` وحدها.

- **`/admin`:** صفحة المدير. الدخول بالبريد وكلمة المرور، وكلمة المرور الأولى مؤقتة وتُغيَّر إلزامياً في أول دخول. منها يُضاف العملاء، وتُحدَّد كلمات مرورهم المؤقتة، ويُنسخ رابط كل عميل، ويُوقف وصوله أو يُحذف.
- **`/<العميل>/report`:** تقارير العميل وحده. يدخل العميل بكلمة المرور التي أرسلها المدير، ثم يغيّرها إلزامياً في أول دخول. بعدها يربط منصته من `/<العميل>/connect`.
- **ربط المنصة:** يحدد المدير رابط المنصة، والعميل يُدخل مفتاحاً واحداً وسراً واحداً. يُتحقق منهما على تلك المنصة قبل الحفظ، والمفتاح الجديد يستبدل القديم.
- **مكان المفاتيح:** تُحفظ في `/etc/ataa-dashboard/<العميل>.env` بالصلاحيات `600`، ولا تُعرض بعد الحفظ.
- **مكان الحالة:** العملاء وكلمات المرور (scrypt) وسر الجلسات في `/var/lib/ataa-dashboard`.
- **بيانات العملاء:** لا تُرفع إلى المستودع. تُكتب على الخادم في `/var/www/ataa-dashboard/synced/data`، ولا تُقرأ إلا عبر `/<العميل>/data/` لجلسة العميل نفسه أو المدير.
- **إنشاء حساب المدير لأول مرة:** على الخادم، بصلاحية المستخدم `ataasync`:
  ```bash
  sudo -u ataasync env ATAA_STATE=/var/lib/ataa-dashboard ATAA_KEYS_DIR=/etc/ataa-dashboard ATAA_OUT=/var/www/ataa-dashboard/synced/data python3 -I /var/www/ataa-dashboard/repo/tools/app.py init-admin --email moath@tts.sa
  ```
  تُكتب كلمة المرور المؤقتة في `/var/lib/ataa-dashboard/admin-initial-password`، وتُحذف بعد تغييرها.
- **التشغيل محلياً:** إعداد `ataa-app` في `.claude/launch.json` يشغّل الخادم على المنفذ 8796، وحالته ومفاتيحه في `.local/` المستثنى من Git.
- **إعادة التشغيل:** يعيد الخادم تشغيل نفسه عندما يحدّث النشر من GitHub ملفات `tools/`.
