# Assistant de questions du FM — plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** le FM pose des questions libres sur les chiffres de son entreprise dans le tableau de bord ; un agent Claude à outils lecture seule y répond, et le FM retrouve ses conversations pendant 90 jours.

**Architecture:** `services/assistant.py` fait tourner la boucle Messages API (via `ai.client()`, donc la passerelle CNP) avec trois outils de `services/assistant_tools.py` qui appellent `company.compute` et `insights.compute` pour l'entreprise du jeton. Les tours sont stockés dans `assistant_conversation` / `assistant_turn`. Router `routers/ai.py`, panneau et onglet dans `Dashboard.jsx`.

**Tech Stack:** SDK `anthropic` (déjà installé), FastAPI, SQLAlchemy, Alembic, pytest ; React.

**Spec:** `docs/superpowers/specs/2026-12-03-fm-dashboard-assistant-design.md` (livraison 2). **Prérequis :** plan `2026-12-03-fm-dashboard.md` livré (`company.compute`, heures ouvrées).

## Global Constraints

- Tout appel IA passe par `ai.client()` (passerelle CNP ; clé locale seulement en dev). Aucune clé, aucun jeton, aucun prompt dans les logs.
- L'entreprise vient de `user.organization` ; aucun outil n'accepte d'argument d'organisation ; `space_id` passe par `booking.space_in(db, id, org)`.
- Modèle : réglage `claude_assistant_model = "claude-haiku-5-5"`.
- Au plus 6 appels d'outils par question ; `max_tokens` 1024 par appel.
- 5 questions par conversation (`409 CONVERSATION_FULL`) ; 20 questions par jour de Paris et par entreprise (`429 ASSISTANT_LIMIT_REACHED`), comptées sur les tours enregistrés ; une question en échec n'est ni enregistrée ni comptée.
- Erreurs passerelle : `429 AI_BUDGET_SPENT`, `503 AI_UNAVAILABLE`, `502 AI_FAILED` (mêmes codes qu'`ai.py`).
- Conversation visible par son seul auteur (organisation **et** `user_id`), sinon 404 `CONVERSATION_NOT_FOUND` ; conservée 90 jours.
- Résultats d'outils allégés : pas de détail heure par heure dans `company_insights`, au plus 24 valeurs dans `space_insights`, jamais de liste de réservations ni de nom de personne.
- Migration `0008`, `down_revision = "0007"`, additive.
- Aucun appel réel au modèle en CI : les tests remplacent `ai.client`.
- UI : maquette v3, `.card.rows` pour la liste des conversations, mention discrète « N questions restantes dans cette conversation · réponses générées par IA, à vérifier ».

## Review Focus

1. Le modèle demande un outil inconnu, ou un `space_id` d'une autre entreprise / mal formé : résultat d'outil `{"error": "..."}`, pas d'exception ni de fuite → test tâche 2.
2. Le modèle dépasse 6 appels d'outils : on force une réponse finale sans outils, pas de boucle infinie → test tâche 3.
3. Deux onglets envoient la 5e et la 6e question en même temps : jamais plus de 5 tours enregistrés → test tâche 3 (position unique en base).
4. Question vide ou de plus de 500 caractères : 422 → test tâche 4.
5. Réponse coupée (`stop_reason == "max_tokens"`) : `502 AI_FAILED`, rien d'enregistré → test tâche 3.

---

### Task 1: Tables des conversations

**Files:**
- Create: `backend/app/models/assistant.py`, `backend/migrations/versions/20261203_0008_assistant.py`
- Modify: `backend/app/models/__init__.py`
- Test: `backend/app/test_assistant.py` (créé ici, complété ensuite)

**Interfaces:**
- Produces: `AssistantConversation(id: UUID, organization: str, user_id: UUID → app_user.id ON DELETE CASCADE, created_at: aware UTC)` ; `AssistantTurn(id, conversation_id → CASCADE, position: int, question: str, answer: str, sources: JSON, created_at)`, unique `(conversation_id, position)`, index `assistant_conversation(organization, created_at)`.

- [ ] Test `test_turn_position_unique` : deux tours même `(conversation, position)` → `IntegrityError`. FAIL, puis modèles + migration, PASS. `test_migrations.py` reste vert. **Commit** `feat: assistant conversation tables`

### Task 2: Outils de l'assistant

**Files:**
- Create: `backend/app/services/assistant_tools.py`
- Test: `backend/app/test_assistant.py`

**Interfaces:**
- Consumes: `company.compute(db, org, frm, to, now, max_days=93)`, `insights.compute`, `booking.space_in`.
- Produces: `TOOLS: list[dict]` (définitions Messages API : `list_spaces` sans paramètre ; `company_insights` `{from_date, to_date}` dates ISO `YYYY-MM-DD` inclusives en heure de Paris ; `space_insights` `{space_id, from_date, to_date}`) et `run(db, organization: str, name: str, args: dict, now: datetime) -> dict`.

- [ ] **Tests** : `test_tool_list_spaces` (seuls les espaces actifs de l'entreprise ; clés `id, name, type, capacity, floor, equipment`) ; `test_tool_company_slim` (pas de clé `hourly` ni `no_shows` ; `json.dumps` < 8 000 caractères pour 20 espaces) ; `test_tool_space_other_org` (espace de B → `{"error": "SPACE_NOT_FOUND"}`) ; `test_tool_bad_args` (date invalide, `space_id` non UUID, outil inconnu → `{"error": ...}`) ; `test_tool_period_limit` (94 jours → `{"error": "INVALID_PERIOD"}`).
- [ ] **Implémentation** : dates Paris → `[from 00:00, to+1 00:00[` en UTC ; `DomainError` converti en `{"error": code}` ; `space_insights` renvoie `kpis` + profil par heure de la journée (somme sur la période, ≤ 24 entrées).
- [ ] PASS. **Commit** `feat: read-only tools for the FM assistant`

### Task 3: Boucle de l'agent

**Files:**
- Create: `backend/app/services/assistant.py`
- Modify: `backend/app/services/ai.py` (extraire la conversion d'erreurs de `ask` en `contextmanager gateway_errors()` réutilisé par `ask` et l'assistant), `backend/app/config.py` (`claude_assistant_model`)
- Test: `backend/app/test_assistant.py`

**Interfaces:**
- Produces: `ask(db, user: AppUser, conversation_id: UUID | None, question: str) -> dict` → `{"conversation_id", "answer", "sources", "remaining"}` ; `conversations(db, user) -> list` ; `conversation(db, user, id) -> dict`. Constantes `MAX_TURNS = 5`, `DAILY_LIMIT = 20`, `MAX_TOOL_CALLS = 6`, `KEEP_DAYS = 90`.

- [ ] **Tests** (faux client injecté par `monkeypatch.setattr(ai, "client", ...)` qui rejoue une liste de réponses) :
  - `test_ask_uses_tool_then_answers` : réponse `tool_use company_insights` puis texte → réponse enregistrée, `sources` = période + nombre d'espaces, `remaining == 4` ;
  - `test_ask_org_injected` : l'outil reçoit l'organisation du jeton même si `args` contient `organization` ;
  - `test_ask_tool_cap` : 7 `tool_use` d'affilée → le 7e appel est envoyé sans `tools` et sa réponse texte est retenue ;
  - `test_ask_conversation_full` : 6e question → 409 `CONVERSATION_FULL` ;
  - `test_ask_daily_limit` : 21e question du jour pour l'entreprise → 429 `ASSISTANT_LIMIT_REACHED` ; le lendemain (Paris) → OK ;
  - `test_ask_failure_not_saved` : `RateLimitError` → 429 `AI_BUDGET_SPENT`, aucun tour en base ; `stop_reason == "max_tokens"` → 502 `AI_FAILED` ;
  - `test_ask_history_text_only` : le 2e appel contient les questions/réponses précédentes, pas les `tool_result` ;
  - `test_purge_and_author` : conversation de 91 jours supprimée à la création d'une nouvelle ; conversation d'un autre FM → 404.
- [ ] **Implémentation** : prompt système en français (date du jour à Paris, heures ouvrées de l'entreprise, périmètre : chiffres d'occupation de l'entreprise ; refus poli hors sujet ; tout chiffre vient d'un outil ; dire quand les mesures manquent ; réponse courte, en français). Ligne de log `assistant numbers_unverified=<n>` quand des nombres de la réponse ne figurent ni dans les résultats d'outils ni dans la question (aucun contenu loggé). Enregistrement du tour après la réponse ; `IntegrityError` sur la position → 409 `CONVERSATION_FULL`.
- [ ] PASS. **Commit** `feat: FM assistant agent loop`

### Task 4: Routes

**Files:**
- Modify: `backend/app/routers/ai.py`, `backend/app/schemas/ai.py`
- Test: `backend/app/test_assistant.py`

- [ ] `POST /ai/ask` (`require_fm`, corps `AskIn {conversation_id: UUID | None, question: str 1–500}`), `GET /ai/conversations` (liste : `id`, `first_question`, `created_at`, `turns`), `GET /ai/conversations/{id}` (tours dans l'ordre). Tests : 403 pour un employé, 422 question vide / 501 caractères, listes filtrées par auteur. **Commit** `feat: FM assistant routes`

### Task 5: Panneau de questions et onglet Conversations

**Files:**
- Create: `frontend/src/ui/RequestWait.jsx` (repris de Raphaël, `origin/codex/room-decision-analysis`, textes généralisés)
- Modify: `frontend/src/pages/admin/Dashboard.jsx`, `frontend/src/api.js` (délai et annulation, réécrits sur la version de main), `frontend/src/messages.js`, `frontend/src/styles/app.css`

- [ ] Panneau à droite de la synthèse : fil (question à droite, réponse avec filet bleu et pastilles de sources), champ + Envoyer, 3 suggestions, mention discrète du reste ; à 0, bouton « Nouvelle conversation ». Attente : `RequestWait` (temps écoulé, « Arrêter d'attendre »). Onglet Conversations visible : `.card.rows`, un clic rouvre le fil dans le panneau. Messages d'erreur pour les codes de la Global Constraints. `make check` vert, vérification 1440 / 390 px. **Commit** `feat: FM assistant panel and conversations tab`

### Task 6: Évaluation

**Files:**
- Create: `backend/app/test_assistant_live.py`
- Modify: `backend/pytest.ini` ou `pyproject.toml` (marqueur `live`, exclu par défaut : `addopts = -m "not live"`), `AGENTS.md` (commande)

- [ ] 15 questions sur un jeu de fixtures dont la vérité est calculée par `company.compute` : chiffres exacts (8), comparaison de deux périodes (2), hors sujet refusé (2), mesures manquantes signalées (1), autre entreprise inaccessible (2). Critères vérifiés par code (nombres attendus présents, refus détecté par absence d'appel d'outil + mots-clés). Sortie : tableau Markdown (taux par critère, tokens moyens par question via `usage`) écrit dans `$TMPDIR`. Commande : `cd backend && .venv/bin/python -m pytest -m live app/test_assistant_live.py -s` (après `make ai-key`). **Commit** `test: live evaluation of the FM assistant`

### Task 7: Documentation (fin de session)

**Files (repo `3-Istor/iot-doc`, une PR liée aux deux tickets) :**
- `software/specification_application.md` (sur la branche de la PR ouverte qui le porte, ou nouvelle PR après fusion) : tableau de bord par espace, heures ouvrées, quatre durées, assistant, conversations (auteur seul, 90 jours) à la place de « On ne stocke aucun résultat IA ».
- `IA/specification_IA.md` : cas « question libre du FM », outils, garde-fous, évaluation et résultats de la tâche 6.
- Schéma d'architecture : passerelle CNP (rôle, ce qui la traverse par cas d'usage), mode clair uniquement.
- Rapport de session (`session/<membre>/<date>-<ticket>.md`).
- [ ] PR iot-doc ouverte et liée aux PR optispace ; tickets mis à jour.
