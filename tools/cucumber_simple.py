"""
Onglet « Cucumber » simplifié : 5 étapes l'une sous l'autre, chacune avec un état, une action principale et un
résultat en une ou deux phrases (0 token ici : ce module ne fait que calculer les états).

États : « a_faire », « en_cours », « ok », « echec », et « bloquee » quand l'étape précédente (obligatoire) n'est
pas OK. L'étape 3 (base de données) est OPTIONNELLE : elle recopie dans le schéma des essais locaux, jamais dans le schéma des
runs Jenkins (cucumber_customer_<slot>) ; elle ne bloque jamais l'étape 4. Exception : option « configuration copiée,
sans purge » du profil client (cucumber_copied_config, dépréciée : l'init standard est le mode par défaut) —
l'étape 3 copie la base du client dans le schéma de test des runs et enregistre la copie de référence ; elle devient
OBLIGATOIRE et l'étape 4 reste bloquée sans référence valide.

Les résultats des étapes sont gardés dans etat.json (« simple » : {depot, base, init, tests}) par
record_step ; aucune valeur propre à un client n'est écrite en dur.
"""
import re
from datetime import datetime

STATES = {"a_faire": "à faire", "en_cours": "en cours", "ok": "OK", "echec": "en échec", "bloquee": "bloquée"}
ICONS = {"a_faire": ":material/radio_button_unchecked:", "en_cours": ":material/hourglass_top:",
         "ok": ":material/check_circle:", "echec": ":material/error:", "bloquee": ":material/lock:"}
STEPS = ((1, "projet", "Projet"), (2, "depot", "Dépôt <client>-cucumber"), (3, "base", "Base de données"),
         (4, "init", "Initialisation"), (5, "tests", "Tests"))
OPTIONAL = {"base"}
INIT_OFF_NOTE = ("Facultative : option « Initialisation » décochée (données du client déjà présentes dans "
                 "l'environnement des runs Jenkins) — l'étape 5 génère et vérifie les tests sans lancer l'init.")


def init_enabled(records: dict) -> bool:
    """Option « Initialisation » de l'onglet (etat.json simple.options.init) : cochée par défaut (projet neuf)."""
    return ((records or {}).get("options") or {}).get("init", True) is not False
COPIED_NOTE = ("Obligatoire (configuration copiée, mode déprécié) : copie de la base du client dans le schéma de test "
               "des runs, puis copie de référence restaurée avant chaque run de vérification. Décochez l'option du "
               "projet pour repasser en init standard, le mode par défaut.")
OPTIONAL_NOTE = ("Optionnelle : recopie dans un schéma dédié aux essais locaux (cucumber_local_<client>), jamais "
                 "dans un schéma des runs Jenkins (cucumber_customer_<n>) ; l'agent ne le lit que si vous le "
                 "choisissez. L'étape ne bloque pas l'initialisation.")


def record_step(state: dict, step: str, status: str, result: str, detail: dict = None) -> dict:
    """Résultat d'une étape ajouté à l'état (« simple ») : {etat, resultat, detail, date}."""
    entry = {"etat": status, "resultat": result, "detail": detail or {},
             "date": datetime.now().isoformat(timespec="seconds")}
    state.setdefault("simple", {})[step] = entry
    return entry


def version_line(deduction: dict) -> str:
    """« Version client v1.3 → Standard 26.24 » ('' si la version du client n'est pas choisie)."""
    client_version = (deduction or {}).get("version_client") or ""
    standard = ((deduction or {}).get("standard") or {}).get("version") or ""
    if not client_version:
        return ""
    return f"Version client {client_version} → Standard {standard or 'non déterminé'}"


# Prérequis des étapes suivantes, contrôlés dès l'étape 1 : (variables, message)
PREREQUISITES = (
    (("MAVEN_REPOSITORY_URL",), "MAVEN_REPOSITORY_URL (dépôt Nexus des versions publiées de la bibliothèque Cucumber, "
                                "lu à l'étape 2)"),
    (("MAVEN_REPOSITORY_USER", "MAVEN_REPOSITORY_PASSWORD"), "identifiants Nexus MAVEN_REPOSITORY_USER et "
                                                             "MAVEN_REPOSITORY_PASSWORD"),
    (("BITBUCKET_WRITE_TOKEN",), "BITBUCKET_WRITE_TOKEN (jeton réservé aux écritures sur <client>-cucumber ; "
                                 "BITBUCKET_HTTP_TOKEN reste en lecture)"),
)


def missing_prerequisites(env: dict = None) -> list:
    """Prérequis absents de la configuration (messages), lus dans `env` (défaut : variables d'environnement)."""
    import os
    env = os.environ if env is None else env
    return [message for names, message in PREREQUISITES if not all((env.get(n) or "").strip() for n in names)]


