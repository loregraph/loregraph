LOREGRAPH_ENV_FILE ?= .env
export LOREGRAPH_ENV_FILE

.PHONY: up explorer demo demo-recall demo-stop demo-reset

up: $(LOREGRAPH_ENV_FILE)
	uv sync --locked
	docker compose --env-file "$(LOREGRAPH_ENV_FILE)" up -d --wait neo4j
	uv run --locked loregraph schema init
	uv run --locked loregraph doctor

.env:
	umask 077 && cp .env.example .env

explorer:
	npm --prefix web/explorer ci
	npm --prefix web/explorer run build
	uv run --locked --extra web loregraph explorer

DEMO_PORT ?= 8510
DEMO_COMPOSE = DEMO_PORT="$(DEMO_PORT)" docker compose --env-file /dev/null -p loregraph-checkout-demo -f examples/checkout/compose.yaml

demo:
	$(DEMO_COMPOSE) up -d --build --wait
	@echo "Demo review queue: http://127.0.0.1:$(DEMO_PORT)/?view=review"

demo-recall:
	$(DEMO_COMPOSE) exec -T explorer python checkout_demo.py recall

demo-stop:
	$(DEMO_COMPOSE) down

demo-reset:
	$(DEMO_COMPOSE) down --volumes
