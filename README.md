# Doc Time Tracker

Savoir combien de temps une équipe passe sur chaque client, **sans feuille de temps**, juste à partir de l'activité Google Drive. Et à partir de là, savoir quel client rapporte et lequel coûte.

Le point de départ, c'est une agence de 2-3 personnes payée au forfait. Personne ne remplit de feuille de temps (ou alors le vendredi soir, de mémoire), donc personne ne sait vraiment si un client est rentable. Par contre tout le travail passe par Drive : les propositions, les budgets, les decks. Chaque modif est horodatée et signée. L'idée c'est de transformer ces traces en temps, puis le temps en argent.

Je n'utilise que les métadonnées Google (qui, quand, quelle action, quel fichier). **Jamais le contenu des documents.**

## Ce que ça sort

Sur la période du 7 au 27 décembre 2026 (données réelles + historique simulé, voir plus bas) :

- **211,2 h** reconstituées, **450 sessions** de travail
- marge brute de **+3 414 €** sur l'ensemble des clients
- **Nimbus Bedding perd 333 €** : le temps de l'équipe dépasse ses honoraires, et 72 % du coût vient d'un seul consultant
- la prévision voit le dépassement arriver **le 28/12**, avec une fin de mois à **−740 €** sur ce client
- et le vrai sujet : une fois le temps interne compté, il reste **195 €**, soit **1 % des honoraires**. Le temps non facturable mange **94 %** de la marge brute

Renégocier Nimbus de 10 % rapporte environ +400 € par mois. C'est le genre de décision que l'outil permet de chiffrer avant d'en parler au client.

## Comment ça marche

```
Google Workspace                 collecte                PostgreSQL (Supabase)        calcul                 sorties
  journal d'audit (Admin SDK)  ─► doctime/ingest.py  ─►  activity_events          ─►  sessionize.py      ─►  dashboard Streamlit (app.py)
  Drive Activity API              doctime/pipeline.py    documents, people,           analytics.py           API FastAPI (doctime/api.py)
  Drive API (fichiers)                                   clients, sync_state                                 rapport HTML
```

