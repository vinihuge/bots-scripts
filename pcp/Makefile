PY ?= python3

.PHONY: check check-pdf test run-exemplo
check:            ## regressão 09/12 + testes do modo online (servidores falsos locais)
	$(PY) pcp.py check

check-pdf:        ## idem, gerando também os PDFs (precisa de Chrome/Chromium)
	$(PY) pcp.py check --pdf

test:
	$(PY) -W ignore -m unittest discover -s tests -v

run-exemplo:      ## run offline do exemplo de 09/12 com PDFs -> runs/2026-12-09/
	$(PY) pcp.py run --inputs inputs/2026-12-09
