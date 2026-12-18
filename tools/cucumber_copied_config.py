"""
Mode « configuration copiée, sans purge » (option du profil client, désactivée par défaut) : les tests tournent dans
la configuration réelle du client, copiée de sa base dans le schéma de test des runs Jenkins.

DÉPRÉCIÉ (décision du 18 décembre 2026, CLAUDE.md § 11) : les applications sont testées AVANT leur installation chez
le client, il n'existe donc pas de base client à copier. Le mode par défaut est l'init standard (Standard + clear du
client, puis configuration et processus Studio du client créés par l'init). Ce mode reste en place pour les clients
qui l'ont activé, le temps de les repasser en init standard ; il n'est plus à proposer pour un nouveau client.

Faits sur le job des runs (Jenkinsfile CUCUMBER_CUSTOMER) qui fondent ce mode :
- aucun paramètre ne choisit le slot : `lock(label: 'CUCUMBER_CUSTOMER', quantity: 1)` prend une ressource libre,
  le slot N est le suffixe de son nom et le schéma de l'application et des tests est <préfixe>_N ;
- la console l'annonce dès le début du build (« Build running on slot N »), avant le démarrage de l'application ;
- le conteneur d'init « dropschema » ne recrée que le schéma des tests du Standard (cucumber_spec_N), jamais le
  schéma client du slot : une copie restaurée avant le run y est encore au démarrage.

Déroulé :
1. option du profil (« config_copiee ») et schéma de test des runs (« schema_copie », vide = CUCUMBER_DB_SCHEMA) ;
2. étape 3 : copie de la base du client dans ce schéma (sauvegarde du schéma remplacé), puis instantané
   « référence » (pg_dump du schéma copié, dans le cache du client) avec date, source, version de l'application et
   codes de référence lus dans la copie ; sans référence valide, l'étape 4 reste bloquée ;
3. init : aucun clear, aucune purge, aucune initialisation globale ; seuls restent actifs les steps sans effet
   destructeur nécessaires aux tests (désactivation de jobs, branchement sur les services de l'environnement de
   test — ENV_CONNECTION_STEPS —, contrôles en lecture seule) — copied_feature ;
4. avant chaque run lancé par l'agent : restauration de la référence (pg_restore, journalisée), Jenkins libre
   (jenkins_tools.run_exclusive) ; après le démarrage, schéma du run lu dans la console : un autre schéma arrête
   le build (« le run n'utilise pas le schéma copié (schéma <N>) ») — RunGuard ;
5. changement de version de l'application ou de la base source (déploiements, données de paramétrage) : référence
   invalidée ; l'agent refait lui-même la copie depuis la même source avant le run (recopie autonome,
   autonomous_recopy ; CUCUMBER_COPIE_AUTO=0 : nouvelle copie demandée à l'étape 3) ;
6. bilan de chaque run : mode, date de la référence, schéma vérifié, restauration faite (bilan_line).

Garde-fous : lecture seule sur la base du client ; écriture seulement dans le schéma de test du profil, jamais
pendant un build ; mots de passe hors des journaux (db_restore). Aucune valeur propre à un client dans ce module.
"""
import os
import re
import time
from datetime import datetime

OPTION = "config_copiee"
SCHEMA_FIELD = "schema_copie"
REFERENCE_KEY = "reference_copie"
LABEL = "Configuration copiée, sans purge"
WARNING = "Les runs ne repartent pas d'un état propre : la copie est restaurée avant chaque run de vérification."
DEPRECATED = ("Mode déprécié : les applications sont testées avant leur installation chez le client, sans base client "
              "à copier. Le mode par défaut est l'init standard (option décochée) ; décochez-la pour y repasser.")
MARKER = "CONFIG-COPIEE:"
MODE = "configuration copiée"
# Codes de référence lus dans la copie : catégorie -> (table, colonne) du schéma de l'application, surchargeable par
# CUCUMBER_COPY_REFERENCE_TABLES (« categorie=table.colonne,… »)
REFERENCE_TABLES = {"sites": ("ref_site", "code"), "donneurs_ordres": ("ref_stock_owner", "code"),
                    "transporteurs": ("ref_carrier", "code"), "secteurs": ("wms_sector", "code"),
                    "emplacements": ("ref_location", "code"), "partenaires": ("exc_message_partner", "code")}
MAX_CODES = 200
PROMPT_CODES = 25
SLOT_WAIT_SECONDS = 240
_SLOT = re.compile(r"Build running on slot\s+(\d+)", re.I)
_SCHEMA_ARG = re.compile(r"bdd_schema\s*[=:]\s*['\"]?([\w$+-]+)", re.I)
_STEP = re.compile(r"^(\s*)(Given|When|Then|And|But|\*)\s+(.*?)\s*$")
_SCENARIO = re.compile(r"^\s*(Scenario|Scenario Outline|Background|Scénario|Contexte)\s*:", re.I)
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")
# Steps du Standard qui rebranchent l'application sur les services de l'environnement de test (adresses et comptes
# passés par le job Jenkins : -DurlCubing, -DurlTdm, -Durl…) sans toucher à la configuration métier du client. Gardés
# actifs en configuration copiée : sinon la copie garde les adresses de production du client (ex. précubage
# « http://precubing:80 » injoignable depuis le pod → OP en CUBING_ERROR, campagne de lancement refusée).
ENV_CONNECTION_STEPS = (re.compile(r"^INIT- Configuration du colisage$"),
                        re.compile(r'^INIT- Configuration du prestataire transport "([^"]*)"$'),
                        re.compile(r'^MESS- Configuration du partenaire "([^"]*)"$'))
# Donnée que chaque step met à jour (créée chez le Standard par l'init globale, jamais en configuration copiée) :
# (table, colonne, valeur fixe ou None = valeur entre guillemets du step). Sans elle dans la copie, le step échoue
# (« Impossible de trouver le partenaire [WMS_TMS_LOCAL] ») : il reste commenté.
CONNECTION_TARGETS = (("wms_preparation_saas_param", "code", "CUBING"), ("tms_provider_gen_exc", "code", None),
                      ("exc_message_partner", "code", None))


def connection_target(step: str) -> tuple:
    """(table, colonne, valeur) mise à jour par un step de branchement ; () si ce n'en est pas un."""
    for pattern, (table, column, value) in zip(ENV_CONNECTION_STEPS, CONNECTION_TARGETS):
        found = pattern.match((step or "").strip())
        if found:
            return table, column, value if value is not None else found.group(1)
    return ()


