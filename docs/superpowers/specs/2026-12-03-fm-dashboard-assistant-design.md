# Tableau de bord FM refondu et assistant de questions — design

Maquette validée : https://claude.ai/artifact/BhGcA35d5BmCD1kB7UKjv9 (v2).
Tri du travail de Raphaël (PR #38 à #51) : https://claude.ai/artifact/ESKj6m5AWoiLqJgfQjFcb6.

## Intention

Le facility manager (FM) doit voir en un coup d'œil comment ses salles sont utilisées, et pouvoir poser
n'importe quelle question sur ces chiffres. Les chiffres sont déterministes : un algorithme les calcule,
sans IA, sans coût et sans délai. Seule l'interprétation d'une question libre demande l'IA.
C'est aussi le troisième cas d'usage IA évalué au cours « Architecture AI Driven » (agent à outils).

## Deux livraisons

1. **Tableau de bord par salle (algorithme).** Une PR, un ticket.
2. **Assistant de questions et onglet Conversations (IA).** Une PR, un ticket, après la 1 : il
   interroge les mêmes calculs.

## Objectifs

### Livraison 1 — tableau de bord

Page `frontend/src/pages/admin/Dashboard.jsx`, onglet « Vue d'ensemble », pour toute l'entreprise
(plus de sélecteur d'espace). Période : Aujourd'hui, 7 derniers jours (par défaut), 30 derniers jours.
Salles de réunion **et** bulles, avec leur type sur chaque ligne.

**Heures ouvrées par entreprise.** Tous les chiffres (tableau de bord, fiche salle, outils de l'assistant)
ne comptent que les heures ouvrées de l'entreprise : nouvelles colonnes de `org_settings`
(heure d'ouverture, heure de fermeture, jours ouvrés ; défaut 9 h–18 h, lundi–vendredi), réglables
dans la page Réglages du FM. Un jour non ouvré affiche « Jour non ouvré » au lieu de chiffres.
Le `GET /spaces/{id}/insights` existant passe aussi aux heures ouvrées, pour que ligne, fiche et
assistant donnent les mêmes chiffres.

**Les quatre durées.** Le cœur du tableau de bord est la répartition des minutes ouvrées de chaque salle :
- **occupé avec réservation** : présence pendant une réservation ;
- **occupé sans réservation** : présence hors de toute réservation ;
- **réservé sans personne** : réservation en cours, aucune présence mesurée, pas encore libérée ;
- **libéré** : après `absence_delay_min` sans personne, la réservation est libérée et le reste du créneau
  redevient réservable par les autres (`released_min` dans `insights.compute`).
Les minutes sans mesure (boîtier hors ligne) ne tombent dans aucune des quatre et sont montrées à part.

- **4 indicateurs** avec l'écart à la période précédente de même durée : les quatre durées ci-dessus
  (en heures, avec leur part des minutes réservées pour les trois qui en relèvent), et la fiabilité des
  mesures en sous-titre de l'en-tête. Mon choix : l'« occupation » en % n'est plus un indicateur à part. Pastille verte si l'écart est favorable,
  rouge sinon (plus de réservations sans personne = rouge ; plus de temps libéré = vert).
- **Synthèse** : paragraphe à trous rempli par le serveur (heures réservées et utilisées, occupation et son
  écart, réservations sans personne et la salle qui en a le plus, usage sans réservation, heure de pointe).
  Les écarts favorables en vert, les problèmes en rouge.
- **Recommandations** : règles déterministes (seuils) sur les mêmes chiffres, une ligne par salle concernée,
  puce rouge (problème), orange (à vérifier), verte (salle la mieux utilisée).
- **Comparaison des salles** : `.card.rows`, une ligne `.hl` par salle : barre empilée des quatre durées,
  nombre de réservations sans personne, part « occupé avec réservation / réservé » colorée
  (≥ 60 % vert, 45–59 % orange, < 45 % rouge).
  Un clic déplie la fiche : capacité, équipements, heures, état des mesures, graphique horaire.
- **En ce moment** et **À traiter** : inchangés, déplacés dans la colonne de droite.

### Livraison 2 — assistant

- Panneau « Poser une question » à droite de la synthèse : fil de conversation, champ, 3 suggestions,
  ligne discrète « N questions restantes dans cette conversation · réponses générées par IA, à vérifier ».
- **5 questions par conversation.** Au-delà, le champ propose « Nouvelle conversation ».
- Chaque réponse porte ses sources en pastilles (période interrogée, nombre de salles).
- Onglet **Conversations** : liste `.card.rows` des conversations du FM (première question, date,
  questions posées / 5) ; un clic rouvre le fil, et on peut continuer s'il reste des questions.
- **Visibilité** : une conversation n'est visible que par le FM qui l'a posée.
- **Conservation** : 90 jours, puis suppression.

## Non-objectifs (v1)

Gardés pour plus tard, pas abandonnés :

- **PDF du rapport** (bloc B4 de Raphaël). Conflits à régler avant : rendu synchrone dans la requête,
  octets du PDF en base dans un volume PostgreSQL de 1 Gi (`deploy/values-backend.yaml`), pas de durée
  de conservation.
- **Historique des rapports et décisions du FM** (B5). Conflits : stocke un résultat IA (la spec l'exclut
  aujourd'hui), PDF en BLOB sans purge, nom de l'auteur conservé, migration en collision avec `0006_calendar`.

Abandonnés : transport Groq, démo Windows, scripts de campagne d'évaluation, analyse d'une salle (B8),
reliquats Gemini, lockfile npm.

## Anti-objectifs

- Un chiffre affiché qui ne vient pas des mesures (l'IA n'invente rien : elle lit les outils).
- Un FM qui voit les chiffres ou les conversations d'une autre entreprise, ou d'un autre FM.
- Un appel IA à l'ouverture du tableau de bord : seule une question envoyée en déclenche.
- Un nom ou un e-mail d'employé envoyé au modèle par nos outils.

## Contraintes

- Règles d'`AGENTS.md` : couches routers / schemas / services / models, `DomainError`, `clock.now()`,
  `Depends(get_db)`, `require_fm`, pods sans état endormis la nuit (aucun timer serveur), migration
  compatible avec la release précédente, règles UI d'`app.css` (un niveau de cadre, `.card.rows`,
  rayons concentriques, 3 couleurs d'état + gris, mouvement `--t1..3`).
- Toute l'IA passe par la passerelle CNP via `services/ai.py` (`client()`), comme la recherche et la photo.
  Budget journalier de l'app : 100 000 tokens (`cnp-projects`, `registry/projects/iot.yaml`).
- L'entreprise vient toujours du jeton (`user.organization`), jamais d'un argument d'outil.
- La passerelle masque les secrets, pas les données personnelles : ce que le FM tape part chez Anthropic
  (API publique). Risque accepté ; nos outils n'envoient ni nom de personne ni e-mail.
- Migrations : prochaine révision `0007`, `down_revision = "0006"`.

## Approches considérées (assistant)

| | Approche | Verdict |
|---|---|---|
| **A** | Agent dans notre backend : boucle Messages API + outils lecture seule, bornée | **Choisie** : vrai agent (attendu au cours), droits, quota et tests restent dans l'app |
| B | Agent hébergé par le CMP (modèle « data-analyst ») + notre backend en serveur MCP | Écartée : identité du FM à propager jusqu'aux outils, page IA du CMP encore boguée, dépendance plateforme |
| C | Deux appels sans agent (extraction de période, puis réponse sur tous les chiffres) | Repli si le budget ne tient pas ; ne sait pas comparer deux périodes |

Pour le tableau de bord, la question « agent ou algorithme » a été tranchée : algorithme, car tout est
calculable et déterministe.

## Ce qui a été décidé

### Calcul (livraison 1, repris de Raphaël, bloc B1)

- Reprendre de `codex/room-decision-analysis` le calcul multi-salles (`services/reports.py` : `compute`,
  `aggregate`, `rates`) **sans** l'appel IA, `assist_summary`, `_period_summary` ni l'import Groq.
  Garder ses règles `_actions` / `RULES` comme source des recommandations.
- Ses garanties à conserver : entreprise prise du jeton, DST Paris, minutes inconnues jamais comptées
  comme vides, salles sans mesures fiables jamais classées sous-utilisées.
- Nouveau `GET /api/v1/insights/company?from=&to=` (`require_fm`) : indicateurs courants et précédents,
  une ligne par salle, phrases de synthèse, recommandations. La fiche salle réutilise
  `GET /spaces/{id}/insights` existant.
- Raphaël filtre `SpaceType.MEETING_ROOM` : retirer le filtre, ajouter le type ; ses règles ne comparent
  que des espaces de même type. Heures ouvrées : un masque de minutes dans `insights.compute`, alimenté
  par `org_settings`, plutôt que son `_report_metrics` (même résultat, moins de code) ; de son calcul on
  reprend le décalage calendaire de la période précédente, `reliable()` et les seuils `RULES`.
- Bornes : 31 jours pour le tableau de bord, 93 jours pour les outils de l'assistant, au plus 50 salles.
- Le calcul entreprise n'est pas relancé toutes les 60 s ; seul « En ce moment » l'est.

### Assistant (livraison 2)

- `POST /api/v1/ai/ask` (`require_fm`) `{conversation_id?, question}` → `{conversation_id, answer,
  sources, remaining}`. `GET /api/v1/ai/conversations` et `GET /api/v1/ai/conversations/{id}`
  filtrés par `organization` **et** auteur ; une conversation d'un autre renvoie 404.
- Boucle dans `services/assistant.py`, via `ai.client()` : `messages.create` avec outils, au plus
  **6 appels d'outils** par question, `max_tokens` borné, puis réponse texte.
- Outils (lecture seule, entreprise injectée par le serveur) :
  - `list_spaces()` : id, nom, type, capacité, étage, équipements ;
  - `company_insights(from, to)` : le calcul de la livraison 1, **allégé** : chiffres par salle et totaux,
    sans détail heure par heure (quelques milliers de tokens au plus) ;
  - `space_insights(space_id, from, to)` : `insights.compute`, après `booking.space_in(db, id, org)`,
    avec le profil horaire agrégé par heure de la journée (au plus 24 valeurs), sans liste de réservations.
- Prompt système : date du jour à Paris, périmètre (chiffres d'occupation de l'entreprise uniquement),
  refus poli hors sujet, « tout chiffre vient d'un résultat d'outil », dire quand les mesures manquent.
- Modèle : Haiku (`claude-haiku-5-5`) via un réglage `claude_assistant_model` ; Sonnet seulement si
  l'évaluation l'exige (modèles autorisés : Haiku et Sonnet).
- Contexte d'un tour suivant : les questions et réponses précédentes en texte, pas les résultats d'outils.
- Erreurs : celles de `ai.py` (`AI_BUDGET_SPENT` 429, `AI_UNAVAILABLE` 503, `AI_FAILED` 502) ;
  `CONVERSATION_FULL` 409 à la 6e question.
- **Quota par entreprise** : **20 questions par jour** (jour de Paris) et par entreprise,
  `429 ASSISTANT_LIMIT_REACHED`, compté sur `assistant_turn` (pas de table de quota) ; une question dont
  l'appel IA échoue n'est pas enregistrée, donc pas comptée. Le bloc B6 de Raphaël (bail, quota horaire)
  n'est pas repris. Raison : le budget de l'app est de 100 000 tokens/jour, partagé avec la recherche
  et la photo.
- **Stockage** : tables `assistant_conversation` (id, organization, user_id, created_at) et
  `assistant_turn` (conversation_id, position, question, answer, sources JSON, created_at).
  Ordre de grandeur : ~2 Ko par tour, 30 tours/h max par entreprise : négligeable dans 1 Gi.
- **Écran d'attente** : `RequestWait` de Raphaël (B7), réécrit sur l'`api.js` de main.

### Évaluation (cours)

Jeu de ~15 questions avec vérité terrain calculée en base de test (fixtures `conftest.py`) :
chiffres justes, refus hors périmètre, aucune donnée d'une autre entreprise, « je n'ai pas de mesures »
quand c'est le cas. Tests unitaires avec un faux client (aucun appel réel en CI) ; campagne réelle
lancée à la main : un test pytest marqué `live`, exclu de la CI, lancé en local avec `make ai-key` sur
les mêmes fixtures ; il écrit un tableau (taux par critère, tokens par question) repris dans iot-doc.

### Spec et docs

- iot-doc `software/specification_application.md` (pas encore sur `main` : PR iot-doc #2, #29, #31
  ouvertes) : remplacer « On ne stocke aucun résultat IA » par la règle des conversations (auteur seul,
  90 jours) ; décrire l'assistant et ses outils. `IA/specification_IA.md` (sur `main`) : ajouter le cas
  « question libre du FM » et son évaluation.
- Schéma d'architecture : la passerelle CNP y figure, avec ce qui la traverse par cas d'usage.

## Laissé au builder (mes choix, à corriger si besoin)

- **Purge des 90 jours** : pas de timer. Un `DELETE` des conversations expirées à chaque création de
  conversation, et un filtre `created_at > now − 90 j` à la lecture.
- **Vérification des chiffres** : contrôle dans l'évaluation (chaque nombre de la réponse figure dans un
  résultat d'outil ou dans la question) et ligne de log au runtime ; la réponse n'est pas bloquée.
- **Seuils de couleur** de l'occupation (60 / 45 %) en constantes, et seuils des règles repris de Raphaël.
- **Performance** : mesurer `GET /insights/company` sur 50 salles × 31 jours de fixtures pendant le plan ;
  au-delà de 2 s, une table d'agrégats journaliers fera l'objet d'un ticket à part.
- Découpage des fichiers, noms des schémas Pydantic, textes de l'interface au-delà de la maquette.
