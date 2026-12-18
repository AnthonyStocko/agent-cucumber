"""
Processus Studio du client et configuration dont ils dépendent, créés par la feature d'init du client (mode
« standard + import », CLAUDE.md § 11 ; 0 token dans ce module).

Les applications sont testées avant leur installation chez le client : aucune base client n'est copiée. L'init
standard (Standard + clear du client) est complétée, dans la feature d'init de chaque module, par :
1. la configuration exigée par les processus (documents d'édition et autres objets cherchés par code naturel,
   champs personnalisés) : un step du projet par catégorie, idempotent, écrit par un appel Claude borné
   (prompts/cucumber_init_studio.md) à partir des seuls XML ; ce que l'API ne permet pas de créer sans inventer
   reste commenté sous « # TODO-CONFIG: » ;
2. les composants Studio du dépôt studio du client (export.metadata, un dossier par composant), dans l'ordre de
   leurs dépendances : processus appelés, puis appelants, puis listeners. L'import passe par l'endpoint REST du
   Studio (CUCUMBER_STUDIO_IMPORT_ENDPOINT) ; tant qu'il n'est pas confirmé, les lignes restent commentées sous
   « # TODO-STUDIO: ».

Placement : entre l'initialisation globale par fichiers (et les règles du Standard) et les fichiers du module
spécifique, comme cucumber_recreation, dans un bloc délimité (BEGIN/END) réécrit à l'identique à chaque plan.

Version testée : un composant qui appelle un composant du client listé au bundle.list de sa branche principale mais
absent de celui de la version testée n'est pas importé, ni ceux qui l'appellent ; il est signalé (même règle que
cucumber_hors_version, étendue au mode standard). Les dépendances sont comparées par nom, comme le moteur
(KeyName.getName).

Aucune valeur propre à un client dans ce module. CUCUMBER_INIT_STUDIO=0 désactive.
"""
import html
import json
import os
import re

from tools.cucumber_tools import _git, _java_methods, _read_text_file, java_class_suffix, java_package_segment, \
    step_expressions

TODO_STUDIO = "TODO-STUDIO:"
TODO_CONFIG = "TODO-CONFIG:"
BEGIN = "# >>> Configuration et processus Studio du client (cucumber_init_studio)"
END = "# <<< Fin de la configuration et des processus Studio du client"
METADATA = "export.metadata"
CUSTOMIZED = "customized.xml"
PROMPT_VERSION = "1"
NO_ENDPOINT = "endpoint REST d'import du Studio non confirmé (CUCUMBER_STUDIO_IMPORT_ENDPOINT vide)"
NO_SOURCE = ("source des fichiers du studio pendant le run non définie (CUCUMBER_STUDIO_SOURCE vide) : le dépôt "
             "studio n'est pas dans le classpath du job")

# Références d'un composant (règles de XmlDependencyExtractor du moteur)
_REF = re.compile(r"<(action|process|execution-event)-ref\b[^>]*?\bkey\s*=\s*\"([^\"]+)\"", re.S)
_LISTENER = re.compile(r"<execution-event-listener-definition\b[^>]*>", re.S)
_ATTR = re.compile(r"\b(on-event|execute)\s*=\s*\"([^\"]+)\"")
# Configuration exigée : objet cherché par code naturel, champ personnalisé
_NATURAL_ID = re.compile(r"\$(\w+)\.findByNaturalId\(\s*[\"']([^\"']+)[\"']\s*\)")
_CUSTOM_FIELD = re.compile(r"(?:\b(\w+)\.)?\b(custom(?:String|Integer|Long|Decimal|Double|Date|Boolean|Number)\d+)\b")
# Catégorie de configuration d'après le dépôt de données qui la cherche ; à défaut, le nom du dépôt
REPOSITORY_CATEGORIES = {"RefReportDocs": "document d'édition", "RefReportExchanges": "échange d'édition"}
CUSTOM_FIELD_CATEGORY = "champ personnalisé"
# Ordre d'import par type (un listener exige l'événement et le processus qu'il exécute)
TYPE_ORDER = {"execution-event": 0, "process": 1, "execution-event-listener": 2}
_MODULE = re.compile(r"^(?:spec-)?([a-z]+)-")


