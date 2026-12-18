"""Mode « standard + import » : composants Studio du client et configuration créés par la feature d'init."""
import json
import os
import re

from tests.conftest import git, write
from tools import cucumber_copied_config as cc
from tools import cucumber_init_data as cid
from tools import cucumber_init_studio as cis

OWNER = "clientx"


def process(*refs, natural_ids=(), fields=()) -> str:
    body = "".join(f'  <{kind}-ref key="{key}" id="n{i}"/>\n' for i, (kind, key) in enumerate(refs))
    body += "".join(f'  <variable name="d{i}" init="$RefReportDocs.findByNaturalId(&quot;{code}&quot;)"/>\n'
                    for i, code in enumerate(natural_ids))
    body += "".join(f'  <property value="$ctx.it.{field}"/>\n' for field in fields)
    return f'<?xml version="1.0"?>\n<process-definition>\n{body}</process-definition>\n'


def listener(event: str, process_name: str) -> str:
    return (f'<?xml version="1.0"?>\n<execution-event-listener-definition on-event="{event}" '
            f'execute="{process_name}">\n</execution-event-listener-definition>\n')


def component(name, xml, kind="NEW_COMPONENT", kind_type="process", origin="", original=False):
    return {"nom": name, "type": kind_type, "kind": kind, "origine": origin, "description": "", "commentaire": "",
            "depot": "studio", "ref": "HEAD", "xml": xml, "owner": OWNER,
            "fichiers": ["customized.xml"] + (["original.xml"] if original else [])}


def studio_repo(tmp_path, components: dict, metadata: list) -> str:
    path = str(tmp_path / "studio")
    os.makedirs(path)
    git(path, "init", "-q", "-b", "integration")
    git(path, "config", "user.email", "t@example.com")
    git(path, "config", "user.name", "t")
    write(os.path.join(path, cis.METADATA), json.dumps({"owner": OWNER, "customComponents": metadata}))
    for name, files in components.items():
        for file_name, text in files.items():
            write(os.path.join(path, name, file_name), text)
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "studio")
    return path


# ---------------------------------------------------------------------------
# Découverte
# ---------------------------------------------------------------------------

def test_discovery_reads_manifest_and_folders_without_copy(tmp_path):
    path = studio_repo(tmp_path, {
        "spec-wms-x-process-a": {"customized.xml": process(("action", "a-sis/util-action-noop")),
                                 "customized.json": "{}"},
        "wms-x-process-b": {"customized.xml": process(), "original.xml": process()},
        "wms-x-process-orphan": {"customized.xml": process()},
    }, [{"componentName": "spec-wms-x-process-a", "customKind": "NEW_COMPONENT", "type": "process"},
        {"componentName": "wms-x-process-b", "customKind": "CUSTOMIZED_FROM_STANDARD", "type": "process",
         "originKey": "a-sis/wms-x-process-b@1.0.0", "comment": "SPEC-1 essai"}])
    other = str(tmp_path / "app")
    os.makedirs(other)
    git(other, "init", "-q", "-b", "integration")
    found = cis.studio_repos({"studio": path, "app": other, "clientx-cucumber": path}, lambda _p: "HEAD")
    assert list(found) == ["studio"]
    items = {c["nom"]: c for c in cis.read_studio(path, "HEAD", "studio")}
    assert items["wms-x-process-b"]["origine"] == "a-sis/wms-x-process-b@1.0.0"
    assert items["wms-x-process-b"]["commentaire"] == "SPEC-1 essai"
    assert "original.xml" in items["wms-x-process-b"]["fichiers"]
    assert items["wms-x-process-orphan"]["kind"] == ""          # absent du manifeste : gardé, non importable
    # Lecture git seulement : rien n'est écrit dans le dépôt studio
    assert git(path, "status", "--porcelain") == ""


