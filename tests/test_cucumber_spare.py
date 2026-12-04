import importlib
import io
import json
import os
import subprocess
import sys

import pytest

from tools import cucumber_delivery, cucumber_spare, db_restore


class FakeDb:
    """Base cible simulée : schémas existants, nombre de tables, commandes SQL passées."""

    def __init__(self):
        self.schemas = {"cucumber_customer_1": 700}
        self.sql = []
        self.restores = []

    def psql(self, conn, sql, log, quiet=True):
        self.sql.append(sql)
        if "RENAME" in sql:
            for part in sql.split(";"):
                if "RENAME TO" in part:
                    old = part.split('"')[1]
                    new = part.split('"')[3]
                    self.schemas[new] = self.schemas.pop(old)
        elif sql.startswith("DROP SCHEMA"):
            self.schemas.pop(sql.split('"')[1], None)
        return subprocess.CompletedProcess([], 0, "", "")

    def restore_dump(self, conn, dump, dump_schema, target, log, exclude=True, **_):
        self.restores.append((os.path.basename(dump), target))
        self.schemas[target] = 700
        return {"duree_s": 1}


@pytest.fixture
def db(monkeypatch, tmp_path):
    fake = FakeDb()
    monkeypatch.setattr(db_restore, "target_connection", lambda: {"host": "h", "port": 1, "name": "db", "user": "u"})
    monkeypatch.setattr(db_restore, "_psql", fake.psql)
    monkeypatch.setattr(db_restore, "restore_dump", fake.restore_dump)
    monkeypatch.setattr(db_restore, "schema_exists", lambda conn, s, log: s in fake.schemas)
    monkeypatch.setattr(db_restore, "count_tables", lambda conn, s, log: fake.schemas.get(s, -1))
    monkeypatch.setattr(db_restore, "_record", lambda client, entry: None)

    def dump_schema(conn, schema, path, log):
        assert schema in fake.schemas
        with open(path, "w") as f:
            f.write(schema)
    monkeypatch.setattr(db_restore, "dump_schema", dump_schema)

    def classic(client, dump, schema, log):
        fake.restores.append(("classique", schema))
        fake.schemas[schema] = 700
        return {"ok": True, "duree_s": 500}
    monkeypatch.setattr(db_restore, "restore_reference", classic)
    ref = tmp_path / "reference-cucumber_customer_1-1.pgdump"
    ref.write_text("ref")
    fake.ref = str(ref)
    return fake


def test_spare_schema_is_optional_and_never_the_test_schema(monkeypatch):
    monkeypatch.setenv("CUCUMBER_SPARE_SCHEMA", "")
    assert cucumber_spare.spare_schema("cucumber_customer_1") == ""
    monkeypatch.setenv("CUCUMBER_SPARE_SCHEMA", "cucumber_customer_1")
    assert cucumber_spare.spare_schema("cucumber_customer_1") == ""
    monkeypatch.setenv("CUCUMBER_SPARE_SCHEMA", "public")
    assert cucumber_spare.spare_schema("cucumber_customer_1") == ""
    monkeypatch.setenv("CUCUMBER_SPARE_SCHEMA", "cucumber_customer_2")
    assert cucumber_spare.spare_schema("cucumber_customer_1") == "cucumber_customer_2"


