# The commands we really use. CI calls the same ones, so they cannot drift apart.
# "make" alone lists them.

# How many test processes. Each starts its own Postgres and several programs.
WORKERS ?= 3
ifdef POSTGRES_SERVER
# A named server is shared, and the spending-cap tests alone need half of its 100 connections.
WORKERS = 1
else
export REQUIRE_POSTGRES = 1
endif

# Settings of the two programs, outside the repository. Each refuses the other's secret, so two files.
CONTROL_ENV ?= $(HOME)/.config/llm-gateway/control.settings
GATEWAY_ENV ?= $(HOME)/.config/llm-gateway/gateway.settings
# The database user of the programs. It must not own the tables.
APP_USER ?= llm_gateway_app

.PHONY: help setup check check-backend check-page test test-page build migrate dev control gateway image scan cluster cluster-check cluster-update cluster-down

help: ## List the commands
	@awk -F ':.*## ' '/^[a-z-]+:.*## / {printf "  make %-14s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

setup: ## Install everything the project needs
	uv sync --locked
	cd frontend && pnpm install --frozen-lockfile

check: check-backend check-page ## Style, types and code problems

check-backend: ## The same, only for Python
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy backend experiments

check-page: ## The same, only for the web page
	cd frontend && pnpm check

test: ## All Python tests, also those that need Postgres
	uv run pytest -n $(WORKERS) --dist loadfile

test-page: build ## Tests of the web page, also in a real browser
	cd frontend && pnpm test
	REQUIRE_BROWSER=1 uv run pytest backend/tests/test_browser.py

build: ## Build the web page, which the control API serves
	cd frontend && pnpm build

migrate: ## Update the tables, prices and rights. Needs LLM_GATEWAY_DATABASE_URL of the owner
	uv run python -m backend.migrations.run upgrade head
	uv run python -m backend.migrations.run prices load
	uv run python -m backend.migrations.run rights $(APP_USER)

dev: ## Run both programs. Ctrl-C stops them
	@$(MAKE) -j2 control gateway

control: ## Run only the control API and the web page, on port 8001
	uv run --env-file "$(CONTROL_ENV)" uvicorn backend.control.app:app --port 8001

gateway: ## Run only the gateway, on port 8002
	uv run --env-file "$(GATEWAY_ENV)" uvicorn backend.gateway.app:app --port 8002

image: ## Build the container image of both programs
	docker build --file deploy/Dockerfile --target product --tag llm-gateway:dev .

scan: ## Look for known serious problems in that image. One without a repair does not count
	trivy image --exit-code 1 --severity HIGH,CRITICAL --ignore-unfixed --scanners vuln,secret llm-gateway:dev

cluster: ## Only on the development server: a test cluster, from nothing to a first answer
	./deploy/kind/up.sh

cluster-check: ## In that cluster: network rules, unsigned images, no shell
	./deploy/kind/check.sh

cluster-update: ## In that cluster: a good and a bad new version while calls arrive. About 6 minutes
	./deploy/kind/update.sh

cluster-down: ## Remove the test cluster
	kind delete cluster --name llm-gateway --kubeconfig "$(HOME)/.kube/kind-llm-gateway"
