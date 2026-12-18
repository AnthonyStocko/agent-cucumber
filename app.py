import difflib
import glob
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta
import streamlit as st
import logging

from dotenv import dotenv_values, load_dotenv

from agent_socle import ihm
from agent_socle import config_commune
from agent_socle import auth_tools, env_tools, ihm_groundcover, lien_manager
from tools import client_version, cucumber_delivery, cucumber_incidents, cucumber_init_fix, cucumber_library_upgrade, cucumber_lock, cucumber_modules, cucumber_test_data, standard_version, standard_version_task
from tools import (cucumber_a_revoir,
    cucumber_java21,
    cucumber_simple,
    cucumber_audit,
    cucumber_bilan,
    cucumber_checks,
    cucumber_coverage,
    cucumber_job,
    cucumber_decisions,
    cucumber_detection,
    cucumber_environment,
    cucumber_failures,
    cucumber_import,
    cucumber_preflight,
    cucumber_init_data,
    cucumber_initializers,
    cucumber_journey,
    cucumber_profile,
    cucumber_run,
    cucumber_links,
    cucumber_results,
    cucumber_studio,
    cucumber_testability,
    cucumber_tools,
    cucumber_verify)
from agent_socle import jenkins_tools, knowledge_tools, taches
from agent_socle.jira_tools import get_jira_issue_summary
from tools import cucumber_overview, cucumber_set_aside, cucumber_une_par_une, db_restore
# Lancement de main.py et journal : socle (commun aux IHM des agents)
from agent_socle.ihm import interruption_cause, journal_phrases, render_technical_journal, run_main_step
from tools import cucumber_env_diagnosis, cucumber_copied_config, cucumber_configuration
from agent_socle import ui_timer
from agent_socle import jenkins_tools
from agent_socle.chemins import DATA_DIR

# Lancée depuis son dépôt, l'IHM travaille dans AGENT_DATA_DIR (.env, .tmp, fichiers produits au même endroit
# qu'avant) ; ses commandes visent le main.py de ce dépôt par chemin absolu
AGENT_DIR = os.path.dirname(os.path.abspath(__file__))
MAIN_PY = os.path.join(AGENT_DIR, "main.py")
if os.path.abspath(os.getcwd()) == AGENT_DIR:
    os.chdir(DATA_DIR)

# Pleine largeur par défaut (tableaux, revues de PR, état des tests) ; APP_LAYOUT=centered pour une colonne centrale
st.set_page_config(page_title="Tests Cucumber",
                   layout="centered" if (os.getenv("APP_LAYOUT") or dotenv_values(os.path.join(
                       os.path.dirname(os.path.abspath(__file__)), ".env")).get("APP_LAYOUT") or "").strip().lower()
                   == "centered" else "wide")


def env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "").strip() or default)
    except ValueError:
        return default


# Préfixe des problèmes d'environnement rédigés par main.py (contrôle avant tout lot)
CUCUMBER_ENV_PREFIX = "[CUCUMBER ENVIRONNEMENT] ❌"


ENV_PATH = ".env"
if not os.path.exists(ENV_PATH):
    open(ENV_PATH, "w", encoding="utf-8").close()

# override=True : Streamlit ré-exécute ce script à chaque interaction ; on recharge donc la
# configuration enregistrée (onglet ⚙️) au lieu de garder les valeurs du démarrage.
# CLAUDE_CONFIG_DIR vide dans le .env : on garde celui du shell de lancement (mémorisé au premier passage).
os.environ.setdefault("AGENT_SHELL_CLAUDE_CONFIG_DIR", os.environ.get("CLAUDE_CONFIG_DIR", ""))
# Lignes du .env en défaut : un message clair au démarrage (numéros de ligne) au lieu des avertissements bruts
logging.getLogger("dotenv.main").setLevel(logging.ERROR)
load_dotenv(ENV_PATH, override=True)
# Lancé par agent-manager-savoye : ses accès et secrets l'emportent sur le .env (tools/config_commune.py)
config_commune.reappliquer()
if not os.getenv("CLAUDE_CONFIG_DIR", "").strip():
    os.environ["CLAUDE_CONFIG_DIR"] = os.environ["AGENT_SHELL_CLAUDE_CONFIG_DIR"]
# Messages Groundcover du socle : page Configuration de cet agent (transmis à main.py par l'environnement)
cucumber_configuration.designer_page()

# Connexion OIDC (AGENT_AUTH) : rien n'est affiché ni exécuté avant elle
CONNECTED = auth_tools.require_login(st)

st.title("🥒 Tests Cucumber")


# Navigation : seule la page choisie est exécutée (st.tabs exécutait toutes les pages à chaque interaction, avec
# leurs appels réseau et les fragments à rafraîchissement automatique de l'onglet Cucumber)
PAGES = {"cucumber": "🥒 Cucumber", "cucumber-avance": "🥒 Cucumber (avancé)", "configuration": "⚙️ Configuration"}
NAV_KEY = "nav_page"
# Réglages saisis sur une page et gardés quand on en change (Streamlit efface l'état d'un widget non affiché) :
# seulement des widgets sans valeur par défaut passée en paramètre (sinon avertissement de Streamlit)
PERSISTENT_KEYS = ("cucumber_project", "cucumber_repo", "cucumber_client_name", "cucumber_db_schema",
                   "cucumber_application", "cucumber_std_repo", "cucumber_source_schema",
                   "cs_project", "cs_repo", "cs_client", "cs_application", "cs_source_schema", "cs_std_repo",
                   "integ_selected") + tuple(f"{prefix}{name}" for prefix in ("", "integ_") for name in (
                       "open_epics_only", "search_links", "search_project", "search_team", "search_statuses", "search_labels"))

# Travaux en cours (agent_socle.ihm) : tâches de l'agent lancées hors de la session, contexte de page de l'auteur
ihm.AGENT, ihm.CONTEXTE = "cucumber", ("cs_project", "cucumber_project")
ihm.restaurer_contexte()
ihm.travaux_en_cours()


def keep_page_state() -> None:
    """Valeurs des réglages des autres pages conservées (réaffectées avant tout widget, comme le préconise Streamlit)."""
    for key in PERSISTENT_KEYS:
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]


def page_changed() -> None:
    """Page désélectionnée (clic sur la page active) : la page précédente reste ; l'adresse garde la page choisie."""
    page = st.session_state.get(NAV_KEY)
    if page not in PAGES:
        page = st.session_state.get("nav_last") or next(iter(PAGES))
        st.session_state[NAV_KEY] = page
    st.session_state["nav_last"] = page
    st.query_params["page"] = page


def render_navigation() -> str:
    """Choix de la page (adresse ?page=… reprise au rechargement du navigateur). Renvoie la page à exécuter."""
    keep_page_state()
    if st.session_state.get(NAV_KEY) not in PAGES:
        wanted = st.query_params.get("page", "")
        st.session_state[NAV_KEY] = wanted if wanted in PAGES else next(iter(PAGES))
    st.session_state["nav_last"] = st.session_state[NAV_KEY]
    st.segmented_control("Page", list(PAGES), key=NAV_KEY, format_func=PAGES.get, on_change=page_changed,
                         label_visibility="collapsed", width="stretch")
    return st.session_state.get(NAV_KEY) or st.session_state["nav_last"]


@st.cache_data(ttl=60, show_spinner=False)
def agent_version() -> str:
    """Version de l'agent : branche et commit du dépôt (« modifié » si des fichiers suivis ne sont pas commités)."""
    root = os.path.dirname(os.path.abspath(__file__))
    git = lambda *args: subprocess.run(["git", "-C", root, *args], capture_output=True, text=True,  # noqa: E731
                                       encoding="utf-8", errors="replace").stdout.strip()
    try:
        commit = git("log", "-1", "--format=%h du %cd", "--date=format:%d/%m/%Y %H:%M")
        branch = git("rev-parse", "--abbrev-ref", "HEAD")
        dirty = bool(git("status", "--porcelain", "--untracked-files=no"))
    except OSError:
        return ""
    return f"Version de l'agent : {commit or 'inconnue'}" + (f" ({branch})" if branch else "") +         (" — modifications locales non commitées" if dirty else "")


if CONNECTED:
    with st.container(horizontal=True, vertical_alignment="center"):
        st.caption(f"{agent_version()} — connecté : {auth_tools.label(CONNECTED)}")
        st.button("Se déconnecter", on_click=st.logout, icon=":material/logout:", key="auth_logout")
else:
    st.caption(agent_version())

env_problems = env_tools.check_env(ENV_PATH)
if env_problems:
    with st.container(border=True):
        st.warning(env_tools.check_line(env_problems), icon=":material/warning:")
        if st.button("Neutraliser les lignes invalides", icon=":material/comment:", key="env_neutralize",
                     help="Met ces lignes en commentaire (rien n'est supprimé) ; copie de l'ancien fichier : .env.bak"):
            st.success(f"{env_tools.neutralize_invalid_lines(ENV_PATH)} ligne(s) mise(s) en commentaire ; copie : "
                       f".env.bak.")
            st.rerun()

def apply_manager_link() -> None:
    """
    Lien prérempli d'agent-manager-savoye (tools/lien_manager.py), appliqué une fois par session : page, ticket posé
    dans « Lancement », client de l'onglet « Cucumber », question préremplie de l'« Assistant », résumé affiché.
    Rien n'est lancé.
    """
    link = lien_manager.lire(st.query_params.to_dict(), PAGES)
    if not link or st.session_state.get("manager_link_signature") == lien_manager.signature(link):
        return
    st.session_state["manager_link_signature"] = lien_manager.signature(link)
    st.session_state["manager_link"] = link
    # Page demandée ; à défaut, celle de ce qui est transmis (question → Assistant, ticket → Lancement)
    page = link.get("page") or ("assistant" if link.get("question") else "lancement" if link.get("ticket") else "")
    if page:
        st.session_state[NAV_KEY] = page
    ticket = link.get("ticket")
    if ticket:
        title = get_jira_issue_summary(ticket)
        project = lien_manager.projet_jira(ticket)
        st.session_state.update(jira_tickets=[ticket], jira_titles={ticket: title} if title else {},
                                jira_context={}, selected_index=0, selected_jira_project=project,
                                workflow_step="INIT", search_project=project)
        st.session_state.pop("ticket_selectbox", None)
    client = lien_manager.projet_connu(link.get("projet", ""),
                                       cucumber_detection.known_projects(cucumber_tools.CACHE_ROOT))
    if client:
        st.session_state["cs_project"] = client
        st.session_state.pop("cs_repo", None)        # réglages du client rechargés (load_simple_project)
    if link.get("question"):
        st.session_state["manager_question"] = link["question"]


def render_manager_link() -> None:
    """Bandeau du lien du manager : ce qui a été transmis, masquable."""
    link = st.session_state.get("manager_link")
    if not link:
        return
    with st.container(border=True):
        details = " · ".join(x for x in (link.get("ticket"), link.get("projet")) if x)
        st.markdown("**Ouvert depuis le manager**" + (f" — {details}" if details else ""))
        if link.get("contexte"):
            st.caption(link["contexte"])
        if link.get("ticket") and st.session_state.get(NAV_KEY) == "lancement":
            st.caption(f"Ticket {link['ticket']} posé dans « Lancement » : rien n'est lancé sans toi.")
        if st.button("Masquer", key="manager_link_hide", type="tertiary"):
            st.session_state.pop("manager_link", None)
            st.rerun()


apply_manager_link()
PAGE = render_navigation()
render_manager_link()

# Initialisation de l'état
if "workflow_step" not in st.session_state:
    st.session_state["workflow_step"] = "INIT"

# ---------------------------------------------------------
# ONGLET 1 : LANCEMENT & RECHERCHE PARAMÉTRABLE
# ---------------------------------------------------------


# ---------------------------------------------------------
# ONGLET 2 : INTÉGRATION — BESOIN REFORMULÉ ET QUESTIONS OUVERTES
# ---------------------------------------------------------


def render_cucumber_run(ctx: dict, state: dict) -> None:
    """
    Étape 5, run Jenkins automatique (cucumber_run) : push du worktree sur la branche lue par le job, contrôle du
    commit, lancement avec la branche et les tags, suivi, puis import de la console et des rapports (bilan).
    """
    client = ctx["client"]
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    job, branch = cucumber_run.run_job(profile), profile["verify_branch"]
    with st.container(border=True):
        st.markdown("##### :material/rocket_launch: Lancer un run Jenkins")
        missing = [label for label, ok in (("JENKINS_URL (onglet Configuration)", jenkins_tools.jenkins_configured()),
                                           ("job Jenkins du client (profil)", job),
                                           ("branche lue par le job (profil)", branch)) if not ok]
        if missing:
            st.caption("Lancement automatique indisponible, à renseigner : " + ", ".join(missing) + ". Sinon, "
                       "importez la console et le rapport ci-dessous.")
            return
        st.caption(f"Job **{job}** sur la branche de travail **{branch}** : le worktree y est commité et poussé "
                   f"(jamais de push forcé), le commit est contrôlé en tête de la branche distante avant le lancement "
                   f"(configuration actuelle du job, attente décochée, filtre de tags dans ses arguments), puis le "
                   f"build est suivi et sa console et ses rapports Cucumber JSON sont importés.")
        tested = cucumber_job.deployment_line(cucumber_job.load_deployment(client))
        if tested:
            st.caption(f":material/inventory_2: {tested}")
        with st.container(horizontal=True, vertical_alignment="bottom"):
            tags = st.text_input("Tags (filtre -Dcucumber.filter.tags ajouté aux arguments du job, vide : tous "
                                 "les scénarios actifs)",
                                 key=f"cucumber_run_tags_{client}", placeholder="Ex. @agent_<client>_3")
            launch = st.button("Pousser et lancer le run", icon=":material/play_arrow:", type="primary",
                               disabled=not ctx["ready"])
        if launch:
            st.info("Run Jenkins en cours : push, lancement, suivi du build puis import…")
            code = run_main_step(ctx["cmd"] + ["--run-jenkins", "--run-tags", tags.strip()])
            (st.success if code in (0, 1) else st.error)(
                "Run importé : voir le résultat ci-dessous et le bilan." if code in (0, 1) else
                "Run non lancé ou non abouti : voir le journal technique (en haut de l'onglet).")
            state.update(cucumber_tools.load_state(client))
        last = cucumber_run.last_run(state)
        if last:
            st.caption(f"Dernier lancement : {last['date'].replace('T', ' ')[:16]} · commit {last['commit'][:10]} · "
                       f"{last['message']}" + (f" · [build]({last['build']})" if last.get("build") else ""))
            if last.get("selection"):
                st.warning(f"Filtre de tags : {last['selection']}", icon=":material/filter_alt:")
            elif last.get("ok") and last.get("tags"):
                st.caption(f":material/check: Filtre « {last['tags']} » vérifié : le nombre de tests exécutés est "
                           f"celui attendu.")


def render_cucumber_import(client: str, state: dict, cmd: list = None) -> None:
    """
    Étape 5, import d'un rapport d'exécution (0 token) : fichiers déposés ou build Jenkins, secrets masqués en
    mémoire, analyse puis bilan (A_REVOIR.md, répertoire partagé) ; résultat du dernier import (tests, échecs,
    comparaison, initialisation en échec, scénarios anormalement longs) et logs serveur à exporter.
    """
    st.markdown("#### :material/upload_file: Import d'un rapport d'exécution")
    with st.form(f"cucumber_import_{client}", border=True):
        uploaded = st.file_uploader(
            "Console Jenkins, rapport Cucumber JSON, exports de logs serveur (CSV)", accept_multiple_files=True,
            type=["txt", "log", "json", "csv"],
            help="Les secrets (-Dpassword, -DuserName, jetons, valeurs base64) sont masqués avant tout stockage ; "
                 "seule l'empreinte du fichier brut est gardée.")
        build_url = st.text_input("Ou URL d'un build Jenkins", placeholder="https://jenkins/job/…/123/",
                                  help="Console et rapports Cucumber JSON du build, lus en mémoire.")
        submitted = st.form_submit_button("Importer et analyser", icon=":material/analytics:")
    if submitted:
        files = {f.name: f.getvalue() for f in uploaded or []}
        if build_url.strip():
            files.update(cucumber_import.build_files(build_url.strip()))
        imported = cucumber_import.import_files(client, files, build_url.strip())
        for message in imported["messages"]:
            st.info(message, icon=":material/info:")
        if imported["numero"]:
            refresh_bilan(client, cucumber_import.analyse(client, imported["numero"], state,
                                                          cucumber_tools.worktree_dir(client)), state)
        elif not imported["messages"]:
            st.warning("Aucun fichier à importer.")
    numero, analysis = latest_import_analysis(client)
    if not analysis:
        st.caption("Aucun import pour ce client.")
        return
    st.caption(f"Import n° {numero} — run {analysis.get('run') or '?'}"
               + (f", build #{analysis['build']}" if analysis.get("build") else "")
               + " · " + ", ".join(f"{f['nom']} ({f['type']})" for f in analysis["fichiers"]))
    if analysis["non_analyse"]:
        st.error(f"Non analysé : {analysis['non_analyse']}", icon=":material/block:")
        return
    init = analysis.get("init_en_echec") or {}
    if init:
        st.error(f"**Initialisation en échec : aucun scénario n'est jugé.** {init['id']} — premier step en échec : "
                 f"`{init['step'] or '—'}` — cause : {init['message']}", icon=":material/block:")
        # Échec dans les compléments d'init écrits par l'agent : il peut les corriger lui-même (ces fichiers seuls)
        if cmd and cucumber_init_fix.enabled() and cucumber_init_fix.is_complements(init["id"].split("::", 1)[0]):
            st.caption("Cet échec est dans les compléments d'initialisation écrits par l'agent : il peut les corriger "
                       "lui-même (ces fichiers seuls, contrôlés), puis rejouer l'init si CUCUMBER_AGENT_JENKINS est "
                       "coché, sinon livrer un patch de correction à appliquer.")
            if st.button("Corriger les compléments d'init", icon=":material/build:", type="primary",
                         key=f"cucumber_fix_init_{client}_{numero}"):
                code = run_main_step(cmd + ["--fix-init-from-import", str(numero)])
                patch = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     f"{client}-cucumber-init-correction.patch")
                if code == 0 and os.path.exists(patch):
                    st.success("Compléments d'init corrigés : patch à relire, appliquer et pousser.")
                    with open(patch, "rb") as f:
                        st.download_button("Télécharger le patch de correction de l'init", f.read(),
                                           file_name=os.path.basename(patch), icon=":material/download:",
                                           key=f"cucumber_fix_init_patch_{client}_{numero}")
                elif code == 0:
                    st.success("Init corrigée et vérifiée sur Jenkins.")
                else:
                    st.error("Correction impossible ou init toujours en échec : voir le journal technique.")
    for warning in analysis.get("avertissements") or []:
        st.warning(warning, icon=":material/schedule:")
    failures = sum(len(g["scenarios"]) for g in analysis["groupes"])
    comparison = analysis.get("comparaison") or {}
    with st.container(horizontal=True):
        st.metric("Tests", analysis["tests"], border=True)
        st.metric("Échecs", failures, border=True)
        st.metric("Causes racine", len(analysis["groupes"]), border=True)
        if comparison:
            st.metric(f"Corrigés depuis l'import n° {comparison['import']}", len(comparison["corriges"]), border=True)
            st.metric("Nouveaux", len(comparison["nouveaux"]), border=True)
            st.metric("Régressions", len(comparison.get("regressions", [])), border=True,
                      help="Scénarios verts au run précédent, en échec dans celui-ci")
            st.metric("Inchangés", len(comparison["inchanges"]), border=True)
    durations = analysis.get("durees") or {}
    if durations.get("lents"):
        with st.expander(f"Scénarios anormalement longs : {len(durations['lents'])} (médiane "
                         f"{durations['mediane']} s, run de {durations['total']} s)", icon=":material/timer:"):
            st.dataframe([{"Scénario": e["id"].split("::", 1)[-1], "Feature": e["id"].split("::", 1)[0],
                           "Durée (s)": e["secondes"], "Motif": e["motif"]} for e in durations["lents"]],
                         hide_index=True, width="stretch")
    uncovered = [e for e in analysis["logs"] if e["a_exporter"]]
    if uncovered:
        with st.expander(f"Logs serveur à exporter ({len(uncovered)})", icon=":material/schedule:"):
            for entry in uncovered:
                st.markdown(f"- `{entry['id']}` : {entry['a_exporter']}")


def refresh_bilan(client: str, analysis: dict, state: dict) -> None:
    """Bilan d'un import (A_REVOIR.md commité, bilan.md), déposé dans le répertoire partagé ; résultat affiché."""
    bilan = cucumber_bilan.after_import(client, analysis, state, cucumber_tools.worktree_dir(client))
    shared = cucumber_bilan.share_bilan(client, bilan)
    st.success(f"Bilan du run n° {bilan['import']} écrit" + (" et ajouté à A_REVOIR.md (commité)" if bilan["a_revoir"]
                                                              else "") + f". Prochaine action : "
               f"{bilan['prochaine_action']}", icon=":material/summarize:")
    if shared:
        st.caption(knowledge_tools.publish_line(shared))


def latest_import_analysis(client: str) -> tuple:
    """(numéro, analyse) du dernier import ; (0, {}) sans import."""
    index = cucumber_import.load_index(client)
    if not index["imports"]:
        return 0, {}
    numero = max(e["numero"] for e in index["imports"])
    return numero, cucumber_import.load_analysis(client, numero)


def refresh_a_revoir(client: str, state: dict, decision: dict) -> None:
    """A_REVOIR.md régénéré après une décision (scénarios désactivés à jour), commité dans le worktree."""
    worktree = cucumber_tools.worktree_dir(client)
    if decision.get("statut") == "en_attente" or not os.path.isdir(worktree):
        return
    specifics = {s["id"]: s for s in cucumber_tools.load_inventory(client).get("specifiques") or []}
    if cucumber_a_revoir.write_a_revoir(worktree, state, specifics):
        cucumber_decisions.commit_decision(worktree, client, state.get("base", ""), [cucumber_a_revoir.A_REVOIR_FILE],
                                           f"A_REVOIR.md : décision {decision['id']} prise")


def render_decision(client: str, decision: dict, state: dict, client_tag: str) -> None:
    """Une décision en attente : proposition, preuve, modification gardée à part ; Valider, Refuser, Commenter."""
    with st.container(border=True):
        st.markdown(f"**{cucumber_decisions.TYPES[decision['type']].capitalize()}** :gray[({decision['id']}, "
                    f"lot {decision.get('lot', '?')})] — {decision['proposition']}")
        details = [f"preuve : `{decision['preuve']}`" if decision.get("preuve") else "",
                   f"réactivation : {decision['reactivation']}" if decision.get("reactivation") else ""]
        if any(details):
            st.caption(" · ".join(d for d in details if d))
        if decision.get("apres"):
            with st.expander("Modification gardée à part", icon=":material/difference:"):
                st.code("\n".join(difflib.unified_diff(decision["avant"], decision["apres"], "avant", "proposé",
                                                        lineterm="")), language="diff")
        comments = [e for e in decision["historique"] if e["commentaire"]]
        for event in comments:
            st.caption(f"{event['auteur']}, {event['date'][:16].replace('T', ' ')} : « {event['commentaire']} »")
        with st.container(horizontal=True, vertical_alignment="bottom"):
            comment = st.text_input("Commentaire (pourquoi)", key=f"decision_comment_{decision['id']}")
            for action, label, icon in (("valider", "Valider", ":material/check:"),
                                        ("refuser", "Refuser", ":material/close:"),
                                        ("commenter", "Commenter", ":material/comment:")):
                if st.button(label, key=f"decision_{action}_{decision['id']}", icon=icon,
                             disabled=action == "commenter" and not comment.strip()):
                    done = cucumber_decisions.resolve(client, decision["id"], action, comment,
                                                      cucumber_tools.worktree_dir(client), state.get("base", ""),
                                                      client_tag)
                    cucumber_decisions.sync_state(state, done)
                    cucumber_tools.save_state(client, state)
                    refresh_a_revoir(client, state, done)
                    st.rerun()


def render_cucumber_decisions(client: str, state: dict) -> None:
    """File des décisions humaines (point 7) : en attente, puis historique (qui, quand, pourquoi)."""
    decisions = cucumber_decisions.load_decisions(client)
    waiting = [d for d in decisions if d["statut"] == "en_attente"]
    if cucumber_decisions.autonomous():
        taken = [d for d in decisions if d.get("auto")]
        st.markdown(f"##### :material/smart_toy: Choix faits par l'agent : {len(taken)}")
        st.caption("Autonomie : l'agent applique lui-même ce qui change le sens d'un test (réalignement sur le code, "
                   "données d'un step, désactivation) et l'enregistre ici, avec l'avant et l'après, pour relecture.")
    else:
        st.markdown(f"##### :material/gavel: Décisions en attente : {len(waiting)}")
        st.caption("Ce qui change le sens d'un test attend votre décision ; le scénario concerné est désactivé "
                   "provisoirement. Valider applique la modification, Refuser rétablit le scénario et transmet votre "
                   "commentaire à sa prochaine correction.")
    client_tag = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))["tag_client"]
    for decision in waiting:
        render_decision(client, decision, state, client_tag)
    decided = [d for d in decisions if d["statut"] != "en_attente"]
    if decided:
        with st.expander(f"Historique ({len(decided)})", icon=":material/history:",
                         expanded=cucumber_decisions.autonomous()):
            st.dataframe([{"Décision": cucumber_decisions.TYPES[d["type"]], "Proposition": d["proposition"],
                           "Statut": cucumber_decisions.STATUSES[d["statut"]], "Par": d["historique"][-1]["auteur"],
                           "Le": d["historique"][-1]["date"][:16].replace("T", " "),
                           "Pourquoi": d["historique"][-1]["commentaire"]} for d in decided],
                         hide_index=True, width="stretch")


