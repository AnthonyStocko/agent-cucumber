"""Défaut du code client prouvé : preuve vérifiée, contournement, désactivation et rapport CORRECTIFS.md."""
from tools import cucumber_a_revoir as ar
from tools import cucumber_correctifs as cc
from tools import cucumber_diagnostic as cd

PROOF = "Exception during <HistorizedFrame>, signal propagated <(-1, eq(null) is not allowed. Use isNull() instead)>"


def _fix(proof=PROOF, nature="defaut_code_prouve"):
    return {"restantes": [{"tag": "@agent_c_1_1", "nature": nature, "cause": "CONSOLIDATE sans zone", "preuve": proof}],
            "constats": [{"tag": "@agent_c_1_1", "type": "defaut_code", "detail": "Consolidation sans zone",
                          "fichier": "studio/palletize/customized.xml", "ligne": "239", "extrait": "<action-ref …>",
                          "effet": "fermeture 500", "preuve": proof, "declencheur": "UP G09 sans palette",
                          "reproduction": "palettiser sans palette une UP G09", "correction": "zone EXP",
                          "certitude": "prouvé"}]}


def test_code_defect_needs_a_proof_found_in_the_run():
    scenarios = {"@agent_c_1_1": {"id": "f::s", "journal": f"... {PROOF} ..."}}
    accepted, refused = cd.defect_findings(_fix(), scenarios)
    assert accepted["@agent_c_1_1"]["statut"] == "defaut_code" and not refused
    assert cd.CODE_DEFECT in accepted["@agent_c_1_1"]["motif"]
    # Extrait absent du journal et des logs serveur : refusé
    accepted, refused = cd.defect_findings(_fix(proof="ligne inventée qui n'est nulle part dans le run"),
                                           {"@agent_c_1_1": {"id": "f::s", "journal": "autre chose"}},
                                           lambda item, proof: False)
    assert not accepted and refused
    # Retrouvé dans les logs serveur
    accepted, _ = cd.defect_findings(_fix(), {"@agent_c_1_1": {"id": "f::s", "journal": ""}}, lambda i, p: True)
    assert "logs serveur" in accepted["@agent_c_1_1"]["motif"]


def test_code_defect_is_a_known_nature_and_not_an_environment_finding():
    remaining = cd.parse_remaining(_fix())
    assert remaining[0]["nature"] == "defaut_code_prouve"
    assert cd.remaining_constats(remaining) == []
    # Rien à appliquer dans le test tant que le contournement n'est pas demandé
    assert cd.pending_corrections({"restantes": [{**_fix()["restantes"][0], "correction_a_faire": "x"}]}) == []


def test_workaround_instruction_names_the_defect_and_the_rule():
    lines = cd.workaround_lines("@agent_c_1_1", {"cause": "CONSOLIDATE sans zone", "preuve": PROOF})
    assert "CONTOURNE CE DÉFAUT" in lines[0] and "CONSOLIDATE sans zone" in lines[0] and "eq(null)" in lines[0]


def test_validated_version_workaround_asks_for_the_data_of_the_last_green_run(monkeypatch):
    """Lot 46 (9-10/12) : « No location found » depuis une réserve ALS, vert avant depuis une réserve FAT."""
    monkeypatch.setenv("CUCUMBER_VERSION_VALIDEE", "1")
    lines = cd.workaround_lines("@a", {"cause": "No location found", "version_validee": True})
    assert "CAUSE HORS TEST" in lines[0] and "dernier run où ce scénario était vert" in lines[1]
    assert "dernier run où ce scénario était vert" in cd.workaround_lines("@a", {"cause": "x"})[-1]
    monkeypatch.setenv("CUCUMBER_VERSION_VALIDEE", "0")
    assert len(cd.workaround_lines("@a", {"cause": "x"})) == 1


def test_non_workable_code_defect_is_disabled_with_its_proof():
    item = {"id": "f::s", "statut": "defaut_code", "preuve_verifiee": True, "motif": "Défaut du code client prouvé"}
    assert ar.cause_of(item) == "defaut_code"
    assert ar.proof_status("defaut_code", item)[0]
    decision = ar.decide({"@a": item, "@b": {"id": "f::t", "statut": "pertinent", "motif": ""},
                          "@c": {"id": "f::u", "statut": "pertinent", "motif": ""}}, {}, max_pct=50)
    assert decision["desactiver"] == {"@a": "defaut_code"}


def test_report_lists_defect_with_proof_fix_and_workaround(tmp_path):
    state = {"lots": [{"numero": 1, "correction": {"constats": [{**_fix()["constats"][0], "scenario": "f::s"}]},
                       "contournements": {"@agent_c_1_1": {
                           "statut": "contourne", "scenario": "f::s",
                           "contournement": {"evite": "chemin sans palette", "donnees": "G09 → G01",
                                             "retour_arriere": "remettre l'UP G09"}}}}]}
    items = cc.defects(state)
    assert len(items) == 1 and items[0]["contournement"]["statut"] == "contourne"
    assert cc.write(str(tmp_path), state, "canson") == "CORRECTIFS.md"
    text = (tmp_path / "CORRECTIFS.md").read_text(encoding="utf-8")
    for expected in ("Consolidation sans zone", "studio/palletize/customized.xml", "ligne 239", "eq(null)",
                     "UP G09 sans palette", "Correctif proposé", "zone EXP", "appliqué, test vert",
                     "remettre l'UP G09"):
        assert expected in text
    # Aucun défaut : aucun fichier
    assert cc.write(str(tmp_path / "vide"), {"lots": [{"numero": 1}]}) == ""


def test_report_keeps_a_proven_defect_without_detailed_finding():
    state = {"lots": [{"numero": 2, "contournements": {"@t": {"statut": "a_faire", "scenario": "f::s",
                                                             "cause": "CONSOLIDATE sans zone", "preuve": PROOF}}}]}
    items = cc.defects(state)
    assert items[0]["detail"] == "CONSOLIDATE sans zone" and items[0]["contournement"]["statut"] == "a_faire"
    assert "prochain lancement" in cc.render(items)