# Données métier de la copie (libellé, table ; colonne « code ») : jamais reprises par un test. Elles changent à chaque
# nouvelle copie (étape 3, après une montée de version) ; seule la configuration du client est stable. Surchargeable
# par CUCUMBER_COPY_BUSINESS_TABLES (« libellé=table,… »).
BUSINESS_TABLES = (("produit", "ref_product"), ("ordre de préparation", "wms_preparation_order"),
                   ("UP", "wms_preparation_unit"), ("UP précubée", "wms_precubed_unit"),
                   ("contenant de stock", "wms_handling_unit"), ("unité d'expédition", "wms_dispatch_unit"),
                   ("colis transport", "tms_shipping_unit"), ("ordre d'expédition", "wms_dispatch_order"),
                   ("avis d'expédition", "wms_dispatch_advice"))
# Valeurs plus courtes ignorées (quantités, codes courts de configuration) ; marge sur la date de la copie
# (fuseau du serveur) : une ligne créée après elle vient d'un run, pas du client
MIN_BUSINESS_CODE = 6
REFERENCE_MARGIN_HOURS = 3
_QUOTED_VALUE = re.compile(r'"([^"\n]+)"')
_XML_VALUE = re.compile(r">([^<>\n]+)<")
_CODE_VALUE = re.compile(r"^[\w.\-/]+$")
_DATA_FILE = (".feature", ".xml", ".csv", ".json", ".txt")


def business_tables() -> tuple:
    raw = os.getenv("CUCUMBER_COPY_BUSINESS_TABLES", "").strip()
    if not raw:
        return BUSINESS_TABLES
    pairs = (item.split("=", 1) for item in raw.split(",") if "=" in item)
    return tuple((label.strip(), table.strip()) for label, table in pairs if _IDENTIFIER.match(table.strip()))


def file_values(rel: str, text: str) -> set:
    """Valeurs littérales d'un fichier du lot : entre guillemets, cellules de tables Gherkin, texte des balises."""
    values = set(_QUOTED_VALUE.findall(text))
    if rel.endswith(".feature"):
        for line in text.splitlines():
            if line.strip().startswith("|") and not line.strip().startswith("#"):
                values |= {cell.strip() for cell in line.strip().strip("|").split("|")}
    else:
        values |= set(_XML_VALUE.findall(text))
    return {v.strip() for v in values if len(v.strip()) >= MIN_BUSINESS_CODE and _CODE_VALUE.match(v.strip())}


def business_reuse(values, schema: str, reference_date: str, query) -> dict:
    """
    {valeur: libellé} des valeurs qui sont des codes de données métier de la copie, créées avant la copie
    (`query(sql, schema)`, lecture seule). Table absente ou base illisible : rien (contrôle passé, jamais bloquant).
    """
    values = sorted({v for v in values if "'" not in v})
    if not values:
        return {}
    found = {}
    listed = ", ".join(f"'{v}'" for v in values)
    since = ""
    if reference_date:
        since = (f" AND (created_date IS NULL OR created_date < TIMESTAMP '{reference_date.replace('T', ' ')[:19]}'"
                 f" - INTERVAL '{REFERENCE_MARGIN_HOURS} hours')")
    for label, table in business_tables():
        try:
            rows = query(f"SELECT DISTINCT code FROM {table} WHERE code IN ({listed}){since}", schema)
        except Exception:  # noqa: BLE001 - table ou colonne absente, base injoignable : rien à signaler
            continue
        for row in rows:
            found.setdefault(row["code"], label)
    return found


