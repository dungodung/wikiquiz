VENV ?= .venv
PY := $(VENV)/bin/python

.PHONY: install dev test migrate db-upgrade

$(VENV):
	python3 -m venv $(VENV)

install: $(VENV)
	$(PY) -m pip install -r requirements-dev.txt

dev:
	DEV_LOGIN=1 FLASK_DEBUG=1 $(VENV)/bin/flask --app wsgi db upgrade
	DEV_LOGIN=1 FLASK_DEBUG=1 $(PY) -m wikiquiz

test:
	$(VENV)/bin/pytest -v

migrate:
	$(VENV)/bin/flask --app wsgi db migrate -m "$(m)"

db-upgrade:
	$(VENV)/bin/flask --app wsgi db upgrade
