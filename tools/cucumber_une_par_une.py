"""
Étape 5 de l'onglet simplifié : « Tester tâche par tâche » (0 token ici).

Une ligne de l'étape 5 est un ticket Jira, qui peut regrouper beaucoup de tâches (spécifiques) : générées ensemble,
elles partent en lots de CUCUMBER_BATCH_SIZE. Ce mode découpe les lignes cochées en tâches et lance une exécution
de main.py PAR TÂCHE, avec un lot d'une seule tâche (--taille-lot 1), l'une après l'autre :

- file (`task_queue`) : tâches à tester, risque élevé d'abord ; les autres sont écartées avec leur raison (déjà verte,
  couverte par une autre, réponse attendue, non testable, sans objet, hors périmètre, relance inutile) ;
- garde-fou (`other_pending_lots`) : un lot non terminé d'une autre tâche serait repris par chaque exécution (quota
  consommé pour rien) : la série refuse de démarrer ;
- série (`main`) : processus détaché `main.py … --specifics a,b,c --une-par-une`, qui ne prend pas le verrou du client
  (chaque exécution enfant le prend) et attend qu'il soit libre avant chaque tâche ; suivi dans
  .tmp/cucumber/<client>/une_par_une.json, arrêt propre après la tâche en cours (une_par_une.stop) ; résultat de
  l'étape 5 enregistré par la série elle-même (la page peut être fermée).
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime

from tools import cucumber_tools

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RISK_ORDER = {"élevé": 0, "moyen": 1, "faible": 2}
# États de couverture (cucumber_coverage.STATES) d'une tâche à confier à la série
TO_TEST = ("non_couvert", "partiel", "echec", "desactive", "non_execute", "a_confirmer")
SKIPPED = {"vert": "déjà verte", "en_attente": "couverte par une autre tâche",
           "non_testable": "non testable aujourd'hui", "sans_objet": "sans objet",
           "hors_perimetre": "hors périmètre (module exclu)"}
# Options de la commande d'origine que la série pose elle-même pour chaque tâche
_SERIES_OPTIONS = {"--une-par-une": 0, "--specifics": 1, "--complete": 0, "--reprise": 0, "--resume": 0,
                   "--from-import": 1, "--taille-lot": 1, "--max-lots": 1}
# Codes retour de main.py qui arrêtent la série : environnement en échec, verrou du client impossible à prendre
STOP_CODES = {2: "la génération s'est arrêtée avant tout lot (problème d'environnement)",
              3: "le verrou du client n'a pas pu être pris (autre génération en cours)"}


def task_queue(rows: list, ids: list) -> dict:
    """
    Tâches de `ids` à tester une par une, d'après les lignes de cucumber_coverage.coverage_rows :
    {"taches": [{id, tache, risque}], "ecartees": [{id, tache, raison}]} ; risque élevé d'abord, puis effort.
    """
    by_id = {r["id"]: r for r in rows}
    wanted = list(dict.fromkeys(i for i in ids if i))
    queue, skipped = [], []
    for spec_id in wanted:
        row = by_id.get(spec_id)
        if not row:
            skipped.append({"id": spec_id, "tache": spec_id, "raison": "absente de l'inventaire"})
            continue
        reason = SKIPPED.get(row["etat"])
        if not reason and row["etat"] == "a_confirmer" and (row.get("evaluation") or {}).get("attendues"):
            reason = "réponse attendue (question en suspens)"
        if not reason and row.get("relance_inutile"):
            reason = "relance inutile : " + str((row["relance_inutile"] or {}).get("raison") or "même résultat attendu")
        if not reason and row["etat"] not in TO_TEST:
            reason = f"état {row['etat']}"
        if reason:
            cause = row.get("cause") if row["etat"] in ("non_testable", "sans_objet", "en_attente") else ""
            skipped.append({"id": spec_id, "tache": row.get("titre") or row.get("tache") or spec_id,
                            "raison": reason + (f" — {cause}" if cause else "")})
            continue
        queue.append(row)
    queue.sort(key=lambda r: (RISK_ORDER.get(r.get("risque"), 9), r.get("effort") or 0))
    return {"taches": [{"id": r["id"], "tache": r.get("titre") or r.get("tache") or r["id"],
                        "risque": r.get("risque", "")} for r in queue],
            "ecartees": skipped}


def queue_for(client: str, ids: list) -> dict:
    """File de la série pour le client (inventaire et couverture du moment)."""
    from tools import cucumber_coverage
    rows = cucumber_coverage.coverage_rows(client, cucumber_tools.load_inventory(client))
    return task_queue(rows, ids)


def split_ids(row_ids: list) -> list:
    """Identifiants des lignes cochées (« a,b,c » pour un ticket à plusieurs tâches) → tâches, sans doublon."""
    return list(dict.fromkeys(i.strip() for ids in row_ids for i in (ids or "").split(",") if i.strip()))


def other_pending_lots(state: dict, ids: list) -> list:
    """Numéros des lots non terminés qui concernent une autre tâche que `ids` : chaque exécution les reprendrait."""
    wanted = set(ids)
    return [lot["numero"] for lot in cucumber_tools.pending_lots(state or {})
            if set(lot.get("ids") or []) - wanted or not lot.get("ids")]


# ---------------------------------------------------------------------------
# Suivi et arrêt de la série
# ---------------------------------------------------------------------------

def progress_path(client: str) -> str:
    return os.path.join(cucumber_tools.cache_dir(client), "une_par_une.json")


def stop_path(client: str) -> str:
    return os.path.join(cucumber_tools.cache_dir(client), "une_par_une.stop")


def load_progress(client: str) -> dict:
    return cucumber_tools._read_json(progress_path(client), {}) or {}


def running(client: str) -> dict:
    """Série vivante du client (processus en cours) ; {} sinon."""
    from tools import cucumber_lock
    progress = load_progress(client)
    if not progress or progress.get("fin"):
        return {}
    alive, start = cucumber_lock.process_info(int(progress.get("pid") or 0))
    if not alive or (progress.get("depart") and start and progress["depart"] != start):
        return {}
    return progress


def request_stop(client: str) -> None:
    """Demande l'arrêt de la série après la tâche en cours."""
    cucumber_tools._write_text(stop_path(client), datetime.now().isoformat(timespec="seconds"))