1. **Collecte.** Je liste les fichiers du drive partagé, puis je lis deux sources d'événements. Le journal d'audit voit aussi les consultations mais il peut arriver avec des heures de retard. Drive Activity est plus rapide mais ne voit pas les lectures. Les deux se complètent.
2. **Rattachement au client.** Par le dossier (`Clients/<nom>/...`), sinon par le partage (le doc est partagé avec quelqu'un du domaine du client), sinon par le titre. On ne lit les partages que pour les docs mal rangés, pour économiser des appels API.
3. **Stockage.** Tout va dans Postgres, une ligne par action. Une contrainte unique sur `(source, fichier, personne, type, date)` rend l'ingestion idempotente : relire deux fois la même fenêtre ne crée aucun doublon.
4. **Sessions.** Les actions deviennent du temps de travail (détail juste en dessous).
5. **Argent.** Heures × coût complet de chaque personne, face aux honoraires du client ramenés à la période.

### L'algo des sessions

Pour chaque personne, je trie toutes ses actions dans l'ordre. Une action "compte" jusqu'à l'action suivante si l'écart est sous le **seuil de pause** (6 min par défaut). Au-delà, je considère que la personne a arrêté et je ne crédite qu'un petit temps de fin (1 min). Les actions qui se suivent sur le même document forment une session.

Ce que ça garantit :
- pas de double comptage quand quelqu'un passe d'un doc à l'autre
- le total ne peut jamais dépasser le temps réellement écoulé
- chaque session a un niveau de confiance : **haute** si travail actif et régulier, **moyenne** s'il y a au moins une modif, **faible** si c'est de la lecture seule

Avant de calculer, je fusionne la même action vue par les deux sources (même personne, même doc, même type, à moins de 10 secondes d'écart).

## Est-ce que le chiffre est juste ?

Un temps reconstitué ne vaut rien si on ne sait pas à quel point il est faux. Donc je l'ai mesuré.

J'ai fait travailler trois comptes pour de vrai et noté le temps réel session par session : **17,2 h de travail, 43 sessions, environ 1 000 actions Google**, fichiers PowerPoint et Excel compris, du 23 au 27 décembre. Ensuite j'ai comparé avec ce que l'outil reconstitue.

- avec mes réglages de départ (pause 15 min, fin 3 min) : **25 % d'erreur**. Les petites pauses (café, message) étaient comptées comme du travail
- avec les réglages par défaut actuels (6 min / 1 min) : **5 %**
- meilleur réglage trouvé : **3 %** (pause de 6 min, sans temps de fin)

Erreur selon le seuil de pause, sur les données réelles :

| Seuil | 3 min | 4 min | 5 min | 6 min | 8 min | 10 min | 12 min | 15 min | 20 min |
|---|---|---|---|---|---|---|---|---|---|
| Erreur | 98 % | 5 % | 4 % | **3 %** | 8 % | 11 % | 22 % | 23 % | 23 % |

L'erreur, c'est la somme des écarts absolus par personne et par client, rapportée au temps réel. Trop petit, on coupe du vrai travail. Trop grand, on compte les pauses.

Sur l'historique simulé, l'optimum tombe à 10 min. Ça veut dire que **le réglage dépend de l'équipe** : chez un vrai client, il faudrait une semaine de vraies feuilles de temps pour calibrer. L'onglet Précision du dashboard refait ce calcul en direct.

## Choix techniques

- **Postgres en SQL direct, sans ORM.** Le schéma tient en 7 tables, les requêtes sont toutes dans `doctime/repository.py`. Un ORM aurait ajouté une couche pour rien à cette taille.
- **Migrations en fichiers `.sql` numérotés** + un petit runner (`python -m doctime.migrate`) qui garde la trace dans `schema_migrations`. Pas d'Alembic, pour la même raison.
- **Synchro incrémentale avec un curseur par source** (table `sync_state`). Chaque synchro repart du dernier événement vu moins une marge (6 h pour le journal d'audit qui arrive en retard, 30 min pour Drive Activity). La marge relit forcément des événements déjà en base, mais la contrainte unique les absorbe.
- **Une transaction par source.** Si Drive Activity tombe, le journal d'audit est quand même enregistré, et le curseur de la source en panne ne bouge pas : la prochaine synchro reprend au bon endroit.
- **Retries.** Le client Google retente déjà les 429, les 5xx et les 403 "rate limit" avec un backoff exponentiel (`execute(num_retries=5)`), donc je ne l'ai pas réécrit.
- **Le calcul est recalculé à la volée, pas figé en base.** Le dashboard et l'API recalculent les sessions avec le réglage demandé. C'est ce qui permet de comparer deux réglages en direct. `work_sessions` garde juste une version avec les réglages par défaut, pour faire du SQL dessus.
- **Fonctions pures.** `sessionize.py` et `analytics.py` ne savent rien de la base ni de Streamlit, donc elles se testent sans rien monter, et l'API les réutilise telles quelles.
- **Mode hors ligne.** Le dashboard garde un instantané local de la dernière lecture. Si Supabase ne répond pas, il bascule dessus au lieu de planter.
- **Assistant IA (Gemini).** Il ne reçoit que des totaux déjà calculés (heures, coûts, marges, prévision), jamais le contenu des documents ni une requête à exécuter. On peut voir exactement ce qui lui est envoyé depuis le dashboard.

Ce que j'ai sacrifié, consciemment :
- **OAuth par compte**, pas de compte de service. Pour une démo à 3 personnes c'est plus simple. En production je passerais à un compte de service avec délégation sur le domaine : l'admin valide une fois et personne n'a à se connecter.
- **L'équipe et les clients sont dans `config.py`** et pas dans une interface d'admin. Ce sont des données fictives.
- **Streamlit pour l'interface.** C'est ce qui m'a permis de sortir un produit utilisable en quelques jours. Pour un vrai produit je garderais le back-end et je referais le front.

## Limites

- **La lecture pure laisse peu de traces.** Quelqu'un qui lit un doc sans rien toucher est sous-estimé. Le journal d'audit voit les consultations, mais je les affiche en confiance faible au lieu d'inventer du temps.
- **Tout ce qui se passe hors Drive est invisible** : réunions, mails, appels. Les prochaines sources seraient l'agenda et les mails.
- **Office (PowerPoint, Excel) ouvert dans le navigateur** : testé, 7,7 min estimées pour 7 min réelles. L'enregistrement tardif à la fermeture peut créer une fausse action, à filtrer.
- **Le journal d'audit arrive en retard** et Google ne le garde que quelques mois. Drive Activity sert de source rapide, et tout est stocké dans Postgres pour garder l'historique.
- **Une partie des données est simulée.** On ne peut pas antidater de vraies actions Google, donc j'ai généré 3 semaines d'historique pour avoir du recul (marqué `source = 'synthetic'`, on peut l'afficher ou non). La calibration, elle, est faite sur les données réelles.

## Lancer le projet

### En local avec Docker (sans compte Google)

```
docker compose up --build
docker compose run --rm api python -m scripts.seed_synthetic
docker compose run --rm api python -m doctime.pipeline --no-fetch
```

Ça monte un Postgres, l'API sur http://localhost:8000/docs et le dashboard sur http://localhost:8501, avec 3 semaines de données simulées.

### Avec le vrai Workspace (Windows)

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
copy .env.example .env               (DATABASE_URL, WORKSPACE_DOMAIN, éventuellement GEMINI_API_KEY)
python -m doctime.migrate
```

Il faut aussi un `credentials.json` (client OAuth "application de bureau" d'un projet Google Cloud avec l'Admin SDK, Drive et Drive Activity activés).

| Étape | Commande |
|---|---|
| Connecter les comptes (une fois) | `python -m scripts.login_all` |
| Créer le drive, les dossiers, les documents | `python -m scripts.setup_drive` |
| Faire travailler l'équipe en vrai (note le temps réel) | `python -m scripts.simulate_activity --minutes 120` |
| Historique simulé + vérité terrain | `python -m scripts.seed_synthetic` |
| Synchroniser et recalculer | `python -m doctime.pipeline` |
| Dashboard | `streamlit run app.py` |
| API | `uvicorn doctime.api:app --reload` |
| Vérifier l'assistant | `python -m doctime.assistant` |

## API

Lecture seule, sauf `POST /sync`. Doc interactive sur `/docs`.

| Route | Ce que ça renvoie |
|---|---|
| `GET /health` | l'API répond, et si la base répond |
| `GET /sessions` | les sessions, filtrables par période, personne, client, confiance, paginées |
| `GET /clients/pnl` | heures, coût, honoraires, marge par client, et le compte de résultat de l'agence |
| `GET /forecast` | la projection à la fin du mois et la date de dépassement par client |
| `GET /sync/status` | l'état de chaque source : curseur, dernier passage, dernière erreur |
| `POST /sync` | lance une synchro incrémentale (en-tête `X-API-Key`) |

Les réglages de l'algo sont des paramètres (`gap`, `tail`) : `GET /clients/pnl?gap=10` donne la marge avec une pause max de 10 min, sans rien changer d'autre.

## Le code

```
doctime/
  ingest.py       appels Google + parsing des réponses (séparés pour tester sans réseau)
  pipeline.py     synchro : curseur, transactions, une source en panne ne bloque pas l'autre
  repository.py   toutes les requêtes SQL
  migrate.py      applique migrations/*.sql
  sessionize.py   actions -> sessions
  analytics.py    rentabilité, prévision, scénarios, précision, calibration
  service.py      les calculs du dashboard sans Streamlit, pour l'API
  api.py          FastAPI
  assistant.py    assistant Gemini
  ui.py           tout le visuel du dashboard
app.py            dashboard Streamlit
migrations/       schéma versionné
scripts/          mise en place du Workspace et génération des données
tests/
```

## Tests

```
pytest -q
```

46 tests : l'algo des sessions, les calculs de marge et de prévision, le parsing des réponses Google, l'API, et la synchro de bout en bout avec de faux clients Google (pagination, idempotence, curseur, panne d'une source).

Les tests qui ont besoin de Postgres utilisent `TEST_DATABASE_URL` et sont sautés si elle n'est pas définie. La CI GitHub Actions les fait tourner sur un vrai Postgres, avec `ruff` et `mypy`.

## La suite

- compte de service avec délégation sur le domaine, pour connecter un client en quelques minutes
- notifications Drive (push) au lieu de synchroniser à la demande
- plusieurs clients dans la même base, avec un identifiant client sur chaque ligne et des règles d'accès
- calibrer le seuil par personne plutôt qu'un seul réglage pour toute l'équipe
- alerte quand un client atteint 80 % de ses honoraires sur le mois
