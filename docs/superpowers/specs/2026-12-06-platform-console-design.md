# Console plateforme OptiSpace (vue staff)

## Pourquoi

L'équipe OptiSpace (rôle `staff`) n'a aujourd'hui qu'un écran : l'installation des boîtiers. Elle a besoin de piloter ses clients : qui paie quoi, depuis quand, qui utilise le produit, qui risque de partir, quand arrivent les échéances. Elle ne doit pas connaître les noms des salles des clients.

## Objectifs

1. Le staff ne voit plus aucun nom de salle : un code `S-XXXXXX` à la place, appliqué dans le backend.
2. Une vue d'ensemble en graphiques : MRR, CA par client, boîtiers en service, risque, valeur prouvée, échéances.
3. Une fiche par entreprise (contrat, usage, parc) et sa page contact (les FM).
4. Saisie par le staff de la fiche entreprise et des périodes d'abonnement.

Hors périmètre : facturation réelle, paiements, potentiel d'upsell, adoption détaillée, santé fine du parc (firmware), console support (IOT-76), création des tenants Keycloak.

Anti-objectifs : un nom de salle ou de réservant dans une réponse `/staff/*` ou `/platform/*` ; une page faite surtout de texte.

## Contraintes

- Côté entreprise, rien ne change : les noms restent affichés aux FM et aux employés.
- Pods sans état, pas de tâche de fond : tout est calculé à la lecture.
- La migration doit fonctionner avec le code de la version précédente (colonnes nullables).
- Pas de nouvelle dépendance : graphiques en SVG inline.
- Règles UI de `AGENTS.md` : un seul niveau de cadre, coins concentriques, listes `.card.rows`, gris pour hors ligne.

## Approches

| | Option | Retenue |
|---|---|---|
| Source des données de contrat | A : fiche saisie par le staff / B : tout dérivé des boîtiers | **A** (Hugo) : chiffres exacts |
| Modèle | 1 : `company` + lignes `subscription` datées / 2 : `company` seule, valeurs courantes | **1** (Hugo) : historique du MRR exact |
| Graphiques | SVG inline / bibliothèque de graphiques | SVG (appel de Claude) : aucune dépendance, le bundle reste léger |

## Données (migration 0010, sur 0009)

`company` : `organization` (PK, alias Keycloak), `name`, `signed_on` (date), `renewal_on` (date, nullable), `price_locked_until` (date, défaut 2028-12-31), `created_at`.

`subscription` : `id` (uuid), `organization` (FK `company`), `plan` (texte, défaut « Standard »), `rooms` (≥ 1), `room_price_cents` (défaut 3900), `one_off_cents` (défaut 0, boîtiers et pose facturés au début de la ligne), `starts_on`, `ends_on` (nullable).

`app_user.last_seen_at` (nullable) : écrit par `get_app_user` quand la date du jour (Paris) diffère, donc au plus une écriture par jour et par utilisateur.

