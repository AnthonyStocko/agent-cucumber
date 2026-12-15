"""Leçons du client, reprise sans régénération, tests verts figés, plafond de coût, branchements externes."""
import json
import os

import pytest

from tests.conftest import CLIENT, git, write
from tools import cucumber_a_revoir as ar
from tools import cucumber_copied_config as cc
from tools import cucumber_cost as cost
from tools import cucumber_lessons as cl
from tools import cucumber_simple as cs
from tools import cucumber_tools as ct

RES = "src/test/resources/cucumber"
REL = f"{RES}/features/{CLIENT}/Stock.feature"
JAVA = "src/test/java/client/StockSteps.java"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(ct, "CACHE_ROOT", str(tmp_path / "cache"))
    return CLIENT


def _fix(rule="code de 18 chiffres préfixé GS1", control=None, error="The handling unit code 0399 is not valid"):
    return {"tag": "@t", "cause": "UM refusée", "correction": "code changé",
            "cause_prouvee": {"erreur": error, "step": "CONTENT- Le stock suivant", "donnee": "code UM",
                              "regle": rule},
            "lecon": {"regle": rule, "controle": control or {}}}


# --- Leçons -----------------------------------------------------------------------------------------------------

def test_lesson_needs_a_proven_cause_and_a_rule(client):
    assert cl.lesson_from_fix({"tag": "@t", "cause": "x", "lecon": {"regle": "r"}}) == {}
    assert cl.lesson_from_fix({**_fix(), "lecon": {"regle": ""}}) == {}
    lesson = cl.lesson_from_fix(_fix(control={"type": "valeur_prefixe", "step": "CONTENT- Le stock suivant",
                                              "colonne": "wmsHandlingUnitCode", "prefixe": "3148950"}))
    assert lesson["regle"] and lesson["controle"]["type"] == "valeur_prefixe" and lesson["erreur_cle"]
    # Contrôle inconnu, incomplet ou motif invalide : leçon gardée dans le prompt seulement
    assert cl.valid_control({"type": "inconnu"}) == {} and cl.valid_control({"type": "colonne_requise"}) == {}
    assert cl.valid_control({"type": "motif_java_interdit", "motif": "("}) == {}


def test_lessons_are_numbered_kept_and_recognised_when_they_come_back(client):
    first = cl.add(client, cl.lesson_from_fix(_fix()), {"lot": 1})
    again = cl.add(client, cl.lesson_from_fix(_fix(rule="autre formulation")), {"lot": 2})
    assert first["numero"] == 1 and again["numero"] == 1 and len(cl.load(client)) == 1
    # Même erreur serveur (valeurs masquées) sur le même step, autre formulation de la règle : récidive
    recurring = _fix(rule="préfixe du site", error="The handling unit code 0511 is not valid")
    assert cl.match(cl.load(client), recurring)["numero"] == 1
    assert cl.match(cl.load(client), _fix(error="Location not found")) == {}
    cl.record_recurrence(client, 1, {"lot": 3})
    assert cl.load(client)[0]["recidives"][0]["lot"] == 3
    block = cl.prompt_block(client)
    assert "LEÇONS DU CLIENT" in block and "Leçon n° 1" in block and "leçon déjà connue" in block
    assert cl.prompt_block("autre_client") == ""


