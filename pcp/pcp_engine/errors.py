"""Códigos de saída do CLI (estáveis: o bot PCP decide o próximo passo por eles)."""

OK = 0                 # run FINAL gerada
ERRO = 1               # erro inesperado (bug); ver stderr
USO = 2                # argumento, config ou arquivo de entrada inválido/ausente
PROVISORIA = 3         # arquivos gerados, mas a run é PROVISÓRIA (ver status.json -> provisoria_motivos)
UPSELLER_SESSAO = 10   # sessão do UpSeller expirada/ausente: relogar e rodar de novo
WTW_AUTH = 11          # login/token da WeTrackWise inválido ou expirado: relogar e rodar de novo
API = 12               # falha de rede/API (não é sessão): tentar de novo mais tarde
PDF = 13               # cálculo OK e CSV/HTML gerados, mas o Chrome não gerou os PDFs
REGRESSAO = 20         # `check`: saída diferente da referência


class PcpError(Exception):
    code = ERRO

    def __init__(self, msg, code=None):
        super().__init__(msg)
        if code is not None:
            self.code = code


class UsageError(PcpError):
    code = USO


class UpsellerSessionExpired(PcpError):
    code = UPSELLER_SESSAO


class WtwAuthError(PcpError):
    code = WTW_AUTH


class ApiError(PcpError):
    code = API
