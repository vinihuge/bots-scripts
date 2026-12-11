# Motor PCP Versal (steps EVA + tapete de banheiro)

Motor determinístico: lê snapshots (UpSeller + WTW), aplica as regras do `config/pcp-versal.toml` e gera a mesma
saída da run semanal (PDFs/HTML da run, ordem de produção, envios FBA/Shopee Full/ML Full, tapete; CSVs e JSON).
Mudança de regra = mudança no TOML, não no código. Só Python 3 (stdlib; ≥ 3.8, testado em 3.9 e 3.13) + Chrome/Chromium para os PDFs.

## Rodar

```bash
cd /workspace/versal/pcp-engine            # ou onde o repo estiver

# offline (pasta de entrada salva)
python3 pcp.py run --inputs inputs/2026-12-09              # -> runs/2026-12-09/
python3 pcp.py run --inputs inputs/2026-12-09 --no-pdf     # só HTML/CSV/JSON
python3 pcp.py run --inputs inputs/2026-12-09 --set calendario.capacidade_dia='{"2026-12-24"=300}'   # override pontual

# online (lê UpSeller + WTW agora, grava inputs/AAAA-MM-DD-HHMM/ e calcula)
python3 pcp.py run --online --coleta 2026-12-18 --manifest-base inputs/<pasta-anterior>
python3 pcp.py fetch --coleta 2026-12-18 --manifest-base inputs/<pasta-anterior>            # só coleta
python3 pcp.py run --online --so upseller --coleta 2026-12-18 --manifest-base inputs/<pasta> # WTW copiado da base

# regressão
python3 pcp.py check   # regressão 09/12 + testes do modo online (= make check); exit 0 ok, 20 diferença
```

`--manifest-base` traz as coletas combinadas (`[[coletas_combinadas]]`), a leitura anterior do UpSeller (coluna
de comparação do tapete) e a análise de FBA zerados. Antes da run, confira/edite as coletas combinadas no
`manifest.toml` da pasta nova se houve separação nova na fábrica.

## Códigos de saída

| código | significado | o que fazer |
|---|---|---|
| 0 | run FINAL gerada | enviar |
| 1 | erro inesperado (bug) | ver stderr |
| 2 | argumento/config/arquivo inválido | corrigir |
| 3 | arquivos gerados, run **PROVISÓRIA** (`status.json → provisoria_motivos`) | resolver o motivo ou enviar marcada como provisória |
| 10 | **sessão do UpSeller expirada/ausente** | relogar no UpSeller, atualizar a sessão, rodar de novo |
| 11 | login/token WTW inválido | renovar token/credencial |
| 12 | falha de rede/API (não é sessão) | tentar de novo |
| 13 | cálculo OK, mas o Chrome não gerou os PDFs | ver `PCP_CHROME` |
| 20 | `check`: saída diferente da referência | não usar; ver diffs |

Coleta online que falha deixa a pasta parcial como `inputs/<nome>-falhou/`.

## Variáveis de ambiente (nenhum segredo no código ou no config; nada disso é impresso)

| variável | uso |
|---|---|
| `PCP_UPSELLER_COOKIE`, `PCP_UPSELLER_DEVICEID` | sessão do UpSeller (cabeçalho Cookie inteiro + deviceid) |
| `PCP_UPSELLER_SESSION_FILE` | alternativa: JSON `{"cookie": "...", "deviceid": "..."}` |
| `PCP_WTW_ID_TOKEN` ou `PCP_WTW_TOKEN_FILE` | IdToken Cognito da WTW |
| `PCP_WTW_USERNAME`, `PCP_WTW_PASSWORD` | alternativa: login SRP (precisa `online.wtw.cognito_client_id` ou `PCP_WTW_CLIENT_ID`) |
| `PCP_WTW_CONN_AMAZON_VERSAL`, `_AMAZON_HAMBURGO`, `_SHOPEE_VERSAL`, `_ML_VERSAL`, `_ML_HAMBURGO` | connectionId de cada loja na WTW (ou no TOML) |
| `PCP_WTW_AMAZON_BASE`, `PCP_WTW_SHOPEE_BASE`, `PCP_WTW_MERCADOLIBRE_BASE` | override das bases da API |
| `PCP_UPSELLER_BASE_URL` | override da base do UpSeller (testes) |
| `PCP_CHROME` | caminho do Chrome/Chromium para PDF |
| `PCP_AGORA` | fixa o relógio da coleta (só testes/reprodução) |

