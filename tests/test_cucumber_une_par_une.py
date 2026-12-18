"""« Tester tâche par tâche » (étape 5 simplifiée) : file, garde-fou, série et arrêt. Client fictif."""
import json
import os

from tests.conftest import CLIENT

from tools import cucumber_tools as ct
from tools import cucumber_une_par_une as up


def row(spec_id, etat, risque="moyen", effort=1, **extra):
    return {"id": spec_id, "tache": f"tâche {spec_id}", "titre": f"Titre {spec_id}", "etat": etat, "risque": risque,
            "effort": effort, "cause": extra.pop("cause", ""), "evaluation": extra.pop("evaluation", {}),
            "relance_inutile": extra.pop("relance_inutile", {}), **extra}


ROWS = [row("a", "non_couvert", "moyen", 1), row("b", "non_couvert", "élevé", 5), row("c", "vert"),
        row("d", "non_testable", cause="code absent de la version testée"), row("e", "en_attente", cause="par b"),
        row("f", "a_confirmer", evaluation={"attendues": 1}), row("g", "echec", "élevé", 2),
        row("h", "partiel", "faible"), row("i", "non_couvert", relance_inutile={"lot": 4, "raison": "rien de neuf"}),
        row("j", "sans_objet"), row("k", "a_confirmer", "moyen", 0)]


def test_queue_keeps_tasks_to_test_highest_risk_first():
    plan = up.task_queue(ROWS, list("abcdefghijk") + ["z"])
    assert [t["id"] for t in plan["taches"]] == ["g", "b", "k", "a", "h"]
    reasons = {s["id"]: s["raison"] for s in plan["ecartees"]}
    assert set(reasons) == {"c", "d", "e", "f", "i", "j", "z"}
    assert reasons["c"] == "déjà verte"
    assert reasons["d"].startswith("non testable") and "version testée" in reasons["d"]
    assert reasons["e"].startswith("couverte par une autre")
    assert reasons["f"].startswith("réponse attendue")
    assert reasons["i"] == "relance inutile : rien de neuf"
    assert reasons["z"] == "absente de l'inventaire"


def test_split_ids_flattens_ticket_rows():
    assert up.split_ids(["a,b", "c", "b, d", ""]) == ["a", "b", "c", "d"]


def test_other_pending_lots_blocks_only_foreign_lots():
    state = {"lots": [{"numero": 1, "ids": ["a"], "statut": "a_faire"},
                      {"numero": 2, "ids": ["x"], "statut": "a_faire"},
                      {"numero": 3, "ids": ["y"], "statut": "exclu"},
                      {"numero": 4, "ids": ["z"], "statut": "termine"}]}
    assert up.other_pending_lots(state, ["a", "b"]) == [2]


def test_child_argv_drops_series_options():
    argv = ["--step", "generate-cucumber-client", "--client-name", CLIENT, "--specifics", "a,b", "--une-par-une",
            "--taille-lot=2", "--complete", "--no-init"]
    assert up.child_argv(argv) == ["--step", "generate-cucumber-client", "--client-name", CLIENT, "--no-init"]


def _series_env(tmp_path, monkeypatch, state):
    monkeypatch.setattr(ct, "CACHE_ROOT", str(tmp_path / "cache"))
    ct.save_state(CLIENT, state)
    monkeypatch.setattr(up, "queue_for", lambda client, ids: up.task_queue(ROWS, ids))


def _green_child(calls):
    """Exécution enfant simulée : un lot d'une tâche, couvert et vérifié pertinent."""
    def child(argv):
        calls.append(argv)
        spec_id = argv[argv.index("--specifics") + 1]
        state = ct.load_state(CLIENT)
        state.setdefault("lots", []).append({
            "numero": len(state["lots"]) + 1, "ids": [spec_id], "statut": "termine",
            "resultats": [{"id": spec_id, "statut": "couvert", "fichiers": [f"{spec_id}.feature"]}],
            "execution": {"scenarios": {"s": {"id": f"{spec_id}.feature::s", "statut": "pertinent"}}}})
        ct.save_state(CLIENT, state)
        return 0
    return child


def test_series_runs_one_child_per_task_with_lots_of_one(tmp_path, monkeypatch):
    _series_env(tmp_path, monkeypatch, {"lots": [{"numero": 1, "ids": ["old"], "statut": "termine"}]})
    calls, logs = [], []
    code = up.run_series(CLIENT, ["a", "b", "c"], ["--client-name", CLIENT, "--specifics", "a,b,c", "--une-par-une"],
                         log=logs.append, child=_green_child(calls), lock_free=lambda client: True)
    assert code == 0
    assert [c[c.index("--specifics") + 1] for c in calls] == ["b", "a"]          # élevé d'abord, c déjà verte
    assert all(c[-2:] == ["--taille-lot", "1"] and "--complete" in c and "--une-par-une" not in c for c in calls)
    progress = up.load_progress(CLIENT)
    assert progress["fin"] and [d["id"] for d in progress["faites"]] == ["b", "a"]
    step = ct.load_state(CLIENT)["simple"]["tests"]
    assert step["etat"] == "ok" and step["resultat"].startswith("Tâche par tâche : 2/2")
    assert not up.running(CLIENT)


def test_series_refuses_when_other_lots_are_pending(tmp_path, monkeypatch):
    _series_env(tmp_path, monkeypatch, {"lots": [{"numero": 7, "ids": ["x"], "statut": "a_faire"}]})
    calls, logs = [], []
    assert up.run_series(CLIENT, ["a"], [], log=logs.append, child=_green_child(calls),
                         lock_free=lambda client: True) == 4
    assert calls == [] and "7" in logs[0]


def test_series_stops_after_current_task_on_request(tmp_path, monkeypatch):
    _series_env(tmp_path, monkeypatch, {"lots": [{"numero": 1, "ids": ["old"], "statut": "termine"}]})
    calls = []
    green = _green_child(calls)

    def child(argv):
        up.request_stop(CLIENT)                                                   # bouton cliqué pendant la tâche
        return green(argv)
    code = up.run_series(CLIENT, ["a", "b", "g"], [], log=lambda line: None, child=child, lock_free=lambda c: True)
    assert code == 1 and len(calls) == 1
    progress = up.load_progress(CLIENT)
    assert progress["arret"] == "arrêt demandé" and "2 non lancée(s)" in progress["resume"]
    assert not up.stop_requested(CLIENT)


def test_series_stops_on_environment_failure(tmp_path, monkeypatch):
    _series_env(tmp_path, monkeypatch, {"lots": []})
    calls = []

    def child(argv):
        calls.append(argv)
        return 2
    assert up.run_series(CLIENT, ["a", "b"], [], log=lambda line: None, child=child, lock_free=lambda c: True) == 1
    assert len(calls) == 1
    done = up.load_progress(CLIENT)["faites"]
    assert done[0]["vert"] is False and "environnement" in done[0]["resultat"]


def test_progress_line():
    progress = {"taches": [{"id": "a"}, {"id": "b"}, {"id": "c"}], "faites": [{"vert": True}],
                "en_cours": {"tache": "Contenu, move"}}
    assert up.progress_line(progress) == "2/3 — Contenu, move (1 verte sur 1 terminée)"
