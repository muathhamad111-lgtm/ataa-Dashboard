#!/usr/bin/env python3
"""مخزن مفاتيح العملاء: يشفّر ملفات ATAA_KEYS_DIR/<العميل>.env ويفك تشفيرها في الذاكرة فقط.

التشفير AES-256-GCM من حزمة cryptography (على أوبنتو: python3-cryptography)، ومعرّف العميل جزء من التحقق،
فلا يُقبل ملف عميل مكان ملف عميل آخر. المفتاح الرئيسي في الملف الذي يحدده ATAA_MASTER_KEY_FILE،
ومكانه خارج مجلد المفاتيح ومجلد الحالة.

- المتغير غير محدد: يبقى السلوك القديم (ملفات نصية) مع تحذير واحد في السجل.
- المتغير محدد والمفتاح مفقود أو خاطئ: تتوقف العملية برسالة واضحة، ولا يُكتب نص صريح أبداً.
- الملفات النصية القديمة تبقى مقروءة حتى تُرحَّل بالأمر migrate.

الاستخدام، مع ATAA_KEYS_DIR وATAA_STATE وATAA_MASTER_KEY_FILE. generate وmigrate وrotate بصلاحية root، فتُبقي
مالك كل ملف كما هو (والمفتاح الجديد لمالك مجلده)، وcheck بالمستخدم ataasync ليتحقق مما تراه الخدمة نفسها:
    python3 -I tools/keystore.py generate   # ينشئ المفتاح الرئيسي بالصلاحيات 600، ولا يستبدل مفتاحاً موجوداً
    python3 -I tools/keystore.py migrate    # يشفّر الملفات النصية في مكانها، وتكراره آمن
    python3 -I tools/keystore.py check      # يتحقق من فك كل الملفات دون عرض محتواها (0 = سليم ومشفّر كله)
    python3 -I tools/keystore.py rotate     # يبدّل المفتاح الرئيسي ويعيد تشفير الملفات، ويُكمل تبديلاً انقطع

صيغة الملف المشفّر سطر واحد: ATAA-ENC-1 <بصمة المفتاح> <base64(nonce + النص المشفّر)>
صيغة ملف المفتاح الرئيسي: 64 خانة hex في سطر. أثناء التبديل فقط يحمل سطرين: الجديد ثم القديم.
"""
import base64
import contextlib
import fcntl
import hashlib
import os
import re
import secrets
import stat
import sys
from pathlib import Path

ENV_VAR = "ATAA_MASTER_KEY_FILE"
MAGIC = b"ATAA-ENC-1"
FAMILY = b"ATAA-ENC"  # كل ما يبدأ بها يُعامل ملفاً مشفّراً، ولو كانت صيغته غير معروفة
NONCE = 12
CID = re.compile(r"[a-z0-9_-]{1,40}")
PLAIN_LINE = re.compile(rb"^\s*[A-Z][A-Z0-9_]*\s*=", re.M)
SECRET_LINE = re.compile(rb"ATAA_API_(?:KEY|SECRET)\s*=")


class KeystoreError(Exception):
    """رسالتها تصلح للسجل: فيها المسار أو معرّف العميل، ولا تحمل أي مفتاح."""


# ---------- master key ----------
def key_file():
    """مسار المفتاح الرئيسي، أو None إن لم يُحدَّد المتغير (التشفير غير مفعّل)."""
    v = os.environ.get(ENV_VAR, "").strip()
    return Path(v) if v else None


def _check_place(p):
    if not p.is_absolute():
        raise KeystoreError(f"{ENV_VAR} must be an absolute path: {p}")
    real = p.resolve()
    for var, default in (("ATAA_KEYS_DIR", "/etc/ataa-dashboard"), ("ATAA_STATE", "/var/lib/ataa-dashboard")):
        d = Path(os.environ.get(var) or default).resolve()
        if d in real.parents:
            raise KeystoreError(f"master key {p} must live outside {var} ({d})")


def _load_keys():
    """المفاتيح المقبولة، وأولها هو الفعّال. تُقرأ من الملف في كل عملية فلا يحتاج التبديل إعادة تشغيل."""
    p = key_file()
    if p is None:
        raise KeystoreError(f"{ENV_VAR} is not set, so encrypted client keys cannot be used")
    _check_place(p)
    try:
        with open(p, "rb") as f:
            mode = os.fstat(f.fileno()).st_mode
            raw = f.read(4096)
    except OSError as e:
        raise KeystoreError(f"cannot read master key {p}: {e.strerror}") from None
    if not stat.S_ISREG(mode) or mode & 0o027:
        raise KeystoreError(f"master key {p} must be a regular file with mode 600 (now {stat.S_IMODE(mode):o})")
    keys = []
    for line in raw.split():
        if not re.fullmatch(rb"[0-9a-f]{64}", line):
            raise KeystoreError(f"master key {p} is not valid: expected 64 hex characters")
        keys.append(bytes.fromhex(line.decode()))
    if not keys:
        raise KeystoreError(f"master key {p} is empty")
    return keys


