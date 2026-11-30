# Démonstration locale Facility Manager

Ces scripts PowerShell démarrent OptiSpace sur Windows avec une base SQLite dédiée et un profil Facility Manager de démonstration. Les observations et réservations sont simulées. Le serveur et le frontend écoutent sur `127.0.0.1`, aux ports 5301 et 5300.

Depuis la racine du dépôt, préparer les dépendances une première fois.

```powershell
python -m venv backend/.venv
& ./backend/.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
npm.cmd --prefix frontend ci
```

Le fichier `frontend/package-lock.json` est versionné pour permettre cette installation reproductible. Utiliser le manifeste et le verrou du même ref. Les dépendances Python sont épinglées dans `backend/requirements.txt`.

Lancer la démonstration.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ./scripts/local-demo/Start-OptiSpace.ps1
```

La commande complète est nécessaire lorsque PowerShell utilise la politique `Restricted`, comme sur l'hôte vérifié. `-ExecutionPolicy Bypass` s'applique uniquement au processus lancé et ne modifie pas la politique Windows enregistrée. Le serveur doit rester actif pour que l'adresse locale réponde ; un lien vers `127.0.0.1` ne le démarre pas.

Ouvrir `http://127.0.0.1:5300/admin`. Le chargement initial prépare huit semaines terminées de données simulées. À chaque démarrage, le lanceur ajoute les jours ouvrés terminés depuis la dernière observation de chaque salle de démo, dans la limite des huit dernières semaines. Il conserve les données existantes et laisse intacte une journée contenant déjà une réservation. Les salles désactivées, supprimées ou réaffectées à une autre organisation ne sont pas alimentées. Il ne simule pas de capteur en direct : **Aujourd’hui** peut rester sans mesure et les boîtiers hors ligne.

Le tableau de bord propose **Générer la synthèse** pour une salle et **Générer le rapport** pour les salles et horaires choisis, avec téléchargement PDF. Choisir **7 jours** dans la synthèse permet de consulter les observations récentes de la démo. Sans mesure, la génération reste désactivée et l'écran explique pourquoi : un raccourci permet de passer d'aujourd'hui à 7 jours, puis de 7 à 30 jours. Si 30 jours restent vides, vérifier le boîtier ou choisir une autre salle. Aucun de ces changements de période n'appelle Groq.

`make check` inclut les tests de conservation et d'actualisation du jeu de démonstration. Sous Windows sans make, les lancer depuis `backend` avec `.venv/Scripts/python.exe -m pytest ../scripts/local-demo/test_seed_report_demo.py -p app.conftest -q`, en complément des tests backend et frontend. Ces tests locaux utilisent une base temporaire en mémoire ; ils ne font pas partie de l'image backend ni de sa CI.

