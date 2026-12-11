"""Regra 3: calendário real com capacidade configurável por dia."""
import datetime as dt

from .bundle import parse_date

DIAS = {"seg": 0, "ter": 1, "qua": 2, "qui": 3, "sex": 4, "sab": 5, "sáb": 5, "dom": 6}


class Calendario:
    def __init__(self, cfg):
        c = cfg["calendario"]
        self.uteis = {DIAS[d] for d in c["dias_uteis"]}
        self.feriados = {parse_date(x) for x in c["feriados"]}
        self.faixas = sorted((parse_date(x["desde"]), int(x["steps_dia"])) for x in c["capacidade"])
        self.excecoes = {parse_date(k): int(v) for k, v in (c.get("capacidade_dia") or {}).items()}

    def util(self, d):
        return d.weekday() in self.uteis and d not in self.feriados

    def cap(self, d):
        if d in self.excecoes:
            return self.excecoes[d]
        v = self.faixas[0][1]
        for desde, steps in self.faixas:
            if desde <= d:
                v = steps
        return v

    def proximo_util(self, d):
        d = d + dt.timedelta(days=1)
        while not self.util(d):
            d += dt.timedelta(days=1)
        return d

    def uteis_ate(self, fim, n):
        """Os n últimos dias úteis até `fim` (inclusive), em ordem crescente."""
        out, d = [], fim
        while len(out) < n:
            if self.util(d):
                out.append(d)
            d -= dt.timedelta(days=1)
        return sorted(out)

    def descricao(self, ini, fim):
        """Texto da capacidade usada no período (ex.: '650/dia até 11/12 e 600/dia depois')."""
        seg, d, last = [], ini, None
        while d <= fim:
            if self.util(d):
                c = self.cap(d)
                if last is None or c != last[0]:
                    seg.append([c, d, d])
                    last = seg[-1]
                else:
                    last[2] = d
            d += dt.timedelta(days=1)
        if not seg:
            return ""
        if len(seg) == 1:
            return f"{seg[0][0]}/dia"
        parts = [f"{c}/dia até {b.strftime('%d/%m')}" for c, a, b in seg[:-1]]
        return " e ".join(parts) + f" e {seg[-1][0]}/dia depois"
