#!/bin/bash
# تثبيت لوحة تقارير عطاء على خادم Ubuntu 24.04. الدليل الكامل: deploy/MIGRATION.md
#
# - ملف واحد يكفي على الخادم: يستنسخ المستودع بنفسه ويأخذ منه الوحدات وقالب nginx.
# - يُعاد تشغيله بأمان: ما هو صحيح يبقى، وما تغيّر في المستودع يُحدَّث.
# - لا يلمس إلا ملفات هذا المشروع: لا يغيّر الجدار الناري ولا مواقع nginx الأخرى ولا يرقّي حزماً مثبتة.
# - لا يطبع أي سر. كلمة مرور المدير المؤقتة تبقى في الملف الذي ينشئه tools/app.py init-admin.
# الرسائل بالإنجليزية لأن طرفيات SSH كثيراً ما تعرض العربية معكوسة.
set -euo pipefail
umask 022

BASE=/var/www/ataa-dashboard
REPO=$BASE/repo
KEYS_DIR=/etc/ataa-dashboard
STATE_DIR=/var/lib/ataa-dashboard
DEPLOY_DIR=/etc/ataa-dashboard-deploy
DEPLOY_KEY=$DEPLOY_DIR/deploy_key
KNOWN_HOSTS=$DEPLOY_DIR/known_hosts
DEPLOY_CONF=$DEPLOY_DIR/deploy.conf
MASTER_DIR=/etc/ataa-dashboard-master
DEFAULTS=/etc/default/ataa-dashboard
UNITS=/etc/systemd/system
SITE_AVAILABLE=/etc/nginx/sites-available/ataa-dashboard.conf
SITE_ENABLED=/etc/nginx/sites-enabled/ataa-dashboard.conf
APP_PORT=8795
PACKAGES=(python3 python3-cryptography nginx git rsync openssh-client openssl curl ca-certificates tzdata)
# بصمة خادم GitHub (ED25519) كما تنشرها https://api.github.com/meta
GITHUB_FINGERPRINT="SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU"

DOMAIN="" REPO_URL="" ADMIN_EMAIL="" BRANCH=main TLS="" TLS_CERT="" TLS_KEY="" CERTBOT_EMAIL="" FINGERPRINT="" DRY=0
BLOCKERS=0 WARNINGS=0 RESTART_APP=0 SRC=""

usage() {
  cat <<'U'
Installs the Ataa reports dashboard on Ubuntu 24.04. Run as root; safe to run again.

Usage:
  install.sh --domain D --repo URL --admin-email E --tls certbot|files [options]

Required:
  --domain D                 public host name, e.g. reports.example.com
  --repo URL                 git@host:org/repo.git, ssh://git@host[:port]/org/repo.git, or https://host/org/repo.git (public repo only)
  --admin-email E            sign-in email of the dashboard administrator
  --tls certbot              get a Let's Encrypt certificate. Choosing this accepts the Let's Encrypt terms of service
  --tls files                use a certificate you supply (needs --tls-cert and --tls-key)

Options:
  --tls-cert FILE            full chain in PEM (leaf certificate first)
  --tls-key FILE             private key in PEM; used in place, never copied or printed
  --certbot-email E          contact for certificate notices (default: the admin email)
  --branch B                 branch to deploy (default: main)
  --git-host-fingerprint F   SHA256:... of the Git server's SSH key. Built in for github.com; required for any other SSH host
  --dry-run                  print every step and change nothing
  -h, --help

Exit codes: 0 done, 1 error, 2 bad arguments, 3 the deploy key must be added to the repository, then run the same command again.
U
}

step() { printf '\n== %s\n' "$*"; }
info() { printf '   %s\n' "$*"; }
warn() { WARNINGS=$((WARNINGS + 1)); printf '   WARNING: %s\n' "$*" >&2; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }
bad_arg() { printf 'ERROR: %s\n\n' "$*" >&2; usage >&2; exit 2; }
# مانع: يوقف التثبيت الفعلي، ويُعرض فقط في التشغيل التجريبي
blocker() { BLOCKERS=$((BLOCKERS + 1)); printf '   BLOCKER: %s\n' "$*" >&2; }
run() {
  if [ "$DRY" = 1 ]; then
    printf '   would run:'
    printf ' %q' "$@"
    printf '\n'
  else
    "$@"
  fi
}