def test_dependencies_compared_by_name_like_the_engine():
    xml = process(("action", "a-sis/util-action-noop@1.2"), ("process", "clientx/spec-p"),
                  ("execution-event", "util-event-fail"))
    assert cis.dependencies(xml) == {"util-action-noop", "spec-p", "util-event-fail"}
    assert cis.dependencies(listener("spec-event", "clientx/spec-process")) == {"spec-event", "spec-process"}


def test_configuration_required_by_the_xml():
    needs = cis.config_requirements(process(natural_ids=("DOC_A", "DOC_A"), fields=("refProduct.customString6",)))
    assert [(n["categorie"], n["code"], n["entite"]) for n in needs] == [
        ("document d'édition", "DOC_A", "RefReportDocs"), ("champ personnalisé", "customString6", "refProduct")]
    assert needs[0]["ligne"] == 3


# ---------------------------------------------------------------------------
# Ordre et exclusions
# ---------------------------------------------------------------------------

def test_called_processes_first_and_listener_last():
    items = [component("spec-wms-listener-l", listener("spec-wms-event-e", "spec-wms-process-caller"),
                       kind_type="execution-event-listener"),
             component("spec-wms-process-caller", process(("process", "spec-wms-process-callee"))),
             component("spec-wms-process-callee", process(("action", "a-sis/util-action-noop")))]
    result = cis.plan(items)
    assert [c["nom"] for c in result["composants"]] == ["spec-wms-process-callee", "spec-wms-process-caller",
                                                         "spec-wms-listener-l"]
    assert result["exclus"] == []
    assert result["composants"][0]["cle"] == f"{OWNER}/spec-wms-process-callee"


def test_component_absent_from_tested_version_is_excluded_with_its_callers():
    items = [component("spec-wms-process-new", process(("action", "spec-wms-action-later"))),
             component("spec-wms-process-caller", process(("process", "spec-wms-process-new"))),
             component("spec-wms-process-ok", process(("action", "spec-wms-action-here")))]
    result = cis.plan(items, missing={"spec-wms-action-later"})
    assert [c["nom"] for c in result["composants"]] == ["spec-wms-process-ok"]
    reasons = {e["nom"]: e["raison"] for e in result["exclus"]}
    assert "absent de la version testée" in reasons["spec-wms-process-new"]
    assert "non importé" in reasons["spec-wms-process-caller"]


def test_cycle_unknown_kind_and_fork_without_original_are_excluded():
    items = [component("spec-wms-process-a", process(("process", "spec-wms-process-b"))),
             component("spec-wms-process-b", process(("process", "spec-wms-process-a"))),
             component("spec-wms-process-c", process(), kind=""),
             component("wms-x-process-d", process(), kind="CUSTOMIZED_FROM_STANDARD", origin="a-sis/wms-x@1")]
    reasons = {e["nom"]: e["raison"] for e in cis.plan(items)["exclus"]}
    assert "cyclique" in reasons["spec-wms-process-a"] and "cyclique" in reasons["spec-wms-process-b"]
    assert "export.metadata" in reasons["spec-wms-process-c"]
    assert "original.xml" in reasons["wms-x-process-d"]


def test_configuration_only_for_imported_components():
    items = [component("spec-wms-process-a", process(natural_ids=("DOC_A",))),
             component("spec-wms-process-b", process(("action", "gone"), natural_ids=("DOC_B",)))]
    result = cis.plan(items, missing={"gone"})
    assert [c["code"] for c in result["configuration"]] == ["DOC_A"]


# ---------------------------------------------------------------------------
# Lignes de la feature d'init : place, idempotence, TODO
# ---------------------------------------------------------------------------

FEATURE = ("@INIT_CLIENTX_WMS\nFeature: Init\n\n  Scenario: Init\n"
           "    Given INIT- Purge de l'environnement par le clear \"wms/all\"\n"
           "    And INIT- Initialisation globale par fichiers du Standard \"WMS\"\n"
           "    And INIT- Initialisation globale des règles du Standard \"WMS\"\n"
           "    And INIT- Intégration des fichiers via l'écran\n      | fileName |\n      | spec.xlsx |\n")