def stop_requested(client: str) -> bool:
    return os.path.exists(stop_path(client))


def clear_stop(client: str) -> None:
    try:
        os.remove(stop_path(client))
    except FileNotFoundError:
        pass


def progress_line(progress: dict) -> str:
    """« 3/12 — Contenu, move (2 vertes, 0,85 $) » : avancement lisible de la série."""
    tasks, done = progress.get("taches") or [], progress.get("faites") or []
    current = progress.get("en_cours") or {}
    green = sum(1 for d in done if d.get("vert"))
    head = (f"{len(done) + 1}/{len(tasks)} — {current.get('tache', '')}" if current
            else f"{len(done)}/{len(tasks)} terminée(s)")
    return f"{head} ({green} verte{'s' if green > 1 else ''} sur {len(done)} terminée{'s' if len(done) > 1 else ''})"


# ---------------------------------------------------------------------------
# Série (processus main.py --une-par-une)
# ---------------------------------------------------------------------------

def child_argv(argv: list) -> list:
    """Arguments de la commande d'origine sans les options que la série pose elle-même pour chaque tâche."""
    out, i = [], 0
    while i < len(argv):
        option = argv[i].split("=", 1)[0]
        if option in _SERIES_OPTIONS:
            i += 1 + (_SERIES_OPTIONS[option] if "=" not in argv[i] else 0)
            continue
        out.append(argv[i])
        i += 1
    return out


def wait_lock(client: str, delay: float = 6 * 3600.0, step: float = 30.0) -> bool:
    """Attend que le verrou du client soit libre (boucle de correction, autre génération)."""
    from tools import cucumber_lock
    end = time.monotonic() + delay
    while time.monotonic() < end:
        if not cucumber_lock.holder(client):
            return True
        time.sleep(step)
    return False


def run_child(argv: list, log=print) -> int:
    """main.py enfant, sortie relayée ligne à ligne (journal de la série, suivi en direct par l'IHM)."""
    process = subprocess.Popen([sys.executable, os.path.join(RACINE, "main.py"), *argv], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                               errors="replace", env={**os.environ, "PYTHONUNBUFFERED": "1",
                                                      "PYTHONIOENCODING": "utf-8"})
    for line in process.stdout:
        log(line.rstrip("\n"))
    return process.wait()


