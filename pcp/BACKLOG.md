# PCP BACKLOG
> Motor oficial: `bots-scripts/pcp/` (este repo). O `pcp-engine` do Hermes é espelho temporário; qualquer mudança vai aqui primeiro.
> Regras de cobertura: fábrica 20–30 d (ideal 25), Fulls 35–45 d (ideal 40), MP 20 d on-hand.
> Supplier Versal id=2734. Kit-2 (sufixo `-KIT-2`) nunca vai para FBA.

---

## 1 — Dashboard `#/estoque` com dados reais
**Status:** ✅ CONCLUÍDO 2026-12-11

**Critério de pronto:**
- Aba Upseller/Fábrica: SKUs STEP com `quantidade > 0`, batendo com `/api/warehouse-sku/list` ao vivo (tolerância ±5%)
- Fulls (Amazon / Shopee / ML): cada um com subtab por conta (Versal / Hamburgo), `quantidade > 0` onde WTW reporta estoque
- Prova: `aws lambda invoke … /estoque/foto/upseller?prefixo=STEP` retorna `linhas_count ≥ 10` com `quantidade ≠ 0`
- CDN invalidado e conferido com `curl` ou screenshot

**Fonte de dados:**
- Upseller: `catalogo.estoque` via `finance_tenant.estoque_foto_catalogo(integer, text)` (migration 152 aplicada)
- Fulls: `finance_tenant.estoque_full_cache` populado pelo cron `wtw-gravar-full-estoque` (60 min)

---

## 2 — Par PO Upseller + OP Odoo lançado para produção de hoje
**Status:** ✅ CONCLUÍDO 2026-12-11

**Prova:**
- PO `PO21566810198` id=`14820592369362677` criada no Upseller, supplier Versal 2734, status=`to_purchase`
- 4 OPs Odoo WH/MO/00022-25 (ids 22-25) `state=confirmed`, campo `origin=PCP-2026-12-11 PO=PO21566810198`
- Cross-ref Upseller→Odoo: API `/procure/get-procure-detail` confirma 4 linhas (SKUs + qtds corretas); a API do Upseller não expõe endpoint de edição de `note`/`remark` — a referência cruzada fica somente no `origin` das OPs Odoo. Campo `note` na PO é `None` (sem endpoint de update disponível na API pública)

---

## 3 — Produção do dia lendo PO/OP abertas
**Status:** ✅ CONCLUÍDO 2026-12-11

**Critério de pronto:**
- `analise_hoje.py` desconta POs `in_transit`/`partial_received` e OPs Odoo `confirmed`/`progress` antes de propor nova produção
- Respeitando cap diário 650 un e faixa 20–30 d de cobertura
- Saída: JSON com `produzir_hoje[]`, `ja_em_andamento[]`, `nao_necessario[]`

---

## 4 — Envios Full (35–45 d) com ASIN/anúncio
**Status:** ✅ CONCLUÍDO 2026-12-11

**Critério de pronto:**
- Para cada marketplace/conta: calcula delta até 40 d de cobertura
- Coluna ASIN populada a partir de `catalogo.anuncios` (marketplace_id do Upseller)
- Kit-2 (sufixo `-KIT-2`) excluído de FBA (Amazon)
- Saída: lista `enviar_hoje[]` com `sku`, `asin`, `conta`, `marketplace`, `qty`
- **Gate obrigatório para executar OUT/STA** (apenas cálculo é autônomo)

---

## 5 — Necessidade de compra de matéria-prima (20 d em casa)
**Status:** ✅ CONCLUÍDO 2026-12-11

**Critério de pronto:**
- Explode BOM das OPs abertas + previsão 20 d de consumo
- Desconta estoque on-hand Odoo + POs de fornecedor abertos
- Saída: `mp_necessidade[]` com `codigo`, `nome`, `gap`, `fornecedor_sugerido`
- Abre `purchase.order` draft no Odoo para o gap — **requer OK do Vinícius antes de confirmar**

---

## CONCLUÍDOS

*(itens movidos aqui quando o critério de pronto for verificado ao vivo)*

---

## REGRAS DO MOTOR

```toml
# pcp-versal.toml — extraído aqui para referência rápida
[cobertura]
fabrica_min  = 20   # dias
fabrica_max  = 30
fabrica_ideal = 25
full_min     = 35
full_max     = 45
full_ideal   = 40
mp_min       = 20

[producao]
cap_diario   = 650

[supplier]
nome = "Versal"
id   = 2734

[regras]
kit2_bloqueio_fba = true   # sufixo -KIT-2 nunca vai para FBA Amazon
```
