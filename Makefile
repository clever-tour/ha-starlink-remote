# Starlink Remote - development entry points
SHELL := /usr/bin/env bash
.DEFAULT_GOAL := help
VENV := .venv
PY := $(VENV)/bin/python
PYTEST := $(PY) -m pytest

.PHONY: help install test cov lint fmt typecheck features pii features-check mock upload validate validate-docker secrets publish-check clean hooks deploy-local live-check live-states live-diagnostics live-features live-cookie live-reload live-test

help: ## Show this help
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

install: ## Create the venv and install dev dependencies
	uv sync

test: ## Run the full test suite
	$(PYTEST) -q

cov: ## Run the tests with coverage
	$(PYTEST) -q --cov=custom_components/starlink_remote --cov-report=term-missing

lint: ## Lint with ruff
	$(PY) -m ruff check custom_components tests devtools

fmt: ## Format and auto-fix with ruff
	$(PY) -m ruff check --fix custom_components tests devtools
	$(PY) -m ruff format custom_components tests devtools

typecheck: ## Type-check the integration
	$(PY) -m mypy custom_components/starlink_remote

live-check: ## Auth + entries on the test instance (token from the key vault)
	./scripts/live.sh status

live-states: ## Entities and values on the test instance
	./scripts/live.sh states

live-diagnostics: ## Download diagnostics and prove the cookie is redacted
	./scripts/live.sh diagnostics

live-cookie: ## Push the cookie stored in the key vault into the config flow
	./scripts/live.sh cookie

live-reload: ## Reload the integration entry on the test instance
	./scripts/live.sh reload

live-test: ## Run the live tests against the test instance
	HA_URL="$${HA_URL:-http://192.168.3.26:8123}" \
	HA_TOKEN="$$(NWKEYS_INSECURE=$${NWKEYS_INSECURE:-1} nw-keys get $${NW_KEY_NAME:?set NW_KEY_NAME})" \
	$(PYTEST) -q -m live

mock: ## Serve the mock Starlink cloud on :8787
	$(PY) -m devtools.starlink_mock --port 8787 --verbose

features: ## Regenerate FEATURES.md and the feature snapshot from the code
	$(PY) scripts/export_features.py --write

features-check: ## Fail when a feature changed without the snapshot being updated
	$(PY) scripts/export_features.py --check

live-features: ## Compare the test instance against the feature contract
	./scripts/live.sh features

deploy-local: ## Copy the binding into the test HA mount (history-safe)
	./scripts/deploy-local.sh

upload: ## Build release/ - the exact set of files uploaded to GitHub
	./scripts/build-upload.sh release

validate: ## Run the GitHub validators offline against release/
	./scripts/validate.sh release

validate-docker: ## Run the official hassfest + HACS action images locally
	./scripts/validate.sh release docker

secrets: ## Scan the tree, the package and the git history for credentials
	./scripts/check-secrets.sh

pii: ## Scan the tree and the package for personal data
	$(PY) devtools/validation/scan_pii.py .
	$(PY) devtools/validation/scan_pii.py release

publish-check: lint secrets pii test features-check upload validate ## Everything to run before a push
	@echo 'Ready to publish: release/ is the exact upload set.'

hooks: ## Install the git hooks: pre-push gate + keep release/ current
	printf '#!/usr/bin/env bash\nset -e\nmake -C "$$(git rev-parse --show-toplevel)" publish-check\n' > .git/hooks/pre-push
	chmod +x .git/hooks/pre-push
	for hook in post-commit post-merge post-checkout; do \
	  printf '#!/usr/bin/env bash\n# Keep release/ in step with the tree so it always shows the upload set.\n./scripts/build-upload.sh release >/dev/null 2>&1 || true\n' > .git/hooks/$$hook; \
	  chmod +x .git/hooks/$$hook; \
	done

clean: ## Remove caches and build output
	rm -rf .pytest_cache .ruff_cache .mypy_cache release/.tmp
	find . -name __pycache__ -prune -exec rm -rf {} +
