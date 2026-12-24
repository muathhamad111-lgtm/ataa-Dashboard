# نقل لوحة تقارير عطاء إلى خادم ونطاق جديدين

هذا الدليل للفريق التقني في الشركة. نفّذ أقسامه بالترتيب.

**قرارات محسومة:**
- البيئة الجديدة تبدأ نظيفة. تُنشأ حسابات العملاء من جديد، ويُصدر كل عميل مفتاحاً جديداً، وتُسحب البيانات من عطاء من جديد. لا تنقل أي مفتاح أو بيانات من البيئة القديمة.
- يُنقل الكود إلى مستودع خاص للشركة بلا تاريخ Git القديم.
- تعمل نسخة واحدة فقط من الخدمة. لا تشغّلها على خادمين ولا خلف موزّع أحمال، لأن الحالة في ملفات والأقفال محلية.
- لا يدخل أي عميل قبل اكتمال [قائمة القبول](#7-قائمة-القبول).

## 1. المتطلبات

### ما تجهّزه الشركة

| البند | المطلوب |
|---|---|
| الخادم | Ubuntu 24.04 نظيف أو مشترك مع مواقع أخرى على nginx |
| الحجم المقترح | معالجان، وذاكرة 4 غيغابايت، وقرص 40 غيغابايت |
| النطاق | نطاق فرعي مثل `reports.example.com`، وسجل DNS يشير إلى الخادم |
| الشهادة | Let's Encrypt عبر certbot، أو شهادة من الشركة مع سلسلتها ومفتاحها |
| المستودع | مستودع Git خاص، وشخص يملك إضافة deploy key إليه |
| الخادم: الدخول | حساب بصلاحية `sudo` |
| مدير اللوحة | بريد الشخص الذي سيدير العملاء |
| التنبيهات (اختياري) | رابط ويبهوك يقبل `{"text": "..."}` مثل Slack |
| النسخ الخارجية | مكان خارج الخادم لنسخ الاحتياط، ومدير كلمات مرور للمفتاح الرئيسي |

أساس الحجم المقترح: تستهلك الخدمة نحو 120 ميغابايت من الذاكرة، وبيانات أكبر عميل حالي 78 ميغابايت (10,729 طلباً). الباقي هامش للمزامنة وللعملاء الجدد، وهو تقدير لم يُقَس تحت الحمل.

### الشبكة

| الاتجاه | المنفذ | السبب |
|---|---|---|
| وارد | 443 | الموقع |
| وارد | 80 | التحويل إلى HTTPS، وإصدار شهادة certbot وتجديدها |
| وارد | 22 | إدارة الخادم، من عناوين الشركة فقط |
| صادر | 443 | منصة كل عميل وعنوان واجهتها البرمجية، وLet's Encrypt، والويبهوك |
| صادر | 22 | سحب الكود من خادم Git عبر SSH |
| صادر | 80 و443 | مستودعات حزم Ubuntu |

- المنفذ 8795 داخلي (`127.0.0.1`) ولا يُفتح أبداً.
- لا يغيّر سكربت التثبيت الجدار الناري. إن كنت تستعمل `ufw` فافتح المنفذين:
  ```bash
  sudo ufw allow 80,443/tcp
  ```
- إن كان المنفذ 22 الصادر مغلقاً والمستودع على GitHub، فاستعمل المنفذ 443 بالعنوان `ssh://git@ssh.github.com:443/<المنظمة>/<المستودع>.git`، وأضف إلى أمر التثبيت بصمة GitHub نفسها: `--git-host-fingerprint SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU`.
- إن وُجد وكيل عكسي أو WAF أمام الخادم، فاضبط `set_real_ip_from` بعنوانه وحده و`real_ip_header X-Forwarded-For` في nginx. بدونهما يظهر كل الزوار بعنوان واحد، فتُوقف محاولات خاطئة من شخص واحد دخول الجميع.
- تحمّل المتصفحات خط DM Sans من `fonts.googleapis.com`. إن حُجب يظهر خط بديل وتبقى اللوحة تعمل.

## 2. البنية باختصار

- **nginx:** يستقبل HTTPS، ويقدّم ملفات التصميم، ويمرّر الباقي إلى خادم اللوحة.
- **`ataa-dashboard-app`:** خادم اللوحة (`tools/app.py`) على `127.0.0.1:8795`، بالمستخدم `ataasync`.
- **`ataa-dashboard-sync.timer`:** مزامنة يومية لكل العملاء الساعة 11:30 مساءً بتوقيت الرياض.
- **`ataa-dashboard-deploy.timer`:** يسحب الكود من المستودع كل دقيقة، بالمستخدم `ataadash`.
- **`ataa-dashboard-backup.timer`:** نسخة احتياطية يومية الساعة 2:30 صباحاً بتوقيت الرياض.
- **`ataa-dashboard-health.timer`:** فحص سلامة كل 15 دقيقة، مع تنبيه عند وجود مشكلة.

لا توجد قاعدة بيانات. أماكن الملفات في [README.md](../README.md#أماكن-الملفات).

## 3. المستودع الخاص

ينفّذ هذه الخطوة من يملك الوصول إلى المستودع الحالي، على جهازه لا على الخادم.

1. أنشئ مستودعاً خاصاً فارغاً في حساب الشركة، بلا README.
2. صدّر آخر نسخة من الكود بلا تاريخها:
   ```bash
   git clone --depth 1 --branch main <عنوان-المستودع-الحالي> ataa-old
   mkdir ataa-dashboard
   git -C ataa-old archive HEAD | tar -x -C ataa-dashboard
   ```
3. ارفعها إلى المستودع الجديد:
   ```bash
   cd ataa-dashboard
   git init -b main
   git add -A
   git commit -m "Ataa reports dashboard"
   git remote add origin git@github.com:<المنظمة>/<المستودع>.git
   git push -u origin main
   ```
4. تأكد أن الملفات التالية موجودة في المستودع الجديد: `deploy/install.sh` و`deploy/nginx.conf.template` و`tools/keystore.py` و`tools/backup.py` و`tools/healthcheck.py`.

بعد التثبيت، كل دفع إلى الفرع `main` في المستودع الجديد يصل إلى الخادم الجديد خلال دقيقة تقريباً. احمِ هذا الفرع واشترط المراجعة قبل الدمج، لأن الكود المنشور يستطيع قراءة مفاتيح العملاء. الدفع إلى المستودع القديم لا يصل إلى الخادم الجديد.

## 4. التثبيت

ملف واحد يكفي على الخادم. يستنسخ السكربت المستودع بنفسه ويأخذ منه بقية الملفات.

1. انسخ السكربت إلى الخادم:
   ```bash
   scp deploy/install.sh <المستخدم>@<الخادم>:
   ```
2. اعرض الخطوات دون تنفيذ أي منها. ضع قيمك مكان القيم الثلاث:
   ```bash
   sudo bash install.sh --domain reports.example.com --repo git@github.com:ORG/REPO.git --admin-email admin@example.com --tls certbot --dry-run
   ```
   المتوقع: السطر الأخير `0 blocker(s)`. عالج كل سطر يبدأ بـ `BLOCKER` قبل المتابعة.
3. نفّذ الأمر نفسه بلا `--dry-run`:
   ```bash
   sudo bash install.sh --domain reports.example.com --repo git@github.com:ORG/REPO.git --admin-email admin@example.com --tls certbot
   ```
4. في المرة الأولى يتوقف السكربت ويعرض مفتاحاً عاماً يبدأ بـ `ssh-ed25519`. أضفه إلى المستودع للقراءة فقط. في GitHub: Settings ← Deploy keys ← Add deploy key، واترك Allow write access غير محدد.
5. أعد تشغيل أمر الخطوة 3. المتوقع في النهاية: خمسة أسطر تبدأ بـ `ok`، ثم `0 warning(s)`.

احفظ الأمر الكامل بخياراته، فستحتاجه عند كل تحديث للوحدات أو إعداد nginx.

### خيارات أخرى

- **شهادة من الشركة:** ضع الشهادة وسلسلتها في ملف واحد، والمفتاح في ملف بالصلاحيات 600، ثم استبدل `--tls certbot` بما يلي. لا ينسخ السكربت المفتاح، فأبقِ الملفين في مكانهما، وعند التجديد استبدلهما ثم نفّذ `sudo systemctl reload nginx`.
  ```
  --tls files --tls-cert /etc/ssl/company/fullchain.pem --tls-key /etc/ssl/company/privkey.pem
  ```
- **شهادة certbot:** اختيار `--tls certbot` يعني الموافقة على شروط Let's Encrypt. تُرسل تنبيهات الشهادة إلى بريد المدير، ويغيّره الخيار `--certbot-email`.
- **خادم Git غير GitHub:** يتوقف السكربت ويعرض بصمة الخادم. قارنها بالبصمة التي ينشرها مزوّد Git، ثم أضف `--git-host-fingerprint SHA256:...`.
- **فرع آخر:** الخيار `--branch`.

### ما يفعله السكربت وما لا يفعله

- ينشئ المستخدمين `ataadash` و`ataasync` ومجلدات المشروع، ويثبّت الحزم الناقصة فقط، ويثبّت الوحدات، ويضيف موقعاً واحداً إلى nginx، وينشئ حساب المدير.
- لا يغيّر الجدار الناري ولا مواقع nginx الأخرى ولا يرقّي حزماً مثبتة. وإن رفض nginx الإعداد الجديد أعاد السابق وتوقف.
- يمكن إعادة تشغيله في أي وقت. ما لم يتغيّر يبقى كما هو، والمفاتيح وحساب المدير لا تُستبدل.

### التحديث لاحقاً

- **الكود والصفحات:** تصل تلقائياً خلال دقيقة من الدفع.
- **الوحدات وإعداد nginx وسكربت النشر:** تحتاج إعادة التثبيت من نسخة الخادم بالخيارات نفسها:
  ```bash
  sudo bash /var/www/ataa-dashboard/repo/deploy/install.sh --domain reports.example.com --repo git@github.com:ORG/REPO.git --admin-email admin@example.com --tls certbot
  ```

## 5. تشفير مفاتيح العملاء

يفعّله سكربت التثبيت تلقائياً: ينشئ المفتاح الرئيسي في `/etc/ataa-dashboard-master/master.key`، ويكتب مساره في `/etc/default/ataa-dashboard`.

1. تحقق من التشفير:
   ```bash
   cd / && sudo -u ataasync env ATAA_MASTER_KEY_FILE=/etc/ataa-dashboard-master/master.key python3 -I /var/www/ataa-dashboard/repo/tools/keystore.py check
   ```
   المتوقع قبل إضافة العملاء: `encrypted: 0; plaintext: 0; unreadable: 0`.
2. احفظ نسخة من المفتاح الرئيسي في مدير كلمات مرور الشركة. ينفّذ هذا شخص واحد مسؤول، ولا تُرسل القيمة في بريد أو محادثة:
   ```bash
   sudo cat /etc/ataa-dashboard-master/master.key
   ```

- **إن ضاع المفتاح الرئيسي** فلا يمكن فتح مفاتيح العملاء، ويلزم أن يُصدر كل عميل مفتاحاً جديداً.
- **لا تحفظه مع النسخ الاحتياطية** في مكان واحد.
- **إن ظهر أثناء التثبيت** التحذير `this version cannot encrypt client keys`، فالمستودع لا يحوي ملفات التشفير. لا تُدخل أي عميل قبل إضافتها وإعادة التثبيت.

## 6. أول عميل

نفّذ هذا القسم أولاً بعميل اختبار أو بمنصة تجريبية، ثم أكمل قائمة القبول.

### حساب المدير

1. اقرأ كلمة المرور المؤقتة على الخادم:
   ```bash
   sudo cat /var/lib/ataa-dashboard/admin-initial-password
   ```
2. افتح `https://reports.example.com/admin`، وادخل ببريد المدير، وغيّر كلمة المرور. تُطلب 10 أحرف على الأقل تجمع حروفاً وأرقاماً. يُحذف ملف كلمة المرور المؤقتة بعدها تلقائياً.

### إضافة العميل

1. اضغط «إضافة عميل»، واملأ الاسم والمعرّف ورابط المنصة (`https://`) وبريد العميل. المعرّف حروف إنجليزية صغيرة وأرقام وشرطة، ويظهر في رابط العميل.
2. اضغط «نسخ الرسالة كاملة»، وأرسلها إلى العميل بقناة آمنة. لا تظهر كلمة المرور المؤقتة مرة أخرى بعد إغلاق النافذة.

### كيف يُصدر العميل مفتاحه

ينفّذ هذا العميل في منصته، بحساب يملك إدارة الإعدادات:

1. يفتح **الإعدادات ← مفاتيح API** وينشئ مفتاحاً جديداً.
2. يمنحه صلاحيات القراءة الأربع كلها، ولا يمنحه أي صلاحية كتابة:

   | الصلاحية | البيانات |
   |---|---|
   | `beneficiaries.read` | الجهات المستفيدة |
   | `funding_periods.read` | فترات المنح |
   | `funding_applications.read` | طلبات المنح |
   | `projects.read` | المشاريع |
3. ينسخ المفتاح والسر فوراً. **يظهر السر مرة واحدة فقط**، وإن ضاع يُنشئ العميل مفتاحاً آخر.
4. يفتح رابط تقاريره، ويدخل بكلمة المرور المؤقتة ويغيّرها، ثم يُدخل المفتاح والسر في صفحة «ربط منصتك».

لا يُرسل العميل المفتاح أو السر إلى أحد. يُدخلهما بنفسه في الصفحة.

تبدأ المزامنة الأولى فور الربط. تسمح واجهة عطاء بـ 60 طلباً في الدقيقة، فيستغرق أكبر عميل حالي نحو 12 دقيقة.

**إن قُبل المفتاح ثم فشلت المزامنة:** صفحة الربط تختبر `funding_periods.read` وحدها، فالسبب الأرجح نقص إحدى الصلاحيات الأخرى. يظهر الاسم في السجل:

```bash
sudo journalctl -u ataa-dashboard-app -o cat | grep -A3 'sync failed'
```

## 7. قائمة القبول

نفّذ الأوامر على الخادم، بعد القسم 6. ابدأ بضبط النطاق ومعرّف عميل الاختبار:

```bash
D=reports.example.com; C=demo; T=/var/www/ataa-dashboard/repo/tools; cd /
```

### البيئة

**1. الخدمات تعمل.** المتوقع: `active` ست مرات.

```bash
systemctl is-active nginx ataa-dashboard-app ataa-dashboard-sync.timer ataa-dashboard-deploy.timer ataa-dashboard-backup.timer ataa-dashboard-health.timer
```

**2. لا وحدة فاشلة.** المتوقع: `0 loaded units listed`.

```bash
systemctl list-units --failed 'ataa-dashboard-*' --no-pager
```

**3. صفحة المدير تعمل على HTTPS.** المتوقع: `200`. كرّر الأمر من جهاز خارج شبكة الخادم.

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://$D/admin
```

**4. HTTP يتحول إلى HTTPS.** المتوقع: `301 https://<النطاق>/admin`.

```bash
curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' http://$D/admin
```

**5. الشهادة تتجدد** (مع certbot فقط). المتوقع: `all simulated renewals succeeded`، ثم `active`.

```bash
sudo certbot renew --cert-name $D --dry-run; systemctl is-active certbot.timer
```

**6. النشر يعمل من المستودع الخاص.** المتوقع: `0`، ثم رقم آخر إيداع في الفرع.

```bash
sudo systemctl start ataa-dashboard-deploy.service; echo $?; cat /var/www/ataa-dashboard/.deployed
```

**7. الخدمة تعود بعد إعادة تشغيل الخادم.** المتوقع: ينجح البندان 1 و3 بعد دقيقتين من الأمر. إن كان الخادم مشتركاً فنسّق الموعد أولاً.

```bash
sudo reboot
```

### الأمان

**8. فحص الموقع من الخارج.** نفّذه من جهاز آخر عليه Python 3، بعد نسخ `deploy/post-install-check.py` إليه. المتوقع: كل سطر يبدأ بـ `OK`، والأخير `all checks passed`.

```bash
python3 post-install-check.py https://reports.example.com
```

**9. خادم اللوحة داخلي فقط.** المتوقع: سطر واحد فيه `127.0.0.1:8795`.

```bash
ss -ltn | grep 8795
```

**10. بيانات العميل مغلقة بلا دخول.** المتوقع: `401` ثم `404` ثم `403`.

```bash
for p in $C/data/meta.json _data/tenants/$C/meta.json .git/config; do curl -s -o /dev/null -w '%{http_code}\n' https://$D/$p; done
```

**11. حماية الدخول من التخمين.** المتوقع: أغلب المحاولات `429`. يوقف هذا الاختبار دخول المدير من عنوان الخادم نفسه 15 دقيقة، ولا يؤثر في غيره.

```bash
for i in $(seq 12); do curl -s -o /dev/null -w '%{http_code}\n' -H 'Content-Type: application/json' -d '{"email":"nobody@example.com","password":"x"}' https://$D/api/admin/login; done | sort | uniq -c
```

**12. صلاحيات المجلدات.** المتوقع: `ataasync 700` ثلاث مرات، ثم `ataasync 750`.

```bash
sudo stat -c '%U %a %n' /etc/ataa-dashboard /var/lib/ataa-dashboard /etc/ataa-dashboard-master /var/www/ataa-dashboard/synced
```

**13. مفاتيح العملاء مشفّرة.** المتوقع: `encrypted: 1; plaintext: 0; unreadable: 0`، والرقم الأول عدد العملاء المربوطين.

```bash
sudo -u ataasync env ATAA_MASTER_KEY_FILE=/etc/ataa-dashboard-master/master.key python3 -I $T/keystore.py check
```

**14. كلمة مرور المدير المؤقتة حُذفت.** المتوقع: `No such file or directory`.

```bash
sudo ls /var/lib/ataa-dashboard/admin-initial-password
```

**15. عزل العملاء.** أضف عميل اختبار ثانياً، وادخل بحساب الأول، ثم افتح رابط الثاني في المتصفح نفسه. المتوقع: تظهر صفحة دخول الثاني لا تقاريره.

**16. اختبارات العزل والدخول والملاحظات.** تعمل بحسابات ومجلدات مؤقتة خاصة بها ولا تلمس البيانات الحقيقية. المتوقع: السطر الأخير يبدأ بـ `OK`، بعد أقل من دقيقة. إن لم يوجد مجلد `tests` فالاختبارات لم تُدمج في الفرع المنشور.

```bash
cd /var/www/ataa-dashboard/repo && sudo -u nobody env HOME=/tmp python3 -B -m unittest tests.test_isolation tests.test_auth tests.test_feedback
```

### الاتصال بعطاء

**17. الخادم يصل إلى واجهة عطاء.** المتوقع: `401` أو `403`، وكلاهما يعني أن الواجهة ردّت ورفضت طلباً بلا مفتاح. `000` يعني أن الاتصال الصادر محجوب.

```bash
curl -s -o /dev/null -w '%{http_code}\n' -A AtaaReportsSync/1.0 -H 'Accept: application/json' 'https://<نطاق-واجهة-المنصة>/api/v1/open/funding-periods?per_page=1'
```

**18. المزامنة نجحت.** المتوقع: سطر فيه `sync`، ومعرّف العميل، وأعداد السجلات.

```bash
sudo journalctl -u ataa-dashboard-app -o cat | grep " sync $C"
```

**19. الأعداد صحيحة.** قارن عدد الطلبات والمستفيدين في اللوحة بما يظهر في منصة العميل. المتوقع: تطابق، بعد استبعاد السجلات المحذوفة.

**20. المزامنة اليومية تعمل.** المتوقع: `0`. يستغرق الأمر مدة مزامنة كل العملاء.

```bash
sudo systemctl start ataa-dashboard-sync.service; echo $?
```

### النسخ الاحتياطي والتنبيه

**21. النسخة تُنشأ وتُفحص.** المتوقع: `0`، ثم `النسخة سليمة`.

```bash
sudo systemctl start ataa-dashboard-backup.service; echo $?; sudo -u ataasync python3 -I $T/backup.py verify
```

**22. الاستعادة تعمل.** استعادة تجريبية في مجلد مستقل، ثم حذفه. المتوقع: يظهر المجلدان `keys` و`state`.

```bash
B=/var/lib/ataa-dashboard-backups; F=$(sudo ls $B | grep 'tar.gz$' | tail -n 1); sudo -u ataasync python3 -I $T/backup.py restore $B/$F --target $B/restore-test && sudo ls $B/restore-test; sudo rm -r $B/restore-test
```

**23. النسخ يخرج من الخادم.** انسخ ملفات `/var/lib/ataa-dashboard-backups` يومياً إلى مكان خارج الخادم، كل ملف `.tar.gz` مع ملف `.sha256`. المتوقع: تظهر نسخة اليوم في المكان الخارجي. لا يفعل المشروع هذا تلقائياً. لا تحوي النسخة سر الجلسات ولا كلمة مرور المدير الأولى، لكنها تحوي بريد العملاء وملاحظاتهم وملفات مفاتيحهم، فاحفظها في مكان محدود الوصول.

**24. فحص السلامة.** المتوقع: `كل الفحوص سليمة`.

```bash
sudo systemctl start ataa-dashboard-health.service; sudo journalctl -u ataa-dashboard-health -o cat -n 5
```

**25. التنبيه يصل.** ضع رابط الويبهوك في ملفه، ثم أرسل رسالة تجريبية. المتوقع: `أُرسلت الرسالة إلى الويبهوك`، وتصل إلى القناة.

```bash
sudo install -o ataasync -g ataasync -m 600 /dev/null /etc/ataa-dashboard-alert.webhook
sudo nano /etc/ataa-dashboard-alert.webhook
sudo -u ataasync python3 -I $T/healthcheck.py test-alert
```

بلا ويبهوك تُكتب التنبيهات في سجل الخادم فقط. ولا يستطيع الفحص أن يبلّغ عن توقف الخادم كله، فأضف مراقبة خارجية على `https://<النطاق>/admin`.

### ملاحظات العملاء

**26. الملاحظات تصل ويعود الرد.** ادخل بعميل الاختبار، وافتح «الملاحظات والطلبات» من أعلى التقارير، وأضف ملاحظة على إحدى البطاقات، ثم افتح `/admin/feedback` واسأل العميل سؤالاً وأضف ملاحظة داخلية. المتوقع: تظهر الملاحظة عند المدير ببطاقتها، ويظهر السؤال للعميل في الصفحة نفسها، ولا تظهر له الملاحظة الداخلية.

بعد نجاح كل البنود، وإغلاق أي ملاحظة عالية الخطورة من المراجعة الأمنية، احذف عملاء الاختبار من `/admin`، ثم أدخل أول عميل حقيقي.

## 8. التراجع

تبقى البيئة القديمة تعمل حتى القبول، ولم يُنقل منها شيء، فالتراجع لا يفقد بيانات.

- **فشل القبول:** لا تُدخل العملاء، وأبقهم على الرابط القديم. أوقف الجديدة حتى تُعالج المشكلة:
  ```bash
  sudo systemctl disable --now $(systemctl list-unit-files 'ataa-dashboard-*' --state=enabled --no-legend | awk '{print $1}')
  ```
  وللعودة إليها أعد تشغيل سكربت التثبيت.
- **إصدار فيه خلل بعد التشغيل:** تراجع عن الإيداع في المستودع بـ `git revert` ثم ادفع، فيصل التراجع خلال دقيقة. ولإيقاف وصول أي كود جديد مؤقتاً:
  ```bash
  sudo systemctl stop ataa-dashboard-deploy.timer
  ```
- **تلف الحالة أو ملفات المفاتيح:** استعد آخر نسخة سليمة. ضع اسم الملف مكان `<الملف>`:
  ```bash
  B=/var/lib/ataa-dashboard-backups; cd /
  sudo systemctl stop ataa-dashboard-app
  sudo -u ataasync python3 -I /var/www/ataa-dashboard/repo/tools/backup.py restore $B/<الملف> --target $B/restore-1
  sudo cp -a $B/restore-1/state/. /var/lib/ataa-dashboard/
  sudo cp -a $B/restore-1/keys/. /etc/ataa-dashboard/
  sudo rm -f /var/lib/ataa-dashboard/session.key
  sudo systemctl start ataa-dashboard-app
  sudo rm -r $B/restore-1
  ```
  يدخل الجميع من جديد بكلمات مرورهم، لأن سر الجلسات لا يُستعاد وينشئ الخادم غيره. وإن أُخذت النسخة قبل أن يغيّر المدير كلمة مروره الأولى، فاحذف `/var/lib/ataa-dashboard/admin.json` وأعد تشغيل سكربت التثبيت لينشئ حسابه من جديد.
  لا يحذف هذا الملفات الأحدث من النسخة، كعميل أُضيف بعدها. وتُفتح المفاتيح المستعادة بالمفتاح الرئيسي الذي كان مستعملاً وقت النسخ. بيانات التقارير ليست في النسخة، فشغّل `ataa-dashboard-sync.service` بعدها إن فُقدت.

## 9. إغلاق البيئة القديمة

ابدأ بعد القبول، وبعد أن يدخل كل عميل إلى الرابط الجديد وتكتمل مزامنته.

1. **أبلغ العملاء** بالرابط الجديد وبموعد إيقاف القديم.
2. **أوقف الخدمات** على الخادم القديم:
   ```bash
   sudo systemctl disable --now $(systemctl list-unit-files 'ataa-dashboard-*' --state=enabled --no-legend | awk '{print $1}')
   ```
   المتوقع: يردّ الرابط القديم بالرمز `502`.
3. **ألغِ المفاتيح القديمة.** يحذف كل عميل مفتاحه القديم من الإعدادات ← مفاتيح API في منصته. تأكد أنه يحذف القديم لا الجديد، ثم اضغط «مزامنة الآن» في اللوحة الجديدة وتأكد من نجاحها.
4. **احذف البيانات والمفاتيح.** الخادم القديم مشترك مع مشاريع أخرى، فاعرض القائمة وراجعها أولاً:
   ```bash
   sudo ls -d /etc/ataa-dashboard* /etc/default/ataa-dashboard* /var/lib/ataa-dashboard* /var/www/ataa-dashboard /usr/local/bin/ataa-dashboard-deploy /etc/systemd/system/ataa-dashboard-*
   sudo grep -rl ataa_login /etc/nginx/sites-available /etc/nginx/sites-enabled /etc/nginx/conf.d
   ```
   ثم احذف ما ظهر في الأمر الأول، **ولا يمكن التراجع عن هذا الحذف**:
   ```bash
   sudo rm -rf /etc/ataa-dashboard* /etc/default/ataa-dashboard* /var/lib/ataa-dashboard* /var/www/ataa-dashboard /usr/local/bin/ataa-dashboard-deploy /etc/systemd/system/ataa-dashboard-*
   sudo systemctl daemon-reload
   ```
5. **أزل الموقع من nginx.** احذف ملفات اللوحة التي أظهرها أمر `grep` وحدها، ثم:
   ```bash
   sudo nginx -t && sudo systemctl reload nginx
   sudo certbot delete --cert-name <النطاق-القديم>
   ```
6. **احذف المستخدمين:**
   ```bash
   sudo userdel ataadash; sudo userdel ataasync
   ```
7. **احذف سجل DNS** للنطاق القديم، وأي لقطات أو نسخ للخادم القديم تحوي بيانات العملاء.
8. **أغلق المستودع القديم.** اجعله خاصاً ومؤرشفاً. نفّذ هذا بعد الخطوة 2، لأن الخادم القديم يسحب منه الكود.