def test_lesson_controls_run_on_the_lot_files(tmp_path):
    feature = ("Feature: F\n  Background:\n    Given CONTENT- Le stock suivant\n"
               "      | wmsHandlingUnitCode | quantity |\n      | 039999021111197001 | 1 |\n"
               "      | $UM.code | 1 |\n"
               "  Scenario: S\n    Then PREP- Contrôle des ordres de préparation\n"
               "      | code | customString1 |\n      | OP-1 | x |\n"
               "    And CARTO- Les implantations suivantes\n      | refProductCode |\n      | P1 |\n")
    write(str(tmp_path / REL), feature)
    write(str(tmp_path / JAVA), "DataTable t = DataTable.create(rows);\n")
    lessons = [
        {"numero": 1, "regle": "préfixe GS1", "controle": {"type": "valeur_prefixe", "step": "CONTENT- Le stock suivant",
                                                          "colonne": "wmsHandlingUnitCode", "prefixe": "3148950"}},
        {"numero": 2, "regle": "step projet", "controle": {"type": "colonne_interdite",
                                                          "step": "PREP- Contrôle des ordres de préparation",
                                                          "colonne": "customString1"}},
        {"numero": 3, "regle": "statut administratif", "controle": {
            "type": "colonne_requise", "step": "CARTO- Les implantations suivantes",
            "colonne": "refAdministrativeStatusCode"}},
        {"numero": 4, "regle": "convertisseur", "controle": {"type": "motif_java_interdit",
                                                            "motif": r"DataTable\.create\(\s*[\w.()]+\s*\)"}},
        {"numero": 5, "regle": "emplacement préparable", "controle": {}}]
    errors = cl.check_files(str(tmp_path), [REL, JAVA], lessons)
    assert [e.split("leçon n° ")[1][0] for e in errors] == ["1", "2", "3", "4"]
    assert "039999021111197001" in errors[0] and "$UM.code" not in errors[0]
    fixed = (feature.replace("039999021111197001", "314895099970010001").replace(" customString1 |", " status |")
             .replace("| refProductCode |\n      | P1 |", "| refProductCode | refAdministrativeStatusCode |\n"
                                                         "      | P1 | N/A |"))
    write(str(tmp_path / REL), fixed)
    write(str(tmp_path / JAVA), "DataTable t = DataTable.create(rows, converter);\n")
    assert cl.check_files(str(tmp_path), [REL, JAVA], lessons) == []


_PLANTS = "CARTO- Les implantations suivantes si absentes"
_LESSONS_38_39 = [
    {"numero": 38, "regle": "DYNAMIC_PICKING 50x65 en FULL_HANDLING_UNIT", "controle": {
        "type": "colonne_requise", "step": _PLANTS, "colonne": "wmsEnumReplenishmentGoal",
        "si": {"wmsEnumPlantMode": "DYNAMIC_PICKING", "wmsSectors": ["{50x65*"]}}},
    {"numero": 39, "regle": "FULL_HANDLING_UNIT sans UL par défaut", "controle": {
        "type": "colonne_interdite", "step": _PLANTS, "colonne": "defaultRefLogisticUnitCode",
        "si": {"wmsEnumReplenishmentGoal": ["FULL_HANDLING_UNIT"]}}}]


def _plants(*rows, header="refProductCode | wmsEnumPlantMode | wmsSectors | wmsEnumReplenishmentGoal | "
                          "defaultRefLogisticUnitCode"):
    return _plants_scenario("S", *rows, header=header, feature=True)


def _plants_scenario(title, *rows, header, feature=False, tag=""):
    table = f"      | {header} |\n" + "".join(f"      | {row} |\n" for row in rows)
    return (("Feature: F\n" if feature else "") + (f"  {tag}\n" if tag else "")
            + f"  Scenario: {title}\n    Given {_PLANTS}\n{table}")


def test_conditional_control_only_targets_the_rows_of_its_rule(tmp_path):
    lessons = _LESSONS_38_39
    assert cl.valid_control(lessons[0]["controle"])["si"] == {"wmsEnumPlantMode": ["DYNAMIC_PICKING"],
                                                              "wmsSectors": ["{50x65*"]}
    assert "si" not in cl.valid_control({**lessons[1]["controle"], "si": {"col": []}})
    # Implantation fixe avec UL par défaut, hors du champ des deux leçons : aucune erreur
    write(str(tmp_path / REL), _plants("P1 | FIXED_PICKING | | | PK3"))
    assert cl.check_files(str(tmp_path), [REL], lessons) == []
    # Même table sans la colonne de l'objectif : la leçon 38 ne vise pas une implantation fixe
    write(str(tmp_path / REL), _plants("P1 | FIXED_PICKING | PK3", header="refProductCode | wmsEnumPlantMode | "
                                                                          "defaultRefLogisticUnitCode"))
    assert cl.check_files(str(tmp_path), [REL], lessons) == []
    # Dynamique 50x65 sans objectif, objectif UM complète avec UL par défaut : une erreur par leçon
    write(str(tmp_path / REL), _plants("P1 | DYNAMIC_PICKING | {50x65 L5 L6} | | ",
                                       "P2 | FIXED_PICKING | | FULL_HANDLING_UNIT | EA"))
    errors = cl.check_files(str(tmp_path), [REL], lessons)
    assert [e.split("leçon n° ")[1][:2] for e in errors] == ["38", "39"]
    assert "lignes où wmsEnumPlantMode = DYNAMIC_PICKING et wmsSectors = {50x65*" in errors[0]
    write(str(tmp_path / REL), _plants("P1 | DYNAMIC_PICKING | {50x65 L5 L6} | FULL_HANDLING_UNIT | ",
                                       "P2 | DYNAMIC_PICKING | {AUTRE} | NEED | EA"))
    assert cl.check_files(str(tmp_path), [REL], lessons) == []


