"""Payloads procure Upseller (sem rede)."""

import json
import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from pcp_engine.config import load_toml  # noqa: E402
from pcp_engine.online import upseller as ups  # noqa: E402


class ProcurePayload(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = load_toml(os.path.join(RAIZ, 'config', 'pcp-versal.toml'))

    def test_add_procure_body_shape(self):
        linhas = [
            dict(sku_id='14820592228030893', qty=340, sku='STEP-40X30X10-LISO-PRETO-KIT-1'),
            dict(sku_id='999', qty=90, sku='STEP-30X30X10-TEXTURIZADO-PRETO'),
        ]
        body = ups.build_add_procure_body('2734', '14820592219175764', linhas)
        self.assertEqual(body['supplierId'], '2734')
        self.assertEqual(body['warehouseId'], '14820592219175764')
        self.assertEqual(len(body['detailsVOList']), 2)
        self.assertEqual(body['detailsVOList'][0], dict(skuId='14820592228030893', procureQty=340))
        self.assertEqual(
            json.dumps(body, sort_keys=True),
            json.dumps(
                {
                    'supplierId': '2734',
                    'warehouseId': '14820592219175764',
                    'detailsVOList': [
                        {'skuId': '14820592228030893', 'procureQty': 340},
                        {'skuId': '999', 'procureQty': 90},
                    ],
                },
                sort_keys=True,
            ),
        )

    def test_cancel_stop_body_int_id(self):
        self.assertEqual(ups.build_cancel_procure_body('42'), dict(id=42))
        self.assertEqual(ups.build_stop_procure_body(7), dict(id=7))

    def test_fingerprint_idempotencia(self):
        linhas = [
            dict(sku='A', sku_id='1', qty=10),
            dict(sku='B', sku_id='2', qty=20),
        ]
        po = dict(
            supplier='Versal Borracha',
            linhas=[dict(sku='B', sku_id='2', qty=20), dict(sku='A', sku_id='1', qty=10)],
        )
        hit = ups.encontrar_po_idempotente([po], linhas, supplier_id='2734')
        self.assertIs(hit, po)

    def test_recorte_json_bate_config(self):
        recorte = json.load(open(os.path.join(RAIZ, 'config', 'recorte_producao.json'), encoding='utf-8'))
        pc = self.cfg['online']['upseller']['procure']
        self.assertEqual(recorte['supplier_id'], pc['supplier_versal_id'])
        self.assertEqual(recorte['warehouse_id'], pc['warehouse_id'])
        self.assertEqual(len(recorte['linhas']), 3)


if __name__ == '__main__':
    unittest.main()
