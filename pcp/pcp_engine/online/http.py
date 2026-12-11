"""POST JSON com urllib (stdlib). Nunca loga cabeçalhos nem corpo de requisição (podem ter sessão/token)."""
import json
import socket
import urllib.error
import urllib.request

from ..errors import ApiError


class Resposta:
    def __init__(self, status, ctype, texto):
        self.status = status
        self.ctype = ctype or ''
        self.texto = texto
        self.json = None
        if 'json' in self.ctype.lower() or texto[:1] in ('{', '['):
            try:
                self.json = json.loads(texto)
            except ValueError:
                self.json = None


def post_json(url, body, headers, timeout, fonte):
    data = json.dumps(body).encode('utf-8')
    h = {'Content-Type': 'application/json', 'Accept': 'application/json, text/plain, */*'}
    h.update(headers)
    req = urllib.request.Request(url, data=data, headers=h, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return Resposta(r.status, r.headers.get('Content-Type'), r.read().decode('utf-8', 'replace'))
    except urllib.error.HTTPError as e:
        try:
            txt = e.read().decode('utf-8', 'replace')
        except Exception:
            txt = ''
        return Resposta(e.code, e.headers.get('Content-Type') if e.headers else '', txt)
    except (urllib.error.URLError, socket.timeout, ConnectionError) as e:
        raise ApiError(f"{fonte}: falha de rede em {url.split('?')[0]}: {getattr(e, 'reason', e)}")
