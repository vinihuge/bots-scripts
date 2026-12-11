"""Dashboard HTML a partir de analise.json mínimo."""

import os
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from pcp_engine.dashboard_hoje import render_html  # noqa: E402


class DashboardHoje(unittest.TestCase):
    def test_render_contem_tabelas(self):
        analise = dict(
            quando='2026-12-11T10:00:00-03:00',
            regras=dict(fabrica=[20, 25, 30], full=[35, 40, 45]),
            produzir_hoje=[
                dict(sku='STEP-X', tam='30x30', fin='liso', cor='preto', qtd=10, cob_hoje=18, motivo='teste')
            ],
            enviar_full_hoje=[],
            steps_programados=10,
            capacidade_hoje=650,
            documentos=dict(
                po_upseller=[dict(po='PO1', status='in_transit', supplier='Versal', restante=100, linhas=2)],
                op_odoo=[],
            ),
        )
        html_out = render_html(analise)
        self.assertIn('Produzir hoje', html_out)
        self.assertIn('PO Upseller abertos', html_out)
        self.assertIn('STEP-X', html_out)


if __name__ == '__main__':
    unittest.main()
