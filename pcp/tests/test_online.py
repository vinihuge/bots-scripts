"""Modo online contra servidores falsos locais (nada sai da máquina).

- sessão UpSeller expirada/ausente -> exit 10, sem vazar a sessão no output;
- token WTW recusado -> exit 11;
- coleta completa com relógio fixo em 07/12 19:00 reproduz os arquivos WTW do bundle de 09/12, e o cálculo
  com esses arquivos dá os números de aceite (FBA Versal 180, Hamburgo 168, Shopee Full 1146, ML 0).
"""
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
REF = os.path.join(RAIZ, 'inputs', '2026-12-09')
sys.path.insert(0, AQUI)
import fake_servers  # noqa: E402

COOKIE = 'SEGREDO-COOKIE-123'
TOKEN = 'SEGREDO-TOKEN-456'


def env_base(fake, **extra):
    e = {k: v for k, v in os.environ.items() if not k.startswith('PCP_')}
    e.update(PCP_UPSELLER_BASE_URL=fake.url, PCP_UPSELLER_COOKIE=COOKIE, PCP_UPSELLER_DEVICEID='dev-1',
             PCP_WTW_AMAZON_BASE=fake.url, PCP_WTW_SHOPEE_BASE=fake.url, PCP_WTW_MERCADOLIBRE_BASE=fake.url,
             PCP_WTW_ID_TOKEN=TOKEN, PCP_WTW_CONN_AMAZON_VERSAL='fake:Versal', PCP_WTW_CONN_AMAZON_HAMBURGO='fake:Hamburgo',
             PCP_WTW_CONN_SHOPEE_VERSAL='fake:Versal', PCP_WTW_CONN_ML_VERSAL='fake:Versal', PCP_WTW_CONN_ML_HAMBURGO='fake:Hamburgo')
    e.update(extra)
    return e


def pcp(args, env):
    return subprocess.run([sys.executable, os.path.join(RAIZ, 'pcp.py')] + args, env=env, capture_output=True, text=True, timeout=300)