def enabled() -> bool:
    return os.getenv("CUCUMBER_INIT_STUDIO", "1").strip() != "0"


def import_endpoint() -> str:
    """Endpoint REST d'import du Studio, à faire confirmer ('' : composants commentés sous TODO-STUDIO)."""
    return os.getenv("CUCUMBER_STUDIO_IMPORT_ENDPOINT", "").strip()


def studio_source() -> str:
    """Où le step d'import lit les fichiers du studio pendant le run (CUCUMBER_STUDIO_SOURCE : dossier ou ressource
    du classpath) ; '' : non défini, composants commentés sous TODO-STUDIO."""
    return os.getenv("CUCUMBER_STUDIO_SOURCE", "").strip()


# ---------------------------------------------------------------------------
# Découverte (lecture git à la référence de la version testée, aucune copie)
# ---------------------------------------------------------------------------

def studio_repos(repos: dict, ref_for) -> dict:
    """{nom: (chemin, référence)} des dépôts du client qui portent un export.metadata à la racine."""
    out = {}
    for name, path in sorted(repos.items()):
        if "cucumber" in name.lower():
            continue
        ref = ref_for(path)
        if ref and _git(path, "cat-file", "-e", f"{ref}:{METADATA}").returncode == 0:
            out[name] = (path, ref)
    return out


def parse_metadata(text: str) -> dict:
    """export.metadata : {"owner", "composants": {nom: {type, kind, origine, description, commentaire}}}."""
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return {"owner": "", "composants": {}}
    components = {}
    for item in data.get("customComponents") or []:
        name = (item.get("componentName") or "").strip()
        if name:
            components[name] = {"type": item.get("type") or "process", "kind": item.get("customKind") or "",
                                "origine": item.get("originKey") or "", "description": item.get("description") or "",
                                "commentaire": item.get("comment") or ""}
    return {"owner": (data.get("owner") or "").strip(), "composants": components}


def read_studio(path: str, ref: str, repo: str = "") -> list:
    """
    Composants d'un dépôt studio à `ref` : [{nom, type, kind, origine, description, commentaire, depot, ref, xml,
    fichiers, owner}]. Un dossier avec customized.xml absent du manifeste est gardé (kind vide : non importable).
    """
    meta = parse_metadata(_git(path, "show", f"{ref}:{METADATA}").stdout)
    files = _git(path, "ls-tree", "-r", "--name-only", ref).stdout.splitlines()
    folders = {}
    for rel in files:
        parts = rel.split("/")
        if len(parts) == 2:
            folders.setdefault(parts[0], []).append(parts[1])
    out = []
    for name in sorted(set(meta["composants"]) | {f for f, names in folders.items() if CUSTOMIZED in names}):
        info = meta["composants"].get(name) or {"type": "", "kind": "", "origine": "", "description": "",
                                                "commentaire": ""}
        names = sorted(folders.get(name) or [])
        xml = _git(path, "show", f"{ref}:{name}/{CUSTOMIZED}").stdout if CUSTOMIZED in names else ""
        out.append({"nom": name, **info, "depot": repo or os.path.basename(path.rstrip("/\\")), "ref": ref,
                    "xml": xml, "fichiers": names, "owner": meta["owner"]})
    return out


def name_of(key: str) -> str:
    """Nom d'un composant tel que le moteur le compare (KeyName.getName : propriétaire « x/ » et version « @… »
    retirés)."""
    return (key or "").split("@", 1)[0].strip().rsplit("/", 1)[-1]


