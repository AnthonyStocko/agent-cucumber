"""
Spécifiques absents du code testé, mis de côté dans la copie de test (mode configuration copiée, 0 token).

La copie vient de la base du client, où le Studio peut être en avance sur l'application testée : un processus
personnalisé y appelle alors une action livrée seulement dans la version suivante. L'application le passe en
DEPENDENCY_MISSING au démarrage et tous les tests qui l'utilisent échouent.

- Composant absent : listé dans le bundle.list du client à sa branche principale (origin/HEAD), pas dans celui de la
  version testée. Version testée = branche principale : rien n'est absent, rien n'est mis de côté.
- Mise de côté : le processus revient à sa dernière version VALID sans composant absent ; les versions plus récentes
  sont retirées de la copie (les autres lectures de l'agent prennent la dernière version de chaque processus).
- Un processus sans version antérieure utilisable est lui-même absent pour ceux qui l'appellent ; il est laissé tel
  quel et signalé.

Écriture dans le seul schéma de test, refaite après chaque restauration ; la base du client et l'instantané de
référence ne sont jamais modifiés. CUCUMBER_HORS_VERSION=0 désactive.

Mode « standard + import » (défaut, CLAUDE.md § 11) : aucune copie, donc rien à mettre de côté ici ; la même règle
(missing_components) écarte avant import les composants du dépôt studio qui appellent un composant absent
(cucumber_init_studio).
"""
import os
import re

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")
_UUID = re.compile(r"^[0-9a-fA-F-]{36}$")
VERSIONS_SQL = (
    "SELECT v.component_name || '|' || v.version || '|' || v.id || '|' || coalesce(v.status, '') || '|' || "
    "CASE WHEN p.custom_process_version = v.id THEN '1' ELSE '0' END || '|' || "
    "coalesce((SELECT string_agg(d.dependency, ',') FROM kis_custom_process_version_dps d "
    "WHERE d.custom_process_version_id = v.id), '') "
    "FROM kis_custom_process_version v JOIN kis_custom_process p ON p.component_name = v.component_name")


def enabled() -> bool:
    return os.getenv("CUCUMBER_HORS_VERSION", "1").strip() != "0"


def missing_components(repos: dict, tested_ref: str) -> set:
    """Composants du client présents à sa branche principale et absents de la version testée (bundle.list)."""
    from tools.cucumber_anticipation import ClientSources, bundle_versions
    from tools.cucumber_tools import pick_ref

    def components(ref: str) -> set:
        sources = ClientSources(repos, lambda path: pick_ref(path, (ref,)))
        return set(bundle_versions(sources.bundle_lists())["forks"])
    tested = components(tested_ref) if tested_ref else set()
    # bundle.list de la version testée illisible : rien ne prouve une absence
    return components("origin/HEAD") - tested if tested else set()


def parse_versions(output: str) -> list:
    rows = []
    for line in (output or "").splitlines():
        cells = line.strip().split("|")
        if len(cells) == 6 and cells[1].isdigit() and _UUID.match(cells[2]):
            rows.append({"nom": cells[0], "version": int(cells[1]), "id": cells[2], "statut": cells[3],
                         "courante": cells[4] == "1", "dependances": {d for d in cells[5].split(",") if d}})
    return rows


def plan(rows: list, missing: set) -> tuple:
    """([{nom, de, vers, id, retirees, absents}], [{nom, version, absents}] sans version antérieure utilisable)."""
    by_name = {}
    for row in rows:
        by_name.setdefault(row["nom"], []).append(row)
    absent = set(missing)
    while True:
        moves, stuck = [], []
        for name, versions in sorted(by_name.items()):
            current = next((v for v in versions if v["courante"]), None)
            if not current or not current["dependances"] & absent:
                continue
            found = sorted(current["dependances"] & absent)
            usable = [v for v in versions if v["version"] < current["version"] and v["statut"] == "VALID"
                      and not v["dependances"] & absent]
            if not usable:
                stuck.append({"nom": name, "version": current["version"], "absents": found})
                continue
            target = max(usable, key=lambda v: v["version"])
            moves.append({"nom": name, "de": current["version"], "vers": target["version"], "id": target["id"],
                          "retirees": [v["id"] for v in versions if v["version"] > target["version"]],
                          "absents": found})
        blocked = {s["nom"] for s in stuck}
        if blocked <= absent:
            return moves, stuck
        absent |= blocked


def statements(schema: str, moves: list) -> str:
    """Transaction de mise de côté ('' si rien à faire)."""
    if not moves:
        return ""
    if not _IDENTIFIER.match(schema or ""):
        raise ValueError(f"schéma de test invalide : {schema!r}")
    sql = ["BEGIN", f'SET LOCAL search_path TO "{schema}"']
    for move in moves:
        ids = ", ".join(f"'{i}'" for i in move["retirees"])
        sql += [f"UPDATE kis_custom_process SET custom_process_version = '{move['id']}' "
                f"WHERE custom_process_version IN ({ids})",
                f"DELETE FROM kis_custom_process_version_dps WHERE custom_process_version_id IN ({ids})",
                f"DELETE FROM kis_custom_process_version WHERE id IN ({ids})"]
    return "; ".join(sql + ["COMMIT"]) + ";"


def set_aside(client_name: str, profile: dict, schema: str, log) -> list:
    """Mise de côté dans `schema`, juste restauré. Renvoie les processus ramenés à une version antérieure."""
    if not enabled():
        return []
    from tools import db_restore
    from tools.cucumber_tools import git_repos, load_inventory
    root = load_inventory(client_name).get("depot_client") or ""
    ref = (((profile or {}).get("version_client") or {}).get("deduction") or {}).get("ref_client") or ""
    if not (ref and os.path.isdir(root)):
        return []
    missing = missing_components(git_repos(root), ref)
    if not missing:
        return []
    if not _IDENTIFIER.match(schema or ""):
        raise ValueError(f"schéma de test invalide : {schema!r}")
    conn = db_restore.target_connection()
    quiet = lambda _m: None  # noqa: E731
    result = db_restore._psql(conn, f'SET search_path TO "{schema}"; {VERSIONS_SQL};', quiet)
    if result.returncode != 0:
        raise RuntimeError((result.stderr or "").strip()[:200])
    moves, stuck = plan(parse_versions(result.stdout), missing)
    if moves:
        result = db_restore._psql(conn, statements(schema, moves), quiet)
        if result.returncode != 0:
            raise RuntimeError((result.stderr or "").strip()[:200])
    for move in moves:
        log(f"⏸ Mis de côté, absent de la version testée ({ref}) : {move['nom']} v{move['de']} → v{move['vers']} "
            f"(appelle {', '.join(move['absents'])}).")
    for item in stuck:
        log(f"⚠️ {item['nom']} v{item['version']} appelle {', '.join(item['absents'])}, absent de la version testée "
            f"({ref}), et n'a aucune version antérieure utilisable : laissé tel quel.")
    return moves