def render_cucumber_corrections(client: str, cucumber_cmd: list, rows: list, state: dict) -> None:
    """
    Étape 6 : décisions en attente, causes racine du dernier import, lots de correction proposés (échecs « test »
    des scénarios de l'agent), causes à prouver, diagnostics en attente du prochain run et tâches en échec.
    """
    render_cucumber_decisions(client, state)
    waiting = [t for lot in state.get("lots") or [] for t in lot.get("diagnostics_en_attente") or []]
    if waiting:
        st.info(f"{len(waiting)} step(s) de diagnostic temporaire en attente du prochain run (poussés sur la branche "
                f"lue par le job) : leur sortie sera lue à l'import, puis ils seront retirés.",
                icon=":material/troubleshoot:")
    failing = [r for r in rows if r["etat"] == "echec"]
    if failing:
        st.markdown(f"**{len(failing)} tâche(s) en échec**")
        st.dataframe([{"Tâche": r["tache"], "Cause": r["cause"], "Dernière exécution": r["derniere"]}
                      for r in failing], hide_index=True, width="stretch")
    numero, analysis = latest_import_analysis(client)
    if not analysis or analysis.get("non_analyse"):
        st.caption("Aucun import analysé : importe le résultat du run (écran principal, cadre « 3 »).")
        return
    init = analysis.get("init_en_echec") or {}
    if init:
        st.error(f"Initialisation en échec au run n° {numero} : aucun scénario n'est jugé ni corrigé. Corrigez "
                 f"l'initialisation ({init['step'] or init['id']} — {init['message']}), puis relancez le run.",
                 icon=":material/block:")
    if analysis["groupes"]:
        st.dataframe([{"Scénarios": len(g["scenarios"]), "Cause": g["libelle"], "Catégorie": g["categorie"],
                       "Step": g["step"], "Message": g["message"]} for g in analysis["groupes"]], hide_index=True)
    for item in analysis.get("a_prouver") or []:
        with st.container(border=True):
            st.markdown(f"**Cause à prouver** — `{item['id']}` :gray[({len(item['tentatives'])} correction(s) sans "
                        f"effet : l'agent arrête de deviner)]")
            st.caption(f"Message : {item['message'][:300]}")
            st.markdown("Essayé :\n" + "\n".join(f"- lot {t['lot']} : {t['correction']}" for t in item["tentatives"])
                        + "\n\nMéthodes de preuve :\n" + "\n".join(f"- {m}" for m in item["methodes"]))
    if analysis["propositions"]:
        count = sum(len(p["scenarios"]) for p in analysis["propositions"])
        st.markdown(f"**{len(analysis['propositions'])} lot(s) de correction proposé(s)** ({count} scénario(s) de "
                    f"l'agent en échec pour une cause « test ») ; les autres échecs relèvent d'actions humaines.")
        if st.button("Lancer la correction ciblée", icon=":material/build:", key=f"cucumber_import_fix_{numero}"):
            st.info(f"Correction de l'import n° {numero} en cours...")
            run_main_step(cucumber_cmd + ["--complete", "--from-import", str(numero)])


NEW_PROJECT = "__nouveau__"
PROJECT_KEYS = {"client_repo": "cucumber_repo", "client_name": "cucumber_client_name",
                "db_schema": "cucumber_db_schema", "application": "cucumber_application",
                "std_repo": "cucumber_std_repo", "source_schema": "cucumber_source_schema"}


def load_cucumber_project() -> None:
    """Projet choisi dans la liste : ses réglages enregistrés remplissent « Client et dépôts » (vides : nouveau)."""
    choice = st.session_state.get("cucumber_project")
    settings = cucumber_detection.known_projects(cucumber_tools.CACHE_ROOT).get(choice) or {}
    if choice != NEW_PROJECT:
        settings = {"client_name": choice, **{k: v for k, v in settings.items() if v}}
    for key, state_key in PROJECT_KEYS.items():
        st.session_state[state_key] = settings.get(key) or (
            os.getenv("BITBUCKET_CUCUMBER_STD_REPO", "") if key == "std_repo" else "")
    # Nom saisi conservé : le nom déduit du dépôt ne le remplace pas
    st.session_state["cucumber_client_derived"] = cucumber_tools.client_name_from_repo(
        st.session_state["cucumber_repo"])


def cucumber_header() -> dict:
    """
    Projet choisi dans la liste des projets connus (ou nouveau). Les réglages du projet (dépôts, schéma, application)
    ne sont affichés ici que pour un projet nouveau ou incomplet ; sinon ils sont dans le mode expert
    (render_project_settings). Renvoie le contexte commun : client, commande main.py, prêt ou non, capture de la
    référence Git du Standard, réglages déjà affichés ou non.
    """
    # Valeurs par défaut du .env, puis dernières valeurs saisies (conservées dans la session)
    st.session_state.setdefault("cucumber_repo", os.getenv("BITBUCKET_CLIENT_REPO_PATH", ""))
    st.session_state.setdefault("cucumber_db_schema", os.getenv("CUCUMBER_DB_SCHEMA", "") or os.getenv("DB_SCHEMA", ""))
    st.session_state.setdefault("cucumber_application", "")
    st.session_state.setdefault("cucumber_std_repo", os.getenv("BITBUCKET_CUCUMBER_STD_REPO", ""))
    st.session_state.setdefault("cucumber_source_schema", "")
    projects = cucumber_detection.known_projects(cucumber_tools.CACHE_ROOT)
    options = list(projects) + [NEW_PROJECT]
    current = st.session_state.get("cucumber_project")
    typed = (st.session_state.get("cucumber_client_name") or "").strip().lower()
    if current == NEW_PROJECT and typed in projects:
        # Nouveau projet enregistré : il rejoint la liste
        st.session_state["cucumber_project"] = typed
    elif current not in options:
        env_client = cucumber_tools.client_name_from_repo(os.getenv("BITBUCKET_CLIENT_REPO_PATH", ""))
        st.session_state["cucumber_project"] = env_client if env_client in projects else options[0]
        load_cucumber_project()
    st.selectbox("Projet", options, key="cucumber_project", on_change=load_cucumber_project,
                 format_func=lambda k: "Nouveau projet…" if k == NEW_PROJECT else k.capitalize(),
                 help="Projets déjà travaillés (leurs réglages sont gardés).")
    # Réglages non affichés pendant un passage (écran simplifié) : Streamlit efface l'état de leurs champs ; un
    # projet connu dont le dépôt est vide retrouve donc ses réglages enregistrés
    chosen = st.session_state.get("cucumber_project")
    if chosen in projects and not (st.session_state.get("cucumber_repo") or "").strip() \
            and (projects.get(chosen) or {}).get("client_repo"):
        load_cucumber_project()
    # Nom du client recalculé quand le dépôt change, sauf s'il a été modifié à la main depuis
    repo_input = (st.session_state.get("cucumber_repo") or "").strip()
    derived_client = cucumber_tools.client_name_from_repo(repo_input)
    if st.session_state.get("cucumber_client_derived") != derived_client:
        st.session_state["cucumber_client_derived"] = derived_client
        st.session_state["cucumber_client_name"] = derived_client
    client = (st.session_state.get("cucumber_client_name") or "").strip().lower()
    schema = (st.session_state.get("cucumber_db_schema") or "").strip()
    application = (st.session_state.get("cucumber_application") or "").strip()
    std_input = (st.session_state.get("cucumber_std_repo") or "").strip()

    def capture_std_ref(line: str) -> None:
        if line.startswith(cucumber_tools.STD_REF_LOG):
            st.session_state["cucumber_std_ref"] = {"repo": std_input,
                                                    "ref": line[len(cucumber_tools.STD_REF_LOG):].strip()}

    ready = bool(repo_input and client)
    if ready:
        settings = {"client_repo": repo_input, "client_name": client, "db_schema": schema,
                    "application": application, "std_repo": std_input,
                    "source_schema": (st.session_state.get("cucumber_source_schema") or "").strip()}
        if projects.get(client) != settings:
            cucumber_detection.save_project(client, settings)
    cucumber_cmd = [
        sys.executable, MAIN_PY,
        "--step", "generate-cucumber-client",
        "--client-repo", repo_input,
        "--client-name", client,
        "--application", application,
        "--db-schema", schema,
        "--cucumber-std-repo", std_input,
        # Modules décochés dans « Données du projet » : transmis à main.py, affichés en tête du journal
        *cucumber_modules.cli_args(client),
    ]
    ctx = {"client": client, "cmd": cucumber_cmd, "ready": ready, "capture": capture_std_ref,
           "reglages_affiches": not ready or st.session_state["cucumber_project"] == NEW_PROJECT}
    render_lock_banner(client if ready else "")
    with st.expander("Données du projet", icon=":material/settings:", expanded=ctx["reglages_affiches"]):
        render_project_settings(ctx)
    return ctx


def render_project_settings(ctx: dict) -> None:
    """Réglages du projet : dépôt du client, nom, schéma BDD, application Jira, dépôt du Cucumber Standard."""
    with st.container(border=False):
        st.text_input("Dépôt Bitbucket du projet client :", key="cucumber_repo",
                      help="URL du projet Bitbucket (ex. https://git.kiscloud.io/projects/CLIENT) ou chemin d'un clone "
                           "local.")
        col_client, col_schema, col_app = st.columns(3)
        with col_client:
            st.text_input("Nom du client :", key="cucumber_client_name",
                          help="Déduit du dépôt (clé du projet Bitbucket). Le dépôt cible est <client>-cucumber.")
        with col_schema:
            st.text_input("Schéma BDD (optionnel) :", key="cucumber_db_schema",
                          help="Schéma consultable en lecture seule dans la base de l'environnement de test Cucumber "
                               "(CUCUMBER_DB_*, onglet Configuration ; à défaut la base DB_*). Vide = CUCUMBER_DB_SCHEMA "
                               "si cette base est renseignée, sinon l'agent n'utilise pas la base.")
        with col_app:
            st.text_input("Projet / Application Jira (optionnel) :", key="cucumber_application",
                          disabled=not os.getenv("JIRA_APPLICATION_FIELD", "").strip(),
                          help="Ex: APPLI. Les tickets Jira ayant cette valeur (champ JIRA_APPLICATION_FIELD) servent de "
                               "référence fonctionnelle sur les spécifiques.")
        if ctx["client"]:
            st.caption(f"Dépôt cible : **{ctx['client']}-cucumber** · identifiant de travail "
                       f"**{cucumber_tools.work_id(ctx['client'])}**")
            render_client_version(ctx)
            render_tested_modules(ctx)
            render_delivery_settings(ctx)
        st.text_input("Schéma de la config client (base client) :", key="cucumber_source_schema",
                      help="Schéma de la base client (connexion CLIENT_SOURCE_DB_*, à défaut DB_*) dont la "
                           "configuration est recopiée dans le schéma des essais locaux (cucumber_local_<client>, "
                           "jamais un slot des runs Jenkins) par le bouton « Recopier la config client ».")
        std_input = st.text_input(
            "Dépôt Bitbucket du Cucumber Standard :", key="cucumber_std_repo",
            help="URL de navigation (.../projects/X/repos/Y/browse), URL clonable (.../scm/x/y.git) ou chemin d'un "
                 "clone local, utilisé tel quel. Défaut : BITBUCKET_CUCUMBER_STD_REPO (onglet Configuration).").strip()
        last = st.session_state.get("cucumber_std_ref") or {}
        if last.get("repo") == std_input and last.get("ref"):
            st.caption(f"Référence Git utilisée lors de la dernière exécution : **{last['ref']}**")


@st.cache_data(ttl=3600, show_spinner=False)
def token_scope_cached() -> dict:
    """Droits d'écriture du jeton Bitbucket, vérifiés au plus une fois par heure (cucumber_delivery.token_scope)."""
    return cucumber_delivery.token_scope()


def render_write_pause() -> None:
    """
    En tête de l'onglet : bouton « Pause » qui stoppe immédiatement toute écriture de l'agent (push, promotion,
    annulation), et alerte si le jeton Bitbucket peut écrire ailleurs que dans les dépôts *-cucumber.
    """
    pause = cucumber_delivery.paused()
    user = (auth_tools.identity(st.user) or {}).get("nom", "") if auth_tools.enabled() else ""
    columns = st.columns([4, 1])
    if pause:
        columns[0].error(f"Écritures en pause depuis le {pause.get('date', '')[:16].replace('T', ' ')} (par "
                         f"{pause.get('par')}) : l'agent ne pousse plus rien.", icon=":material/pause_circle:")
        if columns[1].button("Reprendre", key="cucumber_write_resume", icon=":material/play_arrow:"):
            cucumber_delivery.set_pause(False, user)
            st.rerun()
    elif columns[1].button("Pause", key="cucumber_write_pause", icon=":material/pause:", type="secondary",
                           help="Stoppe immédiatement toute écriture de l'agent dans les dépôts (push, promotion, "
                                "annulation), pour tous les clients, jusqu'à « Reprendre »."):
        cucumber_delivery.set_pause(True, user)
        st.rerun()
    scope = token_scope_cached()
    if scope.get("ok") is False:
        st.warning(cucumber_delivery.token_scope_line(scope), icon=":material/key:")


def render_delivery_settings(ctx: dict) -> None:
    """Livraison autonome du client (profil) : coche (désactivée par défaut), branche de travail, branche cible."""
    client = ctx["client"]
    document = cucumber_profile.load_profile(client)
    profile = cucumber_profile.effective_profile(document)
    st.markdown("**Livraison autonome**")
    with st.form(f"cucumber_delivery_{client}", border=False):
        enabled = st.checkbox("L'agent pousse et promeut lui-même ses corrections", value=bool(
            profile.get("livraison_autonome")), help="Désactivée par défaut. Seul le dépôt Cucumber du client est "
                                                      "écrit ; promotion par fusion rapide seulement sans régression.")
        columns = st.columns(2)
        work = columns[0].text_input("Branche de travail de l'agent", value=profile.get("verify_branch") or "")
        target = columns[1].text_input("Branche cible (lue par le job)", value=profile.get("branche_cible") or "",
                                       placeholder="ex. integration")
        library = st.checkbox("Mise à jour automatique de la bibliothèque Cucumber", value=cucumber_library_upgrade.enabled(
            profile), help="Activée par défaut : à chaque écart entre la version du pom et celle du client (Jenkins, à "
                           "défaut l'application), l'agent monte la bibliothèque, corrige la compilation, puis la "
                           "livre si les runs ne régressent pas.")
        if st.form_submit_button("Enregistrer la livraison"):
            saisi = document.setdefault("saisi", {})
            if library:
                saisi.pop("maj_bibliotheque", None)
            else:
                saisi["maj_bibliotheque"] = "non"
            for key, value in (("livraison_autonome", enabled), ("verify_branch", work.strip()),
                               ("branche_cible", target.strip())):
                if value:
                    saisi[key] = value
                else:
                    saisi.pop(key, None)
            cucumber_profile._write_json(cucumber_profile.profile_path(client), document)
            st.rerun()
    if profile.get("cucumber_repo_url"):
        st.caption(f"Seul dépôt autorisé en écriture : {cucumber_delivery.normalize_url(profile['cucumber_repo_url'])}")
    upgrade = (cucumber_tools.load_state(client).get("bibliotheque") or [])[-1:]
    if upgrade:
        st.caption("Bibliothèque : " + cucumber_library_upgrade.bilan_lines(upgrade)[0].lstrip("- "))
    last = cucumber_delivery.events(client, ("push", "promotion", "non_promu", "annulation", "refus"), 1)
    if last:
        event = last[-1]
        st.caption(f"Dernière écriture : {event['date'][:16].replace('T', ' ')} — {event['type']}"
                   + (f" — {event['motif'][:160]}" if event.get("motif") else ""))


def render_tested_modules(ctx: dict, prefix: str = "", simple: bool = False) -> None:
    """
    « Modules testés » : une coche par module détecté chez le client (tags des features rangées sous un dossier du
    même nom, tâches de l'inventaire ; aucune liste en dur). Décocher un module l'exclut partout (init, génération,
    couverture, runs de l'agent, import) ; pour les runs lancés à la main, retrait du tag client de ses features
    proposé (aperçu des fichiers touchés, patch), réversible à la réactivation.
    """
    client = ctx["client"]
    document = cucumber_profile.load_profile(client)
    profile = cucumber_profile.effective_profile(document)
    detected = cucumber_modules.modules(profile)
    if not detected and os.path.isdir(cucumber_profile.base_worktree_dir(client)):
        # Profil détecté avant les modules (détection en cache, commits inchangés) : lus dans la copie du dépôt
        detected = cucumber_modules.detect_in_worktree(cucumber_profile.base_worktree_dir(client), client, "",
                                                       profile.get("tag_client", ""))
        profile = {**profile, "modules": detected}
        if detected:
            document.setdefault("detecte", {})["modules"] = detected
            cucumber_profile._write_json(cucumber_profile.profile_path(client), document)
    out = cucumber_modules.excluded(profile)
    known = {m["code"]: m for m in detected}
    for code in sorted(out - set(known)):
        known[code] = {"code": code, "tag": f"@{code}", "sources": ["exclu, plus détecté"]}
    if not known:
        st.caption("Modules testés : détection à venir (analyse du projet).")
        return
    st.markdown("**Modules testés**")
    columns = st.columns(min(len(known), 6))
    chosen = set()
    for index, code in enumerate(sorted(known)):
        module = known[code]
        if columns[index % len(columns)].checkbox(
                code, value=code not in out, key=f"{prefix}cucumber_module_{client}_{code}",
                help=f"Tag {module['tag']} — " + ", ".join(module["sources"]) + ". Décoché : exclu de l'init, de la "
                     "génération, de la couverture, des runs lancés par l'agent et des corrections."):
            continue
        chosen.add(code)
    if chosen != out:
        cucumber_modules.save_excluded(client, chosen)
        st.rerun()
    st.caption(cucumber_modules.summary_line(profile))
    if simple:
        return
    worktree = cucumber_profile.base_worktree_dir(client)
    for code in sorted(set(known)):
        state = cucumber_modules.retag_state(document, code)
        restore = code not in out
        if restore and state.get("etat") != "retire":
            continue
        plan = cucumber_modules.retag_plan(worktree, profile, code, restore, state.get("retires") or [])             if os.path.isdir(worktree) else []
        tag = profile.get("tag_client") or "tag client"
        if not plan:
            if not restore:
                st.caption(f"{code} : aucune trace du module dans les features du dépôt" +
                           (f" (patch d'exclusion produit le {state['date'][:10]} : à appliquer)" if state.get("patch")
                            else "") + ".")
            continue
        removed = sum(len(p["retires"]) for p in plan)
        label = (f"Remettre {code} : {len(plan)} feature(s) à rétablir" if restore else
                 f"Nettoyer {code} : {len(plan)} feature(s), dont {removed} step(s) d'init retiré(s)")
        with st.expander(label, icon=":material/label_off:" if not restore else ":material/label:"):
            st.caption(f"Module décoché : ses features (son init comprise) passent de {tag} à "
                       f"{cucumber_modules.EXCLUDED_TAG} (plus exécutées, même par les runs Jenkins lancés à la main) "
                       f"et ses steps (clear, configuration, fichiers) sont retirés des inits des autres modules. "
                       f"Réversible : l'historique des lignes retirées est gardé dans le profil." if not restore else
                       f"Module {code} recoché : {cucumber_modules.EXCLUDED_TAG} redevient {tag} et les steps retirés "
                       f"sont remis à leur place.")
            for item in plan[:30]:
                st.markdown(f"- `{item['fichier']}` — {item['raison']}"
                            + (f", {len(item['retires'])} ligne(s) retirée(s)" if item["retires"] else ""))
                st.code("\n".join(f"- {b}" for b in item["avant"]) + "\n" +
                        "\n".join(f"+ {a}" for a in item["apres"]), language="diff")
            if len(plan) > 30:
                st.caption(f"… et {len(plan) - 30} autre(s) feature(s).")
            if st.button("Appliquer et livrer" if profile.get("livraison_autonome") else "Produire le patch",
                         key=f"cucumber_module_tag_{client}_{code}", disabled=not ctx["ready"], type="primary",
                         help="Livraison autonome : poussé sur la branche de travail, runs, promotion si sans "
                              "régression ; sinon patch à appliquer."):
                code_rc = run_main_step(ctx["cmd"] + ["--module-tag", code]
                                        + (["--module-tag-restore"] if restore else []))
                path = cucumber_modules.retag_patch_path(client, code, restore)
                if code_rc == 0 and os.path.exists(path):
                    st.success(f"Patch produit : {path} — à appliquer à la branche lue par le job.")
                    with open(path, "rb") as f:
                        st.download_button("Télécharger le patch", f.read(), file_name=os.path.basename(path),
                                           key=f"cucumber_module_patch_{client}_{code}")
                else:
                    (st.info if code_rc == 0 else st.error)(
                        "Rien à changer sur la branche de base." if code_rc == 0 else
                        f"Patch non produit : {interruption_cause(code_rc)}.")


def client_version_builds(client: str) -> list:
    """Derniers builds du job du client (artefact du client, registre des versions KIS), [] sans Jenkins."""
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    job = (profile.get("run_job") or os.getenv("CUCUMBER_VERIFY_JOB", "")).strip()
    return jenkins_tools.recent_builds(job, 60) if job and jenkins_tools.jenkins_configured() else []


def apply_client_version(ctx: dict, entry: dict) -> None:
    """Version choisie : déduction enregistrée, détection relancée (copies de code et montée de bibliothèque)."""
    client = ctx["client"]
    with st.spinner(f"Déduction pour la version {entry.get('version')}…"):
        client_version.choose(client, entry, ctx.get("repo") or (st.session_state.get("cucumber_repo") or "").strip(),
                              os.getenv("BITBUCKET_STD_REPO_PATH", "").strip(),
                              ctx.get("std_repo") or (st.session_state.get("cucumber_std_repo") or "").strip(),
                              client_version_builds(client))
    cucumber_detection.start(client, ctx["cmd"], force=True)


def render_client_version(ctx: dict, prefix: str = "") -> None:
    """
    Version du client (branche d'intégration, branches de release, tags, versions publiées) : tout en est déduit —
    Standard, Cucumber Standard, bibliothèque Cucumber, KIS — sur une ligne, avec un avertissement par écart.
    `prefix` : préfixe des clés de widgets (onglet « Cucumber » simplifié).
    """
    client = ctx["client"]
    repo = ctx.get("repo") or (st.session_state.get("cucumber_repo") or "").strip()
    current = client_version.saved(client)
    versions = current.get("versions") or []
    # Versions lues une fois puis gardées en cache avec leur date ; relues seulement sur « Actualiser »
    read_on = short_date(current.get("versions_date") or "")
    refresh = st.button("Actualiser les versions", key=f"{prefix}client_versions_refresh_{client}", type="tertiary",
                        icon=":material/refresh:",
                        help=f"Versions lues le {read_on}." if read_on else "Versions jamais lues.")
    if repo and (refresh or not current.get("versions_date")):
        with st.spinner("Lecture des versions du client (dépôts, tags, dépôt Maven)…"):
            try:
                found = client_version.list_versions(client, repo, os.getenv("BITBUCKET_STD_REPO_PATH", "").strip(),
                                                     client_version_builds(client))
            except standard_version_task.SourceError as e:
                found = {"versions": [], "erreur": str(e)}
        versions = found["versions"]
        if found.get("erreur"):
            st.caption(f":material/info: {found['erreur']}")
        # Par défaut : la branche d'intégration ; actualiser relit aussi la déduction de la version choisie
        chosen = next((v for v in versions if v["id"] == (current.get("choix") or {}).get("id")), None)
        if versions and (not current.get("choix") or (refresh and chosen)):
            apply_client_version(ctx, chosen or versions[0])
            st.rerun()
    if not versions:
        st.caption("Version du client : aucune version lue (dépôt de l'application introuvable ou illisible).")
        render_standard_version(client, prefix)
        return
    ids = [v["id"] for v in versions]
    chosen_id = (current.get("choix") or {}).get("id")
    picked = st.selectbox("Version du client", ids, index=ids.index(chosen_id) if chosen_id in ids else 0,
                          format_func=lambda i: next(v["libelle"] for v in versions if v["id"] == i),
                          key=f"{prefix}client_version_{client}",
                          help="Branche d'intégration, branches de release, tags de l'application et versions "
                               "publiées dans le dépôt Maven. Le Standard, le Cucumber Standard, la bibliothèque "
                               "Cucumber et les paramètres Jenkins des runs de l'agent en sont déduits.")
    if picked != chosen_id:
        apply_client_version(ctx, next(v for v in versions if v["id"] == picked))
        st.rerun()
    deduction = (current.get("deduction") or {})
    if deduction:
        st.caption(client_version.line(deduction))
    for warning in deduction.get("avertissements") or []:
        st.warning(warning, icon=":material/warning:")
    standard = (deduction.get("standard") or {}).get("version")
    if standard and not (deduction.get("kis") or {}).get("kis"):
        with st.form(f"{prefix}client_version_kis_{client}", border=False):
            kis = st.text_input(f"Version KIS pour le Standard {standard}", placeholder="ex. 3.12",
                                help="Aucun build n'a démarré d'application de cette version du Standard : la "
                                     "version KIS n'est jamais reprise d'un build d'une autre version.")
            if st.form_submit_button("Enregistrer") and kis.strip():
                client_version.answer_kis(client, kis)
                st.rerun()


def render_standard_version(client: str, prefix: str = "") -> None:
    """
    Version du Standard du client, détectée en arrière-plan (code, builds Jenkins, bibliothèque Cucumber) : une
    ligne ; sources divergentes : les deux avec leurs sources et le choix ; aucune source : saisie proposée.
    Tout le bloc est un fragment : pendant la détection, seul ce bloc est réexécuté (toutes les 2 s) et, à la fin,
    il affiche le résultat et arrête son minuteur, sans réexécuter la page.
    """
    repo = (st.session_state.get("cucumber_repo") or "").strip()
    if repo:
        # Seulement quand une page Cucumber est affichée, et au plus une fois par intervalle (15 min par défaut)
        standard_version_task.start(client, repo, os.getenv("BITBUCKET_STD_REPO_PATH", "").strip(),
                                    interval_s=cucumber_detection.interval())

    def block() -> None:
        task = standard_version_task.view(client)
        if task.get("statut") == "en_cours":
            first = (task.get("provisoire") or {})
            st.caption(f":material/progress_activity: Version du Standard : {task.get('etape') or 'démarrage'}"
                       + (f" {task['progression']}" if task.get("progression") else "") + "…"
                       + (f" — premier résultat : {standard_version.line(first)}" if first.get("statut") == "ok"
                          else ""))
            ui_timer.set_timer(2)
            return
        ui_timer.set_timer(None)
        render_standard_version_result(client, prefix, repo, task)

    running = standard_version_task.view(client).get("statut") == "en_cours"
    st.fragment(block, run_every="2s" if running else None)()


