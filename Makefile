LOREGRAPH_ENV_FILE ?= .env
export LOREGRAPH_ENV_FILE

.PHONY: up explorer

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
