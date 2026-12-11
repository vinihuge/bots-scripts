#!/usr/bin/env python3
"""Auditoria WAHA (itens 1, 2, 3, 5, 6). Sem chave, número completo, IP ou URL com token.

Uso:
  waha-sessoes-auditoria.py           # imprime 1 linha por sessão
  waha-sessoes-auditoria.py --watch   # stdout vazio se o conjunto de sessões não mudou
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import urllib.request
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HOME = Path("/Users/viniciushugenthobler")
API_KEY_PATH = HOME / "waha" / ".api-key"
SNAPSHOT = HOME / ".hermes/profiles/zeus/cache/waha-sessions-snapshot.json"
LOG = HOME / ".hermes/profiles/zeus/logs/auditoria-8h.log"
TZ = ZoneInfo("America/Sao_Paulo")
SERIAL_A17_1 = "RXCYA03MSAE"


def last4(digits: str) -> str:
    d = re.sub(r"\D", "", digits or "")
    return ("…" + d[-4:]) if len(d) >= 4 else ("?" if not d else d)


def br_same_number(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    longer, shorter = (a, b) if len(a) > len(b) else (b, a)
    if len(longer) - len(shorter) == 1 and longer.startswith("55") and len(longer) >= 5:
        if longer[4] == "9" and longer[:4] + longer[5:] == shorter:
            return True
    return a.endswith(b) or b.endswith(a)


def run(cmd: list[str], timeout: int = 20) -> tuple[int, str, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()
    except Exception as e:
        return 1, "", str(e)[:120]


def is_ipv4(s: str) -> str | None:
    s = (s or "").strip().splitlines()[-1] if s else ""
    parts = s.split(".")
    if len(parts) == 4 and all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
        return s
    return None


def mark(ok: bool) -> str:
    return ":white_check_mark:" if ok else ":x:"


def waha_get(path: str) -> object:
    key = API_KEY_PATH.read_text().strip()
    req = urllib.request.Request(
        f"http://127.0.0.1:3000{path}",
        headers={"X-Api-Key": key},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode())


def lookup_mobile(ip: str) -> dict:
    url = f"http://ip-api.com/json/{ip}?fields=isp,org,mobile,proxy,hosting,city"
    try:
        with urllib.request.urlopen(url, timeout=8) as resp:
            return json.loads(resp.read().decode())
    except Exception:
        return {}


def _one_exit_probe(host: str, v4: str) -> tuple[str | None, set[str]]:
    _, out, _ = run(
        ["curl", "-sS", "--max-time", "12", "-x", "http://127.0.0.1:3128", f"https://{host}"]
    )
    proxy_ip = is_ipv4(out)
    phones: set[str] = set()
    for iface in ("tun0", "tun1", "tun2"):
        cmd = (
            f"/data/local/tmp/curl -sS --max-time 12 --interface {iface} "
            f"--resolve {host}:443:{v4} https://{host}"
        )
        _, pout, _ = run(["adb", "-s", SERIAL_A17_1, "shell", cmd], timeout=18)
        pip = is_ipv4(pout)
        if pip:
            phones.add(pip)
    return proxy_ip, phones


def same16(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    aa, bb = a.split("."), b.split(".")
    return len(aa) == 4 and len(bb) == 4 and aa[:2] == bb[:2]


def op_name(info: dict) -> str:
    return ((info.get("isp") or info.get("org") or "?").split() or ["?"])[0]


def _mobile_ok(info: dict) -> bool:
    return bool(info.get("mobile")) and not bool(info.get("hosting"))


def classify_item3(
    proxy_ip: str | None,
    phones: set[str],
    mini_ip: str | None,
    infos: dict[str, dict],
) -> tuple[bool | None, str]:
    if not proxy_ip:
        return False, "proxy sem IP"
    pinfo = infos.get(proxy_ip) or {}
    op = op_name(pinfo)
    if mini_ip and proxy_ip == mini_ip:
        return False, "internet Mini"
    if not _mobile_ok(pinfo):
        isp = pinfo.get("isp") or pinfo.get("org") or op
        return False, f"{isp} hosting={bool(pinfo.get('hosting'))}"
    if not phones:
        return None, "app-off"
    same_op_diff16 = False
    other_op = False
    for pip in phones:
        iinfo = infos.get(pip) or {}
        same_op = op_name(iinfo).lower() == op.lower() and _mobile_ok(iinfo)
        if same_op and same16(proxy_ip, pip):
            return True, f"{op} 4G"
        if same_op:
            same_op_diff16 = True
        else:
            other_op = True
    if same_op_diff16:
        return False, f"{op} 4G bloco≠"
    if other_op:
        return False, f"{op}≠app"
    return False, f"{op} 4G bloco≠"


def exit_ip_check() -> tuple[bool | None, str]:
    host = "api.ipify.org"
    try:
        v4 = socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
    except Exception:
        return False, "sem DNS"
    _, mini_out, _ = run(["curl", "-sS", "--max-time", "12", f"https://{host}"])
    mini_ip = is_ipv4(mini_out)
    cache: dict[str, dict] = {}

    def info_for(ip: str) -> dict:
        if ip not in cache:
            cache[ip] = lookup_mobile(ip)
        return cache[ip]

    last: tuple[bool | None, str] = (False, "proxy sem IP")
    for _ in range(3):
        proxy_ip, phones = _one_exit_probe(host, v4)
        infos: dict[str, dict] = {}
        if proxy_ip:
            infos[proxy_ip] = info_for(proxy_ip)
        for pip in phones:
            infos[pip] = info_for(pip)
        last = classify_item3(proxy_ip, phones, mini_ip, infos)
        if last[0] is True:
            return last
    return last


def papozz_warming() -> dict[str, bool]:
    sql = (
        "SELECT right(regexp_replace(coalesce(phone_e164,''), '[^0-9]', '', 'g'), 4) AS last4, "
        "continuous_warming FROM connections "
        "WHERE deleted_at IS NULL AND provider='waha';"
    )
    rc, out, err = run(
        [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=12",
            "papozz-vps",
            "docker exec leonazap-prod-postgres-1 psql -U lz_owner -d leonazap -At -F '|' -c "
            + json.dumps(sql),
        ],
        timeout=25,
    )
    result: dict[str, bool] = {}
    if rc != 0:
        return result
    for line in out.splitlines():
        if "|" not in line:
            continue
        l4, val = line.split("|", 1)
        result[l4.strip()] = val.strip().lower() in ("t", "true", "1")
    return result


def session_line(s: dict, names: list[str], warming: dict[str, bool], ip_ok: bool | None, ip_detail: str) -> str:
    name = s.get("name") or ""
    me = ((s.get("me") or {}).get("id") or "").split("@")[0]
    name_d = re.sub(r"\D", "", name)
    me_d = re.sub(r"\D", "", me)
    l4 = last4(name_d or me_d)
    status = s.get("status")
    dup = Counter(re.sub(r"\D", "", n)[-4:] if re.sub(r"\D", "", n) else n for n in names)
    is_dup = dup.get((name_d[-4:] if len(name_d) >= 4 else name_d), 0) > 1
    name_ok = br_same_number(name_d, me_d)
    item1 = status == "WORKING" and name_ok and not is_dup
    proxy = ((s.get("config") or {}).get("proxy") or {}).get("server") or ""
    item2 = proxy == "host.docker.internal:3128"
    whs = (s.get("config") or {}).get("webhooks") or []
    item5 = False
    if not whs:
        item5 = status != "WORKING"
    elif len(whs) == 1:
        url = (whs[0].get("url") or "").split("?")[0].lower()
        hmac = whs[0].get("hmac") or {}
        hmac_ok = bool(hmac.get("key")) if isinstance(hmac, dict) else bool(hmac)
        item5 = ("papozz" in url) and hmac_ok
    warm = warming.get(name_d[-4:] if len(name_d) >= 4 else "", None)
    if warm is None:
        warm = warming.get(me_d[-4:] if len(me_d) >= 4 else "", None)
    item6 = warm is False
    note1 = ""
    if status == "WORKING" and not name_ok:
        note1 = " nome≠JID"
    elif is_dup:
        note1 = " duplicata"
    if ip_ok is None:
        item3 = f"n/a-{ip_detail}"
    else:
        item3 = f"{mark(ip_ok)} {ip_detail}"
    return (
        f"{l4}: 1 {mark(item1)}{note1} 2 {mark(item2)} 3 {item3} "
        f"4 n/a-cron 5 {mark(item5)} 6 {mark(item6)} 7 n/a-cron"
    )


def main() -> int:
    watch = "--watch" in sys.argv
    try:
        data = waha_get("/api/sessions?all=true")
    except Exception:
        if watch:
            return 0
        print("Erro: WAHA sessions indisponível.")
        return 1
    sessions = data if isinstance(data, list) else data.get("data") or []
    names = [s.get("name") or "" for s in sessions]
    key = sorted(names)
    if watch:
        prev = []
        if SNAPSHOT.exists():
            try:
                prev = json.loads(SNAPSHOT.read_text()).get("names") or []
            except Exception:
                prev = []
        if key == sorted(prev):
            return 0
    ip_ok, ip_detail = exit_ip_check()
    warming = papozz_warming()
    lines = [session_line(s, names, warming, ip_ok, ip_detail) for s in sessions]
    if not lines:
        text = "WAHA: nenhuma sessão."
    else:
        header = "Auditoria WAHA (1–3,5,6; 4 e 7 só no overlay):"
        text = header + "\n" + "\n".join(lines)
        if watch:
            new = [n for n in names if n not in (json.loads(SNAPSHOT.read_text()).get("names") if SNAPSHOT.exists() else [])]
            # last4 only
            new_l4 = [last4(re.sub(r"\D", "", n)) for n in names if n not in (
                (json.loads(SNAPSHOT.read_text()).get("names") or []) if SNAPSHOT.exists() else []
            )]
            text = "Nova sessão WAHA " + (", ".join(new_l4) or "?") + ".\n" + text
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT.write_text(json.dumps({"names": names, "ts": datetime.now(TZ).isoformat()}, indent=2))
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as f:
        f.write(f"{datetime.now(TZ).isoformat()} {text.replace(chr(10), ' | ')}\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