def project_step(deduction: dict, ready: bool, missing: list = ()) -> dict:
    """
    Étape 1 : OK quand la version du Standard est déterminée pour la version du client choisie et que les prérequis
    des étapes suivantes (`missing`, missing_prerequisites) sont renseignés.
    """
    if not ready:
        return {"etat": "a_faire", "resultat": "Renseignez le projet Bitbucket du client."}
    line = version_line(deduction)
    version = (deduction or {}).get("version_client", "")
    if ((deduction or {}).get("standard") or {}).get("version"):
        if missing:
            return {"etat": "echec", "version": version,
                    "resultat": f"{line}. À renseigner dans l'onglet Configuration avant l'étape 2 : "
                                + " ; ".join(missing) + "."}
        return {"etat": "ok", "resultat": line + ".", "version": version}
    if line:
        return {"etat": "echec", "resultat": f"{line} : la version du Standard n'a pas pu être déduite de cette "
                                             f"version du client."}
    return {"etat": "a_faire", "resultat": "Choisissez la version du client."}


def states(project: dict, records: dict, copied: dict = None) -> list:
    """
    États des 5 étapes : [{numero, cle, titre, etat, resultat, optionnelle, detail}]. `project` : état de
    l'étape 1 (project_step) ; `records` : etat.json « simple ». Une étape obligatoire non OK bloque les étapes
    obligatoires suivantes ; l'étape optionnelle est bloquée seulement si l'étape 1 ou 2 n'est pas OK. `copied` :
    {"actif", "probleme", "auto"} du mode configuration copiée — actif, l'étape 3 est obligatoire et n'est OK qu'avec
    une copie de référence valide (sinon « à faire », avec la raison) ; `auto` : copie périmée que l'agent refait seul
    avant le prochain run (recopie autonome) — l'étape garde son état, la raison est affichée.
    """
    from tools.cucumber_repo_setup import branch_version_line, version_line as line_of
    copied_mode = bool((copied or {}).get("actif"))
    optional = (OPTIONAL - ({"base"} if copied_mode else set())) | (
        {"init"} if not init_enabled(records) else set())
    out, previous_ok = [], True
    wanted = line_of((project or {}).get("version", ""))
    depot_branch = (((records or {}).get("depot") or {}).get("detail") or {}).get("branche", "")
    for number, key, title in STEPS:
        record = project if key == "projet" else (records or {}).get(key) or {}
        status = record.get("etat") or "a_faire"
        result = record.get("resultat") or ""
        branch = (record.get("detail") or {}).get("branche", "")
        # Résultat obtenu pour une autre version du client (version changée depuis) : à refaire, jamais affiché
        # comme celui de la version choisie
        stale = ""
        if key == "depot" and branch and wanted and branch_version_line(branch) != wanted:
            stale = f"la branche {branch} n'est pas celle de la version {wanted}"
        elif key != "projet" and key != "depot" and branch and depot_branch and branch != depot_branch:
            stale = f"résultat obtenu sur la branche {branch}, la branche de la version est {depot_branch}"
        if stale and record.get("etat"):
            status, result = "a_faire", f"Version changée ({stale}) : relancez l'étape."
            record = {**record, "detail": {k: v for k, v in (record.get("detail") or {}).items() if k != "plan"}}
        if key == "base" and copied_mode and (copied or {}).get("probleme") and status != "en_cours":
            if copied.get("auto") and status == "ok":
                result = (f"Copie à refaire ({copied['probleme']}) : l'agent la refait seul, depuis la même source, "
                          f"avant le prochain run.")
            else:
                status, result = "a_faire", f"Configuration copiée : {copied['probleme']}."
        if not previous_ok:
            status = "bloquee"
            result = "Se débloque quand l'étape précédente est OK."
        if key == "base" and copied_mode and not result:
            result = COPIED_NOTE
        elif key in optional and key == "base" and not result:
            result = OPTIONAL_NOTE
        if key == "init" and key in optional and status != "bloquee":
            result = INIT_OFF_NOTE + (f" Dernier résultat : {result}" if result else "")
        out.append({"numero": number, "cle": key, "titre": title, "etat": status, "resultat": result,
                    "optionnelle": key in optional, "detail": record.get("detail") or {}})
        if key not in optional:
            previous_ok = previous_ok and status == "ok"
    return out


def label(step: dict, client: str = "") -> str:
    """Titre affiché : « 2. Dépôt acme-cucumber — OK »."""
    title = step["titre"].replace("<client>", client or "<client>")
    return f"{step['numero']}. {title}" + (" (optionnelle)" if step["optionnelle"] else "") + \
        f" — {STATES[step['etat']]}"


# Tickets de montée de version (épopées EPO « Montée de version 26.22 »…) : leurs commits touchent les fichiers de
# toutes les tâches ; ils ne décrivent aucune fonctionnalité et ne servent jamais de libellé
_UPGRADE = re.compile(r"mont[ée]es?\s+(de\s+)?versions?|\bMDV\b|\bupgrade\b|passage\s+en\s+(java|v?\d)", re.I)


