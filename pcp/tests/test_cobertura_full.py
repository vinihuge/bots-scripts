"""Testes fixture-only para cobertura Full (sem WTW/RDS ao vivo)."""
from __future__ import annotations

import unittest

from pcp_engine import cobertura_full as CF
from pcp_engine import envio_full as EF
from pcp_engine.config import load_toml
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
CFG = load_toml(os.path.join(RAIZ, 'config', 'pcp-versal.toml'))


class CoberturaFull(unittest.TestCase):
    def test_atencao_cob_tot_maior_60(self):
        r = CF.montar_linha('FBA Versal', 'STEP-40X30-LISO-PRETO-KIT-1', 'B0X', 70, 0, 0, 1.0)
        self.assertGreater(r['cob_tot'], 60)
        self.assertTrue(r['atencao'])
        self.assertEqual(r['faixa'], 'atenção')

    def test_cob_999_sem_venda_com_estoque(self):
        r = CF.montar_linha('FBS Versal', 'STEP-30X30-LISO-AZUL-KIT-1', 'x', 50, 0, 0, 0)
        self.assertEqual(r['cob_tot'], 999)
        self.assertTrue(r['atencao'])
        self.assertEqual(r['faixa'], 'parado')
        self.assertEqual(r['excesso'], 50)

    def test_excesso_menos_45_vd(self):
        self.assertEqual(CF.excesso_steps(100, 1.0), 55.0)
        self.assertEqual(CF.excesso_steps(40, 1.0), 0.0)

    def test_shopee_kit_no_venda_dia(self):
        from pcp_engine.online import classificar as C

        sku = 'STEP-60X28X10-LISO-PRETO-KIT-2'
        kit, _ = C.kit_of(sku, '2 STEPS', '')
        vend_packs = 30
        vd = (vend_packs * kit) / 30.0
        self.assertEqual(vd, 2.0)
        stock = 10 * kit
        r = CF.montar_linha('FBS Omni', sku, 'anúncio', stock, 0, 0, vd)
        self.assertEqual(r['disp'], 20)

    def test_ml_nick_mapeado(self):
        lojas = CFG['ml_full']['lojas']
        self.assertIn('HAMBURGOSTORE', lojas)
        self.assertEqual(lojas['HAMBURGOSTORE'], 'Hamburgo')

    def test_ordenacao(self):
        a = CF.montar_linha('ML Full Versal', 'A', '', 10, 0, 0, 0.1)
        b = CF.montar_linha('ML Full Versal', 'B', '', 10, 0, 0, 0.2)
        out = CF.ordenar_linhas([a, b])
        self.assertEqual(out[0]['sku'], 'A')

    def test_rds_reserva_soma_no_tot(self):
        regs = [
            dict(loja='FBA Versal', sku='STEP-40X30-LISO-PRETO-KIT-1', status='separado', quantidade=6),
        ]
        res = CF.reserva_por_loja_sku(regs, 'FBA Versal')
        r = CF.montar_linha('FBA Versal', 'STEP-40X30-LISO-PRETO-KIT-1', 'x', 10, 5, res.get('STEP-40X30-LISO-PRETO-KIT-1', 0), 1.0)
        self.assertEqual(r['tot'], 21.0)

    def test_rds_get_fail_nao_aborta_montagem(self):
        """montar_analise segue com feeds vazios e reserva 0."""
        from analise_cobertura_full import montar_analise

        feeds = dict(cob_fba=[], shp_por_conta={}, shp_v_mid_por_conta={}, ml={}, avisos_wtw=[])
        por_loja, _ = montar_analise(CFG, feeds, None)
        self.assertEqual(len(por_loja), len(CF.LOJAS))
        self.assertEqual(por_loja['FBS Omni'], [])

    def test_chave_sku_exclui_defeito(self):
        self.assertIsNone(EF.chave_sku('STEP-DEFEITO-30X30', CFG))
        self.assertIsNotNone(EF.chave_sku('STEP-30X30X10-LISO-PRETO-KIT-1', CFG))


if __name__ == '__main__':
    unittest.main()