def check_business_data(worktree: str, files: list, profile: dict, query=None) -> list:
    """
    Configuration copiée : erreurs des fichiers du lot qui reprennent une donnée métier de la copie (OP, UP, produit,
    contenant…) au lieu de créer la leur. Option inactive ou sans schéma : [].
    """
    schema = test_schema(profile)
    if not active(profile) or not schema:
        return []
    by_file = {}
    for rel in files:
        path = os.path.join(worktree, *rel.split("/"))
        if rel.endswith(_DATA_FILE) and os.path.exists(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                by_file[rel] = file_values(rel, f.read())
    reused = business_reuse(set().union(*by_file.values()) if by_file else set(), schema,
                            reference(profile).get("date", ""), query or copy_query)
    errors = []
    for rel, values in by_file.items():
        for value in sorted(values & set(reused)):
            errors.append(f"{rel} : « {value} » est un(e) {reused[value]} déjà présent(e) dans la copie du client — "
                          f"donnée métier interdite en configuration copiée : elle disparaît à la prochaine copie "
                          f"(étape 3, montée de version). Le test crée sa propre donnée (fichier d'intégration ou step "
                          f"de création, code unique au test) ; seule la configuration (sites, emplacements, secteurs, "
                          f"transporteurs, échanges, documents, terminaux…) est reprise de la copie.")
    return errors


def copy_query(sql: str, schema: str, limit: int = MAX_CODES) -> list:
    """Requête de lecture dans la copie (base des tests, profil « cucumber » de db_tools) : lignes [{"code": …}]."""
    from agent_socle import db_tools
    previous = db_tools.set_profile("cucumber")
    try:
        out = db_tools.run_query(sql, schema, limit=limit)
    finally:
        db_tools.set_profile(previous)
    rows = [line.split(" | ") for line in out.splitlines()[1:-1]]
    return [{"code": r[0].strip()} for r in rows if r]


def copy_rows(sql: str, schema: str, limit: int = 20000) -> list:
    """
    Requête de lecture dans la copie sans la mise en forme de db_tools : première colonne de chaque ligne en entier
    (ni plafond de 200 lignes, ni cellule tronquée ; binaire en hexadécimal) — [{"code": …}]. Analyses statiques.
    """
    from agent_socle import db_tools
    previous = db_tools.set_profile("cucumber")
    try:
        executed = db_tools.validate_select(sql, db_tools.get_db_config()["type"])
        with db_tools.readonly_connection(schema) as conn:
            rows = conn.exec_driver_sql(db_tools.driver_sql(executed, conn.dialect.paramstyle)).fetchmany(limit)
    finally:
        db_tools.set_profile(previous)
    out = []
    for row in rows:
        value = row[0]
        if isinstance(value, (bytes, bytearray, memoryview)):
            value = bytes(value).hex()
        out.append({"code": "NULL" if value is None else str(value)})
    return out


def checker_for(profile: dict):
    """connection_checker sur le schéma de test du profil ; None sans schéma (steps de branchement gardés)."""
    schema = test_schema(profile)
    return connection_checker(schema, copy_query) if schema else None


def connection_checker(schema: str, query):
    """
    available(step) : la donnée du step de branchement existe dans la copie (`query(sql, schema)` → lignes, lecture
    seule). Base illisible : step gardé (l'échec de l'init le montrera plutôt qu'un précubage silencieusement faux).
    """
    cache = {}

    def available(step: str) -> bool:
        target = connection_target(step)
        if not target or not (_IDENTIFIER.match(target[0]) and _IDENTIFIER.match(target[1])):
            return False
        if target not in cache:
            table, column, value = target
            try:
                rows = query(f"SELECT {column} AS code FROM {table} WHERE {column} = '{value.replace(chr(39), '')}'",
                             schema)
                cache[target] = bool(rows)
            except Exception as e:  # noqa: BLE001 - table absente : pas de donnée ; base injoignable : step gardé
                cache[target] = not re.search(r"UndefinedTable|does not exist|n'existe pas", str(e))
        return cache[target]
    return available


# ---------------------------------------------------------------------------
# Option du profil
# ---------------------------------------------------------------------------

def active(profile: dict) -> bool:
    value = (profile or {}).get(OPTION)
    return value is True or str(value).strip().lower() in ("1", "true", "oui", "vrai")


# Mode « standard + import » (option inactive, CLAUDE.md § 11) : réglages dont le défaut supposait une base client
# réelle. Appliqués seulement quand ils ne sont pas renseignés (.env, manager) : un réglage explicite l'emporte.
STANDARD_MODE_DEFAULTS = {
    "CUCUMBER_VERSION_VALIDEE": "0",   # pas de « version en service chez le client » : arbitrage par le ticket
    "CUCUMBER_STUDIO_FROM_DB": "0",    # le dépôt studio fait foi (importé par l'init), pas la base des tests
}


def apply_mode_defaults(profile: dict, environ=None) -> dict:
    """Défauts du mode « standard + import » posés dans l'environnement du processus (et de ses sous-processus) ;
    rien en configuration copiée. Renvoie les réglages posés."""
    environ = os.environ if environ is None else environ
    if active(profile):
        return {}
    applied = {k: v for k, v in STANDARD_MODE_DEFAULTS.items() if not str(environ.get(k, "")).strip()}
    environ.update(applied)
    return applied


def test_schema(profile: dict) -> str:
    """Schéma de test des runs Jenkins visé par la copie : champ du profil, à défaut CUCUMBER_DB_SCHEMA."""
    return ((profile or {}).get(SCHEMA_FIELD) or os.getenv("CUCUMBER_DB_SCHEMA", "")).strip()


def app_version(profile: dict) -> str:
    """Version de l'application testée (version du client, Standard, KIS), déduite de la version choisie."""
    deduction = ((profile or {}).get("version_client") or {}).get("deduction") or {}
    parts = [("client", deduction.get("version_client")),
             ("Standard", (deduction.get("standard") or {}).get("version")),
             ("KIS", (deduction.get("kis") or {}).get("kis") or (deduction.get("jenkins") or {}).get("kis_version"))]
    return " / ".join(f"{label} {value}" for label, value in parts if value)


def reference(profile: dict) -> dict:
    return dict((profile or {}).get(REFERENCE_KEY) or {})


def reference_problem(profile: dict) -> str:
    """'' si la copie de référence est utilisable par les runs ; sinon pourquoi (à refaire à l'étape 3)."""
    ref = reference(profile)
    schema = test_schema(profile)
    if not schema:
        return "schéma de test des runs non renseigné (profil client ou CUCUMBER_DB_SCHEMA)"
    if not ref:
        return "aucune copie de référence : faites la copie de l'étape 3"
    if ref.get("invalide"):
        return f"copie de référence invalidée ({ref['invalide']}) : nouvelle copie à faire à l'étape 3"
    if (ref.get("schema") or "").lower() != schema.lower():
        return (f"copie de référence faite dans {ref.get('schema') or '?'}, le schéma de test est {schema} : nouvelle "
                f"copie à faire à l'étape 3")
    current = app_version(profile)
    if current and ref.get("version") and ref["version"] != current:
        return (f"version de l'application changée ({ref['version']} → {current}) : nouvelle copie à faire à "
                f"l'étape 3")
    if not ref.get("dump") or not os.path.exists(ref["dump"]):
        return "instantané de référence introuvable dans le cache : nouvelle copie à faire à l'étape 3"
    return ""


def reference_dir(client_name: str) -> str:
    from tools.cucumber_tools import cache_dir
    return os.path.join(cache_dir(client_name), "reference_copie")


def save_option(client_name: str, enabled: bool, schema: str = "") -> dict:
    """Option et schéma enregistrés dans la saisie du profil client (les autres champs saisis sont gardés)."""
    from tools import cucumber_profile
    from tools.cucumber_tools import _write_json
    document = cucumber_profile.load_profile(client_name)
    saisi = dict(document.get("saisi") or {})
    saisi[OPTION] = bool(enabled)
    if schema.strip():
        saisi[SCHEMA_FIELD] = schema.strip()
    else:
        saisi.pop(SCHEMA_FIELD, None)
    document["saisi"] = saisi
    _write_json(cucumber_profile.profile_path(client_name), document)
    return document


def record_reference(client_name: str, entry: dict) -> dict:
    """Référence enregistrée au profil (profil.json, clé reference_copie) : {date, source, schema, version, dump,
    codes, sauvegarde}."""
    from tools import cucumber_profile
    from tools.cucumber_tools import _write_json
    document = cucumber_profile.load_profile(client_name)
    document[REFERENCE_KEY] = entry
    _write_json(cucumber_profile.profile_path(client_name), document)
    return entry


def invalidate(client_name: str, reason: str) -> bool:
    """Référence invalidée (changement de version…) : nouvelle copie demandée avant tout run. True si elle l'était."""
    from tools import cucumber_profile
    from tools.cucumber_tools import _write_json
    document = cucumber_profile.load_profile(client_name)
    ref = document.get(REFERENCE_KEY)
    if not ref or ref.get("invalide"):
        return False
    ref["invalide"] = reason
    _write_json(cucumber_profile.profile_path(client_name), document)
    return True


def auto_recopy_enabled() -> bool:
    """Recopie autonome de la copie de référence (défaut) ; CUCUMBER_COPIE_AUTO=0 : demandée à l'étape 3."""
    return os.getenv("CUCUMBER_COPIE_AUTO", "1").strip() != "0"


def recopy_source(profile: dict) -> str:
    """
    Schéma source d'une recopie autonome : celui de la copie de référence actuelle ('' si l'agent ne peut pas la
    refaire seul : option inactive, recopie autonome désactivée, schéma de test inconnu ou aucune copie antérieure —
    le choix de la source reste alors à l'étape 3).
    """
    if not (auto_recopy_enabled() and active(profile) and test_schema(profile)):
        return ""
    return source_schema_of(reference(profile))


def make_reference(client_name: str, source_schema: str, target_schema: str, profile: dict, log, busy,
                   on_copied=None) -> dict:
    """
    Copie de la configuration du client (`source_schema`, base client en lecture seule) dans le schéma de test des
    runs, instantané « référence », codes, branchements externes et empreinte de version de la copie enregistrés au
    profil. `busy()` : builds Jenkins en cours (rien n'est fait s'il y en a) ; `on_copied()` : appelé après la copie,
    avant le relevé des branchements. Renvoie l'entrée d'historique de db_restore ({ok, message, reference…}).
    """
    from tools import db_restore
    entry = db_restore.restore_client_config(client_name, source_schema, target_schema, log, busy,
                                             allowed_pool=test_schema(profile),
                                             reference_dir=reference_dir(client_name))
    if not (entry["ok"] and entry.get("reference")):
        return entry
    codes = {}
    try:
        codes = read_codes(target_schema, copy_query)
    except Exception as e:  # noqa: BLE001 - codes non lus : la référence reste utilisable
        log(f"⚠️ Codes de référence non lus dans la copie : {str(e)[:200]}")
    if on_copied:
        on_copied()
    # Branchements de la copie vers les services externes du client (adresses de production), repris à l'étape 4
    connections = external_connections(target_schema, copy_rows)
    for line in connections_lines(connections):
        log(f"⚠️ Branchement externe de la copie : {line}")
    # Empreinte de version de la copie (copy_rows : valeurs entières, « | » compris) comparée à la source avant
    # chaque run : la référence est invalidée si la source a changé
    versions = version_signature(target_schema, copy_rows)
    ref = record_reference(client_name, new_reference_entry(entry["source"], target_schema, app_version(profile),
                                                             entry["reference"], codes, entry.get("sauvegarde", ""),
                                                             connections, versions))
    log(f"Copie de référence : {ref['dump']} (version {ref['version'] or 'non déterminée'}) ; "
        + ", ".join(f"{k} {v.get('total', 0)}" for k, v in codes.items()) + ".")
    return entry


def autonomous_recopy(client_name: str, profile: dict, reason: str, log=print, make=None) -> str:
    """
    Recopie faite par l'agent, sans validation humaine, quand la copie de référence n'est plus utilisable (`reason`) :
    même source, schéma de test du profil. '' si la nouvelle référence est enregistrée ; sinon le motif.
    """
    source, schema = recopy_source(profile), test_schema(profile)
    if not source:
        return f"{reason} (recopie autonome impossible : aucune source de copie connue, à faire à l'étape 3)"
    from agent_socle import jenkins_tools

    def busy() -> list:
        return jenkins_tools.busy_builds(jenkins_tools.exclusive_jobs(profile.get("run_job", "")))

    why = reason.split(" : nouvelle copie à faire")[0]
    log(f"🔁 Recopie autonome de la configuration du client ({why}) : schéma {source} → {schema}.")
    entry = (make or make_reference)(client_name, source, schema, profile, log, busy)
    if entry.get("ok") and entry.get("reference"):
        log(f"✅ Recopie autonome terminée : {entry.get('message', '')}")
        return ""
    return f"recopie autonome en échec ({entry.get('message', '') or 'sans message'}) — {reason}"


def invalidate_on_version_change(client_name: str, profile: dict) -> str:
    """Version de l'application différente de celle de la référence : référence invalidée ; renvoie la raison."""
    ref = reference(profile)
    current = app_version(profile)
    if not (active(profile) and ref and current and ref.get("version") and ref["version"] != current):
        return ""
    reason = f"version de l'application changée ({ref['version']} → {current})"
    return reason if invalidate(client_name, reason) else ""


# ---------------------------------------------------------------------------
# Codes de référence lus dans la copie
# ---------------------------------------------------------------------------

def reference_tables() -> dict:
    configured = os.getenv("CUCUMBER_COPY_REFERENCE_TABLES", "").strip()
    if not configured:
        return dict(REFERENCE_TABLES)
    out = {}
    for item in configured.split(","):
        category, _, target = item.partition("=")
        table, _, column = target.strip().partition(".")
        if category.strip() and _IDENTIFIER.match(table) and _IDENTIFIER.match(column or "code"):
            out[category.strip()] = (table, column or "code")
    return out


def read_codes(schema: str, query) -> dict:
    """
    {catégorie: {"codes": [...], "total": n}} lus dans la copie (lecture seule) ; `query(sql, schema)` renvoie des
    lignes [{colonne: valeur}]. Une table absente est notée ({"erreur"}), jamais devinée.
    """
    out = {}
    for category, (table, column) in reference_tables().items():
        try:
            rows = query(f"SELECT {column} AS code FROM {table} WHERE {column} IS NOT NULL ORDER BY {column}", schema)
        except Exception as e:  # noqa: BLE001 - table absente de cette version : catégorie non lue
            out[category] = {"codes": [], "total": 0, "erreur": str(e)[:150]}
            continue
        codes = [str(r.get("code")).strip() for r in rows if str(r.get("code") or "").strip()]
        out[category] = {"codes": codes[:MAX_CODES], "total": len(codes)}
    return out


def prompt_block(profile: dict) -> str:
    """Bloc des prompts (lots, init, corrections) en mode configuration copiée ; '' si l'option est inactive."""
    if not active(profile):
        return ""
    ref = reference(profile)
    lines = ["=== CONFIGURATION COPIÉE DU CLIENT (sans purge) ===",
             f"Les tests tournent dans la configuration réelle du client, copiée de sa base dans le schéma "
             f"{test_schema(profile) or '?'} (référence du {(ref.get('date') or '?')[:16].replace('T', ' ')}, "
             f"version {ref.get('version') or '?'}) et restaurée avant chaque run.",
             "- Aucun clear, aucune purge, aucune initialisation globale par fichiers : la configuration vient de la "
             "copie. N'en écris jamais.",
             "- Codes de référence (sites, donneurs d'ordres, transporteurs, emplacements, échanges…) : UNIQUEMENT ceux "
             "présents dans la copie ci-dessous ; jamais les codes de l'init du Standard s'ils n'y sont pas.",
             "- Avant de créer une donnée de configuration (échange, document, règle, paramètre, imprimante, "
             "planification…) : cherche celle du client dans la copie (requête en lecture seule) et RÉUTILISE-la "
             "(ex. échange déjà lié au document). Ne crée que ce qui n'existe vraiment pas, et justifie-le dans un "
             "commentaire de la feature (table lue, résultat vide).",
             "- Création d'une donnée de configuration : step idempotent qui relit avec le même critère que la création "
             "(code ET site), attend l'enregistrement s'il est asynchrone et, en cas d'échec, remonte la réponse du "
             "serveur (code HTTP, message) — jamais d'échec silencieux.",
             "- Données MÉTIER (ordres de préparation, UP, commandes, produits, stock et contenants, expéditions…) : "
             "JAMAIS reprises de la copie, même trouvées en base. Elles disparaissent à la prochaine copie (étape 3, "
             "montée de version) ; le contrôle des fichiers refuse tout code d'une donnée métier de la copie. Le "
             "test crée les siennes (fichiers d'intégration, steps de création du Standard), y compris le produit. "
             "Seule la CONFIGURATION du client (sites, donneurs d'ordres, emplacements, secteurs, transporteurs, "
             "échanges, documents, terminaux, paramètres) est reprise de la copie.",
             "- Services de l'environnement de test (précolisage, TDM…) : la copie garde les adresses de PRODUCTION "
             "du client. Les adresses et identifiants de test sont fournis par le job Jenkins (ADDITIONAL_ARGLINE : "
             "-DurlCubing, -DuserCubing, -DpasswordCubing…) et lus À L'EXÉCUTION par System.getProperty dans un step "
             "(ex. « INIT- Configuration du colisage ») ; ne les écris JAMAIS dans une feature, une classe ou un "
             "fichier de données (dépôts publics, contrôle des fichiers).",
             "- Données propres à chaque test : créées par le test, avec des codes uniques au test, en création "
             "idempotente (rejouable sur une copie qui contient déjà la donnée). Fichiers GS1 (WOI…) : destinataire "
             "(receiver) avec son code (additionalPartyIdentification) unique au test, sinon intégration en erreur "
             "« La propriété code est requise »."]
    codes = ref.get("codes") or {}
    for category, found in codes.items():
        values = found.get("codes") or []
        if found.get("erreur"):
            lines.append(f"  - {category} : non lus ({found['erreur'][:80]})")
        elif values:
            more = f", … ({found.get('total', len(values)) - PROMPT_CODES} autres)" \
                if found.get("total", len(values)) > PROMPT_CODES else ""
            lines.append(f"  - {category} : {', '.join(values[:PROMPT_CODES])}{more}")
        else:
            lines.append(f"  - {category} : aucun dans la copie")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Init en mode configuration copiée
# ---------------------------------------------------------------------------

def _connects_test_environment(step: str) -> bool:
    """Step qui branche l'application sur les services de l'environnement de test (ENV_CONNECTION_STEPS)."""
    return any(pattern.match(step.strip()) for pattern in ENV_CONNECTION_STEPS)


def _is_kept(step: str, scenario: str, client_check: str = "", available=None) -> bool:
    from tools import cucumber_jobs
    if cucumber_jobs.step_key(step) in (cucumber_jobs.ONE_OFF, cucumber_jobs.ALL_OFF):
        return True
    if _connects_test_environment(step):
        return available is None or available(step)
    if client_check and step.startswith(client_check):
        return True
    return "lecture seule" in scenario.lower() and "contr" in scenario.lower()


def copied_feature(text: str, client_name: str = "", available=None) -> tuple:
    """
    Feature d'init en mode configuration copiée : seuls restent actifs les steps sans effet destructeur
    nécessaires aux tests — désactivation de jobs (sauf ceux que l'init créait, la création étant retirée),
    branchement sur les services de l'environnement de test (ENV_CONNECTION_STEPS) et contrôles en lecture seule
    de l'environnement ; tout le reste (purge, clear, initialisation globale, fichiers, créations, paramétrages,
    recréations) est commenté sous « # CONFIG-COPIEE: », tables comprises. `available(step)` (connection_checker) :
    un step de branchement dont la donnée est absente de la copie reste commenté (il échouerait). Renvoie
    (texte, nombre de steps commentés).
    """
    from tools import cucumber_environment, cucumber_jobs
    check = cucumber_environment.check_expression(client_name).split("{", 1)[0].strip() if client_name else ""
    created = {u["nom"] for u in cucumber_jobs.usages(text or "") if u["step"] == "KIS- Création du job" and u["nom"]}
    lines = _restore_connections((text or "").splitlines(keepends=True), available)
    out, scenario, commented, i = [], "", 0, 0
    while i < len(lines):
        line = lines[i]
        if _SCENARIO.match(line):
            scenario = line
        match = _STEP.match(line.rstrip("\r\n"))
        if not match or line.lstrip().startswith("#"):
            out.append(line)
            i += 1
            continue
        step = match.group(3)
        block = [line]
        i += 1
        while i < len(lines) and lines[i].strip().startswith(("|", "#", '"""')):
            block.append(lines[i])
            i += 1
        keep = _is_kept(step, scenario, check, available)
        if keep and created and cucumber_jobs.step_key(step) == cucumber_jobs.ONE_OFF:
            # Désactivation d'un job que l'init créait : la création est retirée, la ligne aussi
            block, header = _drop_rows(block, created)
            keep = header
        if keep:
            out += block
            continue
        commented += 1
        indent = match.group(1)
        eol = "\r\n" if line.endswith("\r\n") else "\n"
        out.append(f"{indent}# {MARKER} configuration copiée du client (aucune purge ni initialisation)" + eol)
        out += [f"{indent}# {b.lstrip()}" if b.strip() and not b.lstrip().startswith("#") else b for b in block]
    return "".join(out), commented


_COMMENTED_STEP = re.compile(r"^(\s*)#\s?((?:Given|When|Then|And|But|\*)\s+.*?)\s*$")
_COMMENTED_ROW = re.compile(r"^\s*#\s?(\||\"\"\")")


def _restore_connections(lines: list, available=None) -> list:
    """
    Steps de branchement sur l'environnement de test (ENV_CONNECTION_STEPS) commentés sous « # CONFIG-COPIEE: » par
    une version précédente de l'agent : réactivés (marqueur retiré, step et table décommentés). Une init déjà réduite
    et poussée est ainsi remise à jour par l'étape 4 au lieu de rester telle quelle.
    """
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        step = _COMMENTED_STEP.match(lines[i + 1].rstrip("\r\n")) if i + 1 < len(lines) else None
        if not (MARKER in line and line.lstrip().startswith("#") and step
                and _connects_test_environment(_STEP.match(step.group(2)).group(3))
                and (available is None or available(_STEP.match(step.group(2)).group(3)))):
            out.append(line)
            i += 1
            continue
        indent, eol = step.group(1), "\r\n" if lines[i + 1].endswith("\r\n") else "\n"
        out.append(f"{indent}{step.group(2)}{eol}")
        i += 2
        while i < len(lines) and _COMMENTED_ROW.match(lines[i]):
            row = lines[i].split("#", 1)[1].lstrip(" ").rstrip("\r\n")
            out.append(f"{indent}  {row}{eol}")
            i += 1
    return out


def restored_connections(before: str, after: str) -> int:
    """Steps de branchement actifs dans `after` mais pas dans `before` (réactivés par copied_feature)."""
    def active(text):
        return sum(1 for line in (text or "").splitlines()
                   if (m := _STEP.match(line)) and not line.lstrip().startswith("#")
                   and _connects_test_environment(m.group(3)))
    return max(0, active(after) - active(before))


def _drop_rows(block: list, created: set) -> tuple:
    """Lignes de table des jobs créés par l'init commentées ; (bloc, reste-t-il au moins une ligne de job)."""
    out, header, kept = [block[0]], None, False
    for line in block[1:]:
        if not line.strip().startswith("|"):
            out.append(line)
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if header is None:
            header = cells
            out.append(line)
            continue
        row = dict(zip(header, cells))
        if row.get("name") in created:
            out.append(line[:len(line) - len(line.lstrip())] + f"# {line.lstrip()}")
        else:
            out.append(line)
            kept = True
    return out, kept


# ---------------------------------------------------------------------------
# Schéma réellement utilisé par un run
# ---------------------------------------------------------------------------

def schema_for_slot(slot: str, schema: str) -> str:
    """Schéma du slot `slot`, sur le modèle du schéma de test (suffixe numérique remplacé)."""
    return re.sub(r"\d+$", slot, schema) if re.search(r"\d+$", schema or "") else ""


def run_schema(console: str, schema: str) -> tuple:
    """(schéma du run, preuve) lus dans la console : slot alloué, à défaut argument bdd_schema ; ('', '') sinon."""
    slot = _SLOT.search(console or "")
    if slot and schema_for_slot(slot.group(1), schema):
        return schema_for_slot(slot.group(1), schema), slot.group(0)
    argument = _SCHEMA_ARG.search(console or "")
    if argument:
        return argument.group(1).replace("+", ""), argument.group(0)
    return "", ""


class RunGuard:
    """
    Garde d'un run lancé par l'agent en mode configuration copiée (jenkins_tools.run_exclusive) : `prepare()` restaure
    la copie de référence (Jenkins déjà libre), `check(build_url)` vérifie le schéma du run dès son démarrage et
    arrête le build s'il en utilise un autre. `info` alimente le bilan du run.
    """

    def __init__(self, client_name: str, profile: dict, log=print, restore=None, console=None, stop=None,
                 wait_s: int = SLOT_WAIT_SECONDS, poll_s: int = 5, restore_reference: bool = True, on_ready=None):
        self.client, self.profile, self.log = client_name, profile, log
        # restore_reference=False : second run de la preuve du nettoyage, sur les données laissées par le premier
        self.restore_reference, self.on_ready = restore_reference, on_ready
        self.schema = test_schema(profile)
        self.ref = reference(profile)
        self._restore, self._console, self._stop = restore, console, stop
        self.wait_s, self.poll_s = wait_s, poll_s
        self.info = {"mode": MODE, "reference": self.ref.get("date", ""), "schema": self.schema,
                     "restauration": False, "schema_verifie": ""}

    def prepare(self) -> str:
        changed = check_source_version(self.client, self.profile, force=True)
        if changed:
            self.log(f"[CONFIG COPIÉE] ⛔ Copie de référence invalidée : {changed}.")
            from tools import cucumber_profile
            self.profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(self.client))
        problem = reference_problem(self.profile)
        recopied = False
        if problem:
            # Version de l'application changée : référence invalidée
            invalidate_on_version_change(self.client, self.profile)
            if recopy_source(self.profile):
                # Recopie autonome depuis la même source (Jenkins libre) : la nouvelle copie est la référence du run
                failed = autonomous_recopy(self.client, self.profile, problem,
                                           lambda m: self.log(f"[CONFIG COPIÉE] {m}"))
                from tools import cucumber_profile
                self.profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(self.client))
                self.ref = reference(self.profile)
                self.info.update(reference=self.ref.get("date", ""), recopie_autonome=problem)
                problem = failed or reference_problem(self.profile)
                recopied = not problem
        if problem:
            self.log(f"[CONFIG COPIÉE] ⛔ Run non lancé : {problem}.")
            return f"mode configuration copiée : {problem}"
        if recopied:
            self.info.update(restauration=True, restauration_date=self.ref.get("date", ""))
            self.log(f"[CONFIG COPIÉE] Copie du {self.ref.get('date', '?')[:16]} refaite à l'instant dans "
                     f"{self.schema} : aucune restauration avant le run.")
            self._set_aside()
            if self.on_ready:
                try:
                    self.on_ready()
                except Exception as e:  # noqa: BLE001 - relevé d'avant run impossible : signalé par la preuve
                    self.log(f"[CONFIG COPIÉE] ⚠️ Relevé avant le run impossible : {str(e)[:200]}")
            return ""
        if not self.restore_reference:
            self.info["sans_restauration"] = True
            self.log(f"[CONFIG COPIÉE] Run SANS restauration de la copie de référence (preuve du nettoyage : données "
                     f"laissées par le run précédent dans {self.schema}).")
            return ""
        from tools import cucumber_spare
        log = lambda m: self.log(f"[CONFIG COPIÉE] {m}")  # noqa: E731
        spare = "" if self._restore else cucumber_spare.spare_schema(self.schema)
        if spare:
            # Réserve restaurée en arrière-plan : échange des noms au lieu d'une restauration complète
            entry = cucumber_spare.prepared_restore(self.client, self.ref["dump"], self.schema, spare, log)
        else:
            entry = (self._restore or _restore_reference)(self.client, self.ref["dump"], self.schema, log)
        if not entry.get("ok"):
            return f"restauration de la copie de référence dans {self.schema} impossible : {entry.get('message', '')}"
        self.info.update(restauration=True, restauration_date=entry.get("date", ""),
                         restauration_duree_s=entry.get("duree_s"), permutation=entry.get("permutation", ""))
        self.log(f"[CONFIG COPIÉE] Copie de référence du {self.ref.get('date', '?')[:16]} "
                 + (f"prise dans la réserve {entry['permutation']}" if entry.get("permutation") else "restaurée")
                 + f" dans {self.schema} ({entry.get('duree_s', '?')} s).")
        self._set_aside()
        if self.on_ready:
            try:
                self.on_ready()
            except Exception as e:  # noqa: BLE001 - relevé d'avant run impossible : signalé par la preuve
                self.log(f"[CONFIG COPIÉE] ⚠️ Relevé avant le run impossible : {str(e)[:200]}")
        return ""

    def _set_aside(self) -> None:
        """Processus Studio en avance sur l'application testée ramenés à leur version précédente (copie seule)."""
        from tools import cucumber_hors_version
        try:
            moves = cucumber_hors_version.set_aside(self.client, self.profile, self.schema,
                                                    lambda m: self.log(f"[CONFIG COPIÉE] {m}"))
        except Exception as e:  # noqa: BLE001 - le run reste possible : signalé, l'échec éventuel le montrera
            self.log(f"[CONFIG COPIÉE] ⚠️ Spécifiques hors version non mis de côté : {str(e)[:200]}")
            return
        if moves:
            self.info["hors_version"] = [f"{m['nom']} v{m['de']} → v{m['vers']}" for m in moves]

    def check(self, build_url: str) -> str:
        """'' si le run utilise le schéma copié ; sinon le build est arrêté et le message est renvoyé."""
        from agent_socle import jenkins_tools
        read = self._console or (lambda url: jenkins_tools.build_bytes(url, "consoleText").decode("utf-8", "replace"))
        deadline = time.time() + self.wait_s
        found, proof = "", ""
        while True:
            try:
                found, proof = run_schema(read(build_url), self.schema)
            except Exception as e:  # noqa: BLE001 - console momentanément illisible : nouvel essai
                self.log(f"[CONFIG COPIÉE] Console du build illisible ({type(e).__name__}).")
            if found or time.time() >= deadline:
                break
            time.sleep(self.poll_s)
        if found and found.lower() == self.schema.lower():
            self.info["schema_verifie"] = found
            self.log(f"[CONFIG COPIÉE] Schéma du run vérifié : {found} (console : « {proof} »).")
            return ""
        message = (f"le run n'utilise pas le schéma copié (schéma {found})" if found else
                   f"le run n'utilise pas le schéma copié (schéma non lu dans la console après {self.wait_s} s)")
        (self._stop or jenkins_tools.stop_build)(build_url)
        self.info["schema_verifie"] = found or "non lu"
        self.info["arret"] = message
        self.log(f"[CONFIG COPIÉE] ⛔ {message} : build arrêté, lot non jugé.")
        return message