Le lanceur utilise la clé Groq configurée par l’environnement ou les fichiers `.env` du backend. À défaut, une saisie masquée enregistre une clé chiffrée pour le compte Windows courant dans `.groq-key.xml`. Les démarrages suivants rechargent cette valeur. Le serveur doit être lancé depuis ce même compte Windows. Pour remplacer la clé enregistrée, exécuter le script de configuration.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ./scripts/local-demo/Set-OptiSpaceGroq.ps1
```

Les fichiers de données, journaux et clé chiffrée sont générés à côté des scripts et exclus de Git. Le lanceur annonce son URL lorsqu’il est prêt. Garder le terminal ouvert pendant l’essai. `Ctrl+C` arrête la démonstration.

## Variantes de test

Groq est utilisé automatiquement pour le rapport et la synthèse courte. `-ReportProvider groq` reste accepté pour les anciennes commandes ; `gemini` n'est plus une option. `-WithoutAI` désactive les appels IA (l'ancien alias `-WithoutGemini` reste accepté). `-AIADData` accepte ces options ; il reste incompatible avec `-ReferenceCases`, `-SmokeTest` et `-VerifyAIAD`.

- `-WithoutAI` utilise les calculs et les règles OptiSpace.
- `-ReferenceCases` charge le jeu simulé IOT-38 dans une base distincte.
- `-SmokeTest` vérifie le cas J-01 sur la route du tableau de bord, puis arrête les serveurs.
- `-VerifyAIAD` rejoue la recette dans une base temporaire à l'instant fixé au 20 novembre 2026 à 12 h UTC, puis s'arrête. Il appelle Groq pour le rapport et la synthèse courte ; ajouter `-WithoutAI` pour l'éviter. Les artefacts sont écrits dans `output/aiad/`.
- `-AIADData` ouvre la base `output/aiad/demo.sqlite3` issue de cette recette et préserve la base de démonstration habituelle. Régler les dates du rapport sur **23/10/2026–19/11/2026 inclus**, de 9 h à 18 h, lundi–vendredi, pour retrouver les chiffres documentés.

Les KPI sont calculés par OptiSpace. Dans le rapport, Groq rédige désormais une synthèse, les justifications des priorités et des étapes proposées lorsque la clé, les données et le fournisseur le permettent (IOT-88). La synthèse courte du tableau de bord conserve son ancien fonctionnement de sélection de constats.

### Lecture du rapport (IOT-87 / IOT-91)

Le tableau de bord ouvre **Analyse des espaces**. **Suivi des salles** conserve le suivi opérationnel et propose l’analyse de la salle choisie ; revenir à l’analyse des espaces conserve le rapport déjà généré. Les raccourcis **7 / 28 / 90 jours** règlent les dates terminées, et **Adapter les horaires** permet de changer les heures et les jours ouvrés. Ces commandes ne sollicitent pas l’IA.

Après une actualisation ou une génération manuelle, le résultat reçoit le focus. Les quatre KPI restent visibles au-dessus des onglets, avec leurs dénominateurs. Dans **Recommandations**, chaque ligne indique la salle, la priorité, un chiffre clé et la première étape proposée. **Détails** révèle le constat, la justification, les étapes complètes et le suivi. **Le regard de l’IA** donne accès à la synthèse complète et au point de vigilance. Les durées sont en heures/minutes et les pourcentages au format français, à partir des faits serveur.

À l’ouverture, les indicateurs des 28 derniers jours terminés se chargent sans appel IA ni PDF (`GET /api/v1/reports/usage`). **Actualiser** applique les filtres aux chiffres ; **Générer le rapport IA** prépare l’analyse et le PDF. **Périmètre et horaires** révèle les dates, les salles et la plage horaire. Un résultat ancien reste identifié par sa période jusqu’à l’actualisation.

L’ordre de lecture est **vue d’ensemble → Comparer les salles → Recommandations → Évolution**. La comparaison propose une recherche, des filtres d’équipement/capacité, un tri par réservation, occupation ou qualité des mesures, puis une fiche avec inventaire, mesures et courbe quotidienne. Les salles sans mesure fiable sont exclues du classement d’occupation ; les égalités sont signalées. Le classement des réservations utilise la durée initialement réservée dans le périmètre. Une présence binaire ne mesure pas le nombre de participants et un équipement n’explique pas à lui seul une préférence.

La couverture et les salles à vérifier restent visibles au-dessus des onglets. Le statut distingue une analyse effectivement obtenue des règles de secours. **Vérifier la génération Groq** indique le modèle, la réception, la durée, les jetons et l’identifiant de réponse lorsqu’ils sont fournis. La méthode et les limites restent accessibles à la demande. **Suivi des salles** ouvre 7 jours par défaut et permet de sélectionner une salle depuis ses tuiles, avec capacité et équipements.

**Modifier le périmètre** rouvre les filtres. Le rapport et son PDF restent disponibles pendant une modification ou après un échec de génération ; un avertissement explicite indique que les nouveaux filtres ne sont pas encore appliqués. Une période invalide désactive la génération. Les actions restent des propositions à examiner par le Facility Manager. Ouvrir un détail, changer d’onglet ou télécharger le PDF n’appelle pas l’IA.

La recette `verify_browser.py` couvre ce parcours, le repli, la couverture partielle, l’absence de mesures, la validation des dates, le PDF et le mobile. Pour préserver les preuves précédentes, utiliser `--output <nouveau-dossier>` contenant une copie du `demo.sqlite3` préparé. Les deux serveurs de recette utilisent les ports 5310/5311 et ne remplacent pas la démo 5300/5301.

### Analyse rédigée par IA (IOT-88)

Les appels IA utilisent exclusivement Groq. Les libellés indiquent **Analyse rédigée par l’IA · Groq**, **Étapes proposées par l’IA · Groq** et **Vérifier la génération Groq**.

Cette évolution dépasse le contrat initial qui limitait Gemini à un classement d’identifiants. Après un appel accepté, **Ce qu’il faut retenir**, le point de vigilance, **Pourquoi cette priorité**, **Étapes proposées par Groq** et **À vérifier ensuite** viennent du modèle. Les constats chiffrés et les indicateurs de suivi viennent toujours d’OptiSpace. L’écran et le PDF reprennent la même réponse, sans second appel pour le téléchargement.

L'intégration d'IOT-86 conserve ses protections : seuls les agrégats numériques, identifiants de salle/action, types d'action, période et horaires sont envoyés au fournisseur. Noms, équipements et preuves en texte libre restent côté serveur. La consigne `fm-analysis-8` relie chaque action à ses KPI par `room_id`, précise les dénominateurs et distingue une observation trop courte d'une couverture lacunaire. Le drapeau `sample_sufficient` envoyé au modèle signifie uniquement couverture et durée suffisantes : il ne certifie pas la précision du capteur. Elle demande des vérifications possibles avec l'historique existant, sans inférer le retard d'une personne ou proposer une modification des règles de réservation. Les avertissements de mesure restent affichés même si l'IA ne les sélectionne pas ; `facts_revision` identifie les faits indépendamment du texte et de l'heure de génération. Le classement de secours `fm-report-pilot-2` examine les écarts de réservation par durée observée, après les problèmes de couverture.

Le contrôle `fm-language-1` écarte certaines formulations connues hors périmètre : retard des personnes, données de badge ou journaux d'entrée, capteur supplémentaire, confusion entre durée et nombre de réservations, limitation des durées, réallocation vers d'autres espaces et affirmation de fiabilité matérielle à partir de la couverture. Ce filtre est conservateur, peut rejeter une formulation acceptable et ne vérifie pas toute la sémantique. Un rejet conserve le repli par règles ; aucun nouvel appel automatique n'est lancé. Les tests utilisent des réponses simulées distinctes des essais réels.

### Analyser une salle pour décider des vérifications

Dans « Suivi des salles », le bloc « Que faire pour cette salle ? » remplace la courte synthèse. Les constats et les pistes OptiSpace apparaissent sans appel IA. Par défaut, ils portent sur les jours ouvrés de 9 h à 18 h, en heure de Paris ; la période, les heures et les jours sont modifiables. La couverture sur ces horaires est distinguée de la couverture calendaire, nuits et week-ends compris. Les journées présentant les plus fortes durées réservées vides ou sans réservation sont indiquées pour cibler la relecture.

« Analyser cette salle » demande à Groq d'approfondir la première priorité : synthèse, justification, étapes d'investigation et vérification après le test. Les autres pistes OptiSpace restent dépliables. Le rapport complet peut toujours prioriser plusieurs actions. Les constats chiffrés et les indicateurs de suivi restent calculés par OptiSpace. Les propositions sont à valider par le FM ; elles ne modifient aucune réservation. Sans mesure ou sans piste éligible, l'appel est désactivé. Un échantillon trop court mais bien couvert invite à élargir la période, sans suggérer une panne du boîtier.

Les routes FM `GET` et `POST /api/v1/spaces/{id}/insights/analysis` prennent `from`, `to`, `start_hour`, `end_hour` et `weekdays_only`. Le GET calcule les faits sans quota de génération ; le POST partage le quota par entreprise du rapport complet. Aucun PDF ni historique n'est créé pour cette analyse de salle. Le rapport complet reste le parcours de conservation. Les cabines et l'historique des salles désactivées sont acceptés dans le périmètre de l'entreprise. L'ancienne route `/insights/summary` est conservée pour compatibilité.

Les tests `backend/app/test_room_analysis.py` couvrent notamment la distinction des deux couvertures, les droits et l'isolation des entreprises, les références IA invalides, le repli fournisseur, le quota et l'absence de modification des réservations. `frontend/src/pages/admin/Dashboard.test.js` vérifie les preuves, les étapes, les états sans mesure et le repli affichés.

Les huit scénarios pilotes d'IOT-86 restent rejouables :

```powershell
backend/.venv/Scripts/python.exe scripts/local-demo/evaluate_priorities.py --output output/priorities
```

Ajouter `--real-provider --repeats 1` uniquement pour demander des appels Groq réels. Les réponses et échecs sont enregistrés séparément ; les critères pilotes et la stabilité du classement ne valident pas l'utilité métier ni la justesse sémantique des textes. La clé est lue par `Settings`, comme pour la commande de recette Python.

Le modèle reçoit le périmètre, des agrégats associés à des identifiants techniques et des actions admissibles. Il retourne un JSON borné : synthèse, références, au plus trois priorités avec justification, une ou deux étapes et un contrôle proposé. Le serveur rejette les références inconnues, les doublons, les champs supplémentaires, les textes trop longs, les chiffres numériques dans la prose, le balisage et les liens. Ces contrôles de format ne prouvent pas la justesse sémantique de l’analyse : le Facility Manager doit relire les propositions, notamment les hypothèses et les causes possibles.

L’appel du rapport utilise `max_completion_tokens=2400` et un délai HTTPX de 30 secondes par phase réseau, sans nouvelle tentative automatique. La synthèse courte démarre avec 512 jetons et 12 secondes. Une sortie tronquée (`length`) ou un HTTP 400 `json_validate_failed` autorise une seule nouvelle tentative à 1024 jetons, avec le délai restant ; le schéma et les validations restent identiques. Aucun nouvel essai sur refus, erreur de clé, quota ou autre HTTP 400. Le délai HTTPX s’applique par phase réseau, pas comme une limite stricte de temps total. Les journaux ne conservent que le statut et un code autorisé, sans corps d’erreur fournisseur. La clé reste côté serveur, via `Settings`. Le modèle est configurable avec `GROQ_MODEL` (défaut `openai/gpt-oss-120b`).

Si Groq échoue, les textes IA sont absents et l’écran affiche **Analyse Groq non obtenue** avec les pistes des règles. Un rapport HTTP 200 signifie que les mesures/PDF sont disponibles, pas que l’analyse IA a réussi. Pour vérifier l’IA, contrôler `analysis` non nul, `summary.provider_status=ready`, `summary.generation`, et relire le contenu. Un test avec double ne prouve pas un appel réel. Le gain métier reste à évaluer avec un Facility Manager.

### PDF autonome pour le Facility Manager (IOT-92)

Après **Générer le rapport IA**, **Télécharger le PDF** fournit un document lisible sans le tableau de bord : synthèse et quatre KPI avec leurs dénominateurs, couverture des mesures, comparaison visuelle des salles, priorités avec constats/étapes/suivi, inventaire et mesures de chaque salle, puis évolution, définitions et traçabilité en annexes. Les dates, horaires Paris, source réelle/simulée/mixte et pagination sont imprimés.

Le temps réservé et la présence mesurée sont distincts. Les salles insuffisamment observées ne sont pas classées par occupation ; les trous des courbes ne valent pas zéro. Capacité et équipements viennent de l’inventaire, sans déduire le nombre de participants ou une cause de préférence. Les textes IA acceptés et les faits de l’instantané sont conservés. Le rendu et le téléchargement ne font aucun nouvel appel au fournisseur. En repli, la source des propositions reste explicitement les règles OptiSpace.

La mise en page s’applique aux nouveaux rapports. Un PDF déjà généré reste l’ancien instantané : générer un nouveau rapport pour obtenir cette présentation. Aucun envoi automatique par courriel n’est ajouté.

## Évaluation lisible des textes — IOT-93

`make check` vérifie maintenant les huit scénarios de priorité avec `--check` (échec du processus si un scénario des règles échoue), les régressions des scripts et les suites frontend, puis construit le frontend. Le build de l’image frontend exécute aussi ces suites. Les appels Groq réels restent séparés de ces vérifications reproductibles.

```powershell
& ./backend/.venv/Scripts/python.exe ./scripts/local-demo/evaluate_priorities.py --output output/priorities/check --check
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ./scripts/local-demo/Start-OptiSpace.ps1 -EvaluateAnalysis
```

La seconde commande charge la clé existante et teste six situations synthétiques distinctes des huit régressions ; cinq permettent un appel Groq et une vérifie l’absence de génération sans observation. Aucun serveur n’est lancé, aucune base de démonstration n’est modifiée. `-WithoutAI` évalue seulement les propositions des règles. `-EvaluationOutput <nouveau-dossier>` permet de choisir la destination ; une campagne existante n’est pas écrasée.

Le dossier contient `results.json` (faits, modèle, consigne, réponses, durées, alertes et échecs), `bilan.txt` lisible, et `reviews.json`. Pour chaque réponse, noter factualité, priorisation, utilité des étapes et respect des incertitudes : 0 insuffisant, 1 partiel, 2 satisfaisant. Renseigner l’évaluateur, le commentaire et `critical_error`. Les notes vides restent non évaluées ; une panne ne devient jamais un succès. Chaque annotation est liée à l’empreinte exacte de sa réponse.

```powershell
& ./backend/.venv/Scripts/python.exe ./scripts/local-demo/evaluate_analysis.py --review-results output/evaluation/essai/results.json --reviews output/evaluation/essai/reviews.json --output output/evaluation/essai-note
```

Ajouter `--compare <ancienne-campagne>/results.json` pour comparer deux campagnes sur les mêmes cas. Les alertes automatiques repèrent seulement quelques risques explicites (cause affirmée, économie garantie, blâme, étape irréversible) : leur absence n’est pas une preuve de vérité. Une notation de développement doit être identifiée comme telle ; elle ne remplace pas un essai indépendant avec un Facility Manager. Les critères restent ceux du prototype, sans changement des seuils métier.

Les tests backend utilisent des données isolées et des réponses fournisseur simulées ; leurs succès portent sur les attentes précises codées. Les cinq régressions de démo protègent l’historique et l’ajout sans doublons. Les tests frontend couvrent dates, graphiques, états de synthèse et comparaison ; ils ne constituent pas un parcours navigateur complet.

Les fixtures de rédaction vérifient aussi la cohérence des durées observées, occupées et réservées. Le jeu final corrige les profils simplifiés des premières campagnes exploratoires ; leur empreinte différente interdit une comparaison automatique. Les premières notes ne constituent pas une référence quantitative de gain. La campagne `IOT-93-consistent-live` est celle du jeu corrigé, à relire indépendamment.

## Configuration Groq

Ouvrir `scripts/local-demo/Configurer-Groq.cmd`, coller la clé dans la saisie masquée puis valider avec Entrée. Attendre **Clé Groq enregistrée. Le serveur peut maintenant la charger.** Le script appelle `Set-OptiSpaceGroq.ps1` et conserve la clé dans `.groq-key.xml`, chiffrée pour le compte Windows courant et exclue de Git. Aucun accès au compte ni partage de clé dans le chat n’est nécessaire.

Après avoir arrêté la démonstration précédente, lancer :

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ./scripts/local-demo/Start-OptiSpace.ps1 -ReportProvider groq
```

