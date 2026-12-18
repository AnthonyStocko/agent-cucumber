# CLAUDE.md — agent-cucumber

Fichier de contexte de l'agent Cucumber : ce que le code ne dit pas. Il fait autorité sur l'interprétation du code ;
en cas de contradiction entre ce fichier et le code, la signaler au lieu de trancher seul.

## 1. Rôle et périmètre

Génère, corrige et exécute les tests Cucumber d'un client Odatio (dépôt `<client>-cucumber`) : inventaire des
spécifiques, génération et correction par lots, init et clear, runs Jenkins, import des résultats, livraison ;
post-merge et remise de configuration. Code repris d'agent-scrum-master (phase 6 du découpage).

Il est lancé et supervisé par `agent-manager-savoye` (port 8507) et peut être amélioré automatiquement par
`agent-dev-tool-savoye` (boucle de correction autonome, § 6).

## 2. Stack, structure et commandes

- Python 3.12, Streamlit (`app.py`, IHM), CLI `main.py --step generate-cucumber-client …`, Claude Code CLI.
- Venv : `venv\` de ce dépôt (agent-socle en éditable pendant le chantier) ; le manager lance l'agent avec lui.
- Tests : `venv\Scripts\python.exe -m pytest -q tests` (depuis ce dossier). Aucun linter.
- Données : `AGENT_DATA_DIR` (`C:\agent-data` ; défaut `..\agent-data`) ; par client : `.tmp/cucumber/<client>/` (worktree,
  `etat.json`, `imports/<n>/analyse.json`, `generation.lock`, `boucles/`).
- Configuration : page ⚙️ de l'IHM, écrite dans `<AGENT_DATA_DIR>/.env` (le seul lu par l'IHM et `main.py`, partagé
  par tous les agents ; réglages globaux : manager, Configuration › Réglages des agents). Groundcover : API, `CUCUMBER_GROUNDCOVER_FILTER` (à défaut
  `logs.groundcover_filtre` de l'application du même nom dans `commun.toml` de `SAVOYE_CONFIG_DIR`, jamais écrit) et
  serveur MCP ; variables de `SAVOYE_VARIABLES` en lecture seule, jamais réécrites.

```
main.py                     CLI (étapes generate-cucumber-client, postmerge, restore-config)
app.py                      IHM Streamlit
prompts/*.md                prompts de l'agent (rendus par render_prompt)
tools/cucumber_*.py         logique (0 token sauf appels Claude explicites)
tools/cucumber_failures.py  classement de chaque échec d'un run importé (correction, diagnostic, environnement…)
tools/cucumber_import.py    import d'un build Jenkins ou d'un rapport : analyse.json par import
tools/cucumber_run.py       push, lancement et suivi du job Jenkins (attend tout build Cucumber en cours)
tools/cucumber_lock.py      verrou par client des générations (un seul processus écrit dans l'espace du client)
tools/cucumber_boucle.py    boucle de correction autonome : classement, demande, arrêt, anti-triche (0 token)
tools/cucumber_devtool.py   client de l'API locale d'agent-dev-tool-savoye (démarrage via le superviseur)
tools/cucumber_boucle_run.py  orchestration de la boucle (processus détaché, lancé à la fin d'un run)
tools/cucumber_une_par_une.py  étape 5 simplifiée, « Tester tâche par tâche » : un main.py et un lot par tâche (--une-par-une)
tools/cucumber_init_studio.py  init « standard + import » : composants Studio du client et configuration exigée (§ 11)
tools/cucumber_configuration.py  page ⚙️ Configuration : Groundcover (composant agent_socle.ihm_groundcover), filtre repris de commun.toml
tests/                      tests unitaires (pytest) ; tests/reference/ : jeu de référence du classement
```

## 3. Prompts

`prompts/` : `cucumber_client_lot_systeme.md` (génération d'un lot), `cucumber_client_fix.md` (correction),
`cucumber_client_review.md`, `cucumber_init_*.md`, `postmerge.md`… Leur empreinte (sha1) est jointe à chaque demande
d'aide envoyée à dev-tool.

## 4. Glossaire

- **Spécifique** (= « fonctionnalité » dans le parcours du manager) : développement propre au client, couvert par
  des scénarios générés par lots, tagués `@agent_…`.
- **Import** : un run Jenkins (console + rapports Cucumber JSON) importé et analysé (`imports/<n>/analyse.json`).
- **Génération** : identifiant de boucle `<client>-<import>-<horodatage>`.

## 5. Règles sensibles

- Un seul job Cucumber à la fois sur Jenkins (`cucumber_run.launch` attend la fin du build en cours) ; un seul
  processus par client (`cucumber_lock`).
- Secrets : uniquement l'environnement transmis par le manager (`SAVOYE_VARIABLES`) ou le `.env` ; masqués
  (`agent_socle.secret_tools.mask_secrets`) avant tout stockage, journal ou envoi.
- Dépôt public : aucune donnée réelle de client dans les tests, exemples et commits.

## 6. Boucle de correction autonome (plan d'implémentation, 25 novembre 2026)

Objectif : à la fin d'un run, si des scénarios restent en échec à cause de l'agent lui-même, demander à
agent-dev-tool-savoye de corriger le code ou les prompts d'agent-cucumber, puis rejouer, sans validation humaine.

### Points d'accroche repérés (étape 0)

| Sujet | Où |
|---|---|
| Fin d'une génération exécutée | `main.run_cucumber_jenkins` → `run_cucumber_import` (analyse et bilan de l'import) |
| Résultats d'exécution | rapport Cucumber JSON + console du build Jenkins → `imports/<n>/analyse.json` (`resultats`, `echecs`) |
| Classement existant | `cucumber_failures.failure_results` (correction, diagnostic, environnement, produit, hors_depot, hors_perimetre) |
| Scénarios de l'agent | `cucumber_import.agent_scenarios(state)` : `{id: {tag, spec}}` |
| Verrou Jenkins | `cucumber_run.launch` (attente des builds en cours) ; verrou client `cucumber_lock` |
| Réception côté dev-tool | IHM seule (onglet Développer, lien `?demande=` du manager) : **ajout d'une API locale** |
| Localisation d'un dépôt (dev-tool) | `agent_dev/config.CIBLES` (dossier frère) : **ajout de la cible agent-cucumber** |
| Modification du code (dev-tool) | chantier = worktree depuis `origin/main`, session Agent SDK gardée (`garde.py`) |
| Lancement de dev-tool | superviseur du manager : `POST /agents/dev-tool/demarrer` (jeton de `.tmp/superviseur.json`) |
| Demande « prête à coller » | `manager/liens.py` (`?source=manager&page=developper&depot=…&demande=…`) |

### Classement (`cucumber_boucle.categorie`)

| Classement existant | Catégorie | Envoyé à dev-tool |
|---|---|---|
| `correction` (step, sélecteur, donnée, assertion…) | `AGENT` | oui |
| `diagnostic` (mécanisme à éclaircir) | `INCERTAIN` (signalé) | oui |
| `produit` (erreur serveur, liste de choix vide) | `APPLICATION` | non, rapporté |
| `environnement`, `hors_depot`, `hors_perimetre`, init en échec | `ENVIRONNEMENT` | non, rapporté |
| cascade | catégorie de l'échec qui la cause | selon celle-ci |
| inconnu | `INCERTAIN` | oui |
| défaut de l'agent hors run (`cucumber_agent_defects`) : lot en erreur de fichiers ou de compilation persistante, constat `defaut_agent` ou constat « prouvé » sur un fichier de l'agent (code, prompts, `.tmp/cucumber/<client>/`, `lecons.json`) | `AGENT` (nature `defaut_agent`, id `lot<n>::<étape>`) | oui, même sans échec Jenkins ; après la correction, les lots en erreur sont repris (`--resume`) avant toute régénération |

### Contrat d'échange (JSON, `version: 1`)

- Transport : API HTTP locale de dev-tool, `127.0.0.1:8513` (port et jeton dans
  `../agent-dev-tool-savoye/.tmp/api.json`, en-tête `X-Jeton`). `GET /sante`, `POST /demandes` (202 + `id`),
  `GET /demandes/<id>` (`attente`, `en_cours`, `termine` + réponse).
- Demande : `version`, `type = "correction-agent-cucumber"`, `generation`, `iteration`, `iterations_max`,
  `depot = "agent-cucumber"`, `projet`, `fonctionnalite`, `echecs[]` (id, feature, scenario, step, message, trace,
  step_definition, code_applicatif, categorie, nature, cause), `fichiers_generes[]`, `prompts[]` (nom, empreinte),
  `commit_agent`, `historique[]`, `annuler` (commit à défaire et raison, ou null), `marqueurs_interdits[]`
  (noms, titres et identifiants propres à cette fonctionnalité), `regles[]` (anti-triche). Secrets masqués.
- Réponse : `statut` (`corrige`, `annule`, `impossible`, `refuse`, `erreur`), `cause`, `correction`, `fichiers[]`,
  `resume_diff`, `commit`, `annulations[]`, `tests` (avant/après), `cout_usd`, `raison`.

### Déroulé

1. Fin de `run_cucumber_jenkins`, et fin d'une génération (`run_cucumber_client`) quand elle a produit un import
   (run de livraison) ou laissé un défaut de l'agent : si l'analyse compte au moins un échec `AGENT`/`INCERTAIN`, et hors boucle
   (`CUCUMBER_BOUCLE_ID` absent), un processus détaché `main.py --boucle-correction --from-import <n>` est lancé
   (`CUCUMBER_BOUCLE=0` le désactive).
2. Itération i ≤ N (`CUCUMBER_BOUCLE_MAX_ITERATIONS`, 3) : dev-tool démarré si besoin (superviseur), demande
   envoyée, réponse attendue. dev-tool : chantier, `git revert` du commit demandé, correction générique par l'agent,
   un seul commit, contrôle anti-triche du diff, tests unitaires d'agent-cucumber ; régression → `git revert` et
   rien n'est fusionné ; sinon fusion sur `main` et push.
3. Copie locale d'agent-cucumber mise à jour (`git merge --ff-only origin/main`, seulement si propre et sur
   `main`) ; chaque étape suivante est un nouveau processus `main.py`, qui recharge code et prompts.
4. Régénération des seuls scénarios en échec (`--complete --from-import <n>`), contrôle anti-triche des features
   (scénario supprimé, `@ignore`, scénario commenté, assertion retirée, fichier hors des tests) : fichier rétabli et
   échec classé `INCERTAIN`.
5. Un run Jenkins sélectionnant la feature entière (tags de tous ses scénarios, échecs compris), verrou respecté.
6. Arrêt : plus d'échec `AGENT`/`INCERTAIN` (terminée), N atteint ou aucun échec en moins (abandonnée). Un
   scénario qui passait et échoue ensuite → `annuler` du dernier commit à l'itération suivante (ou demande
   d'annulation seule si la boucle s'arrête).
7. Rapport : `boucles/<generation>.json` et `.md` (passés, restants par catégorie, corrections et commits,
   retours arrière, step definitions partagées modifiées, coût) ; journal des échanges `boucles/<generation>.jsonl`.
   Le manager l'affiche (outil `boucles_cucumber`, bloc du tableau de bord, relance si échecs restants).

### Décisions et points ouverts

- Autonomie complète demandée par l'utilisateur le 25 novembre 2026 : la fusion sans validation est limitée à la
  cible agent-cucumber, aux demandes reçues par l'API locale de dev-tool. Le reste de dev-tool garde la règle
  « confirmation avant de fusionner ».
- Une seule exécution Jenkins par itération (feature entière, échecs compris) au lieu de deux : même couverture,
  un seul passage du verrou.
- Le code de la boucle elle-même n'est pas rechargé pendant qu'elle tourne (les étapes le sont).

## 7. Run complet groupé et données uniques par feature (décision du 8 décembre 2026)

Un run complet de la suite dure environ 80 minutes. Avant cette décision, la livraison autonome en lançait 1 à 2
après chaque génération, et une branche qui ajoutait des tests verts sans corriger les échecs existants n'était
jamais promue (règle « moins d'échecs »).

- **Run complet groupé** (`cucumber_delivery.full_run_due`, `main.full_run_decision`) : en fin de génération, le
  run complet et la promotion ne sont lancés que si (1) du code partagé a été modifié depuis le dernier run complet
  de la branche de travail (`shared_changes` : fichier supprimé ou renommé, lignes retirées, feature d'init
  touchée ; un fichier ajouté ou seulement complété n'en est pas), (2) `CUCUMBER_RUN_COMPLET_LOTS` lots (5) sont
  terminés depuis, (3) ce run a plus de `CUCUMBER_RUN_COMPLET_HEURES` heures (24), ou (4) il n'existe aucun run
  complet de référence. Sinon : `etat.json` › `livraison_differee`. Les lots de correction gardent leur garde-fou
  (deux runs complets). `CUCUMBER_RUN_COMPLET=lot` rétablit l'ancien comportement.
- **Données uniques par feature** (`cucumber_data_isolation`) : un code de données (OP, UM, commande, fichier :
  forme `cucumber_import._DATA_CODE`) introduit par une feature d'un lot et déjà écrit dans une autre feature est
  une erreur de lot, corrigée par l'agent. La liste des codes déjà utilisés (`codes_utilises.md` du cache client,
  réécrite avant chaque lot) est citée dans le prompt système des lots. Restent partagés : codes des features
  d'init, clés de tickets en tag, codes repris par au moins `SHARED_MAX` features. `CUCUMBER_DATA_ISOLATION=0`
  désactive le contrôle.
- **Promotion** (`promotion_verdict`) : à échecs égaux, une branche est promue si elle ajoute des tests (scénarios
  absents du run de référence) et n'a aucun nouvel échec.
- Limite connue : une interaction entre tests qui ne passe pas par un code de données (état laissé par un
  scénario, paramétrage modifié, codes numériques) n'est vue qu'au run complet groupé ; la preuve de nettoyage
  (second run sans restauration) en couvre une partie.

## 8. Recopie autonome de la copie de référence (décision du 9 décembre 2026 ; mode copie seulement, déprécié : § 11)

L'agent décide seul de refaire la copie de référence (mode configuration copiée) : aucune validation humaine, aucune
attente d'un tiers (fin d'un paramétrage).

- **Quand** (`cucumber_copied_config.reference_problem`) : copie invalidée (version de l'application, base source
  changée : `check_source_version`), copie faite dans un autre schéma, instantané perdu. La garde des runs
  (`RunGuard.prepare` : lots, run complet, garde-fou) et l'init (`run_simple_init`) appellent `autonomous_recopy` au
  lieu de refuser le run ; la copie fraîche sert de référence au run sans restauration.
- **D'où** : même source que la copie actuelle (`recopy_source`) ; sans copie antérieure, le choix de la source
  reste à l'étape 3. Jamais pendant un build Jenkins (`busy_builds`). `CUCUMBER_COPIE_AUTO=0` : demande à l'étape 3.
- **Détection** : empreinte `version_signature` des tables de version Studio et des données de paramétrage sans
  version (`ref_report_exchange`, `ref_report_doc` : nombre de lignes), lue avec `copy_rows` (`copy_query` remplace
  le « | » : empreinte vide avant le 9 décembre). Cas d'origine : échange d'édition créé dans la source après la
  copie, utilisé par une règle déjà copiée → ~20 scénarios rouges sans invalidation.
- **IHM** : une copie périmée que l'agent sait refaire ne bloque pas les étapes 4 et 5 (`states`, clé `auto`).

## 9. Version validée : tests verts d'abord, le reste au rapport (décision du 9 décembre 2026 ; à revoir : § 11)

La version testée est en service chez le client et tous ses processus fonctionnent. Les 3 runs complets des 8 et
9 décembre (canson, builds 742, 743, 751 : imports 76 à 78) gardaient 24-25 rouges pendant que les générations
ajoutaient de nouveaux spécifiques. Une fois les tests validés sur cette version, ils seront adaptés aux nouvelles
modifications : `CUCUMBER_VERSION_VALIDEE=0` rétablit alors l'arbitrage par le ticket Jira.

- **Code qui fait foi** (`cucumber_decisions.validated_version`, `VALIDATED_RULE` donnée au correcteur par
  `spec_code_rule`) : un échec est une erreur du test. Un réalignement sur le comportement observé est appliqué en
  autonomie même si le ticket dit autre chose ou n'existe pas (plus de décision humaine ni de « défaut détecté »
  gardé rouge) ; l'écart avec le ticket devient un constat `ecart_spec_code` (rapport, « Doutes »). Les réalignements
  restés en attente sont pris par l'agent (`auto_resolve_pending`).
- **Jamais un attendu d'erreur** (`asserts_error`) : un réalignement sur « ERROR », « aucun échange configuré »,
  une exception est refusé (type `erreur_attendue`), le scénario d'origine reste actif et un constat `a_corriger`
  part au rapport. Cas d'origine : lot 38, bon laser réaligné sur « … mais aucun échange configuré ».
- **Corrections d'abord** (`cucumber_import.stabilisation_lots`) : tout complément commence par des lots
  « correction » des scénarios rouges du dernier run complet, pas encore confiés à un lot de ce run.
  `CUCUMBER_CORRECTIONS_DABORD=0` désactive.
- **Rapport** : section « À corriger hors des tests » du bilan (`cucumber_bilan.to_fix`, constats `a_corriger`).
- **Lot de correction jamais annulé comme doublon** (`restore_unstarted_duplicates`) : sans spécifique par
  construction, il était exclu dès le complément suivant (lot 39, BL alloti, import 77).
- **Pistes** (`cucumber_verify.KNOWN_FAILURES`) : « Some of the async foreach processes failed » (message réel
  absent de la console) et « no preparation order to launch ».
- **Aucun lot ne bloque les autres** (10 décembre : 3 lancements arrêtés au lot 46, les 13 autres lots de correction
  jamais lancés). En version validée : une cause hors test (environnement) déclenche d'abord une correction avec
  d'autres données réelles, celles du dernier run vert en priorité (`cucumber_diagnostic.VALIDATED_WORKAROUND`) ;
  un scénario ni désactivé ni objet d'un arrêt pour décision humaine (désactivation → constat `a_corriger`) ; un
  blocage d'environnement prouvé va au rapport et la génération continue.
- **Zones exclues du réapprovisionnement** (`cucumber_test_selection`) : écartées des réserves proposées, mais la
  consigne précise qu'elles conviennent aux scénarios sans réapprovisionnement et qu'un emplacement d'un run vert
  est gardé (lot 46 : réserve FAT d'un déplacement d'UM remplacée par une réserve ALS sans destination).

## 10. Spécifiques absents du code testé (décision du 16 décembre 2026 ; mode copie seulement : § 11)

La recopie autonome (§ 8) ramène le Studio de la base du client, parfois en avance sur l'application testée. Cas
d'origine : application 1.9.0, processus de création de vague passé en v3 avec une action livrée en 1.10.0 →
DEPENDENCY_MISSING, 35 échecs sur 60 au run suivant la recopie.

- **Mise de côté** (`cucumber_hors_version`, appelé par `RunGuard.prepare` après chaque restauration ou recopie) : un
  processus qui appelle un composant du client absent du `bundle.list` de la version testée revient, dans la copie
  de test seulement, à sa dernière version valide. Aucun test n'est désactivé. `CUCUMBER_HORS_VERSION=0` désactive.
- **Levée** : automatique quand la version testée contient le composant.
- **Limite** : processus Studio seulement ; le code Java postérieur à la version testée n'est pas concerné.

## 11. Init standard par défaut, sans base client (décision du 18 décembre 2026)

Les applications sont testées AVANT leur installation chez le client : il n'existe pas de base client à copier. Le
mode « configuration copiée » (`config_copiee`, §§ 8 et 10) est déprécié ; il reste actif pour les clients qui l'ont
coché, le temps de les repasser en init standard (option décochée dans le projet, puis init relancée).

Cible :
1. init standard du Cucumber (Standard + clear du client, `run_simple_init`) ;
2. dans la feature d'init du client : processus Studio du dépôt `<client>/studio` (`export.metadata`, un dossier par
   composant) et configuration dont ils dépendent ;
3. génération des tests de la tâche sélectionnée sur ces seules données.

Décisions de l'étape 0 :
- **Configuration sans définition dans les dépôts** (documents et échanges d'édition, champs personnalisés,
  partenaires, paramètres, tâches planifiées : n'existent qu'en base) : créée par des steps idempotents « INIT- »
  dans la feature d'init du client, déduits de ce que les XML Studio exigent ; aucune valeur inventée, ce qui ne peut
  être déduit va au rapport. Pas d'extraction depuis une base.
- **Déploiement Studio** : par l'endpoint REST d'import du Studio, à faire confirmer (absent du poste). L'API Java
  `CustomProcessService.importCustomProcess` refuse un composant dont une dépendance (`action-ref`, `process-ref`,
  `execution-event-ref`) ou le Standard d'origine (`originKey`) n'est pas installé : ordre imposé (configuration →
  règles → processus appelés → processus appelants → listeners). Pas d'insertion SQL dans les tables `kis_custom_*`.

### Mise en œuvre (`tools/cucumber_init_studio.py`, `main.simple_init_studio`, 18 décembre 2026)

- **Découverte (0 token)** : dépôts du client portant un `export.metadata` à la racine, lus par git à la référence
  de la version (`client_ref`), jamais copiés ; manifeste → kind, originKey, description, commentaire.
- **Dépendances par nom**, comme le moteur (`KeyName.getName` : propriétaire et version retirés).
- **Version testée** : même règle que `cucumber_hors_version.missing_components` (composant du `bundle.list` de la
  branche principale absent de celui de la version testée). Le composant qui l'appelle, puis ses appelants, ne sont
  pas importés ; les cycles, composants hors manifeste et surcharges sans `original.xml`/`originKey` non plus.
- **Configuration exigée** : objets cherchés par code naturel littéral (`$<Dépôt>.findByNaturalId("X")` ;
  `RefReportDocs` → document d'édition) et champs personnalisés (`customString1`, entité qui précède si elle
  existe). Un step du projet par catégorie, `INIT- <Client> configuration <catégorie> {string}`.
- **Feature d'init** : bloc délimité (`# >>> …` / `# <<< …`) après l'initialisation globale et les règles du
  Standard, avant les fichiers du module spécifique ; remplacé à l'identique à chaque plan (jamais dupliqué). Un
  module qui reçoit le bloc ne peut plus lancer l'init du Standard telle quelle (copie adaptée).
- **Steps Java** : une classe `Init<Client>StudioSteps.java`, écrite par un appel Claude borné
  (`prompts/cucumber_init_studio.md`) puis contrôlée en Python (`check_java` : expression définie une fois, absente
  du Standard, aucune méthode vide, lecture avant création, endpoint appelé) et compilée ; en cache tant que les
  steps attendus ne changent pas.
- **Non importable** : ligne gardée, commentée sous `# TODO-STUDIO:` ou `# TODO-CONFIG:` avec la raison ; constat
  `studio_non_importe` / `configuration_non_creee` (`etat.json` › `init_studio`, section du bilan).
- **Données des lots** : `init_client.json` reprend les codes créés par les lignes actives du bloc
  (`cucumber_init_data.studio_codes`) ; `cucumber_data_rules` et `cucumber_data_isolation` inchangés.
- **Défauts du mode sans base client** (`cucumber_copied_config.apply_mode_defaults`, seulement si le réglage n'est
  pas renseigné) : `CUCUMBER_VERSION_VALIDEE=0`, `CUCUMBER_STUDIO_FROM_DB=0` (le dépôt studio fait foi). Axe « cas
  réel » de `cucumber_business_rules` non bloquant (avertissements), consignes sans cas réel ; remèdes de
  `cucumber_anticipation_config` formulés sur la configuration des tests. Rien ne change en configuration copiée.
- **Réglages** : `CUCUMBER_INIT_STUDIO=0` désactive ; `CUCUMBER_STUDIO_IMPORT_ENDPOINT` (endpoint confirmé) et
  `CUCUMBER_STUDIO_SOURCE` (où le step lit les fichiers du studio pendant le run) : tant que l'un manque, les
  composants restent sous `TODO-STUDIO`, seule la configuration est créée.

### Limites connues

- Endpoint d'import du Studio non confirmé ; le dépôt studio n'est ni dans le classpath ni dans le checkout du job
  Jenkins : la source des fichiers pendant le run (`CUCUMBER_STUDIO_SOURCE`) reste à décider avec l'endpoint.
- Configuration non référencée par un code littéral (objets cherchés par une méthode du Standard, échanges choisis à
  l'exécution, règles métier, partenaires, paramètres, tâches planifiées du client) : non détectée.
- `originKey` d'une version du Standard différente de celle testée : l'import peut être refusé
  (`StandardComponentNotInstalledException`), signalé par le refus du step au run.
- Un dépôt studio en avance sur l'application (version du client non alignée) écarte des composants : la version du
  dépôt studio doit suivre celle de l'application.
