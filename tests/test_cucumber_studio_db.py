"""Processus Studio : la version déployée dans la base des tests fait foi, pas le customized.xml du dépôt git."""
import os

from tests.conftest import write
from tools import cucumber_tools as ct

GIT_XML = '<process id="p"><step id="a"/></process>'
DB_XML = '<process id="p"><step id="a"/><step id="nouveau"/></process>'
ORIGINAL = '<process id="p"/>'


def _inventory(tmp_path, client="clientx_db"):
    files = []
    for name in ("spec-proc-deploye", "spec-proc-git-seul"):
        local = str(tmp_path / "sources" / "studio" / name / "customized.xml")
        write(local, GIT_XML)
        files.append({"path": f"{name}/customized.xml", "repo": "studio", "kind": "nouveau", "local": local})
    return {"client": client, "depot_client": str(tmp_path / "vide"), "standard": str(tmp_path / "vide"),
            "specifiques": [{"id": "sp-1", "fichiers": files}]}


def test_studio_component_of():
    assert ct.studio_component_of("a/b/spec-proc/customized.xml") == "spec-proc"
    assert ct.studio_component_of("spec-proc/original.xml") == "" and ct.studio_component_of("customized.xml") == ""


def test_deployed_process_replaces_the_git_file(tmp_path, monkeypatch):
    monkeypatch.setattr(ct, "CACHE_ROOT", str(tmp_path / "cache"))
    inventory = _inventory(tmp_path)
    components = [{"nom": "spec-proc-deploye", "version": 5, "statut": "VALID", "xml": DB_XML, "original": ORIGINAL}]
    summary = ct.align_studio_on_database(inventory, components, "schema_test")
    deployed, git_only = inventory["specifiques"][0]["fichiers"]
    assert summary == {"base": 1, "depot_seul": ["spec-proc-git-seul"], "ecarts": ["spec-proc-deploye v5"]}
    with open(deployed["local"], encoding="utf-8") as f:
        assert f.read() == DB_XML
    assert deployed["source_studio"] == "base schema_test v5" and deployed["ecart_git"]
    assert deployed["local_git"].endswith(os.path.join("spec-proc-deploye", "customized.xml"))
    assert "non déployé dans la base schema_test" in git_only["source_studio"]
    assert git_only["local"] == git_only["local_git"]
    # Extrait Studio : comparé à l'original déployé, et marqué comme version qui fait foi
    assert ct.attach_studio_excerpts(inventory, 50) >= 1
    with open(deployed["extrait_studio"], encoding="utf-8") as f:
        excerpt = f.read()
    assert "nouveau" in excerpt and "elle fait foi" in excerpt and "ne t'y fie pas" in excerpt
    # Deuxième passage (inventaire réutilisé) : le fichier git d'origine reste la référence de l'écart
    again = ct.align_studio_on_database(inventory, components, "schema_test")
    assert again["ecarts"] == ["spec-proc-deploye v5"] and deployed["local_git"].startswith(str(tmp_path / "sources"))


def test_unreadable_database_keeps_the_git_files(tmp_path, monkeypatch):
    monkeypatch.setattr(ct, "CACHE_ROOT", str(tmp_path / "cache"))
    inventory = _inventory(tmp_path)
    before = [dict(f) for f in inventory["specifiques"][0]["fichiers"]]
    assert ct.align_studio_on_database(inventory, [], "schema_test") == {"base": 0, "depot_seul": [], "ecarts": []}
    assert inventory["specifiques"][0]["fichiers"] == before