# ---------- arguments ----------
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1; shift; continue ;;
    -h | --help) usage; exit 0 ;;
  esac
  [ $# -ge 2 ] || bad_arg "unknown option or missing value: $1"
  case "$1" in
    --domain) DOMAIN=${2,,} ;;
    --repo) REPO_URL=$2 ;;
    --admin-email) ADMIN_EMAIL=${2,,} ;;
    --tls) TLS=$2 ;;
    --tls-cert) TLS_CERT=$2 ;;
    --tls-key) TLS_KEY=$2 ;;
    --certbot-email) CERTBOT_EMAIL=$2 ;;
    --branch) BRANCH=$2 ;;
    --git-host-fingerprint) FINGERPRINT=$2 ;;
    *) bad_arg "unknown option: $1" ;;
  esac
  shift 2
done

EMAIL_RE='^[^@[:space:]]+@[^@[:space:]]+\.[a-z]{2,}$'
[[ $DOMAIN =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]$ ]] || bad_arg "--domain must be a host name without https://"
[[ $ADMIN_EMAIL =~ $EMAIL_RE ]] || bad_arg "--admin-email is missing or not valid"
[ -n "$CERTBOT_EMAIL" ] || CERTBOT_EMAIL=$ADMIN_EMAIL
[[ ${CERTBOT_EMAIL,,} =~ $EMAIL_RE ]] || bad_arg "--certbot-email is not valid"
if ! [[ $BRANCH =~ ^[A-Za-z0-9][A-Za-z0-9._/-]*$ ]] || [[ $BRANCH == *..* ]]; then bad_arg "--branch is not valid"; fi
[ -z "$FINGERPRINT" ] || [[ $FINGERPRINT =~ ^SHA256:[A-Za-z0-9+/]{43}$ ]] || bad_arg "--git-host-fingerprint must look like SHA256:..."

