"""Pasta de entrada de uma run (snapshot bundle): manifest.toml + arquivos de dados.

Formato canônico (o modo online grava exatamente estes arquivos; o modo offline só lê):
  manifest.toml                    run, horários dos snapshots, coletas combinadas
  upseller_wsku.json               UpSeller My Warehouse: [{"_meta":{...}}, {sku, onhand, allocated, available, sales7Days, sales30Days, ...}]
  upseller_saida_manual.json       UpSeller Saída Manual: [{"_meta":{...}}, {out, datetime, status, items:[{sku, qty}]}]
  upseller_wsku_anterior.json      (opcional) leitura anterior, só para a coluna de comparação do tapete
  wtw_fba_cobertura.csv            WTW FBA por anúncio (Versal e Hamburgo), ';' e vírgula decimal
  wtw_fba_zerados.csv              WTW FBA zerados com grupo (1 sem sucessor, 2 substituído, 3 excluído, 4 nunca vendeu)
  wtw_shopee_full_estoque.json     WTW estoque Shopee Full por item/model (loja Versal)
  wtw_ml.json                      WTW ML: vendas 30 d (packs) e inventário por loja
  wtw_vendas_30d.json              WTW pedidos Shopee/ML 30 d em steps (linhas)
"""
import csv
import datetime as dt
import json
import os
import re

from .config import load_toml
from .errors import UsageError

BRT = dt.timezone(dt.timedelta(hours=-3))
DEFAULT_FILES = {
    "upseller_wsku": "upseller_wsku.json",
    "saida_manual": "upseller_saida_manual.json",
    "upseller_anterior": "upseller_wsku_anterior.json",
    "fba_cobertura": "wtw_fba_cobertura.csv",
    "fba_zerados": "wtw_fba_zerados.csv",
    "shopee_full_estoque": "wtw_shopee_full_estoque.json",
    "ml": "wtw_ml.json",
    "vendas_30d": "wtw_vendas_30d.json",
}
REQUIRED = ["upseller_wsku", "fba_cobertura", "fba_zerados", "shopee_full_estoque", "ml", "vendas_30d"]


def parse_ts(s):
    if s is None or s == "":
        return None
    if isinstance(s, dt.datetime):
        return s if s.tzinfo else s.replace(tzinfo=BRT)
    if isinstance(s, dt.date):
        return dt.datetime(s.year, s.month, s.day, tzinfo=BRT)
    s = str(s).strip().replace(" ", "T", 1) if "T" not in str(s) else str(s).strip()
    try:
        t = dt.datetime.fromisoformat(s)
    except ValueError:
        raise UsageError(f"data/hora inválida: {s}")
    return t if t.tzinfo else t.replace(tzinfo=BRT)


def parse_date(s):
    if isinstance(s, dt.date) and not isinstance(s, dt.datetime):
        return s
    return parse_ts(s).astimezone(BRT).date()


def fmt_ts(t):
    return t.astimezone(BRT).strftime("%d/%m %H:%M") if t else "?"


def _rows(obj):
    if isinstance(obj, dict) and "rows" in obj:
        return obj["rows"], obj.get("_meta", {})
    if isinstance(obj, list):
        meta = {}
        for r in obj:
            if isinstance(r, dict) and "_meta" in r:
                meta = r["_meta"]
        return [r for r in obj if isinstance(r, dict) and "_meta" not in r], meta
    raise UsageError("formato de arquivo inesperado")


def _json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        raise UsageError(f"arquivo de entrada ausente: {path}")
    except json.JSONDecodeError as e:
        raise UsageError(f"JSON inválido em {path}: {e}")


