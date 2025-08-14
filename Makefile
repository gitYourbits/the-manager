PYTHON=python
MANAGE=$(PYTHON) backend/manage.py

.PHONY: dev migrate worker beat runserver

dev:
	docker-compose up --build

migrate:
	$(MANAGE) makemigrations
	$(MANAGE) migrate

worker:
	cd backend && celery -A manager_backend.celery_app worker -l info

beat:
	cd backend && celery -A manager_backend.celery_app beat -l info

runserver:
	$(MANAGE) runserver 0.0.0.0:8000