Ajouter `-AIADData` pour réutiliser le jeu figé. Le serveur lit `GROQ_API_KEY` et `GROQ_MODEL` via `Settings`, pour les deux fonctions IA. Le modèle par défaut est `openai/gpt-oss-120b`, hébergé par Groq. Les anciens réglages `GEMINI_API_KEY`, `GEMINI_MODEL` et `REPORT_AI_PROVIDER` sont ignorés, y compris dans un ancien `.env` ; ils ne bloquent pas le démarrage et ne configurent aucun appel. Une ancienne clé Gemini ne remplace jamais une clé Groq manquante. L'adaptateur `gemini.py` et son script de configuration ont été retirés ; les anciennes clés locales ne sont pas effacées.

Groq reçoit des agrégats minimisés, validés avec les mêmes contrôles métier. Le résultat expose `summary.provider=groq`, le modèle et la trace de la réponse acceptée. Les KPI et la mise en page du PDF sont calculés par OptiSpace ; la synthèse, les justifications et les étapes viennent de l’IA lorsque l’appel réussit. Groq utilise `max_completion_tokens=2400` et le même délai réseau de 30 secondes par phase.

**Générer la synthèse** et **Générer le rapport** passent tous deux par `services/groq.py`. La synthèse courte garde son contrat borné : sélection de constats et d’une recommandation admissibles, textes chiffrés construits par OptiSpace, couverture obligatoire si des mesures manquent. Les clés sont retirées de l’environnement avant le lancement du frontend.

