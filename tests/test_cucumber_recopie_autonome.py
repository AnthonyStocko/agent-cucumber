"""
Recopie autonome de la copie de référence (configuration copiée) : quand la copie n'est plus utilisable (version,
base source changée, données de paramétrage ajoutées), l'agent la refait lui-même depuis la même source avant le run,
sans validation humaine ; CUCUMBER_COPIE_AUTO=0 rétablit la demande à l'étape 3. Client fictif.
"""
import pytest

from tools import cucumber_copied_config as cc, cucumber_profile, cucumber_simple, cucumber_tools
from agent_socle import jenkins_tools

CLIENT = "acme"
SCHEMA = "cucumber_customer_1"
VERSION = {"deduction": {"version_client": "2.0", "standard": {"version": "26.24"}, "kis": {"kis": "4.0"}}}


@pytest.fixture(autouse=True)
def _cache(tmp_path, monkeypatch):
    monkeypatch.setattr(cucumber_tools, "CACHE_ROOT", str(tmp_path / "cache"))
    monkeypatch.setenv("CUCUMBER_DB_SCHEMA", SCHEMA)
    monkeypatch.setenv("CUCUMBER_SOURCE_VERSION_CHECK", "0")
    monkeypatch.setattr(jenkins_tools, "busy_builds", lambda jobs: [])


def profile_with(tmp_path, reference_version="client 1.9 / Standard 26.22 / KIS 4.0", source="u@h/db / src"):
    dump = tmp_path / "reference.pgdump"
    dump.write_text("dump")
    cucumber_tools._write_json(cucumber_profile.profile_path(CLIENT), {
        "saisi": {cc.OPTION: True}, "version_client": VERSION,
        cc.REFERENCE_KEY: {"date": "2026-11-12T10:00:00", "source": source, "schema": SCHEMA,
                           "version": reference_version, "dump": str(dump), "codes": {}}})
    return cucumber_profile.effective_profile(cucumber_profile.load_profile(CLIENT))


def fake_make(tmp_path, calls, ok=True):
    def make(client, source, target, profile, log, busy):
        calls.append((client, source, target, busy()))
        if not ok:
            return {"ok": False, "message": "source injoignable"}
        dump = tmp_path / "nouvelle.pgdump"
        dump.write_text("dump")
        cc.record_reference(client, cc.new_reference_entry(f"u@h/db / {source}", target, cc.app_version(profile),
                                                           str(dump), {}))
        return {"ok": True, "reference": str(dump), "message": "copie faite"}
    return make


def test_recopy_source_is_the_source_of_the_current_reference(tmp_path, monkeypatch):
    profile = profile_with(tmp_path)
    assert cc.recopy_source(profile) == ""                       # désactivée (conftest : CUCUMBER_COPIE_AUTO=0)
    monkeypatch.setenv("CUCUMBER_COPIE_AUTO", "1")
    assert cc.recopy_source(profile) == "src"
    assert cc.recopy_source(profile_with(tmp_path, source="")) == ""    # aucune source connue : étape 3


def test_autonomous_recopy_records_a_valid_reference(tmp_path, monkeypatch):
    monkeypatch.setenv("CUCUMBER_COPIE_AUTO", "1")
    profile = profile_with(tmp_path)
    problem = cc.reference_problem(profile)
    assert "version de l'application changée" in problem
    calls, logs = [], []
    assert cc.autonomous_recopy(CLIENT, profile, problem, logs.append, make=fake_make(tmp_path, calls)) == ""
    assert calls == [(CLIENT, "src", SCHEMA, [])]
    assert any("Recopie autonome" in line and "src → cucumber_customer_1" in line for line in logs)
    assert not any("nouvelle copie à faire" in line for line in logs)
    reloaded = cucumber_profile.effective_profile(cucumber_profile.load_profile(CLIENT))
    assert cc.reference_problem(reloaded) == ""


def test_failed_recopy_returns_why(tmp_path, monkeypatch):
    monkeypatch.setenv("CUCUMBER_COPIE_AUTO", "1")
    profile = profile_with(tmp_path)
    failed = cc.autonomous_recopy(CLIENT, profile, "copie périmée", lambda m: None,
                                  make=fake_make(tmp_path, [], ok=False))
    assert failed.startswith("recopie autonome en échec (source injoignable)") and "copie périmée" in failed


def test_run_guard_recopies_instead_of_refusing_the_run(tmp_path, monkeypatch):
    monkeypatch.setenv("CUCUMBER_COPIE_AUTO", "1")
    calls, restores = [], []
    monkeypatch.setattr(cc, "make_reference", fake_make(tmp_path, calls))
    guard = cc.RunGuard(CLIENT, profile_with(tmp_path), lambda m: None,
                        restore=lambda *a: restores.append(a) or {"ok": True})
    assert guard.prepare() == ""
    assert len(calls) == 1 and restores == []                  # la copie fraîche est la référence : pas de restauration
    assert guard.info["recopie_autonome"] and guard.info["restauration"]
    assert guard.ref["dump"].endswith("nouvelle.pgdump")


def test_run_guard_still_refuses_when_recopy_is_disabled(tmp_path):
    guard = cc.RunGuard(CLIENT, profile_with(tmp_path), lambda m: None, restore=lambda *a: {"ok": True})
    assert "version de l'application changée" in guard.prepare()


def test_step_3_stays_ok_when_the_agent_recopies_itself():
    records = {"depot": {"etat": "ok"}, "analyse": {"etat": "ok"}, "base": {"etat": "ok", "resultat": "copiée"}}
    project = {"etat": "ok", "resultat": "ok"}
    blocked = {s["cle"]: s for s in cucumber_simple.states(project, records, {"actif": True, "probleme": "périmée"})}
    assert blocked["base"]["etat"] == "a_faire"
    auto = {s["cle"]: s for s in cucumber_simple.states(project, records,
                                                        {"actif": True, "probleme": "périmée", "auto": True})}
    assert auto["base"]["etat"] == "ok" and "refait seul" in auto["base"]["resultat"]
    assert auto["init"]["etat"] != "bloquee"


def test_data_tables_counted_in_the_version_signature():
    queries = []

    def query(sql, schema):
        queries.append(sql)
        return [{"code": "12|" if "ref_report_exchange" in sql or "ref_report_doc" in sql else "3|2026-12-01 10:00"}]

    signature = cc.version_signature("s", query)
    assert signature["échanges d'édition"] == "12|"
    assert any("ref_report_exchange" in q and "max(" not in q for q in queries)
    gaps = cc.version_gap({**signature, "échanges d'édition": "11|"}, signature, "2026-12-02T00:00:00")
    assert gaps == ["échanges d'édition : 11 ligne(s) à la copie → 12 ligne(s) dans la source"]