def sample_plan():
    return cis.plan([component("spec-wms-process-a", process(natural_ids=("DOC_A",))),
                     component("spec-wms-process-b", process(("action", "gone")))], missing={"gone"})


def test_block_placed_after_rules_and_before_specific_files():
    block = cis.feature_lines(sample_plan(), "clientx", "WMS", "    ", "\n")
    text = cis.insert_block(FEATURE, block)
    lines = text.splitlines()
    begin, spec = lines.index("    " + cis.BEGIN), lines.index("    And INIT- Intégration des fichiers via l'écran")
    rules = lines.index("    And INIT- Initialisation globale des règles du Standard \"WMS\"")
    assert rules < begin < spec
    assert '    And INIT- Clientx configuration document d\'édition "DOC_A"' in lines
    assert '    And INIT- Clientx import du composant Studio "spec-wms-process-a"' in lines


def test_lines_are_idempotent_and_never_duplicated():
    block = cis.feature_lines(sample_plan(), "clientx", "WMS", "    ", "\n")
    once = cis.insert_block(FEATURE, block)
    assert cis.insert_block(once, block) == once
    assert once.count(cis.BEGIN) == 1
    # Bloc vide (plus rien à importer) : retiré, la feature revient à l'état d'origine
    assert cis.insert_block(once, []) == FEATURE


def test_non_importable_items_stay_commented_as_todo():
    plan = sample_plan()
    block = "".join(cis.feature_lines(plan, "clientx", "WMS", "    ", "\n", {("document d'édition", "DOC_A"):
                                                                             "modèle d'édition non déductible"},
                                      cis.NO_ENDPOINT))
    assert f"# {cis.TODO_CONFIG} document d'édition DOC_A" in block
    assert f"    # And INIT- Clientx configuration document d'édition \"DOC_A\"" in block
    assert f"# {cis.TODO_STUDIO} process {OWNER}/spec-wms-process-a" in block
    # Exclu (absent de la version testée) : toujours commenté, jamais supprimé
    assert re.search(rf"# {cis.TODO_STUDIO} {OWNER}/spec-wms-process-b — appelle gone", block)
    assert not [line for line in block.splitlines() if line.strip().startswith("And ")]
    assert cis.created_codes(block) == {}
    findings = cis.findings(plan, {("document d'édition", "DOC_A"): "x"}, cis.NO_ENDPOINT)
    assert {f["sujet"] for f in findings} == {f"{OWNER}/spec-wms-process-a", f"{OWNER}/spec-wms-process-b",
                                              "document d'édition DOC_A"}


def test_module_without_anything_gets_no_block():
    assert cis.feature_lines(sample_plan(), "clientx", "TMS", "    ", "\n") == []


def test_created_codes_feed_init_data(tmp_path):
    text = cis.insert_block(FEATURE, cis.feature_lines(sample_plan(), "clientx", "WMS", "    ", "\n"))
    assert cis.created_codes(text) == {"config:document d'édition": ["DOC_A"],
                                       "processus_studio": ["spec-wms-process-a"]}
    assert cid.studio_codes(text)["config:document d'édition"] == ["DOC_A"]
    assert cid.category_label("config:document d'édition") == "document d'édition"


# ---------------------------------------------------------------------------
# Classe écrite par Claude, retour de Claude
# ---------------------------------------------------------------------------

GOOD_JAVA = '''package cucumber.features.clientx;
public class InitClientxStudioSteps {
    @Given("INIT- Clientx configuration document d'édition {string}")
    public void doc(String code) {
        if (findDoc(code) == null) { createDoc(code); }
    }
}
'''