class Online(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dados = fake_servers.carregar(REF)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='pcp-online-')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_online(self, fake, **extra):
        return pcp(['run', '--online', '--coleta', '2026-12-18', '--manifest-base', REF, '--inputs-dir', self.tmp,
                    '--out', os.path.join(self.tmp, 'out'), '--no-pdf'], env_base(fake, **extra))

    def test_upseller_sessao_expirada_exit_10(self):
        for modo in ('expirada', 'html'):
            fake = fake_servers.Fake(self.dados, modo_upseller=modo)
            try:
                r = self._run_online(fake)
            finally:
                fake.fechar()
            self.assertEqual(r.returncode, 10, r.stderr)
            self.assertIn('sessão expirada', r.stderr)
            self.assertNotIn(COOKIE, r.stdout + r.stderr)
            self.assertFalse(any('query/run' in p for _, p in fake.chamadas), 'não deve chamar a WTW depois da sessão expirada')

    def test_upseller_sem_sessao_exit_10(self):
        fake = fake_servers.Fake(self.dados)
        try:
            r = self._run_online(fake, PCP_UPSELLER_COOKIE='')
        finally:
            fake.fechar()
        self.assertEqual(r.returncode, 10, r.stderr)
        self.assertEqual(fake.chamadas, [])

    def test_wtw_token_recusado_exit_11(self):
        fake = fake_servers.Fake(self.dados, modo_wtw='401')
        try:
            r = self._run_online(fake)
        finally:
            fake.fechar()
        self.assertEqual(r.returncode, 11, r.stderr)
        self.assertNotIn(TOKEN, r.stdout + r.stderr)

    def test_somente_leitura(self):
        fake = fake_servers.Fake(self.dados)
        try:
            self._run_online(fake, PCP_AGORA='2026-12-09T14:45:00-03:00')
        finally:
            fake.fechar()
        ups = [p for _, p in fake.chamadas if p.startswith('/api/')]
        self.assertTrue(ups)
        self.assertEqual(set(ups), {'/api/warehouse-sku/list', '/api/warehouse-inout-list/out-list'})

    def test_coleta_reproduz_bundle_wtw_de_07_12(self):
        fake = fake_servers.Fake(self.dados)
        try:
            r = pcp(['fetch', '--coleta', '2026-12-18', '--manifest-base', REF, '--inputs-dir', self.tmp],
                    env_base(fake, PCP_AGORA='2026-12-07T19:00:00-03:00'))
        finally:
            fake.fechar()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn(TOKEN, r.stdout + r.stderr)
        self.assertNotIn(COOKIE, r.stdout + r.stderr)
        novo = os.path.join(self.tmp, '2026-12-07-1900')
        # vendas Shopee Versal + ML: mesmas linhas (multiconjunto) que o bundle de referência
        ks = ('plataforma', 'conta', 'canal', 'sku', 'variacao', 'kit', 'steps', 'tamanho', 'acabamento', 'cores', 'defeito', 'incluido')
        chave = lambda r: tuple(r[k] for k in ks)
        uso = lambda r: r['plataforma'] == 'Mercado Livre' or (r['plataforma'] == 'Shopee' and r['conta'] == 'Versal')
        a = sorted(chave(r) for r in json.load(open(f'{REF}/wtw_vendas_30d.json'))['rows'] if uso(r))
        b = sorted(chave(r) for r in json.load(open(f'{novo}/wtw_vendas_30d.json'))['rows'])
        self.assertEqual(a, b)
        # ML: vendas q30 idênticas
        ra, rb = json.load(open(f'{REF}/wtw_ml.json'))['lojas'], json.load(open(f'{novo}/wtw_ml.json'))['lojas']
        for loja in ra:
            ordem = lambda xs: sorted((x['sku'], x['item_id'], x['q30']) for x in xs)
            self.assertEqual(ordem(ra[loja]['sales']), ordem(rb[loja]['sales']), loja)
        # FBA: 137 de 138 anúncios idênticos; 1 difere em 1 pack de venda (pedido na borda da janela)
        ca = list(csv.DictReader(open(f'{REF}/wtw_fba_cobertura.csv', encoding='utf-8-sig'), delimiter=';'))
        cb = list(csv.DictReader(open(f'{novo}/wtw_fba_cobertura.csv', encoding='utf-8-sig'), delimiter=';'))
        campos = ['fba_disponivel_steps', 'fba_a_caminho_steps', 'fba_reservado_steps', 'venda_fba_30d_packs', 'dias_cobertura_fba', 'faixa', 'necessidade_90d_steps']
        dif = {(x['conta'], x['sku_fba']) for x, y in zip(ca, cb) for c in campos if x[c] != y[c]}
        self.assertEqual(dif, {('Versal', 'STEP-EVA-LISO-AZUL-60X28-K1')})
        # cálculo: bundle de 09/12 com os arquivos WTW coletados agora -> mesmos números de aceite
        mix = os.path.join(self.tmp, 'mix')
        shutil.copytree(REF, mix)
        for f in ('wtw_fba_cobertura.csv', 'wtw_fba_zerados.csv', 'wtw_shopee_full_estoque.json', 'wtw_ml.json', 'wtw_vendas_30d.json'):
            shutil.copy(os.path.join(novo, f), os.path.join(mix, f))
        out = os.path.join(self.tmp, 'out-mix')
        r = pcp(['run', '--inputs', mix, '--out', out, '--no-pdf'], env_base(fake))
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)  # PROVISÓRIA: WTW 07/12 x UpSeller 09/12, como a referência
        t = json.load(open(os.path.join(out, 'status.json')))['totais']
        self.assertEqual((t['fba']['Versal'], t['fba']['Hamburgo'], t['shopee_full'], t['ml_full']), (180, 168, 1146, 0))
        ref_env = open(os.path.join(RAIZ, 'reference', '2026-12-09-teste', 'envios-teste.csv'), encoding='utf-8-sig').read()
        self.assertEqual(open(os.path.join(out, 'envios.csv'), encoding='utf-8-sig').read(), ref_env)


if __name__ == '__main__':
    unittest.main()