def _restore_reference(client_name: str, dump: str, schema: str, log) -> dict:
    from tools import db_restore
    return db_restore.restore_reference(client_name, dump, schema, log)


def run_guard(client_name: str, profile: dict = None, log=print, restore_reference: bool = True, on_ready=None):
    """Garde des runs du client en mode configuration copiée ; None si l'option est inactive."""
    if not client_name:
        return None
    if profile is None:
        from tools import cucumber_profile
        profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client_name))
    return RunGuard(client_name, profile, log, restore_reference=restore_reference,
                    on_ready=on_ready) if active(profile) else None


def client_of(sources: dict = None, worktree: str = "") -> str:
    """Client d'un run : dépôt <client>-cucumber des paramètres, à défaut le dossier du cache du worktree."""
    depot = ((sources or {}).get("depot") or "").strip().lower()
    if depot:
        return re.sub(r"-cucumber$", "", depot.rsplit("/", 1)[-1])
    parts = os.path.normpath(worktree or "").split(os.sep)
    return parts[-2] if len(parts) >= 2 and "cucumber" in parts[:-2] else ""


def bilan_line(info: dict) -> str:
    """« Mode configuration copiée — référence du …, schéma vérifié …, restauration faite » ('' sans info)."""
    if not info:
        return ""
    when = (info.get("reference") or "?")[:16].replace("T", " ")
    verified = info.get("schema_verifie") or "non vérifié"
    restored = "restauration faite" if info.get("restauration") else "restauration non faite"
    return (f"Mode {info.get('mode', MODE)} — référence du {when}, schéma vérifié : {verified}, {restored}"
            + (f", hors version testée mis de côté : {', '.join(info['hors_version'])}"
               if info.get("hors_version") else "")
            + (f" — {info['arret']}" if info.get("arret") else ""))