def dependencies(xml: str) -> set:
    """Noms des composants référencés : action-ref, process-ref, execution-event-ref ; on-event et execute d'un
    listener (règles du moteur, XmlDependencyExtractor)."""
    names = {name_of(m.group(2)) for m in _REF.finditer(xml or "")}
    for tag in _LISTENER.findall(xml or ""):
        names |= {name_of(value) for _attr, value in _ATTR.findall(tag)}
    return names - {""}


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def config_requirements(xml: str) -> list:
    """
    Configuration exigée par un composant, lue dans son XML (entités décodées) : [{categorie, code, entite, ligne}].
    Objet cherché par code naturel littéral (« $RefReportDocs.findByNaturalId("X") ») ; champ personnalisé
    (« customString1 », avec l'entité qui le porte quand elle précède : « refProduct.customString6 »).
    """
    text = html.unescape(xml or "")
    found, seen = [], set()
    for match in _NATURAL_ID.finditer(text):
        category = REPOSITORY_CATEGORIES.get(match.group(1), match.group(1))
        key = (category, match.group(2))
        if key not in seen:
            seen.add(key)
            found.append({"categorie": category, "code": match.group(2), "entite": match.group(1),
                          "ligne": _line_of(text, match.start())})
    for match in _CUSTOM_FIELD.finditer(text):
        entity = match.group(1) or ""
        key = (CUSTOM_FIELD_CATEGORY, match.group(2), entity)
        if key not in seen:
            seen.add(key)
            found.append({"categorie": CUSTOM_FIELD_CATEGORY, "code": match.group(2), "entite": entity,
                          "ligne": _line_of(text, match.start())})
    return found


def module_of(name: str) -> str:
    """Module de l'init d'un composant d'après son nom (« spec-wms-… », « tms-… ») : WMS, TMS, OMS…"""
    match = _MODULE.match((name or "").split("/")[-1])
    return match.group(1).upper() if match else ""


# ---------------------------------------------------------------------------
# Version testée : même règle que cucumber_hors_version (bundle.list)
# ---------------------------------------------------------------------------

def missing_components(repos: dict, tested_ref: str) -> set:
    """Composants du client listés au bundle.list de sa branche principale et absents de celui de la version testée
    (cucumber_hors_version.missing_components ; ensemble vide si rien ne prouve une absence)."""
    from tools.cucumber_hors_version import missing_components as missing
    return missing(repos, tested_ref)


# ---------------------------------------------------------------------------
# Plan : exclusions, ordre, configuration
# ---------------------------------------------------------------------------

def plan(components: list, missing: set = frozenset()) -> dict:
    """
    {"composants": [... ordonnés, avec cle (« owner/nom »), dependances (noms), module], "exclus": [{nom, cle,
    raison}], "configuration": [{categorie, code, entite, module, exige_par: [(cle, ligne)]}]}.
    Exclu : XML absent, composant absent du manifeste (kind inconnu), surcharge du Standard sans original.xml ou
    originKey (exigés par l'import), appel d'un composant `missing` (absent de la version testée), appel d'un composant
    exclu, dépendance cyclique entre composants du studio.
    """
    by_name, excluded = {}, {}
    for item in components:
        name = name_of(item["nom"])
        by_name[name] = {**item, "cle": f"{item['owner']}/{name}" if item.get("owner") else name,
                         "module": module_of(name), "dependances": sorted(dependencies(item.get("xml", "")) - {name})}
    for name, item in by_name.items():
        if not item.get("xml"):
            excluded[name] = f"{CUSTOMIZED} absent du dépôt studio"
        elif not item.get("kind"):
            excluded[name] = f"absent de {METADATA} (type de composant inconnu)"
        elif item["kind"] == "CUSTOMIZED_FROM_STANDARD" and not (item.get("origine")
                                                                 and "original.xml" in item.get("fichiers", [])):
            excluded[name] = "surcharge du Standard sans original.xml ou originKey (exigés par l'import)"
        else:
            absent = [d for d in item["dependances"] if d in missing and d not in by_name]
            if absent:
                excluded[name] = f"appelle {', '.join(absent)}, absent de la version testée (bundle.list)"
    changed = True
    while changed:                      # appel d'un composant exclu : exclu à son tour
        changed = False
        for name, item in by_name.items():
            blocked = [d for d in item["dependances"] if d in excluded]
            if name not in excluded and blocked:
                excluded[name] = f"appelle {', '.join(blocked)}, non importé"
                changed = True
    ordered, done, pending = [], set(), {n for n in by_name if n not in excluded}
    while pending:
        ready = sorted((n for n in pending if all(d in done or d not in by_name for d in by_name[n]["dependances"])),
                       key=lambda n: (TYPE_ORDER.get(by_name[n]["type"], 1), n))
        if not ready:
            for name in sorted(pending):
                excluded[name] = "dépendance cyclique entre composants du studio"
            break
        for name in ready:
            ordered.append(by_name[name])
            done.add(name)
            pending.discard(name)
    config = {}
    for item in ordered:
        for need in config_requirements(item.get("xml", "")):
            entry = config.setdefault((need["categorie"], need["code"]),
                                      {"categorie": need["categorie"], "code": need["code"],
                                       "entite": need["entite"], "module": item["module"], "exige_par": []})
            if need["entite"] and not entry["entite"]:
                entry["entite"] = need["entite"]
            entry["exige_par"].append((item["cle"], need["ligne"]))
    return {"composants": ordered,
            "exclus": [{"nom": n, "cle": by_name[n]["cle"], "raison": r} for n, r in sorted(excluded.items())],
            "configuration": sorted(config.values(), key=lambda c: (c["categorie"], c["code"]))}


