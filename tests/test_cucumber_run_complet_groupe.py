"""
Run complet groupé (client fictif) : un lot n'est plus suivi d'un run complet de la suite, sauf code partagé modifié,
seuil de lots ou d'heures atteint ; les données d'une feature lui sont propres (contrôle de lot et liste des codes
déjà utilisés dans le prompt) ; une branche qui ajoute des tests sans nouvel échec est promue à échecs égaux.
"""
import importlib
import io
import os
import sys
from datetime import datetime

import pytest

from tests.conftest import CLIENT, git, write
from tools import cucumber_data_isolation as iso
from tools import cucumber_delivery as cd

ROOT = f"src/test/resources/cucumber/features/{CLIENT}"
INIT = f"{ROOT}/00-Init/init.feature"
A = f"{ROOT}/WMS/a.feature"
B = f"{ROOT}/WMS/b.feature"
STEPS = "src/test/java/steps/StockSteps.java"


def _commit(repo, message="x"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def base(repo):
    write(os.path.join(repo, INIT), "Feature: init\n  Scenario: Init\n    Given le site \"SITE-01\"\n")
    write(os.path.join(repo, A), "@SPEC-100\nFeature: A\n  Scenario: A\n    Given l'OP \"OPA-001\" du site \"SITE-01\"\n")
    write(os.path.join(repo, STEPS), "class StockSteps {\n  void un() {}\n}\n")
    return {"repo": repo, "commit": _commit(repo, "base")}


@pytest.fixture(scope="module")
def main_module():
    saved = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = io.StringIO(), io.StringIO()
    try:
        return importlib.import_module("main")
    finally:
        sys.stdout, sys.stderr = saved


# --- Données uniques par feature ------------------------------------------------------------------------------------

def test_new_feature_reusing_a_code_of_another_feature_is_a_lot_error(base):
    repo = base["repo"]
    write(os.path.join(repo, B), "Feature: B\n  Scenario: B\n    Given l'OP \"OPA-001\" du site \"SITE-01\"\n"
                                 "    And l'OP \"OPB-001\"\n")
    errors = iso.check_lot(repo, base["commit"], [B], [INIT])
    assert len(errors) == 1 and errors[0].startswith(B)
    assert "OPA-001 (aussi dans a.feature)" in errors[0]
    assert "SITE-01" not in errors[0]                 # référence de l'init : partagée
    assert "OPB-001" not in errors[0]                 # code propre à la feature
    assert "SPEC-100" not in errors[0]                # clé de ticket en tag : partagée


def test_maven_copies_under_target_are_not_other_features(base):
    """La copie Maven target/test-classes d'une feature (non ignorée par git) n'en double pas les codes."""
    repo = base["repo"]
    text = "Feature: B\n  Scenario: B\n    Given l'OP \"OPB-001\"\n"
    write(os.path.join(repo, B), text)
    write(os.path.join(repo, "target", "test-classes", "cucumber", "b.feature"), text)
    assert iso.check_lot(repo, base["commit"], [B], [INIT]) == []


def test_code_already_in_the_modified_feature_is_not_reported(base):
    repo = base["repo"]
    write(os.path.join(repo, B), "Feature: B\n  Scenario: B\n    Given l'OP \"OPA-001\"\n")
    commit = _commit(repo)
    # B partageait déjà OPA-001 avant le lot : seul un code INTRODUIT par le lot est contrôlé
    write(os.path.join(repo, B), "Feature: B\n  Scenario: B\n    Given l'OP \"OPA-001\"\n    And l'UM \"UMB-002\"\n")
    assert iso.check_lot(repo, commit, [B], [INIT]) == []


def test_code_shared_by_many_features_is_a_common_reference(base):
    repo = base["repo"]
    for name in ("c", "d", "e"):
        write(os.path.join(repo, f"{ROOT}/WMS/{name}.feature"), "Feature: x\n  Scenario: x\n    Given \"DO-01\"\n")
    write(os.path.join(repo, B), "Feature: B\n  Scenario: B\n    Given \"DO-01\"\n")
    assert iso.check_lot(repo, base["commit"], [B], [INIT]) == []


def test_disabled_check_and_non_feature_files(base, monkeypatch):
    repo = base["repo"]
    write(os.path.join(repo, B), "Feature: B\n  Scenario: B\n    Given l'OP \"OPA-001\"\n")
    assert iso.check_lot(repo, base["commit"], [STEPS], [INIT]) == []
    monkeypatch.setenv("CUCUMBER_DATA_ISOLATION", "0")
    assert iso.check_lot(repo, base["commit"], [B], [INIT]) == []


def test_used_codes_file_and_prompt_block(base, tmp_path):
    path = iso.write_used_codes(str(tmp_path / "cache" / iso.USED_CODES_FILE), base["repo"], [INIT])
    text = open(path, encoding="utf-8").read()
    assert "OPA-001\ta.feature" in text and "SITE-01" not in text and "SPEC-100" not in text
    block = iso.prompt_block(path)
    assert path in block and "DONNÉES UNIQUES PAR FEATURE" in block


# --- Code partagé modifié -------------------------------------------------------------------------------------------

def test_added_or_completed_files_are_not_shared_changes(base):
    repo, start = base["repo"], base["commit"]
    write(os.path.join(repo, B), "Feature: B\n  Scenario: B\n    Given x\n")
    write(os.path.join(repo, STEPS), "class StockSteps {\n  void un() {}\n  void deux() {}\n}\n")
    _commit(repo)
    assert cd.shared_changes(repo, start, [INIT]) == []


def test_removed_lines_deleted_file_and_init_are_shared_changes(base):
    repo, start = base["repo"], base["commit"]
    write(os.path.join(repo, STEPS), "class StockSteps {\n  void un() { throw null; }\n}\n")
    os.remove(os.path.join(repo, A))
    write(os.path.join(repo, INIT), "Feature: init\n  Scenario: Init\n    Given le site \"SITE-01\"\n    And y\n")
    _commit(repo)
    shared = cd.shared_changes(repo, start, [INIT])
    assert any(s.startswith(STEPS) and "retirée" in s for s in shared)
    assert f"{A} (supprimé)" in shared
    assert f"{INIT} (init du client)" in shared


def test_modified_feature_and_agent_reports_are_not_shared_changes(base):
    """
    Feature corrigée (lignes retirées) : ses scénarios sont vérifiés par leur lot, les autres verts du fichier sont
    figés ; rapports de l'agent (A_REVOIR.md) : pas du code. Ni l'un ni l'autre n'impose un run complet immédiat.
    """
    repo, start = base["repo"], base["commit"]
    write(os.path.join(repo, A), "Feature: A\n  Scenario: A corrigé\n    Given autre chose\n")
    write(os.path.join(repo, "A_REVOIR.md"), "# À revoir\n")
    _commit(repo)
    write(os.path.join(repo, "A_REVOIR.md"), "# À revoir (mis à jour)\n")
    _commit(repo)
    assert cd.shared_changes(repo, start, [INIT]) == []
    os.remove(os.path.join(repo, A))                                 # supprimée : toujours partagé
    _commit(repo)
    assert cd.shared_changes(repo, start, [INIT]) == [f"{A} (supprimé)"]


def test_no_full_run_when_no_lot_of_the_execution_succeeded():
    since = "2026-12-11T15:01:53"
    errored = [{"numero": 60, "statut": "termine", "fin": "2026-12-11T12:44:10"},
               {"numero": 61, "statut": "erreur_compilation", "fin": "2026-12-11T15:11:20"}]
    assert cd.unfinished_execution(errored, since) == [61]
    ok = errored + [{"numero": 62, "statut": "termine", "fin": "2026-12-11T15:40:00"}]
    assert cd.unfinished_execution(ok, since) == []
    assert cd.unfinished_execution(errored[:1], since) == []         # livraison seule : aucun lot traité
    assert cd.unfinished_execution(errored, "") == []


# --- Décision du run complet ----------------------------------------------------------------------------------------

def test_full_run_due_rules(monkeypatch):
    monkeypatch.delenv("CUCUMBER_RUN_COMPLET", raising=False)
    assert cd.full_run_due([], 1, 2.0) == (False, cd.full_run_due([], 1, 2.0)[1])
    assert "différé" in cd.full_run_due([], 1, 2.0)[1]
    assert cd.full_run_due(["x.java (1 ligne(s) retirée(s) ou modifiée(s))"], 0, 0.5)[0]
    assert cd.full_run_due([], 0, None) == (True, "aucun run complet de référence")
    assert cd.full_run_due([], cd.FULL_RUN_LOTS, 1.0)[0]
    assert cd.full_run_due([], 1, cd.FULL_RUN_HOURS + 1)[0]
    monkeypatch.setenv("CUCUMBER_RUN_COMPLET_LOTS", "2")
    assert cd.full_run_due([], 2, 1.0)[0]
    monkeypatch.setenv("CUCUMBER_RUN_COMPLET", "lot")
    assert cd.full_run_due([], 0, 0.1)[0]


def test_full_run_decision_from_last_delivery(base, main_module):
    repo = base["repo"]
    profile = {"init_features": [INIT]}
    state = {"base": base["commit"], "livraisons": [
        {"date": "2026-12-08T10:00:00", "commit": base["commit"], "runs": [{"type": "complet", "import": 7}]}],
        "lots": [{"statut": "termine", "fin": "2026-12-08T11:00:00"}, {"statut": "termine", "fin": "2026-12-07T09:00"}]}
    write(os.path.join(repo, B), "Feature: B\n  Scenario: B\n    Given x\n")
    _commit(repo)
    due, reason = main_module.full_run_decision(state, repo, profile, now=datetime(2026, 12, 8, 12, 0))
    assert not due and "1 lot(s)" in reason and "2.0 h" in reason
    write(os.path.join(repo, STEPS), "class StockSteps {\n}\n")
    _commit(repo)
    due, reason = main_module.full_run_decision(state, repo, profile, now=datetime(2026, 12, 8, 12, 0))
    assert due and "code partagé modifié" in reason and STEPS in reason
    # Aucune livraison avec run complet : run complet tout de suite
    assert main_module.full_run_decision({"base": base["commit"]}, repo, profile)[0]


# --- Promotion ------------------------------------------------------------------------------------------------------

def _analysis(numero, ids, failing=()):
    return {"numero": numero, "run_complet": True, "init_en_echec": {},
            "resultats": {i: {"statut": "echec" if i in failing else "passe"} for i in ids}}


def test_promotion_with_equal_failures_when_tests_are_added():
    reference = _analysis(1, ["f::A", "f::B"], ["f::A"])
    added = cd.promotion_verdict(reference, [_analysis(2, ["f::A", "f::B", "g::C"], ["f::A"])])
    assert added["ok"] and "1 test(s) ajouté(s)" in added["motif"]
    same = cd.promotion_verdict(reference, [_analysis(2, ["f::A", "f::B"], ["f::A"])])
    assert not same["ok"] and "aucun test ajouté" in same["motif"]
    # Test ajouté en échec : nouvel échec, refusé
    assert not cd.promotion_verdict(reference, [_analysis(2, ["f::A", "f::B", "g::C"], ["f::A", "g::C"])])["ok"]