# Branchements de la copie vers des services externes du client (adresses de PRODUCTION) : (type, table, colonne
# de l'adresse, neutralisation proposée). Seules les adresses non vides sont listées, jamais les identifiants.
EXTERNAL_CONNECTIONS = (
    ("précolisage", "wms_preparation_saas_param", "url",
     "rebranché sur le serveur de test par « INIT- Configuration du colisage » (propriétés -DurlCubing… du job) ; "
     "vérifier que le step est actif dans l'init et que le pom du client ne vide pas les propriétés du job"),
    ("partenaire de messages", "exc_message_partner", "start_url",
     "à neutraliser dans l'init (partenaire désactivé ou adresse de test), sinon les messages partent vers le "
     "système du client"),
)
_SEPARATOR = "@@"
_URL_HOST = re.compile(r"^(?:[a-z][\w+.-]*://)?([^/:?#]+)", re.I)


def external_connections(schema: str, query) -> list:
    """
    Branchements de la copie vers des services externes : [{type, table, code, hote, neutralisation}] (hôte seul,
    jamais d'identifiant). Table absente ou base illisible : ignorée.
    """
    found = []
    for kind, table, column, action in EXTERNAL_CONNECTIONS:
        try:
            rows = query(f"SELECT code || '{_SEPARATOR}' || coalesce({column}, '') AS code FROM {table} "
                         f"WHERE coalesce({column}, '') <> ''", schema)
        except Exception:  # noqa: BLE001 - table ou colonne absente dans cette version
            continue
        for row in rows:
            code, _, url = str(row.get("code", "")).partition(_SEPARATOR)
            from agent_socle import secret_tools
            host = secret_tools.mask_secrets((_URL_HOST.match(url.strip()) or [None, ""])[1])[0]
            found.append({"type": kind, "table": table, "code": code, "hote": host, "neutralisation": action})
    # Toutes les autres tables de configuration (colonnes d'adresse, d'hôte, d'URL, de file…) : relevé générique de
    # l'analyse d'anticipation 1.c, pour tous les clients
    try:
        from tools import cucumber_anticipation_config as config
        known = {table for _kind, table, _column, _action in EXTERNAL_CONNECTIONS}
        for c in config.external_connections(config.Schema(schema, query)):
            if c["table"] not in known:
                found.append({"type": c["categorie"], "table": f"{c['table']}.{c['colonne']}", "code": c["code"],
                              "hote": c["hote"], "neutralisation": "à neutraliser dans l'init de la configuration "
                                                                   "copiée (adresse de test ou échange désactivé)"})
    except Exception:  # noqa: BLE001 - relevé générique illisible : branchements connus seulement
        pass
    return found


