.PHONY: up down logs test lint seed synthetic n8n-import tunnel

up:            ## build and start everything
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f api worker

test:          ## the whole suite, on fakes: no network, no keys
	cd backend && .venv/bin/python -m pytest -q

lint:
	cd backend && .venv/bin/ruff check app tests

seed:          ## demo users and data (runs by itself when the api container starts)
	docker compose exec api python -m app.seed

synthetic:     ## write the sample résumés, invoices and leads to data/synthetic
	cd backend && .venv/bin/python -m app.synthetic ../data/synthetic

n8n-import:    ## load the three workflows into the running n8n
	docker compose exec n8n n8n import:workflow --separate --input=/workflows

tunnel:        ## a public address for Twilio; put it in .env as PUBLIC_URL and restart the api
	ngrok http 8000
