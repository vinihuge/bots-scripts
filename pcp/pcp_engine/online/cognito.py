"""Login Cognito USER_SRP_AUTH só com stdlib (mesmo algoritmo do amazon-cognito-identity-js).

Usado só se não houver PCP_WTW_ID_TOKEN. Usuário/senha vêm de PCP_WTW_USERNAME / PCP_WTW_PASSWORD (nunca impressos).
"""
import base64
import datetime as dt
import hashlib
import hmac
import os

from ..errors import WtwAuthError
from .http import post_json

N_HEX = ('FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B139B22514A08798E3404DD'
         'EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED'
         'EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F'
         '83655D23DCA3AD961C62F356208552BB9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B'
         'E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF6955817183995497CEA956AE515D2261898FA0510'
         '15728E5A8AAAC42DAD33170D04507A33A85521ABDF1CBA64ECFB850458DBEF0A8AEA71575D060C7DB3970F85A6E1E4C7'
         'ABF5AE8CDB0933D71E8C94E04A25619DCEE3D2261AD2EE6BF12FFA06D98A0864D87602733EC86A64521F2B18177B200C'
         'BBE117577A615D6C770988C0BAD946E208E24FA074E5AB3143DB5BFCE0FD108E4B82D120A93AD2CAFFFFFFFFFFFFFFFF')
N = int(N_HEX, 16)
G = 2
DIAS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
MESES = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']


def pad_hex(v):
    h = v if isinstance(v, str) else format(v, 'x')
    if len(h) % 2:
        return '0' + h
    if h[0] in '89abcdefABCDEF':
        return '00' + h
    return h


def sha_hex(b):
    return hashlib.sha256(b).hexdigest().rjust(64, '0')


def hex_hash(h):
    return sha_hex(bytes.fromhex(h))


K = int(hex_hash('00' + N_HEX + '0' + '2'), 16)


def hkdf16(ikm, salt):
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    return hmac.new(prk, b'Caldera Derived Key\x01', hashlib.sha256).digest()[:16]


def chave_senha(pool_nome, user_id, senha, a, A, B, salt_hex):
    u = int(hex_hash(pad_hex(A) + pad_hex(B)), 16)
    if u == 0:
        raise WtwAuthError('Cognito: U = 0')
    up = sha_hex(f'{pool_nome}{user_id}:{senha}'.encode('utf-8'))
    x = int(hex_hash(pad_hex(salt_hex) + up), 16)
    S = pow(B - K * pow(G, x, N), a + u * x, N)
    return hkdf16(bytes.fromhex(pad_hex(S)), bytes.fromhex(pad_hex(format(u, 'x'))))


def carimbo(agora=None):
    t = agora or dt.datetime.now(dt.timezone.utc)
    return f"{DIAS[t.weekday()]} {MESES[t.month - 1]} {t.day} {t:%H:%M:%S} UTC {t.year}"


def assinatura(chave, pool_nome, user_id, secret_block_b64, ts):
    msg = pool_nome.encode() + user_id.encode() + base64.standard_b64decode(secret_block_b64) + ts.encode()
    return base64.standard_b64encode(hmac.new(chave, msg, hashlib.sha256).digest()).decode()


def _chamar(regiao, alvo, corpo, timeout):
    r = post_json(f'https://cognito-idp.{regiao}.amazonaws.com/', corpo,
                  {'X-Amz-Target': f'AWSCognitoIdentityProviderService.{alvo}', 'Content-Type': 'application/x-amz-json-1.1'},
                  timeout, 'Cognito')
    j = r.json if isinstance(r.json, dict) else {}
    if r.status >= 400:
        tipo = str(j.get('__type', '')).split('#')[-1]
        raise WtwAuthError(f'WTW: login Cognito recusado ({tipo or "HTTP " + str(r.status)}). Confira PCP_WTW_USERNAME/PCP_WTW_PASSWORD.')
    return j


def login_srp(pool_id, client_id, usuario, senha, timeout=30):
    regiao, pool_nome = pool_id.split('_', 1)
    a = int.from_bytes(os.urandom(128), 'big') % N
    A = pow(G, a, N)
    j = _chamar(regiao, 'InitiateAuth', {'AuthFlow': 'USER_SRP_AUTH', 'ClientId': client_id,
                                         'AuthParameters': {'USERNAME': usuario, 'SRP_A': format(A, 'x')}}, timeout)
    if j.get('ChallengeName') != 'PASSWORD_VERIFIER':
        raise WtwAuthError(f"WTW: desafio Cognito inesperado ({j.get('ChallengeName')})")
    p = j['ChallengeParameters']
    uid = p['USER_ID_FOR_SRP']
    chave = chave_senha(pool_nome, uid, senha, a, A, int(p['SRP_B'], 16), p['SALT'])
    ts = carimbo()
    j = _chamar(regiao, 'RespondToAuthChallenge', {
        'ChallengeName': 'PASSWORD_VERIFIER', 'ClientId': client_id,
        'ChallengeResponses': {'USERNAME': p.get('USERNAME', uid), 'TIMESTAMP': ts, 'PASSWORD_CLAIM_SECRET_BLOCK': p['SECRET_BLOCK'],
                               'PASSWORD_CLAIM_SIGNATURE': assinatura(chave, pool_nome, uid, p['SECRET_BLOCK'], ts)}}, timeout)
    res = j.get('AuthenticationResult') or {}
    if not res.get('IdToken'):
        raise WtwAuthError(f"WTW: login exige passo extra ({j.get('ChallengeName') or 'sem token'}); use PCP_WTW_ID_TOKEN")
    return res['IdToken']