def connections_lines(connections: list) -> list:
    """Lignes lisibles des branchements externes détectés (journal, interface, plan de l'étape 4)."""
    return [f"{c['type']} « {c['code']} » → {c['hote'] or '?'} : {c['neutralisation']}" for c in connections]


def new_reference_entry(source: str, schema: str, version: str, dump: str, codes: dict, backup: str = "",
                        connections: list = (), versions: dict = None) -> dict:
    return {"date": datetime.now().isoformat(timespec="seconds"), "source": source, "schema": schema,
            "version": version, "dump": dump, "codes": codes, "sauvegarde": backup,
            "branchements": list(connections or []), "versions_source": dict(versions or {})}


# ---------------------------------------------------------------------------
# Version réelle de la base copiée : modèle de données et déploiements Studio
# ---------------------------------------------------------------------------

# (libellé, table, colonne de date) : ce que l'application installe ou déploie dans la base à chaque version. La
# version choisie dans le profil ne dit pas celle de la base copiée (copie du 13/11 étiquetée 1.5-SNAPSHOT alors que
# la source a reçu des processus Studio après la copie) : ces tables, si.
VERSION_TABLES = (
    ("modèle de données", "kis_datamodel_version", "installed_date"),
    ("processus Studio", "kis_custom_process_version", "created_date"),
    ("écouteurs Studio", "kis_custom_listener_version", "created_date"),
    ("événements Studio", "kis_custom_event_version", "created_date"),
    ("règles métier", "kis_business_rule_version", "created_date"),
    # Données de paramétrage sans table de version (colonne None : nombre de lignes) : un échange d'édition créé dans
    # la source après la copie (règle qui l'utilise déjà copiée) fait échouer les runs sans changer aucune version
    ("échanges d'édition", "ref_report_exchange", None),
    ("documents d'édition", "ref_report_doc", None),
)
SOURCE_CHECK_TTL_S = 600
_SOURCE_CHECKS = {}