def render_standard_version_result(client: str, prefix: str, repo: str, task: dict) -> None:
    """Résultat de la détection de la version du Standard (ligne, conflit à trancher ou saisie)."""
    shown = standard_version.display(client)
    if task.get("statut") == "non_detectee" and shown["statut"] != "choisie":
        st.warning(f"Version du Standard non détectée : {task.get('cause') or 'cause inconnue'}",
                   icon=":material/help:")
        proposal = ((task.get("resultat") or {}).get("version") or "")
        with st.form(f"{prefix}std_version_manual_{client}", border=False):
            picked = st.text_input("Version du Standard", value=proposal, placeholder="ex. 26.22")
            columns = st.columns(2)
            if columns[0].form_submit_button("Retenir cette version") and picked.strip():
                standard_version.choose(client, picked)
                st.rerun()
            if columns[1].form_submit_button("Relancer la détection", type="tertiary") and repo:
                standard_version_task.start(client, repo, os.getenv("BITBUCKET_STD_REPO_PATH", "").strip(),
                                            force=True)
                st.rerun()
        return
    if not shown["ligne"]:
        st.caption("Version du Standard : détection à lancer (dépôt du projet client non renseigné).")
        return
    if shown["statut"] in ("ok", "choisie"):
        st.caption(shown["ligne"])
        if shown["statut"] == "choisie" and st.button("Revenir à la détection", key=f"{prefix}std_version_reset_{client}",
                                                     type="tertiary"):
            standard_version.choose(client, "")
            st.rerun()
        return
    st.warning(shown["ligne"], icon=":material/help:")
    with st.form(f"{prefix}std_version_{client}", border=False):
        if shown["statut"] == "conflit":
            picked = st.radio("Version du Standard à retenir", shown["versions"], horizontal=True)
        else:
            picked = st.text_input("Version du Standard", placeholder="ex. 26.22")
        if st.form_submit_button("Retenir cette version") and (picked or "").strip():
            standard_version.choose(client, picked)
            st.rerun()


def short_date(iso: str) -> str:
    """« 12/11 14:02 » d'une date ISO ('' si illisible)."""
    try:
        return datetime.fromisoformat(iso).strftime("%d/%m %H:%M")
    except (TypeError, ValueError):
        return ""


def render_cucumber_detection(ctx: dict) -> None:
    """
    Détection automatique en arrière-plan (inventaire, profil, faits de l'init ; 0 token, lecture seule) : lancée
    quand le projet est prêt puis, au plus toutes les CUCUMBER_DETECTION_INTERVAL secondes (15 min par défaut) et
    seulement tant que cette page est affichée, si les commits des dépôts ont changé. Bouton « Revérifier
    maintenant ». Tout se passe dans un fragment : suivi toutes les 3 s pendant l'analyse, puis minuteur espacé
    jusqu'au prochain contrôle ; la fin d'une analyse ne réexécute jamais toute la page (bouton « Afficher les
    résultats »).
    """
    client = ctx["client"]
    if not ctx["ready"]:
        return
    detecting, done = f"cucumber_detecting_{client}", f"cucumber_detection_done_{client}"
    # Exécution complète de la page : elle affiche déjà les derniers résultats
    st.session_state.pop(done, None)
    cucumber_detection.start(client, ctx["cmd"])
    active = cucumber_detection.running(client)

    def watch() -> None:
        if not cucumber_detection.running(client) and cucumber_detection.due(client):
            cucumber_detection.start(client, ctx["cmd"])
        if cucumber_detection.running(client):
            st.session_state[detecting] = True
            st.caption(":material/progress_activity: Analyse du projet en cours…")
            ui_timer.set_timer(3)
            return
        if st.session_state.pop(detecting, False):
            cucumber_detection.finish(client)
            st.session_state[done] = True
        checked = short_date(cucumber_detection.checked_at(client))
        upcoming = short_date((datetime.now() + timedelta(seconds=cucumber_detection.next_check_in(client)))
                              .isoformat())
        with st.container(horizontal=True, vertical_alignment="center"):
            if st.session_state.get(done):
                st.caption(":material/check_circle: Analyse du projet terminée.")
                if st.button("Afficher les résultats", key=f"cucumber_detection_show_{client}", type="primary",
                             icon=":material/refresh:"):
                    st.session_state.pop(done, None)
                    st.rerun()
            st.caption((f"Commits vérifiés le {checked}" if checked else "Commits pas encore vérifiés")
                       + f" — prochaine vérification vers {upcoming} (si cette page est affichée).")
            st.button("Revérifier maintenant", key=f"cucumber_detection_recheck_{client}", type="tertiary",
                      icon=":material/sync:", on_click=cucumber_detection.start, args=(client, ctx["cmd"]),
                      kwargs={"now": True})
        ui_timer.set_timer(max(30, cucumber_detection.next_check_in(client)))

    st.fragment(watch, run_every="3s" if active else f"{cucumber_detection.interval()}s")()


def render_cucumber_findings(status: dict) -> None:
    """Constats de l'init, chacun avec ses preuves (fichier, ligne, extrait, ou résultat de run)."""
    for finding in status.get("constats") or []:
        st.markdown(f"- **{finding['libelle']}** : {finding['message']}"
                    + ("" if finding["livrable"] or finding["type"] == "absente" else
                       " :gray[(à traiter à la main : fichier protégé ou preuve de run)]"))
        st.caption("  \n".join(cucumber_detection.proof_line(p) for p in finding["preuves"][:5])
                   + (f"  \n… {len(finding['preuves']) - 5} autre(s)" if len(finding["preuves"]) > 5 else ""))


PROFILE_TEXT_FIELDS = ("features_root", "tag_client", "init_tags", "clear_name", "library_version", "server_version",
                       "verify_branch", "verify_branch_param", "run_job", "run_tags_target", "logs_namespace",
                       "logs_conteneur")


def profile_field_inputs(client: str, fields: list, profile: dict, profile_doc: dict) -> dict:
    """Champs du profil à corriger (ceux de `fields` seulement) ; renvoie les valeurs saisies."""
    values = {}
    for key in (k for k in PROFILE_TEXT_FIELDS if k in fields):
        values[key] = st.text_input(cucumber_profile.LABELS[key], value=profile[key],
                                    placeholder={"verify_branch_param": cucumber_profile.DEFAULT_VERIFY_BRANCH_PARAM,
                                                 "run_job": "DOSSIER/JOB",
                                                 "run_tags_target": "arguments | parametre | les_deux",
                                                 "logs_namespace": "ex. jenkins",
                                                 "logs_conteneur": "ex. local-appli"}.get(key, ""))
    for key in (k for k in ("init_features", "protected_files", "job_params") if k in fields):
        values[key] = [line.strip() for line in st.text_area(
            f"{cucumber_profile.LABELS[key]}, un par ligne", value="\n".join(profile[key]),
            height=100).splitlines() if line.strip()]
    if "adresse_test" in fields:
        # Adresse de livraison de test du client : remplace en bloc l'adresse par défaut de l'agent (tout vide : défaut)
        default = cucumber_test_data.default_address()
        st.caption(f"{cucumber_profile.LABELS['adresse_test'].capitalize()} — tout vide : adresse par défaut de "
                   f"l'agent ({default['nom']}, {default['adresse']}, {default['code_postal']} {default['ville']}, "
                   f"{default['code_pays']}).")
        current = (profile.get("adresse_test") or {}) if isinstance(profile.get("adresse_test"), dict) else {}
        columns = st.columns(2)
        address = {key: columns[n % 2].text_input(cucumber_test_data.ADDRESS_LABELS[key], value=current.get(key) or "",
                                                  key=f"cucumber_profile_address_{client}_{key}").strip()
                   for n, key in enumerate(cucumber_test_data.ADDRESS_KEYS)}
        values["adresse_test"] = address if any(address.values()) else {}
    if "spec_files" in fields:
        options = list(dict.fromkeys(profile["spec_files"] + (profile_doc.get("suggestions") or {}).get("spec_files",
                                                                                                        [])))
        values["spec_files"] = st.multiselect(
            f"{cucumber_profile.LABELS['spec_files']}, dans l'ordre d'intégration", options,
            default=profile["spec_files"], help="Intégrés par l'init après l'initialisation globale, dans l'ordre de "
                                                "sélection. Suggestions : fichiers de données du dépôt client hors "
                                                "initialisation Standard.")
    if "reference_codes" in fields:
        codes = {}
        with st.container(horizontal=True):
            for category in cucumber_profile.REFERENCE_CATEGORIES:
                codes[category] = [c.strip() for c in st.text_input(
                    cucumber_init_data.LABELS.get(category, category),
                    value=", ".join((profile["reference_codes"] or {}).get(category) or [])).split(",") if c.strip()]
        values["reference_codes"] = codes
    if "initializers_survive_clear" in fields:
        values["initializers_survive_clear"] = st.segmented_control(
            cucumber_profile.LABELS["initializers_survive_clear"], list(cucumber_profile.SURVIVE_CLEAR),
            format_func=cucumber_profile.SURVIVE_CLEAR.get, default=profile["initializers_survive_clear"] or "",
            help="Réponse globale, appliquée aux données dont le statut est « inconnu ».") or ""
    if "server_initialized_data" in fields and profile["server_initialized_data"]:
        import pandas as pd
        initialized = pd.DataFrame(profile["server_initialized_data"])
        values["server_initialized_data"] = st.data_editor(
            initialized, hide_index=True, num_rows="fixed",
            column_order=("statut", "code", "entite", "classe", "depot", "mode", "certitude"),
            disabled=[c for c in initialized.columns if c != "statut"],
            column_config={"statut": st.column_config.SelectboxColumn(
                "Statut après un clear", options=list(cucumber_initializers.STATUSES),
                format_func=cucumber_initializers.STATUSES.get, required=True)},
            key=f"cucumber_initialized_{client}").to_dict("records")
    if "environment_checks" in fields:
        import pandas as pd
        checks = pd.DataFrame(profile["environment_checks"] or [], columns=["type", "entite", "code"])
        edited = st.data_editor(
            checks, hide_index=True, num_rows="dynamic",
            column_config={"type": st.column_config.SelectboxColumn(
                "Type", options=list(cucumber_environment.TYPES), format_func=cucumber_environment.TYPES.get,
                required=True), "entite": st.column_config.TextColumn("Entité"),
                "code": st.column_config.TextColumn("Code", required=True)},
            key=f"cucumber_env_checks_{client}")
        values["environment_checks"] = [{k: str(v or "").strip() for k, v in row.items()}
                                        for row in edited.to_dict("records")
                                        if row.get("type") and str(row.get("code") or "").strip()]
    if "job_roles" in fields:
        st.markdown(f"**{cucumber_profile.LABELS['job_roles']}**")
        st.caption("Nom du paramètre du job qui porte chaque rôle (détecté sur le job, vide : aucun). Les valeurs "
                   "des arguments ne sont jamais affichées ni enregistrées.")
        roles = profile.get("job_roles") or {}
        values["job_roles"] = {}
        with st.container(horizontal=True):
            for role, label in cucumber_job.ROLES.items():
                values["job_roles"][role] = st.text_input(role, value=roles.get(role, ""), help=label,
                                                          key=f"cucumber_job_role_{client}_{role}").strip()
    if "runner" in fields:
        values["runner"] = st.text_area(f"{cucumber_profile.LABELS['runner']} (JSON)",
                                        value=json.dumps(profile["runner"], ensure_ascii=False, indent=1), height=150)
    return values


def render_cucumber_profile(ctx: dict, profile_doc: dict, detection: dict, status: dict) -> None:
    """
    Profil client en lecture seule, replié : projet, racine des features, tag client, init, runner, versions. Un
    seul indicateur (vert : complet, orange : champs manquants, rouge : détection impossible). « Corriger » ouvre
    l'édition des seuls champs manquants (ou choisis comme faux) ; l'enregistrement relance la détection.
    """
    client = ctx["client"]
    profile = cucumber_profile.effective_profile(profile_doc)
    indicator = cucumber_detection.profile_indicator(detection, profile)
    missing = [cucumber_profile.LABELS[k] for k in indicator["manquants"]]
    title = {"vert": "🟢 Profil client — complet",
             "orange": f"🟠 Profil client — {len(missing)} champ(s) manquant(s) : {', '.join(missing)}",
             "rouge": f"🔴 Profil client — détection impossible : {indicator['cause']}",
             "attente": "⚪ Profil client — en attente de la première détection"}[indicator["couleur"]]
    with st.expander(title, expanded=False):
        runner = profile["runner"]
        st.markdown("\n".join([
            f"- **Projet** : {client.capitalize()} (dépôt `{client}-cucumber`)",
            f"- **Racine des features** : `{profile['features_root'] or '—'}`",
            f"- **Tag client** : `{profile['tag_client'] or '—'}`",
            f"- **Init** : {cucumber_detection.state_label(status)}"
            + (f" ({', '.join(f'`{p}`' for p in profile['init_features'][:3])})" if profile["init_features"] else ""),
            f"- **Runner** : " + (f"`{runner['classe']}`" + (" (surcouche du Standard)" if runner.get("surcouche")
                                                              else "") if runner.get("classe") else "—"),
            f"- **Versions** : bibliothèque de steps {profile['library_version'] or '—'}, serveur "
            f"{profile['server_version'] or '—'}"]))
        render_cucumber_findings(status)
        for warning in profile["avertissements"]:
            st.caption(f":orange[⚠️ {warning}]")
        if detection.get("date"):
            st.caption(f"Détecté le {detection['date'].replace('T', ' ')[:16]} (commits {detection.get('empreinte')}),"
                       f" contrôlé le {(detection.get('verifie_le') or '').replace('T', ' ')[:16]}.")
        if not profile_doc:
            return
        editing_key = f"cucumber_profile_edit_{client}"
        if st.button("Corriger", type="tertiary", icon=":material/edit:", key=f"cucumber_profile_fix_{client}"):
            st.session_state[editing_key] = not st.session_state.get(editing_key, False)
        if not st.session_state.get(editing_key):
            return
        depot = profile_doc.get("depot") or {}
        editable = [k for k in cucumber_profile.FIELDS if k not in depot
                    and k not in ("workarounds", "reponses", "modules", "modules_exclus")
                    and k not in cucumber_profile.COPIED_CONFIG_FIELDS]
        extra = st.multiselect("Autres champs faux à corriger", [k for k in editable if k not in indicator["manquants"]],
                               format_func=cucumber_profile.LABELS.get, key=f"cucumber_profile_extra_{client}")
        fields = [k for k in editable if k in indicator["manquants"] or k in extra]
        if not fields:
            st.caption("Aucun champ manquant : choisissez ci-dessus les champs à corriger.")
            return
        with st.form(f"cucumber_profile_{client}"):
            values = profile_field_inputs(client, fields, profile, profile_doc)
            if st.form_submit_button("Enregistrer et relancer la détection", icon=":material/save:"):
                if "runner" in values:
                    try:
                        values["runner"] = json.loads(values["runner"])
                    except ValueError:
                        st.error("Runner : JSON invalide, profil non enregistré.")
                        return
                # Saisie complète : champs non affichés repris du profil appliqué (la détection est filtrée)
                # (features et tags d'init d'avant le retrait des modules exclus : la saisie garde tout le client)
                current = {k: profile.get(f"{k}_tous", profile[k]) for k in editable + ["reponses"]}
                cucumber_profile.save_user_fields(client, {**current, **values})
                cucumber_detection.start(client, ctx["cmd"], force=True)
                st.session_state[editing_key] = False
                st.rerun()


def render_cucumber_health(ctx: dict) -> None:
    """Bilan de santé du dépôt client (compilation et dry-run : plusieurs minutes), à la demande, replié."""
    client, capture = ctx["client"], ctx["capture"]
    health_file = cucumber_checks.health_path(client) if client else ""
    health = ""
    if health_file and os.path.exists(health_file):
        with open(health_file, "r", encoding="utf-8", errors="replace") as f:
            health = f.read()
    drifted = "décalé de sa bibliothèque" in health or "⚠️ le client utilise la bibliothèque" in health
    verdict = cucumber_journey.health_verdict(client) if client else ""
    with st.expander(("⚠️ Projet client décalé de sa bibliothèque — " if drifted else "") + "Bilan de santé du dépôt "
                     "client" + (f" : {verdict} " + time.strftime("(%d/%m/%Y %H:%M)", time.localtime(
                         os.path.getmtime(health_file))) if health else " : non lancé"),
                     icon=":material/health_and_safety:"):
        if st.button("Lancer le bilan de santé", icon=":material/play_arrow:", disabled=not ctx["ready"],
                     help="Contrôle le dépôt <client>-cucumber tel quel : emplacement et casse du tag client de ses "
                          "features, fichiers de données manquants (le dépôt client n'a pas ceux du Standard à "
                          "l'exécution), puis compilation et dry-run de toutes ses features (steps non définis ou "
                          "ambigus). Plusieurs minutes. Aucun appel à Claude."):
            code = run_main_step(ctx["cmd"] + ["--health-only"], on_line=capture)
            if code == 0:
                st.success("Dépôt client sain.")
            elif code == 1:
                st.warning("Le dépôt client a des défauts : voir le rapport. Les échecs qu'ils provoquent à "
                           "l'exécution ne viendront pas des tests générés.", icon=":material/warning:")
            else:
                st.error("Le bilan de santé a échoué : voir le journal technique (en haut de l'onglet).")
            st.rerun()
        if health:
            st.markdown(health)


SIMPLE_PROJECT_KEYS = {"client_repo": "cs_repo", "client_name": "cs_client", "application": "cs_application",
                       "std_repo": "cs_std_repo", "source_schema": "cs_source_schema"}


def load_simple_project() -> None:
    """Client choisi dans l'onglet « Cucumber » : ses réglages enregistrés (mêmes que l'onglet avancé)."""
    choice = st.session_state.get("cs_project")
    settings = cucumber_detection.known_projects(cucumber_tools.CACHE_ROOT).get(choice) or {}
    if choice and choice != NEW_PROJECT:
        settings = {"client_name": choice, **{k: v for k, v in settings.items() if v}}
    for field, key in SIMPLE_PROJECT_KEYS.items():
        st.session_state[key] = settings.get(field) or (
            os.getenv("BITBUCKET_CUCUMBER_STD_REPO", "") if field == "std_repo" else "")


def render_lock_banner(client: str, show_lock: bool = True) -> None:
    """Génération en cours sur ce client (verrou de main.py) : toute autre génération sera refusée."""
    running = cucumber_lock.holder(client) if client and show_lock else {}
    if running:
        st.warning(f"Client {client} : {cucumber_lock.describe(running)}. Une autre génération sur ce client "
                   "sera refusée jusqu'à sa fin.", icon=":material/lock:")
    # Version du client changée : réglages reportés à revalider par un run d'init avant toute génération, ou écart
    revalidation = cucumber_incidents.pending(client) if client else {}
    if revalidation.get("statut") == "ecart":
        st.error("\n\n".join([cucumber_incidents.revalidation_line(revalidation)]
                             + [line.strip() for line in (revalidation.get("ecart") or [])[1:]]),
                 icon=":material/report:")
    elif revalidation:
        st.info(cucumber_incidents.revalidation_line(revalidation), icon=":material/published_with_changes:")


def simple_context() -> dict:
    """Contexte de l'onglet simplifié : client, dépôts, commande main.py (mêmes options que l'onglet avancé)."""
    value = lambda key: (st.session_state.get(key) or "").strip()  # noqa: E731
    repo, client = value("cs_repo"), value("cs_client").lower() or cucumber_tools.client_name_from_repo(value("cs_repo"))
    cmd = [sys.executable, MAIN_PY, "--step", "generate-cucumber-client", "--client-repo", repo,
           "--client-name", client, "--application", value("cs_application"),
           "--cucumber-std-repo", value("cs_std_repo"), *cucumber_modules.cli_args(client)]
    return {"client": client, "repo": repo, "std_repo": value("cs_std_repo"), "cmd": cmd,
            "ready": bool(repo and client), "capture": lambda line: None}


def simple_run(ctx: dict, step: str, extra: list) -> int:
    """Action d'une étape : main.py lancé, journal technique alimenté, état relu au passage suivant."""
    code = run_main_step(ctx["cmd"] + extra)
    st.session_state[f"cs_last_{step}"] = code
    st.rerun()
    return code


def render_simple_project(ctx: dict, step: dict) -> None:
    """Étape 1 : réglages du projet (repris de « Données du projet »), version du client, modules testés."""
    with st.expander("Détail : projet Bitbucket, nom, application, schéma client, Cucumber Standard",
                     expanded=not ctx["ready"]):
        st.text_input("Projet Bitbucket du client", key="cs_repo",
                      help="URL du projet Bitbucket (ex. https://git.kiscloud.io/projects/CLIENT).")
        col_name, col_app = st.columns(2)
        col_name.text_input("Nom du client", key="cs_client", help="Le dépôt de tests est <client>-cucumber.")
        col_app.text_input("Projet / Application Jira", key="cs_application",
                           disabled=not os.getenv("JIRA_APPLICATION_FIELD", "").strip())
        st.text_input("Schéma de la base du client", key="cs_source_schema",
                      help="Schéma de la base client (CLIENT_SOURCE_DB_*) recopié à l'étape 3.")
        st.text_input("Dépôt du Cucumber Standard", key="cs_std_repo")
        if st.button("Enregistrer le projet", icon=":material/save:", type="primary", key="cs_save",
                     disabled=not ctx["ready"]):
            cucumber_detection.save_project(ctx["client"], {
                "client_repo": ctx["repo"], "client_name": ctx["client"], "db_schema": "",
                "application": (st.session_state.get("cs_application") or "").strip(), "std_repo": ctx["std_repo"],
                "source_schema": (st.session_state.get("cs_source_schema") or "").strip()})
            st.toast("Projet enregistré.", icon=":material/check_circle:")
            st.rerun()
    if ctx["ready"]:
        render_client_version(ctx, "cs_")
        render_tested_modules(ctx, "cs_", simple=True)
        render_copied_config_option(ctx)


def render_copied_config_option(ctx: dict) -> None:
    """Option du profil client « Configuration copiée, sans purge » (désactivée par défaut, dépréciée : init standard
    par défaut, CLAUDE.md § 11) et son schéma de test."""
    client = ctx["client"]
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    enabled = cucumber_copied_config.active(profile)
    wanted = st.checkbox(cucumber_copied_config.LABEL, value=enabled, key=f"cs_copied_{client}",
                         help="Les tests tournent dans la configuration réelle du client, copiée de sa base dans le "
                              "schéma de test des runs Jenkins (étape 3) : aucun clear, aucune purge, aucune "
                              "initialisation globale.")
    if wanted:
        st.warning(cucumber_copied_config.WARNING, icon=":material/warning:")
        st.info(cucumber_copied_config.DEPRECATED, icon=":material/info:")
    schema = st.text_input("Schéma de test des runs (configuration copiée)",
                           value=profile.get(cucumber_copied_config.SCHEMA_FIELD) or "", key=f"cs_copied_schema_{client}",
                           disabled=not wanted,
                           placeholder=os.getenv("CUCUMBER_DB_SCHEMA", "") or "ex. cucumber_customer_1",
                           help="Schéma des runs Jenkins où la configuration est copiée puis restaurée avant chaque "
                                "run ; vide = CUCUMBER_DB_SCHEMA. Un run qui obtient un autre slot est arrêté.")
    if wanted != enabled or (wanted and schema.strip() != (profile.get(cucumber_copied_config.SCHEMA_FIELD) or "")):
        cucumber_copied_config.save_option(client, wanted, schema if wanted else "")
        st.rerun()


def render_simple_depot(ctx: dict, step: dict) -> None:
    """Étape 2 : dépôt <client>-cucumber (création, branche de la version, contenu minimal, compilation)."""
    detail = step["detail"]
    plan = detail.get("plan") or {}
    if plan.get("diff"):
        st.code(plan["diff"][:20000], language="diff")
    action = plan.get("action") or "verifier"
    labels = {"verifier": "Vérifier le dépôt", "creer": "Créer le dépôt", "branche": "Créer la branche de la version",
              "aligner": "Valider l'alignement (bibliothèque et runner)"}
    if st.button(labels.get(action, "Vérifier le dépôt"), type="primary", icon=":material/play_arrow:",
                 key=f"cs_depot_{ctx['client']}", disabled=step["etat"] == "bloquee"):
        simple_run(ctx, "depot", ["--simple-depot", action])
    if action != "verifier" and st.button("Revérifier", type="tertiary", key=f"cs_depot_check_{ctx['client']}"):
        simple_run(ctx, "depot", ["--simple-depot", "verifier"])


def render_simple_base(ctx: dict, step: dict) -> None:
    """Étape 3 (optionnelle) : recopie de la configuration du client dans le schéma des essais locaux (jamais un
    schéma du pool des runs Jenkins). En configuration copiée : copie de référence dans le schéma de test des runs."""
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(ctx["client"]))
    if cucumber_copied_config.active(profile):
        render_copied_reference(ctx, step, profile)
        return
    target = cucumber_env_diagnosis.local_schema(ctx["client"])
    connection = db_restore.connection("CUCUMBER_DB_", "DB_")
    source = (st.session_state.get("cs_source_schema") or "").strip()
    st.caption(f"Base modifiée : {connection['host']} / {connection['name'] or '?'} / schéma {target or '?'} "
               f"(essais locaux, CUCUMBER_LOCAL_SCHEMA). Source : schéma {source or '?'} de la base client. Les runs "
               f"Jenkins n'utilisent jamais ce schéma ; l'agent ne le lit que si vous le choisissez comme schéma du "
               f"projet.")
    confirm = st.text_input("Pour confirmer, tapez le nom du schéma recréé", key=f"cs_base_confirm_{ctx['client']}",
                            help="Le schéma est sauvegardé avant d'être supprimé puis recréé.")
    if st.button("Recopier la configuration du client (essais locaux)", icon=":material/database:",
                 key=f"cs_base_{ctx['client']}", disabled=not (target and source and confirm.strip() == target)
                 or step["etat"] == "bloquee"):
        code = run_main_step([sys.executable, MAIN_PY, "--step", "restore-config", "--client-name", ctx["client"],
                              "--source-schema", source, "--target-schema", target])
        entry = (db_restore.load_history(ctx["client"]) or [{}])[-1]
        state = cucumber_tools.load_state(ctx["client"])
        cucumber_simple.record_step(
            state, "base", "ok" if code == 0 else "echec",
            (f"Base modifiée : {connection['host']} / {connection['name']} / schéma {target}, recopié depuis "
             f"{source} ; sauvegarde : {os.path.basename(entry.get('sauvegarde') or '') or 'aucune'}. "
             if code == 0 else "Recopie en échec : ") + (entry.get("message") or interruption_cause(code)),
            {"sauvegarde": entry.get("sauvegarde", ""), "message": entry.get("message", "")})
        cucumber_tools.save_state(ctx["client"], state)
        st.rerun()
    render_backup_restore(ctx["client"], db_restore.load_history(ctx["client"]), "cs_restore")