GIT_SSH=0 GIT_HOST="" GIT_PORT=22
if [[ $REPO_URL =~ ^https://([A-Za-z0-9.-]+)(:[0-9]+)?/[A-Za-z0-9._/~-]+$ ]]; then
  GIT_HOST=${BASH_REMATCH[1]}
elif [[ $REPO_URL =~ ^ssh://[A-Za-z0-9._-]+@([A-Za-z0-9.-]+)(:([0-9]+))?/[A-Za-z0-9._/~-]+$ ]]; then
  GIT_SSH=1 GIT_HOST=${BASH_REMATCH[1]} GIT_PORT=${BASH_REMATCH[3]:-22}
elif [[ $REPO_URL =~ ^[A-Za-z0-9._-]+@([A-Za-z0-9.-]+):[A-Za-z0-9._/~-]+$ ]]; then
  GIT_SSH=1 GIT_HOST=${BASH_REMATCH[1]}
else
  # العنوان نفسه لا يُطبع: قد يحوي رمز دخول كتبه أحدهم فيه
  bad_arg "--repo is missing or not in a supported form (never put a user name or token in an https address)"
fi
if [ -z "$FINGERPRINT" ] && [ "$GIT_HOST" = github.com ]; then FINGERPRINT=$GITHUB_FINGERPRINT; fi

case "$TLS" in
  certbot)
    [ -z "$TLS_CERT$TLS_KEY" ] || bad_arg "--tls-cert and --tls-key go with --tls files"
    TLS_CERT=/etc/letsencrypt/live/$DOMAIN/fullchain.pem
    TLS_KEY=/etc/letsencrypt/live/$DOMAIN/privkey.pem
    ;;
  files)
    for f in "$TLS_CERT" "$TLS_KEY"; do
      [[ $f =~ ^/[A-Za-z0-9._/-]+$ ]] || bad_arg "--tls files needs --tls-cert and --tls-key as absolute paths (letters, digits, . _ - /)"
    done
    ;;
  *) bad_arg "--tls must be certbot or files" ;;
esac

# ---------- checks (read only) ----------
have() { command -v "$1" >/dev/null 2>&1; }
installed() { [ "$(dpkg-query -W -f='${db:Status-Status}' "$1" 2>/dev/null)" = installed ]; }
port_owner() { ss -ltnpH "sport = :$1" 2>/dev/null | sed -n 's/.*users:((\"\([^\"]*\)\".*/\1/p' | sort -u | tr '\n' ' '; }

preflight() {
  step "Requirements"
  local id="" ver="" mem disk p owner dup addrs
  if [ -r /etc/os-release ]; then
    # shellcheck source=/dev/null
    id=$(. /etc/os-release && echo "${ID:-}")
    # shellcheck source=/dev/null
    ver=$(. /etc/os-release && echo "${VERSION_ID:-}")
  fi
  if [ "$id $ver" = "ubuntu 24.04" ]; then info "system: Ubuntu 24.04"; else blocker "needs Ubuntu 24.04, found: ${id:-unknown} ${ver:-}"; fi
  if [ "$(id -u)" = 0 ]; then info "running as root"; else blocker "run as root (sudo)"; fi
  if [ -d /run/systemd/system ]; then info "systemd is running"; else blocker "systemd is not running"; fi

  mem=$(awk '/^MemTotal/ {print int($2 / 1024)}' /proc/meminfo 2>/dev/null || echo 0)
  if [ "$mem" -ge 1900 ]; then info "memory: $mem MB"; else warn "memory is $mem MB; 2 GB is the practical minimum, 4 GB recommended"; fi
  disk=$(df -Pm /var 2>/dev/null | awk 'NR == 2 {print $4}')
  if [ "${disk:-0}" -lt 3000 ]; then blocker "less than 3 GB free on /var"
  elif [ "$disk" -lt 10000 ]; then warn "only $disk MB free on /var; 10 GB recommended"
  else info "free space on /var: $disk MB"; fi

  if have ss; then
    for p in 80 443; do
      owner=$(port_owner "$p")
      if [ -n "${owner// /}" ] && [ "$owner" != "nginx " ]; then blocker "port $p is used by: $owner(this project needs nginx on it)"; fi
    done
    if [ -n "$(ss -ltnH "sport = :$APP_PORT" 2>/dev/null)" ] && ! systemctl is-active -q ataa-dashboard-app 2>/dev/null; then
      blocker "port $APP_PORT is used by another program"
    fi
  fi
  if systemctl is-active -q ataa-dashboard-refresh 2>/dev/null; then
    blocker "the retired ataa-dashboard-refresh service is running on port $APP_PORT; run: systemctl disable --now ataa-dashboard-refresh"
  fi

  if have nginx; then
    if [ "$(id -u)" = 0 ] && ! nginx -t >/dev/null 2>&1; then blocker "the current nginx configuration is already broken (nginx -t); fix it first"; fi
    # موقع آخر على الخادم بالنطاق نفسه، أو نسخة يدوية من إعداد اللوحة: لا نغيّر ملفاً ليس لنا
    dup=$(grep -rlE "zone=ataa_login:|server_name[^;]*[[:space:]]${DOMAIN//./\\.}([[:space:]]|;)" /etc/nginx/sites-enabled/ /etc/nginx/conf.d/ 2>/dev/null | grep -vxF "$SITE_ENABLED" || true)
    [ -z "$dup" ] || blocker "another nginx file already serves this domain or this dashboard: $dup"
  fi

  if [ "$TLS" = files ]; then check_cert_files; fi
  addrs=$(getent ahosts "$DOMAIN" 2>/dev/null | awk '{print $1}' | sort -u | tr '\n' ' ' || true)
  if [ -n "$addrs" ]; then info "$DOMAIN resolves to: $addrs(check that this is this server)"
  elif [ "$TLS" = certbot ] && [ ! -e "$TLS_CERT" ]; then blocker "$DOMAIN does not resolve yet; Let's Encrypt needs the DNS record first"
  else warn "$DOMAIN does not resolve yet"; fi

  if [ "$BLOCKERS" -gt 0 ] && [ "$DRY" = 0 ]; then die "$BLOCKERS requirement(s) not met; nothing was changed"; fi
}

check_cert_files() {
  if [ "$(id -u)" != 0 ] || ! have openssl; then info "certificate files will be checked during the installation"; return 0; fi
  if [ ! -r "$TLS_CERT" ] || [ ! -r "$TLS_KEY" ]; then blocker "certificate or key file not found"; return 0; fi
  if ! openssl x509 -in "$TLS_CERT" -noout -checkend 604800 >/dev/null 2>&1; then blocker "the certificate is not valid PEM, has expired, or expires within 7 days"; return 0; fi
  if ! openssl x509 -in "$TLS_CERT" -noout -checkhost "$DOMAIN" 2>/dev/null | grep -q 'does match'; then blocker "the certificate does not cover $DOMAIN"; fi
  # -passin: مفتاح محمي بعبارة مرور يُرفض بدل أن يتوقف السكربت منتظراً إدخالاً
  if [ "$(openssl x509 -in "$TLS_CERT" -noout -pubkey 2>/dev/null)" != "$(openssl pkey -in "$TLS_KEY" -passin pass: -pubout 2>/dev/null)" ]; then
    blocker "the private key does not match the certificate, or it is protected by a passphrase"
  else info "certificate and key match"; fi
}

# ---------- building blocks ----------
# put <المصدر> <الوجهة> <المالك> <المجموعة> <الصلاحيات>: ينسخ عند الاختلاف فقط. يرجع 0 إن تغيّر شيء
put() {
  if [ -e "$2" ] && cmp -s "$1" "$2" && [ "$(stat -c '%U:%G %a' "$2")" = "$3:$4 ${5#0}" ]; then info "unchanged: $2"; return 1; fi
  if [ "$DRY" = 1 ]; then info "would write: $2 ($3:$4 $5)"; return 0; fi
  install -o "$3" -g "$4" -m "$5" -T "$1" "$2"
  info "written: $2"
}

ensure_user() { # الاسم، المجلد الأساسي
  if id "$1" >/dev/null 2>&1; then info "user exists: $1"; return 0; fi
  run useradd --system --user-group --no-create-home --home-dir "$2" --shell /usr/sbin/nologin "$1"
  [ "$DRY" = 1 ] || info "user created: $1"
}

ensure_dir() { # المسار، المالك، المجموعة، الصلاحيات
  if [ -d "$1" ] && [ "$(stat -c '%U:%G %a' "$1")" = "$2:$3 ${4#0}" ]; then info "directory exists: $1"; return 0; fi
  run install -d -o "$2" -g "$3" -m "$4" "$1"
  [ "$DRY" = 1 ] || info "directory set: $1 ($2:$3 $4)"
}

as_deploy() { runuser -u ataadash -- env HOME="$BASE" GIT_TERMINAL_PROMPT=0 ${GIT_SSH_COMMAND:+GIT_SSH_COMMAND="$GIT_SSH_COMMAND"} "$@"; }

# ---------- steps ----------
install_packages() {
  step "Packages"
  local missing=() p
  if [ "$TLS" = certbot ] && ! have certbot; then PACKAGES+=(certbot); fi
  for p in "${PACKAGES[@]}"; do installed "$p" || missing+=("$p"); done
  if [ ${#missing[@]} = 0 ]; then info "all packages are installed"; return 0; fi
  # NEEDRESTART_SUSPEND: لا تُعاد خدمات مشاريع أخرى على الخادم بسبب هذا التثبيت
  run env DEBIAN_FRONTEND=noninteractive apt-get update -q
  run env DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 apt-get install -y -q -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold --no-upgrade --no-install-recommends "${missing[@]}"
}

create_layout() {
  step "Users and directories"
  ensure_user ataadash "$BASE"   # ينشر الكود
  ensure_user ataasync "$STATE_DIR" # يشغّل اللوحة والمزامنة
  [ -d /var/www ] || run install -d -m 0755 /var/www
  ensure_dir "$BASE" ataadash www-data 0755
  ensure_dir "$BASE/public" ataadash www-data 0755
  ensure_dir "$BASE/acme" root root 0755
  # بيانات العملاء: يكتبها ataasync، ويقرؤها nginx (www-data) وحده
  ensure_dir "$BASE/synced" ataasync www-data 0750
  ensure_dir "$BASE/synced/data" ataasync www-data 0755
  ensure_dir "$KEYS_DIR" ataasync www-data 0700
  ensure_dir "$STATE_DIR" ataasync www-data 0700
  # مقروء للجميع عمداً: لا سر فيه إلا المفتاح نفسه وصلاحياته 600. ووحدة النشر تعمل بالمجموعة www-data لا ataadash
  ensure_dir "$DEPLOY_DIR" root root 0755
}

trust_git_host() {
  local target=$GIT_HOST tmp line fp seen=""
  [ "$GIT_PORT" = 22 ] || target="[$GIT_HOST]:$GIT_PORT"
  if [ -s "$KNOWN_HOSTS" ] && ssh-keygen -F "$target" -f "$KNOWN_HOSTS" >/dev/null 2>&1; then info "Git server is already trusted: $target"; return 0; fi
  if [ "$DRY" = 1 ]; then info "would fetch the SSH host key of $target, compare it with ${FINGERPRINT:-the --git-host-fingerprint you must supply}, and write $KNOWN_HOSTS"; return 0; fi
  tmp=$(mktemp)
  while IFS= read -r line; do
    fp=$(ssh-keygen -lf - <<<"$line" | awk '{print $2}')
    seen+="$fp "
    if [ -n "$FINGERPRINT" ] && [ "$fp" = "$FINGERPRINT" ]; then printf '%s\n' "$line" >>"$tmp"; fi
  done < <(ssh-keyscan -T 15 -p "$GIT_PORT" "$GIT_HOST" 2>/dev/null | grep -v '^#')
  if [ ! -s "$tmp" ]; then
    rm -f "$tmp"
    [ -n "$seen" ] || die "cannot reach $target over SSH; check outbound access"
    die "the SSH host key of $target is not confirmed. It presented: ${seen}
Compare with the fingerprint your Git provider publishes, then add: --git-host-fingerprint SHA256:..."
  fi
  put "$tmp" "$KNOWN_HOSTS" root root 0644 || true
  rm -f "$tmp"
}

setup_repo() {
  step "Code repository"
  local tmp
  if [ "$GIT_SSH" = 1 ]; then
    trust_git_host
    if [ -e "$DEPLOY_KEY" ]; then info "deploy key exists: $DEPLOY_KEY"
    else
      run ssh-keygen -q -t ed25519 -N '' -C "ataa-dashboard-deploy@$DOMAIN" -f "$DEPLOY_KEY"
    fi
    run chown ataadash:ataadash "$DEPLOY_KEY"
    run chmod 0600 "$DEPLOY_KEY"
    GIT_SSH_COMMAND="ssh -F /dev/null -i $DEPLOY_KEY -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$KNOWN_HOSTS -o ConnectTimeout=20"
  else
    GIT_SSH_COMMAND=""
  fi

  if [ "$DRY" = 1 ]; then info "would write: $DEPLOY_CONF (branch and repository address)"
  else
    tmp=$(mktemp)
    {
      echo "# Written by deploy/install.sh; read by /usr/local/bin/ataa-dashboard-deploy"
      echo "ATAA_DEPLOY_BRANCH=$BRANCH"
      echo "ATAA_DEPLOY_REPO='$REPO_URL'"
      if [ "$GIT_SSH" = 1 ]; then
        echo "ATAA_DEPLOY_KEY=$DEPLOY_KEY"
        echo "ATAA_DEPLOY_KNOWN_HOSTS=$KNOWN_HOSTS"
      fi
    } >"$tmp"
    put "$tmp" "$DEPLOY_CONF" root root 0644 || true
    rm -f "$tmp"
  fi

  if [ "$DRY" = 1 ]; then
    info "would check read access to the repository, and stop with the public key if it is refused"
  elif ! (cd / && as_deploy git ls-remote --exit-code "$REPO_URL" "refs/heads/$BRANCH" >/dev/null); then
    if [ "$GIT_SSH" = 1 ]; then
      printf '\nThe repository refused access, or the branch "%s" does not exist.\nAdd this PUBLIC key to the repository as a read-only deploy key\n(GitHub: Settings > Deploy keys > Add deploy key, leave "Allow write access" off),\nthen run the same command again:\n\n' "$BRANCH"
      cat "$DEPLOY_KEY.pub"
      exit 3
    fi
    die "cannot read branch $BRANCH from the repository over https; a private repository needs an SSH address"
  fi

  if [ -d "$REPO/.git" ]; then info "checkout exists: $REPO"
  else
    run install -d -o ataadash -g ataadash -m 0755 "$REPO"
    if [ "$DRY" = 1 ]; then info "would clone branch $BRANCH into $REPO as ataadash"
    else (cd / && as_deploy git clone -q --branch "$BRANCH" "$REPO_URL" "$REPO"); fi
  fi
}

pick_source() {
  # الوحدات والقالب من نسخة المستودع المنشورة؛ وفي التشغيل التجريبي قبل الاستنساخ من جوار هذا الملف إن وُجدت
  local here
  here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
  if [ -f "$REPO/deploy/nginx.conf.template" ]; then SRC=$REPO/deploy
  elif [ "$DRY" = 1 ] && [ -f "$here/nginx.conf.template" ]; then SRC=$here
  elif [ "$DRY" = 1 ]; then SRC=""
  else die "$REPO/deploy/nginx.conf.template is missing; branch $BRANCH does not contain this package"; fi
}

first_deploy() {
  step "Deploy script and first deployment"
  pick_source
  if [ -z "$SRC" ]; then
    info "would install ataa-dashboard-deploy to /usr/local/bin and publish site/ to $BASE/public"
    return 0
  fi
  put "$SRC/ataa-dashboard-deploy" /usr/local/bin/ataa-dashboard-deploy root root 0755 || true
  put "$SRC/ataa-dashboard-deploy.service" "$UNITS/ataa-dashboard-deploy.service" root root 0644 || true
  run systemctl daemon-reload
  run systemctl start ataa-dashboard-deploy.service || die "the first deployment failed; see: journalctl -u ataa-dashboard-deploy -n 20"
  if [ "$DRY" = 0 ] && [ ! -s "$BASE/public/index.html" ]; then die "nothing was published; see: journalctl -u ataa-dashboard-deploy"; fi
  # قد يكون السحب جلب نسخة أحدث من السكربت نفسه
  put "$SRC/ataa-dashboard-deploy" /usr/local/bin/ataa-dashboard-deploy root root 0755 || true
}

unit_changed() { case "$1" in ataa-dashboard-app.service*) RESTART_APP=1 ;; esac; }

install_units() {
  step "systemd units"
  if [ -z "$SRC" ]; then info "would install the app, sync and deploy units, plus backup, health and alert units if the repository has them"; return 0; fi
  local u f d name optional=0
  # ataa-dashboard-refresh لا تُثبَّت: حلّت محلها ataa-dashboard-app وتستعمل المنفذ نفسه
  for u in ataa-dashboard-app.service ataa-dashboard-sync.service ataa-dashboard-sync.timer ataa-dashboard-deploy.service ataa-dashboard-deploy.timer; do
    [ -f "$SRC/$u" ] || die "missing in the repository: deploy/$u"
    if put "$SRC/$u" "$UNITS/$u" root root 0644; then unit_changed "$u"; fi
  done
  for f in "$SRC"/ataa-dashboard-backup*.{service,timer} "$SRC"/ataa-dashboard-health*.{service,timer} "$SRC"/ataa-dashboard-alert@.service; do
    [ -f "$f" ] || continue
    optional=1
    put "$f" "$UNITS/$(basename "$f")" root root 0644 || true
  done
  for d in "$SRC"/ataa-dashboard-*.service.d; do
    [ -d "$d" ] || continue
    name=$(basename "$d")
    ensure_dir "$UNITS/$name" root root 0755
    for f in "$d"/*.conf; do
      [ -f "$f" ] || continue
      if put "$f" "$UNITS/$name/$(basename "$f")" root root 0644; then unit_changed "$name"; fi
    done
  done
  [ "$optional" = 1 ] || warn "this version has no backup, health or alert units: there is NO automatic backup or alerting"
  run systemctl daemon-reload
}

app_env() { # متغيرات الخدمة كما في وحدتها وملف /etc/default، فلا تُكرَّر هنا
  {
    cat "$SRC/ataa-dashboard-app.service" "$SRC"/ataa-dashboard-app.service.d/*.conf 2>/dev/null | sed -n 's/^Environment=//p' | tr -d '"' | tr ' ' '\n'
    grep -E '^ATAA_[A-Z_]+=' "$DEFAULTS" 2>/dev/null
  } | grep . || true
}

as_sync() { # يشغّل أداة من tools/ بالمستخدم ataasync ومتغيرات الخدمة
  local envs=()
  mapfile -t envs < <(app_env)
  (cd / && runuser -u ataasync -- env "${envs[@]}" /usr/bin/python3 -I "$REPO/tools/$1" "${@:2}")
}

setup_encryption() {
  step "Encryption of client keys"
  local tmp key
  if [ -z "$SRC" ]; then info "would create the master key and point the services at it, if the repository has tools/keystore.py"; return 0; fi
  if [ ! -f "$SRC/../tools/keystore.py" ] || ! grep -q "^EnvironmentFile=-\?$DEFAULTS\$" "$SRC/ataa-dashboard-app.service"; then
    warn "this version cannot encrypt client keys: they would be stored as plain text (mode 600)"
    return 0
  fi
  ensure_dir "$MASTER_DIR" ataasync ataasync 0700
  # الوحدات كلها تقرأ هذا الملف؛ فيه مسار المفتاح لا المفتاح نفسه
  if [ -e "$DEFAULTS" ] && grep -q '^ATAA_MASTER_KEY_FILE=' "$DEFAULTS"; then info "already configured: $DEFAULTS"
  elif [ "$DRY" = 1 ]; then info "would add ATAA_MASTER_KEY_FILE=$MASTER_DIR/master.key to $DEFAULTS"
  else
    tmp=$(mktemp)
    if [ -e "$DEFAULTS" ]; then cat "$DEFAULTS" >"$tmp"; fi
    echo "ATAA_MASTER_KEY_FILE=$MASTER_DIR/master.key" >>"$tmp"
    put "$tmp" "$DEFAULTS" root root 0644 || true
    rm -f "$tmp"
    RESTART_APP=1
  fi
  if [ "$DRY" = 1 ]; then info "would run as ataasync, if there is no master key yet: tools/keystore.py generate"; return 0; fi
  key=$(sed -n 's/^ATAA_MASTER_KEY_FILE=//p' "$DEFAULTS" | tail -n 1)
  if [ -s "$key" ]; then info "master key exists: $key"
  elif grep -lsq '^ATAA-ENC' "$KEYS_DIR"/*.env; then
    die "$KEYS_DIR has encrypted client keys but the master key $key is missing; restore it from your copy (a new key cannot open them)"
  else as_sync keystore.py generate | sed 's/^/   /'; fi
  as_sync keystore.py check 2>&1 | sed 's/^/   /' || warn "tools/keystore.py check reported a problem; see deploy/MIGRATION.md, encryption"
}

create_admin() {
  step "Administrator account"
  if [ "$(id -u)" = 0 ] && [ -e "$STATE_DIR/admin.json" ]; then info "the administrator account already exists; its email and password are unchanged"; return 0; fi
  if [ "$DRY" = 1 ]; then
    info "would run as ataasync: tools/app.py init-admin --email $ADMIN_EMAIL"
    info "the temporary password is written to $STATE_DIR/admin-initial-password and never printed"
    return 0
  fi
  as_sync app.py init-admin --email "$ADMIN_EMAIL" | sed 's/^/   /'
}

start_services() {
  step "Services"
  local t
  run systemctl enable ataa-dashboard-app.service
  if [ "$RESTART_APP" = 1 ]; then run systemctl restart ataa-dashboard-app.service
  else run systemctl start ataa-dashboard-app.service; fi
  if [ -z "$SRC" ]; then info "would take a first backup if the repository has the backup unit, and enable every ataa-dashboard timer"; return 0; fi
  # نسخة أولى قبل تشغيل فحص السلامة، وإلا نبّه الفحص الأول إلى غياب النسخة
  if [ -f "$SRC/ataa-dashboard-backup.service" ] && ! compgen -G "/var/lib/ataa-dashboard-backups/*.tar.gz" >/dev/null; then
    run systemctl start ataa-dashboard-backup.service || warn "the first backup failed; see: journalctl -u ataa-dashboard-backup"
  fi
  for t in "$SRC"/ataa-dashboard-*.timer; do run systemctl enable --now "$(basename "$t")"; done
}

render() { # all | http
  local ipv6='s/x/x/' part='p'
  [ -e /proc/net/if_inet6 ] || ipv6='/listen \[::\]/d'
  [ "$1" = all ] || part='/^# BEGIN HTTP/,/^# END HTTP/p'
  sed -n "$part" "$SRC/nginx.conf.template" | sed -e "$ipv6" -e "s|@DOMAIN@|$DOMAIN|g" -e "s|@TLS_CERT@|$TLS_CERT|g" -e "s|@TLS_KEY@|$TLS_KEY|g"
}

activate_site() { # all | http
  if [ "$DRY" = 1 ]; then
    info "would write $SITE_AVAILABLE ($1 part of nginx.conf.template), link it in sites-enabled, run nginx -t, and reload nginx"
    return 0
  fi
  local tmp old="" linked=0
  tmp=$(mktemp)
  render "$1" >"$tmp"
  [ -L "$SITE_ENABLED" ] && linked=1
  if [ "$linked" = 1 ] && cmp -s "$tmp" "$SITE_AVAILABLE"; then
    info "unchanged: $SITE_AVAILABLE"
    rm -f "$tmp"
    return 0
  fi
  if [ -e "$SITE_AVAILABLE" ]; then old=$SITE_AVAILABLE.bak-$(date +%Y%m%d%H%M%S); cp -p "$SITE_AVAILABLE" "$old"; fi
  put "$tmp" "$SITE_AVAILABLE" root root 0644 || true
  rm -f "$tmp"
  ln -sfn "$SITE_AVAILABLE" "$SITE_ENABLED"
  if ! nginx -t; then
    # نعيد ما كان، فلا يتأثر أي موقع آخر على الخادم
    if [ -n "$old" ]; then mv "$old" "$SITE_AVAILABLE"; else rm -f "$SITE_AVAILABLE"; fi
    [ "$linked" = 1 ] || rm -f "$SITE_ENABLED"
    die "nginx rejected the new site; it was removed and the running nginx was not touched"
  fi
  systemctl enable -q nginx
  systemctl reload-or-restart nginx
  info "nginx reloaded"
}

setup_web() {
  step "nginx and HTTPS"
  if [ "$TLS" = certbot ]; then
    if [ "$(id -u)" = 0 ] && [ -s "$TLS_CERT" ]; then info "certificate exists: $TLS_CERT "
    else
      activate_site http
      run certbot certonly --non-interactive --agree-tos --no-eff-email --email "$CERTBOT_EMAIL" \
        --webroot --webroot-path "$BASE/acme" --domain "$DOMAIN" --cert-name "$DOMAIN" --deploy-hook "systemctl reload nginx"
    fi
    # التجديد التلقائي: مؤقّت حزمة certbot، أو مؤقّت نسخة snap إن كانت هي المثبتة
    if systemctl is-active -q certbot.timer 2>/dev/null || systemctl is-active -q snap.certbot.renew.timer 2>/dev/null; then info "automatic certificate renewal is active"
    elif [ "$DRY" = 1 ] || systemctl cat certbot.timer >/dev/null 2>&1; then run systemctl enable --now certbot.timer
    else warn "no certbot renewal timer found: the certificate will expire after 90 days"; fi
  fi
  activate_site all
}

expect() { # الوصف، الرمز المتوقع، ثم وسائط curl
  local what=$1 want=$2 got=000 i
  shift 2
  for i in 1 2 3 4 5 6 7 8 9 10; do
    got=$(curl -s -o /dev/null -m 10 -w '%{http_code}' "$@" || true)
    [ "$got" = "$want" ] && break
    [ "$i" = 10 ] || sleep 1
  done
  if [ "$got" = "$want" ]; then info "ok   $what ($got)"; elif [ "$got" = 000 ]; then warn "$what: no answer, or this server does not trust the certificate"
  else warn "$what: expected $want, got $got"; fi
}

verify() {
  step "Checks"
  if [ "$DRY" = 1 ]; then info "would check the app, HTTPS, the redirect, and that /_data/ is closed"; return 0; fi
  local to=(--resolve "$DOMAIN:443:127.0.0.1" --resolve "$DOMAIN:80:127.0.0.1")
  expect "app answers on 127.0.0.1:$APP_PORT" 200 "http://127.0.0.1:$APP_PORT/admin"
  expect "admin page over HTTPS" 200 "${to[@]}" "https://$DOMAIN/admin"
  expect "design files over HTTPS" 200 "${to[@]}" "https://$DOMAIN/ds/tts.dashboard.css"
  expect "client data path is closed" 404 "${to[@]}" "https://$DOMAIN/_data/tenants.json"
  expect "HTTP redirects to HTTPS" 301 "${to[@]}" "http://$DOMAIN/admin"
}

[ "$DRY" = 0 ] || echo "DRY RUN: nothing will be changed."
preflight
install_packages
create_layout
setup_repo
first_deploy
install_units
setup_encryption
create_admin
start_services
setup_web
verify

step "Done"
if [ "$DRY" = 1 ]; then
  info "dry run finished: $BLOCKERS blocker(s), $WARNINGS warning(s); nothing was changed"
  exit 0
fi
info "$WARNINGS warning(s)"
info "administrator page: https://$DOMAIN/admin"
if [ -e "$STATE_DIR/admin-initial-password" ]; then
  info "temporary password: read it once with: sudo cat $STATE_DIR/admin-initial-password"
  info "the file is deleted when the administrator changes the password"
fi
info "next: the acceptance checklist in deploy/MIGRATION.md"