def version_signature(schema: str, query) -> dict:
    """{libellé: "nombre|date la plus récente"} des tables de version ; table absente ou illisible : ignorée."""
    out = {}
    for label, table, column in VERSION_TABLES:
        latest = f"coalesce(max({column})::text, '')" if column else "''"
        try:
            rows = query(f"SELECT count(*) || '|' || {latest} AS code FROM {table}", schema)
        except Exception:  # noqa: BLE001 - table absente dans cette version
            continue
        if rows and "|" in str(rows[0].get("code", "")):
            out[label] = str(rows[0]["code"]).strip()
    return out


def _latest(value: str) -> str:
    return str(value or "").partition("|")[2][:19].replace(" ", "T")


def _shown(value: str) -> str:
    count, _, latest = str(value or "").partition("|")
    if not latest:
        return f"{count} ligne(s)"
    return f"{count} version(s), dernière le {latest[:16]}"


def version_gap(stored: dict, current: dict, reference_date: str) -> list:
    """
    Différences entre la base source actuelle et la copie de référence : empreinte enregistrée à la copie comparée à
    l'actuelle ; référence sans empreinte (copie antérieure) : installation ou déploiement de la source postérieur à
    la date de la copie.
    """
    gaps = []
    for label, now in (current or {}).items():
        if stored:
            before = stored.get(label)
            if before is not None and before != now:
                gaps.append(f"{label} : {_shown(before)} à la copie → {_shown(now)} dans la source")
        elif _latest(now) and reference_date and _latest(now) > reference_date[:19]:
            gaps.append(f"{label} : dernier déploiement de la source le {_latest(now).replace('T', ' ')[:16]}, "
                        f"après la copie du {reference_date[:16].replace('T', ' ')}")
    return gaps


