PY ?= python
PNPM ?= pnpm
API := apps/api
WEB := apps/web

.PHONY: install install-web dev dev-web seed test demo reset handoff

install:
	$(PY) -m pip install -r $(API)/requirements.txt

install-web:
	cd $(WEB) && $(PNPM) install

dev:
	cd $(API) && $(PY) -m uvicorn app.main:app --reload --port 8000

dev-web:
	cd $(WEB) && $(PNPM) dev

seed:
	cd $(API) && $(PY) -m app.seed --mode steady

test:
	cd $(API) && $(PY) -m pytest -q

demo:
	$(PY) scripts/preflight.py
	$(PY) scripts/demo_flow.py

reset:
	$(PY) -c "from pathlib import Path; [p.unlink() for p in Path('data').glob('app.db*')]"

handoff:
	$(PY) scripts/prepare_handoff.py
