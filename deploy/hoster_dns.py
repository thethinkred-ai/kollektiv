#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hoster.by DNS API CLI (только stdlib).

Ключи: JSON-файл C:\\Users\\User1\\.hermes\\secrets\\hoster_api.json вида
    {"access_key": "...", "secret_key": "..."}
(переопределить путь: env HOSTER_API_FILE).

Команды:
    orders
    records <zone>                      все RRset зоны (напр. thinkred.ru)
    add-a <fqdn> <ip> [--ttl 600]
    add-txt <fqdn> <value> [--ttl 600]
    delete <fqdn> <TYPE>

Примеры:
    python hoster_dns.py orders
    python hoster_dns.py records thinkred.ru
    python hoster_dns.py add-a collective.thinkred.ru 87.232.65.132
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://serviceapi.hoster.by"


def creds_path():
    return os.environ.get("HOSTER_API_FILE") or os.path.join(
        os.path.expanduser("~"), ".hermes", "secrets", "hoster_api.json")


def load_creds():
    p = creds_path()
    if not os.path.exists(p):
        sys.exit(
            "Нет файла с ключами: %s\n"
            'Создай его с содержимым: {"access_key": "...", "secret_key": "..."}' % p)
    with open(p, encoding="utf-8") as f:
        d = json.load(f)
    ak = (d.get("access_key") or "").strip()
    sk = (d.get("secret_key") or "").strip()
    if not ak or not sk:
        sys.exit("В файле ключей пусто: нужны непустые access_key и secret_key")
    return ak, sk


def _req(method, path, headers=None, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
    env = json.loads(raw) if raw.strip() else {}
    if env.get("statusCode") == "error" or int(env.get("httpCode") or 200) >= 400:
        errs = env.get("codeList", {}).get("error", [])
        msgs = env.get("messageList", {}).get("error", {})
        detail = "; ".join("%s (%s)" % (c, msgs.get(c, "")) for c in errs) or raw[:300]
        raise RuntimeError("hoster API: " + detail)
    return env.get("payload")


_TOKEN = None


def token():
    global _TOKEN
    if _TOKEN:
        return _TOKEN
    ak, sk = load_creds()
    p = _req("POST", "/service/account/create/token",
             {"Access-Key": ak, "Secret-Key": sk})
    _TOKEN = p["accessToken"]
    return _TOKEN


def api(method, path, body=None):
    return _req(method, path, {"Access-Token": token()}, body)


def orders():
    return (api("GET", "/dns/orders") or {}).get("orders", [])


def find_order(zone):
    z = zone.lower().rstrip(".")
    for o in orders():
        if (o.get("domainName") or "").lower().rstrip(".") == z:
            return o
    sys.exit("DNS-заказ для %s не найден" % zone)


def _fqdn(name):
    return name if name.endswith(".") else name + "."


def cmd_orders(_args):
    for o in orders():
        print(o.get("id"), o.get("domainName"))


def cmd_records(args):
    o = find_order(args[0])
    recs = (api("GET", "/dns/orders/%s/records" % o["id"]) or {}).get("records", [])
    for r in recs:
        vals = ", ".join(
            (x.get("content") or "") + ("" if not x.get("disabled") else " [disabled]")
            for x in r.get("records", []))
        print("%-6s %-45s ttl=%-6s %s" % (r.get("type"), r.get("name"), r.get("ttl"), vals))


def _add(args, typ):
    ttl = 600
    if "--ttl" in args:
        i = args.index("--ttl")
        ttl = int(args[i + 1])
        del args[i:i + 2]
    fqdn, value = args[0], args[1]
    zone = ".".join(fqdn.rstrip(".").split(".")[1:])
    o = find_order(zone)
    body = {
        "name": _fqdn(fqdn),
        "ttl": ttl,
        "type": typ,
        "records": [{"content": value, "disabled": False}],
    }
    api("POST", "/dns/orders/%s/records/%s" % (o["id"], typ.lower()), body)
    print("OK:", typ, fqdn, "->", value, "ttl", ttl)


def cmd_delete(args):
    fqdn, typ = args[0], args[1].upper()
    zone = ".".join(fqdn.rstrip(".").split(".")[1:])
    o = find_order(zone)
    api("DELETE", "/dns/orders/%s/records/%s/%s" % (o["id"], typ.lower(), urllib.parse.quote(_fqdn(fqdn))))
    print("OK: deleted", typ, fqdn)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "orders":
        cmd_orders(args)
    elif cmd == "records":
        cmd_records(args)
    elif cmd == "add-a":
        _add(args, "A")
    elif cmd == "add-txt":
        _add(args, "TXT")
    elif cmd == "delete":
        cmd_delete(args)
    else:
        sys.exit("неизвестная команда: %s\n%s" % (cmd, __doc__))


if __name__ == "__main__":
    main()