def test_lessons_are_not_checked_in_verified_green_scenarios(repo):
    bad = "P1 | FIXED_PICKING | | FULL_HANDLING_UNIT | EA"
    header = "refProductCode | wmsEnumPlantMode | wmsSectors | wmsEnumReplenishmentGoal | defaultRefLogisticUnitCode"
    feature = (_plants_scenario("Vert", bad, header=header, feature=True, tag="@agent_1")
               + _plants_scenario("Autre", bad, header=header))
    write(os.path.join(repo, REL), feature)
    scenarios = {"@agent_1": {"id": f"{REL}::Vert", "statut": "pertinent", "build": "build 547"}}
    ar.record_green(repo, scenarios)
    state = {"lots": [{"execution": {"scenarios": scenarios}}]}
    ranges = ar.green_ranges(repo, state)
    assert ranges == {REL: [(2, 6)]}
    errors = cl.check_files(repo, [REL], _LESSONS_38_39, ranges)
    assert len(errors) == 1 and "(l. 8, " in errors[0]               # seul le scénario non vérifié est contrôlé
    assert len(cl.check_files(repo, [REL], _LESSONS_38_39)) == 2
    assert ar.check_green(repo, state) == []


# --- Reprise sans régénération, tests verts figés ---------------------------------------------------------------

def _lot(numero, ids, statut="termine", green=False, files=("a.feature",)):
    scenarios = {"@t": {"id": "a.feature::S", "statut": "pertinent" if green else "invalide"}}
    return {"numero": numero, "ids": ids, "statut": statut, "fichiers": list(files), "resultats": [],
            "execution": {"scenarios": scenarios}}


def test_already_generated_specific_is_resumed_never_regenerated():
    state = {"lots": [_lot(1, ["sp-a"]), _lot(2, ["sp-a"]), _lot(3, ["sp-b"], green=True),
                      {"numero": 4, "ids": ["sp-c"], "statut": "erreur", "resultats": None}]}
    marked = ct.mark_reprise(state, ["sp-a", "sp-b", "sp-c"])
    assert marked == {"reprises": [2], "verts": ["sp-b"], "absents": ["sp-c"], "sans_objet": []}
    assert state["lots"][1]["statut"] == ct.REPRISE and state["lots"][0]["statut"] == "termine"
    assert state["lots"][2]["statut"] == "termine"                    # vert : jamais relancé
    # Étape 5 : reprise par défaut, nouvelle génération seulement sur demande confirmée
    assert cs.generation_mode(state, "sp-a") == ["--reprise"]
    assert cs.generation_mode(state, "sp-c") == ["--complete"]
    assert cs.generation_mode(state, "sp-a", renew=True) == [] and cs.generation_mode({}, "sp-a") == []


def test_green_scenario_is_frozen(repo):
    feature = "Feature: F\n  Scenario: S\n    Given A\n    Then B \"1\"\n"
    write(os.path.join(repo, "a.feature"), feature)
    scenarios = {"@t": {"id": "a.feature::S", "statut": "pertinent", "build": "build 401"},
                 "@u": {"id": "a.feature::Absent", "statut": "invalide"}}
    assert ar.record_green(repo, scenarios) == 1 and scenarios["@t"]["empreinte_verte"]
    state = {"lots": [{"execution": {"scenarios": scenarios}}]}
    assert ar.check_green(repo, state) == []
    write(os.path.join(repo, "a.feature"), "@tag\n" + feature + "  # commentaire\n")    # tags, commentaires : permis
    assert ar.check_green(repo, state) == []
    write(os.path.join(repo, "a.feature"), feature.replace('"1"', '"2"'))
    assert "scénario vérifié vert (build 401) modifié" in ar.check_green(repo, state)[0]
    write(os.path.join(repo, "a.feature"), "Feature: F\n")
    assert "retiré" in ar.check_green(repo, state)[0]