# ---------------------------------------------------------------------------
# Steps du projet et lignes de la feature d'init
# ---------------------------------------------------------------------------

def config_expression(client_name: str, category: str) -> str:
    return f"INIT- {java_class_suffix(client_name)} configuration {category} {{string}}"


def studio_expression(client_name: str) -> str:
    return f"INIT- {java_class_suffix(client_name)} import du composant Studio {{string}}"


def java_path(client_name: str) -> str:
    return (f"src/test/java/cucumber/features/{java_package_segment(client_name)}/"
            f"Init{java_class_suffix(client_name)}StudioSteps.java")


def config_step(client_name: str, entry: dict) -> str:
    return "And " + config_expression(client_name, entry["categorie"]).replace("{string}", f'"{entry["code"]}"')


def studio_step(client_name: str, item: dict) -> str:
    return "And " + studio_expression(client_name).replace("{string}", f'"{item["nom"]}"')


def _origin(entry: dict) -> str:
    users = ", ".join(f"{key} ({CUSTOMIZED}:{line})" for key, line in entry["exige_par"][:3])
    more = f" et {len(entry['exige_par']) - 3} autre(s)" if len(entry["exige_par"]) > 3 else ""
    entity = f" de {entry['entite']}" if entry.get("entite") and entry["categorie"] == CUSTOM_FIELD_CATEGORY else ""
    return f"{entry['categorie']} {entry['code']}{entity} : exigé par {users}{more}"


def feature_lines(studio_plan: dict, client_name: str, module: str, indent: str, eol: str,
                  config_todo: dict = None, studio_todo: str = "") -> list:
    """
    Bloc de la feature d'init d'un module (BEGIN … END) : configuration exigée par les composants du module, puis
    composants dans l'ordre du plan, puis composants exclus (toujours commentés). `config_todo` : {(categorie, code):
    raison} des configurations non livrées ; `studio_todo` : raison commune des composants non importables
    (endpoint non confirmé, step non livré). [] si le module n'a rien.
    """
    config_todo = config_todo or {}
    config = [c for c in studio_plan.get("configuration") or [] if c["module"] == module]
    items = [c for c in studio_plan.get("composants") or [] if c["module"] == module]
    excluded = [c for c in studio_plan.get("exclus") or [] if module_of(c["nom"]) == module]
    if not (config or items or excluded):
        return []
    out = [f"{indent}{BEGIN}{eol}"]
    for entry in config:
        reason = config_todo.get((entry["categorie"], entry["code"]))
        if reason:
            out += [f"{indent}# {TODO_CONFIG} {_origin(entry)} — {reason}{eol}",
                    f"{indent}# {config_step(client_name, entry)}{eol}"]
        else:
            out += [f"{indent}# {_origin(entry)}{eol}", f"{indent}{config_step(client_name, entry)}{eol}"]
    for item in items:
        origin = f"{item['type']} {item['cle']} ({item['kind']}{', ' + item['origine'] if item.get('origine') else ''})"
        if studio_todo:
            out += [f"{indent}# {TODO_STUDIO} {origin} — {studio_todo}{eol}",
                    f"{indent}# {studio_step(client_name, item)}{eol}"]
        else:
            out += [f"{indent}# {origin}{eol}", f"{indent}{studio_step(client_name, item)}{eol}"]
    for item in excluded:
        out += [f"{indent}# {TODO_STUDIO} {item['cle']} — {item['raison']}{eol}",
                f"{indent}# {studio_step(client_name, item)}{eol}"]
    out.append(f"{indent}{END}{eol}")
    return out