def _kid(key):
    """بصمة قصيرة تميّز «مفتاح رئيسي آخر» من «ملف معدَّل». لا تكشف المفتاح (256 بتاً عشوائية)."""
    return hashlib.sha256(b"ataa-keystore key id\0" + key).hexdigest()[:16].encode()


def _aead(key):
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        raise KeystoreError("the Python package 'cryptography' is missing (apt install python3-cryptography)") from None
    return AESGCM(key)


# ---------- encrypt / decrypt ----------
def is_encrypted(raw):
    return raw.lstrip().startswith(FAMILY)


def _aad(kid, cid):
    return b"\0".join((MAGIC, kid, cid.encode()))


def _check_cid(cid):
    if not CID.fullmatch(cid or ""):
        raise KeystoreError(f"invalid client id: {cid!r}")


def encrypt(cid, plain, key):
    _check_cid(cid)
    kid, nonce = _kid(key), secrets.token_bytes(NONCE)
    blob = nonce + _aead(key).encrypt(nonce, plain, _aad(kid, cid))
    return b" ".join((MAGIC, kid, base64.b64encode(blob))) + b"\n"


def decrypt(cid, raw, keys):
    _check_cid(cid)
    parts = raw.split()
    try:
        magic, kid, b = parts
        blob = base64.b64decode(b, validate=True)
        if magic != MAGIC or len(blob) < NONCE + 16 or base64.b64encode(blob) != b:
            raise ValueError
    except ValueError:
        raise KeystoreError(f"client '{cid}': the encrypted key file is damaged or has an unknown format") from None
    key = next((k for k in keys if _kid(k) == kid), None)
    if key is None:
        raise KeystoreError(f"client '{cid}': the key file was encrypted with a different master key (wrong {ENV_VAR}?)")
    aead = _aead(key)
    from cryptography.exceptions import InvalidTag
    try:
        return aead.decrypt(blob[:NONCE], blob[NONCE:], _aad(kid, cid))
    except InvalidTag:
        raise KeystoreError(f"client '{cid}': the key file was modified, or it belongs to another client") from None