## Mesurer les KPI et le PDF

Le calcul reprend la projection de quatre colonnes de Hugo (`bfba9d5`, PR #38) et la lecture par lots de 2 048 lignes de la PR #39. Les observations ne sont plus matérialisées en objets ORM. Les minutes de présence, absence et état inconnu sont regroupées en trois ensembles ; les créneaux sont classés par heure et les intersections du périmètre réutilisées pour chaque jour. Présence prioritaire, absence uniquement observée, dénominateurs, réservations effectives, horloge synchronisée et changements d'heure conservent leur sémantique.

Depuis la racine du dépôt, créer une **nouvelle** base réservée au benchmark :

```powershell
& ./backend/.venv/Scripts/python.exe ./scripts/local-demo/benchmark_report.py --database output/bench/fm.sqlite3 --seed --days 28 --rooms 10 --output output/bench/seed.json
& ./backend/.venv/Scripts/python.exe ./scripts/local-demo/benchmark_report.py --database output/bench/fm.sqlite3 --days 28 --rooms 10 --output output/bench/before.json
# Après le changement à comparer, dans un nouveau processus :
& ./backend/.venv/Scripts/python.exe ./scripts/local-demo/benchmark_report.py --database output/bench/fm.sqlite3 --days 28 --rooms 10 --compare output/bench/before.json --output output/bench/after.json
```

`--seed` refuse une base existante et génère des heartbeats toutes les 10 secondes de 7 h à 1 h, avec une réservation quotidienne par salle. Aucun accès au service IA : la clé est neutralisée dans le processus. Sans `--seed`, le script lit les données ; il ne les renouvelle pas. Il affiche les secondes de calcul, de rendu PDF et le pic mémoire du processus, écrit le rapport complet et son PDF, puis vérifie leur instantané JSON si `--compare` est fourni. Les PDF peuvent différer au niveau binaire à cause de leurs métadonnées ReportLab. `--kind dashboard` mesure la première salle ; `--profile` produit un fichier cProfile, dont les durées ne doivent pas être comparées à des exécutions sans profilage.

Les mesures sont locales et séquentielles sur SQLite, hors attente Groq et transport HTTP. Elles ne valident ni PostgreSQL, ni la mémoire du pod, ni des appels concurrents. Le scénario initial n'alimente pas la période précédente ; un benchmark comparatif doit l'alimenter séparément. La limite métier de 93 jours, les seuils pilotes, la disposition du dashboard et la configuration IA de staging restent à arbitrer avec le PO. Aucun changement de limite mémoire ou de déploiement n'est effectué par ce script.

## Recette AIAD à date fixe

### Attente et limites — IOT-95

L’écran indique le temps écoulé et propose **Arrêter d’attendre**, sans pourcentage fictif. Le dernier résultat reste disponible. Une requête ordinaire attend au plus 30 secondes ; les indicateurs du rapport 60 secondes, la synthèse 60 secondes et la génération complète 180 secondes, lecture de réponse comprise. Annuler ou atteindre ce délai arrête seulement l’attente navigateur : le serveur peut terminer, enregistrer le rapport et libérer son bail. **Actualiser l’historique** permet alors de le retrouver sans nouvelle génération ; ouvrir un ancien rapport interrompt aussi l’attente courante.

La migration additive `0007` conserve les baux et quotas par entreprise en base, partagés entre processus/pods. Une seule génération manuelle rapport/synthèse par entreprise ; 409 `GENERATION_BUSY` si elle est occupée. Le quota par défaut est de 30 demandes manuelles par fenêtre d’une heure à compter de la première ; 429 `GENERATION_LIMIT_REACHED` au-delà. Une tentative échouée compte aussi. Les lectures sans IA, l’historique et les avis ne consomment pas ce quota. La libération du bail vérifie son jeton ; une interruption de processus laisse un bail qui expire, sans timer serveur.

Réglages backend via `Settings` : `REPORT_MAX_ROOMS=20` (1–100), `GENERATION_MAX_PER_HOUR=30` (1–1000), `GENERATION_LEASE_SECONDS=900` (120–3600). La limite de salles produit 400 `REPORT_ROOM_LIMIT_REACHED` et invite à réduire le périmètre. Les indicateurs refusent les demandes dépassant 94 jours écoulés pour borner leurs allocations ; cette marge couvre la limite de rapport de 93 jours calendaires à travers le changement d’heure. Les formules et seuils métier sont conservés. Ces bornes opérationnelles sont à adapter après mesure de charge, pas une garantie de tenue sous PostgreSQL/CNP.

### Historique et décisions — IOT-94

Une génération manuelle conserve le rapport et les octets de son PDF dans la base. **Rapports conservés** permet de rouvrir cet instantané après rechargement, sans nouvel appel Groq ni recalcul. Les FM de la même entreprise y accèdent ; un autre tenant reçoit 404. Le PDF d’origine reste identique même après une décision.

**Décisions de l’équipe** enregistre une proposition retenue, écartée ou à examiner, un motif, l’auteur et l’heure. Chaque avis ajoute une entrée au journal ; il ne modifie ni les anciens avis, ni les réservations, ni les textes de l’instantané. L’écran affiche les deux cents dernières décisions ; toutes restent conservées dans la base. Aucune suppression automatique n’est introduite ; la politique de conservation de production reste à définir avec le responsable des données.

La migration additive `0006` crée `usage_report` et `report_decision`. Le lancement normal applique Alembic avant de démarrer. Ne pas utiliser une ancienne base sans mise à niveau. Les routes `/api/v1/reports/history`, `/{id}`, `/{id}/pdf` et `/{id}/decisions` réutilisent le rôle FM et le périmètre entreprise. Les listes sont paginées et les PDF se téléchargent à la demande. Les décisions ne sont jamais envoyées à Groq.

`verify_browser.py` vérifie aussi en base isolée l’enregistrement d’un avis, le rechargement de la page, la réouverture du rapport et l’égalité des octets du PDF conservé. Il utilise Playwright optionnel avec Chrome/Edge local et des doubles fournisseur explicites ; aucun appel réel n’est nécessaire.

```powershell
& ./backend/.venv/Scripts/python.exe ./scripts/local-demo/verify_aiad.py
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ./scripts/local-demo/Start-OptiSpace.ps1 -AIADData -WithoutAI
```

Le premier script rejoue J-01, J-02 et J-04, puis compare les règles, un double de Groq et six replis sur le même jeu multi-salles. Il vérifie également les deux refus d'accès et l'absence de changement des réservations. Les fixtures et les salles FM restent dans des organisations de recette séparées. Les données sont simulées, y compris lorsqu'un appel fournisseur réel est demandé.

Pour inclure Groq réel avec la clé déjà configurée :

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ./scripts/local-demo/Start-OptiSpace.ps1 -VerifyAIAD
```

Le lanceur charge la clé sans en afficher la valeur. Une clé DPAPI doit être déchiffrée par le compte Windows qui l'a enregistrée. La commande Python directe accepte `--real-provider` si `Settings` trouve déjà la clé Groq dans l'environnement ou les fichiers de configuration ; elle ne lit pas le fichier DPAPI. Le double de test utilise le contrat Groq. La recette réelle vérifie le rapport et la synthèse courte, avec les résultats séparés `real_provider` et `real_summary_provider`. Un statut `ready` confirme une génération acceptée ; un HTTP 200 peut également contenir un repli. L'ancien argument `--real-gemini` est retiré. Utiliser `--output <nouveau-dossier>` avec la commande Python pour conserver les preuves précédentes.

Le seeder IOT-38 contrôle les durées observées, occupées, inconnues et libérées, les taux d'occupation/couverture et le mode de synthèse pour **J-01, J-02 et J-04 uniquement**. `-SmokeTest` vérifie seulement J-01 via HTTP : occupation 50 %, 180 min observées, mode règles. Il ne constitue pas un rejeu de tous les cas présents dans le JSON.