def is_upgrade_ticket(ticket: dict) -> bool:
    return bool(_UPGRADE.search(ticket.get("titre") or ""))


def ticket_of(links: list) -> dict:
    """
    Ticket affiché pour une tâche : premier lien du projet SPEC, à défaut le premier lien ; jamais un ticket de
    montée de version.
    """
    links = [l for l in links or [] if l.get("cle") and not is_upgrade_ticket(l)]
    return next((l for l in links if l["cle"].upper().startswith("SPEC-")), links[0] if links else {})


def feature_choices(inventory: dict, profile: dict, links: dict = None) -> list:
    """
    Fonctionnalités proposées à l'étape 5 : [{id, ticket, libelle}], hors modules décochés. Libellé « SPEC-1234 —
    titre du ticket Jira (MODULE) » quand un ticket est lié à la tâche par une preuve (commit ou référence dans ses
    fichiers, cucumber_coverage.verify_ticket_links), à défaut le ticket rapproché par mots-clés à l'inventaire,
    marqué « ticket probable », sinon « MODULE — titre métier (aucun ticket lié) ». Tâches avec
    ticket d'abord, triées par clé ; puis les autres par module et titre.
    """
    from tools import cucumber_coverage, cucumber_modules
    codes = cucumber_modules.codes(profile)
    out = []
    for spec in (inventory or {}).get("specifiques") or []:
        if cucumber_modules.task_excluded(spec, profile):
            continue
        found = sorted(cucumber_modules.task_modules(spec, codes)) if codes else []
        module = found[0] if found else cucumber_coverage.module_of(spec)
        linked = [l for l in (links or {}).get(spec["id"]) or [] if l.get("cle") and not is_upgrade_ticket(l)]
        ticket = ticket_of(linked)
        others = [l["cle"] for l in linked if l["cle"] != ticket.get("cle")]
        probable = {} if ticket else ticket_of([{"cle": k, "titre": t} for k, t in
                                                cucumber_coverage.candidate_tickets(spec).items()])
        if ticket:
            label = f"{ticket['cle']} — {cucumber_coverage.strip_status(ticket.get('titre', ''))} ({module})"
        elif probable:
            # Rapprochement par mots-clés de l'inventaire, sans preuve : signalé comme tel
            ticket = probable
            label = f"{ticket['cle']} — {ticket.get('titre', '')} ({module}, ticket probable)"
        else:
            label = f"{module} — {cucumber_coverage.business_title(spec)} (aucun ticket lié)"
        out.append({"id": spec["id"], "module": module, "ticket": ticket.get("cle", ""), "libelle": label,
                    "titre": ticket.get("titre", ""), "probable": bool(probable), "autres": others})
    # Un ticket = une ligne : ses tâches (plusieurs dossiers ou processus d'une même fonctionnalité) regroupées,
    # générées ensemble (identifiant « a,b »)
    grouped, seen = [], {}
    for item in out:
        if not item["ticket"]:
            grouped.append(item)
            continue
        if item["ticket"] not in seen:
            seen[item["ticket"]] = {**item, "ids": [item["id"]], "modules": [item["module"]],
                                    "autres": list(item["autres"])}
            grouped.append(seen[item["ticket"]])
            continue
        entry = seen[item["ticket"]]
        entry["ids"].append(item["id"])
        entry["autres"] += [k for k in item["autres"] if k not in entry["autres"]]
        if item["module"] not in entry["modules"]:
            entry["modules"].append(item["module"])
        entry["probable"] = entry["probable"] and item["probable"]
    for entry in (e for e in grouped if e.get("ids")):
        entry["id"] = ",".join(entry["ids"])
        title = cucumber_coverage.strip_status(entry["titre"])
        extra = f", {len(entry['ids'])} tâches" if len(entry["ids"]) > 1 else ""
        also = f" ; aussi {', '.join(entry['autres'][:4])}" if entry.get("autres") else ""
        entry["libelle"] = (f"{entry['ticket']} — {title} ({', '.join(entry['modules'])}{extra}"
                            + (", ticket probable" if entry["probable"] else "") + also + ")")
    out = [{k: v for k, v in e.items() if k not in ("ids", "modules", "titre", "probable", "autres")}
           for e in grouped]

    def key(f: dict) -> tuple:
        number = re.search(r"-(\d+)$", f["ticket"])
        return (0, f["ticket"].split("-")[0], int(number.group(1)) if number else 0, "") if f["ticket"] else \
            (1, f["module"].lower(), 0, f["libelle"].lower())
    return sorted(out, key=key)


# ---------------------------------------------------------------------------
# « Détail technique » lisible (jamais un objet replié)
# ---------------------------------------------------------------------------