## Pasta de entrada (bundle)

`manifest.toml` (`[run]` id/data/coleta_marketplace, `[snapshots]` horários, `[[coletas_combinadas]]`) +
`upseller_wsku.json`, `upseller_saida_manual.json`, `upseller_wsku_anterior.json` (opcional),
`wtw_fba_cobertura.csv`, `wtw_fba_zerados.csv`, `wtw_shopee_full_estoque.json`, `wtw_ml.json`, `wtw_vendas_30d.json`.
Formatos no topo de `pcp_engine/bundle.py`. A run grava `status.json` com totais, motivos de PROVISÓRIA, avisos,
horários e sha256 de cada entrada + versão do config e commit do motor.

## Regras → config

| regra | onde |
|---|---|
| 1 Shopee Full base = max(1,5 × vendedor; Full + vendedor), inclui Full zerado, em steps | `[shopee_full] fator_vendedor, incluir_full_zerado` |
| 2 FBA crítico < 45 d repõe até 60 d, produção até a véspera, mesmo abaixo do pulmão | `[fba] critico_dias, alvo_critico_dias`; `[envio] producao_ate, producao_extra_para_criticos` |
| 3 datas reais e capacidade por dia (650 → 600) | `[calendario] capacidade, capacidade_dia, feriados, dias_uteis` |
| 4 Saída Manual obrigatória; abate coletas não baixadas; última OUT no PDF | `[saida_manual]` + `[[coletas_combinadas]]` no manifest |
| 5 snapshots no mesmo horário (impresso no PDF); capital pela Precificacao_Versal | `[snapshots]`; `[capital] fonte, planilha_id, planilha_csv` |
| 6 KIT-2 nunca vai para FBA (bloqueio duro) | `[fba] kits_bloqueados` |
| 7 tapete: média 30 d, alvo 7 d, nunca Full, pedido só SKU+qtd | `[tapete]` |
| 8 toda tabela de envio FBA tem ASIN | `[fba] coluna_asin_obrigatoria` (asserção no render) |

## Análise / lançamento do dia (PCP hoje)

```bash
./analise-hoje.sh          # analise.json + dashboard.html em runs/hoje-*/
python3 dashboard_hoje.py  # só HTML a partir da última analise.json
python3 lancar_par.py      # dry-run: PO Upseller + OP Odoo (recorte em config/recorte_producao.json)
python3 lancar_par.py --apply   # executa POST add-procure + mrp.production (sessão Upseller + Odoo no env)
```

Upseller escrita: `add_procure` / `cancel_procure` / `stop_procure` em `pcp_engine/online/upseller.py` (fornecedor Versal `2734`).
Se `add-procure` responder `Data_error`, o stderr traz o JSON tentado (`supplierId`, `warehouseId`, `detailsVOList` com `skuId` + `procureQty`).

## Online: fontes e o que ainda não foi verificado em produção

- **UpSeller (somente leitura)**: `POST /api/warehouse-sku/list` (My Warehouse, paginado) e `POST /api/warehouse-inout-list/out-list`
  (Saída Manual). Sessão expirada = HTTP 401/403, HTML no lugar de JSON, `code` 401/403/2001 ou msg de login → exit 10.
  Não verificado: `stockStatusList = []` trazer todos os SKUs; corpo da lista de saídas (`saida_manual_body`) e se ela
  traz os itens de cada OUT (se não trouxer, a Saída Manual não é gravada e a run sai PROVISÓRIA); textos de status
  (`saida_manual.status_baixa`). As respostas brutas ficam em `<pasta>/_bruto/upseller.json` para conferir.
- **WTW**: `POST /<amazon|shopee|mercadolibre>/query/run` com `connectionId` por loja, SQL em `config/wtw_queries.toml`.
  Transformações validadas com os dados de 07/12 (ver testes); hosts, connectionIds e o SQL não foram testados contra a API real.
- **Catálogo FBA** (`config/anuncios_fba.csv`): campos fixos dos anúncios (ASIN, FNSKU, produto, kit, SKU UpSeller). Anúncio
  novo na Amazon aparece como aviso até ser cadastrado aqui.
- **Precificacao_Versal**: cópia local `config/precificacao_base_produtos.csv` (aba Base Produtos, KIT 1). Atualizar
  exportando a aba de novo quando os custos mudarem.