_STEP_LINE = re.compile(r"^\s*(Given|When|Then|And|But|\*)\s+(.+?)\s*$")


def _anchor(lines: list) -> int:
    """Index d'insertion : après le dernier step d'initialisation globale ou de règles (et sa table), avant les
    fichiers du module spécifique ; -1 si la feature n'en a pas."""
    from tools.cucumber_init import GLOBAL_INIT_STEP, SPEC_STEP
    from tools.cucumber_simple_init import RULES_STEP, STD_FILES_STEP, STD_RULES_STEP
    anchors = (GLOBAL_INIT_STEP, STD_FILES_STEP, RULES_STEP, STD_RULES_STEP)
    last = -1
    for i, line in enumerate(lines):
        match = _STEP_LINE.match(line.rstrip("\r\n"))
        if not match or line.lstrip().startswith("#"):
            continue
        if match.group(2).startswith(SPEC_STEP):
            break
        if match.group(2).startswith(anchors):
            last = i
    if last < 0:
        return -1
    index = last + 1
    while index < len(lines) and lines[index].strip().startswith("|"):
        index += 1
    return index


def without_block(text: str) -> str:
    """Feature sans le bloc de cucumber_init_studio (BEGIN … END inclus)."""
    lines = (text or "").splitlines(keepends=True)
    out, inside = [], False
    for line in lines:
        stripped = line.strip()
        if stripped == BEGIN:
            inside = True
            continue
        if inside and stripped == END:
            inside = False
            continue
        if not inside:
            out.append(line)
    return "".join(out)


def insert_block(text: str, block: list) -> str:
    """
    Feature avec le bloc `block` (feature_lines) à sa place ; un bloc existant est remplacé, jamais dupliqué : deux
    appels successifs donnent le même texte. Sans ancre (pas d'initialisation globale), la feature est inchangée.
    """
    base = without_block(text)
    if not block:
        return base
    lines = base.splitlines(keepends=True)
    index = _anchor(lines)
    if index < 0:
        return text
    if index > 0 and not lines[index - 1].endswith(("\n", "\r")):
        lines[index - 1] += block[0][len(block[0].rstrip("\r\n")):] or "\n"
    lines[index:index] = block
    return "".join(lines)


def indent_eol(text: str) -> tuple:
    """Indentation et fin de ligne des steps de la feature (défauts : 4 espaces, \\n)."""
    for line in (text or "").splitlines(keepends=True):
        if _STEP_LINE.match(line.rstrip("\r\n")):
            return line[:len(line) - len(line.lstrip())], ("\r\n" if line.endswith("\r\n") else "\n")
    return "    ", "\n"


# ---------------------------------------------------------------------------
# Contrôles de la classe écrite par Claude, codes créés, bilan
# ---------------------------------------------------------------------------

def expected_expressions(studio_plan: dict, client_name: str, with_studio: bool) -> list:
    out = sorted({config_expression(client_name, c["categorie"]) for c in studio_plan.get("configuration") or []})
    if with_studio and studio_plan.get("composants"):
        out.append(studio_expression(client_name))
    return out