DETAIL_LABELS = (
    ("projet", "Projet Bitbucket"), ("depot", "Dépôt"), ("branche", "Branche"),
    ("branche_agent", "Branche de l'agent (seule branche où il écrit)"), ("patch", "Patch à appliquer"),
    ("commit", "Commit"),
    ("bibliotheque", "Bibliothèque Cucumber"), ("choix_bibliotheque", "Choix de la bibliothèque"),
    ("compilation", "Compilation"), ("clear", "Clear retenu"), ("preuves_clear", "Preuves du clear"),
    ("init", "Init"), ("tags", "Tags lancés"), ("build", "Build Jenkins"), ("builds", "Builds Jenkins"),
    ("standard_indisponible", "Init du Standard non lancée par le job (copie adaptée)"), ("scenarios", "Scénarios"),
    ("ecarts_standard", "Écarts avec l'init du Standard"), ("remarques", "Remarques"),
    ("sauvegarde", "Sauvegarde"), ("message", "Message"), ("erreur", "Erreur"), ("erreurs", "Erreurs"),
)
HIDDEN_DETAIL = {"plan", "fonctionnalites", "correction"}


def _text(value) -> str:
    if isinstance(value, dict):
        return " ; ".join(f"{k} : {_text(v)}" for k, v in value.items() if v not in ("", None, [], {}))
    if isinstance(value, (list, tuple)):
        return " ; ".join(_text(v) for v in value if v not in ("", None))
    return str(value)


def detail_lines(detail: dict) -> list:
    """
    Détail technique d'une étape en lignes lisibles : [(libellé, texte, liste)] ; `liste` : éléments affichés un
    par ligne (erreurs, remarques, preuves), sinon None. Ordre fixe des clés connues, puis les autres.
    """
    detail = {k: v for k, v in (detail or {}).items() if k not in HIDDEN_DETAIL and v not in ("", None, [], {})}
    labels = dict(DETAIL_LABELS)
    keys = [k for k, _ in DETAIL_LABELS if k in detail] + [k for k in detail if k not in labels]
    out = []
    for key in keys:
        value = detail[key]
        label = labels.get(key) or key.replace("_", " ").capitalize()
        if isinstance(value, (list, tuple)):
            out.append((label, f"{len(value)} élément(s)" if len(value) > 1 else _text(value),
                        [_text(v) for v in value] if len(value) > 1 else None))
        else:
            out.append((label, _text(value), None))
    return out


# ---------------------------------------------------------------------------
# Étape 5 : résultat d'une fonctionnalité générée puis vérifiée
# ---------------------------------------------------------------------------

def feature_result(state: dict, spec_id: str, label: str = "") -> dict:
    """
    Résultat de la dernière génération de `spec_id` (lots de etat.json) : {id, libelle, vert, resultat}. Vert :
    couvert, et chaque scénario écrit vérifié pertinent par exécution (jamais par la seule compilation).
    """
    lot = next((l for l in reversed((state or {}).get("lots") or []) if spec_id in (l.get("ids") or [])), None)
    out = {"id": spec_id, "libelle": label or spec_id, "vert": False}
    if not lot:
        return {**out, "resultat": "Aucune génération trouvée pour cette fonctionnalité."}
    result = next((r for r in lot.get("resultats") or [] if r.get("id") == spec_id), {})
    status = result.get("statut") or lot.get("statut") or ""
    if lot.get("statut") == "erreur_compilation":
        error = (lot.get("erreur") or "").strip()
        return {**out, "resultat": ("Tests écrits, mais la compilation échoue après toutes les corrections : rien n'a "
                                    "été vérifié." + (f" Erreur : {error}" if error else ""))[:400]}
    if status != "couvert":
        why = result.get("resume") or result.get("raison") or "aucun scénario écrit"
        return {**out, "resultat": f"Non couverte : {why}"[:400]}
    files = set(result.get("fichiers") or [])
    runs = [s for s in ((lot.get("execution") or {}).get("scenarios") or {}).values()
            if (s.get("id") or "").split("::", 1)[0] in files]
    if not runs:
        message = (lot.get("execution") or {}).get("message") or "aucune exécution"
        return {**out, "resultat": f"Scénarios écrits, non vérifiés : {message}"[:400]}
    passed = [s for s in runs if s.get("statut") == "pertinent"]
    if len(passed) == len(runs):
        build = next((s.get("build") for s in runs if s.get("build")), "")
        return {**out, "vert": True, "resultat": f"{len(runs)} scénario(s) vérifié(s) pertinent(s) par exécution"
                                                 + (f" ({build})" if build else "") + "."}
    first = next(s for s in runs if s.get("statut") != "pertinent")
    return {**out, "resultat": f"{len(passed)}/{len(runs)} scénario(s) vérifié(s) : {first.get('statut')} — "
                               f"{first.get('motif') or ''}"[:400]}


