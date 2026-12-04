.PHONY: build run test benchmark
build:
	docker build -t portfolio-os:local .

run: build
	mkdir -p artifacts
	docker run --rm --network none -v "$(CURDIR)/artifacts:/app/artifacts" portfolio-os:local --strict-compliance

test:
	PYTHONPATH=src uv run --locked --no-install-project pytest -q

benchmark: run
	mkdir -p artifacts/stress
	docker run --rm --network none -v "$(CURDIR)/artifacts/stress:/app/artifacts" portfolio-os:local --scenario stress --strict-compliance