def _csv(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return list(csv.DictReader(f, delimiter=";"))
    except FileNotFoundError:
        raise UsageError(f"arquivo de entrada ausente: {path}")


class Bundle:
    def __init__(self, path):
        self.path = os.path.abspath(path)
        mpath = os.path.join(self.path, "manifest.toml")
        if not os.path.exists(mpath):
            raise UsageError(f"falta {mpath}")
        self.manifest = load_toml(mpath)
        run = self.manifest.get("run", {})
        for k in ("id", "data", "coleta_marketplace"):
            if k not in run:
                raise UsageError(f"manifest: falta run.{k}")
        self.run_id = run["id"]
        self.data = parse_date(run["data"])
        self.coleta = parse_date(run["coleta_marketplace"])
        self.files = dict(DEFAULT_FILES)
        self.files.update(self.manifest.get("arquivos", {}))
        for k in REQUIRED:
            if not os.path.exists(self.f(k)):
                raise UsageError(f"arquivo de entrada ausente: {self.f(k)}")
        snaps = self.manifest.get("snapshots", {})
        self.wsku, m = _rows(_json(self.f("upseller_wsku")))
        self.ts_upseller = parse_ts(snaps.get("upseller") or m.get("read_at"))
        if not self.ts_upseller:
            raise UsageError("sem horário do snapshot do UpSeller (manifest snapshots.upseller ou _meta.read_at)")
        self.saida = None
        self.saida_meta = {}
        self.ts_saida = None
        if os.path.exists(self.f("saida_manual")):
            self.saida, self.saida_meta = _rows(_json(self.f("saida_manual")))
            self.ts_saida = parse_ts(snaps.get("saida_manual") or self.saida_meta.get("read_at"))
        self.prev = None
        self.ts_prev = parse_ts(snaps.get("upseller_anterior"))
        if os.path.exists(self.f("upseller_anterior")):
            self.prev, pm = _rows(_json(self.f("upseller_anterior")))
            self.ts_prev = self.ts_prev or parse_ts(pm.get("read_at"))
        self.fba = _csv(self.f("fba_cobertura"))
        self.fba_zerados = _csv(self.f("fba_zerados"))
        self.shopee_stock, _ = _rows(_json(self.f("shopee_full_estoque")))
        mj = _json(self.f("ml"))
        self.ml = mj["lojas"] if "lojas" in mj else mj.get("ml", mj)
        self.vendas, self.vendas_meta = _rows(_json(self.f("vendas_30d")))
        self.ts_wtw = parse_ts(snaps.get("wtw"))
        if not self.ts_wtw:
            raise UsageError("sem horário do snapshot WTW (manifest snapshots.wtw)")
        self.coletas = self.manifest.get("coletas_combinadas", [])

    def f(self, key):
        p = self.files[key]
        return p if os.path.isabs(p) else os.path.join(self.path, p)


def out_num(o):
    m = re.search(r"(\d+)", str(o))
    return int(m.group(1)) if m else -1


def conferir_saida_manual(cfg, b):
    """Regra 4. Devolve (abater: {sku: qtd}, info) e a lista de motivos de PROVISÓRIA."""
    sm = cfg["saida_manual"]
    motivos, avisos, linhas = [], [], []
    abater = {}
    outs = []
    if b.saida is None:
        if sm["obrigatoria"]:
            motivos.append("Saída Manual do UpSeller não foi lida (arquivo ausente); coletas combinadas abatidas sem conferência")
    else:
        validos = [x.upper() for x in sm.get("status_baixa", [])]
        ignoradas = []
        for o in b.saida:
            if validos and str(o.get("status", "")).upper() not in validos:
                ignoradas.append(f"{o['out']} ({o.get('status', '')})")
                continue
            outs.append(dict(out=o["out"], n=out_num(o["out"]), ts=parse_ts(o.get("datetime")), status=o.get("status", ""),
                             items=[dict(sku=i["sku"], qty=i["qty"]) for i in o.get("items", [])]))
        outs.sort(key=lambda x: (x["ts"], x["n"]))
        if b.ts_saida is None:
            motivos.append("Saída Manual sem horário de leitura")
        else:
            gap = abs((b.ts_saida - b.ts_upseller).total_seconds()) / 60
            if gap > sm.get("max_defasagem_min", 120):
                motivos.append(f"Saída Manual lida às {fmt_ts(b.ts_saida)}, {gap:.0f} min longe do snapshot do UpSeller ({fmt_ts(b.ts_upseller)})")
        if ignoradas:
            avisos.append(f"{len(ignoradas)} saída(s) fora de {sm.get('status_baixa')} não contam como baixa: " + ", ".join(ignoradas[:6]))
        proc = b.saida_meta.get("processando")
        if proc is None:
            m = re.search(r"Processando\s*=\s*(\d+)", str(b.saida_meta.get("source", "")))
            proc = int(m.group(1)) if m else None
        if proc:
            avisos.append(f"{proc} saída(s) em Processando na Saída Manual")
    usados = set()
    for c in b.coletas:
        sku, q = c["sku"], int(c["qtd"])
        desde = parse_ts(c.get("separado_em")) if c.get("separado_em") else None
        st, ref = "sem baixa: abatida", ""
        if c.get("baixada_out"):
            st, ref = "baixada (manifest)", c["baixada_out"]
        elif b.saida is not None:
            for o in outs:
                if desde and o["ts"] < desde:
                    continue
                for j, it in enumerate(o["items"]):
                    if it["sku"].upper() != sku.upper() or (o["out"], j) in usados:
                        continue
                    if it["qty"] >= q:
                        st, ref = "baixada", o["out"]
                        usados.add((o["out"], j))
                        break
                    avisos.append(f"{o['out']} ({fmt_ts(o['ts'])}) tem {it['qty']} de {sku}, menos que os {q} separados: não conta como baixa da coleta de {c.get('coleta', '?')}")
                if ref:
                    break
        if not ref:
            abater[sku] = abater.get(sku, 0) + q
        linhas.append(dict(sku=sku, qtd=q, coleta=str(c.get("coleta", "")), destino=c.get("destino", ""), status=st, out=ref))
    info = dict(lida=b.saida is not None, ts=b.ts_saida, coletas=linhas, avisos=avisos,
                primeira_out=(min(outs, key=lambda x: x["n"])["out"] if outs else None),
                ultima_out=(max(outs, key=lambda x: x["n"])["out"] if outs else None),
                ultima_out_ts=(max(outs, key=lambda x: x["n"])["ts"] if outs else None),
                n_outs=len(outs))
    return abater, info, motivos


def conferir_snapshots(cfg, b):
    motivos, avisos = [], []
    gap = abs((b.ts_upseller - b.ts_wtw).total_seconds()) / 60
    lim = cfg["snapshots"]["max_defasagem_min"]
    if gap > lim:
        txt = (f"snapshots defasados: UpSeller {fmt_ts(b.ts_upseller)} × WTW {fmt_ts(b.ts_wtw)} "
               f"({gap / 60:.1f} h; limite {lim} min)")
        (motivos if cfg["snapshots"].get("defasagem_torna_provisoria", True) else avisos).append(txt)
    return gap, motivos, avisos
