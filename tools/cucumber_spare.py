"""
Copie de réserve du mode « configuration copiée » : la copie de référence est restaurée À L'AVANCE, en arrière-plan,
dans un schéma de réserve (CUCUMBER_SPARE_SCHEMA, ex. cucumber_customer_2), pendant que Claude corrige ou que Jenkins
tourne. Avant le run suivant, le schéma de test et la réserve échangent leurs noms (trois ALTER SCHEMA … RENAME dans
une transaction, quelques secondes) au lieu d'une restauration complète (6 à 9 min) attendue par le run.

- pg_restore ne sait pas renommer un schéma et la référence porte le nom du schéma de test : une seconde référence au
  nom de la réserve est faite une fois par référence (copie fraîche renommée en réserve, pg_dump, nom rétabli), juste
  après une restauration classique, Jenkins libre ;
- état de la réserve dans <référence>/reserve.json : statut (en_cours, prete, echec, utilisee), référence d'origine,
  processus qui la restaure ; une réserve n'est prise que prête et faite de la référence en cours ;
- restauration en cours dans ce processus : attendue avant le run ; dans un processus disparu (génération arrêtée) :
  réserve ignorée, restauration classique ;
- la réserve ne sert qu'à l'agent : aucun build ne doit tourner sur son slot (RunGuard arrête un run qui n'est pas
  sur le schéma de test).

Sans CUCUMBER_SPARE_SCHEMA : restauration classique avant chaque run (comportement d'origine).
"""
import json
import os
import threading
import time
from datetime import datetime

STATE_FILE = "reserve.json"
_threads = {}


def spare_schema(test_schema: str) -> str:
    """Schéma de réserve configuré ('' : inactif, ou invalide / identique au schéma de test)."""
    from tools import db_restore
    spare = os.getenv("CUCUMBER_SPARE_SCHEMA", "").strip()
    if not spare or not db_restore._IDENTIFIER.match(spare) or spare.lower() == (test_schema or "").lower() \
            or spare.lower() in ("public", "information_schema", "pg_catalog"):
        return ""
    return spare


def spare_dump_path(reference_dump: str, spare: str) -> str:
    root, ext = os.path.splitext(reference_dump)
    return f"{root}-reserve-{spare}{ext or '.pgdump'}"


def _state_path(reference_dump: str) -> str:
    return os.path.join(os.path.dirname(reference_dump), STATE_FILE)


