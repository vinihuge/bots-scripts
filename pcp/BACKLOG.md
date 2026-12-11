# PCP BACKLOG
> Motor oficial: `bots-scripts/pcp/` (este repo). O `pcp-engine` do Hermes é espelho temporário; qualquer mudança vai aqui primeiro.
> Regras de cobertura: fábrica 20–30 d (ideal 25), Fulls 35–45 d (ideal 40), MP 20 d on-hand.
> Supplier Versal id=2734. Kit-2 (sufixo `-KIT-2`) nunca vai para FBA.

---

## 1 — Dashboard `#/estoque` com dados reais
**Status:** ✅ CONCLUÍDO 2026-12-11 (print conferido ao vivo com login ativo 18:37)

**Prova visual (screenshots 2026-12-11T18:37):**
- Upseller/Fábrica: 128 SKUs STEP, top STEP-30X30X10-TEXTURIZADO-AZUL 157un ✅
- Amazon Full → subtabs **Versal** (BLOCO-YOGA 23un) / **Hamburgo** (BLOCO-YOGA-BEGE 17un) ✅
- Mercado Livre Full → subtabs **Versal** (vazio) / **Hamburgo** (15 SKUs) ✅
- Shopee Full Versal: 455 SKUs · coletado 18:37:38 ✅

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
**Status:** ✅ CONCLUÍDO 2026-12-11 (re-validado após fix commit `9312bc9`)

**Bug corrigido:** O desconto de OPs Odoo usava string raw do `default_code` como chave, mas o motor WTW usa a tupla `(tam, fin, cor)` via `chave_sku()`. O sufixo `-KIT-1` não existia na chave WTW → lookup retornava 0 sempre. Corrigido: `mo_restante` agora é normalizado via `chave_sku()` antes do desconto.

**Prova (run 17:35):**
- STEP-30X30-TEXTURIZADO-PRETO (OP 22, 110un) → AUSENTE ✅
- STEP-60X28-TEXTURIZADO-PRETO-KIT-1 (OP 23, 280un) → AUSENTE ✅
- STEP-40X30-LISO-PRETO-KIT-1 (OP 24, 220un) → AUSENTE ✅
- STEP-60X28-TEXTURIZADO-PINK-KIT-1 (OP 25, 40un) → aparece com 120un ✅ CORRETO — necessidade bruta ~160un, OP desconta 40, restam 120 reais (cob=16.8d < 20d mín)
- Total proposto: 7 SKUs × 650/650

---

## 4 — Envios Full (35–45 d) com ASIN/anúncio
**Status:** ✅ CONCLUÍDO 2026-12-11 (re-validado após fix commit `10373e1`)

**Bug corrigido:** Shopee Full usava `model_sku|model_name` como chave de join entre vendas e estoque — mas as vendas retornam `item_sku` (SKU do anúncio Shopee) e o estoque retorna `model_sku` (SKU de produção). Os dois nunca casavam → venda_dia=0 para todos. Corrigido: join por `model_id` numérico, que é consistente nos dois endpoints.

**FBA esclarecido:** Não era bug de mapeamento. O join `(conta, seller_sku)` contra `anuncios_fba.csv['sku_fba']` estava correto — 100% hit rate. FBA mostra 0 envios porque cobertura atual ≥ 53d (acima do mín 35d). Token WTW expirado em runs anteriores causava falso zero.

**Prova (run 17:35):**
- Shopee Full: 12 envios (antes: 0) — fix do model_id funcionou ✅
- FBA Versal/Hamburgo: 0 envios — cobertura ≥ 53d, correto ✅
- ML Full Hamburgo: 2 envios (cob=0d) ✅

Shopee Full envios:
- STEP-60X28-LISO-PRETO-AZUL-KIT-2 · 18 steps
- STEP-60X28-LISO-LILAS-KIT-2 · 6 steps
- STEP-40X30-LISO-ROSA-KIT-1 · 12 steps
- STEP-40X30-LISO-PRETO-KIT-1 · 90 steps
- STEP-60X28-LISO-AZUL-KIT-2 · 78 steps
- STEP-60X28-LISO-LILAS-KIT-1 · 36 steps
- STEP-40X30-LISO-LILÁS-KIT-1 · 72 steps
- STEP-60X28-LISO-ROSA-KIT-2 · 12 steps
- STEP-40X30-LISO-CINZA-KIT-1 · 30 steps
- STEP-60X28-LISO-AZUL-KIT-1 · 12 steps (cob=27.7d)
- STEP-60X28-TEXTURIZADO-PRETO-KIT-1 · 36 steps
- STEP-60X28-TEXTURIZADO-VERMELHO-KIT-1 · 18 steps

---

## 5 — Necessidade de compra de matéria-prima (20 d em casa)
**Status:** ✅ CONCLUÍDO 2026-12-11 (confirmado — estoque real é zero)

**Item 5 não tinha bug de código.** A leitura via `stock.quant` no Odoo (location_id=5, WH/Estoque) está correta. Os 4 MPs EVA têm `qty_available=0.0` confirmado — `stock.quant` não tem nenhuma linha para eles em nenhuma localização. TATAME retorna corretamente 13.2un (qty=42.0, reserved=28.8).

**Odoo ao vivo (XML-RPC):**
| MP | id | qty_available | virtual_available | estoque_net |
|---|---|---|---|---|
| MP-EVA-PALITO-2Q | 75 | 0.0 | -208.5 | 0.0 |
| MP-EVA1039-7MM-PRETO | 74 | 0.0 | -204.0 | 0.0 |
| MP-EVA-CAPA-2Q | 85 | 0.0 | -99.4 | 0.0 |
| MP-TATAME1038-200X100-15MM | 90 | 42.0 | 13.2 | **13.2** |
| MP-EVA1039-10MM-PRETO | 84 | 0.0 | 0.0 | 0.0 |

**Prova (run 17:35):**
- MP-EVA-PALITO-2Q: need=1675.9 kg | est=0.0 | po=0.0 | furo=1675.9 | TACOSOLA ✅
- MP-EVA1039-7MM-PRETO: need=1642.1 m² | est=0.0 | po=0.0 | furo=1642.1 | TACOSOLA ✅
- MP-EVA-CAPA-2Q: need=800.1 kg | est=0.0 | po=0.0 | furo=800.1 | TACOSOLA ✅
- MP-TATAME: need=269.2un | est=13.2 | po=0.0 | furo=256.0 | TACOSOLA ✅
- MP-EVA1039-10MM-PRETO: need=12.2 m² | est=0.0 | po=0.0 | furo=12.2 | TACOSOLA ✅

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