def generation_mode(state: dict, ids: str, renew: bool = False) -> list:
    """
    Options de main.py pour une ligne de l'étape 5 : nouvelle génération seulement sur demande confirmée (`renew`) ou
    s'il n'existe aucune génération ; test déjà écrit pour toutes ses tâches → « --reprise » (vérifié puis corrigé,
    jamais régénéré) ; sinon « --complete » (génération conservée, nouveau lot).
    """
    from tools import cucumber_tools
    if renew or not (state or {}).get("lots"):
        return []
    wanted = [i for i in (ids or "").split(",") if i]
    if wanted and all(cucumber_tools.latest_written_lot(state, i) for i in wanted):
        return ["--reprise"]
    return ["--complete"]


def spec_cost(client: str, ids: str) -> float:
    """Coût cumulé (USD) des appels Claude d'une ligne de l'étape 5, toutes générations et reprises confondues."""
    from tools import cucumber_cost
    return sum(cucumber_cost.spec_total(client, i) for i in (ids or "").split(",") if i)


def lots_signature(state: dict, ids: str) -> str:
    """Empreinte des lots qui concernent `ids` (début de la génération, statuts, résultats) : inchangée = rien de neuf."""
    import json
    wanted = {i for i in (ids or "").split(",") if i}
    lots = [{k: lot.get(k) for k in ("numero", "statut", "resultats", "execution")}
            for lot in (state or {}).get("lots") or [] if wanted & set(lot.get("ids") or [])]
    return json.dumps({"debut": (state or {}).get("debut"), "lots": lots}, sort_keys=True, default=str)


def group_result(state: dict, ids: str, label: str = "") -> dict:
    """Résultat d'une ligne (ticket à plusieurs tâches « a,b ») : verte si toutes ses tâches le sont."""
    parts = [feature_result(state, i, label) for i in ids.split(",") if i]
    if len(parts) == 1:
        return {**parts[0], "id": ids}
    green = [p for p in parts if p["vert"]]
    first = next((p for p in parts if not p["vert"]), None)
    return {"id": ids, "libelle": label or ids, "vert": not first,
            "resultat": f"{len(green)}/{len(parts)} tâche(s) verte(s)" + (f" — {first['resultat']}" if first else ".")}


def merge_features(previous: list, current: list) -> list:
    """Lignes de l'étape 5 : les nouvelles remplacent les anciennes de même id, ordre d'arrivée conservé."""
    ids = {line["id"] for line in current}
    return [line for line in previous or [] if line.get("id") not in ids] + list(current)


# ---------------------------------------------------------------------------
# Étape 5 : vue de couverture (ce qui est déjà couvert par un test, ce qui ne l'est pas)
# ---------------------------------------------------------------------------

COVERAGE_STATES = {"a_corriger": "⚠️ À corriger", "non_couverte": "⭕ Non couverte", "couverte": "✅ Couverte",
                   "sans_objet": "▫️ Sans objet", "non_testable": "⛔ Non testable (version testée)"}


def _build_number(value) -> int:
    found = re.search(r"(\d+)/?$", str(value or ""))
    return int(found.group(1)) if found else 0


def last_full_run(client: str) -> dict:
    """
    Dernier run complet importé (tous les scénarios du client, run de livraison) : {numero, build, url, resultats}
    ; {} s'il n'y en a pas. Les imports sont parcourus du plus récent au plus ancien.
    """
    from tools import cucumber_import
    for entry in sorted(cucumber_import.load_index(client).get("imports") or [], key=lambda e: -int(e["numero"])):
        analysis = cucumber_import.load_analysis(client, entry["numero"])
        if analysis.get("run_complet"):
            return {"numero": entry["numero"], "build": _build_number(entry.get("build") or analysis.get("build")),
                    "url": entry.get("url") or "", "resultats": analysis.get("resultats") or {}}
    return {}


# Cause commune d'un run complet : un même échec (même step, même message aux nombres près) dans au moins
# COMMON_CAUSE_MIN_SCENARIOS scénarios répartis sur au moins COMMON_CAUSE_MIN_FEATURES fichiers .feature. Un tel échec
# en masse vient de l'environnement du run (copie de référence, déploiement, step partagée) et non du test d'une
# fonctionnalité : il ne fait pas repasser « à corriger » une fonctionnalité vérifiée verte par son lot.
COMMON_CAUSE_MIN_SCENARIOS = 5
COMMON_CAUSE_MIN_FEATURES = 3


def _cause_key(result: dict) -> tuple:
    """Clé de regroupement d'un échec : step et première ligne du message, nombres masqués (identifiants du run)."""
    message = (result.get("message") or "").strip().splitlines()[0:1]
    return tuple(re.sub(r"\d+", "#", text.strip()) for text in (result.get("step") or "", message[0] if message else ""))


