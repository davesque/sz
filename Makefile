.DEFAULT_GOAL := help

.PHONY: help
help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

.PHONY: install
install: ## Install the project with dev dependencies
	uv sync --extra dev

.PHONY: test
test: ## Run the test suite with coverage
	uv run pytest

.PHONY: lint
lint: ## Check linting with ruff
	uv run ruff check .

.PHONY: format
format: ## Format code with ruff
	uv run ruff format .

.PHONY: typecheck
typecheck: ## Run static type checking with ty
	uv run ty check

.PHONY: check
check: lint typecheck test ## Run lint, typecheck, and tests

.PHONY: run
run: ## Run the CLI (pass args with ARGS="...")
	uv run sz $(ARGS)

.PHONY: clean
clean: ## Remove caches and build artifacts
	rm -rf .pytest_cache .ruff_cache .coverage htmlcov dist build *.egg-info
	find . -type d -name __pycache__ -exec rm -rf {} +