def test_java_checks_definition_and_read_before_create():
    expected = cis.expected_expressions(sample_plan(), "clientx", with_studio=False)
    assert expected == ["INIT- Clientx configuration document d'édition {string}"]
    assert cis.check_java(GOOD_JAVA, expected) == []
    blind = GOOD_JAVA.replace("if (findDoc(code) == null) { createDoc(code); }", "createDoc(code);")
    assert any("idempotent" in e for e in cis.check_java(blind, expected))
    assert any("PendingException" in e for e in cis.check_java(
        GOOD_JAVA.replace("if (findDoc(code) == null) { createDoc(code); }", "throw new PendingException();"),
        expected))
    assert any("Standard" in e for e in cis.check_java(GOOD_JAVA, expected, std_expressions=expected))
    assert cis.check_java("", expected) == ["classe des steps Studio absente"]


def test_studio_step_expected_only_with_endpoint_and_must_call_it():
    expected = cis.expected_expressions(sample_plan(), "clientx", with_studio=True)
    assert cis.studio_expression("clientx") in expected
    java = GOOD_JAVA.replace("}\n}\n", '}\n    @Given("INIT- Clientx import du composant Studio {string}")\n'
                                       '    public void imp(String name) { if (getInstalled(name) == null) { '
                                       'post("/other", name); } }\n}\n')
    assert any("endpoint confirmé" in e for e in cis.check_java(java, expected, endpoint="/studio/import"))
    assert cis.check_java(java.replace("/other", "/studio/import"), expected, endpoint="/studio/import") == []


def test_remaining_items_from_claude_become_config_todo():
    todo = cis.remaining_todo(sample_plan(), ["document d'édition DOC_A : modèle d'édition absent des XML",
                                              "document d'édition DOC_Z : inconnu"])
    assert todo == {("document d'édition", "DOC_A"): "modèle d'édition absent des XML"}


# ---------------------------------------------------------------------------
# Mode et garde-fous
# ---------------------------------------------------------------------------

def test_disable_switch(monkeypatch):
    monkeypatch.setenv("CUCUMBER_INIT_STUDIO", "0")
    assert not cis.enabled()
    monkeypatch.delenv("CUCUMBER_INIT_STUDIO")
    assert cis.enabled()


def test_standard_mode_defaults_never_override_explicit_settings():
    env = {"CUCUMBER_STUDIO_FROM_DB": "1"}
    applied = cc.apply_mode_defaults({cc.OPTION: False}, env)
    assert applied == {"CUCUMBER_VERSION_VALIDEE": "0"}
    assert env == {"CUCUMBER_STUDIO_FROM_DB": "1", "CUCUMBER_VERSION_VALIDEE": "0"}
    # Configuration copiée : aucun changement (pas de régression du mode copie)
    copied = {}
    assert cc.apply_mode_defaults({cc.OPTION: True}, copied) == {} and copied == {}


def test_no_client_value_hard_coded():
    """Dépôt public (CLAUDE.md § 5) : ni clé de composant, ni code de configuration, ni propriétaire en dur."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for rel in ("tools/cucumber_init_studio.py", "prompts/cucumber_init_studio.md"):
        with open(os.path.join(root, rel), encoding="utf-8") as f:
            text = f.read()
        literals = re.findall(r"\"([^\"\n]*)\"|'([^'\n]*)'", text) if rel.endswith(".py") else [(text, "")]
        for literal in ("".join(pair) for pair in literals):
            assert not re.search(r"\b[a-z0-9]+/[a-z0-9]+(-[a-z0-9]+)*-(process|action|event|listener)-", literal), \
                (rel, literal)
            # Noms de réglages de l'agent, valeurs de kind du moteur et champs de f-string : pas des valeurs client
            own = re.sub(r"\{[^{}]*\}|\bCUCUMBER_[A-Z0-9_]+|\bCUSTOMIZED_FROM_STANDARD\b|\bNEW_COMPONENT\b", "",
                         literal)
            assert not re.search(r"\b[A-Z]{2,}_[A-Z0-9_]{2,}\b", own), (rel, literal)