def common_causes(full_run: dict) -> dict:
    """
    Causes communes du run complet `full_run` : {clé de cause: {step, message, scenarios, fichiers}} pour les échecs
    identiques assez nombreux et répartis sur assez de features (COMMON_CAUSE_MIN_*) ; {} sinon.
    """
    groups = {}
    for key, result in ((full_run or {}).get("resultats") or {}).items():
        if result.get("statut") != "echoue":
            continue
        group = groups.setdefault(_cause_key(result), {"step": result.get("step") or "",
                                                       "message": result.get("message") or "",
                                                       "scenarios": 0, "fichiers": set()})
        group["scenarios"] += 1
        group["fichiers"].add(key.split("::", 1)[0])
    return {k: {**g, "fichiers": len(g["fichiers"])} for k, g in groups.items()
            if g["scenarios"] >= COMMON_CAUSE_MIN_SCENARIOS and len(g["fichiers"]) >= COMMON_CAUSE_MIN_FEATURES}


def _full_run_failure(lots: list, full_run: dict, causes: dict = None) -> tuple:
    """
    (échec, note) au dernier run complet pour les fichiers .feature écrits par `lots`. `échec` : premier scénario en
    échec qui ne relève pas d'une cause commune du run (`causes`, common_causes) ; `note` : phrase quand les seuls
    échecs sont dus à une cause commune (la fonctionnalité reste couverte, la cause est signalée). ('', '') si un lot
    a été vérifié après ce run (son résultat est plus récent) ou si rien n'échoue.
    """
    if not full_run:
        return "", ""
    lot_builds = [_build_number(s.get("build")) for lot in lots
                  for s in ((lot.get("execution") or {}).get("scenarios") or {}).values()]
    if lot_builds and max(lot_builds) > full_run["build"]:
        return "", ""
    causes = common_causes(full_run) if causes is None else causes
    files = {f for lot in lots for f in lot.get("fichiers") or [] if f.endswith(".feature")}
    failed = [(k.split("::", 1)[1], r) for k, r in full_run["resultats"].items()
              if k.split("::", 1)[0] in files and r.get("statut") == "echoue"]
    own = [(title, r) for title, r in failed if _cause_key(r) not in causes]
    if own:
        title, result = own[0]
        more = f" (+{len(own) - 1} autre(s))" if len(own) > 1 else ""
        return (f"Échoue au dernier run complet (build {full_run['build']}) : « {title} »{more} — "
                f"{result.get('step') or result.get('message') or 'échec'}"), ""
    if failed:
        cause = causes[_cause_key(failed[0][1])]
        return "", (f"{len(failed)} scénario(s) en échec au run complet (build {full_run['build']}) sur une cause "
                    f"commune à {cause['scenarios']} scénarios de {cause['fichiers']} features "
                    f"(« {cause['step'] or cause['message']} ») : environnement ou paramétrage du run, pas ce test.")
    return "", ""


def task_states(rows: list) -> dict:
    """
    État de chaque tâche dans la vue détaillée (cucumber_coverage.coverage_rows) : {id: {etat, cause, scenarios}}.
    `vert` = scénarios actifs verts au dernier run importé (tests de l'agent ou tests existants rattachés).
    """
    return {r["id"]: {"etat": r["etat"], "cause": r.get("cause") or "",
                      "scenarios": len({s["id"] for s in r.get("scenarios") or []})} for r in rows or []}


# États de la vue détaillée qui ne comptent pas dans leur fonctionnalité : rien à tester sur la version testée
_NOT_COUNTED = ("non_testable", "hors_perimetre")