def load_state(reference_dump: str) -> dict:
    try:
        with open(_state_path(reference_dump), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_state(reference_dump: str, state: dict) -> None:
    with open(_state_path(reference_dump), "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)


def _alive(pid, start: str = "") -> bool:
    """Processus `pid` vivant (et le même : date de départ `start`, contre la réutilisation d'un pid)."""
    if not pid:
        return False
    if int(pid) == os.getpid():
        return True
    from agent_socle.verrou import process_info
    alive, started = process_info(int(pid))
    return bool(alive) and not (start and started and start != started)


def _process_start() -> str:
    from agent_socle.verrou import process_info
    return process_info(os.getpid())[1] or ""


def ensure_spare_dump(conn: dict, reference_dump: str, schema: str, spare: str, log) -> str:
    """
    Référence au nom de la réserve (faite une fois par référence) : `schema`, fraîchement restauré, est renommé en
    réserve le temps d'un pg_dump, puis reprend son nom. Jenkins doit être libre. Renvoie son chemin ('' si échec).
    """
    from tools import db_restore
    path = spare_dump_path(reference_dump, spare)
    if os.path.exists(path):
        return path
    folder = os.path.dirname(reference_dump)
    for name in os.listdir(folder):
        old = os.path.join(folder, name)
        if "-reserve-" in name and not name.startswith(os.path.basename(path)):
            os.remove(old)
    started = time.time()
    renamed = False
    try:
        if db_restore.schema_exists(conn, spare, log):
            if db_restore._psql(conn, f'DROP SCHEMA "{spare}" CASCADE;', log).returncode != 0:
                raise db_restore.RestoreError(f"suppression de la réserve {spare} impossible")
        if db_restore._psql(conn, f'ALTER SCHEMA "{schema}" RENAME TO "{spare}";', log).returncode != 0:
            raise db_restore.RestoreError(f"renommage {schema} → {spare} impossible")
        renamed = True
        db_restore.dump_schema(conn, spare, path + ".tmp", log)
        os.replace(path + ".tmp", path)
        log(f"Référence de la réserve {spare} créée ({int(time.time() - started)} s) : {os.path.basename(path)}")
        return path
    except (db_restore.RestoreError, OSError) as e:
        log(f"⚠️ Référence de la réserve non créée : {str(e)[:300]} — restauration classique avant chaque run.")
        return ""
    finally:
        if renamed and db_restore._psql(conn, f'ALTER SCHEMA "{spare}" RENAME TO "{schema}";', log).returncode != 0:
            raise RuntimeError(f"schéma de test resté sous le nom {spare} : ALTER SCHEMA \"{spare}\" RENAME TO "
                               f"\"{schema}\" à faire à la main")


def start_background(conn: dict, reference_dump: str, spare_dump: str, spare: str, log) -> None:
    """Restauration de la réserve en arrière-plan (thread non démon : le processus l'attend avant de finir)."""
    from tools import db_restore
    state = {"schema": spare, "reference": reference_dump, "dump": spare_dump, "statut": "en_cours",
             "pid": os.getpid(), "depart": _process_start(), "debut": datetime.now().isoformat(timespec="seconds")}
    _save_state(reference_dump, state)
    quiet = []

    def work():
        started = time.time()
        try:
            db_restore.restore_dump(conn, spare_dump, spare, spare, quiet.append, exclude=False)
            state.update(statut="prete", duree_s=int(time.time() - started))
        except Exception as e:  # noqa: BLE001 - réserve inutilisable : restauration classique au prochain run
            state.update(statut="echec", erreur=str(e)[:300])
        state["fin"] = datetime.now().isoformat(timespec="seconds")
        _save_state(reference_dump, state)
        log(f"Réserve {spare} " + (f"prête ({state['duree_s']} s, en arrière-plan)" if state["statut"] == "prete"
                                   else f"en échec : {state.get('erreur', '')}"))

    thread = threading.Thread(target=work, name=f"reserve-{spare}", daemon=False)
    _threads[reference_dump] = thread
    thread.start()
    log(f"Restauration de la réserve {spare} lancée en arrière-plan pour le run suivant.")


def _wait(reference_dump: str, log, timeout_s: int) -> dict:
    """État de la réserve une fois sa restauration finie (attendue si elle tourne encore)."""
    state = load_state(reference_dump)
    if state.get("statut") != "en_cours":
        return state
    thread = _threads.get(reference_dump)
    started = time.time()
    if thread and thread.is_alive():
        log(f"Attente de la fin de la restauration de la réserve {state.get('schema')}…")
        thread.join(timeout_s)
    else:
        while _alive(state.get("pid"), state.get("depart", "")) and state.get("statut") == "en_cours" and time.time() - started < timeout_s:
            time.sleep(5)
            state = load_state(reference_dump)
    state = load_state(reference_dump)
    if state.get("statut") == "en_cours":
        waited = int(time.time() - started)
        log(f"⚠️ Réserve encore en cours de restauration après {waited} s"
            + ("" if _alive(state.get("pid"), state.get("depart", "")) else " (processus arrêté)") + " : restauration classique.")
        return {}
    if time.time() - started > 1:
        log(f"Réserve attendue {int(time.time() - started)} s.")
    return state


def swap(conn: dict, schema: str, spare: str, log) -> bool:
    from tools import db_restore
    parked = f"{schema}_permute"[:63]
    result = db_restore._psql(conn, f'BEGIN; ALTER SCHEMA "{schema}" RENAME TO "{parked}"; '
                                    f'ALTER SCHEMA "{spare}" RENAME TO "{schema}"; '
                                    f'ALTER SCHEMA "{parked}" RENAME TO "{spare}"; COMMIT;', log)
    return result.returncode == 0


def take(conn: dict, reference_dump: str, schema: str, spare: str, log, timeout_s: int = 1200) -> bool:
    """Réserve prête et faite de cette référence : échangée avec le schéma de test (True). Sinon rien (False)."""
    from tools import db_restore
    state = _wait(reference_dump, log, timeout_s)
    if state.get("statut") != "prete" or state.get("reference") != reference_dump or state.get("schema") != spare:
        return False
    expected = db_restore.count_tables(conn, schema, log)
    found = db_restore.count_tables(conn, spare, log)
    if found <= 0 or (expected > 0 and found < expected):
        log(f"⚠️ Réserve {spare} incomplète ({found} tables pour {expected}) : restauration classique.")
        return False
    if not swap(conn, schema, spare, log):
        log(f"⚠️ Échange {schema} ↔ {spare} impossible : restauration classique.")
        return False
    state.update(statut="utilisee", utilisee=datetime.now().isoformat(timespec="seconds"))
    _save_state(reference_dump, state)
    return True


def prepared_restore(client_name: str, reference_dump: str, schema: str, spare: str, log) -> dict:
    """
    Copie de référence remise dans `schema` avant un run (Jenkins libre) : par échange avec la réserve si elle est
    prête, sinon par restauration classique (suivie, une fois par référence, de la référence de la réserve) ; puis
    la réserve est relancée en arrière-plan pour le run suivant. Même entrée que db_restore.restore_reference.
    """
    from tools import db_restore
    conn = db_restore.target_connection()
    started = time.time()
    if take(conn, reference_dump, schema, spare, log):
        entry = {"date": datetime.now().isoformat(timespec="seconds"), "ok": True, "reference_restauree": True,
                 "permutation": spare, "duree_s": int(time.time() - started),
                 "source": f"réserve {spare} (référence {os.path.basename(reference_dump)})",
                 "cible": f"{db_restore.describe(conn)} / {schema}",
                 "message": f"copie de référence prise dans la réserve {spare} (échange des noms)"}
        db_restore._record(client_name, entry)
        log(f"Copie de référence prise dans la réserve {spare} : échange {schema} ↔ {spare} "
            f"({entry['duree_s']} s au lieu d'une restauration complète).")
    else:
        entry = db_restore.restore_reference(client_name, reference_dump, schema, log)
        if not entry.get("ok"):
            return entry
    spare_dump = ensure_spare_dump(conn, reference_dump, schema, spare, log)
    if spare_dump:
        start_background(conn, reference_dump, spare_dump, spare, log)
    return entry


def wait_all(log) -> None:
    """Fin de l'exécution : restauration de la réserve encore en cours attendue (prête pour la génération suivante)."""
    for thread in [t for t in _threads.values() if t.is_alive()]:
        log("[CONFIG COPIÉE] Attente de la fin de la restauration de la réserve (prête pour la prochaine génération)…")
        thread.join()