def test_green_scenario_failing_at_a_later_full_run_can_be_corrected(repo):
    """Vert à sa vérification (build 623), en échec au run complet 740 : sa correction n'est pas annulée."""
    feature = 'Feature: F\n  Scenario: S\n    Given stock en "FAT.1"\n'
    write(os.path.join(repo, "a.feature"), feature)
    scenarios = {"@t": {"id": "a.feature::S", "statut": "pertinent", "build": "https://j/job/X/623/"}}
    ar.record_green(repo, scenarios)
    state = {"lots": [{"execution": {"scenarios": scenarios}}]}
    write(os.path.join(repo, "a.feature"), feature.replace("FAT.1", "ALS.1"))
    failing = {"build": 740, "resultats": {"a.feature::S": {"statut": "echoue", "message": "manquant"}}}
    assert ar.check_green(repo, state, failing) == []
    assert ar.green_ranges(repo, state, failing) == {}               # les leçons s'y appliquent de nouveau
    # Run complet plus ancien que la vérification, ou scénario vert au run complet : toujours figé
    assert ar.check_green(repo, state, {**failing, "build": 600})
    assert ar.check_green(repo, state, {"build": 740, "resultats": {"a.feature::S": {"statut": "passe"}}})
    assert ar.check_green(repo, state)


def test_green_fingerprint_of_an_older_lot_is_superseded_by_a_later_verified_correction(repo):
    """
    Vert au lot 12 (build 620), réaligné puis revérifié vert par un lot de correction (build 776) : seule l'empreinte
    du build 776 compte. Celle du lot 12 ne bloque plus la correction vérifiée ; la nouvelle reste figée.
    """
    path = os.path.join(repo, "a.feature")
    feature = 'Feature: F\n  Scenario: S\n    Then 2 étiquettes "PTS"\n'
    write(path, feature)
    old = {"@t": {"id": "a.feature::S", "statut": "pertinent", "build": "https://j/job/X/620/"}}
    ar.record_green(repo, old)
    write(path, feature.replace("2 étiquettes", "1 étiquette"))
    new = {"@t": {"id": "a.feature::S", "statut": "pertinent", "build": "https://j/job/X/776/"}}
    ar.record_green(repo, new)
    state = {"lots": [{"execution": {"scenarios": old}}, {"execution": {"scenarios": new}}]}
    assert ar.check_green(repo, state) == []
    assert ar.green_ranges(repo, state) == {"a.feature": [(2, 3)]}
    write(path, feature.replace("2 étiquettes", "3 étiquettes"))
    errors = ar.check_green(repo, state)
    assert len(errors) == 1 and "/776/" in errors[0]
    # Dernière vérification en échec : le scénario n'est plus vert, ni figé ni contrôlé comme tel
    new["@t"]["statut"] = "invalide"
    assert ar.check_green(repo, state) == [] and ar.green_ranges(repo, state) == {}


def test_green_scenario_rewritten_by_a_lot_is_restored_from_git_history(repo):
    """
    Lot 67 Canson : le scénario vert « par UP » réécrit par la correction d'un autre scénario du même fichier est
    rétabli tel qu'il a été vérifié (commit de la vérification), sans toucher à l'autre scénario ni aux fins de ligne.
    """
    path = os.path.join(repo, "a.feature")
    feature = ("Feature: F\r\n  # UP\r\n  Scenario: UP\r\n    When terminal \"ET02\"\r\n    Then ok\r\n"
               "  Scenario: UE\r\n    When terminal \"ET01\"\r\n    Then ko\r\n")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(feature)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "vert")
    green = {"@t": {"id": "a.feature::UP", "statut": "pertinent", "build": "https://j/job/X/838/"}}
    ar.record_green(repo, green)
    state = {"lots": [{"execution": {"scenarios": green}}]}
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(feature.replace('"ET02"', '"ET01"').replace("ko", "ok enfin"))
    git(repo, "commit", "-q", "-am", "lot 67")
    assert ar.check_green(repo, state)
    lines = ar.restore_green(repo, state)
    assert len(lines) == 1 and "/838/" in lines[0] and "rétabli" in lines[0]
    assert ar.check_green(repo, state) == []
    with open(path, "rb") as f:
        restored = f.read().decode("utf-8")
    assert restored == feature.replace("ko", "ok enfin")
    # Déjà identique : rien à faire ; scénario retiré : pas recréé, check_green le signale
    assert ar.restore_green(repo, state) == []
    write(path, "Feature: F\n  Scenario: UE\n    Then ok\n")
    assert ar.restore_green(repo, state) == [] and "retiré" in ar.check_green(repo, state)[0]