def coverage_rows(state: dict, features: list, full_run: dict = None, tasks: dict = None) -> list:
    """
    Une ligne par fonctionnalité de l'étape 5 : {id, libelle, etat, resultat}. `etat` : « couverte » (toutes ses
    tâches comptées sont vertes), « a_corriger » (un test existe mais une tâche n'est pas verte), « non_couverte »
    (aucun test écrit), « sans_objet » ou « non_testable » (aucune tâche à tester sur la version testée : hors du
    total, coverage_counts).
    Tâche verte : son dernier lot écrit est vert (même règle que la relance de main.py, cucumber_tools.mark_reprise :
    lot_green), OU elle est verte dans la vue détaillée (`tasks`, task_states : scénarios verts au dernier run
    importé, tests existants rattachés compris). Une fonctionnalité verte par ses lots dont un scénario échoue au
    dernier run complet (`full_run`, last_full_run) plus récent passe « à corriger », sauf cause commune du run
    (common_causes) : elle reste couverte et la cause est signalée.
    Tâches NON COMPTÉES dans leur fonctionnalité (même règle que la vue détaillée) : sans objet prouvé
    (cucumber_tools.sans_objet_proof ou état « sans_objet » de `tasks`), non testable aujourd'hui (code absent de la
    version testée, blocage prouvé) ou hors périmètre. Une tâche couverte par une autre (« en_attente ») reste comptée :
    elle passe verte avec la tâche qui la couvre.
    Ordre : à corriger, non couvertes, couvertes, sans objet, non testables ; ordre de `features` conservé dans
    chaque groupe.
    """
    from tools import cucumber_tools
    tasks = tasks or {}
    causes = common_causes(full_run)
    results = cucumber_tools.latest_results(state or {})
    rows = []
    for feature in features or []:
        ids = [i for i in feature["id"].split(",") if i]
        row = {"id": feature["id"], "libelle": feature["libelle"]}
        task = lambda i: tasks.get(i) or {}  # noqa: E731
        # Résultat propre de la tâche : un lot partagé avec une autre tâche a pu écrire des fichiers pour celle-ci
        proofs = {i: cucumber_tools.sans_objet_proof(results.get(i))
                  or (task(i).get("cause") or "aucun comportement propre" if task(i).get("etat") == "sans_objet"
                      else "") for i in ids}
        blocked = {i: task(i).get("cause") or task(i).get("etat") for i in ids
                   if not proofs[i] and task(i).get("etat") in _NOT_COUNTED}
        if ids and all(proofs[i] or i in blocked for i in ids):
            if not blocked:
                rows.append({**row, "etat": "sans_objet", "resultat": "Sans objet (aucun comportement propre à "
                                                                      "tester) : " + proofs[ids[0]]})
            else:
                first = next(i for i in ids if i in blocked)
                rows.append({**row, "etat": "non_testable",
                             "resultat": "Non testable sur la version testée : " + str(blocked[first])})
            continue
        left = len(ids) - len([i for i in ids if not proofs[i] and i not in blocked])
        aside = (f" ({left} tâche(s) non testable(s) ou sans objet non comptée(s).)" if left else "")
        ids = [i for i in ids if not proofs[i] and i not in blocked]
        run_green = {i for i in ids if task(i).get("etat") == "vert"}
        lots = {i: cucumber_tools.latest_written_lot(state or {}, i) for i in ids}
        if not any(lots.values()) and not run_green:
            waiting = next((task(i)["cause"] for i in ids if task(i).get("etat") == "en_attente"
                            and task(i).get("cause") and len(ids) == 1), "")
            rows.append({**row, "etat": "non_couverte", "resultat": (waiting or "Aucun test pour l'instant.") + aside})
            continue
        red = [i for i in ids if i not in run_green and not (lots[i] and cucumber_tools.lot_green(lots[i], i))]
        checked = [lots[i] for i in ids if lots[i] and i not in run_green]
        failure, note = ("", "") if red or not checked else _full_run_failure(checked, full_run, causes)
        if failure:
            # Lot vert pour main.py (--reprise ne le relancerait pas) : corrigé depuis cet import (--from-import)
            rows.append({**row, "etat": "a_corriger", "resultat": failure + aside, "import": full_run["numero"]})
            continue
        if not red:
            scenarios = {(lot["numero"], k) for i, lot in lots.items() if lot and i not in run_green
                         for k in cucumber_tools.spec_lot_tags(lot, i)}
            count = len(scenarios) + sum(task(i).get("scenarios") or 0 for i in run_green)
            rows.append({**row, "etat": "couverte",
                         "resultat": f"{count} scénario(s) vert(s), vérifié(s) par exécution."
                                     + (f" {note}" if note else "") + aside})
            continue
        if task(red[0]).get("etat") == "en_attente":
            detail = {"vert": False, "resultat": task(red[0]).get("cause") or "Couverte par une autre tâche."}
        elif lots[red[0]]:
            detail = feature_result(state, red[0])
        else:
            detail = {"vert": False, "resultat": "Aucun test pour cette tâche."}
        why = ("Scénarios verts, mais le nettoyage n'est pas encore prouvé (deux runs sans restauration)."
               if detail["vert"] else detail["resultat"])
        prefix = f"{len(ids) - len(red)}/{len(ids)} tâche(s) verte(s) — " if len(ids) > 1 else ""
        rows.append({**row, "etat": "a_corriger", "resultat": prefix + why + aside})
    order = list(COVERAGE_STATES)
    return sorted(rows, key=lambda r: order.index(r["etat"]))


def coverage_counts(rows: list) -> dict:
    """Nombre de fonctionnalités par état : {couverte, a_corriger, non_couverte, sans_objet, non_testable, total} ;
    total hors sans objet et non testables (rien à tester sur la version testée)."""
    counts = {key: sum(1 for r in rows if r["etat"] == key) for key in COVERAGE_STATES}
    return {**counts, "total": len(rows) - counts["sans_objet"] - counts["non_testable"]}


