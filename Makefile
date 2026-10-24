# Starlink Remote - development entry points
SHELL := /usr/bin/env bash
.DEFAULT_GOAL := help
VENV := .venv
PY := $(VENV)/bin/python
PYTEST := $(PY) -m pytest

.PHONY: help install test cov lint fmt typecheck mock upload validate validate-docker secrets publish-check clean hooks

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

mock: ## Serve the mock Starlink cloud on :8787
	$(PY) -m devtools.starlink_mock --port 8787 --verbose

upload: ## Build release/ - the exact set of files uploaded to GitHub
	./scripts/build-upload.sh release

validate: ## Run the GitHub validators offline against release/
	./scripts/validate.sh release

validate-docker: ## Run the official hassfest + HACS action images locally
	./scripts/validate.sh release docker

secrets: ## Scan the tree, the package and the git history for credentials
	./scripts/check-secrets.sh

publish-check: lint secrets test upload validate ## Everything to run before a push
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