def test_first_run_restores_then_prepares_the_spare_and_the_next_run_swaps(db):
    logs = []
    entry = cucumber_spare.prepared_restore("c", db.ref, "cucumber_customer_1", "cucumber_customer_2", logs.append)
    cucumber_spare.wait_all(logs.append)
    # 1er run : restauration classique, référence de la réserve (renommage, pg_dump, nom rétabli), réserve lancée
    assert entry["ok"] and not entry.get("permutation")
    assert db.restores[0] == ("classique", "cucumber_customer_1")
    spare_dump = cucumber_spare.spare_dump_path(db.ref, "cucumber_customer_2")
    assert open(spare_dump).read() == "cucumber_customer_2"
    assert "cucumber_customer_1" in db.schemas and "cucumber_customer_2" in db.schemas
    assert db.restores[1] == (os.path.basename(spare_dump), "cucumber_customer_2")
    assert cucumber_spare.load_state(db.ref)["statut"] == "prete"

    # 2e run : échange des noms, aucune restauration attendue, réserve relancée
    db.sql.clear()
    entry = cucumber_spare.prepared_restore("c", db.ref, "cucumber_customer_1", "cucumber_customer_2", logs.append)
    cucumber_spare.wait_all(logs.append)
    assert entry["permutation"] == "cucumber_customer_2"
    swap = [s for s in db.sql if s.startswith("BEGIN")]
    assert len(swap) == 1 and swap[0].count("RENAME TO") == 3
    assert [r for r in db.restores if r[0] == "classique"] == [("classique", "cucumber_customer_1")]
    assert db.restores[-1][1] == "cucumber_customer_2"
    assert cucumber_spare.load_state(db.ref)["statut"] == "prete"


def test_a_spare_of_another_reference_or_left_by_a_dead_process_is_not_used(db):
    state_path = os.path.join(os.path.dirname(db.ref), cucumber_spare.STATE_FILE)
    db.schemas["cucumber_customer_2"] = 700
    with open(state_path, "w") as f:
        json.dump({"schema": "cucumber_customer_2", "reference": "autre.pgdump", "statut": "prete"}, f)
    assert not cucumber_spare.take({}, db.ref, "cucumber_customer_1", "cucumber_customer_2", print)
    with open(state_path, "w") as f:
        json.dump({"schema": "cucumber_customer_2", "reference": db.ref, "statut": "en_cours", "pid": 999999}, f)
    assert not cucumber_spare.take({}, db.ref, "cucumber_customer_1", "cucumber_customer_2", print, timeout_s=1)
    assert not [s for s in db.sql if s.startswith("BEGIN")]


def test_an_incomplete_spare_is_not_swapped(db):
    state_path = os.path.join(os.path.dirname(db.ref), cucumber_spare.STATE_FILE)
    db.schemas["cucumber_customer_2"] = 300
    with open(state_path, "w") as f:
        json.dump({"schema": "cucumber_customer_2", "reference": db.ref, "statut": "prete"}, f)
    assert not cucumber_spare.take({}, db.ref, "cucumber_customer_1", "cucumber_customer_2", print)


def _analysis(*failing):
    return {"resultats": {i: {"statut": "echoue" if i in failing else "passe"} for i in ("a", "b", "c")}}


def test_a_run_with_a_new_failure_makes_the_second_run_useless():
    reference = _analysis("a")
    assert cucumber_delivery.refused_by_run(reference, _analysis("a", "b")) == "1 nouvel(s) échec(s)"
    assert cucumber_delivery.refused_by_run(reference, _analysis()) == ""
    assert cucumber_delivery.refused_by_run(reference, {**_analysis(), "init_en_echec": {"id": "init"}})
    # Suite de référence verte : un run en échec rend impossibles les deux runs verts consécutifs
    assert cucumber_delivery.refused_by_run(_analysis(), _analysis("a"))
    assert cucumber_delivery.refused_by_run(_analysis(), _analysis("a"), allow_equal=True) == "1 nouvel(s) échec(s)"


@pytest.fixture(scope="module")
def main_module():
    """main.py, importé sans qu'il remplace sys.stdout (ce qui fermerait la capture de pytest)."""
    saved = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = io.StringIO(), io.StringIO()
    try:
        return importlib.import_module("main")
    finally:
        sys.stdout, sys.stderr = saved


def test_quota_reached_by_any_claude_call_is_remembered(monkeypatch, main_module):
    from agent_socle import cli
    monkeypatch.setitem(main_module.QUOTA, "atteint", False)
    monkeypatch.setattr(cli, "run_claude", lambda *a, **k: (0, "ok", {}, False))
    main_module.run_claude("p", "sonnet", [], [])
    assert not main_module.QUOTA["atteint"]
    monkeypatch.setattr(cli, "run_claude", lambda *a, **k: (1, "limit", {}, True))
    main_module.run_claude("p", "sonnet", [], [])
    assert main_module.QUOTA["atteint"]