def run_series(client: str, ids: list, argv: list, log=print, child=run_child, lock_free=wait_lock) -> int:
    """
    Série tâche par tâche : 0 si toutes vertes, 1 sinon, 4 si refusée (autres lots en attente, aucune tâche).
    `child` et `lock_free` remplaçables dans les tests.
    """
    from tools import cucumber_lock, cucumber_simple
    state = cucumber_tools.load_state(client)
    pending = other_pending_lots(state, ids)
    if pending:
        log(f"[UNE-PAR-UNE] ⛔ Lot(s) non terminé(s) d'autres tâches : {', '.join(map(str, pending))}. Chaque exécution "
            f"les reprendrait aussi : terminez-les ou excluez-les avant de lancer la série.")
        return 4
    plan = queue_for(client, ids)
    for item in plan["ecartees"]:
        log(f"[UNE-PAR-UNE] Écartée : {item['id']} — {item['tache']} : {item['raison']}")
    if not plan["taches"]:
        log("[UNE-PAR-UNE] Aucune tâche à tester.")
        return 4
    clear_stop(client)
    base = child_argv(argv)
    progress = {"pid": os.getpid(), "depart": cucumber_lock.process_info(os.getpid())[1],
                "debut": datetime.now().isoformat(timespec="seconds"), "taches": plan["taches"],
                "ecartees": plan["ecartees"], "faites": [], "en_cours": {}}
    cucumber_tools._write_json(progress_path(client), progress)
    log(f"[UNE-PAR-UNE] {len(plan['taches'])} tâche(s) à tester une par une, risque élevé d'abord.")
    stopped = ""
    for index, task in enumerate(plan["taches"]):
        if stop_requested(client):
            stopped = "arrêt demandé"
            break
        if not lock_free(client):
            stopped = STOP_CODES[3]
            break
        progress["en_cours"] = {**task, "debut": datetime.now().isoformat(timespec="seconds")}
        cucumber_tools._write_json(progress_path(client), progress)
        current = cucumber_tools.load_state(client)
        before = cucumber_simple.lots_signature(current, task["id"])
        mode = cucumber_simple.generation_mode(current, task["id"])
        log(f"[UNE-PAR-UNE] ▶ {index + 1}/{len(plan['taches'])} — {task['id']} — {task['tache']} "
            f"(risque {task['risque'] or '?'})")
        code = child([*base, "--specifics", task["id"], *mode, "--taille-lot", "1"])
        after_state = cucumber_tools.load_state(client)
        if code != 0 and (code in STOP_CODES or cucumber_simple.lots_signature(after_state, task["id"]) == before):
            why = STOP_CODES.get(code) or f"exécution interrompue avant son résultat (code {code})"
            line = {"id": task["id"], "libelle": task["tache"], "vert": False, "resultat": f"Non terminée : {why}."}
        else:
            line = cucumber_simple.feature_result(after_state, task["id"], task["tache"])
        progress["faites"].append({**line, "code": code, "fin": datetime.now().isoformat(timespec="seconds")})
        progress["en_cours"] = {}
        cucumber_tools._write_json(progress_path(client), progress)
        log(f"[UNE-PAR-UNE] {'✅' if line['vert'] else '⚠️'} {task['id']} : {line['resultat']}")
        if code in STOP_CODES:
            stopped = STOP_CODES[code]
            break
    done = progress["faites"]
    green = sum(1 for d in done if d["vert"])
    remaining = len(plan["taches"]) - len(done)
    summary = (f"Tâche par tâche : {green}/{len(done)} tâche(s) verte(s)"
               + (f", {remaining} non lancée(s) ({stopped})" if remaining else "") + ".")
    state = cucumber_tools.load_state(client)
    previous = ((state.get("simple") or {}).get("tests") or {}).get("detail", {}).get("fonctionnalites") or []
    lines = [{k: d[k] for k in ("id", "libelle", "vert", "resultat")} for d in done]
    cucumber_simple.record_step(state, "tests", "ok" if done and green == len(done) and not remaining else "echec",
                                summary, {"fonctionnalites": cucumber_simple.merge_features(previous, lines)})
    cucumber_tools.save_state(client, state)
    progress.update(fin=datetime.now().isoformat(timespec="seconds"), arret=stopped, resume=summary)
    cucumber_tools._write_json(progress_path(client), progress)
    clear_stop(client)
    log(f"[UNE-PAR-UNE] {summary}")
    return 0 if done and green == len(done) and not remaining else 1


def main(args) -> int:
    """Point d'entrée de main.py --une-par-une (sans verrou : chaque exécution enfant le prend)."""
    ids = split_ids([args.specifics])
    if not ids:
        print("[UNE-PAR-UNE] --specifics est obligatoire avec --une-par-une.")
        return 4
    return run_series(args.client_name, ids, sys.argv[1:], log=lambda line: print(line, flush=True))
