"""Processus Studio en avance sur l'application testée : mis de côté dans la copie de test."""
import os
import subprocess
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import cucumber_copied_config as cc  # noqa: E402
from tools import cucumber_hors_version as hv  # noqa: E402
from tools import cucumber_tools, db_restore  # noqa: E402


def uid(n):
    return f"00000000-0000-0000-0000-{n:012d}"


def line(name, version, n, current, deps, status="VALID"):
    return f"{name}|{version}|{uid(n)}|{status}|{int(current)}|{deps}"


WAVE = [line("wave", 1, 1, False, "old"), line("wave", 2, 2, False, "old"), line("wave", 3, 3, True, "old,new-action")]


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   check=True, capture_output=True)


@pytest.fixture
def app_repo(tmp_path):
    repo = tmp_path / "clients" / "acme-app"
    bundle = repo / "src" / "main" / "resources" / "bundle.list"
    bundle.parent.mkdir(parents=True)
    git(tmp_path, "init", "-q", str(repo))
    header = "import:std/contrib@26.24-SNAPSHOT\n"
    bundle.write_text(header + "runtime:acme/old@1.9\n", encoding="utf-8")
    git(repo, "add", "."), git(repo, "commit", "-qm", "v1"), git(repo, "tag", "app-1.9.0")
    bundle.write_text(header + "runtime:acme/old@1.10\nruntime:acme/new-action@1.10\n", encoding="utf-8")
    git(repo, "commit", "-qam", "v2"), git(repo, "tag", "app-1.10.0")
    git(repo, "update-ref", "refs/remotes/origin/HEAD", "HEAD")
    return repo


def test_missing_components_only_for_the_older_version(app_repo):
    repos = {"acme-app": str(app_repo)}
    assert hv.missing_components(repos, "app-1.9.0") == {"new-action"}
    assert hv.missing_components(repos, "app-1.10.0") == set()
    assert hv.missing_components(repos, "inconnue") == set()


def test_process_goes_back_to_its_last_usable_version():
    rows = hv.parse_versions("\n".join(WAVE + [line("other", 4, 9, True, "old")]))
    moves, stuck = hv.plan(rows, {"new-action"})
    assert not stuck and [(m["nom"], m["de"], m["vers"], m["retirees"]) for m in moves] == [("wave", 3, 2, [uid(3)])]
    assert hv.plan(rows, set()) == ([], [])


def test_invalid_previous_version_is_skipped():
    rows = hv.parse_versions("\n".join([line("wave", 1, 1, False, ""), line("wave", 2, 2, False, "", "CONFLICT"),
                                        WAVE[2]]))
    assert hv.plan(rows, {"new-action"})[0][0]["vers"] == 1


def test_process_without_previous_version_is_missing_for_its_callers():
    rows = hv.parse_versions("\n".join([line("new-process", 1, 1, True, "new-action"), line("caller", 1, 2, False, ""),
                                        line("caller", 2, 3, True, "new-process")]))
    moves, stuck = hv.plan(rows, {"new-action"})
    assert [s["nom"] for s in stuck] == ["new-process"] and [(m["nom"], m["vers"]) for m in moves] == [("caller", 1)]


def test_invalid_schema_is_refused():
    with pytest.raises(ValueError):
        hv.statements('x"; DROP', [{"id": uid(1), "retirees": [uid(2)]}])


def test_run_guard_sets_aside_after_the_restore(app_repo, tmp_path, monkeypatch):
    sent, logs = [], []

    def psql(conn, sql, log, quiet=True):
        sent.append(sql)
        return types.SimpleNamespace(returncode=0, stdout="\n".join(WAVE), stderr="")
    monkeypatch.setattr(db_restore, "_psql", psql)
    monkeypatch.setattr(db_restore, "target_connection", lambda: {})
    monkeypatch.setattr(cucumber_tools, "load_inventory", lambda client: {"depot_client": str(app_repo.parent)})
    monkeypatch.setattr(cc, "check_source_version", lambda *a, **k: "")
    monkeypatch.setattr(cc, "reference_problem", lambda profile: "")
    profile = {cc.OPTION: True, cc.SCHEMA_FIELD: "tests_1", cc.REFERENCE_KEY: {"dump": "d", "date": "2026-12-16"},
               "version_client": {"deduction": {"ref_client": "app-1.9.0"}}}
    guard = cc.RunGuard("acme", profile, logs.append, restore=lambda *a: {"ok": True, "duree_s": 1})
    assert guard.prepare() == ""
    assert guard.info["hors_version"] == ["wave v3 → v2"] and "wave v3 → v2" in cc.bilan_line(guard.info)
    assert len(sent) == 2 and '"tests_1"' in sent[1] and sent[1].startswith("BEGIN") and uid(2) in sent[1]
    assert any("new-action" in message for message in logs)
    monkeypatch.setenv("CUCUMBER_HORS_VERSION", "0")
    sent.clear()
    assert guard.prepare() == "" and not sent