Règles de calcul :
- Une ligne compte pour le mois M si elle est active le dernier jour de M (aujourd'hui pour le mois en cours). Pas de prorata. `ponytail: pas de prorata, à ajouter si la facturation réelle arrive`.
- Ajouter une ligne ferme la ligne ouverte la veille de `starts_on`.
- MRR(M) = Σ `rooms × room_price_cents` des lignes comptées. CA cumulé = Σ MRR des mois écoulés + Σ `one_off_cents`.
- Client depuis = `signed_on`.
- Une organisation présente en base (espaces ou utilisateurs) sans ligne `company` apparaît « à compléter ».

## Codes de salle

`S-` + les 6 premiers caractères hexadécimaux de `Space.id`, en majuscules, calculés et non stockés. Concernés : `GET /staff/spaces` (le champ `name` est remplacé par `code`, tri par organisation puis code) et `GET /devices` pour le staff (`space.name` → `space.code`). Les FM gardent `space.name`.

## Risque client

Trois signaux, calculés à la lecture :
- réservations des 28 derniers jours en baisse d'au moins 30 % par rapport aux 28 précédents (seulement si ces 28 précédents en comptent au moins 20) ;
- au moins un boîtier affecté sans signal depuis plus de 24 h ;
- aucun FM vu depuis 14 jours (ou jamais).

0 signal : « OK » ; 1 : « À surveiller » ; 2 ou plus : « À risque ». Chaque signal est renvoyé comme motif lisible. Seuils en constantes.

## Valeur prouvée

Heures libérées sur 30 jours = Σ (`end_at` − `released_at`) des réservations libérées dans la fenêtre, par entreprise.

## API (toutes `require_staff`, préfixe `/api/v1/platform`)

- `GET /overview` : totaux (MRR, clients, boîtiers en service, heures libérées 30 j), `mrr_by_month` (12 mois, part par client), une ligne par entreprise (nom, formule, salles facturées, MRR, CA cumulé, client depuis, boîtiers en service / hors ligne / scellés, occupés maintenant, risque et motifs, heures libérées) et `deadlines` (renouvellements, fins de tarif garanti, fins de ligne dans les 12 prochains mois).
- `GET /companies/{organization}` : la fiche, ses lignes d'abonnement, les réservations par semaine sur 12 semaines, les boîtiers par code de salle et état.
- `PUT /companies/{organization}` : crée ou met à jour la fiche.
- `POST /companies/{organization}/subscriptions` et `DELETE /companies/{organization}/subscriptions/{id}` (correction d'une saisie).
- `GET /companies/{organization}/contacts` : les FM (nom, e-mail, téléphone, dernière visite).

## Écrans (staff)

Le routeur n'a pas de paramètres d'URL : l'entreprise passe en query.
- `/` : **Vue d'ensemble**. Ligne de chiffres clés, MRR empilé par client sur 12 mois, classement du CA cumulé, boîtiers par client (en service / hors ligne / scellés), frise « client depuis » avec les échéances, liste des clients à risque, heures libérées par client.
- `/clients?org=…` : **Fiche entreprise**. En-tête contrat, MRR du client, réservations par semaine, parc par code de salle, périodes d'abonnement avec ajout et suppression, lien vers le contact.
- `/clients/contact?org=…` : **Contact**. Les FM avec liens `mailto:` et `tel:`.
- `/devices` : l'écran Boîtiers actuel (déplacé depuis `/`) ; `/install` est inchangé.

## Décisions de détail (appels de Claude, à relire)

- **Forme des réponses** : `DeviceOut.space` et `StaffSpaceOut` portent toujours `code` ; `name` vaut `null` pour le staff (un seul schéma). Même `_out` pour `GET /devices`, `PATCH /devices/{id}` et les réponses staff de l'installation. Un test parcourt toutes les routes accessibles au staff et vérifie qu'aucun nom de salle n'y apparaît.
- **Installer sans nom** : l'écran Salles et bulles du FM affiche aussi le code à côté du nom, pour que FM et installateur se parlent par code. Le sélecteur staff trie par code et affiche code, type et étage.
- **Entreprises listées** : l'union des alias présents dans `space`, `app_user` (hors staff) et `company`. Sans fiche, une entreprise est « à compléter » (MRR 0) et compte dans les clients. `PUT` accepte un alias inconnu (fiche créée avant le premier login).
- **Lignes d'abonnement** : une nouvelle ligne doit commencer après la ligne ouverte (sinon 409 `OVERLAPPING_SUBSCRIPTION`), qui est fermée à `starts_on − 1`. Lignes chevauchantes refusées. `DELETE` ne supprime que la dernière ligne et rouvre la précédente.
- **CA cumulé** : mois du premier `starts_on` jusqu'au mois en cours inclus ; `one_off_cents` compté dès que `starts_on` est passé. `mrr_by_month` = les 12 derniers mois, mois en cours compris, 0 avant la première ligne.
- **États des boîtiers** : en service = descellé et vu depuis moins de 30 s (`STALE_AFTER`) ; hors ligne = descellé et silencieux ; scellé = `SEALED` ou neuf. Occupés maintenant = `space_status` présent. Signal de risque « hors ligne » : descellé et silencieux depuis plus de 24 h. Pas d'appel à `notify_offline`.
- **Dernière visite** : `last_seen_at` écrit pour tout utilisateur, staff compris, dans `get_app_user` (y compris la branche de course) ; le signal « aucun FM vu » ne s'applique qu'aux fiches créées depuis plus de 14 jours, pour ne pas marquer tout le monde à risque au déploiement.
- **Navigation staff** : groupe « Pilotage » (`/` Vue d'ensemble, `/clients` liste des clients, la fiche via `?org=`, le contact via `/clients/contact?org=`), groupe « Installation » (`/devices` Boîtiers, `/install`). L'alias passe en query, encodé avec `encodeURIComponent`.
- **Données personnelles** : e-mail et téléphone des FM seulement sous `/contacts` ; les graphiques de réservations ne portent que des nombres.
- **Montants** : en centimes côté API, affichés en euros HT au format français ; `rooms ≥ 1`, `room_price_cents ≥ 0`, `one_off_cents ≥ 0` validés par Pydantic.

## Laissé au builder

Mise en page fine dans les règles UI, découpage des composants SVG, messages d'erreur, couleurs des séries (palette validée par la maquette).