def parse(cid, raw):
    """أسطر KEY=VALUE إلى قاموس. ملف غير فارغ بلا أي سطر من هذا النوع خطأ وليس ملفاً فارغاً."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise KeystoreError(f"client '{cid}': the key file is not valid text") from None
    if raw.strip() and not PLAIN_LINE.search(raw):
        raise KeystoreError(f"client '{cid}': the key file has an unknown format")
    env = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


# ---------- files ----------
@contextlib.contextmanager
def _locked(folder, how):
    """قفل على المجلد نفسه (لا يحتاج صلاحية كتابة)، فلا تتداخل الكتابة أو القراءة مع الترحيل والتبديل."""
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, how)
        yield
    finally:
        os.close(fd)


def _fsync_dir(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _replace(p, data, like=None):
    """يكتب بجانب الملف ثم يستبدله دفعة واحدة. like: صلاحيات ومالك الملف السابق (os.stat_result)."""
    tmp = p.with_name(f".{p.name}.tmp")
    with contextlib.suppress(FileNotFoundError):
        tmp.unlink()
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            if like is not None:
                me = os.fstat(f.fileno())
                if (me.st_uid, me.st_gid) != (like.st_uid, like.st_gid):
                    os.fchown(f.fileno(), like.st_uid, like.st_gid)
                os.fchmod(f.fileno(), stat.S_IMODE(like.st_mode))
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise
    _fsync_dir(p.parent)


def client_files(folder):
    return {p.stem: p for p in sorted(Path(folder).glob("*.env")) if CID.fullmatch(p.stem)}


def _encrypted_kids(folder):
    kids = set()
    for p in client_files(folder).values():
        with contextlib.suppress(OSError):
            raw = p.read_bytes()
            if is_encrypted(raw):
                kids.add((raw.split() + [b"", b""])[1])
    return kids


def read(path, cid):
    """متغيرات ملف العميل كقاموس، مشفّراً كان أو نصياً قديماً. يفك التشفير في الذاكرة فقط."""
    path = Path(path)
    raw = path.read_bytes()
    if is_encrypted(raw):
        with _locked(path.parent, fcntl.LOCK_SH):
            raw = path.read_bytes()  # مرة أخرى تحت القفل: قد يكون التبديل جارياً عند القراءة الأولى
            if is_encrypted(raw):
                raw = decrypt(cid, raw, _load_keys())
    return parse(cid, raw)


def write(folder, cid, text):
    """يحفظ ملف العميل مشفّراً، أو نصياً بالصلاحيات 600 إن لم يُفعَّل التشفير على هذا الخادم."""
    _check_cid(cid)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    data = text.encode("utf-8")
    with _locked(folder, fcntl.LOCK_EX):
        kids = _encrypted_kids(folder)
        if key_file() is None:
            if kids:  # الخادم مشفَّر من قبل، فغياب المتغير خطأ في الإعداد وليس خادماً قديماً
                raise KeystoreError(f"{ENV_VAR} is not set but {folder} has encrypted files; refusing to write plaintext")
        else:
            keys = _load_keys()
            if kids and not kids & {_kid(k) for k in keys}:
                raise KeystoreError(f"the master key does not match any encrypted file in {folder}; refusing to write (wrong {ENV_VAR}?)")
            data = encrypt(cid, data, keys[0])
        _replace(folder / f"{cid}.env", data)


def remove(folder, cid):
    """يحذف ملف العميل تحت القفل، فلا يعيده تبديل أو ترحيل جارٍ في اللحظة نفسها."""
    _check_cid(cid)
    p = Path(folder) / f"{cid}.env"
    if p.exists():
        with _locked(folder, fcntl.LOCK_EX):
            with contextlib.suppress(FileNotFoundError):
                p.unlink()


def _survey(folder, keys):
    """(نصية، مشفّرة، أخطاء): يفك كل ملف مشفّر للتحقق. النصية والمشفّرة: معرّف ← النص الصريح."""
    plain, enc, bad = {}, {}, []
    for cid, p in client_files(folder).items():
        try:
            if p.is_symlink() or not p.is_file():
                raise KeystoreError(f"client '{cid}': {p} is not a regular file")
            raw = p.read_bytes()
            if is_encrypted(raw):
                enc[cid] = decrypt(cid, raw, keys)
            else:
                parse(cid, raw)
                plain[cid] = raw
        except OSError as e:
            bad.append(f"client '{cid}': cannot read {p}: {e.strerror}")
        except KeystoreError as e:
            bad.append(str(e))
    return plain, enc, bad


def _leftovers(folder):
    """ملفات أخرى في المجلد ما زالت تحمل مفاتيح نصية، كنسخ يدوية (.bak) أو ملفات مؤقتة لكتابة انقطعت."""
    out = []
    known = set(client_files(folder).values())
    for p in sorted(Path(folder).rglob("*")):
        if p in known or p.is_symlink() or not p.is_file():
            continue
        try:
            if SECRET_LINE.search(p.read_bytes()):
                out.append(p)
        except OSError:
            out.append(p)
    return out


_reported = False


def report(folder, log):
    """سطر واحد في السجل عند بدء الخدمة: حالة التشفير. لا يوقف الخدمة، فالتقارير المحفوظة لا تحتاج المفاتيح."""
    global _reported
    if _reported:
        return
    _reported = True
    if key_file() is None:
        log(f"WARNING: {ENV_VAR} is not set: client API keys are stored in plaintext in {folder}")
        return
    try:
        keys = _load_keys()
        _aead(keys[0])
        plain, enc, bad = _survey(folder, keys)
    except (KeystoreError, OSError) as e:
        log(f"ERROR: client keys are locked, sync and linking will fail: {e}")
        return
    for b in bad:
        log("ERROR:", b)
    if plain:
        log(f"WARNING: {len(plain)} client key file(s) still in plaintext; run: keystore.py migrate")
    log(f"client keys: {len(enc)} encrypted, {len(plain)} plaintext, {len(bad)} unreadable")


# ---------- commands ----------
def cmd_generate(folder):
    p = key_file()
    if p is None:
        raise KeystoreError(f"set {ENV_VAR} to the path of the new master key file")
    _check_place(p)
    try:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        raise KeystoreError(f"{p} already exists; not overwritten (use rotate to change the key)") from None
    except OSError as e:
        raise KeystoreError(f"cannot create {p}: {e.strerror}") from None
    try:
        with os.fdopen(fd, "w") as f:
            os.fchmod(f.fileno(), 0o600)
            if os.geteuid() == 0:  # الخدمة تعمل بمستخدم آخر، والمجلد مملوك له
                d = p.parent.stat()
                os.fchown(f.fileno(), d.st_uid, d.st_gid)
            f.write(secrets.token_hex(32) + "\n")
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        p.unlink()
        raise
    _fsync_dir(p.parent)
    print(f"master key created: {p} (mode 600, uid {p.stat().st_uid}). Keep a copy off this server, apart from the backups of {folder}.")
    return 0


def _abort_if(bad):
    if bad:
        raise KeystoreError("nothing was changed:\n  " + "\n  ".join(bad))


def _check_owner(paths):
    """قبل أي تغيير: هل نستطيع إعادة كل ملف إلى مالكه ومجموعته بعد استبداله؟"""
    if os.geteuid() == 0:
        return
    groups = {os.getegid(), *os.getgroups()}
    for p in paths:
        s = p.stat()
        if s.st_uid != os.geteuid() or s.st_gid not in groups:
            raise KeystoreError(f"nothing was changed: cannot keep the owner of {p} as this user; run the command as root (sudo)")


def _encrypt_all(folder, items, key):
    for cid, plain in items.items():
        p = client_files(folder)[cid]
        data = encrypt(cid, plain, key)
        if decrypt(cid, data, [key]) != plain:  # قبل استبدال النسخة الوحيدة
            raise KeystoreError(f"client '{cid}': verification failed, file left as it was")
        _replace(p, data, like=p.stat())


def cmd_migrate(folder):
    with _locked(folder, fcntl.LOCK_EX):
        keys = _load_keys()
        plain, enc, bad = _survey(folder, keys)
        _abort_if(bad)
        _check_owner(client_files(folder)[c] for c in plain)
        _encrypt_all(folder, plain, keys[0])
        for cid in client_files(folder):  # بقايا كتابة نصية انقطعت قبل التشفير؛ الأصل موجود ومشفّر
            with contextlib.suppress(FileNotFoundError):
                (Path(folder) / f".{cid}.env.tmp").unlink()
    print(f"encrypted now: {len(plain)}; already encrypted: {len(enc)}")
    return _warn_leftovers(folder)


def _warn_leftovers(folder):
    rest = _leftovers(folder)
    for p in rest:
        print(f"WARNING: {p} is not a client key file but may hold plaintext keys; review it and delete it", file=sys.stderr)
    return 1 if rest else 0


def cmd_check(folder):
    with _locked(folder, fcntl.LOCK_SH):
        keys = _load_keys()
        _aead(keys[0])
        plain, enc, bad = _survey(folder, keys)
    for b in bad:
        print("ERROR:", b, file=sys.stderr)
    for cid in plain:
        print(f"WARNING: client '{cid}' is still in plaintext", file=sys.stderr)
    if len(keys) > 1:
        print("WARNING: a master key rotation was interrupted; run rotate again to finish it", file=sys.stderr)
    print(f"encrypted: {len(enc)}; plaintext: {len(plain)}; unreadable: {len(bad)}")
    return 1 if _warn_leftovers(folder) or bad or plain or len(keys) > 1 else 0


def cmd_rotate(folder):
    """الجديد والقديم معاً في ملف المفتاح ← إعادة تشفير الملفات ← الجديد وحده. كل خطوة ذرّية، فالانقطاع لا يُضيع ملفاً."""
    with _locked(folder, fcntl.LOCK_EX):
        keys = _load_keys()
        p = key_file().resolve()
        plain, enc, bad = _survey(folder, keys)
        _abort_if(bad)
        _check_owner([p, *client_files(folder).values()])
        like = p.stat()
        resumed = len(keys) > 1
        try:
            if not resumed:
                keys = [secrets.token_bytes(32)] + keys
                _replace(p, b"".join(k.hex().encode() + b"\n" for k in keys), like=like)
            _encrypt_all(folder, {**plain, **enc}, keys[0])
            _replace(p, keys[0].hex().encode() + b"\n", like=like)
        except OSError as e:
            raise KeystoreError(f"rotation stopped: {e.strerror} ({e.filename or p}). No client key is lost; fix it and run rotate again") from None
    print(f"master key {'rotation finished' if resumed else 'rotated'}: {p}; files re-encrypted: {len(plain) + len(enc)}. "
          "Copy the new key off this server. Older backups still need the old key.")
    return _warn_leftovers(folder)


COMMANDS = {"generate": cmd_generate, "migrate": cmd_migrate, "check": cmd_check, "rotate": cmd_rotate}


def main(argv):
    if len(argv) != 1 or argv[0] not in COMMANDS:
        print("usage: keystore.py " + "|".join(COMMANDS), file=sys.stderr)
        return 2
    folder = Path(os.environ.get("ATAA_KEYS_DIR") or "/etc/ataa-dashboard")
    try:
        return COMMANDS[argv[0]](folder)
    except KeystoreError as e:
        print(f"ERROR: {e}", file=sys.stderr)
    except OSError as e:
        print(f"ERROR: {e.strerror}: {e.filename or folder}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