def render_copied_reference(ctx: dict, step: dict, profile: dict) -> None:
    """Étape 3 en configuration copiée : base du client copiée dans le schéma de test des runs, puis référence."""
    client = ctx["client"]
    target = cucumber_copied_config.test_schema(profile)
    connection = db_restore.connection("CUCUMBER_DB_", "DB_")
    source = (st.session_state.get("cs_source_schema") or "").strip()
    reference = cucumber_copied_config.reference(profile)
    st.caption(f"Base modifiée : {connection['host']} / {connection['name'] or '?'} / schéma {target or '?'} (schéma "
               f"de test des runs). Source : schéma {source or '?'} de la base client, en lecture seule. Le schéma est "
               f"sauvegardé avant d'être remplacé ; un instantané « référence » est enregistré juste après la copie "
               f"et restauré avant chaque run de vérification.")
    if reference:
        st.markdown(f"**Copie de référence** : {reference.get('date', '?')[:16].replace('T', ' ')} — source "
                    f"{reference.get('source', '?')}, version {reference.get('version') or '?'}"
                    + (f" — **invalidée** : {reference['invalide']}" if reference.get("invalide") else ""))
        connections = cucumber_copied_config.connections_lines(reference.get("branchements") or [])
        if connections:
            st.warning("Branchements de la copie vers les services externes du client (adresses de production), à "
                       "neutraliser par l'init avant les tests :\n" + "\n".join(f"- {line}" for line in connections))
    confirm = st.text_input("Pour confirmer, tapez le nom du schéma remplacé", key=f"cs_copied_confirm_{client}")
    if st.button("Copier la configuration du client (référence des runs)", icon=":material/database:",
                 type="primary", key=f"cs_copied_base_{client}",
                 disabled=not (target and source and confirm.strip() == target) or step["etat"] == "bloquee"):
        code = run_main_step([sys.executable, MAIN_PY, "--step", "restore-config", "--client-name", client,
                              "--source-schema", source, "--target-schema", target, "--copied-reference"])
        entry = (db_restore.load_history(client) or [{}])[-1]
        state = cucumber_tools.load_state(client)
        cucumber_simple.record_step(
            state, "base", "ok" if code == 0 else "echec",
            (f"Configuration du client copiée dans {target} depuis {source}, copie de référence enregistrée ; "
             f"sauvegarde : {os.path.basename(entry.get('sauvegarde') or '') or 'aucune'}. "
             if code == 0 else "Copie en échec : ") + (entry.get("message") or interruption_cause(code)),
            {"sauvegarde": entry.get("sauvegarde", ""), "message": entry.get("message", ""),
             "reference": entry.get("reference", ""), "mode": cucumber_copied_config.MODE})
        cucumber_tools.save_state(client, state)
        st.rerun()
    render_backup_restore(client, db_restore.load_history(client), "cs_restore")


def render_simple_init(ctx: dict, step: dict) -> None:
    """
    Étape 4 : clear déduit des routes de l'application du client à sa version, init du Standard adaptée (ou init
    existante comparée), diff validé avant tout push, run Jenkins de l'init ; correction connue proposée sur échec.
    """
    plan = step["detail"].get("plan") or {}
    blocked = cucumber_env_diagnosis.blocked(ctx["client"])
    if blocked:
        # Init impossible : environnement corrompu — action humaine, l'init n'est plus relancée jusque-là
        st.error(f"**Init impossible : environnement** — {blocked.get('conclusion', '')}.\n\n"
                 + "\n".join(f"- {p}" for p in blocked.get("preuves") or [])
                 + f"\n\n**À faire** : {blocked.get('action', '')}", icon=":material/dangerous:")
        if st.button("Schéma réinitialisé ou restauré : débloquer l'init", icon=":material/lock_open:",
                     key=f"cs_init_unblock_{ctx['client']}",
                     help="À cliquer une fois le schéma réparé (la restauration de la sauvegarde par l'étape 3 "
                          "débloque d'elle-même). L'init pourra de nouveau être lancée."):
            user = (auth_tools.identity(st.user) or {}).get("nom", "") if auth_tools.enabled() else ""
            cucumber_env_diagnosis.unblock(ctx["client"], "réparation déclarée dans l'onglet Cucumber"
                                           + (f" par {user}" if user else ""))
            st.rerun()
        return
    if plan.get("diff"):
        st.code(plan["diff"][:20000], language="diff")
    action = plan.get("action") or "verifier"
    direct = os.getenv("CUCUMBER_VERSION_BRANCH_WRITE", "1").strip() != "0"
    where = "branche de la version" if direct else "branche de l'agent"
    labels = {"verifier": "Préparer et vérifier l'init", "appliquer": f"Valider l'init ({where})",
              "completer": f"Valider les compléments ({where})",
              "lancer": "Lancer l'init sur Jenkins", "corriger": "Valider la correction et relancer l'init"}
    if st.button("Générer et lancer l'init", type="primary", icon=":material/play_arrow:",
                 key=f"cs_init_auto_{ctx['client']}", disabled=step["etat"] == "bloquee",
                 help="Tout s'enchaîne : fichiers de l'init générés (init du Standard telle quelle quand elle suffit, "
                      "compléments du client à part), commités et poussés "
                      + ("directement sur la branche de la version (v1.3…)" if direct else "sur la branche de l'agent")
                      + ", puis init lancée sur Jenkins sur cette branche, cases du job réglées (Standard et INIT_<module> "
                        "pour l'init du Standard, dépôt client seul pour celle du client), corrections connues "
                        "appliquées jusqu'à une init verte. Jamais sur la branche d'intégration ni en forçant ; le diff "
                        "reste dans le journal et le patch."):
        simple_run(ctx, "init", ["--simple-init", "auto"])
    if action != "verifier" and st.button(labels.get(action, labels["verifier"]), type="secondary",
                                          key=f"cs_init_{ctx['client']}", disabled=step["etat"] == "bloquee",
                                          help="Étape par étape : seule l'action proposée est faite."):
        simple_run(ctx, "init", ["--simple-init", action])
    if action != "verifier" and st.button("Revérifier", type="tertiary", key=f"cs_init_check_{ctx['client']}"):
        simple_run(ctx, "init", ["--simple-init", "verifier"])
    patch = step["detail"].get("patch") or ""
    if patch and os.path.exists(patch):
        st.caption(f"À appliquer par vous sur {step['detail'].get('branche', 'la branche de la version')} "
                   f"(l'agent a poussé sur {step['detail'].get('branche_agent', 'sa branche')}) :")
        with open(patch, "rb") as f:
            st.download_button("Télécharger le patch de l'init", f.read(), file_name=os.path.basename(patch),
                               mime="text/x-diff", icon=":material/download:", key=f"cs_init_patch_{ctx['client']}")


