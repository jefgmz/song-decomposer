# Shortcuts. `make help` lists them.
.PHONY: help setup web app docker docker-light test eval docker-lock audit fuzz

help:
	@echo "make setup        installs Python (with Demucs) and builds the UI"
	@echo "make app          opens the native app at http://localhost:8000 (uses the Mac GPU; same ./data library as Docker)"
	@echo "make docker       runs the app in Docker (CPU)"
	@echo "make docker-light Docker without Demucs (lighter, DSP separation)"
	@echo "make test         fast tests"
	@echo "make fuzz         opens random damaged files for a minute"
	@echo "make eval         synthetic evaluation"

setup: web
	uv sync --locked --extra app --extra separation

web:
	cd web && npm ci --no-audit --no-fund && npm run build

app:
	uv run decomposer serve --data ./data

docker:
	docker compose up --build

docker-light:
	docker compose build --build-arg WITH_DEMUCS=0 && docker compose up

test:
	uv run pytest -q

eval:
	uv run decomposer eval synthetic

# Regenerates the exact (hashed) versions the Docker image installs.
LOCK = uv pip compile -q pyproject.toml docker/build.in -c docker/constraints.txt --python-version 3.11 \
  --python-platform aarch64-unknown-linux-gnu --extra-index-url https://download.pytorch.org/whl/cpu \
  --index-strategy unsafe-best-match --generate-hashes --no-header

docker-lock:
	$(LOCK) --extra app --extra separation -o docker/requirements.txt
	$(LOCK) --extra app -o docker/requirements-light.txt

# Known vulnerabilities in the dependencies.
audit:
	uv export -q --extra app --extra separation --no-hashes --no-emit-project > /tmp/sd-requirements.txt
	uvx pip-audit -r /tmp/sd-requirements.txt --no-deps --disable-pip
	uvx pip-audit -r docker/requirements.txt --no-deps --disable-pip
	cd web && npm audit

fuzz:
	uv run python tests/fuzz_decoders.py 60