def test_version_worktree_is_dropped_before_the_lots(repo, tmp_path, monkeypatch):
    git(repo, "commit", "-q", "--allow-empty", "-m", "init")
    monkeypatch.setattr(ct, "cache_dir", lambda client: str(tmp_path / "cache"))
    path = ct.add_worktree(repo, str(tmp_path / "cache" / ct.VERSION_WORKTREE), "version", "HEAD", reset=True)
    assert os.path.isdir(path)
    assert ct.drop_version_worktree(repo, "clientx") and not os.path.exists(path)
    assert ct.drop_version_worktree(repo, "clientx") is False
    assert str(tmp_path / "cache") not in git(repo, "worktree", "list")


# --- Coût -------------------------------------------------------------------------------------------------------

def test_lot_budget_stops_the_lot_and_cost_is_cumulated_per_specific(client, monkeypatch, capsys):
    monkeypatch.delenv("CUCUMBER_LOT_BUDGET_USD", raising=False)
    monkeypatch.delenv("CUCUMBER_RUN_BUDGET_USD", raising=False)
    monkeypatch.setitem(cost.RUN, "cout", 0.0)
    assert cost.lot_budget() == 15.0
    lot = {"numero": 1, "ids": ["sp-a", "sp-b"], "tokens": {"cout_usd": 20.0}}
    cost.start_lot(lot)                                  # exécution précédente déjà comptée
    lot["tokens"]["cout_usd"] = 30.0
    assert cost.run_cost(lot) == 10.0 and not cost.over_budget(lot, "1/1")
    assert cost.call_budget(lot, "") == "5.00" and cost.call_budget(lot, "2") == "2.00"
    lot["tokens"]["cout_usd"] = 36.0
    assert cost.over_budget(lot, "1/1") and lot["plafond_cout"]["budget"] == 15.0
    assert "Plafond de coût du lot atteint" in capsys.readouterr().out
    data = cost.record_lot_run(client, lot, "g1")
    assert data["sp-a"]["total"] == 8.0 and cost.spec_total(client, "sp-b") == 8.0
    assert data["sp-a"]["executions"][0]["plafond"] is True
    cost.start_lot(lot)
    lot["tokens"]["cout_usd"] = 40.0
    cost.record_lot_run(client, lot, "g2")
    assert cost.spec_total(client, "sp-a") == 10.0 and cs.spec_cost(client, "sp-a,sp-b") == 20.0
    monkeypatch.setenv("CUCUMBER_LOT_BUDGET_USD", "0")
    monkeypatch.setitem(cost.RUN, "cout", 5.0)
    # Sans plafond de lot, l'appel reste borné par ce qui reste du plafond de l'exécution (20 $ par défaut)
    monkeypatch.delenv("CUCUMBER_RUN_BUDGET_USD", raising=False)
    assert not cost.over_budget({"tokens": {"cout_usd": 999}}, "x") and cost.call_budget(lot, "") == "15.00"
    monkeypatch.setenv("CUCUMBER_RUN_BUDGET_USD", "0")
    assert cost.call_budget(lot, "") == ""


# --- Branchements externes de la copie --------------------------------------------------------------------------

def test_external_connections_of_the_copy_are_listed_without_credentials():
    rows = {"wms_preparation_saas_param": ["CUBING@@http://precolisage-client:80/ws"],
            "exc_message_partner": ["LM Connect@@https://partenaire.example/api?token=x", "WCS@@localhost:8080"]}

    def query(sql, schema):
        table = sql.split(" FROM ")[1].split()[0]
        return [{"code": r} for r in rows.get(table, [])]
    found = cc.external_connections("schema_test", query)
    assert [(c["type"], c["code"], c["hote"]) for c in found] == [
        ("précolisage", "CUBING", "precolisage-client"), ("partenaire de messages", "LM Connect", "partenaire.example"),
        ("partenaire de messages", "WCS", "localhost")]
    lines = cc.connections_lines(found)
    assert "INIT- Configuration du colisage" in lines[0] and "token" not in " ".join(lines)
    assert cc.new_reference_entry("s", "t", "v", "d", {}, "", found)["branchements"] == found


