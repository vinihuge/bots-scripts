"""Regra 5 (capital): custo unitário por tamanho/acabamento/cor.

fonte = "planilha": cópia local da aba Base Produtos da Precificacao_Versal (CUSTO PRODUTO, KIT 1, sem embalagem);
        a planilha separa PRETO de COLORIDO. Produto sem linha na planilha usa a faixa do custo-step (marcado).
fonte = "custo_step": legado v6–v9, ponto médio da faixa "total com fixo" do custo-step.
"""
import csv
import io

from .config import resolve
from .errors import UsageError


def _num(s):
    s = str(s).replace("R$", "").strip().replace(".", "").replace(",", ".") if "," in str(s) else str(s)
    return float(s)


def ler_planilha(path):
    try:
        with open(path, encoding="utf-8") as f:
            linhas = [l for l in f if not l.startswith("#")]
    except FileNotFoundError:
        raise UsageError(f"capital: planilha local não encontrada: {path}")
    return list(csv.DictReader(io.StringIO("".join(linhas)), delimiter=";"))


class Custos:
    def __init__(self, cfg):
        c = cfg["capital"]
        self.fonte = c["fonte"]
        self.step = {tuple(k.split()): tuple(v) for k, v in c.get("custo_step", {}).items()}
        self.plan = {}
        self.plan_rows = []
        self.campo = c.get("campo", "CUSTO_PRODUTO")
        self.reserva_usada = set()
        if self.fonte == "planilha":
            self.plan_rows = ler_planilha(resolve(cfg, c["planilha_csv"]))
            for r in self.plan_rows:
                if r["FAMILIA"] == "STEP" and str(r["QTD"]).strip() == "1":
                    tam = r["TAMANHO"].upper().replace("X10", "").lower()   # 60X28X10 -> 60x28
                    self.plan[(tam, r["TIPO"].lower(), r["COR"].upper())] = _num(r[self.campo])

    def custo(self, tam, fin, cor=None):
        if self.fonte == "planilha":
            grupo = "PRETO" if (cor or "").lower() == "preto" else "COLORIDO"
            v = self.plan.get((tam, fin, grupo))
            if v is not None:
                return (v, v, v)
            f = self.step.get((tam, fin))
            if f is None:
                return None
            self.reserva_usada.add(f"{tam} {fin}")
            return (f[0], (f[0] + f[1]) / 2, f[1])
        f = self.step.get((tam, fin))
        return None if not f else (f[0], (f[0] + f[1]) / 2, f[1])

    def custo_sku_planilha(self, nome):
        for r in self.plan_rows:
            if r["SKU"].strip().upper() == nome.strip().upper():
                return _num(r[self.campo])
        return None

    def texto(self, cfg):
        def f2(x):
            return f"{x:.2f}".replace(".", ",")
        if self.fonte == "planilha":
            ks = sorted(self.plan)
            itens = " · ".join(f"{t} {fi} {g.lower()} R$ {f2(v)}" for (t, fi, g), v in sorted(self.plan.items()))
            s = (f"custo unitário = planilha Precificacao_Versal (aba {cfg['capital'].get('planilha_aba', 'Base Produtos')}, KIT 1, custo produto sem embalagem): " + itens)
            if self.reserva_usada:
                s += " · sem linha na planilha, usado o ponto médio do custo-step: " + ", ".join(sorted(self.reserva_usada))
            return s
        mids = []
        for k in ("60x28 texturizado", "60x28 liso", "40x30 texturizado", "40x30 liso", "30x30 texturizado", "30x30 liso"):
            lo, hi = self.step[tuple(k.split())]
            mids.append(f"{(lo + hi) / 2 + 1e-9:.2f}".replace(".", ","))
        return ("custo unitário = ponto médio de 'total com fixo' do custo-step (Precificador, dez/2026, /workspace/versal/custo-step.html): "
                "60x28 tex R$ %s · liso %s; 40x30 tex %s · liso %s; 30x30 tex %s · liso %s (custo fixo rateado incluso, sem embalagem; 40x30 e 30x30 ainda são premissas a confirmar)" % tuple(mids))
