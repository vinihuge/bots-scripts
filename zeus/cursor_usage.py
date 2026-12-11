"""Read-only Cursor meter; a local restricted session store precedes Chrome.

Never include secret material, response JSON or exception text in diagnostics.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import math
import os
import shlex
import sqlite3
import stat
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

URL = "https://cursor.com/api/usage-summary"
DASHBOARD_URL = "https://api2.cursor.sh/aiserver.v1.DashboardService/"
METER_NAMES = ("Cursor Models", "Other Models", "Grok Bot")
PROFILES = (("Profile 2", "Vinícius"), ("Profile 3", "Support"), ("Profile 4", "Cinara"))
COOKIE = "WorkosCursorSessionToken"
CHROME = Path.home() / "Library/Application Support/Google/Chrome"
STORE = Path.home() / ".hermes/profiles/zeus/secrets/cursor-sessions.json"
MAX_AGE_SECONDS = 30 * 86400


class CursorUnavailable(Exception):
    """A fixed, non-sensitive reason suitable for a report."""


def _fail(reason: str):
    raise CursorUnavailable(reason)


def _valid_token(token: str) -> bool:
    return bool(token) and len(token) <= 8192 and all(33 <= ord(c) <= 126 and c not in ';,\\' for c in token)


def parse_curl(command: str) -> str:
    """Extract one session token from a copied GET; never execute the command."""
    try:
        args = shlex.split(command)
        if not args or args[0] != "curl":
            raise ValueError()
        urls, cookies, methods = [], [], []
        i = 1
        while i < len(args):
            arg = args[i]
            if arg in ("-H", "--header", "-b", "--cookie", "-X", "--request", "--url"):
                i += 1
                if i >= len(args):
                    raise ValueError()
                value = args[i]
                if arg in ("-H", "--header"):
                    name, sep, header = value.partition(":")
                    if sep and name.strip().lower() == "cookie":
                        cookies.append(header.strip())
                elif arg in ("-b", "--cookie"):
                    cookies.append(value)
                elif arg in ("-X", "--request"):
                    methods.append(value)
                else:
                    urls.append(value)
            elif arg in ("--compressed", "--location", "-L", "--silent", "-s"):
                pass
            elif arg.startswith("-"):
                raise ValueError()
            else:
                urls.append(arg)
            i += 1
        if urls != [URL] or any(m != "GET" for m in methods) or len(cookies) != 1:
            raise ValueError()
        pairs = [p.strip().partition("=") for p in cookies[0].split(";")]
        matches = [v for k, sep, v in pairs if k == COOKIE and sep]
        if len(matches) != 1 or not _valid_token(matches[0]):
            raise ValueError()
        return matches[0]
    except Exception:
        _fail("cURL Cursor inválido (GET/host/cookie)")


def _secure_store(path: Path) -> bool:
    """False means absent only; insecure existing state is never a fallback."""
    try:
        directory = path.parent.lstat()
        if not stat.S_ISDIR(directory.st_mode) or stat.S_IMODE(directory.st_mode) != 0o700 or directory.st_uid != os.getuid():
            _fail("permissões do diretório Cursor inválidas")
    except FileNotFoundError:
        if path.is_symlink():
            _fail("arquivo Cursor inseguro")
        return False
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.getuid():
        _fail("permissões do arquivo Cursor inválidas")
    return True


def _load_store(path: Path) -> dict:
    if not _secure_store(path):
        return {}
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "r", encoding="utf-8") as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.getuid():
                _fail("permissões do arquivo Cursor inválidas")
            data = json.load(file)
        if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("profiles"), dict):
            raise ValueError()
        return data["profiles"]
    except Exception:
        _fail("arquivo de sessões Cursor inválido")


def stored_cookie(profile: str, expected_name: str, path: Path = STORE) -> str | None:
    if (profile, expected_name) not in PROFILES:
        _fail("perfil Chrome desconhecido")
    entry = _load_store(path).get(profile)
    if entry is None:
        return None
    try:
        if not isinstance(entry, dict) or entry.get("label") != expected_name or not _valid_token(entry["cookie"]):
            raise ValueError()
        captured = datetime.fromisoformat(entry["captured_at"].replace("Z", "+00:00"))
        age = (datetime.now(timezone.utc) - captured).total_seconds()
        if captured.tzinfo is None or age < -300 or age > MAX_AGE_SECONDS:
            _fail("sessão Cursor armazenada expirada; recapture")
        return entry["cookie"]
    except CursorUnavailable:
        raise
    except Exception:
        _fail("sessão Cursor armazenada inválida")


def import_from_clipboard(profile: str, *, path: Path = STORE) -> None:
    labels = dict(PROFILES)
    if profile not in labels:
        _fail("perfil Chrome desconhecido")
    try:
        result = subprocess.run(["/usr/bin/pbpaste"], capture_output=True, timeout=5, check=True)
        token = parse_curl(result.stdout.decode("utf-8"))
        directory = path.parent
        if directory.exists() or directory.is_symlink():
            if not directory.is_dir() or directory.is_symlink():
                _fail("permissões do diretório Cursor inválidas")
        else:
            directory.mkdir(mode=0o700)
        profiles = _load_store(path)
        if any(name != profile and isinstance(entry, dict) and entry.get("cookie") == token
               for name, entry in profiles.items()):
            _fail("sessão Cursor duplicada entre perfis")
        profiles[profile] = {"label": labels[profile], "cookie": token,
                             "captured_at": datetime.now(timezone.utc).isoformat()}
        payload = json.dumps({"version": 1, "profiles": profiles}).encode()
        tmp = directory / (".cursor-sessions-" + os.urandom(12).hex())
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as file:
                file.write(payload)
                file.flush()
                os.fsync(file.fileno())
            os.replace(tmp, path)
            dirfd = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(dirfd)
            finally:
                os.close(dirfd)
        finally:
            tmp.unlink(missing_ok=True)
    except CursorUnavailable:
        raise
    except Exception:
        _fail("importação Cursor indisponível")


def resolve_cookie(profile: str, expected_name: str, *, path: Path = STORE,
                   chrome_root: Path = CHROME, secret: bytes | None = None) -> str:
    token = stored_cookie(profile, expected_name, path)
    if token is not None:
        return token
    return _cookie(profile, secret if secret is not None else chrome_secret(), chrome_root)


def chrome_secret() -> bytes:
    try:
        proc = subprocess.run(
            ["/usr/bin/security", "find-generic-password", "-s", "Chrome Safe Storage", "-a", "Chrome", "-w"],
            capture_output=True, timeout=10, check=False,
        )
        if proc.returncode or not proc.stdout:
            _fail("Chrome Safe Storage indisponível no Keychain (acesso pode exigir aprovação)")
        return proc.stdout.rstrip(b"\r\n")
    except CursorUnavailable:
        raise
    except Exception:
        _fail("Chrome Safe Storage indisponível no Keychain")


def _aes_cbc(data: bytes, key: bytes, operation: int) -> bytes:
    """macOS CommonCrypto AES-CBC with PKCS7; no Python wheel dependency."""
    library = ctypes.CDLL('/usr/lib/system/libcommonCrypto.dylib')
    func = library.CCCrypt
    func.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_uint,
                     ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
                     ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
                     ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    func.restype = ctypes.c_int
    output = ctypes.create_string_buffer(len(data) + 16)
    written = ctypes.c_size_t()
    status = func(operation, 0, 1, key, len(key), b' ' * 16,
                  data, len(data), output, len(output), ctypes.byref(written))
    if status:
        _fail('sessão Cursor não descriptografável')
    return output.raw[:written.value]


def _cookie(profile: str, secret: bytes, chrome_root: Path = CHROME) -> str:
    db = chrome_root / profile / "Cookies"
    if not db.is_file():
        _fail("Cookies do Chrome indisponível")
    try:
        # SQLite's read-only URI reads the live WAL without modifying or copying the DB.
        con = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=2)
        try:
            version_row = con.execute("SELECT value FROM meta WHERE key='version'").fetchone()
            version = int(version_row[0]) if version_row else 0
            rows = con.execute(
                "SELECT host_key, encrypted_value, expires_utc FROM cookies "
                "WHERE host_key IN ('cursor.com', '.cursor.com') AND name=? AND path='/' "
                "ORDER BY last_access_utc DESC", (COOKIE,),
            ).fetchall()
        finally:
            con.close()
    except Exception:
        _fail("Cookies do Chrome não legível")
    if not rows:
        _fail("sessão Cursor ausente no Chrome")
    try:
        key = hashlib.pbkdf2_hmac("sha1", secret, b"saltysalt", 1003, dklen=16)
        for host, encrypted, expiry in rows:
            if expiry and (expiry - 11644473600000000) / 1_000_000 <= datetime.now(timezone.utc).timestamp():
                continue
            if not encrypted.startswith(b"v10") or (len(encrypted) - 3) % 16:
                continue
            value = _aes_cbc(encrypted[3:], key, 1)
            if version >= 24:
                digest = hashlib.sha256(host.encode()).digest()
                if not value.startswith(digest):
                    continue
                value = value[len(digest):]
            token = value.decode("utf-8")
            if token and not any(c in token for c in "\r\n;\x00"):
                return token
    except Exception:
        _fail("sessão Cursor não descriptografável")
    _fail("sessão Cursor expirada ou não descriptografável")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def get_summary(cookie: str) -> dict:
    # No proxy or redirect may receive the cookie. Only this hard-coded GET.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    req = urllib.request.Request(URL, method="GET", headers={
        "Cookie": f"{COOKIE}={cookie}", "Accept": "application/json",
    })
    try:
        with opener.open(req, timeout=15) as resp:
            if resp.status != 200:
                _fail("usage-summary não respondeu 200")
            if int(resp.headers.get("Content-Length", "0")) > 1_000_000:
                _fail("resposta Cursor grande demais")
            return json.loads(resp.read(1_000_001))
    except CursorUnavailable:
        raise
    except urllib.error.HTTPError as exc:
        _fail("sessão Cursor recusada" if exc.code in (401, 403) else "usage-summary indisponível")
    except Exception:
        _fail("usage-summary indisponível")


def _bearer_from_cookie(cookie: str) -> str:
    """WorkOS cookie is URL-encoded user-id::JWT; the RPC expects only JWT."""
    from urllib.parse import unquote
    import re
    value = unquote(cookie)
    parts = value.split("::")
    jwt = parts[1] if len(parts) == 2 else ""
    if len(parts) != 2 or not parts[0] or len(jwt.split(".")) != 3 or not all(jwt.split(".")) or not re.fullmatch(r"[A-Za-z0-9_.-]+", jwt):
        _fail("sessão Cursor inválida para dashboard")
    return jwt


def _dashboard_post(cookie: str, method: str) -> dict:
    """Read a fixed dashboard RPC without leaking the session to a proxy/redirect."""
    if method not in ("GetCurrentPeriodUsage", "GetSandUsageStatus"):
        _fail("método Cursor desconhecido")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    req = urllib.request.Request(DASHBOARD_URL + method, data=b"{}", method="POST", headers={
        "Authorization": f"Bearer {cookie}", "Content-Type": "application/json",
        "Connect-Protocol-Version": "1", "Accept": "application/json",
    })
    try:
        with opener.open(req, timeout=15) as resp:
            if resp.status != 200:
                _fail("dashboard Cursor não respondeu 200")
            if int(resp.headers.get("Content-Length", "0")) > 1_000_000:
                _fail("resposta Cursor grande demais")
            body = json.loads(resp.read(1_000_001))
            if not isinstance(body, dict):
                _fail("schema Cursor inválido")
            return body
    except CursorUnavailable:
        raise
    except urllib.error.HTTPError as exc:
        _fail("sessão Cursor recusada" if exc.code in (401, 403) else "dashboard Cursor indisponível")
    except Exception:
        _fail("dashboard Cursor indisponível")


def get_dashboard_usage(cookie: str) -> tuple[dict, dict]:
    return (_dashboard_post(cookie, "GetCurrentPeriodUsage"),
            _dashboard_post(cookie, "GetSandUsageStatus"))


def _percent(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 100:
        return None
    return value


def _reset(value, now: datetime) -> str | None:
    try:
        if isinstance(value, str) and len(value) == 13 and value.isascii() and value.isdecimal():
            date = datetime.fromtimestamp(int(value) / 1000, timezone.utc)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            date = datetime.fromtimestamp(value / 1000, timezone.utc)
        elif isinstance(value, str):
            date = datetime.fromisoformat(value.replace("Z", "+00:00"))
        else:
            return None
        if date.tzinfo is None or date <= now or (date - now).days > 45:
            return None
        return date.isoformat()
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def parse_dashboard_meters(monthly: dict | None, weekly: dict | None, *,
                           now: datetime | None = None) -> dict[str, tuple[float | None, str | None]]:
    """Invalid/missing fields never become zero; failures are per meter."""
    now = now or datetime.now(timezone.utc)
    plan = monthly.get("planUsage") if isinstance(monthly, dict) else None
    plan = plan if isinstance(plan, dict) else {}
    monthly_reset = _reset(monthly.get("billingCycleEnd"), now) if isinstance(monthly, dict) else None
    weekly_reset = _reset(weekly.get("nextResetTimestampUtc"), now) if isinstance(weekly, dict) else None
    values = (plan.get("autoPercentUsed"), plan.get("apiPercentUsed"),
              weekly.get("usagePercent") if isinstance(weekly, dict) else None)
    resets = (monthly_reset, monthly_reset, weekly_reset)
    return {name: (percentage, reset) if (percentage := _percent(value)) is not None and reset else (None, None)
            for name, value, reset in zip(METER_NAMES, values, resets)}


def read_dashboard_profile(profile: str, expected_name: str, *, cookie: str | None = None,
                           path: Path = STORE, fetch=_dashboard_post,
                           now: datetime | None = None):
    if (profile, expected_name) not in PROFILES:
        _fail("perfil Cursor desconhecido")
    # Saved sessions verify profile label and freshness; no Chrome or Keychain required.
    cookie = cookie if cookie is not None else stored_cookie(profile, expected_name, path)
    # One RPC can fail without hiding the other meter's successfully read data.
    bodies = []
    bearer = _bearer_from_cookie(cookie)
    for method in ("GetCurrentPeriodUsage", "GetSandUsageStatus"):
        try:
            bodies.append(fetch(bearer, method))
        except CursorUnavailable:
            bodies.append(None)
    return parse_dashboard_meters(*bodies, now=now)


def _number(x):
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x < 0:
        _fail("medidor Cursor inválido")
    return x


def parse_summary(body: dict) -> tuple[float, str | None, str]:
    try:
        if not isinstance(body, dict) or not isinstance(body.get("membershipType"), str) or not body["membershipType"]:
            _fail("identidade/plano Cursor não verificável")
        if body.get("isUnlimited") is not False:
            _fail("plano Cursor sem limite comparável")
        plan = body["individualUsage"]["plan"]
        if plan.get("enabled") is not True:
            _fail("medidor individual Cursor desativado")
        used, limit = _number(plan["used"]), _number(plan["limit"])
        if limit <= 0:
            _fail("limite Cursor inválido")
        ratio = 100 * used / limit
        if not math.isfinite(ratio):
            _fail("medidor Cursor inválido")
        # This is ONLY individual included-plan used / included-plan limit.
        # Do not use totalPercentUsed, remaining, or onDemand as the denominator.
        start, end = body.get("billingCycleStart"), body.get("billingCycleEnd")
        reset = None
        if isinstance(start, str) and isinstance(end, str):
            a = datetime.fromisoformat(start.replace("Z", "+00:00"))
            b = datetime.fromisoformat(end.replace("Z", "+00:00"))
            if a.tzinfo and b.tzinfo and a <= datetime.now(timezone.utc) < b:
                reset = end
        return ratio, reset, body["membershipType"]
    except CursorUnavailable:
        raise
    except Exception:
        _fail("schema Cursor inválido")


def read_profile(profile: str, expected_name: str, *, chrome_root: Path = CHROME,
                 path: Path = STORE, secret: bytes | None = None, cookie: str | None = None,
                 fetch=get_summary):
    if (profile, expected_name) not in PROFILES:
        _fail("perfil Chrome desconhecido")
    try:
        info = json.loads((chrome_root / "Local State").read_text())["profile"]["info_cache"]
        if info[profile]["name"] != expected_name:
            _fail("identidade do perfil Chrome diverge")
    except CursorUnavailable:
        raise
    except Exception:
        _fail("identidade do perfil Chrome não verificável")
    cookie = cookie if cookie is not None else resolve_cookie(profile, expected_name, path=path,
                                                               chrome_root=chrome_root, secret=secret)
    return parse_summary(fetch(cookie))


if __name__ == "__main__":
    import sys
    if len(sys.argv) != 3 or sys.argv[1] != "import":
        print("uso: cursor_usage.py import 'Profile 2|3|4'", file=sys.stderr)
        raise SystemExit(2)
    try:
        import_from_clipboard(sys.argv[2])
    except CursorUnavailable as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
    print("Sessão Cursor armazenada; conta real ainda não verificada.")