# Schéma des runs Jenkins attribué à chaque build : le job prend un slot libre du pool (« Build running on slot N »)
# et joue les tests sur le schéma de ce slot (cucumber_customer_<N>), partagé par les runs de tous les clients. Le
# conteneur « dropschema » ne recrée que le schéma des tests du Standard (cucumber_spec_<N>), jamais celui du slot :
# il ne prouve rien ici. Lu dans les consoles des builds du client (0 token).
_REBUILT_MARKERS = (re.compile(r"\bBuild running on slot \d+", re.I),)


def rebuilt_environment(consoles: list) -> str:
    """Preuve que les runs Jenkins prennent un slot du pool (premier indice trouvé dans les consoles) ; '' sinon."""
    for text in consoles or []:
        for marker in _REBUILT_MARKERS:
            found = marker.search(text or "")
            if found:
                return found.group(0)
    return ""


def no_init_warning(proof: str, db_target: str = "", db_schema: str = "") -> str:
    """
    Avertissement « sans init » quand les runs prennent un slot du pool : ce qui est lu dans la base de test n'est
    garanti ni dans le schéma du slot obtenu par le run, ni d'un run à l'autre ; propose de cocher l'initialisation
    ou la configuration copiée. '' sans preuve.
    """
    if not proof:
        return ""
    where = f" ({db_target}{', schéma ' + db_schema if db_schema else ''})" if db_target or db_schema else ""
    return (f"Sans initialisation, sur un environnement à slots partagés (console Jenkins : « {proof} ») : les "
            f"données lues dans la base de test{where} ne sont PAS garanties dans l'environnement du run. Chaque run "
            f"prend un slot libre et joue les tests sur son schéma (cucumber_customer_<slot>), qui n'est pas forcément "
            f"celui lu, et que les runs d'autres clients modifient ou purgent entre deux runs. Les tests qui "
            f"s'appuient sur elles échoueront ou ne prouveront rien : cochez « Initialisation de l'environnement » "
            f"pour que l'init les crée à chaque run, ou « Configuration copiée, sans purge » (étape 1) pour restaurer "
            f"la configuration du client avant chaque run.")


def client_no_init_warning(client_name: str) -> str:
    """
    no_init_warning pour un client : consoles Jenkins de ses derniers builds (cache de vérification) et base de test
    lue par l'agent (profil « cucumber » de la connexion : cible et schéma, sans mot de passe).
    """
    import os
    from agent_socle import db_tools
    from tools.cucumber_tools import cache_dir
    folder = os.path.join(cache_dir(client_name), "verification")
    names = [n for n in os.listdir(folder) if n.endswith("console.txt")] if os.path.isdir(folder) else []
    consoles = []
    for name in sorted(names, key=lambda n: -os.path.getmtime(os.path.join(folder, n)))[:5]:
        with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as f:
            consoles.append(f.read(200_000))
    proof = rebuilt_environment(consoles)
    if not proof:
        return ""
    previous = db_tools.set_profile("cucumber")
    try:
        config = db_tools.get_db_config()
        configured = bool(config.get("host") or config.get("name"))
        target, schema = (db_tools.describe_db_target(), config.get("schema", "")) if configured else ("", "")
    finally:
        db_tools.set_profile(previous)
    return no_init_warning(proof, target, schema)


def running_run(holder: dict, labels: dict, journal_lines: list, now: datetime = None) -> dict:
    """
    Run en cours sur le client, en clair pour l'IHM : {quoi, duree, etape}. holder : verrou de main.py
    (cucumber_lock.holder, {} si aucun run) ; labels : {id de spec: libellé} ; journal_lines : fin du journal du run.
    """
    if not holder:
        return {}
    command = holder.get("commande") or ""
    match = re.search(r"--specifics\s+(\S+)", command)
    names = list(dict.fromkeys(labels.get(i, i) for i in (match.group(1).split(",") if match else []) if i))
    what = ", ".join(names) or ("run d'initialisation" if "--init-only" in command else "génération Cucumber")
    try:
        seconds = int(((now or datetime.now()) - datetime.fromisoformat(holder.get("debut") or "")).total_seconds())
        duration = f"{seconds // 3600} h {seconds % 3600 // 60:02d} min" if seconds >= 3600 else f"{seconds // 60} min"
    except ValueError:
        duration = ""
    step = ""
    for line in reversed(journal_lines or []):
        # Dernière ligne parlante : ni séparateur ni ligne du relais, sans le préfixe technique « [TAG] »
        text = re.sub(r"^\[[^\]]+\]\s*", "", line.strip().strip("=").strip())
        if text and not line.lstrip().startswith("====="):
            step = text if len(text) <= 160 else text[:160].rsplit(" ", 1)[0] + "…"
            break
    return {"quoi": what, "duree": duration, "etape": step}