def check_java(text: str, expected: list, std_expressions=(), endpoint: str = "") -> list:
    """
    Contrôles de la classe des steps Studio : chaque expression attendue définie une fois, absente du Standard ;
    aucune méthode vide ni PendingException ; chaque méthode lit avant de créer (idempotence) ; l'import Studio
    appelle l'endpoint confirmé. Une erreur par écart.
    """
    if not expected:
        return []
    if not text:
        return ["classe des steps Studio absente"]
    defined = step_expressions(text)[0]
    errors = []
    for expression in expected:
        count = defined.count(expression)
        if count != 1:
            errors.append(f"step « {expression} » défini {count} fois dans la classe (attendu : une fois)")
        if expression in set(std_expressions):
            errors.append(f"step « {expression} » déjà défini par le Standard : nom à rendre unique")
    for method in _java_methods(text):
        if not set(method["steps"]) & set(expected):
            continue
        body = method["body"]
        if "PendingException" in body or not method["masked"].strip("{} \n\r\t"):
            errors.append(f"méthode {method['name']} vide ou en attente (PendingException) : à implémenter")
        elif not re.search(r"\b(get|find|exist|search|read|load|lire|cherch)\w*\s*\(", body, re.I):
            errors.append(f"méthode {method['name']} : aucune lecture avant création (step non idempotent)")
    if endpoint and any("import du composant Studio" in e for e in expected) and endpoint not in text:
        errors.append(f"import Studio : l'endpoint confirmé « {endpoint} » n'est pas appelé")
    return errors


def remaining_todo(studio_plan: dict, remaining: list) -> dict:
    """{(categorie, code): raison} des configurations déclarées non créables par Claude (« <catégorie> <code> :
    raison »)."""
    out = {}
    for entry in studio_plan.get("configuration") or []:
        prefix = f"{entry['categorie']} {entry['code']}"
        for line in remaining or []:
            if line.strip().startswith(prefix) and line.strip()[len(prefix):].lstrip().startswith((":", "—", "-")):
                out[(entry["categorie"], entry["code"])] = line.strip()[len(prefix):].lstrip(" :—-")[:200] \
                    or "non créable par l'API"
    return out


def created_codes(text: str) -> dict:
    """{catégorie: [codes]} créés par les lignes actives du bloc Studio d'une feature d'init (init_client.json)."""
    codes = {}
    pattern = re.compile(r"^\s*(?:Given|When|Then|And|But|\*)\s+INIT- \S+ (configuration (.+?)|import du composant "
                         r"Studio) \"([^\"]+)\"\s*$")
    for line in (text or "").splitlines():
        match = pattern.match(line)
        if not match or line.lstrip().startswith("#"):
            continue
        category = f"config:{match.group(2)}" if match.group(2) else "processus_studio"
        codes.setdefault(category, []).append(match.group(3))
    return codes


def todo_lines(text: str) -> list:
    """Lignes TODO-STUDIO et TODO-CONFIG d'une feature (constats du bilan)."""
    return [line.strip()[2:] for line in (text or "").splitlines()
            if line.strip().startswith((f"# {TODO_STUDIO}", f"# {TODO_CONFIG}"))]


def findings(studio_plan: dict, config_todo: dict, studio_todo: str) -> list:
    """Constats du bilan : [{type, sujet, raison}] des composants et configurations non importés."""
    out = [{"type": "studio_non_importe", "sujet": e["cle"], "raison": e["raison"]}
           for e in studio_plan.get("exclus") or []]
    if studio_todo:
        out += [{"type": "studio_non_importe", "sujet": c["cle"], "raison": studio_todo}
                for c in studio_plan.get("composants") or []]
    out += [{"type": "configuration_non_creee", "sujet": f"{category} {code}", "raison": reason}
            for (category, code), reason in sorted((config_todo or {}).items())]
    return out


def summary(studio_plan: dict, config_todo: dict, studio_todo: str) -> str:
    items = studio_plan.get("composants") or []
    config = studio_plan.get("configuration") or []
    imported = 0 if studio_todo else len(items)
    return (f"Studio : {imported}/{len(items) + len(studio_plan.get('exclus') or [])} composant(s) importé(s), "
            f"{len(config) - len(config_todo or {})}/{len(config)} configuration(s) créée(s)"
            + (f" ; non importés : {studio_todo}" if studio_todo and items else ""))


def read_local(path: str) -> str:
    return _read_text_file(path) if path and os.path.exists(path) else ""