def test_forbidden_prefix_control_and_self_contradicting_control(tmp_path):
    feature = ("Feature: F\n  Scenario: S\n    Given CONTENT- Le stock suivant dans une UM nouvelle\n"
               "      | wmsLocationCode | quantity |\n      | FAT.L53.01.13.1 | 1 |\n")
    write(str(tmp_path / REL), feature)
    forbid = {"type": "valeur_prefixe_interdit", "step": "CONTENT- Le stock suivant dans une UM nouvelle",
              "colonne": "wmsLocationCode", "prefixe": "FAT.L53.01.00."}
    lesson = {"numero": 31, "regle": "pas de réserve FAT de niveau .00.", "controle": forbid}
    assert cl.check_files(str(tmp_path), [REL], [lesson]) == []
    write(str(tmp_path / REL), feature.replace("FAT.L53.01.13.1", "FAT.L53.01.00.3"))
    error = cl.check_files(str(tmp_path), [REL], [lesson])[0]
    assert "FAT.L53.01.00.3" in error[:160] and "préfixe interdit" in error
    # Contrôle écrit à l'envers (préfixe imposé) : la correction conforme le contredit, il est détecté
    write(str(tmp_path / REL), feature)
    wrong = {"regle": lesson["regle"], "controle": {**forbid, "type": "valeur_prefixe"}}
    assert cl.contradicted_control(str(tmp_path), [REL], wrong)
    assert cl.contradicted_control(str(tmp_path), [REL], {"regle": "r", "controle": forbid}) == []
    assert cl.contradicted_control(str(tmp_path), [REL], {"regle": "r", "controle": {}}) == []


def test_forbidden_prefix_control_and_self_contradicting_control(tmp_path):
    feature = ("Feature: F\n  Scenario: S\n    Given CONTENT- Le stock suivant dans une UM nouvelle\n"
               "      | wmsLocationCode | quantity |\n      | FAT.L53.01.13.1 | 1 |\n")
    write(str(tmp_path / REL), feature)
    forbid = {"type": "valeur_prefixe_interdit", "step": "CONTENT- Le stock suivant dans une UM nouvelle",
              "colonne": "wmsLocationCode", "prefixe": "FAT.L53.01.00."}
    lesson = {"numero": 31, "regle": "pas de réserve FAT de niveau .00.", "controle": forbid}
    assert cl.check_files(str(tmp_path), [REL], [lesson]) == []
    write(str(tmp_path / REL), feature.replace("FAT.L53.01.13.1", "FAT.L53.01.00.3"))
    error = cl.check_files(str(tmp_path), [REL], [lesson])[0]
    assert "FAT.L53.01.00.3" in error[:160] and "préfixe interdit" in error
    # Contrôle écrit à l'envers (préfixe imposé) : la correction conforme le contredit, il est détecté
    write(str(tmp_path / REL), feature)
    wrong = {"regle": lesson["regle"], "controle": {**forbid, "type": "valeur_prefixe"}}
    assert cl.contradicted_control(str(tmp_path), [REL], wrong)
    assert cl.contradicted_control(str(tmp_path), [REL], {"regle": "r", "controle": forbid}) == []
    assert cl.contradicted_control(str(tmp_path), [REL], {"regle": "r", "controle": {}}) == []


def test_forbidden_prefix_control_and_self_contradicting_control(tmp_path):
    feature = ("Feature: F\n  Scenario: S\n    Given CONTENT- Le stock suivant dans une UM nouvelle\n"
               "      | wmsLocationCode | quantity |\n      | FAT.L53.01.13.1 | 1 |\n")
    write(str(tmp_path / REL), feature)
    forbid = {"type": "valeur_prefixe_interdit", "step": "CONTENT- Le stock suivant dans une UM nouvelle",
              "colonne": "wmsLocationCode", "prefixe": "FAT.L53.01.00."}
    lesson = {"numero": 31, "regle": "pas de réserve FAT de niveau .00.", "controle": forbid}
    assert cl.check_files(str(tmp_path), [REL], [lesson]) == []
    write(str(tmp_path / REL), feature.replace("FAT.L53.01.13.1", "FAT.L53.01.00.3"))
    error = cl.check_files(str(tmp_path), [REL], [lesson])[0]
    assert "FAT.L53.01.00.3" in error[:160] and "préfixe interdit" in error
    # Contrôle écrit à l'envers (préfixe imposé) : la correction conforme le contredit, il est détecté
    write(str(tmp_path / REL), feature)
    wrong = {"regle": lesson["regle"], "controle": {**forbid, "type": "valeur_prefixe"}}
    assert cl.contradicted_control(str(tmp_path), [REL], wrong)
    assert cl.contradicted_control(str(tmp_path), [REL], {"regle": "r", "controle": forbid}) == []
    assert cl.contradicted_control(str(tmp_path), [REL], {"regle": "r", "controle": {}}) == []