def load_anticipation_result(client: str) -> dict:
    """Dernière analyse statique d'anticipation du client (anticipation.json), {} sinon."""
    try:
        with open(os.path.join(cucumber_tools.cache_dir(client), "anticipation.json"), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def render_anticipation(ctx: dict, result: dict, disabled: bool = False) -> None:
    """Analyse statique d'anticipation (Studio à la version testée) : résumé, anomalies, relance."""
    code, config = result.get("code") or {}, result.get("config") or {}
    anomalies = ([{**a, "source": "configuration"} for a in config.get("anomalies") or []]
                 + [{**a, "source": "Studio"} for a in result.get("anomalies") or []]
                 + [{**a, "source": "code du client"} for a in code.get("anomalies") or []])
    version = result.get("version") or {}
    title = ("Analyse d'anticipation : " + (f"{len(anomalies)} anomalie(s)" if result else "jamais lancée")
             + (f" ({result['date'][:16].replace('T', ' ')})" if result.get("date") else ""))
    with st.expander(title, icon=":material/troubleshoot:" if not anomalies else ":material/warning:",
                     expanded=bool(anomalies)):
        st.caption("Sans run ni appel à Claude, à la version testée (application, forks du client et Standard lus "
                   "dans son bundle.list ; processus Studio de la base des tests). Studio : variables passées en "
                   "entrée non déclarées par l'action ou le sous-processus appelé, composants absents, XML invalide. "
                   "Code du client (modules déployés) : appels au Standard absents de ses jars à la version, "
                   "énumérations, traductions et champs personnalisés non déclarés, traitements conditionnés au "
                   "niveau de log, adresses de services externes en dur. Configuration (copie de référence) : "
                   "branchements vers des services externes, paramètres, tâches planifiées, menus et énumérations "
                   "pointant vers des objets absents. Relancée d'elle-même avant chaque "
                   "génération si la version testée a changé.")
        if version:
            st.markdown(f"Version testée : application @ `{version.get('reference_client', '?')}`, Standard "
                        f"{version.get('standard') or '?'}, {len(version.get('forks') or {})} fork(s) du client — "
                        f"{result.get('controles', 0)} appel(s) contrôlé(s), "
                        f"{len(result.get('non_verifies') or {})} composant(s) non vérifié(s).")
        if anomalies:
            st.dataframe([{"Source": a["source"], "Classe": a["classe"], "Anomalie": a["anomalie"],
                           "Fichier": a["fichier"] + (f":{a['ligne']}" if a.get("ligne") else ""),
                           "Impact sur les tests": a["impact"], "Action": a["action"]} for a in anomalies],
                         hide_index=True)
        unverified = {**(result.get("non_verifies") or {}), **(code.get("non_verifies") or {}),
                      **(config.get("non_verifies") or {})}
        if unverified:
            st.caption(f"Non vérifiés ({len(unverified)}) : " + " ; ".join(
                f"{k} ({v})" for k, v in sorted(unverified.items())[:12]))
        if st.button("Lancer l'analyse" if not result else "Relancer l'analyse", icon=":material/refresh:",
                     key=f"cs_anticipation_{ctx['client']}", disabled=disabled):
            simple_run(ctx, "anticipation", ["--anticipation"])


def render_simple_tests(ctx: dict, step: dict) -> None:
    """Étape 5 : fonctionnalités choisies dans une liste simple, générées et vérifiées une par une."""
    inventory = cucumber_tools.load_inventory(ctx["client"])
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(ctx["client"]))
    features = cucumber_simple.feature_choices(inventory, profile,
                                               cucumber_coverage.load_ticket_links(ctx["client"]))
    if not features:
        st.caption("Les fonctionnalités du client apparaîtront ici après l'analyse du projet.")
        return
    anticipation = load_anticipation_result(ctx["client"])
    risky = anticipation.get("a_risque") or {}
    render_anticipation(ctx, anticipation, step["etat"] == "bloquee")
    chosen, coverage = render_coverage(ctx["client"], features, risky, step["etat"] == "bloquee")
    covered = {i for i, r in coverage.items() if r["etat"] == "couverte"}
    branch = ((cucumber_tools.load_state(ctx["client"]).get("simple") or {}).get("depot") or {}).get(
        "detail", {}).get("branche", "")
    if chosen and set(chosen) <= covered:
        st.info("Toutes les fonctionnalités cochées sont déjà couvertes : leur test vert ne sera pas relancé. "
                "Cochez « Nouvelle génération » pour les réécrire.", icon=":material/info:")
    renew = st.checkbox("Nouvelle génération (écrase les tests générés)", key=f"cs_renew_{ctx['client']}",
                        help="Repart de la branche de la version : les tests déjà générés, verts compris, sont "
                             "réécrits. Les leçons du client et l'historique des coûts sont conservés.")
    confirmed = renew and st.checkbox("Je confirme : les tests générés seront écrasés",
                                      key=f"cs_renew_ok_{ctx['client']}")
    cost = sum(cucumber_simple.spec_cost(ctx["client"], spec_id) for spec_id in chosen)
    if cost:
        st.caption(f"Déjà dépensé pour ces fonctionnalités : {cost:.2f} $. Générées une par une depuis la branche "
                   f"{branch or 'de la version'} ; un test existant est corrigé, jamais réécrit.")
    series = cucumber_une_par_une.running(ctx["client"])
    running = bool(cucumber_lock.holder(ctx["client"]) or series)
    if st.button(f"Générer et vérifier les tests ({len(chosen)})" if chosen else "Générer et vérifier les tests",
                 type="primary", icon=":material/play_arrow:",
                 help="Un run est déjà en cours (bandeau en haut de la page)." if running else
                 "Cochez d'abord les fonctionnalités à tester." if not chosen else None,
                 key=f"cs_tests_{ctx['client']}",
                 disabled=running or step["etat"] == "bloquee" or not chosen or not branch
                 or (renew and not confirmed)):
        labels = {f["id"]: f["libelle"] for f in features}
        lines = []
        for index, spec_id in enumerate(chosen):
            no_init = [] if cucumber_simple.init_enabled(
                cucumber_tools.load_state(ctx["client"]).get("simple") or {}) else ["--no-init"]
            current = cucumber_tools.load_state(ctx["client"])
            before = cucumber_simple.lots_signature(current, spec_id)
            title = f"{index + 1}/{len(chosen)} — {labels[spec_id]}"
            started = datetime.now()
            # Encadré visible sous le bouton : dernière ligne du journal en direct (un run dure plusieurs minutes,
            # parfois sans rien écrire pendant les analyses préalables)
            with st.status(f"En cours : {title}", expanded=True) as box:
                st.caption("Plusieurs minutes à plusieurs heures selon les runs Jenkins. Fermer la page "
                           "n'arrête pas la génération (« Travaux en cours »).")
                live = st.empty()

                def show(line: str) -> None:
                    text = line.strip().strip("=").strip()
                    if text:
                        minutes = int((datetime.now() - started).total_seconds() // 60)
                        live.markdown(f"`{minutes} min` — {text[:220]}")

                from_import = (coverage.get(spec_id) or {}).get("import")
                # Test vert pour son lot mais en échec au dernier run complet : corrigé depuis cet import
                mode = (["--complete", "--from-import", str(from_import)] if from_import and not (renew and confirmed)
                        else cucumber_simple.generation_mode(current, spec_id, renew and confirmed and not index))
                code = run_main_step(ctx["cmd"] + ["--cucumber-base-branch", branch, "--specifics", spec_id]
                                     + mode + no_init, on_line=show)
                box.update(label=f"Terminé : {title}" if code == 0 else f"Arrêté (code {code}) : {title}",
                           state="complete" if code == 0 else "error", expanded=False)
            after = cucumber_simple.lots_signature(cucumber_tools.load_state(ctx["client"]), spec_id)
            if code != 0 and (code in (2, 3) or after == before):
                # Arrêt avant le résultat (environnement, interruption, erreur) : jamais celui d'un run précédent
                why = ("la génération s'est arrêtée avant tout lot (problème d'environnement)" if code in (2, 3)
                       else f"exécution interrompue avant son résultat (code {code} ; arrêt, rechargement de la "
                            f"page ou erreur)")
                lines.append({"id": spec_id, "libelle": labels[spec_id], "vert": False,
                              "resultat": f"Non terminée : {why}. Voir le journal technique, puis relancer."})
                continue
            lines.append(cucumber_simple.group_result(cucumber_tools.load_state(ctx["client"]), spec_id,
                                                      labels[spec_id]))
        state = cucumber_tools.load_state(ctx["client"])
        previous = ((state.get("simple") or {}).get("tests") or {}).get("detail", {}).get("fonctionnalites") or []
        merged = cucumber_simple.merge_features(previous, lines)
        green = sum(1 for line in lines if line["vert"])
        cucumber_simple.record_step(
            state, "tests", "ok" if green == len(lines) else "echec",
            f"{green}/{len(lines)} fonctionnalité(s) verte(s) sur cette exécution.", {"fonctionnalites": merged})
        cucumber_tools.save_state(ctx["client"], state)
        # Message gardé pour le passage suivant : sans lui, un run où tout était déjà vert semble n'avoir rien fait
        st.session_state[f"cs_last_message_{ctx['client']}"] = (
            f"{green}/{len(lines)} fonctionnalité(s) verte(s). " + " ".join(
                f"{'✅' if line['vert'] else '⚠️'} {line['libelle']} : {line['resultat']}" for line in lines))
        st.rerun()
    render_task_by_task(ctx, chosen, step["etat"] == "bloquee" or not branch or renew, branch, series)


def render_task_by_task(ctx: dict, chosen: list, disabled: bool, branch: str, series: dict) -> None:
    """
    « Tester tâche par tâche » : les lignes cochées (un ticket peut regrouper beaucoup de tâches) découpées en
    tâches, chacune générée et vérifiée seule (un lot d'une tâche), risque élevé d'abord, dans un processus détaché
    (main.py --une-par-une) qui continue page fermée ; arrêt propre après la tâche en cours.
    """
    client = ctx["client"]
    if series:
        st.info(f"Tâche par tâche en cours : {cucumber_une_par_une.progress_line(series)}.",
                icon=":material/hourglass_top:")
        if cucumber_une_par_une.stop_requested(client):
            st.caption("Arrêt demandé : la série s'arrêtera après la tâche en cours.")
        elif st.button("Arrêter après la tâche en cours", icon=":material/stop_circle:", key=f"cs_series_stop_{client}"):
            cucumber_une_par_une.request_stop(client)
            st.rerun()
        return
    last = cucumber_une_par_une.load_progress(client)
    if last.get("fin") and last.get("resume"):
        st.caption(f"Dernière série tâche par tâche ({last['fin'][8:10]}/{last['fin'][5:7]}) : {last['resume']}")
    if not chosen:
        return
    ids = cucumber_une_par_une.split_ids(chosen)
    plan = cucumber_une_par_une.queue_for(client, ids)
    pending = cucumber_une_par_une.other_pending_lots(cucumber_tools.load_state(client), ids)
    count = len(plan["taches"])
    skipped = plan["ecartees"]
    st.caption(f"Tâche par tâche : {count} tâche(s) à tester une par une (un lot chacune, risque élevé d'abord)"
               + (f" · {len(skipped)} écartée(s)" if skipped else "") + ".")
    if skipped:
        with st.expander(f"Tâches écartées ({len(skipped)})"):
            for item in skipped:
                st.markdown(f"- **{item['tache']}** (`{item['id']}`) : {item['raison']}")
    if pending:
        st.warning(f"Lot(s) non terminé(s) d'autres tâches : {', '.join(map(str, pending))}. Chaque exécution les "
                   f"reprendrait aussi (quota consommé pour rien) : terminez-les ou excluez-les d'abord.",
                   icon=":material/warning:")
    running = bool(cucumber_lock.holder(client))
    if st.button(f"Tester tâche par tâche ({count})", icon=":material/format_list_numbered:",
                 key=f"cs_series_{client}", disabled=disabled or running or not count or bool(pending),
                 help="Un run est déjà en cours." if running else
                 "Décochez « Nouvelle génération » : la série reprend ou complète les tests existants." if disabled
                 else None):
        no_init = [] if cucumber_simple.init_enabled(cucumber_tools.load_state(client).get("simple") or {}) \
            else ["--no-init"]
        started = datetime.now()
        with st.status(f"Tâche par tâche : {count} tâche(s)", expanded=True) as box:
            st.caption("Plusieurs heures selon les runs Jenkins. Fermer la page n'arrête pas la série ; « Arrêter "
                       "après la tâche en cours » reste disponible ici.")
            live = st.empty()

            def show(line: str) -> None:
                text = line.strip().strip("=").strip()
                if text:
                    minutes = int((datetime.now() - started).total_seconds() // 60)
                    live.markdown(f"`{minutes} min` — {text[:220]}")

            code = run_main_step(ctx["cmd"] + ["--cucumber-base-branch", branch, "--specifics", ",".join(ids),
                                               "--une-par-une"] + no_init, on_line=show)
            box.update(label="Série terminée" if code == 0 else f"Série terminée avec des tâches à revoir (code {code})",
                       state="complete" if code == 0 else "error", expanded=False)
        summary = cucumber_une_par_une.load_progress(client).get("resume") or f"code {code}"
        st.session_state[f"cs_last_message_{client}"] = summary
        st.rerun()


def render_coverage(client: str, features: list, risky: dict, disabled: bool) -> tuple:
    """
    Vue de couverture de l'étape 5 : compteurs, barre de progression, filtre et tableau à cocher. Renvoie
    (identifiants cochés, {identifiant: ligne de couverture}) ; la sélection est gardée quand on change de filtre.
    """
    def short(text: str, size: int = 140) -> str:
        """Une phrase lisible dans le tableau : le détail technique complet reste dans le journal."""
        text = re.split(r" \(echoue :| — java\.| — Traceback", text, maxsplit=1)[0].strip()
        return text if len(text) <= size else text[:size].rsplit(" ", 1)[0] + "…"

    message = st.session_state.pop(f"cs_last_message_{client}", "")
    if message:
        st.success(f"Dernière exécution terminée — {message}", icon=":material/task_alt:")
    full_run = cucumber_simple.last_full_run(client)
    # États par tâche de la vue détaillée : vert au dernier run (tests existants compris), non testable, sans objet
    tasks = cucumber_simple.task_states(cucumber_coverage.coverage_rows(client, cucumber_tools.load_inventory(client)))
    rows = cucumber_simple.coverage_rows(cucumber_tools.load_state(client), features, full_run, tasks)
    counts = cucumber_simple.coverage_counts(rows)
    col_ok, col_fix, col_none = st.columns(3)
    col_ok.metric("✅ Couvertes", counts["couverte"])
    col_fix.metric("⚠️ À corriger", counts["a_corriger"], help="Un test existe mais il n'est pas vert.")
    col_none.metric("⭕ Non couvertes", counts["non_couverte"], help="Aucun test Cucumber pour l'instant.")
    share = counts["couverte"] / counts["total"] if counts["total"] else 0
    st.progress(share, text=f"{counts['couverte']} fonctionnalité(s) couverte(s) sur {counts['total']} "
                            f"({share:.0%})")
    if counts["sans_objet"] or counts["non_testable"]:
        st.caption(f"Hors du total : {counts['sans_objet']} sans objet, {counts['non_testable']} non testable(s) sur la "
                   f"version testée. Dans une fonctionnalité, les tâches non testables ou sans objet ne sont pas "
                   f"comptées ; une tâche verte au dernier run importé compte comme verte.")
    if full_run:
        st.caption(f"Tient compte du dernier run complet : [build {full_run['build']}]({full_run['url']}).")
        for cause in cucumber_simple.common_causes(full_run).values():
            st.warning(f"Run complet build {full_run['build']} : {cause['scenarios']} scénarios de "
                       f"{cause['fichiers']} features échouent sur la même cause (« {short(cause['step'])} » — "
                       f"{short(cause['message'])}). Cause commune (environnement ou paramétrage du run) : les fonctionnalités "
                       f"vérifiées vertes restent couvertes ; relancer un run complet une fois la cause levée.",
                       icon=":material/warning:")
    filters = {"Toutes": None, **{label: key for key, label in cucumber_simple.COVERAGE_STATES.items()}}
    chosen_filter = st.segmented_control("Afficher", list(filters), default="Toutes",
                                         key=f"cs_filter_{client}", label_visibility="collapsed") or "Toutes"
    visible = [r for r in rows if filters[chosen_filter] in (None, r["etat"])]
    selection = st.session_state.setdefault(f"cs_selection_{client}", set())
    selection &= {r["id"] for r in rows}
    by_id = {r["id"]: r for r in rows}
    if not visible:
        st.caption("Aucune fonctionnalité dans cette catégorie.")
        return [r["id"] for r in rows if r["id"] in selection], by_id
    table = [{"Tester": r["id"] in selection, "Statut": cucumber_simple.COVERAGE_STATES[r["etat"]],
              "Fonctionnalité": r["libelle"],
              "Résultat": short(("⚠ À risque : " + risky[r["id"]][0] + " — " if risky.get(r["id"]) else "")
                                + r["resultat"])}
             for r in visible]
    edited = st.data_editor(
        table, hide_index=True, width="stretch", disabled=["Statut", "Fonctionnalité", "Résultat"] if
        not disabled else True, key=f"cs_table_{client}_{chosen_filter}",
        column_config={
            "Tester": st.column_config.CheckboxColumn("Tester", width="small",
                                                      help="Cochez pour générer ou corriger le test."),
            "Statut": st.column_config.TextColumn("Statut", width="small"),
            "Fonctionnalité": st.column_config.TextColumn("Fonctionnalité", width="large"),
            "Résultat": st.column_config.TextColumn("Résultat", width="medium")})
    for row, line in zip(visible, edited):
        (selection.add if line["Tester"] else selection.discard)(row["id"])
    chosen = [r["id"] for r in rows if r["id"] in selection]
    st.caption(f"{len(chosen)} fonctionnalité(s) cochée(s)." if chosen else
               "Cochez les fonctionnalités à générer ou à corriger.")
    return chosen, by_id


def simple_feature_labels(client: str) -> dict:
    """{identifiant de spec: libellé de la fonctionnalité} des choix de l'étape 5 (un ticket = plusieurs specs)."""
    features = cucumber_simple.feature_choices(
        cucumber_tools.load_inventory(client),
        cucumber_profile.effective_profile(cucumber_profile.load_profile(client)),
        cucumber_coverage.load_ticket_links(client))
    return {i: f["libelle"] for f in features for i in f["id"].split(",")}


@st.fragment(run_every="15s")
def render_running_run(client: str) -> None:
    """
    Bandeau « run en cours » rafraîchi toutes les 15 s, y compris pour un run lancé depuis un autre onglet ou en
    ligne de commande (verrou de main.py). À la fin du run, la page entière se recharge (couverture à jour).
    """
    holder = cucumber_lock.holder(client) if client else {}
    seen = f"cs_running_{client}"
    if not holder:
        if st.session_state.pop(seen, False):
            st.rerun()
        return
    st.session_state[seen] = True
    task = next((t for t in taches.lister("cucumber") if t.get("statut") == "en_cours"
                 and t.get("cible") == client), {})
    run = cucumber_simple.running_run(holder, simple_feature_labels(client),
                                      taches.fin_du_journal(task, 30).splitlines() if task else [])
    st.info(f"**⏳ Un run est en cours depuis {run['duree']}** : {run['quoi']}"
            + (f"\n\nDernière étape : {run['etape']}" if run["etape"] else "")
            + "\n\nLe bouton « Générer » est désactivé jusqu'à sa fin ; la page se met à jour toute seule.",
            icon=":material/hourglass_top:")


SIMPLE_RENDERERS = {"projet":render_simple_project, "depot": render_simple_depot, "base": render_simple_base,
                    "init": render_simple_init, "tests": render_simple_tests}


def render_simple_cucumber() -> None:
    """Onglet « Cucumber » : 5 étapes, chacune avec un état, une action et un résultat court (détail replié)."""
    st.markdown("### Tests Cucumber d'un client")
    st.caption("Cinq étapes, l'une après l'autre : chacune se débloque quand la précédente est OK. L'onglet "
               "« Cucumber (avancé) » garde toutes les fonctions détaillées.")
    projects = cucumber_detection.known_projects(cucumber_tools.CACHE_ROOT)
    options = list(projects) + [NEW_PROJECT]
    if st.session_state.get("cs_project") not in options:
        st.session_state["cs_project"] = options[0]
        load_simple_project()
    st.selectbox("Client", options, key="cs_project", on_change=load_simple_project,
                 format_func=lambda k: "Nouveau client…" if k == NEW_PROJECT else k.capitalize())
    if "cs_repo" not in st.session_state:
        load_simple_project()
    ctx = simple_context()
    client = ctx["client"]
    render_running_run(client)
    render_lock_banner(client, show_lock=False)
    deduction = (client_version.saved(client).get("deduction") or {}) if client else {}
    records = (cucumber_tools.load_state(client).get("simple") or {}) if client else {}
    if client:
        # Projet neuf : init nécessaire ; données du client déjà présentes dans l'environnement : init facultative
        wanted = st.checkbox("Initialisation de l'environnement (projet neuf, sans données client)",
                             value=cucumber_simple.init_enabled(records), key=f"cs_init_option_{client}",
                             help="Décochée : les données du client sont déjà dans l'environnement des runs Jenkins "
                                  "(la copie de l'étape 3 ne va que dans le schéma des essais locaux) ; l'étape 4 "
                                  "devient facultative et l'étape 5 génère et vérifie les tests sans lancer l'init.")
        if wanted != cucumber_simple.init_enabled(records):
            state = cucumber_tools.load_state(client)
            state.setdefault("simple", {}).setdefault("options", {})["init"] = wanted
            cucumber_tools.save_state(client, state)
            records = state["simple"]
        if not cucumber_simple.init_enabled(records) and not cucumber_copied_config.active(
                cucumber_profile.effective_profile(cucumber_profile.load_profile(client))):
            # Environnement remonté à chaque run : les données lues en base ne sont pas garanties sans init
            warning = cucumber_simple.client_no_init_warning(client)
            if warning:
                st.warning(warning, icon=":material/warning:")
    project = cucumber_simple.project_step(deduction, ctx["ready"], cucumber_simple.missing_prerequisites())
    copied = {}
    if client:
        copied_profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
        if cucumber_copied_config.active(copied_profile):
            # Changement de version de l'application : copie de référence invalidée, nouvelle copie demandée
            cucumber_copied_config.invalidate_on_version_change(client, copied_profile)
            # Base source changée depuis la copie (modèle de données, déploiements Studio) : invalidée aussi
            cucumber_copied_config.check_source_version(client, copied_profile)
            copied_profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
            copied = {"actif": True, "probleme": cucumber_copied_config.reference_problem(copied_profile),
                      "auto": bool(cucumber_copied_config.recopy_source(copied_profile))}
    for step in cucumber_simple.states(project, records, copied):
        with st.container(border=True):
            st.markdown(f"{cucumber_simple.ICONS[step['etat']]} **{cucumber_simple.label(step, client)}**")
            if step["resultat"]:
                st.caption(step["resultat"])
            if step["etat"] == "bloquee" or (step["cle"] != "projet" and not client):
                continue
            SIMPLE_RENDERERS[step["cle"]](ctx, step)
            technical = cucumber_simple.detail_lines(step["detail"])
            if technical:
                with st.expander("Détail technique"):
                    for label, text, items in technical:
                        st.markdown(f"**{label}** : {text}")
                        if items:
                            st.code("\n".join(items), language=None)


def render_cucumber_java21(ctx: dict) -> None:
    """
    Migration Java 21 du projet de tests et contrôle de non-régression : environnements AVANT / APRÈS proposés
    (profil et historique Jenkins) puis confirmés par l'utilisateur, avant tout lancement.
    """
    client = ctx["client"]
    if not client:
        return
    report_path = os.path.join(cucumber_tools.cache_dir(client), "java21", cucumber_java21.REPORT_FILE)
    last = (cucumber_tools.load_state(client).get("java21") or [{}])[-1]
    title = "Migration Java 21 et contrôle de non-régression"
    if last.get("date"):
        title += f" : {last.get('verdict', {}).get('libelle') or 'arrêtée'} ({last['date'][:16].replace('T', ' ')})"
    with st.expander(title, icon=":material/upgrade:"):
        st.caption("Le pom.xml du projet de tests passe en Java 21 sur une branche dédiée (features, steps et données "
                   "intacts : tout autre changement arrête le contrôle), puis la suite active est comparée entre "
                   "l'application en Java 11 (AVANT) et en Java 21 (APRÈS). La branche n'est jamais fusionnée par "
                   "l'agent : sans régression, une PR est proposée pour validation humaine.")
        key = f"java21_{client}"
        profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
        if st.button("Proposer les valeurs d'environnement", icon=":material/history:", key=f"{key}_propose",
                     help="AVANT : composant et KIS du dernier build vert du client. APRÈS : version client choisie "
                          "(Données du projet), à défaut un build récent d'une autre version du composant."):
            job = cucumber_run.run_job(profile)
            info = cucumber_job.prepare(job, profile) if job else {"roles": {}}
            repo = f"{cucumber_tools.java_package_segment(client)}-cucumber"
            proposal = cucumber_java21.propose_environments(
                profile, jenkins_tools.recent_builds(job, 30) if job else [], info.get("roles") or {}, repo)
            for side in ("avant", "apres"):
                for role in cucumber_java21.ENV_ROLES:
                    st.session_state[f"{key}_{side}_{role}"] = proposal[side].get(role, "")
            st.session_state[f"{key}_sources"] = proposal["sources"]
            st.session_state[f"{key}_confirme"] = False
        sources = st.session_state.get(f"{key}_sources") or {}
        values = {}
        for side, label in (("avant", "AVANT — application en Java 11"), ("apres", "APRÈS — application en Java 21")):
            st.markdown(f"**{label}**" + (f" :gray[({sources[side]})]" if sources.get(side) else ""))
            with st.container(horizontal=True):
                values[side] = {role: st.text_input(
                    "Version du composant (COMPONENT_VERSION)" if role == "composant_version"
                    else "Version KIS (KIS_VERSION)", key=f"{key}_{side}_{role}").strip()
                    for role in cucumber_java21.ENV_ROLES}
        filled = all(values[s][r] for s in values for r in cucumber_java21.ENV_ROLES)
        confirmed = st.checkbox("Je confirme ces paramètres d'environnement", key=f"{key}_confirme",
                                disabled=not filled)
        if st.button("Migration Java 21 et contrôle de non-régression", icon=":material/play_arrow:",
                     type="primary", key=f"{key}_lancer", disabled=not (ctx["ready"] and filled and confirmed),
                     help="Compilation et dry-run en Java 21 (CUCUMBER_JAVA21_HOME), essai de compilation sur "
                          "Jenkins, run AVANT (référence récente réutilisée si elle existe), run APRÈS, relance des "
                          "écarts. Plusieurs runs complets : long. Aucun appel à Claude."):
            encode = lambda v: ";".join(f"{r}={v[r]}" for r in cucumber_java21.ENV_ROLES)  # noqa: E731
            code = run_main_step(ctx["cmd"] + ["--java21", "--java21-avant", encode(values["avant"]),
                                               "--java21-apres", encode(values["apres"])], on_line=ctx["capture"])
            if code == 0:
                st.success("Aucune régression détectée : PR proposée pour validation humaine (voir le rapport).")
            else:
                st.warning("Contrôle arrêté ou écarts détectés : voir le rapport ci-dessous.", icon=":material/warning:")
            st.rerun()
        if os.path.exists(report_path):
            with open(report_path, "r", encoding="utf-8", errors="replace") as f:
                st.markdown(f.read())


def render_init_patch(client: str) -> None:
    """Patch du lot d'initialisation (séparé des tests), téléchargeable."""
    init_patch = cucumber_tools.init_patch_path(client) if client else ""
    if not (init_patch and os.path.exists(init_patch)):
        return
    generated_at = time.strftime("%d/%m/%Y %H:%M", time.localtime(os.path.getmtime(init_patch)))
    with st.container(border=True):
        st.markdown(f"**:material/description: Patch d'initialisation** `{init_patch}` :gray[(généré le "
                    f"{generated_at})]")
        with open(init_patch, "rb") as f:
            st.download_button("Télécharger le patch d'initialisation", f.read(), file_name=os.path.basename(init_patch),
                               mime="text/x-diff", icon=":material/download:", key=f"cucumber_init_patch_{client}")


COVERAGE_COLUMNS = {
    "Générer": st.column_config.CheckboxColumn("Générer", width="small",
                                               help="Tâches à générer ensemble (testables, réponses données)"),
    "Tâche": st.column_config.TextColumn("Tâche", width="large"),
    "Risque": st.column_config.TextColumn("Risque", width="small", help="Risque métier proposé (module, type de "
                                                                        "règle), modifiable dans les détails"),
    "Réponses attendues": st.column_config.TextColumn("Réponses attendues", width="small"),
}
# États dont la tâche se génère
GENERABLE_STATES = ("non_couvert", "partiel", "a_confirmer")


def generable(row: dict) -> bool:
    """
    Tâche à générer : non couverte, partielle ou à confirmer, sans réponse attendue, et pas de relance inutile
    (dernier lot sans rien écrit, entrées inchangées).
    """
    return (row["etat"] in GENERABLE_STATES and not (row.get("evaluation") or {}).get("attendues")
            and not row.get("relance_inutile"))


def generate_tasks(ctx: dict, ids: list) -> None:
    """Génère les tests des tâches `ids` : ajoutées à la génération en cours, sinon première génération."""
    existing = bool(cucumber_tools.load_state(ctx["client"]).get("lots")) and os.path.isdir(
        cucumber_tools.worktree_dir(ctx["client"]))
    run_cucumber_generation(ctx, (["--complete"] if existing else []) + ["--specifics", ",".join(ids)])


def record_answer(client: str, row: dict, question: str, answer: str, key: str, status: str) -> None:
    """Enregistrement automatique d'une confirmation, correction ou réponse : profil client, connaissances partagées."""
    if not (answer or "").strip():
        return
    cucumber_testability.save_answer(client, question, answer, row["id"], key=key, status=status)
    if knowledge_tools.enabled():
        knowledge_tools.publish_knowledge(f"- {question} → {answer.strip()}", client.upper(), "cucumber-reponses",
                                          f"Réponse de l'utilisateur ({row['titre']})", client=client,
                                          tags=["cucumber"])


def render_proposal(client: str, row: dict, proposal: dict) -> None:
    """Réponse proposée avec sa source : « Confirmer » / « Corriger » (champ de saisie seulement après « Corriger »)."""
    values = ", ".join(proposal["valeurs"])
    question = f"{proposal['libelle']} : {values}"
    editing = f"cucumber_fix_{client}_{row['id']}_{proposal['cle']}"
    answer = proposal.get("reponse") or {}
    st.markdown(f"**Réponse proposée** — {proposal['libelle']} : `{values}`")
    st.caption(f"Source : {proposal['source']}")
    if answer and not st.session_state.get(editing):
        st.caption(f":green[:material/check_circle: {'Confirmée' if answer.get('statut') == 'confirmee' else 'Corrigée'}"
                   f" : {answer['reponse']}]")
    if st.session_state.get(editing):
        def save_correction() -> None:
            record_answer(client, row, question, st.session_state[f"{editing}_texte"], proposal["cle"], "corrigee")
            st.session_state[editing] = False
        st.text_input("Valeur correcte", value=(answer or {}).get("reponse") or values, key=f"{editing}_texte",
                      on_change=save_correction, help="Enregistrée dès la validation (Entrée).")
        return
    with st.container(horizontal=True):
        if not answer:
            st.button("Confirmer", icon=":material/check:", key=f"{editing}_ok", on_click=record_answer,
                      args=(client, row, question, values, proposal["cle"], "confirmee"))
        st.button("Corriger", icon=":material/edit:", type="tertiary", key=f"{editing}_edit",
                  on_click=lambda: st.session_state.update({editing: True}))


def render_question(client: str, row: dict, question: dict) -> None:
    """Question précise sans réponse proposée : champ de saisie, enregistré dès la validation."""
    key = f"cucumber_answer_{client}_{row['id']}_{question['cle']}"
    st.markdown(f"**À renseigner** — {question['texte']}")
    if question.get("candidats"):
        st.caption("Candidats proches trouvés : " + ", ".join(f"`{c}`" for c in question["candidats"]))
    answer = question.get("reponse") or {}

    def save() -> None:
        record_answer(client, row, question["texte"], st.session_state[key], question["cle"], "saisie")
    st.text_input("Réponse", value=answer.get("reponse", ""), key=key, on_change=save, label_visibility="collapsed",
                  placeholder="Valeur à utiliser, ou « créer dans le test »", help="Enregistrée dès la validation (Entrée).")


def render_card_details(ctx: dict, row: dict) -> None:
    """Volet « Détails » : identifiant, raison et recherches, facteurs détectés, risque, Studio, scénarios, documents."""
    client, evaluation = ctx["client"], row.get("evaluation") or {}
    st.caption(f"Identifiant : {row['id']} · {row['tache']} · point d'entrée : {row['point_entree']}"
               + (f" · tickets : {', '.join(row['tickets'])}" if row["tickets"] else ""))
    for link in row.get("tickets_verifies") or []:
        st.caption(f"Ticket lié (vérifié) : {link['cle']} — {link['titre']} ({link['preuve']})")
    if row.get("chaine"):
        st.caption(f"Couverture indirecte : {' → '.join(row['chaine'])} · {row['cause']}")
    if evaluation.get("raison"):
        st.caption(f"Raison technique de l'agent : {evaluation['raison']}")
    for search in evaluation.get("recherches") or []:
        st.caption(f"- {dict(cucumber_testability.SOURCES).get(search.get('source'), search.get('source'))} : "
                   f"« {search.get('cherche', '')} » → {search.get('trouve') or 'rien'}")
    for value, places in (evaluation.get("trouvees") or {}).items():
        st.caption(f"- {value} trouvé : {cucumber_testability.source_line(places)}")
    for rejection in evaluation.get("rejets") or []:
        st.caption(f":orange[Contrôle : {rejection}]")
    st.markdown("**Facteurs de testabilité** (détectés)\n" + "\n".join(
        f"- {cucumber_coverage.CRITERIA[k].capitalize()} : **{answer}** — {proof or '—'}"
        for k, (answer, proof) in row["criteres"].items()))

    def save_risk() -> None:
        risk = st.session_state.get(f"cucumber_risk_{client}_{row['id']}")
        previous = cucumber_coverage.load_overrides(client).get(row["id"], {})
        cucumber_coverage.save_override(client, row["id"], {
            **previous, "risque": risk if risk and risk != row["risque_propose"] else ""})
    st.segmented_control(f"Risque métier (proposé : {row['risque_propose']})", cucumber_coverage.RISKS,
                         default=row["risque"], key=f"cucumber_risk_{client}_{row['id']}", on_change=save_risk)
    if row["studio_a_calculer"]:
        st.caption("Personnalisation Studio : ses comportements à couvrir seront listés à la prochaine analyse "
                   "du projet.")
    elif row["studio_total"]:
        st.markdown(f"**Comportements Studio à couvrir** : {cucumber_studio.counts_line(row['studio_total'])}\n"
                    + "\n".join(f"- {cucumber_studio.behaviour_line(b)}" for b in row["studio"]))
    if row["scenarios"]:
        st.dataframe([{"Scénario": s["id"].split("::", 1)[-1], "Feature": s["id"].split("::", 1)[0],
                       "État": cucumber_coverage.STATES[s["etat"]][1] + " " + cucumber_coverage.STATES[s["etat"]][0]
                       + (" (faible)" if s["faible"] else ""),
                       "Cause": s["cause"], "Dernière exécution": s["derniere"],
                       "Audit": cucumber_audit.VERDICTS.get(s.get("audit"), "—"),
                       "Constats de l'audit": " ; ".join(s.get("audit_motifs") or [])} for s in row["scenarios"]],
                     hide_index=True, width="stretch")
    if row["constats"]:
        st.markdown("**Défauts et constats de l'agent**\n" + "\n".join(
            f"- {cucumber_tools.constat_line(c)}" for c in row["constats"]))
    render_coverage_knowledge(client, row)


def render_modifications(client: str, spec_id: str, place: str, extra=None) -> None:
    """
    « Voir les modifications » et « Télécharger » pour une fonctionnalité dont le test est écrit, sur une rangée
    (`extra` : bouton ajouté à la rangée), puis les modifications sur toute la largeur, en dessous.
    """
    state = cucumber_tools.load_state(client)
    mods = cucumber_results.modifications(state, spec_id, cucumber_tools.worktree_dir(client))
    if not mods["diff"]:
        with st.container(horizontal=True, vertical_alignment="center"):
            st.caption("Modifications non disponibles : l'espace de travail de l'agent a été vidé depuis.")
            if extra:
                extra()
        return
    with st.container(horizontal=True, vertical_alignment="center"):
        show = st.toggle("Voir les modifications", key=f"cucumber_voir_{place}_{client}_{spec_id}")
        st.download_button("Télécharger", mods["diff"], icon=":material/download:", mime="text/x-diff",
                           file_name=f"{client}-{spec_id}-modifications.diff",
                           key=f"cucumber_telecharger_{place}_{client}_{spec_id}")
        st.caption(f"{len(mods['fichiers'])} fichier(s)"
                   + (" — écrits en même temps que d'autres fonctionnalités" if mods["partage"] else ""))
        if extra:
            extra()
    if show:
        lines = mods["diff"].splitlines()
        st.code("\n".join(lines[:600]) + (f"\n… {len(lines) - 600} ligne(s) de plus dans le fichier téléchargeable"
                                          if len(lines) > 600 else ""), language="diff")


def render_generation_result(ctx: dict, row: dict) -> None:
    """Résultat de la dernière écriture de la fonctionnalité, en une phrase, et ses modifications."""
    client, generation = ctx["client"], row.get("generation") or {}
    if not generation:
        return
    kind, date = generation.get("type", ""), (generation.get("date") or "").replace("T", " ")[:16]
    label = cucumber_results.KINDS.get(kind, kind)
    if kind == "interrompue":
        st.warning(f"**{label}** ({date}) : {generation.get('message', '')}"
                   + (f" Que faire : {generation['action']}." if generation.get("action") else "")
                   + " L'état de la fonctionnalité n'a pas changé.", icon=":material/block:")
        return
    st.markdown(f"**{cucumber_results.ICONS.get(kind, '')} {label}** :gray[({date})] — {generation.get('message', '')}")
    if generation.get("couvert_par") and row["etat"] != "en_attente":
        st.button("Ouvrir la fonctionnalité qui la couvre", icon=":material/arrow_forward:", type="tertiary",
                  key=f"cucumber_result_open_{client}_{row['id']}", on_click=st.session_state.update,
                  kwargs={f"cucumber_card_{client}": generation["couvert_par"]})
    if kind == "test_ecrit":
        render_modifications(client, row["id"], "detail")


def blocked_repositories(client_root: str) -> list:
    """Dépôts locaux bloqués (fusion inachevée, branche non suivie, retard) : contrôle git rapide, sans Maven."""
    if not client_root or not os.path.isdir(client_root):
        return []
    cache = st.session_state.setdefault("cucumber_blocked_cache", {})
    cached = cache.get(client_root)
    if cached and time.time() - cached[0] < 120:
        return cached[1]
    problems = cucumber_preflight.check(client_root, "", "", cucumber_tools.outside_inventory)
    cache[client_root] = (time.time(), problems)
    return problems


def render_todo_banner(ctx: dict, rows: list, links: dict, init_status: dict, detected: dict) -> None:
    """
    Bandeau « À faire », seulement s'il y a quelque chose à faire : une phrase et un bouton par problème (dépôt
    bloqué, analyse en échec, données de test incomplètes, réponses attendues, tests existants non reliés, décisions,
    anciens tests sans le tag du client).
    """
    client = ctx["client"]
    state = cucumber_tools.load_state(client)
    inventory_root = cucumber_tools.load_inventory(client).get("depot_client", "")
    items = []
    for problem in blocked_repositories(inventory_root):
        what, _, action = problem.partition(". Action : ")
        items.append(("repo", f"Un dépôt local est bloqué — {what}.", action))
    if detected.get("statut") == "erreur":
        items.append(("analyse", "L'analyse automatique du projet a échoué.", detected.get("cause", "")))
    init_lot = cucumber_detection.init_lot(init_status)
    if init_lot:
        prepared = cucumber_tools.load_state(client).get("preparation") or {}
        items.append(("init", "Les données de test du projet sont " + ("absentes." if init_lot["mode"] == "init" else
                                                                        "incomplètes.")
                      + (f" Préparation faite le {prepared['date'][:16].replace('T', ' à ')} : voir « Résultats »."
                         if prepared.get("ok") and prepared.get("patch") else ""), init_lot))
    answers = sum(1 for r in rows if cucumber_coverage.in_filter(r, "reponses"))
    if answers:
        items.append(("reponses", f"{answers} fonctionnalité{'s' if answers > 1 else ''} attend"
                                  f"{'ent' if answers > 1 else ''} une réponse pour que son test soit écrit.", None))
    unlinked = len((links or {}).get("non_rattachees") or [])
    if unlinked:
        items.append(("relier", f"{unlinked} test{'s' if unlinked > 1 else ''} existant{'s' if unlinked > 1 else ''} "
                                f"ne {'sont' if unlinked > 1 else 'est'} relié{'s' if unlinked > 1 else ''} à aucune "
                                f"fonctionnalité.", None))
    numero, analysis = latest_import_analysis(client)
    # Corrections déjà lancées pour cet import : plus proposées (un nouvel import dira si elles ont suffi)
    launched = {str(lot.get("import")) for lot in state.get("lots") or [] if lot.get("type") == "correction"}
    fixable = 0 if str(numero) in launched else sum(len(p["scenarios"]) for p in analysis.get("propositions") or [])
    if fixable and not analysis.get("non_analyse"):
        items.append(("corriger", f"{fixable} test{'s' if fixable > 1 else ''} en échec au dernier résultat "
                                  f"importé {'peuvent' if fixable > 1 else 'peut'} être corrigé{'s' if fixable > 1 else ''}"
                                  f" automatiquement.", (numero, [p["spec"] for p in analysis["propositions"]])))
    decisions = len(cucumber_decisions.pending(client))
    if decisions:
        items.append(("decider", f"{decisions} décision{'s' if decisions > 1 else ''} attend"
                                 f"{'ent' if decisions > 1 else ''} ton avis.", None))
    retroactive = len((state.get("selection") or {}).get("retroactif") or [])
    if retroactive:
        items.append(("tag", f"{retroactive} ancien{'s' if retroactive > 1 else ''} test{'s' if retroactive > 1 else ''}"
                             f" ne porte{'nt' if retroactive > 1 else ''} pas le tag du client : un job filtré sur ce "
                             f"tag ne les exécuterait pas.", None))
    if not items:
        return
    with st.container(border=True):
        st.markdown(":material/notification_important: **À faire**")
        for index, (kind, text, extra) in enumerate(items):
            with st.container(horizontal=True, vertical_alignment="center"):
                st.markdown(f":orange[⚠] {text}")
                if kind in ("repo", "analyse"):
                    with st.popover("Voir comment le débloquer" if kind == "repo" else "Voir le détail"):
                        st.markdown(extra or "Cause inconnue.")
                elif kind == "init":
                    st.button("Les préparer", key=f"cucumber_todo_init_{client}", disabled=not ctx["ready"],
                              on_click=st.session_state.update, kwargs={f"cucumber_init_demande_{client}": True})
                elif kind == "reponses":
                    st.button("Répondre", key=f"cucumber_todo_reponses_{client}", on_click=st.session_state.update,
                              kwargs={f"cucumber_filtre_{client}": "reponses"})
                elif kind == "relier":
                    with st.popover("Les relier"):
                        render_unlinked_tests(ctx, rows, links)
                elif kind == "corriger":
                    if st.button("Corriger", type="primary", key=f"cucumber_todo_corriger_{client}",
                                 disabled=not ctx["ready"]):
                        run_cucumber_generation(ctx, ["--complete", "--from-import", str(extra[0])], extra[1])
                elif kind == "decider":
                    # Décisions : dans le mode expert (corrections), ouvert par ce bouton
                    st.button("Décider", key=f"cucumber_todo_decider_{client}", on_click=st.session_state.update,
                              kwargs={f"cucumber_section_expert_{client}": True})
                elif kind == "tag":
                    if st.button("Corriger automatiquement", key=f"cucumber_todo_tag_{client}",
                                 disabled=not ctx["ready"]):
                        code = run_main_step(ctx["cmd"] + ["--fix-client-tags"])
                        (st.success if code == 0 else st.error)(
                            "Tag du client ajouté aux anciens tests." if code == 0 else
                            f"Correction incomplète : {interruption_cause(code)}.")
    # Préparation demandée : lancée sous le bandeau (pleine largeur), son résultat reste affiché dans « Résultats »
    init_item = [extra for kind, _, extra in items if kind == "init"]
    if st.session_state.pop(f"cucumber_init_demande_{client}", False) and init_item and ctx["ready"]:
        run_cucumber_init_lot(ctx, init_item[0])


def render_simple_import(client: str, place: str = "simple") -> None:
    """Import d'un résultat Jenkins (console, rapport JSON ou URL du build), sans le détail de l'analyse."""
    with st.form(f"cucumber_{place}_import_{client}", border=False):
        uploaded = st.file_uploader("Fichiers du résultat Jenkins (console, rapport JSON, journaux)",
                                    accept_multiple_files=True, type=["txt", "log", "json", "csv"],
                                    help="Les mots de passe et jetons sont masqués avant tout enregistrement.")
        build_url = st.text_input("Ou adresse du build Jenkins", placeholder="https://jenkins/job/…/123/")
        submitted = st.form_submit_button("Importer", icon=":material/upload_file:", type="primary")
    if not submitted:
        return
    files = {f.name: f.getvalue() for f in uploaded or []}
    if build_url.strip():
        files.update(cucumber_import.build_files(build_url.strip()))
    imported = cucumber_import.import_files(client, files, build_url.strip())
    if not imported["numero"]:
        st.session_state[f"cucumber_import_message_{client}"] = (
            "Rien de nouveau à importer : ces fichiers ont déjà été importés ou ne contiennent pas de résultat.")
        st.rerun()
    state = cucumber_tools.load_state(client)
    analysis = cucumber_import.analyse(client, imported["numero"], state, cucumber_tools.worktree_dir(client))
    bilan = cucumber_bilan.after_import(client, analysis, state, cucumber_tools.worktree_dir(client))
    # Bilan du run déposé dans le répertoire de connaissances partagé (comme depuis le mode expert)
    if bilan:
        cucumber_bilan.share_bilan(client, bilan)
    failures = sum(len(g["scenarios"]) for g in analysis.get("groupes") or [])
    fixable = sum(len(p["scenarios"]) for p in analysis.get("propositions") or [])
    st.session_state[f"cucumber_import_message_{client}"] = (
        f"Résultat non exploitable : {analysis['non_analyse']}" if analysis.get("non_analyse") else
        "Résultat importé : l'initialisation est en échec — le bouton « Lancer » la corrige."
        if analysis.get("init_en_echec") else
        f"Résultat importé : {analysis.get('tests', 0)} test(s), {failures} en échec"
        + (f" ; {fixable} peut être corrigé automatiquement (bouton « Lancer »)." if fixable else "."))
    st.rerun()


def render_zone_status(ctx: dict, rows: list) -> None:
    """Zone « Où en est-on » : résumé en 2 ou 3 phrases, nombres cliquables, un bouton « Importer un résultat Jenkins »."""
    client = ctx["client"]
    run = cucumber_coverage.last_run(client)
    st.markdown("#### Où en est-on")
    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        for text, key in cucumber_coverage.status_sentences(rows, run):
            if key:
                st.button(text, type="tertiary", key=f"cucumber_filtre_{key}_{client}",
                          on_click=st.session_state.update, kwargs={f"cucumber_filtre_{client}": key},
                          help="Afficher ces fonctionnalités dans la liste")
            else:
                st.markdown(f"**{text}**")
    message = st.session_state.pop(f"cucumber_import_message_{client}", "")
    if message:
        st.info(message, icon=":material/info:")
    with st.popover("Importer un résultat Jenkins", icon=":material/upload_file:"):
        render_simple_import(client)


def render_task_row(client: str, row: dict) -> None:
    """Une ligne de la liste : case à cocher, module, titre (ouvre le détail), état en un ou deux mots."""
    cols = st.columns([0.5, 1.4, 6, 2.6], vertical_alignment="center")
    cols[0].checkbox("Choisir", key=f"cucumber_pick_{client}_{row['id']}", label_visibility="collapsed")
    cols[1].caption(row["module"] or "—")
    cols[2].button(row["titre"], type="tertiary", key=f"cucumber_open_{client}_{row['id']}",
                   on_click=st.session_state.update, kwargs={f"cucumber_card_{client}": row["id"],
                                                             f"cucumber_card_origine_{client}": "liste"})
    cols[3].markdown(cucumber_coverage.short_state(row))


def render_zone_tasks(ctx: dict, rows: list) -> None:
    """
    Zone « À tester » : une ligne par fonctionnalité (module, titre métier, état), filtres module et recherche,
    cases à cocher et un seul bouton « Écrire les tests de la sélection » ; un clic sur un titre ouvre son détail.
    """
    client = ctx["client"]
    st.markdown("#### À tester")
    active = st.session_state.get(f"cucumber_filtre_{client}")
    with st.container(horizontal=True, vertical_alignment="bottom"):
        module = st.selectbox("Module", ["Tous"] + sorted({r["module"] for r in rows if r["module"]}),
                              key=f"cucumber_module_{client}")
        search = st.text_input("Recherche", key=f"cucumber_recherche_{client}",
                               placeholder="Mot du titre ou ticket").strip().casefold()
        if active:
            st.button(f"Fonctionnalités qui {cucumber_coverage.FILTERS[active]} — afficher tout", type="tertiary",
                      icon=":material/filter_alt_off:", key=f"cucumber_filtre_off_{client}",
                      on_click=st.session_state.pop, args=(f"cucumber_filtre_{client}", None))
    shown = [r for r in rows if (not active or cucumber_coverage.in_filter(r, active))
             and (module == "Tous" or r["module"] == module)
             and (not search or search in (r["titre"] + " " + " ".join(r["tickets"])).casefold())]
    shown.sort(key=lambda r: (r["module"], r["titre"].casefold()))
    page_size = 25
    pages = max(1, -(-len(shown) // page_size))
    page = st.session_state.get(f"cucumber_page_{client}", 1)
    page = min(max(1, page), pages)
    with st.container(border=True):
        if not shown:
            st.caption("Aucune fonctionnalité ne correspond.")
        for row in shown[(page - 1) * page_size:page * page_size]:
            render_task_row(client, row)
    if pages > 1:
        st.segmented_control("Page", list(range(1, pages + 1)), default=page, key=f"cucumber_page_{client}",
                             label_visibility="collapsed")
    by_id = {r["id"]: r for r in rows}
    picked = [r["id"] for r in rows if st.session_state.get(f"cucumber_pick_{client}_{r['id']}")]
    wanted, substitutions = cucumber_coverage.substitute_dependents(rows, picked)
    ready_ids = [i for i in wanted if i in by_id and generable(by_id[i])]
    with st.container(horizontal=True, vertical_alignment="center"):
        clicked = st.button(f"Écrire les tests de la sélection ({len(ready_ids)})", type="primary",
                            icon=":material/edit_note:", disabled=not (ctx["ready"] and ready_ids),
                            key=f"cucumber_ecrire_{client}")
        notes = [f"« {by_id[d]['titre']} » est couverte par « {by_id[t]['titre']} » : c'est son test qui sera écrit."
                 for d, t in substitutions if d in by_id and t in by_id]
        skipped = len(wanted) - len(ready_ids)
        if skipped:
            notes.append(f"{skipped} fonctionnalité(s) choisie(s) laissée(s) de côté : déjà testée(s), réponse "
                         f"attendue, bloquée(s) ou sans objet.")
        if notes:
            st.caption(" ".join(notes))
    if clicked:
        generate_tasks(ctx, ready_ids)
        for spec_id in picked:
            st.session_state.pop(f"cucumber_pick_{client}_{spec_id}", None)
    opened = st.session_state.get(f"cucumber_card_{client}")
    from_results = st.session_state.get(f"cucumber_card_origine_{client}") == "resultats" and opened in (
        cucumber_tools.load_state(client).get("generations") or {})
    if opened in by_id and not from_results:
        render_task_card(ctx, by_id[opened])
        st.button("Fermer le détail", type="tertiary", icon=":material/close:", key=f"cucumber_close_{client}",
                  on_click=st.session_state.pop, args=(f"cucumber_card_{client}", None))


def render_preparation_result(client: str, preparation: dict) -> None:
    """Résultat de la dernière préparation des données de test : phrase, points restants, modifications, patch."""
    if not preparation:
        return
    with st.container(border=True):
        date = preparation.get("date", "")[:16].replace("T", " à ")
        st.markdown(f"**Préparation des données de test** ({date}) — {'✅' if preparation.get('ok') else '⛔'} "
                    f"{preparation.get('message', '')}")
        for path in preparation.get("fichiers") or []:
            st.caption(f"📄 `{path}`")
        remaining = preparation.get("restantes") or []
        if remaining:
            st.markdown(f"**{len(remaining)} point(s) non fait(s), à traiter à la main :**")
            st.markdown("\n".join(f"- {r}" for r in remaining))
        patch = preparation.get("patch") or ""
        if patch and os.path.exists(patch):
            text = open(patch, encoding="utf-8", errors="replace").read()
            with st.container(horizontal=True):
                show = st.toggle("Voir les modifications", key=f"cucumber_preparation_diff_{client}")
                st.download_button("Télécharger le patch", text, file_name=os.path.basename(patch),
                                   icon=":material/download:", key=f"cucumber_preparation_patch_{client}")
            if show:
                st.code(text, language="diff")


def render_zone_results(ctx: dict, rows: list) -> None:
    """
    Zone « Résultats » : une ligne par fonctionnalité traitée (la plus récente en tête), avec son résultat (test
    écrit, pas de test et pourquoi, en attente d'écriture, interrompu et que faire) et ses actions.
    """
    client = ctx["client"]
    state = cucumber_tools.load_state(client)
    generations = state.get("generations") or {}
    by_id = {r["id"]: r for r in rows}
    waiting = [i for lot in cucumber_tools.pending_lots(state) for i in lot["ids"]
               if (generations.get(i) or {}).get("type") != "interrompue"]
    st.markdown("#### Résultats")
    render_preparation_result(client, state.get("preparation") or {})
    if not generations and not waiting and not state.get("preparation"):
        st.caption("Aucune fonctionnalité traitée pour l'instant : cochez-en dans la liste et écrivez leurs tests.")
        return
    for spec_id in waiting:
        with st.container(border=True):
            st.markdown(f"**{(by_id.get(spec_id) or {}).get('titre', spec_id)}** — ⏳ En attente d'écriture")
    ordered = sorted(generations.items(), key=lambda item: item[1].get("date", ""), reverse=True)
    show_all = st.session_state.get(f"cucumber_resultats_tout_{client}")
    for spec_id, generation in ordered if show_all else ordered[:15]:
        kind = generation.get("type", "")
        with st.container(border=True):
            title = (by_id.get(spec_id) or {}).get("titre", spec_id)
            text = f"**{title}** — {cucumber_results.ICONS.get(kind, '')} {cucumber_results.KINDS.get(kind, kind)}"
            text += f" : {generation.get('message', '')}" if generation.get("message") else ""
            if kind == "interrompue" and generation.get("action"):
                text += f" Que faire : {generation['action']}."
            st.markdown(text)

            def open_button(spec_id=spec_id):
                st.button("Ouvrir", icon=":material/open_in_new:", type="tertiary",
                          key=f"cucumber_result_card_{client}_{spec_id}", on_click=st.session_state.update,
                          kwargs={f"cucumber_card_{client}": spec_id, f"cucumber_card_origine_{client}": "resultats"})
            if kind == "test_ecrit":
                render_modifications(client, spec_id, "resultat", open_button)
            else:
                open_button()
        if st.session_state.get(f"cucumber_card_origine_{client}") == "resultats" and \
                st.session_state.get(f"cucumber_card_{client}") == spec_id and spec_id in by_id:
            render_task_card(ctx, by_id[spec_id])
            st.button("Fermer le détail", type="tertiary", icon=":material/close:",
                      key=f"cucumber_close_resultat_{client}", on_click=st.session_state.pop,
                      args=(f"cucumber_card_{client}", None))
    if len(ordered) > 15:
        st.toggle(f"Afficher les {len(ordered)} résultats", key=f"cucumber_resultats_tout_{client}")


def main_action(ctx: dict, rows: list, init_status: dict) -> dict:
    """
    Ce que fait le bouton « Lancer », de la plus bloquante à la première couverture : corriger l'initialisation en
    échec au dernier run importé, préparer l'initialisation absente ou incomplète, corriger les tests en échec au
    dernier run importé, écrire la première couverture. {"type", "libelle", "detail", ...} ; type "" : rien à faire.
    """
    client = ctx["client"]
    state = cucumber_tools.load_state(client)
    numero, analysis = latest_import_analysis(client)
    launched = {str(lot.get("import")) for lot in state.get("lots") or [] if lot.get("type") == "correction"}
    init_fixed = str((state.get("init_corrigee") or {}).get("import", "")) == str(numero)
    if analysis.get("init_en_echec") and not analysis.get("non_analyse") and not init_fixed:
        init = analysis["init_en_echec"]
        return {"type": "init_echec", "numero": numero, "libelle": "Corriger l'initialisation",
                "detail": f"l'initialisation a échoué au dernier run importé (n° {numero}) : "
                          f"{(init.get('step') or init.get('id', ''))[:120]}."}
    init_lot = cucumber_detection.init_lot(init_status)
    first = [r["id"] for r in rows if generable(r)] if not state.get("lots") else []
    fixable = [] if str(numero) in launched or analysis.get("non_analyse") else analysis.get("propositions") or []
    follow = {}
    if fixable:
        count = sum(len(p["scenarios"]) for p in fixable)
        follow = {"type": "corriger", "numero": numero, "specs": [p["spec"] for p in fixable],
                  "libelle": f"Corriger les {count} test(s) en échec",
                  "detail": f"tests en échec au dernier run importé (n° {numero})."}
    elif first:
        follow = {"type": "couverture", "ids": first, "libelle": f"Écrire la première couverture ({len(first)})",
                  "detail": f"{len(first)} tâche(s) sans test."}
    # Préparation déjà réussie : ce qui reste incomplet est listé dans son résultat, on passe aux tests
    prepared = (state.get("preparation") or {}).get("ok")
    if init_lot and not prepared:
        what = "absentes" if init_lot["mode"] == "init" else "incomplètes"
        return {"type": "init", "lot": init_lot, "suite": follow,
                "libelle": "Préparer l'initialisation" + (" puis " + follow["libelle"][0].lower()
                                                         + follow["libelle"][1:] if follow else ""),
                "detail": f"les données de test du projet sont {what} ; l'agent les complète"
                          + (f", puis : {follow['detail']}" if follow else ".")}
    if follow:
        return follow
    return {"type": "", "libelle": "Lancer",
            "detail": "rien à faire pour l'instant : importe le résultat du prochain run Jenkins, ou choisis des "
                      "tâches ci-dessous."}


def fix_action(ctx: dict) -> dict:
    """
    Bouton « Corriger les tests en échec » : toujours proposé d'après le dernier run importé, même si une correction
    de ce run a déjà été lancée (nouvelle tentative) — l'initialisation en échec d'abord, sinon les tests en erreur
    ou en échec que l'agent sait corriger. {"type": "", ...} si rien n'est corrigeable.
    """
    numero, analysis = latest_import_analysis(ctx["client"])
    if not numero:
        return {"type": "", "libelle": "Corriger les tests en échec",
                "detail": "aucun résultat Jenkins importé : dépose-le dans « 3 »."}
    if analysis.get("non_analyse"):
        return {"type": "", "libelle": "Corriger les tests en échec",
                "detail": f"le dernier résultat importé n'est pas exploitable : {analysis['non_analyse']}"}
    if analysis.get("init_en_echec"):
        return {"type": "init_echec", "numero": numero, "libelle": "Corriger l'initialisation en échec",
                "detail": f"run importé n° {numero} : l'initialisation a échoué, aucun test n'a été jugé."}
    fixable = cucumber_import.remaining_proposals(cucumber_tools.load_state(ctx["client"]), analysis)
    failures = sum(len(g["scenarios"]) for g in analysis.get("groupes") or [])
    count = sum(len(p["scenarios"]) for p in fixable)
    if not count and analysis.get("propositions"):
        return {"type": "", "libelle": "Corriger les tests en échec",
                "detail": f"run importé n° {numero} : tous les tests corrigeables ont été corrigés et vérifiés verts "
                          f"par l'agent — télécharge les modifications, puis relance le job Jenkins."}
    if not count:
        return {"type": "", "libelle": "Corriger les tests en échec",
                "detail": f"run importé n° {numero} : " + (f"{failures} échec(s), aucun corrigeable dans les tests "
                                                           f"(causes hors test, voir le bilan)." if failures else
                                                           "aucun test en échec.")}
    to_prove = len(analysis.get("a_prouver") or [])
    return {"type": "corriger", "numero": numero, "specs": [p["spec"] for p in fixable],
            "libelle": f"Corriger les tests en échec ({count})",
            "detail": f"run importé n° {numero} : {count} test(s) en erreur ou en échec à corriger"
                      + (f" sur {failures}" if failures > count else "")
                      + (f", {to_prove} cause(s) à prouver après {cucumber_import.max_attempts()} corrections "
                         f"infructueuses (bilan)" if to_prove else "") + "."}


def run_main_action(ctx: dict, action: dict) -> None:
    client = ctx["client"]
    if action["type"] == "init_echec":
        st.info("Correction de l'initialisation en cours…", icon=":material/build:")
        code = run_main_step(ctx["cmd"] + ["--fix-init-from-import", str(action["numero"])], on_line=ctx["capture"])
        (st.success if code == 0 else st.error)(
            "Initialisation corrigée : les modifications sont prêtes ci-dessous." if code == 0 else
            f"Correction de l'initialisation incomplète : {interruption_cause(code)}.")
    elif action["type"] == "init":
        # Puis, dans le même clic, la correction des tests en échec ou la première couverture
        if run_cucumber_init_lot(ctx, action["lot"]) == 0 and action.get("suite"):
            run_main_action(ctx, action["suite"])
            return
    elif action["type"] == "corriger":
        run_cucumber_generation(ctx, ["--complete", "--from-import", str(action["numero"])], action["specs"])
    elif action["type"] == "couverture":
        generate_tasks(ctx, action["ids"])
    st.session_state.pop(f"cucumber_simple_taches_{client}", None)


def render_deliverable(client: str) -> None:
    """Modifications à appliquer (tests, initialisation), avec ce qui n'a pas pu y entrer."""
    found = False
    for path, label in ((cucumber_tools.patch_path(client), "Télécharger les tests"),
                        (cucumber_tools.init_patch_path(client), "Télécharger l'initialisation")):
        if not (path and os.path.exists(path)):
            continue
        found = True
        when = time.strftime("%d/%m/%Y %H:%M", time.localtime(os.path.getmtime(path)))
        with st.container(horizontal=True, vertical_alignment="center"):
            with open(path, "rb") as f:
                st.download_button(f"{label} ({when})", f.read(), file_name=os.path.basename(path),
                                   mime="text/x-diff", icon=":material/download:",
                                   key=f"cucumber_simple_dl_{client}_{os.path.basename(path)}")
            for suffix, what in ((".ecarts.txt", "modification(s) écartée(s)"),
                                 (".donnees-manquantes.txt", "fichier(s) de données introuvable(s)")):
                if os.path.exists(path + suffix):
                    with open(path + suffix, encoding="utf-8", errors="replace") as f:
                        detail = f.read()
                    count = sum(1 for line in detail.splitlines() if line.startswith("- "))
                    with st.popover(f"⚠️ {count} {what}"):
                        st.markdown(detail)
    if not found:
        st.caption("Rien à appliquer pour l'instant : les modifications apparaissent ici dès que des tests sont "
                   "écrits ou corrigés. Applique-les dans ton dépôt (git am), relis, pousse, puis lance le job "
                   "Jenkins.")
    decisions = len(cucumber_decisions.pending(client))
    if decisions:
        st.caption(f"✋ {decisions} décision(s) attendent ton avis (changement du sens d'un test) : mode expert, "
                   f"« Corrections ».")
    taken = [d for d in cucumber_decisions.load_decisions(client) if d.get("auto")]
    if taken:
        with st.popover(f"🤖 {len(taken)} choix faits par l'agent, à relire"):
            st.markdown("\n".join(cucumber_decisions.summary_lines(taken, limit=50)))


def render_tests_overview(ctx: dict, rows: list) -> None:
    """
    « État des tests » : en échec (raison, mise de côté), désactivés (cause, réactivation), couvertes (dont par une
    autre), non testées (raison), hors périmètre (raison). Tout part des mêmes lignes que le résumé.
    """
    client = ctx["client"]
    state = cucumber_tools.load_state(client)
    client_tag = cucumber_profile.effective_profile(cucumber_profile.load_profile(client)).get("tag_client", "")
    failing = cucumber_overview.failing(rows, cucumber_coverage.coverage_sources(client, state))
    disabled = cucumber_overview.disabled(rows, state.get("mis_de_cote") or [])
    covered = cucumber_overview.covered(rows)
    untested = cucumber_overview.untested(rows)
    outside = cucumber_overview.out_of_scope(rows)
    st.markdown("**État des tests**")
    message = st.session_state.pop(f"cucumber_overview_message_{client}", "")
    if message:
        st.success(message, icon=":material/task_alt:")
    with st.expander(f"🔴 Tests en échec : {len(failing)}", expanded=False):
        if not failing:
            st.caption("Aucun test en échec au dernier résultat connu.")
        else:
            st.caption("Raison du dernier échec connu (run Jenkins importé, ou vérification de l'agent si elle est plus "
                       "récente). Coche ceux à mettre de côté : ils sont désactivés (jamais supprimés) avec leur raison, "
                       "et sortent du livrable actif jusqu'à leur réactivation.")
            edited = st.data_editor(
                [{"Mettre de côté": False, "Fonctionnalité": ", ".join(f["fonctionnalites"]),
                  "Scénario": f["scenario"], "Raison de l'échec": f["raison"], "Constaté": f["constate"],
                  "Feature": f["feature"]} for f in failing],
                hide_index=True, width="stretch", key=f"cucumber_overview_failing_{client}",
                disabled=["Fonctionnalité", "Scénario", "Raison de l'échec", "Constaté", "Feature"],
                column_config={"Raison de l'échec": st.column_config.TextColumn(width="large")})
            chosen = [failing[i] for i, line in enumerate(edited) if line["Mettre de côté"]]
            with st.container(horizontal=True):
                if st.button(f"Mettre de côté ({len(chosen)})", icon=":material/pause_circle:", disabled=not chosen,
                             key=f"cucumber_overview_aside_{client}"):
                    done = cucumber_set_aside.set_aside(client, [{"id": f["id"], "motif": f["raison"]} for f in chosen],
                                                        client_tag)
                    st.session_state[f"cucumber_overview_message_{client}"] = (
                        f"{len(done)} test(s) mis de côté : désactivés avec leur raison, modifications à appliquer à "
                        f"jour.")
                    st.rerun()
                if st.button(f"Tout mettre de côté ({len(failing)})", type="tertiary",
                             key=f"cucumber_overview_aside_all_{client}"):
                    done = cucumber_set_aside.set_aside(client, [{"id": f["id"], "motif": f["raison"]}
                                                                 for f in failing], client_tag)
                    st.session_state[f"cucumber_overview_message_{client}"] = f"{len(done)} test(s) mis de côté."
                    st.rerun()
    with st.expander(f"⏸ Tests désactivés : {len(disabled)}"):
        if not disabled:
            st.caption("Aucun test désactivé.")
        else:
            edited = st.data_editor(
                [{"Réactiver": False, "Fonctionnalité": ", ".join(d["fonctionnalites"]), "Scénario": d["scenario"],
                  "Raison": d["raison"], "Décidé par": d["par"], "Feature": d["feature"]} for d in disabled],
                hide_index=True, width="stretch", key=f"cucumber_overview_disabled_{client}",
                disabled=["Fonctionnalité", "Scénario", "Raison", "Décidé par", "Feature"],
                column_config={"Raison": st.column_config.TextColumn(width="large")})
            chosen = [disabled[i] for i, line in enumerate(edited) if line["Réactiver"]]
            if st.button(f"Réactiver ({len(chosen)})", icon=":material/play_circle:", disabled=not chosen,
                         key=f"cucumber_overview_reactivate_{client}"):
                done = cucumber_set_aside.reactivate(client, [d["id"] for d in chosen], client_tag)
                st.session_state[f"cucumber_overview_message_{client}"] = f"{len(done)} test(s) réactivé(s)."
                st.rerun()
    indirect = sum(1 for c in covered if c["etat"] == "indirect")
    with st.expander(f"✅ Fonctionnalités couvertes : {len(covered)} (dont {indirect} par une autre)"):
        st.dataframe([{"Fonctionnalité": c["fonctionnalite"], "Module": c["module"], "Couverte": c["couverture"]}
                      for c in covered], hide_index=True, width="stretch")
    with st.expander(f"⚪ Fonctionnalités non testées : {len(untested)}"):
        st.dataframe([{"Fonctionnalité": u["fonctionnalite"], "Module": u["module"], "Raison": u["raison"]}
                      for u in untested], hide_index=True, width="stretch",
                     column_config={"Raison": st.column_config.TextColumn(width="large")})
    if outside:
        with st.expander(f"⚫ Non testables ou sans objet : {len(outside)}"):
            st.dataframe([{"Fonctionnalité": o["fonctionnalite"], "Module": o["module"], "État": o["etat"],
                           "Raison": o["raison"]} for o in outside], hide_index=True, width="stretch",
                         column_config={"Raison": st.column_config.TextColumn(width="large")})


def render_backup_restore(client: str, history: list, prefix: str) -> None:
    """
    « Restaurer la sauvegarde » : la dernière sauvegarde prise avant une copie de base est remise dans le schéma
    d'où elle vient (ex. un slot cucumber_customer_<n> écrasé par une ancienne copie), nom du schéma à retaper.
    Restaurée sur le schéma d'un environnement déclaré corrompu, elle débloque l'init (cucumber_env_diagnosis).
    """
    backups = [h for h in history if h.get("ok") and h.get("sauvegarde") and os.path.exists(h["sauvegarde"])]
    if not backups:
        return
    latest = backups[-1]
    backup_schema = (latest.get("cible") or "").rsplit("/", 1)[-1].strip()
    st.caption(f"Sauvegarde du schéma {backup_schema or '?'} d'avant la copie du {latest['date'][:16].replace('T', ' ')} : "
               f"{os.path.basename(latest['sauvegarde'])}")
    back_confirm = st.text_input(f"Pour restaurer cette sauvegarde, tapez le nom du schéma remis en place "
                                 f"({backup_schema or '?'})", key=f"{prefix}_back_confirm_{client}")
    if st.button("Restaurer la sauvegarde", icon=":material/undo:",
                 disabled=not backup_schema or back_confirm.strip() != backup_schema, key=f"{prefix}_back_{client}"):
        with st.spinner("Remise en place de la sauvegarde…"):
            code = run_main_step([sys.executable, MAIN_PY, "--step", "restore-config", "--client-name",
                                  client, "--target-schema", backup_schema, "--backup", latest["sauvegarde"]])
        entry = (db_restore.load_history(client) or [{}])[-1]
        (st.success if code == 0 else st.error)(entry.get("message") or interruption_cause(code))


def render_client_config_restore(ctx: dict) -> None:
    """
    Recopie de la config client (base client) dans le schéma des tests Cucumber, avant les tests : base PARTAGÉE avec
    Jenkins, donc nom du schéma cible à retaper, refus pendant un build, sauvegarde et retour arrière.
    """
    client = ctx["client"]
    source_schema = (st.session_state.get("cucumber_source_schema") or "").strip()
    # Schéma dédié aux essais locaux : jamais un schéma du pool des runs Jenkins (cucumber_customer_<N>)
    target_schema = cucumber_env_diagnosis.local_schema(client)
    history = db_restore.load_history(client)
    last = history[-1] if history else {}
    title = "🗄️ Config client dans la base des tests" + (
        f" — dernière recopie le {last['date'][:16].replace('T', ' à ')} ({'✅' if last.get('ok') else '❌'})"
        if last else "")
    with st.expander(title):
        source, target = db_restore.source_connection(), db_restore.target_connection()
        st.caption(f"Recopie la configuration du schéma client **{source_schema or '?'}** "
                   f"({db_restore.describe(source)}) dans le schéma des tests **{target_schema or '?'}** "
                   f"({db_restore.describe(target)}), comme le script de restauration de l'équipe : toutes les tables, "
                   f"sans les données d'historique et de journaux. Le schéma des tests est d'abord sauvegardé, puis "
                   f"remplacé. ⚠️ Cette base est partagée avec Jenkins : rien n'est fait pendant un build. Ce schéma "
                   f"sert aux essais locaux : les runs Jenkins utilisent leur slot (cucumber_customer_<n>) et l'agent "
                   f"ne le lit que si vous le choisissez comme « Schéma BDD » du projet.")
        problems = db_restore.check_plan(source_schema, target_schema, source, target)
        if problems:
            st.warning("À compléter avant de pouvoir recopier : " + " ; ".join(problems)
                       + ". Schéma client : « Données du projet » ; connexions : onglet Configuration "
                         "(CLIENT_SOURCE_DB_*, CUCUMBER_DB_*).", icon=":material/info:")
        confirm = st.text_input(f"Pour confirmer, tape le nom du schéma des tests qui sera remplacé "
                                f"({target_schema or '?'})", key=f"restore_confirm_{client}")
        ok = not problems and confirm.strip() == target_schema
        if st.button("Recopier la config client", type="primary", icon=":material/sync:", disabled=not ok,
                     key=f"restore_run_{client}"):
            with st.spinner("Recopie de la config client (lecture, sauvegarde, remplacement)…"):
                code = run_main_step([sys.executable, MAIN_PY, "--step", "restore-config", "--client-name", client,
                                      "--source-schema", source_schema, "--target-schema", target_schema])
            entry = (db_restore.load_history(client) or [{}])[-1]
            (st.success if code == 0 else st.error)(entry.get("message") or interruption_cause(code))
        render_backup_restore(client, history, "restore")
        if history:
            st.dataframe([{"Date": h["date"][:16].replace("T", " "), "Opération": "retour arrière" if h.get("retour")
                           else "recopie", "Résultat": ("✅ " if h.get("ok") else "❌ ") + h.get("message", "")}
                          for h in reversed(history[-10:])], hide_index=True, width="stretch")


def render_failure_results(client: str) -> None:
    """
    Un résultat par échec du dernier run importé (cucumber_failures) : catégorie, scénario, cause en une phrase,
    action, et les modifications téléchargeables quand l'échec en a (correction écrite, désactivation proposée).
    """
    numero, analysis = latest_import_analysis(client)
    if analysis.get("ecart_console"):
        st.error(f"Run importé n° {numero} : {analysis['ecart_console']}.", icon=":material/error:")
    failures = analysis.get("echecs") or []
    if not failures:
        return
    st.markdown(f"**Échecs du run importé n° {numero} : {len(failures)}**"
                + (" — run complet de la suite" if analysis.get("run_complet") else ""))
    for index, item in enumerate(failures):
        with st.container(border=True):
            st.markdown(f"{cucumber_failures.failure_title(item)} — **{item['titre']}**")
            st.caption(f"Cause : {item['cause']}  \nÀ faire : {item['action']}")
            patch = item.get("patch") or ""
            if patch and os.path.exists(patch):
                with open(patch, encoding="utf-8", errors="replace") as f:
                    text = f.read()
                st.download_button("Télécharger les modifications", text, file_name=os.path.basename(patch),
                                   icon=":material/download:", mime="text/x-diff",
                                   key=f"cucumber_echec_{client}_{numero}_{index}")
            elif item.get("statut") == "a_traiter" and item.get("categorie") in cucumber_failures.TO_WRITE:
                st.caption("Modifications écrites par « Corriger » (bouton 1).")


def render_cucumber_simple(ctx: dict, rows: list, init_status: dict) -> None:
    """
    Écran minimal : bouton « Lancer » (init, première couverture, corrections), choix de tâches non testées, import
    du résultat Jenkins, patch à appliquer.
    """
    client = ctx["client"]
    action = main_action(ctx, rows, init_status)
    st.markdown(" ".join(text for text, _ in cucumber_coverage.status_sentences(rows, cucumber_coverage.last_run(
        client))))
    render_tests_overview(ctx, rows)
    with st.container(border=True):
        st.markdown("**1. Lancer**")
        with st.container(horizontal=True, vertical_alignment="center"):
            clicked = st.button(action["libelle"], type="primary", icon=":material/play_arrow:",
                                disabled=not (ctx["ready"] and action["type"]), key=f"cucumber_simple_go_{client}")
            st.caption(action["detail"][:1].upper() + action["detail"][1:])
        fix = fix_action(ctx)
        same = fix["type"] and fix["type"] == action["type"] and fix.get("numero") == action.get("numero")
        fix_clicked = False
        if not same:
            with st.container(horizontal=True, vertical_alignment="center"):
                fix_clicked = st.button(fix["libelle"], icon=":material/build:",
                                        disabled=not (ctx["ready"] and fix["type"]), key=f"cucumber_simple_fix_{client}")
                st.caption(fix["detail"][:1].upper() + fix["detail"][1:])
        if clicked:
            run_main_action(ctx, action)
        elif fix_clicked:
            run_main_action(ctx, fix)
    with st.container(border=True):
        st.markdown("**2. Écrire les tests de tâches choisies**")
        candidates = sorted((r for r in rows if generable(r)), key=lambda r: (r["module"], r["titre"].casefold()))
        titles = {r["id"]: (f"{r['module']} — " if r["module"] else "") + r["titre"] for r in candidates}
        picked = st.multiselect("Tâches non testées", list(titles), format_func=titles.get,
                                key=f"cucumber_simple_taches_{client}", placeholder="Choisis une ou plusieurs tâches",
                                label_visibility="collapsed")
        wanted, _ = cucumber_coverage.substitute_dependents(rows, picked)
        by_id = {r["id"]: r for r in rows}
        ready_ids = [i for i in wanted if i in by_id and generable(by_id[i])]
        if st.button(f"Écrire les tests ({len(ready_ids)})", icon=":material/edit_note:",
                     disabled=not (ctx["ready"] and ready_ids), key=f"cucumber_simple_write_{client}"):
            generate_tasks(ctx, ready_ids)
        if not candidates:
            st.caption("Toutes les tâches testables ont un test.")
    with st.container(border=True):
        st.markdown("**3. Résultat du job Jenkins**")
        st.caption("Après un run Jenkins en erreur ou en échec : dépose sa console (ou son rapport JSON), ou colle "
                   "l'adresse du build. Le bouton « Lancer » proposera ensuite la correction.")
        message = st.session_state.pop(f"cucumber_import_message_{client}", "")
        if message:
            st.info(message, icon=":material/info:")
        render_simple_import(client, "minimal")
        render_failure_results(client)
    render_client_config_restore(ctx)
    st.markdown("**Modifications à appliquer**")
    render_deliverable(client)


def render_expert(ctx: dict, data: dict) -> None:
    """
    Mode expert, en onglets : Projet (profil, santé du dépôt), Couverture (résumé, audit), Génération (plan, lots,
    vérification), Résultats (exécution, imports, bilan, A_REVOIR.md), Décisions (choix de l'agent, corrections
    proposées), Journal. Le téléchargement des modifications et le tag client rétroactif sont sur l'écran principal.
    """
    client = ctx["client"]
    st.caption(cucumber_journey.overview_line(
        client, cucumber_detection.state_label(data["init_status"]), data["rows"], data["analysis"]))
    tabs = st.tabs(["Projet", "Couverture", "Génération", "Résultats", "Décisions", "Journal"])
    with tabs[0]:
        render_cucumber_profile(ctx, data["profile_doc"], data["detected"], data["init_status"])
        render_cucumber_health(ctx)
        render_cucumber_java21(ctx)
    with tabs[1]:
        if data["rows"]:
            render_coverage_summary(ctx, data["rows"], data["links"],
                                    cucumber_journey.next_action(client, data["rows"], data["links"]))
        render_cucumber_audit(client, data["inventory"], data["rows"])
    with tabs[2]:
        render_cucumber_selection(ctx, data["inventory"], data["state"], data["rows"], data["init_status"],
                                  data["dependencies"])
        render_cucumber_generation(ctx, data["state"], data["dependencies"])
    with tabs[3]:
        if cucumber_verify.agent_runs_tests():
            render_cucumber_run(ctx, data["state"])
        render_cucumber_import(client, data["state"], ctx["cmd"])
        render_cucumber_review(client, data["state"])
    with tabs[4]:
        render_cucumber_corrections(client, ctx["cmd"], data["rows"], data["state"])
    with tabs[5]:
        render_technical_journal()


def render_task_card(ctx: dict, row: dict) -> None:
    """
    Carte d'une tâche, même gabarit pour tous les états : titre métier et badge, une phrase métier, réponses
    proposées (Confirmer / Corriger) et questions sans réponse proposée (champ de saisie), UNE action « Générer le
    test » (désactivée tant qu'une réponse est attendue), puis le volet « Détails » replié.
    """
    client, evaluation = ctx["client"], row.get("evaluation") or {}
    label, badge, _ = cucumber_coverage.STATES[row["etat"]]
    expected = evaluation.get("attendues") or 0
    with st.container(border=True):
        st.markdown(f"#### {row['titre']}  \n{badge} {label}")
        st.markdown(row["phrase"])
        render_generation_result(ctx, row)
        if row["etat"] == "a_confirmer":
            for proposal in evaluation.get("proposees") or []:
                render_proposal(client, row, proposal)
            for question in evaluation.get("questions") or []:
                render_question(client, row, question)
        relaunch = row.get("relance_inutile") or {}
        with st.container(horizontal=True, vertical_alignment="center"):
            if row["etat"] == "en_attente" and row.get("couvert_par"):
                # Une seule action : ouvrir la tâche dont elle dépend (son test couvrira celle-ci)
                st.button(f"Ouvrir « {row['chaine_titre']} »", type="primary", icon=":material/arrow_forward:",
                          key=f"cucumber_card_open_{client}_{row['id']}", on_click=st.session_state.update,
                          kwargs={f"cucumber_card_{client}": row["couvert_par"]})
            elif relaunch:
                st.caption(f":material/block: Dernière écriture sans test : {relaunch['raison']} Le code, les "
                           f"réglages du projet et les réponses n'ont pas changé depuis : la relancer donnerait le "
                           f"même résultat.")
            else:
                if st.button("Écrire le test", type="primary", icon=":material/edit_note:",
                             key=f"cucumber_card_generate_{client}_{row['id']}",
                             disabled=not (ctx["ready"] and generable(row))):
                    generate_tasks(ctx, [row["id"]])
                if expected:
                    st.caption(f"{expected} réponse(s) attendue(s)")
        with st.expander("Détail technique", icon=":material/info:"):
            render_card_details(ctx, row)


def render_coverage_knowledge(client: str, row: dict) -> None:
    """Documents partagés liés à la tâche (le partage n'est lu qu'à la demande)."""
    if not knowledge_tools.enabled():
        return
    if st.button("Documents partagés liés", icon=":material/library_books:", key=f"cucumber_docs_{row['id']}"):
        with st.spinner("Lecture des en-têtes du répertoire partagé…"):
            st.session_state["knowledge_index"] = knowledge_tools.load_index()
    index = st.session_state.get("knowledge_index")
    if index is None:
        return
    found = knowledge_tools.find_knowledge(index["documents"], projet=client, client=client, tickets=row["tickets"],
                                           composants=[row["module"]], query_text=row["tache"])[:5]
    if not found:
        st.caption("Aucun document partagé lié.")
    for item in found:
        meta = item["doc"]["meta"]
        st.markdown(f"- {meta.get('sujet', '')} :gray[({meta.get('type', '')}, {str(meta.get('date', ''))[:10]}, "
                    f"{', '.join(item['raisons'])})] — `{item['doc']['chemin']}`")


def section(title: str, icon: str, key: str, expanded: bool) -> bool:
    """
    Section repliable de l'onglet (interrupteur dans un cadre : les volets « Détails » y restent possibles, Streamlit
    n'imbriquant pas les volets). Ouverte par défaut seulement quand elle a quelque chose à montrer ou est demandée.
    """
    state_key = f"cucumber_section_{key}"
    if expanded and not st.session_state.get(f"{state_key}_vu"):
        st.session_state[state_key] = True
        st.session_state[f"{state_key}_vu"] = True
    return st.toggle(f"{icon} **{title}**", key=state_key)


def render_coverage_summary(ctx: dict, rows: list, links: dict, action: dict) -> None:
    """
    Un seul bloc de résumé, en phrases, issu d'un seul calcul (cucumber_coverage.summary_groups) : chaque nombre filtre
    la liste ; puis l'action suivante, et les indicateurs détaillés dans un volet replié, chacun expliqué.
    """
    client = ctx["client"]
    run = cucumber_coverage.last_run(client)
    with st.container(border=True):
        with st.container(horizontal=True, vertical_alignment="center", gap="small"):
            for text, group in cucumber_coverage.summary_sentence(rows, run):
                if group:
                    st.button(text, type="tertiary", key=f"cucumber_group_{group}_{client}",
                              on_click=st.session_state.update, kwargs={f"cucumber_group_{client}": group},
                              help="Filtre la liste des tâches")
                else:
                    st.markdown(f"**{text}**")
        document = (links or {}).get("document") or {}
        if document:
            st.caption(f"Tests lus sur la branche {document.get('branche') or '?'} (commit {document.get('commit')}"
                       + (f", {document['date'][8:10]}/{document['date'][5:7]} {document['date'][11:16]}"
                          if document.get("date") else "") + ")"
                       + ("" if document.get("branche_profil") else " — branche du job Jenkins non renseignée dans "
                                                                   "le profil : branche de base lue"))
        with st.container(horizontal=True, vertical_alignment="center"):
            st.markdown(f":material/arrow_forward: **Action suivante** : {action['texte']}")
            if action["cle"]:
                st.button({"import": "Importer un log Jenkins", "rattacher": "Rattacher les tests",
                           "generer": "Générer les tests"}[action["cle"]], type="primary",
                          key=f"cucumber_next_{client}", on_click=st.session_state.update,
                          kwargs={f"cucumber_open_{client}": action["cle"]})
        with st.expander("Indicateurs détaillés", icon=":material/insights:"):
            rates = cucumber_coverage.rates(rows)
            states = rates["par_etat"]
            tests = document.get("features") or []
            st.markdown("\n".join([
                f"- **Couverture réelle** : " + (f"{rates['reelle']} %" if run else "non mesurée")
                + " — part des tâches dont les scénarios actifs sont verts au dernier run importé"
                + ("." if run else " ; aucun run importé et analysé."),
                f"- **Couverture écrite** : {rates['ecrite']} % — part des tâches qui ont des scénarios écrits (actifs "
                f"ou désactivés, exécutés ou non), y compris par une autre tâche qui les couvre.",
                f"- **Tests existants** : {len(tests)} feature(s), {sum(f['scenarios'] for f in tests)} scénario(s) "
                f"actif(s) dans le dépôt client, écrits ou non par l'agent ; "
                f"{len((links or {}).get('non_rattachees') or [])} non rattaché(s) à une tâche.",
                f"- **Partielles** : {states['partiel']} — les tests ne vérifient qu'une configuration ou la présence "
                f"d'une donnée, pas l'effet du spécifique.",
                f"- **À confirmer** : {states['a_confirmer']} — testables, mais une donnée, une clé ou une valeur est à "
                f"confirmer (carte de la tâche).",
                f"- **En attente d'une autre tâche** : {states['en_attente']} — couvertes par une tâche qui n'a pas "
                f"encore de test.",
                f"- **Non testables aujourd'hui** : {states['non_testable']} — blocage prouvé hors du test.",
                f"- **Sans objet** : {states['sans_objet']} — aucun comportement propre au client à tester."]))
            st.caption(cucumber_coverage.legend())


def render_unlinked_tests(ctx: dict, rows: list, links: dict) -> None:
    """Tests existants non rattachés : proposition de rattachement à confirmer, ou autre tâche, ou aucune."""
    client = ctx["client"]
    unlinked = (links or {}).get("non_rattachees") or []
    if not unlinked:
        st.caption("Tous les tests existants du dépôt client sont rattachés à une tâche.")
        return
    titles = {r["id"]: r["titre"] for r in rows}
    for item in unlinked:
        with st.container(border=True):
            st.markdown(f"**{item['titre'] or item['feature'].rsplit('/', 1)[-1]}** :gray[({item['scenarios']} "
                        f"scénario(s) — `{item['feature']}`)]")
            proposal = item.get("proposition")
            if proposal:
                st.caption(f"Proposition : « {titles.get(proposal['spec'], proposal['spec'])} » — "
                           + " ; ".join(proposal["raisons"][:3]))
            with st.container(horizontal=True, vertical_alignment="center"):
                if proposal:
                    st.button("Confirmer", icon=":material/link:", key=f"cucumber_link_ok_{item['feature']}",
                              on_click=cucumber_links.confirm, args=(client, item["feature"], proposal["spec"]))
                other = st.selectbox("Autre tâche", [""] + list(titles), key=f"cucumber_link_other_{item['feature']}",
                                     format_func=lambda i: "Rattacher à une autre tâche…" if not i else titles[i],
                                     label_visibility="collapsed")
                if other:
                    cucumber_links.confirm(client, item["feature"], other)
                    st.rerun()
                st.button("Aucune tâche", type="tertiary", key=f"cucumber_link_none_{item['feature']}",
                          on_click=cucumber_links.confirm, args=(client, item["feature"], ""),
                          help="Test sans tâche de l'inventaire : il n'apparaîtra plus ici.")


def render_cucumber_audit(client: str, inventory: dict, rows: list) -> None:
    """
    Action « Auditer » (point 9i, 0 token) : chaque scénario lié à une tâche détecte-t-il l'absence du spécifique,
    qualité de ses assertions, robustesse, durée ; les verdicts « partiel » alimentent l'état partiel.
    """
    audit = cucumber_audit.load_audit(client)
    with st.container(horizontal=True, vertical_alignment="center"):
        if st.button("Auditer les tests", icon=":material/policy:", key=f"cucumber_audit_{client}",
                     help="Pour chaque scénario lié à une tâche : détecte-t-il l'absence du spécifique (exécution, "
                          "sinon éléments propres cités), qualité des assertions, robustesse (attente fixe, date en "
                          "dur, comptage global, dépendance à un autre scénario), durée au dernier run. Aucun appel "
                          "à Claude."):
            state = cucumber_tools.load_state(client)
            verified = {k: v["statut"] for k, v in cucumber_coverage.verified_results(state).items()}
            audit = cucumber_audit.run_audit(client, inventory, rows, verified)
            st.rerun()
        st.caption(cucumber_audit.summary_line(audit) + (
            f" · {len(audit['introuvables'])} scénario(s) introuvable(s) dans les features"
            if audit.get("introuvables") else "") if audit else
                   "Aucun audit : les tests existants n'ont pas encore été évalués.")


def selection_candidates(rows: list) -> list:
    """Lignes proposées à la sélection (non couvertes, partielles, non testables), dans l'ordre proposé."""
    return [r for r in rows if r["etat"] in cucumber_coverage.SELECTABLE_STATES]


def selection_key(client: str, inventory: dict) -> str:
    return f"cucumber_selection_{client}_{inventory.get('genere_le', '')}"


def current_selection(candidates: list, key: str) -> list:
    """
    Tâches cochées : cases par défaut (non couvertes et partielles) puis modifications du tableau, lues dans la
    session pour que le résumé du parcours, affiché avant le tableau, soit à jour.
    """
    edits = (st.session_state.get(key) or {}).get("edited_rows") or {}
    selected = []
    for index, row in enumerate(candidates):
        checked = generable(row)
        checked = (edits.get(index) or edits.get(str(index)) or {}).get("Couvrir", checked)
        if checked:
            selected.append(row["id"])
    return selected


def run_cucumber_generation(ctx: dict, extra: list, requested: list = None) -> int:
    """
    Lance une génération (nouvelle, reprise, complément) avec la progression des lots, sans aucun journal brut.
    Chaque tâche demandée finit avec un résultat enregistré : celui de son lot, sinon « Génération interrompue »
    (cause en une phrase) ; son état ne change pas.
    """
    client = ctx["client"]
    state = cucumber_tools.load_state(client)
    requested = requested or (extra[extra.index("--specifics") + 1].split(",") if "--specifics" in extra else
                 [i for lot in cucumber_tools.pending_lots(state) for i in lot["ids"]] if "--resume" in extra else
                 cucumber_tools.completable_specifics(state) if "--complete" in extra else [])
    started = time.strftime("%Y-%m-%dT%H:%M:%S")
    progress = st.progress(0.0, text="Préparation…")
    # Avancement par fonctionnalité (le découpage interne en lots n'est pas affiché)
    titles = {r["id"]: r["titre"] for r in ctx.get("rows") or []}
    libelles = {s["libelle"]: titles.get(s["id"], s["libelle"])
                for s in cucumber_tools.load_inventory(client).get("specifiques") or []}
    done = []

    def show_lot_progress(line: str) -> None:
        ctx["capture"](line)
        match = re.match(r"\[LOT (\d+)/(\d+)\] (.*)$", line.strip())
        if match:
            current = [libelles.get(name.strip(), name.strip()) for name in match.group(3).split(" ; ")]
            total = max(len(requested), len(done) + len(current))
            progress.progress(min(len(done) / total, 1.0) if total else 0.0,
                              text="Écriture des tests en cours : " + ", ".join(current))
            done.extend(current)
    returncode = run_main_step(ctx["cmd"] + extra, on_line=show_lot_progress)
    progress.progress(1.0, text="Terminé" if returncode == 0 else "Interrompu")
    missing = cucumber_results.missing_results(cucumber_tools.load_state(client), requested, started)
    if missing:
        cucumber_results.record_interruption(client, missing, interruption_cause(returncode),
                                             "corriger la cause indiquée, puis relancer l'écriture", started)
    environment = journal_phrases(CUCUMBER_ENV_PREFIX)
    if environment:
        st.error("**L'écriture des tests n'a pas pu commencer** : l'état des fonctionnalités est inchangé.\n\n"
                 + "\n".join(f"- {p}" for p in environment), icon=":material/block:")
    elif missing:
        st.error(f"Le test n'a pas pu être écrit pour {len(missing)} fonctionnalité(s) : "
                 f"{interruption_cause(returncode)}. Leur état est inchangé ; voir « Résultats ».",
                 icon=":material/block:")
    else:
        st.success("Écriture terminée : le résultat de chaque fonctionnalité est dans « Résultats ».",
                   icon=":material/task_alt:")
    return returncode


def run_cucumber_init_lot(ctx: dict, lot: dict) -> int:
    """Lot d'initialisation (patch séparé, avant les lots de tests) : init complète ou compléments selon l'état."""
    st.info(f"{lot['titre']} {ctx['client']} en cours...")
    returncode = run_main_step(ctx["cmd"] + ["--init-only"], on_line=ctx["capture"])
    if returncode == 0:
        st.success(f"{lot['titre']} : terminé ; le résultat est dans « Résultats » (Préparation des données de test).")
    else:
        st.error(f"{lot['titre']} en échec (code {returncode}) : voir le journal technique (en haut de l'onglet).")
    return returncode


def generation_plan(inventory: dict, selected: list, dependencies: dict) -> list:
    """Lots de tests prévus pour les tâches cochées (aperçu, tri sans token compris) et leur dépendance à l'init."""
    specifics = {s["id"]: s for s in inventory.get("specifiques") or []}
    remaining, sorted_out = cucumber_tools.presort([i for i in selected if i in specifics], specifics)
    lots = cucumber_tools.make_lots(remaining, max(1, env_int("CUCUMBER_BATCH_SIZE", 3)), specifics)
    plan = [{"Lot": f"Tests {n}", "Tâches": ", ".join(specifics[i]["libelle"] for i in lot["ids"]),
             "Initialisation": cucumber_detection.lot_dependency(lot["ids"], dependencies)}
            for n, lot in enumerate(lots, 1)]
    if sorted_out:
        plan.append({"Lot": "Tri sans appel Claude", "Tâches": f"{len(sorted_out)} tâche(s) (listener, technique)",
                     "Initialisation": ""})
    return plan


def render_cucumber_selection(ctx: dict, inventory: dict, state: dict, rows: list, status: dict,
                              dependencies: dict) -> None:
    """
    Étape 3 : plan de génération — lot d'initialisation proposé selon l'état de l'init (coché par défaut), choix
    des tâches à couvrir ou à compléter, lots de tests et leur dépendance à l'init — puis génération.
    """
    client, ready = ctx["client"], ctx["ready"]
    init_lot = cucumber_detection.init_lot(status)
    run_init = False
    if init_lot:
        with st.container(border=True):
            run_init = st.checkbox(f"**Lot 0 — {init_lot['titre']}** (patch séparé, avant les lots de tests)",
                                   value=True, key=f"cucumber_init_lot_{client}_{status['etat']}")
            st.caption("Init absente : copie de l'initialisation du Cucumber Standard pour les modules du client "
                       "(clear de l'environnement, intégration globale, fichiers du module spécifique, recréation des "
                       "données d'initializers, contrôle de l'environnement)." if init_lot["mode"] == "init" else
                       "Init incomplète : seuls les éléments manquants livrables sont ajoutés, dans une nouvelle "
                       "feature à côté de l'init ; l'init existante et les fichiers protégés ne sont jamais "
                       "modifiés. Les autres constats restent à traiter à la main, avec leur preuve.")
            with st.expander(f"Éléments du lot ({len(init_lot['constats'])} constat(s))"):
                render_cucumber_findings(status)
    candidates = selection_candidates(rows)
    selected, accepted = [], True
    if not candidates:
        st.info("Aucune tâche non couverte, partielle ou non testable.", icon=":material/task_alt:")
    else:
        st.caption("Ordre proposé : risque métier, puis testabilité, puis effort. Les tâches « à confirmer » sont "
                   "cochées dès que leurs réponses sont données (carte de la tâche, vue Couverture) ; les tâches « non testables aujourd'hui » "
                   "(blocage prouvé) et « sans objet » ne le sont pas : sélectionnez-les en connaissance de cause. "
                   "Pour une tâche "
                   "partielle, le lot teste l'EFFET (document généré, message envoyé, statut, champ enregistré), pas "
                   "la configuration.")
        key = selection_key(client, inventory)
        table = [{"Couvrir": generable(r), "État": cucumber_coverage.state_label(r),
                  "Tâche": r["tache"], "Module": r["module"], "Risque": r["risque"], "Testabilité": r["testabilite"],
                  "Effort": r["effort"], "Tickets": ", ".join(r["tickets"])} for r in candidates]
        st.data_editor(table, key=key, hide_index=True, width="stretch", height=360,
                       disabled=[c for c in table[0] if c != "Couvrir"],
                       column_config={**COVERAGE_COLUMNS,
                                      "Couvrir": st.column_config.CheckboxColumn("Couvrir", width="small"),
                                      "Effort": st.column_config.NumberColumn(
                                          "Effort", width="small", help="Estimation : fichiers, absence de test "
                                                                        "Standard ou de step candidat, comportements "
                                                                        "Studio")})
        selected = current_selection(candidates, key)
        warnings = cucumber_coverage.selection_warnings(rows, selected)
        if warnings:
            st.warning(f"**{len(warnings)} tâche(s) non testable(s) aujourd'hui sélectionnée(s)** : un blocage "
                       "prouvé, hors du test, empêche aujourd'hui leur test.\n\n" + "\n".join(f"- {w}" for w in warnings[:10]),
                       icon=":material/warning:")
            accepted = st.checkbox("Je génère aussi ces tâches", key=f"cucumber_untestable_{client}")
    batch_size = max(1, env_int("CUCUMBER_BATCH_SIZE", 3))
    lot_count = -(-len(selected) // batch_size)
    average = cucumber_tools.lot_cost_average(os.path.join(".tmp", "token_usage.csv"))
    estimate = (f"≈ {lot_count * average['tokens'] / 1e6:.1f} M tokens, ≈ {lot_count * average['cout_usd']:.2f} $ "
                f"(moyenne de {average['lots']} lot(s) précédent(s))" if average["lots"] else
                "coût inconnu (aucun lot exécuté jusqu'ici)")
    if selected:
        st.caption(f"{len(selected)} tâche(s) cochée(s) → {lot_count} lot(s) de {batch_size}, regroupés par test "
                   f"Standard et par module · {estimate}")
        plan = generation_plan(inventory, selected, dependencies)
        if any(p["Initialisation"] for p in plan):
            st.dataframe(plan, hide_index=True, width="stretch")
    existing = bool(state.get("lots")) and os.path.isdir(cucumber_tools.worktree_dir(client))
    ids = ",".join(selected)
    tests_ok = bool(selected) and accepted
    if st.button("Générer les tests", type="primary", icon=":material/science:",
                 disabled=not (ready and (tests_ok or run_init)),
                 help=("Lot d'initialisation d'abord (patch séparé), puis " if run_init else "")
                 + ("ajoute des lots à la génération en cours, sans rien effacer." if existing else
                    "crée les lots des tâches cochées.")):
        if run_init:
            run_cucumber_init_lot(ctx, init_lot)
        if tests_ok:
            run_cucumber_generation(ctx, ["--complete", "--specifics", ids] if existing else ["--specifics", ids])
    render_init_patch(client)
    if existing:
        with st.expander("Nouvelle génération (repart de la base)", icon=":material/restart_alt:"):
            st.warning(f"Une génération existe déjà ({len(state['lots'])} lot(s)) : une nouvelle génération repart "
                       f"de la base et **les lots précédents seront écrasés** (commits, patch, récapitulatif).",
                       icon=":material/warning:")
            overwrite = st.checkbox("Je confirme : les lots précédents seront écrasés",
                                    key=f"cucumber_overwrite_{client}")
            if st.button("Nouvelle génération", icon=":material/delete_sweep:",
                         disabled=not (ready and tests_ok and overwrite)):
                if run_init:
                    run_cucumber_init_lot(ctx, init_lot)
                run_cucumber_generation(ctx, ["--specifics", ids])


def lot_table(state: dict, dependencies: dict = None) -> list:
    """Lignes du tableau des lots de la dernière génération (dépendance au lot d'initialisation comprise)."""
    lot_rows = []
    for lot in state["lots"]:
        tokens = lot.get("tokens") or {}
        total_tokens = sum(v for k, v in tokens.items() if k != "cout_usd" and isinstance(v, (int, float)))
        results = lot.get("resultats") or []
        indicators = cucumber_tools.lot_indicators(lot)
        lot_rows.append({
            "Lot": lot["numero"], "Statut": lot.get("statut", ""), "Spécifiques": len(lot["ids"]),
            "Couverts": sum(1 for r in results if r.get("statut") == "couvert"),
            "Indirects": sum(1 for r in results if r.get("statut") == "couvert_indirectement"),
            "Scénarios": indicators.get("scenarios"),
            "Steps Standard (%)": indicators.get("reutilisation"),
            "Steps créés": indicators.get("steps_crees"),
            "Signalés": indicators.get("signales"), "Supprimés": indicators.get("supprimes"),
            # Commandes base réellement lancées (journal de db_tools) et tables lues
            "Base": (f"{len(lot['base'])} cmd : " + ", ".join(dict.fromkeys(
                t for e in lot["base"] for t in e.get("tables") or [])) if lot.get("base") else None),
            "Tokens": total_tokens or None,
            "Coût ($)": round(tokens["cout_usd"], 3) if isinstance(tokens.get("cout_usd"), (int, float)) else None,
            "Erreur": lot.get("erreur", "") or ("tri Python, sans appel Claude" if lot.get("tri") else ""),
            "Initialisation": "" if lot.get("tri") or lot.get("statut") == "termine" else
            cucumber_detection.lot_dependency(lot["ids"], dependencies or {}),
        })
    return lot_rows


def render_cucumber_lots(state: dict, pending: list, dependencies: dict = None) -> None:
    """Tableau des lots de la dernière génération et indicateurs de contrôle."""
    lot_rows = lot_table(state, dependencies)
    with st.expander(f"Lots de la dernière génération ({sum(1 for r in lot_rows if r['Statut'] == 'termine')}"
                     f"/{len(lot_rows)} terminés)", expanded=bool(pending)):
        controlled = [c for c in (cucumber_tools.lot_indicators(lot) for lot in state["lots"]) if c]
        std_steps = sum(c["steps_std"] for c in controlled)
        all_steps = sum(c["steps_std"] + c["steps_client"] + c["non_definis"] for c in controlled)
        if controlled:
            st.caption(f"{sum(c['scenarios'] for c in controlled)} scénario(s) contrôlé(s) · réutilisation des "
                       f"steps Standard : {round(100 * std_steps / all_steps) if all_steps else '—'} % · "
                       f"{sum(c['signales'] for c in controlled)} signalé(s), "
                       f"{sum(c['supprimes'] for c in controlled)} supprimé(s) à la revue")
        st.dataframe(lot_rows, hide_index=True, width="stretch", column_config={
            "Indirects": st.column_config.NumberColumn(
                "Indirects", help="Spécifiques couverts indirectement (listener, événement) par le test d'un "
                                  "autre spécifique couvert"),
            "Steps Standard (%)": st.column_config.NumberColumn(
                "Steps Standard (%)", help="Part des steps des nouveaux scénarios définis par le Cucumber Standard"),
            "Signalés": st.column_config.NumberColumn(
                "Signalés", help="Scénarios signalés par les contrôles (doublon, sans assertion métier, "
                                 "différence ou source absente), envoyés à la revue"),
        })


def render_cucumber_verification(client: str, state: dict) -> None:
    """Vérification par exécution des scénarios générés et revue humaine d'un échantillon."""
    verified_rows = cucumber_verify.scenario_rows(state)
    if not verified_rows:
        return
    indicators = cucumber_verify.verification_indicators(state)
    st.markdown("##### :material/fact_check: Vérification des scénarios")
    if indicators["hors_test"]:
        st.warning(f"**{indicators['hors_test']} échec(s) hors test**, ni corrigés ni retirés : "
                   f"🌐 {indicators['environnement']} environnement (route, champ exigé, version, init en échec) · "
                   f"📭 {indicators['donnee_reference']} donnée de référence absente · "
                   f"🐞 {indicators['bug_applicatif']} bug applicatif probable · "
                   f"⛓️ {indicators['cascade']} en cascade d'une mise en place en échec · "
                   f"🚚 {indicators['deploiement']} déploiement en retard (extrait vérifié). Corrigez l'environnement "
                   f"(profil et initialisation du client, bilan de santé) ou signalez le bug, puis relancez.",
                   icon=":material/public:")
        with st.expander("Scénarios non jugés : environnement, donnée de référence, bug applicatif, cascade, "
                         "déploiement"):
            st.dataframe([{k: row[k] for k in ("Lot", "Scénario", "Statut", "Motif", "Build")}
                          for row in verified_rows if row["Statut"] in cucumber_verify.NOT_TEST_STATUSES],
                         hide_index=True, width="stretch",
                         column_config={"Build": st.column_config.LinkColumn("Build", display_text="Jenkins")})
    if not indicators["verifies"] and not indicators["hors_test"]:
        message = next((lot["execution"]["message"] for lot in state["lots"] if lot.get("execution")), "")
        st.warning(f"**Pertinence non vérifiée par exécution** : {message or 'aucun moyen d’exécution configuré'}. "
                   "Configurez CUCUMBER_VERIFY_JOB ou CUCUMBER_VERIFY_LOCAL_CMD (onglet Configuration).",
                   icon=":material/help:")
    elif indicators["verifies"]:
        def pct(value):
            return "—" if value is None else f"{value} %"
        st.caption(f"Pertinents : {pct(indicators['taux_pertinent'])} des {indicators['verifies']} vérifié(s) · "
                   f"mutations détectées : {pct(indicators['taux_mutation'])} · overrides en échec sur le "
                   f"Standard : {pct(indicators['taux_echec_standard'])} · {indicators['desactives']} désactivé(s) "
                   f"(A_REVOIR.md) · {indicators['faibles']} faible(s) · validation humaine : "
                   f"{pct(indicators['taux_validation_humaine'])}")
    st.dataframe([{k: v for k, v in row.items() if k != "tag"} for row in verified_rows], hide_index=True,
                 width="stretch", column_config={
                     "Build": st.column_config.LinkColumn("Build", display_text="Jenkins"),
                     "Statut": st.column_config.TextColumn(
                         "Statut", help="pertinent : passe sur le client, échoue sur le Standard (override) et "
                                        "mutation détectée ; faible : mutation non détectée ou passe sur le "
                                        "Standard ; invalide : échoue sur le client ; non_verifie : pas "
                                        "d'exécution (jamais compté pertinent) ; environnement : route absente, "
                                        "champ exigé ou version ; donnee_reference : code absent de "
                                        "l'environnement ; bug_applicatif : erreur serveur ; cascade : une mise "
                                        "en place de la feature a échoué avant lui ; deploiement : code ou "
                                        "personnalisation déployés en retard (extrait vérifié dans le log). "
                                        "Seuls invalide et faible sont corrigés ; rien n'est supprimé, les "
                                        "blocages hors test prouvés sont désactivés (A_REVOIR.md)."),
                     "Client": st.column_config.TextColumn("Client", width="small"),
                     "Standard": st.column_config.TextColumn("Standard", width="small"),
                     "Mutation": st.column_config.TextColumn("Mutation", width="small"),
                     "Statique": st.column_config.TextColumn("Statique", width="small"),
                 })
    # Autonomie : pas de jugement demandé (les choix de l'agent sont dans l'onglet « Décisions » du mode expert)
    sample = [] if cucumber_decisions.autonomous() else cucumber_verify.review_sample(state)
    if not sample:
        return
    unverified = sum(1 for item in sample if item["statut"] == "non_verifie")
    with st.expander(f"Revue humaine : échantillon de {len(sample)} scénario(s), dont {unverified} non "
                     f"vérifié(s) par l'exécution", expanded=True):
        by_tag = {row["tag"]: row for row in verified_rows}
        for item in sample:
            row = by_tag.get(item["tag"], {})
            with st.container(border=True):
                st.markdown(f"**{row.get('Scénario', item['id'])}** :gray[(lot {item['lot']}, {item['tag']}, "
                            f"{item['statut'].replace('_', ' ')})]")
                if item["statut"] == "non_verifie" and item.get("motif"):
                    st.caption(f"Non vérifié : {item['motif']}")
                st.caption(f"Différence avec le Standard : {row.get('Différence avec le Standard') or '—'} · "
                           f"Source : {row.get('Source') or '—'} · "
                           f"Inspiré de : {row.get('Inspiré du Standard') or '—'}")
                verdict = (state.get("verdicts") or {}).get(item["tag"])
                if verdict:
                    st.markdown(f":gray[Verdict : **{verdict['verdict'].replace('_', ' ')}**"
                                + (f" — {verdict['motif']}" if verdict.get("motif") else "") + "]")
                with st.container(horizontal=True, vertical_alignment="bottom"):
                    reason = st.text_input("Motif", key=f"verdict_motif_{item['tag']}",
                                           placeholder="Obligatoire si non pertinent")
                    if st.button("Pertinent", key=f"verdict_ok_{item['tag']}", icon=":material/thumb_up:"):
                        cucumber_verify.record_verdict(client, state, item, "pertinent", reason)
                        cucumber_tools.save_state(client, state)
                        st.rerun()
                    if st.button("Non pertinent", key=f"verdict_ko_{item['tag']}",
                                 icon=":material/thumb_down:", disabled=not reason.strip()):
                        cucumber_verify.record_verdict(client, state, item, "non_pertinent", reason)
                        cucumber_tools.save_state(client, state)
                        st.rerun()
        st.caption("Un verdict « Non pertinent » et son motif deviennent une consigne du projet, injectée "
                   "dans les lots des prochaines générations.")


def render_cucumber_generation(ctx: dict, state: dict, dependencies: dict = None) -> None:
    """Étape 4 : lots, contrôles, vérification par exécution, reprise, complément et patch."""
    client, ready = ctx["client"], ctx["ready"]
    if not state.get("lots"):
        st.info("Aucune génération : lance-la depuis l'écran principal (« Lancer » ou « Écrire les tests »).",
                icon=":material/science:")
        return
    pending = cucumber_tools.pending_lots(state)
    completable = cucumber_tools.completable_specifics(state)
    with st.container(horizontal=True):
        resume = st.button("Reprendre", icon=":material/play_arrow:", disabled=not (ready and pending),
                           help=f"{len(pending)} lot(s) non terminé(s) lors de la dernière génération."
                           if pending else "Aucun lot à reprendre.")
        complete = st.button("Compléter la génération", icon=":material/playlist_add:",
                             disabled=not (ready and completable),
                             help=f"{len(completable)} spécifique(s) non couvert(s) faute de step, d'endpoint, "
                                  f"d'interaction ou de vérification : repris dans de nouveaux lots (recettes de "
                                  f"test, synonymes), sans effacer les lots ni les commits précédents."
                             if completable else "Aucun spécifique à compléter.")
    if resume or complete:
        run_cucumber_generation(ctx, ["--resume"] if resume else ["--complete"])
        state = cucumber_tools.load_state(client)
        pending = cucumber_tools.pending_lots(state)
    render_cucumber_lots(state, pending, dependencies)
    render_cucumber_verification(client, state)
    # Patch d'initialisation : affiché une seule fois, avec le plan de génération (même section)
    if os.path.exists(cucumber_tools.patch_path(client)):
        patch_file = cucumber_tools.patch_path(client)
        generated_at = time.strftime("%d/%m/%Y %H:%M", time.localtime(os.path.getmtime(patch_file)))
        with st.container(border=True):
            st.markdown(f"**:material/description: Patch** `{patch_file}` :gray[(généré le {generated_at})]")
            with open(patch_file, "rb") as f:
                st.download_button("Télécharger le patch", f.read(), file_name=os.path.basename(patch_file),
                                   mime="text/x-diff", icon=":material/download:",
                                   key=f"cucumber_generation_patch_{client}")


def render_manual_correction(client: str, state: dict) -> None:
    """Signalement d'une correction faite à la main sur l'environnement : historisée, reprise dans le bilan."""
    with st.form(f"cucumber_manual_{client}", border=True):
        st.markdown("**:material/build_circle: Signaler une correction manuelle de l'environnement**")
        st.caption("Interdite dans la durée : le bilan indique comment la recréer dans l'init du projet.")
        description = st.text_area("Correction faite (donnée créée, paramétrage modifié…)", height=80)
        if st.form_submit_button("Signaler", icon=":material/flag:") and description.strip():
            cucumber_bilan.add_manual_correction(client, description)
            numero, analysis = latest_import_analysis(client)
            if analysis:
                refresh_bilan(client, analysis, state)
            st.rerun()


def render_cucumber_review(client: str, state: dict) -> None:
    """
    Étape 7 : bilan du dernier run importé (défauts en tête, corrigés, désactivés, doutes, corrections manuelles,
    prochaine action), signalement d'une correction manuelle, A_REVOIR.md et récapitulatif de couverture.
    """
    bilan = cucumber_bilan.latest_bilan(client)
    if bilan:
        with st.container(border=True):
            st.markdown(cucumber_bilan.bilan_markdown(bilan, level=4))
    render_manual_correction(client, state)
    review_file = os.path.join(cucumber_tools.worktree_dir(client), "A_REVOIR.md")
    coverage_file = cucumber_tools.coverage_path(client)
    if not bilan and not os.path.exists(review_file) and not os.path.exists(coverage_file):
        st.info("Aucun bilan : il est écrit après chaque import de run et à la fin d'une génération.",
                icon=":material/summarize:")
        return
    if os.path.exists(review_file):
        with st.expander("A_REVOIR.md (livré dans le patch)", icon=":material/rule:", expanded=not bilan):
            with open(review_file, "r", encoding="utf-8", errors="replace") as f:
                st.markdown(f.read())
    if os.path.exists(coverage_file):
        with st.expander("Récapitulatif de couverture"):
            with open(coverage_file, "r", encoding="utf-8", errors="replace") as f:
                st.markdown(f.read())


def render_configuration() -> None:
    """
    Page ⚙️ Configuration : Groundcover (accès à l'API, filtre des logs, serveur MCP) par le composant commun
    agent_socle.ihm_groundcover, écrit dans le .env de l'agent (ENV_PATH, lu par main.py). Variables transmises par le
    manager : lecture seule, jamais réécrites.
    """
    st.markdown("### :material/settings: Configuration de l'agent")
    st.caption(f"Valeurs enregistrées dans {os.path.abspath(ENV_PATH)} (lu par l'IHM et par main.py).")
    if config_commune.gerees():
        st.info("Transmises par le manager, prioritaires sur le .env et non modifiables ici : "
                + ", ".join(config_commune.gerees()) + ".", icon=":material/lock:")
    client = (st.session_state.get("cs_project") or st.session_state.get("cucumber_project") or "").strip()
    with st.form("configuration_groundcover"):
        valeurs = ihm_groundcover.champs_acces_api()
        effectif = cucumber_configuration.filtre(client)
        if effectif["source"] == "commun.toml":
            st.caption(f"Filtre vide : celui de l'application {client} dans commun.toml du manager est utilisé "
                       f"({effectif['valeur']}).")
        elif not effectif["valeur"]:
            st.caption("Sans filtre ici ni dans l'application du projet (commun.toml du manager), les logs "
                       "groundcover ne sont pas lus.")
        st.markdown("---")
        compte = os.getenv("CLAUDE_CONFIG_DIR", "").strip() or "dossier par défaut de Claude Code"
        valeurs.update(ihm_groundcover.champs_serveurs_mcp(compte=compte))
        envoye = st.form_submit_button("Enregistrer", type="primary", icon=":material/save:")
    a_ecrire = ihm_groundcover.valider(valeurs) if envoye else None
    if a_ecrire is not None:
        try:
            cucumber_configuration.enregistrer(ENV_PATH, a_ecrire)
        except ValueError as e:
            st.error(f"Configuration non enregistrée correctement : {e}.", icon=":material/error:")
        else:
            st.success("Configuration enregistrée.", icon=":material/check_circle:")
            st.rerun()
    # Boutons hors formulaire : « Se connecter à Groundcover » et « Tester »
    ihm_groundcover.etat_et_connexion()


if PAGE == "configuration":
    render_configuration()

# ---------------------------------------------------------
# ONGLET CUCUMBER : PARCOURS EN 7 ÉTAPES, DU CHOIX DES TÂCHES AU PATCH VERT
# ---------------------------------------------------------
if PAGE == "cucumber":
    render_simple_cucumber()

if PAGE == "cucumber-avance":
    st.markdown("### Tests Cucumber des fonctionnalités spécifiques")
    st.caption("Choisissez le projet : l'agent analyse le reste tout seul, sans rien modifier dans les dépôts. Les "
               "tests écrits sont livrés comme des modifications à télécharger : rien n'est envoyé.")
    if cucumber_verify.unverified_warning():
        st.warning(cucumber_verify.unverified_warning(), icon=":material/gpp_maybe:")
    render_write_pause()
    cucumber_ctx = cucumber_header()
    cucumber_client = cucumber_ctx["client"]
    render_cucumber_detection(cucumber_ctx)
    cucumber_inventory = cucumber_tools.load_inventory(cucumber_client) if cucumber_client else {}
    cucumber_profile_doc = cucumber_profile.load_profile(cucumber_client) if cucumber_client else {}
    cucumber_state = cucumber_tools.load_state(cucumber_client) if cucumber_client else {}
    cucumber_detected = cucumber_detection.load_detection(cucumber_client) if cucumber_client else {}
    cucumber_analysis = cucumber_journey.last_analysis(cucumber_client) if cucumber_client else {}
    cucumber_init_status = cucumber_detection.init_status(
        cucumber_detected.get("faits") or {}, cucumber_profile.effective_profile(cucumber_profile_doc),
        cucumber_client, cucumber_analysis,
        cucumber_import.imports_dir(cucumber_client) if cucumber_client else "")
    cucumber_dependencies = cucumber_detection.init_dependencies(cucumber_init_status,
                                                                 cucumber_detected.get("faits") or {})
    cucumber_rows = (cucumber_coverage.coverage_rows(cucumber_client, cucumber_inventory, cucumber_state)
                     if cucumber_inventory.get("specifiques") else [])
    cucumber_selected = current_selection(selection_candidates(cucumber_rows),
                                          selection_key(cucumber_client, cucumber_inventory))
    cucumber_ctx["rows"] = cucumber_rows
    cucumber_links_now = cucumber_links.current_links(cucumber_client) if cucumber_client else {}
    if cucumber_client and cucumber_rows:
        render_cucumber_simple(cucumber_ctx, cucumber_rows, cucumber_init_status)
    elif cucumber_client and cucumber_detected.get("statut") == "erreur":
        st.error(f"L'analyse automatique du projet a échoué : {cucumber_detected.get('cause') or 'cause inconnue'}",
                 icon=":material/error:")
    elif cucumber_client:
        st.info("Les fonctionnalités spécifiques du projet apparaîtront ici dès la fin de son analyse automatique.",
                icon=":material/hourglass_top:")
    if cucumber_client:
        st.divider()
        # Ouvert de lui-même quand une fiche, un filtre ou une préparation y est demandé
        detail_wanted = any(st.session_state.get(f"{k}_{cucumber_client}") for k in (
            "cucumber_card", "cucumber_filtre", "cucumber_init_demande"))
        if section("Détail du projet", ":material/list_alt:", f"detail_{cucumber_client}", detail_wanted):
            render_todo_banner(cucumber_ctx, cucumber_rows, cucumber_links_now, cucumber_init_status,
                               cucumber_detected)
            if cucumber_rows:
                render_zone_status(cucumber_ctx, cucumber_rows)
                render_zone_tasks(cucumber_ctx, cucumber_rows)
                render_zone_results(cucumber_ctx, cucumber_rows)
        if section("Mode expert", ":material/engineering:", f"expert_{cucumber_client}", False):
            render_expert(cucumber_ctx, {
                "rows": cucumber_rows, "links": cucumber_links_now, "inventory": cucumber_inventory,
                "state": cucumber_state, "profile_doc": cucumber_profile_doc, "detected": cucumber_detected,
                "init_status": cucumber_init_status, "dependencies": cucumber_dependencies,
                "analysis": cucumber_analysis})


# ---------------------------------------------------------
# ONGLET REVUE DE PR : RELIRE LES PULL REQUESTS DES COLLABORATEURS (BITBUCKET)
# ---------------------------------------------------------


# ---------------------------------------------------------
# ONGLET ASSISTANT : QUESTIONS LIBRES SUR LES FONCTIONNALITÉS ET LES RÉSULTATS
# ---------------------------------------------------------


# ---------------------------------------------------------
# ONGLET CONNAISSANCES PARTAGÉES : RECHERCHE, APERÇU, STATUT, IMPORT
# ---------------------------------------------------------

# Choix de la page enregistrés pour la reconnexion (.tmp/sessions/<auteur>/<agent>.json)
ihm.memoriser_contexte()