def source_schema_of(ref: dict) -> str:
    """Schéma source de la copie (champ « source » : « <connexion> / <schéma> »)."""
    return str((ref or {}).get("source", "")).rpartition(" / ")[2].strip()


def source_query(sql: str, schema: str) -> list:
    """Requête de lecture dans la base SOURCE de la copie (CLIENT_SOURCE_DB_*) : lignes [{"code": ligne}]."""
    from tools import db_restore
    if not re.match(r"^[A-Za-z_][\w$]*$", schema or ""):
        raise ValueError(f"schéma source invalide : {schema!r}")
    result = db_restore._psql(db_restore.source_connection(), f'SET search_path TO "{schema}"; {sql};',
                              lambda _m: None)
    if result.returncode != 0:
        raise RuntimeError((result.stderr or "").strip()[:200])
    return [{"code": line} for line in (result.stdout or "").splitlines() if line.strip()]


def check_source_version(client_name: str, profile: dict, query=None, force: bool = False) -> str:
    """
    La base source a-t-elle changé de version depuis la copie (modèle de données, déploiements Studio) ? Oui :
    référence invalidée (étape 4 bloquée jusqu'à la nouvelle copie), raison renvoyée. Source illisible : '' (le
    contrôle ne bloque pas sur une panne réseau). Résultat gardé SOURCE_CHECK_TTL_S secondes sauf `force`.
    """
    ref = reference(profile)
    schema = source_schema_of(ref)
    if not (active(profile) and ref and not ref.get("invalide") and schema):
        return ""
    if query is None and os.getenv("CUCUMBER_SOURCE_VERSION_CHECK", "1").strip() == "0":
        return ""
    key = (client_name, ref.get("date", ""))
    cached = _SOURCE_CHECKS.get(key)
    if cached and not force and time.time() - cached[0] < SOURCE_CHECK_TTL_S:
        return cached[1]
    try:
        current = version_signature(schema, query or source_query)
    except Exception:  # noqa: BLE001 - source injoignable
        current = {}
    gaps = version_gap(ref.get("versions_source") or {}, current, ref.get("date", ""))
    reason = ("version de la base source changée depuis la copie (" + " ; ".join(gaps) + ")") if gaps else ""
    if reason:
        invalidate(client_name, reason)
    _SOURCE_CHECKS[key] = (time.time(), reason)
    return reason
