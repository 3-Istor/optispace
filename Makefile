.PHONY: install check migrate migration dev-as ai-key

# Agents run each command in a fresh shell, so use the venv's python directly.
PYTHON := $(if $(wildcard backend/.venv/bin/python),.venv/bin/python,python3)

install:
	cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
	cd frontend && npm install

check:
	cd backend && $(PYTHON) -m pytest -q
	cd frontend && npm test
	cd frontend && npm run build

migrate:
	docker compose run --rm migrate

migration:
	@test -n "$(name)" || { echo 'usage: make migration name="add email_verified"'; exit 1; }
	docker compose run --rm -e MIGRATION_NAME="$(name)" migrate \
		sh -c '/app/migrate && alembic revision --autogenerate -m "$$MIGRATION_NAME"'

# Local demo only: stores ANTHROPIC_API_KEY in the git-ignored .env, read by the backend settings.
ai-key:
	@umask 077; \
	trap 'stty echo 2>/dev/null' EXIT; trap 'exit 130' INT TERM; \
	printf 'Clé API Anthropic : '; stty -echo 2>/dev/null; read -r key; stty echo 2>/dev/null; echo; \
	test -n "$$key" || { echo 'Clé vide, rien écrit.'; exit 1; }; \
	{ grep -v '^ANTHROPIC_API_KEY=' .env 2>/dev/null; printf 'ANTHROPIC_API_KEY=%s\n' "$$key"; } > .env.tmp; \
	mv .env.tmp .env; chmod 600 .env; echo 'Clé enregistrée dans .env (git-ignoré). Redémarrez le backend pour la prendre en compte.'

# Demo profiles for local dev: fake token claims, no Keycloak. Shared SQLite in /tmp, so the tracked app.db stays untouched.
DEMO_fm-a      := {"sub":"demo-fm-a","email":"fm.demo-a@example.com","name":"FM Demo A","groups":["facility-managers"],"organization":["demo-a"]}
DEMO_employe-a := {"sub":"demo-employe-a","email":"employe.demo-a@example.com","name":"Employe Demo A","groups":[],"organization":["demo-a"]}
DEMO_fm-b      := {"sub":"demo-fm-b","email":"fm.demo-b@example.com","name":"FM Demo B","groups":["facility-managers"],"organization":["demo-b"]}
DEMO_employe-b := {"sub":"demo-employe-b","email":"employe.demo-b@example.com","name":"Employe Demo B","groups":[],"organization":["demo-b"]}
DEMO_staff     := {"sub":"demo-staff","email":"staff@example.com","name":"Staff OptiSpace","groups":["project-members"]}
# Staff who is also FM of demo-a: the sidebar switch toggles the OptiSpace and company views.
DEMO_staff-fm  := {"sub":"demo-staff-fm","email":"staff.fm@example.com","name":"Staff FM Demo","groups":["project-members","facility-managers"],"organization":["demo-a"]}

# Backend on :8081, where the vite dev proxy expects it; run `npm run dev` in frontend/ next to it.
dev-as:
	@test -n '$(DEMO_$(who))' || { echo 'usage: make dev-as who=fm-a|employe-a|fm-b|employe-b|staff|staff-fm'; exit 1; }
	cd backend && SQLITE_PATH=/tmp/optispace-demo.db $(PYTHON) -m alembic upgrade head && \
		SQLITE_PATH=/tmp/optispace-demo.db OIDC_ISSUER= DEV_FAKE_USER='$(DEMO_$(who))' $(PYTHON) -m uvicorn app.main:app --reload --port 8081
