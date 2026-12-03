.PHONY: run test
run:
	docker build -t portfolio-os:local .
	docker run --rm -v "$(CURDIR)/artifacts:/app/artifacts" portfolio-os:local

test:
	PYTHONPATH=src python -m unittest discover -s tests -v

