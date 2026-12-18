import argparse
import contextlib
import csv
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
import requests
from dotenv import load_dotenv

from tools import (cucumber_cost,
    cucumber_lessons,
    cucumber_handover,
    cucumber_spec_memory,
    cucumber_prevention)
from agent_socle import env_tools, secret_tools
from tools import cucumber_env_diagnosis, cucumber_copied_config, cucumber_anticipation, cucumber_anticipation_code, cucumber_business_rules, cucumber_cleanup, cucumber_spare
from tools import (client_version,
    cucumber_a_revoir,
    cucumber_correctifs,
    cucumber_arbitrage,
    cucumber_compile,
    cucumber_db_proof,
    cucumber_fix_budget,
    cucumber_stray,
    cucumber_incidents,
    cucumber_init_fix,
    cucumber_isolation,
    cucumber_lock,
    cucumber_routes,
    cucumber_test_data,
    cucumber_test_selection,
    cucumber_jobs,
    cucumber_modules,
    cucumber_delivery,
    cucumber_library,
    cucumber_library_upgrade,
    standard_version,
    cucumber_bilan,
    cucumber_checks,
    cucumber_coverage,
    cucumber_data_rules,
    cucumber_disabled,
    cucumber_guard,
    cucumber_job,
    cucumber_decisions,
    cucumber_detection,
    cucumber_diagnostic,
    cucumber_failures,
    cucumber_environment,
    cucumber_rules,
    cucumber_run,
    cucumber_testability,
    cucumber_preflight,
    cucumber_results,
    cucumber_links,
    cucumber_server_logs,
    cucumber_import,
    cucumber_init,
    cucumber_recreation,
    cucumber_init_data,
    cucumber_initializers,
    cucumber_profile,
    cucumber_tools,
    cucumber_verify,
    cucumber_versions,
    cucumber_wait_steps,
    db_restore)
from agent_socle import (bitbucket_std,
    groundcover_tools,
    mcp_servers,
    db_tools,
    knowledge_tools,
    jenkins_tools,
    skills)
from agent_socle.jira_cli import attach_files, create_or_get_issue
from tools import cucumber_java21, cucumber_repo_setup, cucumber_simple, cucumber_simple_init
from tools import cucumber_init_studio
from tools import cucumber_agent_defects, cucumber_boucle_run, cucumber_une_par_une, cucumber_configuration, cucumber_working_memory, cucumber_data_isolation
from agent_socle import jira_guard, odatio_docs
from agent_socle.chemins import DATA_DIR
# Dossier des modules du socle (CLI lancées par Claude : db_tools, bitbucket_code, groundcover_tools…)
SOCLE_DIR = os.path.dirname(os.path.abspath(odatio_docs.__file__))
# Fonctions communes des CLI (Claude Code, prompts, tokens, doc ODATiO) et base REST Bitbucket : socle
from agent_socle import bitbucket_rest, cli
from agent_socle.cli import (_read_text,
    _env_int,
    claude_effort,
    render_prompt,
    odatio_docs_block,
    odatio_docs_tools,
    parse_claude_output,
    lean_session,
    budget_hit,
    claude_command,
    claude_env,
    usage_limit_hit,
    usage_limit_reset,
    report_token_usage,
    share_knowledge,
    ODATIO_DOCS_CLI,
    CLAUDE_MODEL_ENV,
    CLAUDE_EFFORT_ENV,
    ODATIO_DOCS_STEPS,
    format_jira_context,
    consult_knowledge,
    flush_knowledge_outbox,
    ticket_client,
    check_jira_untouched,
    _safe_memory,
    share_file,
    build_db_block)
# Dépôts de code partagés (Standard, client, Cucumber Standard) : socle
from agent_socle.depots import (STD_READER,
    STD_LOCAL_ROOT,
    BACKUP_DIR,
    odatio_version_from_pom,
    detect_odatio_version,
    _git_out,
    checkout_cucumber_std_ref,
    ensure_cucumber_std_repo,
    update_clone,
    sync_working_copy,
    fetch_age_minutes,
    std_fetch_max_age,
    ensure_local_repo)
from agent_socle.jira_tools import (fetch_application_tickets,
    find_jira_issue_by_summary,
    get_full_jira_issue_context,
    std_only_projects)
from agent_socle.memory_tools import get_capitalized_experience, save_cadrage_memory, save_patch_memory

# Force l'encodage UTF-8 sous Windows
if hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
if hasattr(sys.stderr, "buffer"):
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8")

# Lignes du .env en défaut : une phrase avec leurs numéros au lieu des avertissements bruts de python-dotenv
logging.getLogger("dotenv.main").setLevel(logging.ERROR)
load_dotenv(os.path.join(DATA_DIR, ".env"))  # .env de AGENT_DATA_DIR, jamais copié
if env_tools.check_env(".env"):
    print(f"[CONFIGURATION] ⚠️ {env_tools.check_line(env_tools.check_env('.env'))}")
# Messages Groundcover du socle : page Configuration d'agent-cucumber, même lancé hors de son IHM
cucumber_configuration.designer_page()


# ---------------------------------------------------------------------------
# Économie de tokens
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Modèles de prompts (prompts/*.md, personnalisables via PROMPTS_DIR)
# ---------------------------------------------------------------------------

DEFAULT_PROMPTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts")
cli.DEFAULT_PROMPTS_DIR = DEFAULT_PROMPTS_DIR  # puis les modèles communs du socle


def cucumber_budget() -> str:
    """CUCUMBER_MAX_BUDGET_USD (par appel) si c'est un montant positif, sinon '' (pas de --max-budget-usd)."""
    value = os.getenv("CUCUMBER_MAX_BUDGET_USD", "").strip().replace(",", ".")
    try:
        return value if value and float(value) > 0 else ""
    except ValueError:
        print(f"[CONFIG] ⚠️ CUCUMBER_MAX_BUDGET_USD='{value}' n'est pas un montant : pas de budget par appel.")
        return ""


# Lot Cucumber en cours d'exécution : chaque appel reçoit au plus son budget restant (cucumber_cost)
CURRENT_LOT = {"lot": None}


# ---------------------------------------------------------------------------
# Release note & base de données
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Connaissances partagées : dépôt des analyses produites (knowledge_tools), jamais bloquant
# ---------------------------------------------------------------------------


def inventory_markdown(client: str, specifics: dict) -> str:
    """Inventaire des spécifiques d'un client : un tableau id, libellé, type, couverture."""
    lines = [f"# Inventaire des spécifiques {client}", "", "| Spécifique | Libellé | Type | Couverture |",
             "|---|---|---|---|"]
    lines += [f"| {s['id']} | {str(s.get('libelle', '')).replace('|', '/')} | {s.get('type', '')} | {s.get('couverture', '')} |"
              for s in specifics.values()]
    return "\n".join(lines) + "\n"


def build_logs_block(python_exe: str, workspace_dir: str) -> str:
    """Bloc de prompt de la recherche en lecture seule dans les logs groundcover ('' si non configuré)."""
    if not groundcover_tools.configured():
        return ""
    cli = f'"{python_exe}" "{os.path.join(SOCLE_DIR, "groundcover_tools.py")}"'
    print(f"[LOGS] Recherche dans les logs groundcover activée (filtre {groundcover_tools.config()['filter']}).")
    return "\n" + render_prompt("logs_access", cli=cli, max_lines=groundcover_tools.MAX_LINES,
                                 max_minutes=int(groundcover_tools.MAX_WINDOW.total_seconds() // 60))


def build_mcp_logs_block(step: str, client: str, failures: list, build: str = "", console: str = "",
                         pod: dict = None) -> str:
    """
    Bloc de prompt Groundcover (serveur MCP) d'une étape de diagnostic ('' hors diagnostic ou si Groundcover n'est
    pas utilisable) : fenêtre de chaque échec (heure du step −30 s / +30 s), namespace et conteneur de l'application
    de test (profil du client, à défaut la console du build), pod du build (console).
    """
    if step not in mcp_servers.DIAGNOSTIC_STEPS:
        return ""
    reason = mcp_servers.unavailable_reason()
    if reason:
        if mcp_servers.settings()["active"]:
            print(f"[LOGS] Groundcover (MCP) non utilisé : {reason}.")
        return ""
    if not pod and not console and build:
        try:
            console = jenkins_tools.build_bytes(build, "consoleText").decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001 — console facultative : namespace et conteneur du profil suffisent
            print(f"[LOGS] Console du build illisible ({type(e).__name__}) : pod du build inconnu.")
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client)) if client else {}
    values = mcp_servers.prompt_values(failures, profile.get("logs_namespace", ""), profile.get("logs_conteneur", ""),
                                       pod or mcp_servers.pod_info(console), build)
    print(f"[LOGS] Groundcover (MCP, lecture seule) donné à l'étape {step} : {values['application']}.")
    return "\n" + render_prompt("logs_mcp_access", **values)


def server_log_contains(client: str, item: dict, proof: str) -> bool:
    """
    L'extrait `proof` cité par une correction figure-t-il dans les logs serveur du run du scénario `item` ?
    Relecture Groundcover bornée, en lecture seule (fenêtre de l'échec, pod du build) ; la réponse doit RECOPIER la
    ligne trouvée, vérifiée ici (jamais un simple oui). Groundcover indisponible : False.
    """
    block = build_mcp_logs_block("cucumber-verify-fix", client, [
        {"id": item.get("id", ""), "step": item.get("step", ""), "heure": item.get("heure", "")}],
        build=item.get("build", ""))
    if not block:
        return False
    prompt = (block + "\n\nTÂCHE (lecture seule, Groundcover seulement) : cherche dans les logs de l'application du "
              "run, fenêtre élargie à ±5 minutes autour de l'échec, la ligne qui contient cet extrait :\n"
              f"<<<{proof[:600]}>>>\nRecopie mot pour mot la ou les lignes trouvées (au plus 3) entre ```text et ```, "
              "rien d'autre. Aucune ligne trouvée : réponds AUCUNE.")
    returncode, output, usage, _ = run_claude(prompt, os.getenv("CUCUMBER_LOG_CHECK_MODEL", "sonnet"), [], [],
                                              lean=True, mcp_step="cucumber-verify-fix")
    report_token_usage(item.get("id", "")[:80], "cucumber-log-check", "sonnet", usage, len(prompt), returncode, "")
    found = " ".join(re.findall(r"```(?:text)?\s*(.*?)```", output or "", flags=re.S))
    return returncode == 0 and cucumber_diagnostic._normalize(proof) in cucumber_diagnostic._normalize(found)


def copied_reference_codes(schema: str) -> dict:
    """Codes de référence lus dans la copie (base des tests, lecture seule) : cucumber_copied_config.read_codes."""
    return cucumber_copied_config.read_codes(schema, cucumber_copied_config.copy_query)


def copied_connection_checker(client: str):
    """Steps de branchement dont la donnée existe dans la copie du client (cucumber_copied_config)."""
    return cucumber_copied_config.checker_for(cucumber_profile.effective_profile(cucumber_profile.load_profile(client)))


def run_restore_config(client: str, source_schema: str, target_schema: str, backup: str = "",
                       copied_reference: bool = False) -> int:
    """
    Recopie de la config client (base client en direct, schéma `source_schema`) dans le schéma des tests Cucumber
    `target_schema`, méthode du script de restauration de l'équipe (db_restore) ; `backup` : retour arrière vers une
    sauvegarde. Jamais pendant un build Jenkins des jobs Cucumber. Compte rendu dans le répertoire partagé.
    """
    if not (client and target_schema):
        print("[CONFIG CLIENT] ❌ Client et schéma cible obligatoires.")
        return 2
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))

    def busy() -> list:
        return jenkins_tools.busy_builds(jenkins_tools.exclusive_jobs(profile.get("run_job", "")))

    log = lambda message: print(f"[CONFIG CLIENT] {message}")  # noqa: E731
    if copied_reference:
        # Configuration copiée : seule cible admise, le schéma de test du profil ; instantané « référence » ensuite
        expected = cucumber_copied_config.test_schema(profile)
        if not cucumber_copied_config.active(profile) or target_schema.lower() != expected.lower():
            print(f"[CONFIG CLIENT] ❌ Copie de référence refusée : option « {cucumber_copied_config.LABEL} » "
                  f"inactive ou schéma cible {target_schema} différent du schéma de test du profil ({expected or '?'}).")
            return 2
        # Copie, instantané « référence », codes, branchements et empreinte de version (cucumber_copied_config)
        entry = cucumber_copied_config.make_reference(client, source_schema, target_schema, profile, log, busy,
                                                      on_copied=lambda: load_job_values(client, profile))
    else:
        entry = (db_restore.restore_backup(client, backup, target_schema, log, busy) if backup else
                 db_restore.restore_client_config(client, source_schema, target_schema, log, busy))
    print(f"[CONFIG CLIENT] {'✅' if entry['ok'] else '❌'} {entry['message']}")
    if entry.get("sauvegarde"):
        print(f"[CONFIG CLIENT] Sauvegarde du schéma d'avant : {entry['sauvegarde']}")
    share_knowledge(f"# {'Retour arrière' if backup else 'Recopie'} de la config client {client}\n\n"
                    f"- Date : {entry['date']}\n- Source : {entry['source']}\n- Cible : {entry['cible']}\n"
                    f"- Résultat : {'réussi' if entry['ok'] else 'échec'} — {entry['message']}\n"
                    + (f"- Sauvegarde du schéma d'avant : {entry['sauvegarde']}\n" if entry.get("sauvegarde") else ""),
                    client.upper(), "config-client-tests", f"Config client {client} dans le schéma {target_schema}",
                    client=client, tags=["cucumber", "base"])
    return 0 if entry["ok"] else 1


REVIEW_TOOLS = ["Read", "Grep", "Glob"]


def client_standard_version(client: str, client_root: str, std_root: str, fallback: str) -> str:
    """
    Version du Standard propre au client (tools/standard_version) : détectée dans le code de son application
    (origin/integration), ses derniers builds Jenkins et la bibliothèque de son dépôt Cucumber, enregistrée dans son
    profil ; un choix saisi dans le profil prime. Conflit ou aucune source : `fallback` (ODATIO_VERSION du .env ou
    pom du Standard), avec la question affichée.
    """
    cucumber_dirs = [path for name, path in cucumber_tools.git_repos(client_root).items()
                     if name.lower() == f"{cucumber_tools.java_package_segment(client)}-cucumber"]
    cucumber_dir = cucumber_dirs[0] if cucumber_dirs else ""
    document = cucumber_profile.load_profile(client)
    job = (cucumber_profile.effective_profile(document).get("run_job") or os.getenv("CUCUMBER_VERIFY_JOB", "")).strip()
    builds = jenkins_tools.recent_builds(job) if job and jenkins_tools.jenkins_configured() else []
    try:
        result = standard_version.detect(client_root, std_root, cucumber_dir, os.path.basename(cucumber_dir), builds)
    except bitbucket_std.BitbucketUnavailable as exc:
        # Standard illisible (réseau) : la détection n'est pas refaite, la version enregistrée du profil est gardée
        version, origin = standard_version.client_version(client, "")
        print(f"[VERSION STANDARD] ⚠️ Détection impossible ({exc}) : version enregistrée gardée "
              f"({version or 'aucune'}, {origin}).")
        return version or fallback
    standard_version.save(client, result)
    version, origin = standard_version.client_version(client, "")
    chosen = ((cucumber_profile.load_profile(client).get("saisi") or {}).get("server_version") or "").strip()
    print(f"[VERSION STANDARD] {standard_version.line(result, version if chosen else '')}")
    if version:
        return version
    print(f"[VERSION STANDARD] ⚠️ Repli global : {fallback} (ODATIO_VERSION du .env ou pom du Standard).")
    return fallback


def tests_fingerprint(worktree: str) -> str:
    """
    Empreinte des fichiers de test du worktree (src/test) : commit courant, fichiers modifiés ou nouveaux et leur
    contenu. Deux empreintes égales : aucune modification entre les deux (correction sans effet).
    """
    import hashlib
    digest = hashlib.sha256(_git_out(worktree, "rev-parse", "HEAD").encode())
    status = subprocess.run(["git", "-C", worktree, "status", "--porcelain=v1", "-uall", "--", "src/test"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    for line in sorted(l for l in status.splitlines() if l.strip()):
        digest.update(line.encode("utf-8", "replace"))
        path = os.path.join(worktree, *line[3:].strip().strip('"').split(" -> ")[-1].split("/"))
        if os.path.isfile(path):
            with open(path, "rb") as f:
                digest.update(f.read())
    return digest.hexdigest()


POSTMERGE_DIR = os.path.join(DATA_DIR, ".tmp", "postmerge")
POSTMERGE_SUMMARY = "[CUCUMBER] Adaptation des tests post-merge pour {source}"


def _git_auth_args(write: bool = False) -> list:
    """En-tête d'authentification Git : BITBUCKET_HTTP_TOKEN (lecture), BITBUCKET_WRITE_TOKEN pour `write` (pushes de
    l'onglet « Cucumber » sur <client>-cucumber)."""
    token = cucumber_repo_setup.write_token() if write else os.getenv("BITBUCKET_HTTP_TOKEN", "").strip()
    return ["-c", f"http.extraHeader=Authorization: Bearer {token}"] if token else []


def find_local_repo_dir(repo_slug: str, roots: list) -> str:
    """Retrouve le clone local d'un dépôt Bitbucket parmi les dossiers préparés par ensure_local_repo."""
    slug = repo_slug.strip().lower()
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        candidate = os.path.join(root, repo_slug)
        if os.path.isdir(os.path.join(candidate, ".git")):
            return candidate
        if os.path.isdir(os.path.join(root, ".git")):
            remote = subprocess.run(["git", "-C", root, "config", "--get", "remote.origin.url"],
                                    capture_output=True, text=True).stdout.strip().lower()
            if remote.rstrip("/").endswith(f"/{slug}.git") or remote.rstrip("/").endswith(f"/{slug}"):
                return root
    return ""


def resolve_cucumber_repo(local_client_repo: str) -> str:
    """
    Dépôt Cucumber du client : correspondance POSTMERGE_CUCUMBER_REPOS ("CLIENT=client-cucumber-2,AUTRE=...")
    sinon le dépôt '*cucumber*' du projet (le plus récent par son nom, ex. client-cucumber-2 > client-cucumber).
    """
    if not local_client_repo or not os.path.isdir(local_client_repo):
        return ""
    client = os.path.basename(local_client_repo.rstrip("\\/")).split("_", 1)[-1].upper()
    for entry in os.getenv("POSTMERGE_CUCUMBER_REPOS", "").split(","):
        if "=" in entry and entry.split("=", 1)[0].strip().upper() == client:
            return entry.split("=", 1)[1].strip()
    candidates = sorted(d for d in os.listdir(local_client_repo)
                        if "cucumber" in d.lower() and os.path.isdir(os.path.join(local_client_repo, d, ".git")))
    if candidates:
        print(f"[POST-MERGE] Dépôt Cucumber client détecté pour {client} : {candidates[-1]} (parmi {', '.join(candidates)})")
    return candidates[-1] if candidates else ""


def build_postmerge_diff(repo_dir: str, merge_commit: str, base_commit: str, label: str) -> dict:
    """git fetch + git diff du code fusionné ; le diff complet est écrit dans .tmp/postmerge/."""
    os.makedirs(POSTMERGE_DIR, exist_ok=True)
    subprocess.run(["git"] + _git_auth_args() + ["-C", repo_dir, "fetch", "--all", "--prune"],
                   capture_output=True, text=True)
    if subprocess.run(["git", "-C", repo_dir, "cat-file", "-e", f"{merge_commit}^{{commit}}"],
                      capture_output=True).returncode != 0:
        raise RuntimeError(f"Commit {merge_commit} introuvable dans {repo_dir} après git fetch.")

    # Bitbucket envoie 000… comme fromHash pour une branche créée : on compare alors au 1er parent
    if not base_commit or set(base_commit) == {"0"}:
        base_commit = f"{merge_commit}^1"

    def git_diff(*extra):
        return subprocess.run(["git", "-C", repo_dir, "diff", *extra, base_commit, merge_commit],
                              capture_output=True, text=True, encoding="utf-8", errors="replace").stdout

    diff_path = os.path.join(POSTMERGE_DIR, f"{label}-{merge_commit[:8]}.diff")
    with open(diff_path, "w", encoding="utf-8") as f:
        f.write(git_diff())
    return {"diff_path": diff_path, "stat": git_diff("--stat").strip(), "base": base_commit, "merge": merge_commit}


# Quota de session Claude atteint pendant cette exécution : la suite (corrections, livraison) ne peut plus aboutir
QUOTA = {"atteint": False}


def run_claude(*args, **kwargs):
    """agent_socle.cli.run_claude, en notant le quota de session atteint (QUOTA) pour toute l'exécution."""
    result = cli.run_claude(*args, **kwargs)
    if result[3]:
        QUOTA["atteint"] = True
    return result


def main():
    parser = argparse.ArgumentParser(description="Agent Cucumber - tests Cucumber des clients")
    parser.add_argument("--issue", default="", help="Clé du ticket Jira (ex: PROJ-123) ; inutile pour generate-cucumber-client")
    parser.add_argument("--project", default="", help="Clé du projet Jira (ex: PROJ) ; inutile pour generate-cucumber-client")
    parser.add_argument("--client-repo", default="", help="Chemin local ou URL du dépôt client")
    parser.add_argument("--std-repo", default="", help="Chemin local ou URL du dépôt socle standard")
    parser.add_argument("--step", choices=["generate-cucumber-client", "generate-cucumber-postmerge", "restore-config"], default="generate-cucumber-client", help="Étape du traitement (epic-cadrage : découpe une épopée en tâches enfants analysées ; besoin : reformulation du besoin et questions ouvertes ; cadrage-reponses : complète le cadrage avec les réponses de l'onglet Intégration ; generate-cucumber-client : patch de tests Cucumber couvrant tous les spécifiques d'un client)")
    parser.add_argument("--pr-url", action="append", default=[],
                        help="review-pr : adresse d'une pull request de la fonctionnalité (option répétable : toutes les "
                             "PR de la fonctionnalité sont relues ensemble)")
    parser.add_argument("--feature", default="", help="review-pr : ticket Jira de la fonctionnalité relue")
    parser.add_argument("--source-schema", default="", help="restore-config : schéma de la config client (base client)")
    parser.add_argument("--target-schema", default="", help="restore-config : schéma des tests Cucumber à remplacer")
    parser.add_argument("--backup", default="", help="restore-config : sauvegarde à remettre en place (retour arrière)")
    parser.add_argument("--copied-reference", action="store_true", help="restore-config : configuration copiée — copie dans le schéma de test des runs du profil puis instantané de référence")
    parser.add_argument("--question", default="", help="ask : question posée à l'assistant (onglet Assistant)")
    parser.add_argument("--answer-file", default="", help="ask : fichier où écrire la réponse")
    parser.add_argument("--no-init", action="store_true", help="generate-cucumber-client : aucune init lancée avant de juger les lots (données du client déjà présentes dans l'environnement des runs Jenkins)")
    parser.add_argument("--specifics", default="", help="generate-cucumber-client : ids des spécifiques à traiter, séparés par des virgules (défaut : non couverts et partiels de l'inventaire)")
    parser.add_argument("--resume", action="store_true", help="generate-cucumber-client : reprend les lots non terminés de la dernière génération")
    parser.add_argument("--reprise", action="store_true", help="generate-cucumber-client : relance --specifics déjà générés en reprenant leur test existant (vérification puis correction, jamais régénéré) ; un test déjà vert n'est pas relancé ; un spécifique sans test est généré en complément")
    parser.add_argument("--complete", action="store_true", help="generate-cucumber-client : complète la dernière génération (worktree et lots conservés) par de nouveaux lots pour --specifics, à défaut pour les spécifiques non couverts faute de step, d'endpoint, d'interaction ou de vérification")
    parser.add_argument("--taille-lot", type=int, default=0, help="generate-cucumber-client : nombre de spécifiques par lot pour cette exécution (0 = CUCUMBER_BATCH_SIZE, 3 par défaut)")
    parser.add_argument("--une-par-une", action="store_true", help="generate-cucumber-client : tâches de --specifics testées une par une (une exécution et un lot d'une seule tâche chacune, risque élevé d'abord ; tâches vertes, non testables, sans objet ou couvertes par une autre écartées), arrêt propre après la tâche en cours (onglet simplifié, « Tester tâche par tâche »)")
    parser.add_argument("--max-lots", type=int, default=0, help="generate-cucumber-client : nombre maximal de lots traités par cette exécution (0 = tous), les suivants restent à reprendre")
    parser.add_argument("--inventory-only", action="store_true", help="generate-cucumber-client : pré-calculs seuls (inventaire, catalogues, couverture), sans appel à Claude")
    parser.add_argument("--init-only", action="store_true", help="generate-cucumber-client : lot d'initialisation des données, en patch séparé, selon l'état détecté de l'init : absente, copie des Init_<MODULE> du Cucumber Standard pour ses modules ; incomplète, compléments seuls dans une nouvelle feature (jamais de réécriture ni de fichier protégé modifié) ; complète, rien. Sans appel à Claude, sauf steps du projet à écrire")
    parser.add_argument("--profile-only", action="store_true", help="generate-cucumber-client : détecte le profil client (racine et tag des features, init, clear, fichiers du module spécifique, runner, codes de référence, version de la bibliothèque) dans le dépôt <client>-cucumber, sans appel à Claude")
    parser.add_argument("--detect-only", action="store_true", help="generate-cucumber-client : détection automatique du projet (inventaire, profil client, faits de l'initialisation des données), mise en cache par empreinte des commits des dépôts et sautée si elle n'a pas changé ; lecture seule, sans appel à Claude")
    parser.add_argument("--align-library", action="store_true", help="generate-cucumber-client : bibliothèque Cucumber du pom.xml alignée sur la version du Standard du client (Jenkins, à défaut l'application) : seule la version change dans le pom, compilation corrigée dans les steps du projet, dry-run, puis (livraison autonome) runs de l'init et complet, promotion sans régression")
    parser.add_argument("--simple-depot", default="", choices=["", "verifier", "creer", "branche", "aligner"], help="generate-cucumber-client, onglet « Cucumber » simplifié, étape 2 : dépôt <client>-cucumber — constat, création (droits contrôlés), branche de la version, alignement validé de la bibliothèque et du runner, compilation")
    parser.add_argument("--anticipation", action="store_true", help="generate-cucumber-client : analyse statique d'anticipation (Studio à la version testée : variables d'entrée non déclarées, composants absents, XML), 0 token, sans run ; résultat dans anticipation.json")
    parser.add_argument("--simple-init", default="", choices=["", "auto", "verifier", "appliquer", "completer", "lancer", "corriger"], help="generate-cucumber-client, onglet « Cucumber » simplifié, étape 4 : init du client sur la branche de la version — clear déduit des routes de l'application à sa version, init du Standard adaptée ou init existante comparée, run Jenkins de l'init, correction connue proposée sur échec ; « auto » enchaîne tout (fichiers générés et poussés, init lancée sur Jenkins) jusqu'à une init verte")
    parser.add_argument("--java21", action="store_true", help="generate-cucumber-client : migration Java 21 du projet de tests (pom.xml seul, branche dédiée jamais fusionnée) et contrôle de non-régression : compilation et dry-run en Java 21, runs AVANT (application Java 11) et APRÈS (application Java 21), relance des écarts, rapport, PR proposée sans régression")
    parser.add_argument("--java21-avant", default="", help="--java21 : environnement AVANT confirmé, « composant_version=<v>;kis_version=<v> »")
    parser.add_argument("--java21-apres", default="", help="--java21 : environnement APRÈS confirmé, « composant_version=<v>;kis_version=<v> »")
    parser.add_argument("--module-tag", default="", help="generate-cucumber-client : module exclu du périmètre testé (ex. TMS) : son tag client est remplacé par @MODULE_EXCLU dans ses features (runs Jenkins lancés à la main), commit dédié et patch <client>-cucumber-module-<mod>-exclu.patch, sans appel à Claude")
    parser.add_argument("--module-tag-restore", action="store_true", help="avec --module-tag : opération inverse à la réactivation du module (@MODULE_EXCLU -> tag client), patch <client>-cucumber-module-<mod>-reactive.patch")
    parser.add_argument("--fix-client-tags", action="store_true", help="generate-cucumber-client : règle rétroactive « tag client » : ajoute le tag client au-dessus des scénarios actifs qui ne l'ont pas (scénarios désactivés exclus), commite dans le worktree, contrôle de nouveau et régénère le patch, sans appel à Claude")
    parser.add_argument("--detect-force", action="store_true", help="generate-cucumber-client --detect-only : détection refaite même si l'empreinte des commits n'a pas changé (profil corrigé)")
    parser.add_argument("--health-only", action="store_true", help="generate-cucumber-client : bilan de santé du dépôt <client>-cucumber avant génération (emplacement et tags des features, fichiers de données manquants, compilation et dry-run de toutes ses features), sans appel à Claude")
    parser.add_argument("--import-run", nargs="*", default=None, help="generate-cucumber-client : import d'un rapport d'exécution (console Jenkins, rapport Cucumber JSON, exports de logs serveur CSV), secrets masqués avant stockage, analysé sans appel à Claude")
    parser.add_argument("--import-url", default="", help="generate-cucumber-client : import d'un build Jenkins (console et rapports Cucumber JSON lus en mémoire), analysé sans appel à Claude")
    parser.add_argument("--patch-only", action="store_true", help="generate-cucumber-client : régénère seulement le patch <client>-cucumber.patch depuis l'espace de travail de l'agent (un commit, écart net avec la branche d'intégration actuelle), sans appel à Claude")
    parser.add_argument("--fix-init-from-import", type=int, default=0, help="generate-cucumber-client : l'init du run importé n° N échoue dans les compléments écrits par l'agent : il corrige ces fichiers seuls (contrôlés), puis rejoue l'init si CUCUMBER_AGENT_JENKINS=1, sinon livre <client>-cucumber-init-correction.patch")
    parser.add_argument("--modules-exclus", default=None, help="generate-cucumber-client : modules exclus du périmètre testé (codes séparés par des virgules, ex. TMS ; vide : aucun), transmis par l'IHM depuis le profil client ; enregistrés dans le profil s'ils en diffèrent, affichés en tête du journal")
    parser.add_argument("--from-import", type=int, default=0, help="generate-cucumber-client --complete : lots « correction » des échecs « test » des scénarios de l'agent de l'import n° N")
    parser.add_argument("--boucle-correction", action="store_true", help="generate-cucumber-client : boucle de correction autonome à partir de l'import --from-import (défaut : le dernier) : échecs dus à l'agent envoyés à agent-dev-tool-savoye, qui corrige le code et les prompts de l'agent et fusionne sur main ; régénération des seuls scénarios en échec, run de la feature, au plus CUCUMBER_BOUCLE_MAX_ITERATIONS fois (3). Lancée automatiquement à la fin d'un --run-jenkins (CUCUMBER_BOUCLE=0 la désactive)")
    parser.add_argument("--run-jenkins", action="store_true", help="generate-cucumber-client : pousse le worktree sur la branche lue par le job (profil), contrôle le commit, lance le job Jenkins du client, suit le build puis importe sa console et ses rapports (bilan)")
    parser.add_argument("--run-dry", action="store_true", help="generate-cucumber-client --run-jenkins : aperçu sans push ni lancement (0 token) — job, branche, rôles des paramètres, paramètres envoyés (secrets masqués) et nombre de tests attendus pour --run-tags")
    parser.add_argument("--run-no-push", action="store_true", help="generate-cucumber-client --run-jenkins : rien n'est commité ni poussé, le job exécute la branche telle qu'elle est sur le dépôt client (--run-branch, à défaut celle du profil) ; lecture seule")
    parser.add_argument("--run-branch", default="", help="generate-cucumber-client --run-jenkins --run-no-push : branche du dépôt client à exécuter (défaut : branche de travail du profil)")
    parser.add_argument("--run-tags", default="", help="generate-cucumber-client --run-jenkins : expression de tags ajoutée aux arguments du job (-Dcucumber.filter.tags, vide : tous les scénarios actifs)")
    parser.add_argument("--server-log", default="", help="generate-cucumber-client : export de logs serveur à contrôler (avec --log-scenario) : couvre-t-il l'heure du step en échec ? (l'outil d'export peut garder les seules lignes les plus récentes), sans appel à Claude")
    parser.add_argument("--log-scenario", default="", help="generate-cucumber-client --server-log : identifiant ou tag @agent_… du scénario en échec (dernière génération)")
    parser.add_argument("--init-modules", default="", help="generate-cucumber-client --init-only : modules retenus parmi WMS, TMS, OMS, séparés par des virgules (défaut : détectés dans les dépôts et l'inventaire du client)")
    parser.add_argument("--client-name", default="", help="generate-cucumber-client : nom du client, qui donne le dépôt cible <client>-cucumber (défaut : déduit de --client-repo)")
    parser.add_argument("--cucumber-std-repo", default="", help="Dépôt du Cucumber Standard : URL Bitbucket (navigation ou clonable) ou chemin d'un clone local (défaut : BITBUCKET_CUCUMBER_STD_REPO)")
    parser.add_argument("--feedback", default="", help="Remarques de l'utilisateur pour la révision")
    # Les tests Cucumber sont désormais traités après merge, par le ticket SPEC [CUCUMBER] (generate-cucumber-postmerge)
    parser.add_argument("--generate-cucumber", action="store_true", default=False, help="Réactiver ponctuellement la génération des tests Cucumber avec le patch")
    parser.add_argument("--skip-cucumber", dest="generate_cucumber", action="store_false", help="Désactiver la génération des tests Cucumber (comportement par défaut)")
    parser.add_argument("--db-schema", default="", help="Schéma de la base client consultable en lecture seule par l'agent (vide = pas d'accès base)")
    parser.add_argument("--application", default="", help="Étapes besoin et generate-cucumber-client : Projet / Application dont les tickets servent de référence, séparés par des virgules (étape besoin, défaut : valeur du champ JIRA_APPLICATION_FIELD du ticket)")
    parser.add_argument("--epic-task-type", default=os.getenv("JIRA_EPIC_TASK_ISSUE_TYPE", ""), help="Type des tâches créées sous une épopée (défaut : premier type existant du projet parmi Tâche, Task, Development, Story)")

    postmerge = parser.add_argument_group("Post-merge (--step generate-cucumber-postmerge, déclenché par webhook_server.py)")
    postmerge.add_argument("--repo-slug", default="", help="Dépôt Bitbucket fusionné (ex: odatio-client)")
    postmerge.add_argument("--merge-commit", default="", help="Commit de merge (ou toHash du push)")
    postmerge.add_argument("--base-commit", default="", help="Commit de référence du diff (défaut : 1er parent du merge)")
    postmerge.add_argument("--source-branch", default="")
    postmerge.add_argument("--target-branch", default="")
    postmerge.add_argument("--cucumber-repo", default="", help="Dépôt Cucumber client (défaut : POSTMERGE_CUCUMBER_REPOS puis détection automatique)")
    postmerge.add_argument("--cucumber-base-branch", default=os.getenv("POSTMERGE_CUCUMBER_BASE_BRANCH", "integration"))
    postmerge.add_argument("--jira-target-project",
                           default=os.getenv("POSTMERGE_JIRA_PROJECT", "").strip() or os.getenv("JIRA_PROJECT_KEY", "").strip())
    # Composant ou équipe Atlassian des tickets créés (post-merge et tâches d'épopée)
    postmerge.add_argument("--jira-component", default=os.getenv("POSTMERGE_JIRA_COMPONENT", "").strip())
    postmerge.add_argument("--jira-label", default=os.getenv("POSTMERGE_JIRA_LABEL", "").strip())

    args = parser.parse_args()
    if args.step == "restore-config":
        sys.exit(run_restore_config(args.client_name.strip().lower(), args.source_schema.strip(),
                                    args.target_schema.strip(), args.backup.strip(), args.copied_reference))
    is_postmerge = args.step == "generate-cucumber-postmerge"
    if is_postmerge:
        if not (args.repo_slug and args.merge_commit):
            parser.error("--repo-slug et --merge-commit sont obligatoires pour generate-cucumber-postmerge")
        if not args.jira_target_project:
            parser.error("Projet Jira des tickets post-merge inconnu : renseignez POSTMERGE_JIRA_PROJECT ou JIRA_PROJECT_KEY "
                         "(onglet Configuration)")
        args.generate_cucumber = True
    # Couverture Cucumber d'un client : pas de ticket Jira, un identifiant de travail CUCUMBER-<CLIENT>
    is_cucumber_client = args.step == "generate-cucumber-client"
    if is_cucumber_client:
        args.client_name = (args.client_name.strip().lower() or cucumber_tools.client_name_from_repo(
            args.client_repo or os.getenv("BITBUCKET_CLIENT_REPO_PATH", "")))
        if not args.client_name:
            parser.error("Nom du client inconnu : passez --client-name ou --client-repo")
        args.issue = args.issue or cucumber_tools.work_id(args.client_name)
        # Mode « standard + import » (défaut) : réglages qui supposaient une base client ramenés à leur défaut sans
        # copie, sauf réglage explicite (CLAUDE.md § 11)
        mode_defaults = cucumber_copied_config.apply_mode_defaults(
            cucumber_profile.effective_profile(cucumber_profile.load_profile(args.client_name)))
        if mode_defaults:
            print("[MODE] Init standard (sans base client) : "
                  + ", ".join(f"{k}={v}" for k, v in sorted(mode_defaults.items())))
        # Filtre des logs groundcover : à défaut du .env, celui de l'application dans commun.toml du manager
        if cucumber_configuration.appliquer_filtre(args.client_name):
            print(f"[LOGS] Filtre groundcover de l'application {args.client_name} (commun.toml) : "
                  f"{os.environ[cucumber_configuration.FILTER_ENV]}.")
        args.project = args.project or args.client_name.upper()
        args.generate_cucumber = True
        if args.une_par_une:
            # La série ne prend pas le verrou du client : chacune de ses exécutions (une par tâche) le prend
            sys.exit(cucumber_une_par_une.main(args))
        if args.boucle_correction:
            # La boucle ne prend pas le verrou du client : chacune de ses étapes est un processus main.py qui le prend
            sys.exit(cucumber_boucle_run.main(args))
        apply_excluded_modules(args.client_name, args.modules_exclus)
        # Une seule génération à la fois par client : une seconde recréerait le worktree pendant la première
        if not cucumber_lock.read_only(args):
            locked, reason = cucumber_lock.acquire(args.client_name, " ".join(sys.argv[1:]))
            if not locked:
                print(f"[CUCUMBER] ⛔ Client {args.client_name} : {reason}. Attendez sa fin ou arrêtez-la avant "
                      f"d'en lancer une autre.")
                sys.exit(3)
    elif not (args.issue.strip() and args.project.strip()):
        parser.error("--issue et --project sont obligatoires pour cette étape")

    target_issue = args.issue.strip().upper()
    target_project = args.project.strip().upper()
    flush_knowledge_outbox()


    workspace_dir = DATA_DIR  # fichiers produits et .tmp : AGENT_DATA_DIR
    python_exe = sys.executable

    # Rédaction du besoin et complément du cadrage par les réponses : Jira et fichiers locaux seulement, aucun dépôt
    is_besoin = args.step == "besoin"
    is_cadrage_answers = args.step == "cadrage-reponses"
    jira_only = is_besoin or is_cadrage_answers
    local_std_repo = local_client_repo = local_cucumber_std_repo = ""
    odatio_version, branch_rule, repo_scope = "non requise", "", ""
    remote_code = False
    conventions_path = ""
    std_repo_arg = args.std_repo or os.getenv("BITBUCKET_STD_REPO_PATH", "").strip()
    if not std_repo_arg:
        print("❌ Dépôt du socle Standard non configuré : renseignez BITBUCKET_STD_REPO_PATH (onglet Configuration) "
              "ou passez --std-repo.")
        sys.exit(2)
    conventions_path = (os.getenv("DEV_CONVENTIONS_PATH", "").strip()
                        or os.path.join(workspace_dir, "odatio-specific-code-conventions-dev.md"))

    # 1. Dépôt Socle Standard. Client Cucumber et Standard projet Bitbucket : lu par l'API (tools/bitbucket_std),
    # sans fetch ici ; les clones (génération) ne sont récupérés qu'après, pour les seuls dépôts utiles au client
    std_key = bitbucket_std.project_key(std_repo_arg)
    remote_std = bool(is_cucumber_client and args.client_name and std_key and os.getenv("BITBUCKET_URL", "").strip())
    # Ticket du socle seul (STD_ONLY_PROJECTS, ex. OXY) : code du Standard lu à jour dans Bitbucket par l'agent
    # (tools/bitbucket_code.py), aucune copie locale ; seul le dépôt modifié au patch est copié (checkout)
    std_only_ticket = target_project.upper() in std_only_projects() or args.client_repo == "STD_ONLY"
    remote_code = bool(std_only_ticket and not is_cucumber_client and std_key
                       and os.getenv("BITBUCKET_URL", "").strip())
    # Cadrage d'un ticket client : Standard et dépôt client lus dans Bitbucket (API REST), aucun clone ni fetch ;
    # Bitbucket non configuré ou illisible : copies locales comme avant, mode annoncé dans le journal
    client_repo_arg = args.client_repo or os.getenv("BITBUCKET_CLIENT_REPO_PATH", "")
    cadrage_remote = {}
    if remote_code:
        STD_READER[0] = bitbucket_std.RemoteStandard(std_key)
        local_std_repo = os.path.join(workspace_dir, ".tmp", f"std_{std_key}_travail")
        os.makedirs(local_std_repo, exist_ok=True)  # dossier d'écriture de l'agent (add-dir) avant tout checkout
        print(f"[STANDARD] Code du Standard lu à jour dans Bitbucket (projet {std_key}, API REST) : aucune copie "
              f"locale ; seul le dépôt modifié au patch est copié dans {local_std_repo}.")
    elif remote_std:
        STD_READER[0] = bitbucket_std.RemoteStandard(std_key)
        local_std_repo = os.path.join(workspace_dir, ".tmp", f"std_{std_key}")
        print(f"[STANDARD] Code du Standard lu dans Bitbucket (projet {std_key}, API REST) : aucun fetch préalable.")
    else:
        local_std_repo = ensure_local_repo(std_repo_arg, "std")
        STD_READER[0] = local_std_repo
    STD_LOCAL_ROOT[0] = local_std_repo

    # 2. Détection de la version Odatio (repli global ; un client Cucumber a la sienne, voir plus bas). Version du
    # client choisie dans « Données du projet » : tout en est déduit, ODATIO_VERSION du .env n'est pas lu
    local_cucumber_std_repo = ""
    chosen_version = (client_version.chosen(cucumber_profile.load_profile(args.client_name))
                      if is_cucumber_client and args.client_name else {})
    if (chosen_version.get("standard") or {}).get("version"):
        odatio_version = chosen_version["standard"]["version"]
        cucumber_tools.CLIENT_VERSION_REF[0] = client_version.client_git_ref(
            cucumber_profile.load_profile(args.client_name))
        print(f"[VERSION CLIENT] {client_version.line(chosen_version)}")
        for warning in chosen_version.get("avertissements") or []:
            print(f"[VERSION CLIENT] ⚠️ {warning}")
    else:
        odatio_version = detect_odatio_version(local_std_repo)

    # 3. Dépôt Client & Règles de branches
    if target_project.upper() in std_only_projects() or args.client_repo == "STD_ONLY":
        print(f"ℹ️ Projet {target_project} (STD_ONLY_PROJECTS) : socle Standard uniquement (branche dev).")
        local_client_repo = ""
        branch_rule = f"Projet {target_project} : utilise la branche de base 'dev' sur le socle Standard. Branche de travail : '{target_issue}_dev_...'."
        repo_scope = f"Explore le code source UNIQUEMENT dans le socle standard '{local_std_repo}'."
        if remote_code:
            code_cli = f'"{python_exe}" "{os.path.join(SOCLE_DIR, "bitbucket_code.py")}"'
            branch_rule = (f"Projet {target_project} : branche de base du Standard « dev » (à défaut « development », "
                           f"puis la branche par défaut du dépôt, résolue par l'outil ci-dessous). Branche de "
                           f"travail : '{target_issue}_dev_...'.")
            repo_scope = render_prompt("std_bitbucket_code", cli=code_cli, work_root=local_std_repo)
    else:
        branch_rule = f"Projet '{target_project}' : la branche de base sur le dépôt client est 'integration'. Branche de travail : '{target_issue}_dev_...'."
        local_client_repo = ensure_local_repo(client_repo_arg, "client")
        repo_scope = f"Explore le code source dans le socle '{local_std_repo}' et dans le dépôt client '{local_client_repo}'."

    # 4. Version du Standard propre au client Cucumber (profil client), puis Standard et Cucumber Standard placés
    # sur la référence de cette version
    if is_cucumber_client and local_client_repo and args.client_name:
        odatio_version = client_standard_version(args.client_name, local_client_repo, STD_READER[0] or local_std_repo,
                                                 odatio_version)
        cucumber_tools.STD_VERSION[0] = odatio_version
    if remote_std:
        if args.fix_init_from_import or args.simple_init or args.simple_depot or args.anticipation:
            # Correction de l'init, étapes 2 et 4 de l'onglet simplifié : code du Standard lu dans Bitbucket
            # (clear, contribs, modules déployés), aucun clone ni fetch du projet du Standard
            print("[STANDARD] Standard lu dans Bitbucket (API REST) : aucun clone ni fetch du projet du Standard.")
        else:
            # Génération : clones nécessaires (exploration du code), limités aux dépôts utiles au client
            try:
                deployed = cucumber_jobs.deployed_modules(local_client_repo, STD_READER[0], odatio_version)
                useful = bitbucket_std.repos_for_client(STD_READER[0].repos(), deployed)
            except bitbucket_std.BitbucketUnavailable as exc:
                print(f"[STANDARD] ⚠️ Modules déployés illisibles ({exc}) : tous les dépôts du Standard récupérés.")
                useful = None
            local_std_repo = ensure_local_repo(std_repo_arg, "std", only=useful)
            STD_LOCAL_ROOT[0] = local_std_repo
    if args.generate_cucumber:
        cucumber_std_url = args.cucumber_std_repo.strip() or os.getenv("BITBUCKET_CUCUMBER_STD_REPO", "")
        local_cucumber_std_repo, _ = ensure_cucumber_std_repo(cucumber_std_url, odatio_version)
    else:
        print("\n[CUCUMBER STD] Génération des tests Cucumber désactivée par l'utilisateur.")

    cucumber_instruction = ""
    if args.generate_cucumber:
        if local_cucumber_std_repo:
            cucumber_instruction = "\n" + render_prompt("cucumber_enabled", odatio_version=odatio_version,
                                                        local_cucumber_std_repo=local_cucumber_std_repo,
                                                        local_client_repo=local_client_repo)
    else:
        cucumber_instruction = "\n" + render_prompt("cucumber_disabled")
    token_saving_rules = "\n" + render_prompt("token_saving_rules")

    # Besoin initial Jira : sert à retrouver les tickets similaires et à capitaliser
    jira_context = {} if is_cucumber_client else get_full_jira_issue_context(
        target_issue, exclude_sections=())
    if jira_context.get("error"):
        print(f"[MÉMOIRE] Contexte Jira indisponible : {jira_context['error']}")
        jira_context = {}

    # Récupération des retours d'expérience et leçons mémorisées (taille plafonnée : MEMORY_MAX_CHARS, 0 = désactivé)
    memory_max_chars = _env_int("MEMORY_MAX_CHARS", 6000)
    try:
        capitalized_exp = get_capitalized_experience(
            target_project,
            component_name=jira_context.get("components", []),
            query_text=f"{jira_context.get('summary', '')}\n{jira_context.get('description', '')[:3000]}",
            exclude_issue_key=target_issue,
            max_chars=memory_max_chars,
        ) if memory_max_chars and not (jira_only or is_cucumber_client) else ""
    except Exception as e:
        print(f"[MÉMOIRE] ⚠️ Lecture de la mémoire impossible ({e})")
        capitalized_exp = ""
    capitalization_block = f"\n{capitalized_exp}\n" if capitalized_exp else ""
    if capitalized_exp:
        print(f"[MÉMOIRE] Retours d'expérience injectés dans le prompt ({len(capitalized_exp)} caractères).")
    else:
        print("[MÉMOIRE] Aucun retour d'expérience pertinent trouvé.")

    # Connaissances partagées : analyses antérieures du projet et du sujet, injectées comme données à vérifier
    # (la génération Cucumber d'un client consulte les siennes dans run_cucumber_client)
    shared = {"bloc": "", "documents": []} if is_cucumber_client else consult_knowledge(
        target_project, client=ticket_client(args, target_project), tickets=[target_issue],
        composants=jira_context.get("components", []),
        query_text=f"{jira_context.get('summary', '')}\n{jira_context.get('description', '')[:3000]}")
    knowledge_block = f"\n{shared['bloc']}\n" if shared["bloc"] else ""

    cadrage_file = f"{target_issue}-cadrage.md"
    release_note_file = f"{target_issue}-release-note.md"
    cadrage_before_run = _read_text(cadrage_file)
    epic_previous_manifest = {}
    run_started_at = time.time()

    # Accès base en lecture seule (cadrage, refine, patch) ; le mot de passe reste dans le .env
    db_block = "" if is_postmerge or jira_only else build_db_block(args.db_schema.strip(), python_exe, workspace_dir,
                                                                    step=args.step)

    # Contexte Jira injecté dans le cadrage : l'agent ne réinterroge Jira que si une information manque
    jira_context_block = format_jira_context(jira_context, _env_int("JIRA_CONTEXT_MAX_CHARS", 12000))
    if jira_context_block:
        print(f"[JIRA] Contexte du ticket injecté dans le prompt ({len(jira_context_block)} caractères).")
        jira_fetch_step = (
            f"Le contexte Jira du ticket {target_issue} (description, Épopée, COST) est fourni ci-dessous : n'interroge Jira "
            f"QUE si une information manque (Épopée ou COST absents alors qu'attendus, texte signalé TRONQUÉ). Dans ce cas, "
            f"récupère uniquement l'élément manquant, par exemple :\n"
            f"   \"{python_exe}\" -c \"from agent_socle.jira_tools import get_jira_issue_details; print(get_jira_issue_details('<CLÉ>'))\"\n"
            f"{jira_context_block}"
        )
    else:
        jira_fetch_step = f"Récupère les détails du ticket Jira cible {target_issue}."

    release_note_step = render_prompt("release_note", release_note_file=release_note_file).strip()
    # Documentation développeur ODATiO : analyse, cadrage, chiffrage et patch (hors génération Cucumber d'un client)
    docs_block = "" if is_cucumber_client or args.step not in ODATIO_DOCS_STEPS else odatio_docs_block(
        python_exe, ODATIO_DOCS_STEPS[args.step])

    # Variables communes des modèles de prompts (prompts/*.md)
    prompt_values = {
        "token_saving_rules": token_saving_rules, "capitalization_block": capitalization_block, "db_block": db_block,
        "knowledge_block": knowledge_block, "odatio_docs_block": docs_block,
        "target_issue": target_issue, "target_project": target_project, "conventions_path": conventions_path,
        "branch_rule": branch_rule, "repo_scope": repo_scope, "jira_fetch_step": jira_fetch_step,
        "cucumber_instruction": cucumber_instruction, "release_note_step": release_note_step,
        "local_client_repo": local_client_repo, "local_cucumber_std_repo": local_cucumber_std_repo,
        "odatio_version": odatio_version,
    }

    if is_cucumber_client and args.simple_depot:
        # Étape 2 de l'onglet simplifié : le dépôt <client>-cucumber peut ne pas encore exister
        sys.exit(run_simple_depot(args.client_name, args.client_repo or os.getenv("BITBUCKET_CLIENT_REPO_PATH", ""),
                                  local_client_repo, args.simple_depot, args.cucumber_base_branch))
    elif is_cucumber_client and args.anticipation:
        result = run_anticipation(args.client_name, local_client_repo, force=True)
        sys.exit(0 if result else 2)
    elif is_cucumber_client and args.simple_init:
        if args.simple_init == "auto":
            sys.exit(run_simple_init_auto(args.client_name, local_client_repo, local_cucumber_std_repo,
                                          STD_READER[0] or STD_LOCAL_ROOT[0], odatio_version))
        sys.exit(run_simple_init(args.client_name, local_client_repo, local_cucumber_std_repo,
                                 STD_READER[0] or STD_LOCAL_ROOT[0], odatio_version, args.simple_init))
    elif is_cucumber_client:
        client_name = args.client_name
        if not local_client_repo:
            print("❌ Dépôt client non renseigné : passez --client-repo ou renseignez BITBUCKET_CLIENT_REPO_PATH.")
            sys.exit(2)
        if not local_cucumber_std_repo:
            print("❌ Dépôt Cucumber Standard indisponible : vérifiez --cucumber-std-repo ou BITBUCKET_CUCUMBER_STD_REPO (URL, ex. "
                  "https://git.kiscloud.io/scm/component-qa/cucumber.git) et BITBUCKET_HTTP_TOKEN.")
            sys.exit(2)
        args.cucumber_repo, cucumber_repo_dir = resolve_client_cucumber_repo(client_name, local_client_repo,
                                                                             args.cucumber_repo.strip())
        if not cucumber_repo_dir:
            print(f"❌ Dépôt Cucumber client '{args.cucumber_repo}' introuvable dans {local_client_repo}. Il n'est pas "
                  f"créé automatiquement : créez-le dans Bitbucket ou passez --cucumber-repo.")
            sys.exit(2)
        print(f"[CUCUMBER] Dépôt Cucumber client : {args.cucumber_repo} ({cucumber_repo_dir})")
        # Seul dépôt autorisé en écriture : celui du profil client (adresse relevée sur son clone, sauf saisie)
        allowed = cucumber_delivery.register_repo(client_name, cucumber_repo_dir)
        if allowed:
            print(f"[LIVRAISON] Seul dépôt autorisé en écriture : {cucumber_delivery.normalize_url(allowed)}")
        # Droits du jeton : lecture seule partout, écriture seulement sur les dépôts *-cucumber
        scope = cucumber_delivery.token_scope()
        if scope.get("ok") is not True:
            print(f"[LIVRAISON] {cucumber_delivery.token_scope_line(scope)}")
        if cucumber_delivery.apply_identity():
            print(f"[LIVRAISON] Commits de l'agent au nom du compte technique {os.getenv('AGENT_GIT_NAME')}"
                  + (f", lancés par {cucumber_delivery.launched_by()}" if cucumber_delivery.launched_by() else ""))
        # Pré-calculs en Python puis génération par lots : un appel Claude neuf par lot
        sys.exit(run_cucumber_client(args, target_issue, local_client_repo, local_std_repo, local_cucumber_std_repo,
                                     odatio_version, cucumber_repo_dir, token_saving_rules, python_exe,
                                     workspace_dir))
    elif is_postmerge:
        merged_repo_dir = find_local_repo_dir(args.repo_slug, [local_client_repo, local_std_repo])
        args.cucumber_repo = args.cucumber_repo or resolve_cucumber_repo(local_client_repo)
        cucumber_repo_dir = find_local_repo_dir(args.cucumber_repo, [local_client_repo]) if args.cucumber_repo else ""
        if not merged_repo_dir:
            print(f"❌ Dépôt fusionné '{args.repo_slug}' introuvable localement ({local_client_repo} / {local_std_repo}).")
            sys.exit(2)
        if not cucumber_repo_dir:
            print(f"❌ Dépôt Cucumber client '{args.cucumber_repo or '*cucumber*'}' introuvable dans {local_client_repo}. "
                  f"Renseignez POSTMERGE_CUCUMBER_REPOS (ex: CLIENT=client-cucumber-2).")
            sys.exit(2)
        try:
            merge_diff = build_postmerge_diff(merged_repo_dir, args.merge_commit, args.base_commit, target_issue)
        except RuntimeError as e:
            print(f"❌ {e}")
            sys.exit(2)
        print(f"[POST-MERGE] Diff {merge_diff['base']}..{merge_diff['merge']} écrit dans {merge_diff['diff_path']}")

        client_name = os.path.basename(local_client_repo.rstrip("\\/")).split("_", 1)[-1].upper() if local_client_repo else "STD"
        postmerge_summary = POSTMERGE_SUMMARY.format(source=target_issue)
        description_file = os.path.join(workspace_dir, f"{target_issue}-postmerge-cucumber.md")
        jira_cli = os.path.join(SOCLE_DIR, "jira_cli.py")
        worktree_root = os.path.join(POSTMERGE_DIR, "worktrees")
        source_title = jira_context.get("summary", "") or "(ticket source introuvable dans Jira)"

        prompt = render_prompt(
            "postmerge", **prompt_values,
            source_title=source_title, repo_slug=args.repo_slug, merged_repo_dir=merged_repo_dir,
            source_branch=args.source_branch or "?", target_branch=args.target_branch or "?",
            merge_base=merge_diff["base"], merge_commit=merge_diff["merge"], diff_path=merge_diff["diff_path"],
            diff_stat=merge_diff["stat"] or "(diff vide)", cucumber_repo_dir=cucumber_repo_dir,
            cucumber_repo=args.cucumber_repo, cucumber_base_branch=args.cucumber_base_branch,
            cucumber_std_repo_label=local_cucumber_std_repo or "non disponible", client_name=client_name,
            description_file=description_file, python_exe=python_exe, jira_cli=jira_cli,
            jira_target_project=args.jira_target_project, postmerge_summary=postmerge_summary,
            jira_component=args.jira_component, jira_label=args.jira_label,
            worktree_root=worktree_root, workspace_dir=workspace_dir,
        )

    # Modèle de prompt sans ${knowledge_block} (prompt personnalisé, besoin...) : le bloc est ajouté en fin de prompt
    if shared["bloc"] and shared["bloc"] not in prompt:
        prompt += knowledge_block
    # Même repli pour la consigne de la doc ODATiO (cadrage_reponses.md, prompts personnalisés)
    if docs_block and docs_block.strip() not in prompt:
        prompt += docs_block
    # Socle seul lu dans Bitbucket : la consigne d'accès au code vaut pour toutes les étapes (patch compris)
    if not jira_only and remote_code and repo_scope not in prompt:
        prompt += "\n\n=== CODE DU STANDARD ===\n" + repo_scope
    print(f"=== Exécution Étape: {args.step.upper()} ===")
    print(f"Projet Jira          : {target_project}")
    print(f"Ticket Cible         : {target_issue}")
    print(f"Version Odatio       : {odatio_version}")
    print(f"Génération Cucumber  : {'Oui' if args.generate_cucumber else 'Non'}")
    print(f"Dépôt Cucumber Std   : {local_cucumber_std_repo if local_cucumber_std_repo else ('Désactivé' if not args.generate_cucumber else 'Non configuré')}")

    claude_model = os.getenv(CLAUDE_MODEL_ENV[args.step], "").strip()
    claude_effort_level = claude_effort(CLAUDE_EFFORT_ENV[args.step])
    print(f"Modèle Claude        : {claude_model or 'défaut de Claude Code'} | "
          f"Effort : {claude_effort_level or 'défaut de Claude Code'}")
    print(f"Taille du prompt     : {len(prompt)} caractères")

    add_dirs = [workspace_dir] + [d for d in (local_std_repo, local_client_repo, local_cucumber_std_repo)
                                  if d and os.path.exists(d)]
    claude_extra = knowledge_tools.read_only_args() if shared["documents"] else ()
    claude_environment = None
    jira_before = {}
    jira_keys = []
    # Analyse non validée : aucune écriture Jira possible pour l'agent, descriptions relevées avant et après
    if jira_guard.applies(args.step):
        claude_extra = jira_guard.claude_args(workspace_dir, claude_extra)
        claude_environment = jira_guard.sandbox_env(claude_env())
        jira_keys = jira_guard.watched_keys(target_issue, args.step, epic_previous_manifest)
        jira_before = jira_guard.snapshot(jira_keys, args.step)
        print(f"[JIRA] Lecture seule pour l'agent pendant l'étape {args.step} (aucun outil ni jeton d'écriture) ; "
              f"descriptions relevées : {', '.join(jira_keys)}.")
        if jira_guard.unreadable(jira_before):
            print(f"[JIRA] ⚠️ État Jira illisible avant l'étape ({', '.join(jira_guard.unreadable(jira_before))}) : "
                  f"contrôle impossible pour ces éléments.")
    returncode, stdout_output, token_usage, session_limit_hit = run_claude(
        prompt, claude_model, add_dirs,
        ["Read", "Write", "Edit", "Grep", "Glob", "Bash", f"Bash({python_exe}:*)", "Bash(git:*)"],
        extra_args=claude_extra, effort=claude_effort_level, env=claude_environment)
    if jira_before and not check_jira_untouched(args.step, jira_before, jira_keys):
        sys.exit(1)
    report_token_usage(target_issue, args.step, claude_model, token_usage, len(prompt), returncode,
                       claude_effort_level)

    if returncode == 0 and not session_limit_hit:
        print(f"\n=== Étape {args.step.upper()} terminée avec succès pour {target_issue} ===")
        
        # Enregistrement en mémoire / capitalisation d'expérience
        cadrage_content = _read_text(cadrage_file)
        # Connaissances partagées : champs communs des analyses du ticket
        knowledge = {"client": ticket_client(args, target_project), "tickets": [target_issue],
                     "composants": jira_context.get("components", []),
                     "depots": knowledge_tools.repo_commits(local_std_repo, local_client_repo),
                     "sources": shared["documents"]}
        knowledge_subject = jira_context.get("summary") or target_issue
        if is_postmerge:
            if not finalize_postmerge(args, target_issue, postmerge_summary, description_file,
                                      workspace_dir, run_started_at, stdout_output, knowledge):
                sys.exit(1)
    else:
        print(f"\n=== Étape {args.step.upper()} interrompue pour {target_issue} (Code: {returncode}) ===")
        # Quota atteint : Claude peut sortir en code 0, on signale quand même l'échec
        sys.exit(returncode or 1)


def resolve_client_cucumber_repo(client_name: str, local_client_repo: str, wanted: str = "") -> tuple:
    """
    Dépôt Cucumber du client pour generate-cucumber-client : `wanted` s'il est fourni, sinon '<client>-cucumber',
    sinon la détection de resolve_cucumber_repo. Renvoie (nom du dépôt, clone local) ; clone '' si introuvable.
    """
    for slug in [wanted] if wanted else [f"{client_name}-cucumber", resolve_cucumber_repo(local_client_repo)]:
        repo_dir = find_local_repo_dir(slug, [local_client_repo]) if slug else ""
        if repo_dir:
            return slug, repo_dir
    return wanted or f"{client_name}-cucumber", ""


def cucumber_jira_tickets(client_name: str, application_arg: str) -> list:
    """Tickets Jira du Projet / Application (mis en cache 24 h pour les reprises) ; [] si non renseigné."""
    applications = [a.strip() for a in application_arg.split(",") if a.strip()]
    field_id = os.getenv("JIRA_APPLICATION_FIELD", "").strip()
    if not applications:
        return []
    if not field_id:
        print("[JIRA] JIRA_APPLICATION_FIELD non renseigné : pas de tickets Jira de référence.")
        return []
    tickets = cucumber_tools.cached_tickets(client_name)
    if tickets is not None:
        print(f"[JIRA] {len(tickets)} ticket(s) {', '.join(applications)} repris du cache.")
        return tickets
    try:
        tickets = fetch_application_tickets(field_id, applications, "", _env_int("JIRA_APPLICATION_MAX_TICKETS", 300))
    except (RuntimeError, requests.RequestException) as e:
        print(f"[JIRA] ⚠️ Tickets de {', '.join(applications)} indisponibles : {e}")
        return []
    cucumber_tools.save_tickets(client_name, tickets)
    print(f"[JIRA] {len(tickets)} ticket(s) {', '.join(applications)} récupérés.")
    return tickets


CUCUMBER_TOOLS = ["Read", "Write", "Edit", "Grep", "Glob"]
DEFAULT_CUCUMBER_MAX_TURNS = 60


def agent_compilation_block(command: str) -> str:
    """Consigne de compilation par l'agent (CUCUMBER_AGENT_COMPILE), '' si désactivée."""
    if not command:
        return ""
    return ("=== COMPILATION PAR TOI (seul accès autorisé à Maven) ===\n"
            f"Commande : {command}\n"
            "- Lance-la dès qu'une première version des .feature et Step Definitions est écrite, puis après tes "
            "corrections : elle compile tout le worktree (test-compile, rien n'est exécuté) et liste les erreurs "
            "« fichier:ligne:colonne message », chemins relatifs au worktree.\n"
            "- La bibliothèque de steps est celle du pom.xml du dépôt client, souvent plus ancienne que les sources du "
            "Standard que tu lis : AVANT d'écrire un appel Java vers une classe de la bibliothèque, vérifie la méthode "
            f"et son nombre d'arguments dans cette version : {command} --api <Classe>. Méthode absente : utilise un "
            "step ou une méthode existante de cette version, jamais celle des sources du Standard.\n"
            "- Corrige chaque erreur d'après la signature exacte de cette version ; ne conclus pas sur un lot qui ne "
            "compile pas : aucune livraison sans compilation réussie.\n"
            "- Au plus 3 compilations par appel (chacune peut durer quelques minutes). « ARRÊT » : compilation "
            "impossible (Maven) : ne relance pas, signale-le ; le lot ne sera pas livré.\n"
            "=== FIN COMPILATION ===")


def warning_turn(max_turns: int) -> int:
    """Tour (75 % de CUCUMBER_MAX_TURNS, arrondi au-dessus) où l'agent d'un lot doit cesser d'explorer et finaliser."""
    return max(1, -(-3 * max_turns // 4))
# Motifs du contrôle qui ne justifient pas un appel de revue : seulement un champ du JSON final non rempli
EMPTY_FIELD_MOTIFS = {"« source » vide dans le JSON", "« difference_standard » vide dans le JSON"}


FINISH_PROMPT = ("Tu as atteint le nombre maximal de tours de cet appel. Ne commence aucune nouvelle recherche : "
                 "termine les fichiers en cours si c'est rapide, puis donne MAINTENANT ta réponse finale complète, "
                 "au format demandé (JSON), avec ce que tu as établi et, dans « restantes » / « questions », ce qui "
                 "reste à faire ou à vérifier.")


def _add_usage(first: dict, second: dict) -> dict:
    out = dict(second or {})
    for key in ("tokens_entree", "cache_ecrit", "cache_lu", "tokens_sortie", "tours", "duree_s", "cout_usd"):
        try:
            out[key] = round(float((first or {}).get(key) or 0) + float((second or {}).get(key) or 0), 4)
        except (TypeError, ValueError):
            pass
    return out


def mcp_kwargs(mcp_step: str) -> dict:
    """{"mcp_step": …} pour une étape de diagnostic, {} sinon (appels hors diagnostic inchangés)."""
    return {"mcp_step": mcp_step} if mcp_step else {}


def run_cucumber_claude(prompt: str, model: str, allowed_tools: list, max_turns: str, run_dir: str,
                        effort: str, system_file: str = "", db_log: list = None, db_step: str = "",
                        resume: str = "", mcp_step: str = "") -> tuple:
    """
    Appel d'un lot (voir _run_cucumber_claude_once). Arrêt sur le nombre maximal de tours : la même session est reprise
    UNE fois (CUCUMBER_FINISH_TURNS tours, défaut 12 ; 0 = jamais) pour obtenir la réponse finale, au lieu de perdre
    tout le travail de l'appel. `mcp_step` : étape de diagnostic (Groundcover, voir run_claude).
    """
    returncode, output, usage, limit_hit = _run_cucumber_claude_once(
        prompt, model, allowed_tools, max_turns, run_dir, effort, system_file, db_log, db_step, resume,
        **mcp_kwargs(mcp_step))
    finish = _env_int("CUCUMBER_FINISH_TURNS", 12)
    if finish > 0 and not limit_hit and (usage or {}).get("fin") == "error_max_turns" and usage.get("session_id"):
        print(f"[CUCUMBER] Nombre maximal de tours atteint : reprise de la session pour la réponse finale "
              f"({finish} tours au plus).")
        returncode, output, more, limit_hit = _run_cucumber_claude_once(
            FINISH_PROMPT, model, allowed_tools, str(finish), run_dir, effort, system_file, db_log, db_step,
            usage["session_id"], **mcp_kwargs(mcp_step))
        usage = _add_usage(usage, more)
    return returncode, output, usage, limit_hit


def _run_cucumber_claude_once(prompt: str, model: str, allowed_tools: list, max_turns: str, run_dir: str,
                              effort: str, system_file: str = "", db_log: list = None, db_step: str = "",
                              resume: str = "", mcp_step: str = "") -> tuple:
    """
    Appel Claude d'un lot Cucumber : session allégée (CLAUDE_LEAN_SESSION) et budget CUCUMBER_MAX_BUDGET_USD.
    `system_file` : partie fixe ajoutée au prompt système (--append-system-prompt-file), identique d'un lot à
    l'autre et donc lue depuis le cache ; un texte en tête du message ne l'est pas (un seul bloc par message).
    `db_log` : liste (lot["base"]) complétée par les commandes base réellement lancées pendant l'appel (journal
    AGENT_DB_LOG de db_tools), chacune marquée de l'étape `db_step`.
    """
    extra = ("--max-turns", max_turns) + (("--append-system-prompt-file", system_file) if system_file else ()) + (
        ("--resume", resume) if resume else ())
    journal = os.path.join(run_dir, f"base_journal_{os.getpid()}.jsonl") if db_log is not None else ""
    if journal:
        if os.path.exists(journal):
            os.remove(journal)
        os.environ["AGENT_DB_LOG"] = journal
    if cucumber_cost.run_over_budget():
        QUOTA["atteint"] = True
        return 1, "", {}, True
    started = time.time() - 1
    # Session reprise : Claude Code renvoie le coût cumulé de la session et lui applique --max-budget-usd
    base = cucumber_cost.session_base(resume) if resume else 0.0
    budget = cucumber_cost.call_budget(CURRENT_LOT["lot"], cucumber_budget())
    try:
        returncode, output, usage, limit_hit = run_claude(
            prompt, model, [cucumber_tools.STD_CACHE_DIR], allowed_tools, extra_args=extra, cwd=run_dir,
            effort=effort, lean=lean_session(),
            budget_usd=cucumber_cost.resumed_call_budget(budget, base) if resume else budget, **mcp_kwargs(mcp_step))
        usage = cucumber_cost.call_cost(usage, base)
        cucumber_cost.add_run_cost(usage)
        return returncode, output, usage, limit_hit
    finally:
        # Fichiers de test écrits hors du dépôt <client>-cucumber (dossier parasite) : rapatriés dans le worktree
        for source, target in cucumber_stray.relocate(run_dir, os.path.join(run_dir, "worktree"), started):
            print(f"[CUCUMBER] ⚠️ Fichier écrit hors du dépôt {source} → rapatrié dans le dépôt : {target}")
        if journal:
            os.environ.pop("AGENT_DB_LOG", None)
            db_log.extend({**entry, "etape": db_step} for entry in read_db_journal(journal))
            if os.path.exists(journal):
                os.remove(journal)


def read_db_journal(path: str) -> list:
    """Commandes base journalisées par db_tools (une ligne JSON chacune) ; lignes illisibles ignorées."""
    entries = []
    for line in _read_text(path).splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


XLSM_TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools", "xlsm_tool.py")
# Outils du code de l'agent, jamais du dossier de données (workspace_dir = AGENT_DATA_DIR, sans tools/)
COMPILE_TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools", "cucumber_compile.py")


def xlsm_command() -> str:
    """Commande de l'outil des classeurs de données (.xlsm/.xlsx) des tests, citée dans le prompt des lots."""
    return f'"{sys.executable}" "{XLSM_TOOL}"'


def lot_tools(values: dict) -> list:
    """
    Outils d'un appel Cucumber : CUCUMBER_TOOLS, plus le python de l'agent si l'accès base est accordé ou si l'agent
    compile lui-même (CUCUMBER_AGENT_COMPILE : tools/cucumber_compile.py) ; sinon, au moins l'outil des classeurs
    de données (tools/xlsm_tool.py : lecture, copie adaptée sous files/ seulement).
    """
    if values.get("db_block") or values.get("logs_block") or values.get("compilation_agent"):
        return CUCUMBER_TOOLS + [f"Bash({sys.executable}:*)", f'Bash("{sys.executable}":*)']
    # Doc ODATiO transmise à l'appel (odatio_docs_block) : sa seule commande en plus
    docs = odatio_docs_tools(sys.executable) if values.get("odatio_docs_block") else []
    return CUCUMBER_TOOLS + [f"Bash({sys.executable} {XLSM_TOOL}:*)", f'Bash("{sys.executable}" "{XLSM_TOOL}":*)'] + docs


def db_summary(entries: list) -> str:
    """Résumé des commandes base d'un lot : nombre, tables lues, erreurs."""
    if not entries:
        return "aucune commande"
    tables = list(dict.fromkeys(t for e in entries for t in e.get("tables") or []))
    errors = sum(1 for e in entries if not e.get("ok"))
    return (f"{len(entries)} commande(s)" + (f", tables : {', '.join(tables)}" if tables else "")
            + (f", {errors} en erreur" if errors else ""))


def init_fingerprint(worktree: str, profile: dict) -> str:
    """Empreinte de l'initialisation : contenu des features d'init, référence copiée et version de l'application."""
    import hashlib
    digest = hashlib.sha256()
    for rel in sorted(profile.get("init_features_tous") or profile.get("init_features") or []):
        digest.update(rel.encode("utf-8"))
        digest.update(_read_text(os.path.join(worktree, rel)).encode("utf-8"))
    reference = cucumber_copied_config.reference(profile) if cucumber_copied_config.active(profile) else {}
    digest.update(f"{reference.get('dump', '')}|{reference.get('date', '')}|"
                  f"{cucumber_copied_config.app_version(profile)}".encode("utf-8"))
    return digest.hexdigest()[:16]


def align_studio_on_test_database(client: str, inventory: dict) -> dict:
    """
    Processus Studio lus dans la base des tests (copie restaurée en configuration copiée, CUCUMBER_DB_SCHEMA
    sinon) : cucumber_tools.align_studio_on_database. Sans schéma ou base injoignable : le dépôt git reste la
    source, avec un avertissement. CUCUMBER_STUDIO_FROM_DB=0 : désactivé (dépôt git seul).
    """
    if os.getenv("CUCUMBER_STUDIO_FROM_DB", "1").strip() == "0":
        return {"base": 0, "depot_seul": [], "ecarts": []}
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    copied = cucumber_copied_config.active(profile)
    schema = ((cucumber_copied_config.test_schema(profile) if copied else "")
              or os.getenv("CUCUMBER_DB_SCHEMA", "")).strip()
    components = cucumber_anticipation.studio_components(schema, "customized_xml", with_original=True) if schema else []
    summary = cucumber_tools.align_studio_on_database(inventory, components, schema)
    if not components:
        print(f"[STUDIO] ⚠️ Processus Studio non lus dans la base des tests ({schema or 'schéma non renseigné'}) : "
              f"customized.xml du dépôt git utilisés, ils peuvent différer de ce qui est déployé.")
        return summary
    print(f"[STUDIO] Processus Studio lus dans la base des tests {schema} : {summary['base']} processus, version "
          f"déployée (elle fait foi pour les tests).")
    if summary["ecarts"]:
        print(f"[STUDIO] ⚠️ Dépôt git différent du déploiement pour {len(summary['ecarts'])} processus : "
              + ", ".join(summary["ecarts"]) + " — la version déployée est utilisée.")
    if summary["depot_seul"]:
        print(f"[STUDIO] ⚠️ Processus du dépôt git non déployés dans {schema} : "
              + ", ".join(sorted(set(summary["depot_seul"]))) + " — non exécutés par les tests.")
    return summary


def test_selection_block(client: str, worktree: str, files: list = ()) -> str:
    """
    Bloc « DONNÉES DE TEST CHOISIES » (cucumber_test_selection, 0 token) : lu dans le schéma des tests (copie
    restaurée en configuration copiée, CUCUMBER_DB_SCHEMA sinon). Sans schéma ou base illisible : ''.
    CUCUMBER_TEST_SELECTION=0 : désactivé.
    """
    if os.getenv("CUCUMBER_TEST_SELECTION", "1").strip() == "0":
        return ""
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    copied = cucumber_copied_config.active(profile)
    schema = (cucumber_copied_config.test_schema(profile) if copied else "") or os.getenv("CUCUMBER_DB_SCHEMA", "")
    if not schema.strip():
        return ""
    selection = cucumber_test_selection.select(schema.strip(), cucumber_copied_config.copy_query, worktree,
                                               list(files or []))
    if selection.get("reserves"):
        print(f"[DONNÉES DE TEST] Choisies sans IA dans {schema.strip()} : réserves vides "
              f"{', '.join(r['code'] for r in selection['reserves'][:3])}… (secteur {selection['secteur'] or '?'})"
              + (f", préfixe GS1 {selection['gs1']}" if selection.get("gs1") else ""))
    return cucumber_test_selection.prompt_block(selection, copied) + business_rules_block(profile, worktree, files)


def cleanup_block() -> str:
    """Consigne « NETTOYAGE DES DONNÉES » des prompts de lot (CUCUMBER_CLEANUP=0 : '')."""
    return "" if os.getenv("CUCUMBER_CLEANUP", "1").strip() == "0" else cucumber_cleanup.PROMPT


def business_rules_source(profile: dict) -> tuple:
    """(schéma de référence, date de la copie) des règles métier ; ('', '') si CUCUMBER_BUSINESS_RULES=0 ou sans schéma."""
    if os.getenv("CUCUMBER_BUSINESS_RULES", "1").strip() == "0":
        return "", ""
    copied = cucumber_copied_config.active(profile)
    schema = ((cucumber_copied_config.test_schema(profile) if copied else "")
              or os.getenv("CUCUMBER_DB_SCHEMA", "")).strip()
    return schema, (cucumber_copied_config.reference(profile).get("date", "") if copied else "")


def business_rules_block(profile: dict, worktree: str, files: list = ()) -> str:
    """Bloc « RÈGLES MÉTIER DU CLIENT » (cucumber_business_rules, 0 token) : consignes et analyse des features du lot."""
    schema, since = business_rules_source(profile)
    if not schema:
        return ""
    try:
        return cucumber_business_rules.prompt_block(worktree, list(files or []), schema,
                                                    cucumber_copied_config.copy_rows, since,
                                                    cucumber_copied_config.active(profile))
    except Exception as e:  # noqa: BLE001 - base illisible : consignes seules
        print(f"[RÈGLES MÉTIER] Analyse impossible ({str(e)[:160]}) : consignes seules.")
        return (cucumber_business_rules.GUIDANCE if cucumber_copied_config.active(profile)
                else cucumber_business_rules.GUIDANCE_STANDARD)


def business_rules_errors(profile: dict, worktree: str, files: list) -> list:
    """Erreurs de lot de l'axe B (cucumber_business_rules.check_files) ; base illisible : aucune (jamais bloquant)."""
    schema, since = business_rules_source(profile)
    if not schema:
        return []
    try:
        # Cas réels exigés seulement en configuration copiée (base du client) ; en init standard, règles seules
        return cucumber_business_rules.check_files(worktree, files, schema, cucumber_copied_config.copy_rows, since,
                                                   cucumber_copied_config.active(profile))
    except Exception as e:  # noqa: BLE001
        print(f"[RÈGLES MÉTIER] Contrôle impossible ({str(e)[:160]}).")
        return []


ANTICIPATION_FILE = "anticipation.json"


def anticipation_path(client: str) -> str:
    return os.path.join(cucumber_tools.cache_dir(client), ANTICIPATION_FILE)


def load_anticipation(client: str) -> dict:
    try:
        with open(anticipation_path(client), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def run_anticipation(client: str, client_root: str, force: bool = False) -> dict:
    """
    Analyse statique d'anticipation (cucumber_anticipation, 0 token) à la version testée : processus Studio de la
    base des tests, version de l'application (référence de la version choisie), forks et Standard du bundle.list.
    Résultat gardé dans anticipation.json avec son empreinte : recalculé seulement si la version testée a changé
    (processus Studio déployés, commits du client, référence) ou sur demande. CUCUMBER_ANTICIPATION=0 : désactivée.
    """
    if os.getenv("CUCUMBER_ANTICIPATION", "1").strip() == "0":
        return {}
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    schema = ((cucumber_copied_config.test_schema(profile) if cucumber_copied_config.active(profile) else "")
              or os.getenv("CUCUMBER_DB_SCHEMA", "")).strip()
    deduction = client_version.saved(client).get("deduction") or {}
    ref = "origin/" + deduction["ref_client"] if deduction.get("ref_client") else ""
    repos = cucumber_tools.git_repos(client_root)
    if not (schema and ref and repos):
        print(f"[ANTICIPATION] Analyse Studio impossible : "
              + ", ".join(w for w, ok in (("schéma de la base des tests", schema), ("version du client", ref),
                                         ("dépôts de l'application", repos)) if not ok) + " manquant(s).")
        return {}
    components = cucumber_anticipation.studio_components(schema)
    commits = {name: cucumber_tools.rev_parse(path, ref) for name, path in repos.items()
               if cucumber_tools.pick_ref(path, (ref,))}
    reference = cucumber_copied_config.reference(profile)
    empreinte = cucumber_anticipation.fingerprint(components, commits, ref,
                                                  {k: reference.get(k) for k in ("date", "versions_source")})
    previous = load_anticipation(client)
    if not force and previous.get("empreinte") == empreinte:
        return previous
    try:
        from agent_socle import bitbucket_code
        std = bitbucket_code.standard("")
    except Exception as exc:  # noqa: BLE001 - Standard illisible : composants du Standard non vérifiés
        print(f"[ANTICIPATION] Standard illisible ({exc}) : composants du Standard non vérifiés.")
        std = None
    result = cucumber_anticipation_code.analyse_all(components, repos, ref, schema, std, cucumber_jobs._std_candidates,
                                                    cucumber_copied_config.copy_rows)
    result["a_risque"] = cucumber_anticipation.features_at_risk(
        (cucumber_tools.load_inventory(client) or {}).get("specifiques") or [],
        cucumber_anticipation.all_anomalies(result))
    result.update(empreinte=empreinte, date=datetime.now().isoformat(timespec="seconds"), schema=schema)
    os.makedirs(os.path.dirname(anticipation_path(client)), exist_ok=True)
    with open(anticipation_path(client), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    for line in cucumber_anticipation.report_lines(result):
        print(f"[ANTICIPATION] {line}")
    return result


def resume_lot_session() -> bool:
    """CUCUMBER_RESUME_SESSION (défaut 1) : revue et corrections reprennent la session Claude du lot (--resume)."""
    return os.getenv("CUCUMBER_RESUME_SESSION", "1").strip() != "0"


def cucumber_followup(lot: dict, prompt: str, model: str, effort: str, tools: list, max_turns: str, run_dir: str,
                      db_log: list = None, db_step: str = "", mcp_step: str = "", fresh: bool = False) -> tuple:
    """
    Appel de suite d'un lot (revue, correction de fichiers / compilation, correction après exécution). Si la session
    du lot est connue (lot["session"]), elle est reprise (--resume) avec le modèle, l'effort et le prompt système du
    lot : l'agent corrige en se souvenant du spécifique, des versions Standard et client, du code des steps et de ce
    qu'il a déjà essayé, sans relire. Sinon, ou si la reprise échoue, appel neuf avec `model` / `effort`.
    `fresh` : session neuve même si celle du lot est reprenable (prompt système, modèle et effort du lot gardés) ;
    le prompt porte alors ce qu'il faut savoir (dossier de passation, cucumber_handover).
    Renvoie (code retour, sortie, usage, quota atteint, modèle, effort).
    """
    session = (lot or {}).get("session", "") if resume_lot_session() else ""
    if session and cucumber_cost.session_base(session) is None:
        # Cumul de coût de la session inconnu (session antérieure au suivi) : sa reprise fausserait le coût et le
        # budget (Claude Code compte le cumul de la session) → appel neuf
        print("[CUCUMBER] Session du lot sans cumul de coût connu : appel neuf au lieu de la reprise.")
        lot.pop("session", None)
        session = ""
    too_big = bool(session) and cucumber_cost.context_too_big(lot)
    if session and (fresh or too_big or not cucumber_cost.session_warm(session)):
        # Historique de la session sorti du cache de prompt (run Jenkins de plus de 5 minutes) : sa reprise le
        # réécrirait en cache à chaque tour → appel neuf, avec le prompt système, le modèle et l'effort du lot.
        # Session neuve demandée (fresh) : même chemin, le contexte relu à chaque tour reste celui du prompt.
        print("[CUCUMBER] Session neuve avec le dossier de passation (au lieu de la reprise de la session du lot)."
              if fresh else f"[CUCUMBER] Contexte de la session du lot trop gros ({lot.get('contexte_session', 0) // 1000}k"
              f" tokens par tour ≥ {cucumber_cost.max_resume_context() // 1000}k, CUCUMBER_RESUME_MAX_CONTEXT) : appel "
              f"neuf au lieu de la reprise." if too_big else f"[CUCUMBER] Session du lot hors du cache de prompt (dernier appel il y a plus de "
              f"{cucumber_cost.resume_max_age()} s) : appel neuf au lieu de la reprise.")
        system_file = lot.get("systeme", "")
        system_file = system_file if system_file and os.path.exists(system_file) else ""
        lot_model, lot_effort = lot.get("modele") or model, lot.get("effort", effort)
        lot.pop("session", None)
        returncode, output, usage, limit_hit = run_cucumber_claude(prompt, lot_model, tools, max_turns, run_dir,
                                                                   lot_effort, system_file, db_log, db_step,
                                                                   **mcp_kwargs(mcp_step))
        if usage and usage.get("session_id"):
            lot["session"] = usage["session_id"]
        cucumber_cost.record_context(lot, usage)
        return returncode, output, usage, limit_hit, lot_model, lot_effort
    if session:
        lot_model, lot_effort = lot.get("modele") or model, lot.get("effort", effort)
        system_file = lot.get("systeme", "")
        system_file = system_file if system_file and os.path.exists(system_file) else ""
        returncode, output, usage, limit_hit = run_cucumber_claude(prompt, lot_model, tools, max_turns, run_dir,
                                                                   lot_effort, system_file, db_log, db_step,
                                                                   resume=session, **mcp_kwargs(mcp_step))
        if returncode == 0 or limit_hit or budget_hit(usage):
            if usage and usage.get("session_id"):
                lot["session"] = usage["session_id"]
            cucumber_cost.record_context(lot, usage)
            return returncode, output, usage, limit_hit, lot_model, lot_effort
        print("[CUCUMBER] Reprise de la session du lot impossible : appel neuf.")
        lot.pop("session", None)
    returncode, output, usage, limit_hit = run_cucumber_claude(prompt, model, tools, max_turns, run_dir, effort,
                                                               db_log=db_log, db_step=db_step,
                                                               **mcp_kwargs(mcp_step))
    return returncode, output, usage, limit_hit, model, effort


def verify_fix_model(lot_model: str) -> tuple:
    """
    (modèle, effort) des corrections après exécution Jenkins : CLAUDE_MODEL_CUCUMBER_VERIFY_FIX /
    CLAUDE_EFFORT_CUCUMBER_VERIFY_FIX si renseignés (appel neuf, sans reprise de la session du lot), sinon le modèle du
    lot (session reprise) et l'effort des corrections.
    """
    model = os.getenv("CLAUDE_MODEL_CUCUMBER_VERIFY_FIX", "").strip() or lot_model
    return model, claude_effort("CLAUDE_EFFORT_CUCUMBER_VERIFY_FIX") or cucumber_fix_effort()


def cucumber_fix_effort() -> str:
    """Effort des corrections et de la revue : CLAUDE_EFFORT_CUCUMBER_FIX, défaut low."""
    return claude_effort("CLAUDE_EFFORT_CUCUMBER_FIX") or "low"


def cucumber_fix_plan(lot_model: str, attempts: int) -> list:
    """
    (modèle, effort) de chaque correction de compilation / dry-run : `attempts` fois CLAUDE_MODEL_CUCUMBER_FIX
    (défaut haiku) avec cucumber_fix_effort(), puis, si ce modèle diffère de celui du lot, une dernière tentative
    avec le modèle et l'effort du lot.
    """
    fix_model = os.getenv("CLAUDE_MODEL_CUCUMBER_FIX", "").strip() or "haiku"
    plan = [(fix_model, cucumber_fix_effort())] * attempts
    if attempts and fix_model != lot_model:
        plan.append((lot_model, claude_effort("CLAUDE_EFFORT_CUCUMBER")))
    return plan


def review_cucumber_lot(lot: dict, lot_specs: list, label: str, worktree: str, files: list, results: list,
                        reference: dict, values: dict, model: str, work_key: str, run_dir: str, on_usage) -> None:
    """
    Contrôles Python d'un lot (doublons, assertions, réutilisation des steps, champs du JSON) ; s'il y a des
    scénarios signalés, un seul appel de revue (--max-turns CUCUMBER_REVIEW_MAX_TURNS) les corrige, sauf si leurs
    seuls motifs sont des champs du JSON vides (EMPTY_FIELD_MOTIFS : notés dans revue["sans_appel"]). La revue ne
    supprime qu'un doublon quasi exact signalé (RÈGLE 3a) : toute autre suppression ou affaiblissement est annulé
    (feature remise en l'état). Met à jour lot["indicateurs"], lot["revue"] et le JSON du lot (doublons retirés).
    """
    analysis = cucumber_verify.analyse_lot(worktree, files, results, reference)
    flagged = [s for s in analysis["scenarios"] if s["motifs"]]
    print(f"[LOT {label}] Contrôle : {analysis['nb_scenarios']} scénario(s), réutilisation des steps Standard "
          f"{analysis['taux_reutilisation'] if analysis['taux_reutilisation'] is not None else '—'} %, "
          f"{len(flagged)} signalé(s).")
    review = {"signales": [{k: s[k] for k in ("fichier", "titre", "motifs")} for s in flagged], "decisions": [],
              "supprimes": []}
    if flagged and all(set(s["motifs"]) <= EMPTY_FIELD_MOTIFS for s in flagged):
        review["sans_appel"] = review["signales"]
        print(f"[LOT {label}] Revue non lancée : seuls des champs « source » / « difference_standard » vides "
              f"({len(flagged)} scénario(s), noté(s) dans le récapitulatif).")
    elif flagged:
        prompt = render_prompt("cucumber_client_review", **values, lot_label=label,
                               scenarios_signales=cucumber_verify.review_block(lot_specs, analysis, results))
        effort = cucumber_fix_effort()
        before = cucumber_a_revoir.snapshot(worktree, files)
        duplicates = {cucumber_verify._title_key(s["titre"]) for s in flagged
                      if any(cucumber_verify.exact_duplicate(m) for m in s["motifs"])}
        returncode, output, usage, _, used_model, effort = cucumber_followup(
            lot, prompt, model, effort, lot_tools(values), str(_env_int("CUCUMBER_REVIEW_MAX_TURNS", 8)), run_dir)
        report_token_usage(work_key, "cucumber-review", used_model, usage, len(prompt), returncode, effort)
        on_usage(usage)
        review["decisions"] = cucumber_verify.parse_review(output)
        review["annulations"] = cucumber_a_revoir.check_corrections(worktree, before, duplicates)
        for error in review["annulations"]:
            print(f"[LOT {label}] ⛔ Revue : {error}")
        files = list(dict.fromkeys(files + cucumber_tools.lot_files(worktree, [])))
        after = cucumber_verify.analyse_lot(worktree, files, results, reference)
        review["supprimes"] = cucumber_verify.apply_review(results, analysis, after, review["decisions"])
        print(f"[LOT {label}] Revue : {len(review['supprimes'])} doublon(s) retiré(s), "
              f"{sum(1 for d in review['decisions'] if d.get('decision') == 'corrige')} corrigé(s).")
        analysis = after
    lot["indicateurs"] = analysis
    lot["revue"] = review


def keep_diagnostics(lot: dict, label: str, worktree: str, mode: str, conventions: dict, push) -> None:
    """
    Diagnostics temporaires (D7) en fin de vérification : avec un moyen d'exécution, ils ont été exécutés et sont
    retirés. Sans moyen d'exécution mais avec la branche lue par le job (profil), ils restent dans le worktree,
    poussés sur cette branche, pour s'exécuter au prochain run ; ils sont retirés après l'import de ce run. Sinon,
    retirés (ils ne s'exécuteraient jamais).
    """
    temporary = cucumber_diagnostic.temporary_steps(worktree)
    if temporary and not mode and conventions.get("verify_branch"):
        error = push()
        if not error:
            lot["diagnostics_en_attente"] = temporary
            print(f"[LOT {label}] ⏳ {len(temporary)} step(s) de diagnostic temporaire gardé(s) pour le prochain run "
                  f"(branche {conventions['verify_branch']}) : retirés automatiquement après son import.")
            return
        print(f"[LOT {label}] ⛔ Diagnostic temporaire non poussé ({error}) : retiré.")
    elif temporary and not mode:
        print(f"[LOT {label}] ⚠️ Diagnostic temporaire sans moyen d'exécution ni branche lue par le job (profil) : "
              f"il ne s'exécuterait jamais, retiré.")
    for rel in cucumber_diagnostic.remove_temporary(worktree):
        print(f"[LOT {label}] 🧹 Diagnostic temporaire retiré : {rel}")
    lot.pop("diagnostics_en_attente", None)


def hold_meaning_changes(client: str, worktree: str, before: dict, client_tag: str, label: str, lot: dict) -> set:
    """
    D2 : réalignement d'un attendu sur le code ou valeur d'un step existant changée par une correction. Données
    (technique) : appliquées en autonomie. Réalignement : arbitré par le critère d'acceptation du ticket Jira
    (cucumber_arbitrage) — ticket conforme au code : appliqué ; conforme au test : défaut détecté (scénario d'origine
    gardé en échec, marqué, constat « defaut_code » avec le critère en preuve) ; sinon décision humaine (modification
    gardée à part, scénario d'origine actif). Renvoie les identifiants des scénarios en attente de décision.
    """
    specs = [s for s in list(lot.get("ids") or []) + [lot.get("spec_correction")] if s]
    arbiter = lambda rel, avant, apres: cucumber_arbitrage.arbitrate(  # noqa: E731
        avant, apres, cucumber_arbitrage.ticket_keys(client, worktree, rel, avant + apres, specs))
    held = set()
    for change in cucumber_decisions.held_changes(worktree, before, client_tag, arbiter):
        identifier = cucumber_verify.scenario_id(change["fichier"], change["titre"])
        verdict = change.get("arbitrage") or {}
        if change.get("applique") and change["type"] == "donnees":
            # Autonomie : données de test changées par la correction, appliquées et enregistrées (à relire)
            cucumber_decisions.record_agent_decision(
                client, "donnees", change["proposition"], fichier=change["fichier"], titre=change["titre"],
                scenario=identifier, lot=lot["numero"], avant=change["avant"], apres=change["apres"])
            print(f"[LOT {label}] 🤖 Décision de l'agent ({cucumber_decisions.TYPES['donnees']}) : "
                  f"{change['proposition']} — appliquée, à relire dans le bilan.")
            continue
        if change.get("applique") and verdict.get("verdict") != "code":
            # Version validée (CUCUMBER_VERSION_VALIDEE) : le comportement observé fait foi, réalignement appliqué ;
            # l'écart avec le ticket (ou son absence) va au rapport, le scénario n'est pas gardé rouge
            motif = verdict.get("motif") or "aucun ticket exploitable"
            cucumber_decisions.record_agent_decision(
                client, "realignement", f"{change['proposition']} — version validée chez le client : {motif}",
                fichier=change["fichier"], titre=change["titre"], scenario=identifier, lot=lot["numero"],
                avant=change["avant"], apres=change["apres"], ticket=verdict.get("ticket", ""),
                critere=verdict.get("critere", ""))
            if change.get("ecart_ticket") and verdict.get("ticket"):
                lot.setdefault("correction", {}).setdefault("constats", []).append({
                    "type": "ecart_spec_code", "detail": f"{change['titre']} : test réaligné sur le comportement de "
                                                         f"la version validée, différent du ticket {verdict['ticket']}",
                    "fichier": change.get("code") or change["fichier"],
                    "effet": f"ticket : {', '.join(verdict.get('valeurs_test') or []) or '?'} ; code : "
                             f"{', '.join(verdict.get('valeurs_code') or []) or '?'}",
                    "preuve": f"{verdict['ticket']} — « {(verdict.get('critere') or '')[:300]} » ; {motif}",
                    "certitude": "prouvé", "correction": "mettre le ticket à jour, ou corriger le code si le "
                                                         "comportement validé n'est pas celui voulu"})
            print(f"[LOT {label}] ↔ Réaligné sur le comportement de la version validée : {change['proposition']}"
                  + (f" — écart avec {verdict['ticket']} signalé au rapport" if change.get("ecart_ticket")
                     and verdict.get("ticket") else ""))
            continue
        if change["type"] == "erreur_attendue":
            # Attendu réaligné sur une erreur : refusé, le scénario d'origine reste actif ; à corriger au rapport
            lot.setdefault("correction", {}).setdefault("constats", []).append({
                "type": "a_corriger", "detail": f"{change['titre']} : la correction attendait un écran ou un message "
                                                f"d'erreur ; un prérequis manque dans la copie de test",
                "fichier": change["fichier"], "effet": "attendu d'erreur refusé (version validée : le processus "
                                                       "fonctionne chez le client)",
                "certitude": "à vérifier", "correction": "créer le prérequis dans le scénario (Given) ou corriger le "
                                                       "paramétrage de la copie"})
            print(f"[LOT {label}] ⛔ Attendu réaligné sur une erreur refusé : {change['titre']} — prérequis à créer, "
                  f"signalé au rapport.")
            continue
        if change.get("applique"):
            # Ticket conforme au code : le test se trompait, réalignement appliqué avec le critère en preuve
            cucumber_decisions.record_agent_decision(
                client, "realignement", f"{change['proposition']} — {verdict['ticket']} : {verdict['motif']}",
                fichier=change["fichier"], titre=change["titre"], scenario=identifier, lot=lot["numero"],
                avant=change["avant"], apres=change["apres"], ticket=verdict["ticket"], critere=verdict["critere"])
            print(f"[LOT {label}] ↔ Réaligné sur le code, ticket {verdict['ticket']} conforme au code : "
                  f"{change['proposition']}")
            continue
        if change["type"] == "defaut":
            # Ticket conforme au test : défaut détecté, jamais réaligné ; le scénario reste en échec
            lot.setdefault("defauts_detectes", [])
            if identifier not in lot["defauts_detectes"]:
                lot["defauts_detectes"].append(identifier)
            lot.setdefault("correction", {}).setdefault("constats", []).append({
                "type": "defaut_code", "detail": f"{change['titre']} : le code ne respecte pas le critère "
                                                 f"d'acceptation de {verdict['ticket']}",
                "fichier": change.get("code") or change["fichier"],
                "effet": f"attendu du test ({', '.join(verdict['valeurs_test']) or '?'}) conforme au ticket, code : "
                         f"{', '.join(verdict['valeurs_code']) or '?'}",
                "preuve": f"{verdict['ticket']} — critère d'acceptation : « {verdict['critere'][:300]} » ; "
                          f"{verdict['motif']}",
                "certitude": "prouvé", "correction": "corriger le code (le test reste en échec jusque-là)"})
            print(f"[LOT {label}] 🐞 Défaut détecté ({verdict['ticket']} conforme au test) : {change['titre']} — "
                  f"scénario gardé en échec, jamais réaligné.")
            continue
        cucumber_decisions.propose(client, change["type"], change["proposition"]
                                   + (f" — arbitrage Jira : {verdict['motif']}" if verdict else ""),
                                   fichier=change["fichier"], titre=change["titre"], scenario=identifier,
                                   lot=lot["numero"], avant=change["avant"], apres=change["apres"])
        held.add(identifier)
        print(f"[LOT {label}] ✋ Décision humaine requise ({cucumber_decisions.TYPES[change['type']]}) : "
              f"{change['proposition']}" + (f" — {verdict['motif']}" if verdict else "")
              + " — scénario d'origine gardé actif, modification gardée à part.")
    lot.setdefault("decisions_en_attente", [])
    lot["decisions_en_attente"] = sorted(set(lot["decisions_en_attente"]) | held)
    return held


def print_init_line(label: str, result: dict) -> None:
    """Init rejouée dans le run du lot : résultat, durée de l'init et durée des tests."""
    outcome = result.get("init") or {}
    if outcome:
        print(f"[LOT {label}] {'✅' if outcome.get('ok') else '🌐'} {cucumber_verify.init_line(outcome)}"
              + ("" if outcome.get("ok") else f" — lot non jugé : {outcome.get('message', '')}"))


READ_ONLY_EXCLUDED_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
FINAL_ANALYSIS_RULE = (
    "ANALYSE DU DERNIER RUN, EN LECTURE SEULE : aucune correction n'est plus autorisée pour ce lot. Ne modifie AUCUN "
    "fichier (toute modification est annulée). Établis la cause de chaque échec ci-dessous sur CE run (base, logs "
    "serveur, console) et réponds uniquement par le bloc JSON final : « restantes » au format structuré (nature "
    "hors_test_prouvee avec la ligne de preuve, validation_humaine, ou a_verifier) et, par scénario, "
    "« corrections » : [{\"tag\", \"cause\", \"correction\": \"aucune (analyse seule)\", \"cause_prouvee\"}] si tu "
    "prouves la cause.")


def _changed_tests(worktree: str) -> dict:
    """{chemin relatif: contenu (octets)} des fichiers de test modifiés ou nouveaux (src/test), à l'instant."""
    status = subprocess.run(["git", "-C", worktree, "status", "--porcelain=v1", "-uall", "--", "src/test"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    out = {}
    for line in status.splitlines():
        rel = line[3:].strip().strip('"').split(" -> ")[-1]
        path = os.path.join(worktree, *rel.split("/"))
        out[rel] = open(path, "rb").read() if os.path.isfile(path) else None
    return out


def _restore_tests(worktree: str, saved: dict) -> bool:
    """
    Remet les fichiers de test dans l'état `saved` (_changed_tests pris avant une analyse en lecture seule) :
    contenu d'avant réécrit, fichier modifié depuis remis au commit, fichier créé depuis supprimé. True si remis.
    """
    now = _changed_tests(worktree)
    if now == saved:
        return False
    for rel in set(now) | set(saved):
        path = os.path.join(worktree, *rel.split("/"))
        if rel in saved:
            if saved[rel] is None:
                if os.path.isfile(path):
                    os.remove(path)
            else:
                with open(path, "wb") as f:
                    f.write(saved[rel])
        elif subprocess.run(["git", "-C", worktree, "ls-files", "--error-unmatch", "--", rel],
                            capture_output=True).returncode == 0:
            subprocess.run(["git", "-C", worktree, "checkout", "-q", "HEAD", "--", rel], capture_output=True)
        elif os.path.isfile(path):
            os.remove(path)
    return True


def analyse_last_run(label: str, lot: dict, worktree: str, files: list, failing: dict, values: dict, model: str,
                     run_dir: str, work_key: str, on_usage, apply_findings, client: str) -> dict:
    """
    Dernier run d'un lot jamais lu par une correction (plafond atteint, scénario bloqué) : analyse en LECTURE SEULE
    (outils d'écriture retirés, fichiers de test remis à l'état du commit s'ils ont bougé), diagnostic structuré
    gardé sur chaque scénario et dans le bilan ; une cause hors test prouvée suit le chemin des corrections
    (apply_findings). Renvoie la réponse lue ({} si l'appel échoue).
    """
    lines = []
    for tag, item in failing.items():
        hint = cucumber_verify.failure_hint(item.get("motif", ""))
        lines.append(f"- {item['id']} [tag {tag}] : {item.get('motif', '')}" + (f" — piste : {hint}" if hint else ""))
        lines += cucumber_diagnostic.diagnostic_lines(item)
    gc_block = build_mcp_logs_block("cucumber-verify-fix", client, [
        {"id": v["id"], "step": v.get("step", ""), "heure": v.get("heure", "")} for v in failing.values()],
        build=next((v.get("build") for v in failing.values() if v.get("build")), ""))
    prompt = render_prompt("cucumber_client_fix", **{
        "logs_block": "", "donnees_test": cucumber_test_data.prompt_block(),
        "regle_spec_code": cucumber_decisions.spec_code_rule(), "regle_donnees": cucumber_decisions.data_change_rule(), "competences": "", **values,
        "logs_block": values.get("logs_block", "") + gc_block}, lot_label=label,
        etape="ANALYSE DU DERNIER RUN (lecture seule)",
        erreurs=FINAL_ANALYSIS_RULE + "\n\n" + "\n".join(lines) + cucumber_handover.block(lot, failing),
        fichiers="\n".join(f"- {f}" for f in files))
    tools = [t for t in lot_tools(values) if t not in READ_ONLY_EXCLUDED_TOOLS]
    saved = _changed_tests(worktree)
    verify_model, effort = verify_fix_model(model)
    print(f"[LOT {label}] 🔍 Analyse du dernier run (lecture seule) : {len(failing)} scénario(s) en échec.")
    returncode, output, usage, limit_hit, used_model, effort = cucumber_followup(
        None, prompt, verify_model, effort, tools, str(_env_int("CUCUMBER_FIX_MAX_TURNS", 10)), run_dir,
        db_log=lot.setdefault("base", []), db_step="analyse du dernier run", mcp_step="cucumber-verify-fix")
    report_token_usage(work_key, "cucumber-verify-analysis", used_model, usage, len(prompt), returncode, effort)
    on_usage(usage)
    if _restore_tests(worktree, saved):
        print(f"[LOT {label}] ⛔ L'analyse du dernier run a modifié des fichiers de test : modifications annulées.")
    if returncode != 0 or limit_hit:
        print(f"[LOT {label}] ⚠️ Analyse du dernier run impossible (code {returncode}"
              + (", quota atteint" if limit_hit else "") + ") : diagnostic absent du bilan.")
        return {}
    answer = cucumber_diagnostic.parse_fix_result(output)
    cucumber_handover.record_attempt(lot, "analyse du dernier run", answer, failing)
    for error in apply_findings(answer, failing, "analyse du dernier run")[1]:
        print(f"[LOT {label}] ⛔ {error}")
    for tag, item in failing.items():
        causes = [c for c in answer.get("corrections") or [] if isinstance(c, dict) and c.get("tag") == tag]
        if causes and str(causes[-1].get("cause", "")).strip():
            item["diagnostic_final"] = " ".join(str(causes[-1]["cause"]).split())[:600]
            item["motif"] = f"{item.get('motif', '')} — diagnostic du dernier run : {item['diagnostic_final']}"
    print(f"[LOT {label}] 🔍 Diagnostic du dernier run gardé pour le bilan.")
    return answer


def verify_execution_lot(lot: dict, lot_specs: list, label: str, worktree: str, base: str, files: list,
                         results: list, mode: str, mode_message: str, client: str, cucumber_std_dir: str,
                         compile_cmd: str, dry_run_cmd: str, values: dict, model: str, work_key: str, run_dir: str,
                         on_usage, sources: dict = None, unverified_status: str = "non_verifie",
                         context: dict = None) -> None:
    """
    Niveaux 2 et 3 (cucumber_verify) pour les scénarios tagués du lot, sans token ; `sources` : dépôt et commits de
    base transmis au job Jenkins (cucumber_verify.job_sources) ; sans `mode`, tous les scénarios prennent le statut
    `unverified_status` (environnement si l'initialisation a échoué). Scénarios invalides, faibles, en cascade
    d'une mise en place en échec côté test, ou sur une donnée de référence absente : au plus
    CUCUMBER_VERIFY_FIX_MAX (4) appels de correction, arrêtés pour un scénario dont l'échec revient à l'identique
    (cucumber_fix_budget ; cucumber_client_fix.md), contrôlés (RÈGLE 3c : une
    correction interdite est annulée), recompilation, revérification de ces seuls scénarios. Puis RÈGLE 3 : rien
    n'est supprimé ; les scénarios bloqués par une cause hors test prouvée sont désactivés (cucumber_a_revoir), sauf
    seuil dépassé ou échec côté test persistant : lot["arret"] (décision humaine), rien n'est désactivé.
    Résultat dans lot["execution"], lot["a_revoir"], lot["faibles"].
    """
    number = lot["numero"]
    # Tags réellement posés dans les features du lot : scénario ajouté par une correction (témoin), tag en double
    synced = cucumber_verify.sync_lot_tags(worktree, files, client, number, lot.get("tags") or {})
    added = sorted(set(synced) - set(lot.get("tags") or {}))
    if synced != lot.get("tags"):
        print(f"[LOT {label}] 🏷️ Tags du lot resynchronisés avec ses features" +
              (f" : {', '.join(added)} ajouté(s)" if added else "") + ".")
        lot["tags"] = synced
    scenarios, kinds = dict(lot["tags"]), lot.get("types") or {}
    conventions = (context or {}).get("conventions") or {}
    # Tags d'init du client (vide : option « Initialisation » décochée), rejoués dans chaque run du lot
    init_tags = (context or {}).get("init_tags", "")

    def build():
        return cucumber_tools.build_dir(client, worktree, cucumber_std_dir)

    def on_branch(run_base: str, run_sources: dict) -> tuple:
        """
        Branche lue par le job (profil) : worktree commité et poussé dessus avant la vérification. Renvoie (erreur
        d'arrêt, base du patch, paramètres du job).
        """
        branch = conventions.get("verify_branch", "")
        if not branch:
            return "", run_base, run_sources
        error, committed = cucumber_checks.push_for_verification(
            worktree, branch, f"Cucumber coverage of {client} specifics - lot {number} (vérification)")
        if committed:
            lot["commit"] = True
        print(f"[LOT {label}] {'⛔' if error else '⬆️'} " + (error or f"Worktree commité et poussé sur {branch}."))
        head = cucumber_tools.rev_parse(worktree, "HEAD")
        return error, head, {**(run_sources or {}), "CUCUMBER_SPEC_COMMIT": head,
                             conventions.get("verify_branch_param") or "CUCUMBER_SPEC_BRANCH": branch}
    if mode:
        stop, base, sources = on_branch(base, sources)
        if stop:
            mode, mode_message = "", f"vérification arrêtée : {stop}"
            print(f"[LOT {label}] ⛔ {mode_message}")
    if not mode:
        result = cucumber_verify.not_verified(scenarios, kinds, mode_message, unverified_status)
        print(f"[LOT {label}] {'🌐' if unverified_status == 'environnement' else '⚪'} {len(scenarios)} scénario(s) : "
              f"{mode_message}.")
    else:
        # Environnement remonté à chaque build : l'init du client est rejouée dans le même build que le lot
        result = cucumber_verify.verify_lot(mode, worktree, base, build, files, scenarios, kinds, f"lot{number}",
                                            sources, init_tags)
        print_init_line(label, result)
    builds = list(result["builds"])
    init_runs = [result["init"]] if result.get("init") else []
    tests = {s["id"]: s.get("tests_std") or [] for s in lot_specs}
    spec_of = {cucumber_verify.scenario_id(s["fichier"], s["titre"]): s["spec"]
               for s in (lot.get("indicateurs") or {}).get("scenarios", [])}
    violations, stuck = [], set()

    def to_fix() -> dict:
        # Cascade d'une mise en place en échec pour une raison de test (catégorie « test ») : à corriger aussi ;
        # donnée de référence absente : à créer dans le Background avant toute désactivation
        return {t: v for t, v in result["scenarios"].items()
                if v["statut"] in ("invalide", "faible", "donnee_reference")
                or (v["statut"] == "cascade" and cucumber_verify.failure_category(v.get("cause", "")) == "test")}
    # Auto-amélioration : échecs de départ (vérification, ou run importé pour un lot de correction) et corrections
    initial = {t: v.get("motif", "") for t, v in to_fix().items()}
    if lot.get("type") == "correction":
        initial.update({s.get("tag"): s.get("message", "") for s in lot.get("corrections") or [] if s.get("tag")})
    described = list((lot.get("correction") or {}).get("corrections") or [])
    second_chance = set()
    # Défauts du code client prouvés : contournés une fois par le test (consigne à la correction suivante), sinon
    # désactivés avec leur preuve ; trouvés après la dernière correction : contournés au lancement suivant.
    # Fiches du rapport CORRECTIFS.md (cucumber_correctifs)
    workarounds = lot.setdefault("contournements", {})
    workaround = {t: w for t, w in workarounds.items()
                  if w.get("statut") == "a_faire" and not w.get("tente") and t in result["scenarios"]}
    # Autonomie : changements de données (Given) proposés par la correction, à appliquer au tour suivant. À la
    # reprise d'un lot, ceux proposés au run précédent (restantes « validation_humaine ») sont repris d'office.
    to_apply, applied_once = {}, set()
    if cucumber_decisions.autonomous():
        previous = (lot.get("correction") or {}).get("restantes_detail") or []
        to_apply = cucumber_decisions.data_changes_to_apply(previous, set(result["scenarios"]))
        for tag, entries in to_apply.items():
            for entry in entries:
                print(f"[LOT {label}] 🤖 Reprise : changement de données décidé par l'agent, appliqué à la prochaine "
                      f"correction — {entry['valeur'].get('step', '')} « {entry['valeur'].get('avant', '')} » → "
                      f"« {entry['valeur'].get('apres', '')} ».")
    # Cause prouvée par la dernière correction de chaque scénario (cucumber_fix_budget.proven_causes) ; le dernier
    # run a-t-il été lu par une correction ?
    proven, last_run_read, quota_hit = {}, False, False
    lesson_candidates = {}

    def apply_findings(fix_result: dict, scope: dict, source: str) -> tuple:
        """
        Constats et « restantes » structurés d'une réponse (correction ou analyse du dernier run) : déploiement et
        cause hors test PROUVÉE (extrait retrouvé dans le journal ou les logs serveur) → statut hors test ; validation
        humaine → décision ; le reste gardé pour le bilan. Renvoie ({tag: mise à jour}, [refus]).
        """
        deployed, refused = cucumber_diagnostic.deployment_findings(fix_result, result["scenarios"])
        for tag, update in deployed.items():
            result["scenarios"][tag].update(update)
            print(f"[LOT {label}] 🚚 {result['scenarios'][tag]['id']} : {update['motif']}")
        remaining = cucumber_diagnostic.parse_remaining(fix_result)
        constats = list(fix_result.get("constats") or []) + cucumber_diagnostic.remaining_constats(remaining)
        environment, env_refused = cucumber_diagnostic.environment_findings(
            {"constats": constats}, {t: v for t, v in result["scenarios"].items() if t in scope},
            lambda item, proof: server_log_contains(client, item, proof))
        for tag, update in environment.items():
            known = workarounds.get(tag) or {}
            if cucumber_decisions.validated_version() and not known.get("tente") \
                    and known.get("statut") in (None, "a_faire"):
                # Version validée : le processus fonctionne chez le client, une cause hors test vient d'abord des
                # données du test (lot 46, 9-10/12 : réserve ALS sans destination de rangement, alors que les runs
                # verts partaient d'une réserve FAT). Une correction avec d'autres données réelles est demandée.
                workarounds[tag] = workaround[tag] = {
                    "statut": "a_faire", "scenario": result["scenarios"][tag]["id"], "source": source,
                    "cause": update["motif"], "preuve": "", "version_validee": True}
                print(f"[LOT {label}] 🛠 {result['scenarios'][tag]['id']} : cause hors test ({update['motif'][:200]}) "
                      f"— version validée : nouvel essai avec d'autres données réelles avant toute conclusion.")
                continue
            result["scenarios"][tag].update(update)
            print(f"[LOT {label}] 🌐 {result['scenarios'][tag]['id']} : {update['motif']}")
            # Blocage d'environnement PROUVÉ : le lot s'arrête (ni correction ni run), la génération aussi
            lot.setdefault("blocage_environnement", []).append({
                "scenario": result["scenarios"][tag]["id"], "preuve": update["motif"],
                "action": update.get("reactivation") or cucumber_a_revoir.CAUSES["environnement"][1]})
        # Défaut du code client prouvé : contournement demandé une fois, sinon désactivation avec sa preuve
        defects, defect_refused = cucumber_diagnostic.defect_findings(
            fix_result, {t: v for t, v in result["scenarios"].items() if t in scope},
            lambda item, proof: server_log_contains(client, item, proof))
        kept = lot.setdefault("correction", {}).setdefault("constats", [])
        for constat in fix_result.get("constats") or []:
            if isinstance(constat, dict) and constat.get("type") == "defaut_code":
                scenario = (result["scenarios"].get(str(constat.get("tag", "")).strip()) or {}).get("id", "")
                kept[:] = [c for c in kept if (c.get("tag"), c.get("detail")) != (constat.get("tag"),
                                                                                   constat.get("detail"))]
                kept.append({**constat, "scenario": scenario, "source": source})
        for tag, update in defects.items():
            entry = next((e for e in remaining if e["tag"] == tag and e["nature"] == "defaut_code_prouve"), {})
            known = workarounds.get(tag) or {}
            scenario_id = result["scenarios"][tag]["id"]
            if not known.get("tente") and known.get("statut") in (None, "a_faire"):
                workarounds[tag] = workaround[tag] = {"statut": "a_faire", "scenario": scenario_id, "source": source,
                                                      "cause": entry.get("cause", ""), "preuve": entry.get("preuve", "")}
                print(f"[LOT {label}] 🛠 {scenario_id} : défaut du code client prouvé — contournement demandé à la "
                      f"prochaine correction (CORRECTIFS.md).")
            else:
                result["scenarios"][tag].update(update)
                environment[tag] = update
                known["statut"] = "non_contournable"
                print(f"[LOT {label}] 🧱 {scenario_id} : défaut du code client prouvé, non contournable — "
                      f"{update['motif']}")
        for entry in remaining:
            if (entry["nature"] == "hors_test_prouvee" and entry["tag"] not in environment) or (
                    entry["nature"] == "defaut_code_prouve" and entry["tag"] not in defects):
                # Preuve non retrouvée : la cause reste à vérifier, jamais prise pour prouvée
                entry.update(nature="a_verifier", cause=entry["cause"] + " (preuve non retrouvée dans le journal ni "
                                                                         "dans les logs serveur du run)")
            if entry["nature"] == "validation_humaine" and entry["tag"] in result["scenarios"]:
                record = (cucumber_decisions.record_agent_decision if cucumber_decisions.autonomous()
                          else cucumber_decisions.propose)
                scenario_id = result["scenarios"][entry["tag"]]["id"]
                record(client, "donnees", f"{scenario_id} : validation demandée par la correction — {entry['cause']}",
                       scenario=scenario_id, lot=lot.get("numero"), avant=[entry["valeur"].get("avant", "")],
                       apres=[entry["valeur"].get("apres", "")], cause=entry["cause"])
            entry["source"] = source
        if remaining:
            # Gardés pour le bilan, jamais perdus : lignes (ancien format) et détail structuré
            kept = lot.setdefault("correction", {})
            lines_kept = kept.setdefault("restantes", [])
            lines_kept += [line for line in map(cucumber_diagnostic.remaining_line, remaining)
                           if line not in lines_kept]
            kept.setdefault("restantes_detail", []).extend(remaining)
        deployed.update(environment)
        return deployed, refused + env_refused + defect_refused
    # Plafond adaptatif (cucumber_fix_budget) : on continue tant que l'échec change, scénario par scénario
    for attempt in range(cucumber_fix_budget.max_attempts() if mode else 0):
        bad = {t: v for t, v in to_fix().items() if t not in stuck}
        if not bad or cucumber_cost.over_budget(lot, label):
            break
        sent = {t: dict(v) for t, v in bad.items()}
        print(f"[LOT {label}] Correction après exécution {attempt + 1} : {len(bad)} scénario(s) invalide(s) "
              f"ou faible(s)" + (f" ({len(stuck)} bloqué(s), même échec après correction)" if stuck else "") + ".")
        lines = []
        for tag, item in bad.items():
            linked = tests.get(spec_of.get(item["id"], ""), [])
            hint = cucumber_verify.failure_hint(item["motif"])
            lines.append(f"- {item['id']} [tag {tag}] : {item['motif']}" + (
                f" ; test Standard lié : '{linked[0].get('extrait', linked[0]['path'])}'" if linked else "")
                + (f" — piste : {hint}" if hint else ""))
            if tag in second_chance:
                lines.append(
                    "  ⚠️ MÊME ÉCHEC après ta correction précédente : sa cause était une hypothèse, elle est réfutée. "
                    "Avant toute modification, PROUVE la cause sur CE run : requêtes en base sur les données "
                    "générées par le dernier run (identifiants et codes de ce run, statuts, messages d'erreur des "
                    "tables d'intégration), journal du serveur si disponible, et au besoin un diagnostic temporaire "
                    "(sortie lue au run suivant). Cite la preuve dans « preuves_base » ; ne corrige que ce qui est "
                    "prouvé. Pas de preuve possible : ne modifie rien et explique ce qui manque dans « restantes ».")
            # Sortie d'un diagnostic temporaire exécuté au tour précédent
            lines += cucumber_diagnostic.diagnostic_lines(item)
            if tag in workaround and not workaround[tag].get("tente"):
                lines += cucumber_diagnostic.workaround_lines(tag, workaround[tag])
                workaround[tag]["tente"] = True
            if tag in to_apply:
                lines += cucumber_decisions.apply_instruction_lines(to_apply[tag])
        lines += [f"- {e}" for e in violations]
        # Logs serveur du run de vérification (Groundcover, si activé) : fenêtre de chaque step en échec
        gc_block = build_mcp_logs_block("cucumber-verify-fix", client, [
            {"id": v["id"], "step": v.get("step", ""), "heure": v.get("heure", "")} for v in bad.values()],
            build=next((v.get("build") for v in bad.values() if v.get("build")), ""))
        prompt = render_prompt("cucumber_client_fix", **{"logs_block": "", "donnees_test": cucumber_test_data.prompt_block(), "regle_spec_code": cucumber_decisions.spec_code_rule(), "regle_donnees": cucumber_decisions.data_change_rule(), "competences": skills.prompt_block("cucumber-correction", "\n".join(lines)), **values, "logs_block": values.get("logs_block", "") + gc_block, "donnees_test": values.get("donnees_test", cucumber_test_data.prompt_block()) + test_selection_block(client, worktree, files)}, lot_label=label, etape="VÉRIFICATION PAR EXÉCUTION",
                               erreurs="\n".join(lines) + cucumber_handover.block(lot, bad)
                               + cucumber_incidents.context_block(
                                   client, [{"step": v.get("step", ""), "message": v.get("motif", "")}
                                            for v in bad.values()]),
                               fichiers="\n".join(f"- {f}" for f in files))
        before = cucumber_a_revoir.snapshot(worktree, files)
        fingerprint = tests_fingerprint(worktree)
        verify_model, effort = verify_fix_model(model)
        # Modèle dédié : appel neuf (la reprise de la session imposerait le modèle du lot et relirait tout son
        # contexte, l'essentiel du coût d'une correction après exécution)
        followup_lot = None if verify_model != model else lot
        returncode, output, usage, limit_hit, used_model, effort = cucumber_followup(
            followup_lot, prompt, verify_model, effort, lot_tools(values),
            str(_env_int("CUCUMBER_FIX_MAX_TURNS", 10)), run_dir,
            db_log=lot.setdefault("base", []), db_step="correction après exécution", mcp_step="cucumber-verify-fix",
            fresh=cucumber_handover.enabled())
        report_token_usage(work_key, "cucumber-verify-fix", used_model, usage, len(prompt), returncode, effort)
        on_usage(usage)
        if limit_hit:
            quota_hit = True
            break
        last_run_read = True
        # D8 : déploiement retenu seulement si l'extrait cité par l'agent est dans le journal de l'exécution
        fix_result = cucumber_diagnostic.parse_fix_result(output)
        # Correction identifiée mais non appliquée (tours épuisés) : un appel court l'applique avec la preuve obtenue
        pending = cucumber_diagnostic.pending_corrections(fix_result, set(bad))
        if pending and tests_fingerprint(worktree) == fingerprint and not cucumber_cost.over_budget(lot, label):
            print(f"[LOT {label}] 🔧 Correction identifiée mais non appliquée ({len(pending)}) : appel court pour "
                  f"l'appliquer avec la preuve déjà obtenue.")
            apply_prompt = cucumber_diagnostic.apply_pending_prompt(pending)
            session = (usage or {}).get("session_id", "")
            # Reprise bon marché seulement à l'identique (même prompt système, outils, serveurs MCP, modèle, effort)
            # et cache encore chaud ; sinon appel neuf minimal (le prompt porte la correction et sa preuve)
            same_system = (followup_lot or {}).get("systeme", "") if (followup_lot or {}).get("session") == session                 else ""
            same_system = same_system if same_system and os.path.exists(same_system) else ""
            warm = bool(session) and cucumber_cost.session_warm(session)
            returncode, more_output, more, limit_hit = run_cucumber_claude(
                apply_prompt, used_model, lot_tools(values), str(_env_int("CUCUMBER_APPLY_MAX_TURNS", 6)), run_dir,
                effort, same_system if warm else "", db_log=lot.setdefault("base", []),
                db_step="application de la correction identifiée", resume=session if warm else "",
                **(mcp_kwargs("cucumber-verify-fix") if warm else {}))
            report_token_usage(work_key, "cucumber-verify-apply", used_model, more, len(apply_prompt), returncode,
                               effort)
            on_usage(more)
            if limit_hit:
                quota_hit = True
                break
            applied = cucumber_diagnostic.parse_fix_result(more_output)
            if applied:
                fix_result = cucumber_diagnostic.merge_applied(fix_result, applied)
        cucumber_handover.record_attempt(lot, f"correction {attempt + 1}", fix_result, sent)
        described += [c for c in fix_result.get("corrections") or [] if isinstance(c, dict)]
        for fixed_item in fix_result.get("corrections") or []:
            tag = str(fixed_item.get("tag", "")).strip() if isinstance(fixed_item, dict) else ""
            if tag in workarounds and isinstance(fixed_item.get("contournement"), dict):
                workarounds[tag]["contournement"] = fixed_item["contournement"]
                print(f"[LOT {label}] 🛠 {workarounds[tag].get('scenario', tag)} : contournement appliqué — "
                      f"{fixed_item['contournement'].get('evite', '') or fixed_item.get('correction', '')}")
        skills.record_use(fix_result.get("competences_utilisees") or [])
        new_causes = cucumber_fix_budget.proven_causes(fix_result)
        # Leçons : cause prouvée déjà connue = erreur de l'agent ; sinon leçon candidate, confirmée au run suivant
        lessons = cucumber_lessons.load(client)
        for fixed_item in fix_result.get("corrections") or []:
            if not isinstance(fixed_item, dict):
                continue
            tag = str(fixed_item.get("tag", "")).strip()
            already = cucumber_lessons.match(lessons, fixed_item)
            if already:
                origin = {"lot": lot.get("numero"), "scenario": (result["scenarios"].get(tag) or {}).get("id", tag)}
                print(f"[LOT {label}] ⛔ Erreur de l'agent : leçon déjà connue, n° {already['numero']} — "
                      f"{already['regle']}")
                cucumber_lessons.record_recurrence(client, already["numero"], origin)
                lot.setdefault("lecons_recidives", []).append({**origin, "numero": already["numero"],
                                                               "regle": already["regle"]})
                continue
            candidate = cucumber_lessons.lesson_from_fix(fixed_item)
            if candidate:
                lesson_candidates[tag] = candidate
        deployed, refused = apply_findings(fix_result, bad, f"correction {attempt + 1}")
        for tag in list(to_apply):
            if tag in bad:
                applied_once.add(tag)
        to_apply = {t: v for t, v in to_apply.items() if t not in applied_once}
        if cucumber_decisions.autonomous():
            for tag, entries in cucumber_decisions.data_changes_to_apply(
                    cucumber_diagnostic.parse_remaining(fix_result), set(bad)).items():
                if tag not in applied_once:
                    to_apply[tag] = entries
                    for entry in entries:
                        print(f"[LOT {label}] 🤖 Décision prise par l'agent (autonomie) : {entry['valeur'].get('step', '')} "
                              f"« {entry['valeur'].get('avant', '')} » → « {entry['valeur'].get('apres', '')} » — "
                              f"{entry['cause']} ; appliquée au tour suivant.")
        for error in refused:
            print(f"[LOT {label}] ⛔ {error}")
        violations = refused + cucumber_a_revoir.check_corrections(worktree, before)
        for error in violations:
            print(f"[LOT {label}] ⛔ {error}")
        held = hold_meaning_changes(client, worktree, before, conventions.get("client_tag", ""), label, lot)
        # Correction sans aucune modification des fichiers de test : rien de nouveau à exécuter
        unchanged = tests_fingerprint(worktree) == fingerprint
        if lot.get("blocage_environnement"):
            print(f"[LOT {label}] ⛔ Blocage d'environnement prouvé : arrêt du lot, sans nouvelle correction ni "
                  f"nouveau run.")
            break
        files[:] = list(dict.fromkeys(files + cucumber_tools.lot_files(worktree, [])))
        check = verify_cucumber_lot(client, label, worktree, base, cucumber_std_dir, files, compile_cmd, dry_run_cmd,
                                    values, model, work_key, run_dir, on_usage, inspired_of(results), context,
                                    lot.setdefault("base", []), lot)
        if not check["ok"] and not check.get("environnement"):
            break
        bad = {t: v for t, v in bad.items() if t not in deployed and v["id"] not in held}
        present = cucumber_verify.tagged_scenarios(worktree, files, bad)
        for tag in set(bad) - set(present):
            result["scenarios"][tag].update(statut="supprime", motif="supprimé par la correction")
        stop, base, sources = on_branch(base, sources)
        if present and stop:
            print(f"[LOT {label}] ⛔ Revérification arrêtée : {stop}")
            break
        if present and unchanged:
            print(f"[LOT {label}] ⏭ Correction sans modification des fichiers de test : exécution non relancée.")
            present = {}
        if present:
            again = cucumber_verify.verify_lot(mode, worktree, base, build, files,
                                               {t: scenarios[t] for t in present}, kinds,
                                               f"lot{number}-r{attempt + 1}", sources, init_tags)
            print_init_line(label, again)
            init_runs += [again["init"]] if again.get("init") else []
            builds += again["builds"]
            result["scenarios"].update(again["scenarios"])
            last_run_read = False
            # Leçon confirmée : la cause corrigée ne revient pas (scénario vert, ou échec qui a changé)
            for tag, candidate in list(lesson_candidates.items()):
                after = again["scenarios"].get(tag)
                if after is not None and tag in sent and (
                        after.get("statut") == "pertinent"
                        or cucumber_fix_budget.signature(after) != cucumber_fix_budget.signature(sent[tag])):
                    lesson = cucumber_lessons.add(client, candidate, {"lot": lot.get("numero"),
                                                                      "scenario": after.get("id", tag)})
                    lot.setdefault("lecons_apprises", []).append(lesson["numero"])
                    print(f"[LOT {label}] 📘 Leçon n° {lesson['numero']} retenue pour le client : {lesson['regle']}"
                          + (" (contrôle automatique)" if lesson.get("controle") else ""))
                lesson_candidates.pop(tag, None)
        # Dossier de passation : résultat de cette tentative (vert, même échec, nouvel échec, non relancé)
        cucumber_handover.record_outcome(lot, result["scenarios"], set(present))
        # D7 : un diagnostic temporaire ne s'exécute qu'une fois, sa sortie est gardée dans le journal du scénario
        temporary = cucumber_diagnostic.remove_temporary(worktree)
        for rel in temporary:
            print(f"[LOT {label}] 🧹 Diagnostic temporaire exécuté puis retiré : {rel}" if present else
                  f"[LOT {label}] 🧹 Diagnostic temporaire retiré sans avoir été exécuté (aucun scénario relancé) : "
                  f"{rel}")
        # Scénario corrigé mais pas relancé (décision humaine en attente, correction sans modification) : rien de
        # nouveau à lire, on n'y revient pas
        waiting = {t for t in sent if t not in present and t in to_fix() and t not in to_apply
                   and not (t in workaround and not workaround[t].get("tente"))}
        for tag in sorted(waiting):
            print(f"[LOT {label}] ⏸ {result['scenarios'][tag]['id']} : non relancé ("
                  + ("aucune modification" if unchanged else "décision humaine en attente")
                  + "), arrêt des corrections pour ce scénario.")
        stuck |= waiting
        # Même échec qu'avant la correction : ce scénario ne repart plus (sauf diagnostic dont la sortie est nouvelle)
        newly = ((set() if temporary and present else cucumber_fix_budget.stuck_after(sent, to_fix())) - waiting
                 - set(to_apply))
        # Même message Cucumber mais cause nouvelle prouvée par la correction (autre erreur serveur, autre règle) :
        # c'est un progrès, le run suivant est analysé
        moved = {t for t in newly if new_causes.get(t) and new_causes[t] != proven.get(t)}
        for tag in sorted(moved):
            print(f"[LOT {label}] 🔎 {result['scenarios'][tag]['id']} : même message, mais cause nouvelle prouvée par "
                  f"la correction — le run suivant est analysé.")
        newly -= moved
        proven.update(new_causes)
        # Premier « même échec » : une correction de plus, qui doit d'abord prouver la cause (base, logs,
        # diagnostic) ; le second arrête ce scénario
        retry = {t for t in newly if t not in second_chance}
        second_chance |= retry
        newly -= retry
        for tag in sorted(retry):
            print(f"[LOT {label}] 🔬 {result['scenarios'][tag]['id']} : même échec après correction — une tentative "
                  f"de plus, cause à prouver d'abord (base, logs, diagnostic).")
        # Défaut du code client prouvé, contournement pas encore tenté : la correction suivante le fait
        pending = {t for t, w in workaround.items() if not w.get("tente")}
        newly -= pending
        for tag in sorted(newly):
            print(f"[LOT {label}] ⏹ {result['scenarios'][tag]['id']} : même échec après correction, arrêt des "
                  f"tentatives (cause à prouver au prochain run importé).")
        stuck |= newly
        stuck -= pending
    # Dernier run jamais lu par une correction (plafond atteint, scénario bloqué) : analysé en lecture seule, son
    # diagnostic va au bilan (une cause hors test prouvée suit le même chemin qu'en correction)
    if mode and cucumber_fix_budget.enabled() and not last_run_read and not quota_hit and to_fix() \
            and not cucumber_cost.over_budget(lot, label):
        analyse_last_run(label, lot, worktree, files, to_fix(), values, model, run_dir, work_key, on_usage,
                         apply_findings, client)
    # Échecs rendus verts sur Jenkins par les corrections de l'agent : procédure retenue comme compétence
    fixed = [t for t in initial if t in result["scenarios"] and result["scenarios"][t]["statut"] == "pertinent"]
    if mode and fixed and (described or lot.get("type") == "correction"):
        success = "\n".join(
            f"- {result['scenarios'][t]['id']} : échec « {initial[t][:400]} »" for t in fixed) + "\n\nCorrections :\n" \
            + "\n".join(f"- {c.get('tag', '')} : cause {c.get('cause', '')} ; correction {c.get('correction', '')}"
                        for c in described[:20])
        learn_skill(client, "cucumber-correction", success, f"{len(fixed)} scénario(s) vert(s) sur Jenkins après "
                    f"correction", worktree, lot.get("avant", ""), run_dir, work_key,
                    int((lot.get("tokens") or {}).get("tours") or 0))
    keep_diagnostics(lot, label, worktree, mode, conventions, lambda: on_branch(base, sources)[0])
    # Scénarios dont une modification attend une décision humaine : désactivés provisoirement, hors jugement
    waiting = set(lot.get("decisions_en_attente") or [])
    for item in result["scenarios"].values():
        if item["id"] in waiting and "décision en attente" not in item.get("motif", ""):
            item["motif"] = (item.get("motif", "") + " — décision en attente").strip(" —")
    # Défauts détectés (ticket Jira conforme au test) : gardés en échec, marqués, hors décision de désactivation
    defects = set(lot.get("defauts_detectes") or [])
    for item in result["scenarios"].values():
        if item["id"] in defects and "défaut détecté" not in item.get("motif", ""):
            item["motif"] = (item.get("motif", "") + " — défaut détecté (ticket Jira conforme au test)").strip(" —")
    # Contournements d'un défaut du code client : vert → contourné ; tenté sans succès → jugé comme un échec ; pas
    # encore tenté (défaut trouvé par l'analyse du dernier run) → au lancement suivant, hors décision de désactivation
    postponed = set()
    for tag, entry in workarounds.items():
        item = result["scenarios"].get(tag)
        if not item or entry.get("statut") != "a_faire":
            continue
        if item["statut"] == "pertinent":
            entry["statut"] = "contourne"
        elif entry.get("tente"):
            entry["statut"] = "echec_contournement"
        else:
            postponed.add(item["id"])
            if "contournement" not in item.get("motif", ""):
                item["motif"] = (item.get("motif", "") + " — défaut du code client prouvé : contournement au prochain "
                                                         "lancement (CORRECTIFS.md)").strip(" —")
            print(f"[LOT {label}] 🛠 {item['id']} : défaut du code client prouvé — contournement au prochain "
                  f"lancement, sans arrêt pour décision humaine.")
    judged = {t: v for t, v in result["scenarios"].items() if v["id"] not in waiting | defects | postponed}
    # RÈGLE 3 : désactivation des seuls blocages hors test prouvés, ou arrêt pour décision humaine
    autonomous = cucumber_decisions.autonomous()
    decision = cucumber_a_revoir.decide(judged, spec_of, autonomous=autonomous) if mode else {
        "desactiver": {}, "faibles": [], "bloquants": [], "arret": False, "motifs": [], "alertes": []}
    if cucumber_decisions.validated_version():
        # Version validée : ni désactivation ni arrêt de la génération (lot 46, 9-10/12 : 1 scénario sur 1 à
        # désactiver → arrêt pour décision humaine, les 13 autres lots de correction jamais lancés). Le scénario
        # reste actif ; ce que l'agent juge à corriger va au rapport, les lots suivants continuent.
        # Seuil dépassé : decide ne désactive rien et demande l'arrêt ; les scénarios visés sont repris sans seuil
        candidates = decision.get("desactiver") or (cucumber_a_revoir.decide(
            judged, spec_of, max_pct=100, autonomous=autonomous).get("desactiver") or {} if decision.get("arret")
            and mode else {})
        for tag, cause in candidates.items():
            item = result["scenarios"].get(tag) or {}
            lot.setdefault("correction", {}).setdefault("constats", []).append({
                "type": "a_corriger", "detail": f"{item.get('id', tag)} : resté rouge, cause hors test trouvée par "
                                                f"l'agent ({cucumber_a_revoir.CAUSES.get(cause, (cause,))[0]})",
                "fichier": item.get("id", "").split("::")[0], "preuve": (item.get("motif") or "")[:300],
                "certitude": "à vérifier", "correction": "vérifier la cause, puis corriger les données du test ou le "
                                                       "paramétrage de la copie (le processus fonctionne chez le "
                                                       "client)"})
            print(f"[LOT {label}] 📋 {item.get('id', tag)} : gardé actif (version validée), signalé au rapport « À "
                  f"corriger » au lieu d'être désactivé.")
        if decision.get("arret"):
            print(f"[LOT {label}] ⏭ Version validée : pas d'arrêt pour décision humaine (" + " ; ".join(
                decision.get("motifs") or []) + ") — les lots suivants continuent.")
        decision = {**decision, "desactiver": {}, "arret": False, "motifs": []}
    located = cucumber_verify.tagged_scenarios(worktree, files, result["scenarios"])
    # D2 : chaque désactivation est proposée (désactivation provisoire, décision en attente) ; autonomie : décidée
    # par l'agent, enregistrée, à relire
    disabled = cucumber_a_revoir.apply_decision(worktree, files, result["scenarios"], decision,
                                                conventions.get("client_tag", ""), located, pending=not autonomous)
    for entry in disabled:
        label_cause = cucumber_a_revoir.CAUSES[entry["cause"]][0]
        record = cucumber_decisions.record_agent_decision if autonomous else cucumber_decisions.propose
        record(client, "desactivation", f"{entry['fichier']} / {entry['titre']} : {label_cause} ("
               + (cucumber_a_revoir.PROVEN if entry["prouvee"] else "cause " + cucumber_a_revoir.UNPROVEN) + ")",
               fichier=entry["fichier"], titre=entry["titre"], scenario=entry["id"], lot=lot["numero"],
               cause=entry["cause"], preuve=entry["preuve"], reactivation=entry["reactivation"],
               prouvee=entry["prouvee"])
        print(f"[LOT {label}] 🔕 Désactivé, " + ("décision de l'agent" if autonomous else "décision en attente")
              + f" ({label_cause}) : {entry['fichier']} / {entry['titre']}")
    for alert in decision.get("alertes") or []:
        print(f"[LOT {label}] ⚠️ {alert} — à relire dans le bilan.")
    if decision.get("alertes"):
        lot["alertes"] = decision["alertes"]
    if disabled and not cucumber_a_revoir.runner_excludes_a_revoir(conventions.get("runner")):
        print(f"[LOT {label}] ⚠️ Le runner n'exclut pas {cucumber_a_revoir.a_revoir_tag()} : les scénarios désactivés "
              f"restent exécutés (le filtre de tags du job peut ne pas atteindre Cucumber) ; ajoute « not "
              f"{cucumber_a_revoir.a_revoir_tag()} » aux tags du runner.")
    lot["a_revoir"] = disabled
    lot["faibles"] = [{"fichier": located[t][0], "titre": located[t][1]["titre"],
                       "motif": result["scenarios"][t]["motif"]} for t in decision["faibles"] if t in located]
    if decision["arret"]:
        lot["arret"] = decision["motifs"]
        print(f"[LOT {label}] ✋ Décision humaine requise, rien n'est désactivé : " + " ; ".join(decision["motifs"]))
    else:
        lot.pop("arret", None)
    counts = {}
    for item in result["scenarios"].values():
        counts[item["statut"]] = counts.get(item["statut"], 0) + 1
    if mode:
        print(f"[LOT {label}] Vérification : " + ", ".join(f"{n} {k}" for k, n in sorted(counts.items())) + ".")
    # Donnée de référence absente créée par un initializer serveur : elle ne survit sans doute pas au clear
    initialized = ((context or {}).get("conventions") or {}).get("server_initialized_data") or []
    for item in result["scenarios"].values():
        hint = (cucumber_initializers.reference_hint(item["motif"], initialized)
                if item["statut"] == "donnee_reference" else "")
        if hint:
            item["motif"] += f" — {hint}"
            print(f"[LOT {label}] ⚠️ {item['id']} : {hint}")
    # Tests vérifiés verts : empreinte figée (jamais réécrits ensuite, hors nouvelle génération confirmée)
    cucumber_a_revoir.record_green(worktree, result["scenarios"])
    lot["execution"] = {"mode": mode or "aucun", "message": mode_message, "builds": builds,
                        "scenarios": result["scenarios"], "desactives": disabled}
    if init_runs:
        # Bilan : durée de l'init et durée des tests de chaque run, séparément ; la dernière fait foi
        lot["execution"]["init"] = init_runs[-1]
        lot["execution"]["inits"] = init_runs
    if result.get("classes_executees") is not None:
        # CUCUMBER_JACOCO=1 : part des classes de chaque spécifique du lot exécutées pendant le build client
        lot["execution"]["couverture_code"] = cucumber_verify.specific_coverage(
            lot_specs, set(result["classes_executees"]))


CUCUMBER_ENV_PREFIX = "[CUCUMBER ENVIRONNEMENT] ❌"


def retag_module(client: str, cucumber_repo_dir: str, base: str, code: str, restore: bool = False) -> int:
    """
    Module `code` exclu du périmètre testé : tag client de ses features remplacé par @MODULE_EXCLU (`restore` :
    remis), dans un espace dédié qui repart de `base`, un commit, un patch à appliquer au dépôt client. 0 token.
    """
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    if not profile.get("tag_client"):
        print("[CUCUMBER MODULES] ❌ Tag client absent du profil : rien n'est modifié.")
        return 2
    if not restore and code not in cucumber_modules.excluded(profile):
        print(f"[CUCUMBER MODULES] ❌ Le module {code} n'est pas exclu du périmètre testé : décochez-le d'abord.")
        return 2
    # Livraison autonome : le nettoyage part de la branche de travail de l'agent (sinon de la base)
    work = (profile.get("verify_branch") or "").strip() if profile.get("livraison_autonome") else ""
    start = f"origin/{work}" if work and cucumber_tools._git(cucumber_repo_dir, "rev-parse", "--verify", "-q",
                                                             f"origin/{work}").returncode == 0 else base
    try:
        result = cucumber_modules.apply_retag(cucumber_repo_dir, client, start, profile, code, restore)
    except RuntimeError as e:
        print(f"[CUCUMBER MODULES] ❌ {e}")
        return 1
    cucumber_modules.record_retag(client, code, restore, result)
    if not result["patch"]:
        print(f"[CUCUMBER MODULES] {result['message']}.")
        return 0
    print(f"[CUCUMBER MODULES] {result['message']} : {len(result['fichiers'])} feature(s)")
    for path in result["fichiers"]:
        print(f"    {path}")
    for item in result.get("retires") or []:
        print(f"    - {item['fichier']} l. {item['ligne']} retirée ({item['module']} décoché) : "
              f"{item['lignes'][0].strip()[:120]}")
    print(f"[CUCUMBER MODULES] Patch : {result['patch']}")
    if work:
        # Action lancée par une personne : livrée selon les règles de livraison (push, runs, promotion)
        delivered = autonomous_delivery(client, {}, result["worktree"], profile, decision=True)
        print(f"[CUCUMBER MODULES] Livraison : {'promue' if delivered.get('promu') else 'non promue'} — "
              f"{delivered.get('motif', '')}")
    else:
        print("[CUCUMBER MODULES] Livraison autonome désactivée : patch à appliquer à la branche lue par le job.")
    return 0


def fix_client_tags(client: str, local_cucumber_std_repo: str) -> int:
    """
    Règle rétroactive « tag client » : ajoute le tag client au-dessus des scénarios actifs qui ne l'ont pas
    (scénarios désactivés exclus), commite dans le worktree, contrôle de nouveau et régénère le patch. 0 token.
    """
    worktree = cucumber_tools.worktree_dir(client)
    state = cucumber_tools.load_state(client)
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    if not os.path.isdir(worktree) or not profile.get("tag_client"):
        print("[CUCUMBER] Correction impossible : aucune génération (worktree) ou tag client absent du profil.")
        return 2
    # Scénarios désactivés (tag générique ou variante @A_REVOIR_ENV…) : jamais le tag client sans preuve que la
    # cause a disparu (une variante du tag n'était pas reconnue : scénarios « code non déployé » réactivés)
    kept = cucumber_disabled.enforce_repo(worktree, cucumber_checks.client_feature_files(
        worktree, profile["features_root"]), profile["tag_client"], cucumber_job.load_deployment(client),
        state.get("base", ""))
    for line in cucumber_disabled.summary(kept["actions"]):
        print(f"[CUCUMBER] Désactivation : {line}")
    changed = kept["fichiers"] + [f for f in cucumber_checks.add_missing_client_tags(
        worktree, profile["features_root"], profile["tag_client"], cucumber_a_revoir.a_revoir_tag())
        if f not in kept["fichiers"]]
    if changed:
        cucumber_tools._git(worktree, "add", "--", *changed)
        cucumber_tools._git(worktree, "commit", "-m", f"Cucumber: client tag {profile['tag_client']} on scenarios "
                                                      f"written before the rule")
    check_cucumber_selection(client, worktree, local_cucumber_std_repo, profile, state, "")
    remaining = len((state.get("selection") or {}).get("retroactif") or [])
    if cucumber_tools.write_patch(worktree, state["base"], cucumber_tools.patch_path(client), client):
        print(f"[CUCUMBER] Patch régénéré : {cucumber_tools.patch_path(client)}")
    print(f"[CUCUMBER] Tag client {profile['tag_client']} ajouté dans {len(changed)} feature(s) ; "
          f"{remaining} scénario(s) encore sans tag.")
    return 0 if not remaining else 1


def check_cucumber_selection(client: str, worktree: str, cucumber_std_dir: str, profile: dict, state: dict,
                             dry_run_cmd: str) -> bool:
    """
    Sélection des scénarios livrés (0 token) : chaque scénario actif des features du client porte le tag client,
    aucun scénario désactivé n'en hérite ; puis deux dry-runs stricts, sans filtre et avec le tag client, qui
    doivent sélectionner le même nombre de scénarios, enregistré comme « nombre attendu » (state["selection"]).
    Renvoie False sur une erreur (hors environnement Maven).
    """
    client_tag, root = profile["tag_client"], profile["features_root"]
    if not client_tag or not root:
        print("[CUCUMBER] ⚠️ Sélection des scénarios non contrôlée : tag client ou racine des features absent du "
              "profil.")
        return True
    texts = {p: cucumber_tools._read_text_file(os.path.join(worktree, *p.split("/")))
             for p in cucumber_tools._git(worktree, "ls-files", "-co", "--exclude-standard", "--",
                                          "*.feature").stdout.splitlines()
             if os.path.exists(os.path.join(worktree, *p.split("/")))
             and (p.startswith(root) or p in profile["init_features"])}
    # Règle « tag client » postérieure à certains scénarios : tag absent = correction proposée, pas un échec
    tag_errors = cucumber_checks.check_client_tags(texts, client_tag)
    retroactive = [e for e in tag_errors if cucumber_checks.MISSING_CLIENT_TAG in e]
    errors = [e for e in tag_errors if e not in retroactive]
    selection = {"attendu": cucumber_verify.expected_count(texts.values(), "", cucumber_a_revoir.a_revoir_tag()),
                 "nombre_attendu": 0, "environnement": False, "retroactif": retroactive}
    if retroactive:
        print(f"[CUCUMBER] ⚠️ {len(retroactive)} scénario(s) écrit(s) avant la règle « tag client » sans le tag "
              f"{client_tag} : correction automatique proposée (onglet Cucumber).")
    if dry_run_cmd and texts:
        try:
            dry = cucumber_checks.selection_check(cucumber_tools.build_dir(client, worktree, cucumber_std_dir),
                                                  dry_run_cmd, texts, client_tag)
        except RuntimeError as e:
            dry = {"erreurs": [str(e)], "environnement": True}
        selection.update({k: v for k, v in dry.items() if k != "erreurs"})
        # Dry-run impossible (environnement Maven) : signalé sans bloquer la livraison
        errors += [] if dry.get("environnement") else dry["erreurs"]
        for error in dry["erreurs"] if dry.get("environnement") else []:
            print(f"[CUCUMBER] ⚠️ Dry-runs de sélection non concluants (environnement) : {error}")
    selection["erreurs"] = errors
    state["selection"] = selection
    cucumber_tools.save_state(client, state)
    for error in errors:
        print(f"[CUCUMBER] ❌ Sélection : {error}")
    if selection["nombre_attendu"]:
        print(f"[CUCUMBER] ✅ Nombre attendu de la livraison : {selection['nombre_attendu']} scénario(s) (deux "
              f"dry-runs, sans filtre et avec {client_tag}).")
    return not errors


def check_cucumber_lot(client: str, label: str, worktree: str, base: str, cucumber_std_dir: str, files: list,
                       compile_cmd: str, dry_run_cmd: str, inspired: list = (), context: dict = None) -> dict:
    """
    Contrôles du worktree après un lot, sans token : fichiers de l'init globale modifiés (erreur bloquante, fichier
    restauré depuis la base), fichiers des features (emplacement, casse du tag client, fichiers de données, copiés
    du Standard s'il les a), puis, avec `context` ({init, java, conventions,
    reference}), ordre d'exécution après l'init du client, purge / init réécrites, codes de référence absents de
    l'init, colonnes de tables inconnues du Standard pour le même step, scénarios dépendant de l'état laissé par un
    autre (nouvelles features), runner doublé ou incomplet, fichiers encore utilisés supprimés, tag client des
    scénarios actifs et désactivés, colonnes de contrôle non mappées par le POJO de réponse du step ; enfin
    compilation (et dry-run) si `compile_cmd`. Renvoie un résultat au format de
    cucumber_tools.verify_build.
    """
    started = time.time()
    files_check = cucumber_checks.check_lot_files(worktree, base, files, client, cucumber_std_dir, inspired,
                                                  (context or {}).get("conventions"))
    for target, source in files_check["copies"]:
        print(f"[LOT {label}] Fichier de données copié du Standard : {target} (depuis {source})")
    for rel in files_check["restaures"]:
        print(f"[LOT {label}] ⛔ Fichier de l'init globale modifié, restauré depuis la base : {rel}")
    errors = list(files_check["erreurs"]) + cucumber_a_revoir.check_deletions(worktree, base)
    # Aucune valeur du profil d'un autre client (clear, sites, codes, chemins) dans les fichiers du lot
    own_profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    errors += cucumber_isolation.check_files(client, worktree, files, own_profile, cucumber_std_dir)
    # Données uniques par feature : aucun code créé par le lot déjà écrit dans une autre feature (la suite complète
    # n'est pas rejouée après chaque lot, cucumber_delivery.full_run_due)
    errors += cucumber_data_isolation.check_lot(worktree, base, files, own_profile.get("init_features_tous")
                                                or own_profile.get("init_features") or [])
    # Configuration copiée : aucune donnée métier de la copie (OP, UP, produit…) reprise, le test crée les siennes
    errors += cucumber_copied_config.check_business_data(worktree, files, own_profile)
    # Configuration copiée : jamais de stock sur une réserve occupée dans la copie (mélange de produits refusé)
    if cucumber_copied_config.active(own_profile) and cucumber_copied_config.test_schema(own_profile):
        errors += cucumber_test_selection.occupied_reserves(
            worktree, files, cucumber_copied_config.test_schema(own_profile),
            cucumber_copied_config.reference(own_profile).get("date", ""), cucumber_copied_config.copy_query)
    # Commande (WOI) sans couple transporteur / mode d'expédition alors que les OP du client en portent un
    if os.getenv("CUCUMBER_TEST_SELECTION", "1").strip() != "0":
        transport_schema = ((cucumber_copied_config.test_schema(own_profile)
                             if cucumber_copied_config.active(own_profile) else "")
                            or os.getenv("CUCUMBER_DB_SCHEMA", "")).strip()
        errors += cucumber_test_selection.missing_transport(worktree, files, transport_schema,
                                                            cucumber_copied_config.copy_query)
    # Nettoyage des données (tests exécutables sans l'agent) : plugin, hook et catalogue installés dans le projet ;
    # step de création ou de modification sans nettoyage connu → erreur de lot
    if os.getenv("CUCUMBER_CLEANUP", "1").strip() != "0":
        for rel in cucumber_cleanup.install(worktree):
            print(f"[LOT {label}] 🧹 Nettoyage des données installé ou mis à jour : {rel}")
        errors += cucumber_cleanup.check_files(worktree, files, [cucumber_std_dir])
    # Règles métier du client (axe B) : besoin attendu avant l'action contredit par une règle active ou sans cas réel
    # dans la base de référence → erreur de lot, avant tout run
    errors += business_rules_errors(own_profile, worktree, files)
    # Leçons du client : contrôles déterministes (0 token)
    # (sauf dans les scénarios vérifiés verts : figés par le contrôle suivant, une leçon ne peut pas les réécrire)
    # Un scénario vert à sa vérification mais en échec au dernier run complet n'est plus vert : corrigeable
    full_run = cucumber_simple.last_full_run(client)
    # Scénario vérifié vert réécrit par le lot : rétabli tel qu'il a été vérifié (historique git), sans appel à l'IA
    for line in cucumber_a_revoir.restore_green(worktree, cucumber_tools.load_state(client), full_run):
        print(f"[LOT {label}] ♻️ {line}")
    errors += cucumber_lessons.check_files(worktree, files, cucumber_lessons.load(client),
                                           cucumber_a_revoir.green_ranges(worktree, cucumber_tools.load_state(client),
                                                                          full_run))
    # Un test vérifié vert n'est jamais réécrit (empreinte figée à sa vérification)
    errors += cucumber_a_revoir.check_green(worktree, cucumber_tools.load_state(client), full_run)
    # Valeurs des arguments du job Jenkins (ADDITIONAL_ARGLINE : adresses des services de test, identifiants) :
    # jamais écrites dans un fichier du client (dépôts publics), lues à l'exécution par les propriétés système
    load_job_values(client, own_profile)
    for rel in secret_tools.files_with_job_values(worktree, files):
        errors.append(f"{rel} : valeur des arguments du job Jenkins (ADDITIONAL_ARGLINE : adresse d'un service de "
                      f"test, utilisateur ou mot de passe) écrite en dur — interdit (dépôts publics) : lis-la à "
                      f"l'exécution par System.getProperty(\"<propriété>\") dans un step du projet")
    # Adresse de livraison inventée dans un fichier de données (commande, client) : remplacée par l'adresse de test
    for rel, found in cucumber_test_data.normalize_files(worktree, files, cucumber_test_data.test_address(own_profile)):
        print(f"[LOT {label}] 🏠 {cucumber_test_data.normalized_line(rel, found)}")
    if context:
        new = cucumber_checks.new_features(worktree, base, [f for f in files if f.endswith(".feature")])
        errors += cucumber_init_data.check_lot_init(worktree, files, new, context.get("init"))
        if context.get("longueurs"):
            errors += cucumber_rules.check_code_lengths(worktree, sorted(new), context["longueurs"])
        errors += cucumber_verify.check_scenario_dependencies(worktree, sorted(
            f for f in new if os.path.exists(os.path.join(worktree, *f.split("/")))))
        # Règle du témoin positif : un scénario négatif sans scénario où l'action a lieu est une erreur de lot
        errors += cucumber_verify.check_positive_witness(worktree, sorted(
            f for f in new if os.path.exists(os.path.join(worktree, *f.split("/")))))
        errors += cucumber_verify.check_table_columns(worktree, base, [f for f in files if f.endswith(".feature")
                                                     and os.path.exists(os.path.join(worktree, *f.split("/")))],
                                                     context.get("reference"))
        errors += cucumber_tools.lot_runner_errors(worktree, base, files, context.get("java"),
                                                   context.get("conventions") or {})
        conventions = context.get("conventions") or {}
        present = [f for f in files if f.endswith(".feature") and os.path.exists(os.path.join(worktree, *f.split("/")))]
        if conventions.get("client_tag"):
            # Réactivation sans preuve que la cause (code non déployé…) a disparu : le scénario reste désactivé
            kept = cucumber_disabled.enforce_repo(worktree, present, conventions["client_tag"],
                                                  cucumber_job.load_deployment(client), base)
            for line in cucumber_disabled.summary(kept["actions"]):
                print(f"[LOT {label}] Désactivation : {line}")
        # Données : rejouables d'une exécution à l'autre, créées avant d'être utilisées
        errors += cucumber_data_rules.check_idempotent_creations(worktree, present,
                                                                 cucumber_data_rules.not_idempotent(client),
                                                                 context.get("init"))
        errors += cucumber_data_rules.check_created_before_use(worktree, present, context.get("init"))
        if conventions.get("client_tag"):
            errors += cucumber_checks.check_client_tags(
                {f: cucumber_tools._read_text_file(os.path.join(worktree, *f.split("/"))) for f in present},
                conventions["client_tag"])
        errors += cucumber_versions.check_response_fields(worktree, base, present, cucumber_std_dir,
                                                          conventions.get("library_version", ""))
        # Routes HTTP écrites à la main dans les classes du projet : existantes à la version testée, preuve citée,
        # fonction de la bibliothèque réutilisée quand elle couvre la route
        errors += cucumber_routes.check_lot(worktree, files, context.get("routes"))
    if errors:
        print(f"[LOT {label}] Fichiers : {len(errors)} erreur(s) ({time.time() - started:.0f} s)")
        for error in errors[:12]:
            print(f"    - {error[:300]}")
        return {"ok": False, "etape": "fichiers", "erreurs": errors, "environnement": False}
    if not compile_cmd:
        return {"ok": True, "etape": "fichiers", "erreurs": [], "environnement": False}
    features = [f for f in files if f.endswith(".feature")]
    try:
        build = cucumber_tools.build_dir(client, worktree, cucumber_std_dir)
    except RuntimeError as e:
        return {"ok": False, "etape": "compilation", "erreurs": [str(e)], "environnement": True}
    check = cucumber_tools.verify_build(build, compile_cmd, features, dry_run_cmd)
    status = "OK" if check["ok"] else (
        "échec hors code (environnement)" if check["environnement"] else f"{len(check['erreurs'])} erreur(s)")
    print(f"[LOT {label}] {check['etape'].capitalize()} : {status} ({time.time() - started:.0f} s)")
    if check["environnement"]:
        print("\n".join(f"    {e}" for e in check["erreurs"]))
    return check


def inspired_of(results: list) -> list:
    """Scénarios Standard dont le lot s'inspire (« inspire_de » du JSON final) : guident la copie des fichiers."""
    return [str(p) for r in results or [] for p in r.get("inspire_de") or [] if p]


_JOB_VALUES_LOADED = set()


def load_job_values(client: str, profile: dict) -> None:
    """
    Valeurs des arguments du job de vérification (identifiants, adresses des services de test) enregistrées auprès
    du masquage commun, une fois par client et par processus. Jenkins injoignable : contrôle sans ces valeurs.
    """
    if client in _JOB_VALUES_LOADED or os.getenv("CUCUMBER_JOB_VALUES_CHECK", "1").strip() == "0":
        return
    _JOB_VALUES_LOADED.add(client)
    try:
        cucumber_job.prepare(cucumber_verify.verification_job(profile), profile)
    except Exception as e:  # noqa: BLE001 — contrôle facultatif : jamais bloquant
        print(f"[CUCUMBER] Arguments du job Jenkins illisibles ({type(e).__name__}) : valeurs du job non contrôlées "
              f"dans les fichiers du lot.")


def verify_cucumber_lot(client: str, label: str, worktree: str, base: str, cucumber_std_dir: str, files: list,
                        compile_cmd: str, dry_run_cmd: str, values: dict, model: str, work_key: str, run_dir: str,
                        on_usage, inspired: list = (), context: dict = None, db_log: list = None,
                        lot: dict = None, first_check: bool = False) -> dict:
    """
    Contrôles des fichiers (check_cucumber_lot, avec `context` : init du client et runner, fichiers de données du Standard copiés), puis compilation (et
    dry-run) si `compile_cmd`, en Python ; en cas d'erreurs dans les fichiers ou le code, au plus
    CUCUMBER_FIX_ATTEMPTS appels de correction limités (erreurs, fichiers du lot, catalogue Java) avec le modèle de
    correction, puis une dernière avec le modèle du lot (cucumber_fix_plan). Renvoie le dernier résultat de
    cucumber_tools.verify_build, avec "quota" si la limite de session a été atteinte. `db_log` : commandes base
    des corrections (lot["base"]). `first_check` : premier contrôle de ce que le lot a écrit, ses erreurs sont
    relevées par type (cucumber_prevention) pour être données aux lots suivants avant qu'ils écrivent.
    """
    plan = cucumber_fix_plan(model, _env_int("CUCUMBER_FIX_ATTEMPTS", 2))
    # Jusqu'au bout : tant que les erreurs évoluent, d'autres corrections avec le modèle du lot (plus de tours), au
    # plus CUCUMBER_FIX_MAX_ATTEMPTS au total ; arrêt quand les mêmes erreurs reviennent (aucun progrès)
    limit = max(len(plan), _env_int("CUCUMBER_FIX_MAX_ATTEMPTS", 6))
    if plan:
        plan += [(model, claude_effort("CLAUDE_EFFORT_CUCUMBER"))] * (limit - len(plan))
    attempts, violations, seen, tried = len(plan), [], [], {}
    fix_turns = str(_env_int("CUCUMBER_FIX_MAX_TURNS", 10))
    lot_turns = str(max(_env_int("CUCUMBER_FIX_MAX_TURNS", 10), _env_int("CUCUMBER_FIX_LOT_MAX_TURNS", 25)))
    for attempt in range(attempts + 1):
        check = check_cucumber_lot(client, label, worktree, base, cucumber_std_dir, files, compile_cmd, dry_run_cmd,
                                   inspired, context)
        if first_check and attempt == 0 and not check["environnement"]:
            cucumber_prevention.record(client, check["erreurs"], (lot or {}).get("numero"))
        if check["ok"] or check["environnement"] or attempt == attempts or (lot and cucumber_cost.over_budget(lot, label)):
            return check
        errors = frozenset(check["erreurs"])
        fix_model, effort = plan[attempt]
        if seen.count(errors) >= 2:
            # Aucun progrès : on passe au modèle du lot s'il n'a pas encore corrigé ces erreurs, sinon arrêt
            if any(m == model for m, _ in tried.get(errors, [])):
                print(f"[LOT {label}] ⚠️ Mêmes erreurs de {check['etape']} après deux corrections (dont le modèle du "
                      f"lot) : arrêt des corrections.")
                return check
            fix_model, effort = model, claude_effort("CLAUDE_EFFORT_CUCUMBER")
            print(f"[LOT {label}] Mêmes erreurs après deux corrections {plan[attempt][0]} : passage au modèle du lot.")
        seen.append(errors)
        tried.setdefault(errors, []).append((fix_model, effort))
        # Session du lot reprise seulement par le modèle du lot (elle impose son modèle) : les corrections du modèle
        # de correction (Sonnet) partent d'un appel neuf, avec les erreurs et les fichiers du lot dans le prompt
        resumed = bool(lot and lot.get("session") and resume_lot_session() and fix_model == model)
        print(f"[LOT {label}] Correction {attempt + 1}/{attempts} ({len(check['erreurs'])} erreur(s)) "
              + ("(reprise de la session du lot)..." if resumed else f"({fix_model}, effort {effort or 'défaut'})..."))
        prompt = render_prompt("cucumber_client_fix", **{"logs_block": "", "donnees_test": cucumber_test_data.prompt_block(), "regle_spec_code": cucumber_decisions.spec_code_rule(), "regle_donnees": cucumber_decisions.data_change_rule(), "competences": skills.prompt_block("cucumber-correction", " ".join(check["erreurs"])), **values}, lot_label=label, etape=check["etape"].upper(),
                               erreurs="\n".join(f"- {e}" for e in check["erreurs"] + violations),
                               fichiers="\n".join(f"- {f}" for f in files))
        before = cucumber_a_revoir.snapshot(worktree, files)
        returncode, _, usage, limit_hit, fix_model, effort = cucumber_followup(
            lot if resumed else None, prompt, fix_model, effort, lot_tools(values),
            lot_turns if fix_model == model else fix_turns, run_dir,
            db_log=db_log, db_step=f"correction ({check['etape']})")
        report_token_usage(work_key, "cucumber-fix", fix_model, usage, len(prompt), returncode, effort)
        on_usage(usage)
        if limit_hit:
            return {**check, "quota": True}
        violations = cucumber_a_revoir.check_corrections(worktree, before)
        for error in violations:
            print(f"[LOT {label}] ⛔ {error}")
        files = list(dict.fromkeys(files + cucumber_tools.lot_files(worktree, [])))
    return check


def print_profile(profile: dict) -> None:
    """Profil client appliqué, en résumé, et ses avertissements (champs vides, valeurs déduites)."""
    codes = ", ".join(f"{len(v)} {cucumber_init_data.LABELS.get(k, k)}"
                      for k, v in (profile.get("reference_codes") or {}).items() if v) or "aucun code"
    print(f"[CUCUMBER PROFIL] Racine {profile['features_root'] or '?'} ; tag {profile['tag_client'] or '?'} ; init "
          f"{', '.join(profile['init_features']) or 'aucune'} ({profile['init_tags'] or 'sans tag'}) ; clear "
          f"{profile['clear_name'] or '?'} ; {len(profile['spec_files'])} fichier(s) du module spécifique ; runner "
          f"{(profile['runner'] or {}).get('classe') or '?'} ; {codes} ; bibliothèque "
          f"{profile['library_version'] or '?'} ; serveur {profile['server_version'] or '?'}")
    for warning in profile["avertissements"]:
        print(f"[CUCUMBER PROFIL] ⚠️ {warning}")


def detect_cucumber_profile(client: str, cucumber_repo_dir: str, base: str, local_cucumber_std_repo: str,
                            odatio_version: str, client_root: str = "") -> dict:
    """
    Profil client détecté dans le dépôt <client>-cucumber à `base` (profil.json pour l'IHM) ; {} en cas d'erreur.
    `client_root` : dépôts de l'application du client, où son clear est cherché (jamais repris d'un autre client).
    """
    try:
        runners = cucumber_tools.standard_java_catalogue(local_cucumber_std_repo, odatio_version).get("runners", [])
        profile = cucumber_profile.detect_in_base(client, cucumber_repo_dir, base, local_cucumber_std_repo, runners,
                                                  odatio_version, client_root)
    except RuntimeError as e:
        print(f"[CUCUMBER PROFIL] ❌ Détection impossible : {e}")
        return {}
    print_profile(profile)
    print(f"[CUCUMBER PROFIL] Profil : {cucumber_profile.profile_path(client)}")
    return profile


def std_features_dir(local_cucumber_std_repo: str) -> str:
    return os.path.join(local_cucumber_std_repo, *cucumber_init.RESOURCES_DIR.split("/"), "features") \
        if local_cucumber_std_repo else ""


def write_known_values(client: str, profile: dict, inventory: dict, worktree: str, local_cucumber_std_repo: str) -> str:
    """valeurs_connues.md des lots (index des 6 sources recalculé sur le worktree), chemin renvoyé."""
    index = cucumber_testability.known_values(client, profile, inventory, worktree,
                                              std_features_dir(local_cucumber_std_repo),
                                              cucumber_testability.document_paths(client))
    cucumber_testability.save_index(client, index)
    path = os.path.join(cucumber_tools.cache_dir(client), "valeurs_connues.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(cucumber_testability.index_markdown(index))
    print(f"[CUCUMBER] Valeurs connues (6 sources) : {len(index)} valeur(s) — {path}")
    return path


def detect_init_facts(client: str, cucumber_repo_dir: str, base: str, local_cucumber_std_repo: str,
                      odatio_version: str, client_root: str = "") -> dict:
    """
    Profil client puis faits de l'initialisation des données, relevés dans le worktree détaché du dépôt client à
    `base` (lecture seule). Lève RuntimeError si le profil ne peut pas être détecté.
    """
    if not detect_cucumber_profile(client, cucumber_repo_dir, base, local_cucumber_std_repo, odatio_version,
                                   client_root):
        raise RuntimeError("profil client non détecté (worktree du dépôt client impossible à créer)")
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    return cucumber_detection.init_facts(cucumber_profile.base_worktree_dir(client), client, profile,
                                         cucumber_tools.load_inventory(client))


def current_init_status(client: str, facts: dict) -> dict:
    """État de l'init d'après les faits, le profil appliqué et le dernier run importé."""
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    index = cucumber_import.load_index(client)
    numero = max((e["numero"] for e in index.get("imports") or []), default=0)
    analysis = cucumber_import.load_analysis(client, numero)
    return cucumber_detection.init_status(facts, profile, client, analysis or {}, cucumber_import.imports_dir(client))


def print_init_status(client: str, facts: dict) -> dict:
    status = current_init_status(client, facts)
    print(f"[CUCUMBER DÉTECTION] Initialisation des données : {cucumber_detection.state_label(status)}")
    for finding in status["constats"]:
        print(f"  - {finding['libelle']} : {finding['message']}")
        for proof in finding["preuves"][:3]:
            print(f"      {cucumber_detection.proof_line(proof)}")
    return status


def initializer_sources(client_root: str, items: list, target_dir: str) -> dict:
    """Sources des initializers des données à recréer, copiées dans `target_dir` pour être lues : {classe: copie}."""
    repos, out = cucumber_tools.git_repos(client_root), {}
    for item in items:
        classe = item["donnee"].get("classe", "")
        repo = repos.get(item["donnee"].get("depot", ""))
        if not classe or classe in out or not repo:
            continue
        # Lu sur la référence distante (copies mises à jour par fetch, arbre de travail non à jour)
        ref = cucumber_tools.client_ref(repo)
        found = [p for p in cucumber_tools._git(repo, "ls-tree", "-r", "--name-only", ref).stdout.splitlines()
                 if p.endswith(f"/{classe}.java")]
        if found:
            target = os.path.join(target_dir, f"{classe}.java")
            os.makedirs(target_dir, exist_ok=True)
            with open(target, "w", encoding="utf-8") as f:
                f.write(cucumber_tools._git(repo, "show", f"{ref}:{found[0]}").stdout)
            out[classe] = target
    return out


def recreate_initializer_data(client: str, worktree: str, items: list, client_root: str, cucumber_std_dir: str,
                              profile: dict) -> list:
    """
    Steps du projet de recréation des données d'initializers (point 5) : un appel Claude (cucumber_init_recreation)
    puis au plus CUCUMBER_FIX_ATTEMPTS corrections, chacune contrôlée en Python (cucumber_recreation.check_project_steps,
    puis compilation et dry-run des features d'init si CUCUMBER_COMPILE_CMD). Renvoie les erreurs restantes.
    """
    project = [e for e in items if e["mode"] == "projet"]
    run_dir = cucumber_tools.cache_dir(client)
    sources = initializer_sources(client_root, project, os.path.join(run_dir, "initializers"))
    std_java = cucumber_tools.standard_java_catalogue(cucumber_std_dir, profile.get("server_version", ""))
    std_expressions = cucumber_versions.std_snapshot(cucumber_std_dir, "HEAD")["steps"]
    features = init_features(worktree)
    lines = [f"- « {e['expression']} » : {e['donnee'].get('entite')} {e['donnee']['code']} — initializer "
             f"{e['donnee'].get('classe')} ({e['donnee'].get('depot')}) ; source : "
             f"'{sources.get(e['donnee'].get('classe'), 'introuvable : Grep dans le dépôt ' + e['donnee'].get('depot', '?'))}'"
             for e in project]
    values = {"client_name": client, "worktree": worktree, "java_path": cucumber_recreation.java_path(client),
              "package": f"cucumber.features.{cucumber_tools.java_package_segment(client)}",
              "clear_step_java": os.path.join(worktree, *cucumber_init.clear_step_path(client).split("/")),
              "java_std": std_java["java_std"], "steps_example": std_java["steps_example"] or "aucune",
              "donnees": "\n".join(lines)}
    return write_init_steps(client, worktree, "cucumber_init_recreation", values,
                            lambda: cucumber_recreation.check_project_steps(worktree, items, std_expressions),
                            features, cucumber_std_dir, "Steps de recréation", "cucumber-init-recreation")


def init_features(worktree: str) -> list:
    """Features d'init du worktree d'initialisation (chemins relatifs)."""
    return [os.path.relpath(os.path.join(d, n), worktree).replace("\\", "/")
            for d, _, names in os.walk(os.path.join(worktree, *cucumber_init.RESOURCES_DIR.split("/"), "features"))
            for n in names if n.endswith(".feature") and cucumber_init.INIT_DIR in d]


# Points restants et dépendances non vérifiables par l'API déclarés par Claude à la dernière écriture de steps
# d'init, par libellé (résultat de la préparation)
INIT_REMAINING, INIT_UNVERIFIABLE = {}, {}


def write_init_steps(client: str, worktree: str, prompt_name: str, values: dict, check, features: list,
                     cucumber_std_dir: str, label: str, usage_step: str) -> list:
    """
    Steps du projet de l'init écrits par un appel Claude (`prompt_name`), puis au plus CUCUMBER_FIX_ATTEMPTS
    corrections, chacune contrôlée en Python (`check()`, puis compilation et dry-run des features d'init si
    CUCUMBER_COMPILE_CMD). Renvoie les erreurs restantes.
    """
    run_dir = cucumber_tools.cache_dir(client)
    compile_cmd = os.getenv("CUCUMBER_COMPILE_CMD")
    compile_cmd = cucumber_tools.DEFAULT_COMPILE_CMD if compile_cmd is None else compile_cmd.strip()
    model = os.getenv("CLAUDE_MODEL_CUCUMBER", "").strip() or "sonnet"
    errors = []
    for attempt in range(1 + _env_int("CUCUMBER_FIX_ATTEMPTS", 2)):
        prompt = render_prompt(prompt_name, **values,
                               erreurs="\n".join(f"- {e}" for e in errors) or "aucune (première tentative)")
        effort = cucumber_fix_effort() if attempt else claude_effort("CLAUDE_EFFORT_CUCUMBER")
        returncode, output, usage, limit_hit = run_cucumber_claude(
            prompt, model, CUCUMBER_TOOLS, str(_env_int("CUCUMBER_FIX_MAX_TURNS", 10) * 2), run_dir, effort)
        report_token_usage(f"{client}-init", usage_step, model, usage, len(prompt), returncode, effort)
        final = cucumber_diagnostic.parse_fix_result(output)
        INIT_REMAINING[label] = final.get("restantes") or []
        INIT_UNVERIFIABLE[label] = final.get("non_verifiables") or []
        if limit_hit:
            return errors + [f"quota ou budget atteint pendant l'écriture ({label.lower()})"]
        errors = check()
        if not errors and compile_cmd:
            try:
                build = cucumber_tools.verify_build(cucumber_tools.build_dir(client, worktree, cucumber_std_dir),
                                                    compile_cmd, features, cucumber_tools.DEFAULT_DRY_RUN_CMD)
            except RuntimeError as e:
                build = {"ok": False, "environnement": True, "erreurs": [str(e)]}
            if not build["ok"] and not build.get("environnement"):
                errors = build["erreurs"]
            elif not build["ok"]:
                print(f"[CUCUMBER INIT] ⚠️ {label} : compilation non vérifiée (environnement Maven) : "
                      f"{build['erreurs'][0] if build['erreurs'] else '?'}")
        print(f"[CUCUMBER INIT] {label}, tentative {attempt + 1} : "
              + ("OK" if not errors else f"{len(errors)} erreur(s) — {errors[0]}"))
        if not errors:
            return []
    return errors


def write_environment_steps(client: str, worktree: str, checks: list, recreations: list, cucumber_std_dir: str,
                            profile: dict) -> list:
    """
    Steps du projet de l'init qui recréent les corrections manuelles de l'environnement et contrôlent ses
    dépendances en lecture seule (points 9g, 9h, cucumber_environment). Renvoie les erreurs restantes.
    """
    std_java = cucumber_tools.standard_java_catalogue(cucumber_std_dir, profile.get("server_version", ""))
    std_expressions = cucumber_versions.std_snapshot(cucumber_std_dir, "HEAD")["steps"]
    controls, manual = cucumber_environment.prompt_items(checks, recreations)
    values = {"client_name": client, "worktree": worktree, "java_path": cucumber_environment.java_path(client),
              "package": f"cucumber.features.{cucumber_tools.java_package_segment(client)}",
              "clear_step_java": os.path.join(worktree, *cucumber_init.clear_step_path(client).split("/")),
              "java_std": std_java["java_std"], "steps_example": std_java["steps_example"] or "aucune",
              "check_expression": cucumber_environment.check_expression(client),
              "recreation_expression": cucumber_environment.recreation_expression(client),
              "controles": controls, "recreations": manual}
    label = "Steps d'environnement"
    INIT_UNVERIFIABLE.pop(label, None)
    errors = write_init_steps(client, worktree, "cucumber_init_environnement", values,
                              lambda: cucumber_environment.check_steps(worktree, client, checks, recreations,
                                                                       std_expressions)
                              + cucumber_environment.unconfirmed_failures(worktree, client),
                              init_features(worktree), cucumber_std_dir, label, "cucumber-init-environnement")
    # Dépendances que l'API ne permet pas de vérifier : retirées du contrôle, avertissement non bloquant
    return {"erreurs": errors, "non_verifiables": INIT_UNVERIFIABLE.get(label) or []}


def run_cucumber_init(args, local_client_repo: str, local_cucumber_std_repo: str, cucumber_repo_dir: str,
                      base: str, odatio_version: str = "") -> int:
    """
    Lot d'initialisation des données (patch séparé), selon l'état détecté de l'init du client : absente,
    Init_<MODULE> du Cucumber Standard copiées pour les modules détectés dans les dépôts et l'inventaire du client
    (ou --init-modules, qui force cette copie) ; incomplète, compléments seuls (run_cucumber_init_complements) ;
    complète, rien (0 token). Seule exception : les steps du projet (données d'initializers effacées par le clear
    sans step du Standard reconnu, contrôle de l'environnement), écrits par un appel Claude borné. Renvoie le code
    de sortie.
    """
    code = _run_cucumber_init(args, local_client_repo, local_cucumber_std_repo, cucumber_repo_dir, base,
                              odatio_version)
    if code and not (cucumber_tools.load_state(args.client_name).get("preparation") or {}).get("date", "") >= \
            INIT_STARTED[0]:
        cucumber_results.record_preparation(args.client_name, False, "La préparation a échoué : voir le journal "
                                            "technique (mode expert).")
    return code


INIT_STARTED = [""]


def _run_cucumber_init(args, local_client_repo: str, local_cucumber_std_repo: str, cucumber_repo_dir: str,
                       base: str, odatio_version: str = "") -> int:
    client = args.client_name
    INIT_STARTED[0] = datetime.now().isoformat(timespec="seconds")
    if not args.init_modules.strip():
        # Lot d'initialisation selon l'état détecté : init absente -> init complète, incomplète -> compléments seuls
        subprocess.run(["git", "-C", cucumber_repo_dir, "fetch", "origin", "--prune"], capture_output=True)
        try:
            facts = detect_init_facts(client, cucumber_repo_dir, base, local_cucumber_std_repo, odatio_version,
                                      local_client_repo)
        except RuntimeError as e:
            print(f"[CUCUMBER INIT] ❌ {e}")
            cucumber_results.record_preparation(client, False, f"La préparation a échoué : {e}")
            return 1
        status = print_init_status(client, facts)
        if status["etat"] == "complete":
            print("[CUCUMBER INIT] Initialisation complète : aucun lot d'initialisation à générer.")
            cucumber_results.record_preparation(client, True, "Les données de test sont déjà complètes : rien à "
                                                "préparer.")
            return 0
        if status["etat"] == "incomplete":
            return run_cucumber_init_complements(client, local_client_repo, local_cucumber_std_repo,
                                                 cucumber_repo_dir, base, facts, status)
    if args.init_modules.strip():
        modules = {m.strip().upper() for m in args.init_modules.split(",") if m.strip()}
        known = set(cucumber_init.std_init_files(local_cucumber_std_repo)) or set(cucumber_init.INIT_MODULES)
        unknown = modules - known
        if unknown:
            print(f"❌ Module(s) inconnu(s) : {', '.join(sorted(unknown))} (attendus : "
                  f"{', '.join(sorted(known))}).")
            return 2
        print(f"[CUCUMBER INIT] Modules choisis : {', '.join(sorted(modules))}")
    else:
        modules = cucumber_init.client_modules(local_client_repo, cucumber_tools.load_inventory(client),
                                               set(cucumber_init.std_init_files(local_cucumber_std_repo))
                                               or cucumber_init.INIT_MODULES)
        print(f"[CUCUMBER INIT] Modules détectés : {', '.join(sorted(modules)) or 'aucun'}")
    # Modules décochés dans « Données du projet » : ni init générée, ni corrigée, ni vérifiée
    out_of_scope = sorted(m for m in modules if m in cucumber_modules.excluded(
        cucumber_profile.effective_profile(cucumber_profile.load_profile(client))))
    if out_of_scope:
        modules = {m for m in modules if m not in out_of_scope}
        print(f"[CUCUMBER INIT] Module(s) exclu(s) du périmètre testé (profil client) : {', '.join(out_of_scope)} — "
              f"aucune init générée pour eux, leurs clears commentés dans les autres inits.")
    if not modules:
        print("[CUCUMBER INIT] ❌ Aucun module WMS, TMS ou OMS : cochez les modules du client. Aucun patch produit.")
        return 2
    subprocess.run(["git", "-C", cucumber_repo_dir, "fetch", "origin", "--prune"], capture_output=True)
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    if not cucumber_init.clear_name(profile) and not cucumber_copied_config.active(profile):
        # Clear propre au client introuvable dans son application : question posée, jamais la valeur d'un autre
        question = (f"Quel est le nom du clear de {client} ? Aucun clear dans le code ou la configuration de son "
                    f"application ; à renseigner dans le profil client (« clear de l'environnement »), puis relancer.")
        print(f"[CUCUMBER INIT] ❓ {question}")
        cucumber_results.record_preparation(client, False, question)
        return 2
    try:
        # Points 9g, 9h : dépendances d'environnement contrôlées et corrections manuelles recréées par l'init
        environment = {"controles": cucumber_environment.dependencies(profile, cucumber_import.imports_dir(client)),
                       "recreations": [m["description"] for m in cucumber_bilan.manual_corrections(client)],
                       "writer": lambda worktree, checks, manual: write_environment_steps(
                           client, worktree, checks, manual, local_cucumber_std_repo, profile)}
        result = cucumber_init.build_client_init(
            cucumber_repo_dir, local_cucumber_std_repo, client, base, modules, profile,
            lambda worktree, items: recreate_initializer_data(client, worktree, items, local_client_repo,
                                                              local_cucumber_std_repo, profile), environment,
            init_jobs_checker(client, local_client_repo, STD_READER[0] or STD_LOCAL_ROOT[0], odatio_version))
    except RuntimeError as e:
        print(f"[CUCUMBER INIT] ❌ {e}")
        return 1
    for warning in result.get("avertissements", []):
        print(f"[CUCUMBER INIT] ⚠️ {warning}")
    for note in result.get("todo_version", []):
        print(f"[CUCUMBER INIT] ⚠️ {cucumber_versions.TODO_MARKER} {note}")
    recreation = result.get("recreation") or {}
    if recreation.get("standard") or recreation.get("projet"):
        print(f"[CUCUMBER INIT] Données d'initializers recréées : {recreation['standard']} par un step du Standard, "
              f"{recreation['projet'] - len(recreation['non_livrees'])} par un step du projet"
              + (f", {len(recreation['non_livrees'])} non livrée(s) (commentées)" if recreation["non_livrees"] else ""))
    env = result.get("environnement") or {}
    if env.get("controles") or env.get("recreations"):
        print(f"[CUCUMBER INIT] Environnement : {env['controles']} dépendance(s) contrôlée(s) en lecture seule, "
              f"{env['recreations']} correction(s) manuelle(s) recréée(s) — "
              + ("steps livrés" if env.get("livres") else f"non livrés ({cucumber_environment.TODO_MARKER})"))
    if result["absents"]:
        print(f"[CUCUMBER INIT] ⚠️ Pas d'initialisation Standard pour : {', '.join(result['absents'])}")
    if not result["modules"]:
        print("[CUCUMBER INIT] ❌ Aucune initialisation Standard pour ces modules. Aucun patch produit.")
        return 1
    print(f"[CUCUMBER INIT] Modules retenus : {', '.join(result['modules'])} ({len(result['fichiers'])} fichier(s))")
    if not result["patch"]:
        print(f"[CUCUMBER INIT] Le dépôt {args.cucumber_repo} contient déjà cette initialisation : aucun patch produit.")
        cucumber_results.record_preparation(client, True, "Le dépôt contient déjà cette initialisation : rien à "
                                            "ajouter.", remaining=result.get("avertissements") or [])
        return 0
    tags = ", ".join(f"@INIT_{cucumber_tools.java_package_segment(client).upper()}_{m}" for m in result["modules"])
    cucumber_results.record_preparation(
        client, True, f"Initialisation des données de test écrite pour {', '.join(result['modules'])} "
                      f"({len(result['fichiers'])} fichier(s)) ; à appliquer au dépôt puis à lancer module par module "
                      f"({tags}).", result["fichiers"], result["patch"],
        (result.get("avertissements") or []) + [r for notes in INIT_REMAINING.values() for r in notes])
    print(f"[CUCUMBER INIT] Patch : {result['patch']}")
    print(f"[CUCUMBER INIT] Une initialisation par module, chacune purge l'environnement : lancez-les séparément "
          f"({tags}).")
    return 0


def run_cucumber_init_complements(client: str, local_client_repo: str, local_cucumber_std_repo: str,
                                  cucumber_repo_dir: str, base: str, facts: dict, status: dict) -> int:
    """
    Lot « Compléments d'initialisation » (init incomplète) : éléments manquants livrables dans une nouvelle feature,
    patch séparé ; les autres constats sont affichés avec leur preuve, à traiter à la main. Renvoie le code de sortie.
    """
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    try:
        result = cucumber_init.build_init_complements(
            cucumber_repo_dir, local_cucumber_std_repo, client, base, profile, status,
            [f["chemin"] for f in facts.get("features") or []], cucumber_import.imports_dir(client),
            lambda worktree, items: recreate_initializer_data(client, worktree, items, local_client_repo,
                                                              local_cucumber_std_repo, profile),
            lambda worktree, checks, manual: write_environment_steps(client, worktree, checks, manual,
                                                                     local_cucumber_std_repo, profile))
    except RuntimeError as e:
        print(f"[CUCUMBER INIT] ❌ {e}")
        cucumber_results.record_preparation(client, False, f"La préparation a échoué : {e}")
        return 1
    remaining = (result["avertissements"] + [r for notes in INIT_REMAINING.values() for r in notes]
                 + [f"À traiter à la main — {f['libelle']} : {f['message']}" for f in result["manuels"]])
    for warning in result["avertissements"]:
        print(f"[CUCUMBER INIT] ⚠️ {warning}")
    for finding in result["manuels"]:
        print(f"[CUCUMBER INIT] À traiter à la main (fichier protégé ou preuve de run) — {finding['libelle']} : "
              f"{finding['message']}")
        for proof in finding["preuves"][:3]:
            print(f"    {cucumber_detection.proof_line(proof)}")
    if not result["patch"]:
        print("[CUCUMBER INIT] Aucun complément livrable : aucun patch produit.")
        cucumber_results.record_preparation(client, True, "Aucun complément ne peut être ajouté automatiquement : "
                                            "les points restants sont à traiter à la main.", remaining=remaining)
        return 0
    cucumber_results.record_preparation(
        client, True, f"Compléments des données de test écrits ({len(result['fichiers'])} fichier(s)) ; l'init "
                      f"existante n'est pas modifiée. À appliquer au dépôt (patch).", result["fichiers"],
        result["patch"], remaining)
    print(f"[CUCUMBER INIT] Compléments d'initialisation : {', '.join(result['fichiers'])}")
    print(f"[CUCUMBER INIT] Patch : {result['patch']}")
    return 0


def run_cucumber_import(client: str, paths: list, build_url: str = "", project: str = "") -> int:
    """
    Import d'un rapport d'exécution (0 token, cucumber_import) : fichiers lus et masqués en mémoire, ou build
    Jenkins ; analyse affichée, écrite dans imports/<n>/analyse.md et déposée dans les connaissances partagées.
    Renvoie 0 si l'import est analysé, 1 sinon, 2 si rien n'a été importé.
    """
    files = {}
    for path in paths:
        try:
            with open(path, "rb") as f:
                files[os.path.basename(path)] = f.read()
        except OSError as e:
            print(f"[CUCUMBER IMPORT] ❌ {path} illisible : {e}")
    if build_url:
        fetched = cucumber_import.build_files(build_url)
        print(f"[CUCUMBER IMPORT] Build {build_url} : {', '.join(fetched) or 'rien de lisible'}")
        files.update(fetched)
    imported = cucumber_import.import_files(client, files, build_url)
    for message in imported["messages"]:
        print(f"[CUCUMBER IMPORT] {message}")
    if not imported["numero"]:
        print("[CUCUMBER IMPORT] Rien de nouveau à importer.")
        return 2
    state, worktree = cucumber_tools.load_state(client), cucumber_tools.worktree_dir(client)
    if state.get("base") and os.path.isdir(worktree):
        # Les contrôles des features en échec lisent l'état TESTÉ : espace de travail remis sur la branche lue par
        # Jenkins (scénarios ajoutés ou déplacés hors de l'agent compris) ; sur un conflit, la branche l'emporte
        subprocess.run(["git", "-C", worktree, "fetch", "-q", "origin"], capture_output=True)
        problem = cucumber_failures.sync_with_branch(worktree, state["base"])
        if problem:
            print(f"[CUCUMBER IMPORT] ⚠️ Espace de travail non synchronisé avec {state['base']} : {problem}")
    analysis = cucumber_import.analyse(client, imported["numero"], cucumber_tools.load_state(client), worktree)
    print_import(analysis)
    # Livraison autonome : run de la branche cible après une promotion de l'agent, annulée si elle régresse
    check_promoted_regression(client, analysis)
    # Bilan (défauts en tête, corrigés, désactivés, doutes, corrections manuelles, prochaine action) : IHM,
    # A_REVOIR.md du worktree et répertoire partagé
    bilan = cucumber_bilan.after_import(client, analysis, cucumber_tools.load_state(client),
                                        cucumber_tools.worktree_dir(client))
    print(f"[CUCUMBER IMPORT] Bilan : {bilan['fichier']}" + (" ; A_REVOIR.md mis à jour et commité"
                                                             if bilan["a_revoir"] else ""))
    print(f"[CUCUMBER IMPORT] Prochaine action : {bilan['prochaine_action']}")
    if knowledge_tools.enabled():
        print(knowledge_tools.publish_line(cucumber_bilan.share_bilan(client, bilan, project)))
    return 1 if analysis["non_analyse"] else 0


def preview_cucumber_jenkins(client: str, tags: str, repository: str = "", base_branch: str = "", push: bool = True,
                             branch: str = "") -> int:
    """Aperçu du run Jenkins (cucumber_run.preview), sans push ni lancement ; 0 si le run serait accepté, sinon 2."""
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    out = cucumber_run.preview(client, cucumber_tools.worktree_dir(client), profile, tags, repository, base_branch,
                               push, branch)
    if not push:
        print("[RUN JENKINS — APERÇU] Sans push : la branche est exécutée telle qu'elle est sur le dépôt client.")
    print(f"[RUN JENKINS — APERÇU] Job : {out['job'] or '(non renseigné)'} | branche de travail : "
          f"{out['branche'] or '(non renseignée)'} | tags : {tags or '(aucun : tous les scénarios actifs)'}")
    if out.get("cible_tags"):
        print(f"[RUN JENKINS — APERÇU] Filtre de tags envoyé dans : {out['cible_tags']}")
    print("[RUN JENKINS — APERÇU] Rôles des paramètres : "
          + (", ".join(f"{role} → {name}" for role, name in out["roles"].items()) or "aucun détecté"))
    for name, value in out["parametres"].items():
        print(f"    {name} = {value}" + ("   (imposé par le profil)" if name in out.get("imposes", []) else ""))
    if out["attendus"] is not None:
        print(f"[RUN JENKINS — APERÇU] Tests attendus pour ces tags dans le worktree : {out['attendus']}")
    for warning in out["avertissements"]:
        print(f"[RUN JENKINS — APERÇU] ⚠️ {warning}")
    for error in out["erreurs"]:
        print(f"[RUN JENKINS — APERÇU] ⛔ {error}")
    print(f"[RUN JENKINS — APERÇU] {'✅ Le run serait lancé avec ces paramètres' if out['ok'] else '⛔ Le run serait refusé'}"
          " (rien n'a été poussé ni lancé).")
    return 0 if out["ok"] else 2


def run_cucumber_jenkins(client: str, tags: str, project: str = "", repository: str = "", base_branch: str = "",
                         client_root: str = "", push: bool = True, branch: str = "") -> int:
    """
    Run Jenkins automatique (cucumber_run) : push du worktree sur la branche de travail lue par le job (jamais la
    branche d'intégration `base_branch`), contrôle du commit, lancement avec le dépôt client `repository` et le
    filtre de tags, suivi, version testée comparée aux commits des tâches (dépôts de `client_root`), puis import de
    la console et des rapports du build (analyse, bilan). Renvoie le code de run_cucumber_import, 2 si rien n'a été
    lancé ou si le build n'a pas abouti.
    """
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    run = cucumber_run.launch(client, cucumber_tools.worktree_dir(client), profile, tags, repository=repository,
                              base_branch=base_branch, inventory=cucumber_tools.load_inventory(client),
                              client_root=client_root, push=push, branch=branch)
    print(f"[RUN JENKINS] {'✅' if run['ok'] else '⛔'} {run['message']}" + (f" — {run['build']}" if run["build"] else ""))
    if not run["ok"]:
        return 2
    return run_cucumber_import(client, [], run["build"], project)


def print_import(analysis: dict) -> None:
    """Résumé console d'une analyse d'import."""
    label = f"[CUCUMBER IMPORT] Import n° {analysis['numero']}"
    if analysis["non_analyse"]:
        print(f"{label} ⛔ non analysé : {analysis['non_analyse']}")
        return
    failures = sum(len(g["scenarios"]) for g in analysis["groupes"])
    print(f"{label} : {analysis['tests']} test(s), {failures} échec(s), {len(analysis['groupes'])} cause(s) racine.")
    for group in analysis["groupes"][:10]:
        print(f"    {len(group['scenarios'])} × {group['libelle']} ({group['categorie']}) — {group['step']} — "
              f"{group['message'][:160]}")
    init = analysis.get("init_en_echec") or {}
    if init:
        print(f"{label} ⛔ initialisation en échec, aucun scénario jugé : {init['id']} — {init['step']} — "
              f"{init['message'][:200]} — {(init.get('incident') or {}).get('libelle') or 'incident nouveau'}")
    for item in [e for e in analysis.get("echecs") or [] if e.get("incident")][:10]:
        print(f"    {item.get('titre') or item.get('id')} : {item['incident']['libelle'][:200]}")
    for warning in analysis.get("avertissements") or []:
        print(f"{label} ⚠️ {warning}")
    comparison = analysis.get("comparaison") or {}
    if comparison:
        print(f"{label} : par rapport à l'import n° {comparison['import']} — {len(comparison['corriges'])} corrigé(s), "
              f"{len(comparison['nouveaux'])} nouveau(x), {len(comparison.get('regressions', []))} régression(s), "
              f"{len(comparison['inchanges'])} inchangé(s), {len(comparison['disparus'])} disparu(s).")
    for slow in ((analysis.get("durees") or {}).get("lents") or [])[:10]:
        print(f"{label} ⏱️ {slow['id']} : {slow['motif']}")
    for entry in (e for e in analysis["logs"] if e["a_exporter"]):
        print(f"{label} : logs à exporter pour {entry['id']} : {entry['a_exporter']}")
    if analysis["propositions"]:
        print(f"{label} : {len(analysis['propositions'])} lot(s) de correction proposé(s) ("
              f"{sum(len(p['scenarios']) for p in analysis['propositions'])} scénario(s)) : --complete --from-import "
              f"{analysis['numero']} pour les lancer.")
    print(f"{label} : rapport analyse.md dans le dossier de l'import.")


def learn_skill(client: str, domain: str, success: str, proof: str, worktree: str, since: str, run_dir: str,
                work_key: str, turns: int) -> str:
    """
    Auto-amélioration : réussite PROUVÉE d'une tâche complexe (au moins SKILLS_MIN_TURNS tours) transformée en
    compétence réutilisable par un appel court (skills, skill_extraction.md). Renvoie le chemin enregistré ('' sinon).
    """
    if not skills.enabled() or turns < skills.min_turns() or not success.strip():
        return ""
    diff = _git_out(worktree, "diff", since, "HEAD", "--", "src/test") if since else ""
    prompt = render_prompt("skill_extraction", domaine_libelle=skills.DOMAINS.get(domain, domain), client_name=client,
                           preuve=proof, reussite=success[:6000], diff=diff[:12000] or "(non disponible)",
                           existantes=skills.index_text(domain))
    model = os.getenv("CLAUDE_MODEL_SKILLS", "").strip() or "sonnet"
    if cucumber_cost.run_over_budget():
        return ""
    returncode, output, usage, limit_hit = run_claude(prompt, model, [], ["Read"], extra_args=("--max-turns", "2"),
                                                      cwd=run_dir, lean=lean_session())
    cucumber_cost.add_run_cost(usage)
    report_token_usage(work_key, "skill-extraction", model, usage, len(prompt), returncode, "")
    if limit_hit or returncode:
        return ""
    proposal = skills.parse_proposal(output)
    path = skills.save_proposal(domain, proposal, origin=f"{client} — {proof}"[:200], client=client)
    if path:
        print(f"[COMPÉTENCES] 🧠 Compétence {'mise à jour' if proposal.get('action') == 'mettre_a_jour' else 'acquise'}"
              f" : {proposal.get('nom')} ({path})")
    else:
        print("[COMPÉTENCES] Rien de réutilisable à retenir de cette réussite.")
    return path


def enforce_db_proofs(worktree: str, lot: dict, data: list, fixed: dict, before: dict, db_start: int,
                      label: str) -> list:
    """
    Corrections d'échecs de données sans preuve en base (cucumber_db_proof.check) : features rétablies, scénario
    gardé dans « restantes ». Preuves acceptées enregistrées dans lot["correction"]["preuves_base"] (bilan).
    Renvoie les scénarios refusés.
    """
    changed = {rel for rel, text in before.items()
               if cucumber_tools._read_text_file(os.path.join(worktree, *rel.split("/"))) != text}
    result = cucumber_db_proof.check(data, fixed, (lot.get("base") or [])[db_start:], changed)
    for rel in result["fichiers"]:
        with open(os.path.join(worktree, *rel.split("/")), "w", encoding="utf-8", newline="") as f:
            f.write(before[rel])
    correction = lot.setdefault("correction", {})
    correction["preuves_base"] = list(result["preuves"].values())[:30]
    for s in result["refuses"]:
        reason = (f"{s.get('id')} : correction refusée, échec lié aux données sans preuve en base (requête de la "
                  f"donnée cherchée par le step, tables réellement lues) — {s.get('message', '')[:160]}")
        correction.setdefault("restantes", []).append(reason)
        print(f"[LOT {label}] ⛔ {reason}")
    if result["preuves"]:
        print(f"[LOT {label}] {len(result['preuves'])} correction(s) d'échec de données prouvée(s) en base.")
    return result["refuses"]


def run_correction_lot(lot: dict, label: str, worktree: str, values: dict, model: str, work_key: str,
                       run_dir: str, on_usage) -> list:
    """
    Lot « correction » (import d'un rapport d'exécution) : un appel de correction avec le message réel de chaque
    scénario (cucumber_client_fix.md), contrôlé (RÈGLE 3c). La compilation, la vérification par exécution et la
    RÈGLE 3 suivent comme pour un lot généré. Renvoie les fichiers du lot.
    """
    files = sorted({s["fichier"] for s in lot["corrections"]})
    lot["avant"] = cucumber_tools.rev_parse(worktree, "HEAD")
    # Scénarios écrits hors de l'agent (sans tag) : pris en charge, tag du lot de correction ajouté
    untagged = [s for s in lot["corrections"] if not s.get("tag")]
    if untagged:
        tagged = cucumber_verify.tag_scenarios(worktree, [{**s, "tags": []} for s in untagged],
                                               values.get("client_name", ""), lot["numero"])
        by_id = {identifier: tag for tag, identifier in tagged.items()}
        for s in untagged:
            s["tag"] = by_id.get(s["id"], "")
        lot["tags"] = {**(lot.get("tags") or {}), **tagged}
        print(f"[LOT {label}] {len(tagged)} scénario(s) écrit(s) hors de l'agent pris en charge (tag ajouté).")
    lines = []
    server_logs = os.path.join(cucumber_import.imports_dir(values.get("client_name", "")), str(lot.get("import")),
                               cucumber_server_logs.EXTRACT_NAME)
    if os.path.exists(server_logs):
        lines.append(f"Logs applicatifs du serveur pendant le run (fenêtre de chaque échec, lignes « [fichier] "
                     f"horodatage … ») : '{server_logs}' — Grep de l'heure du step en échec (HH:MM:SS) ou de la valeur "
                     f"cherchée, puis Read offset / limit, jamais en entier. Une cause prouvée par ces logs cite la "
                     f"ligne mot pour mot.")
    for s in lot["corrections"]:
        lines.append(f"- {s['id']} [tag {s['tag']}] : en échec dans le run importé n° {lot['import']} — {s['step']} "
                     f"— {s['message']}" + (f" (correction n° {s['tentatives'] + 1} de cette cause : change "
                                            f"d'approche)" if s.get("tentatives") else ""))
        hint = cucumber_verify.failure_hint(s["message"])
        lines += [f"  - piste : {hint}"] if hint else []
        lines += [f"  - extrait des logs serveur : {e}" for e in s.get("preuves") or []]
        lines += [f"  - sortie du diagnostic temporaire : {s['diagnostic']}"] if s.get("diagnostic") else []
        lines += [f"  - décision humaine refusée : « {c} »" for c in s.get("refus") or []]
        if s.get("dependance"):
            lines.append(f"  - dépendance entre tests : {s['dependance']} — ta vérification isolée ne prouve rien : "
                         f"la cause est une donnée ou un paramétrage partagé avec une autre feature")
        if s.get("donnees_partagees"):
            lines.append("  - données uniques par feature : codes aussi utilisés par d'autres features — "
                         + " ; ".join(f"{d['code']} ({', '.join(d['features'][:3])})"
                                      for d in s["donnees_partagees"][:10])
                         + ". Renomme dans cette feature (et ses fichiers de données) les codes qu'elle CRÉE en "
                           "codes propres à elle ; les références de l'init (site, donneur d'ordres, emplacement, "
                           "poste) restent partagées")
        checks = s.get("controles") or {}
        lines += [f"  - fichier lu absent (contrôle déterministe) : {e}" for e in checks.get("fichiers") or []]
        lines += [f"  - création non rejouable (contrôle déterministe) : {e}" for e in checks.get("idempotence") or []]
        if checks.get("non_crees"):
            lines.append(f"  - données utilisées jamais créées (contrôle déterministe) : {', '.join(checks['non_crees'])}"
                         f" — crée-les dans le Background de la feature (fichier de données ou step de création), "
                         f"ne compte ni sur une autre feature ni sur un run précédent")
    print(f"[LOT {label}] Correction de {len(lines)} scénario(s) en échec dans l'import n° {lot['import']}.")
    # Échecs liés aux données : preuve en base exigée avant toute correction (si l'accès base est accordé)
    data = cucumber_db_proof.data_scenarios(lot["corrections"]) if cucumber_db_proof.enabled() else []
    db_available = bool(values.get("db_block"))
    if data:
        print(f"[LOT {label}] {len(data)} échec(s) lié(s) aux données : "
              + ("preuve en base exigée." if db_available else "aucun accès base, causes NON PROUVÉES."))
    # Logs serveur du run importé (Groundcover, si activé) : pod et build lus dans la console de l'import
    imported = cucumber_import.load_analysis(values.get("client_name", ""), lot.get("import")) \
        if mcp_servers.enabled() else {}
    gc_block = build_mcp_logs_block("cucumber-import-fix", values.get("client_name", ""), lot["corrections"],
                                    build=imported.get("build", ""),
                                    pod=(imported.get("console") or {}).get("pod") or None)
    prompt = render_prompt("cucumber_client_fix", **{"logs_block": "", "donnees_test": cucumber_test_data.prompt_block(), "regle_spec_code": cucumber_decisions.spec_code_rule(), "regle_donnees": cucumber_decisions.data_change_rule(), "competences": skills.prompt_block("cucumber-correction", "\n".join(lines)), **values, "logs_block": values.get("logs_block", "") + gc_block}, lot_label=label, etape="RAPPORT D'EXÉCUTION IMPORTÉ",
                           erreurs="\n".join(lines) + cucumber_db_proof.prompt_block(data, db_available)
                           + cucumber_incidents.context_block(values.get("client_name", ""), [
                               {"step": s.get("step", ""), "message": s.get("message", "")}
                               for s in lot.get("corrections") or []]),
                           fichiers="\n".join(f"- {f}" for f in files))
    before = cucumber_a_revoir.snapshot(worktree, files)
    db_start = len(lot.setdefault("base", []))
    effort = cucumber_fix_effort()
    returncode, output, usage, _ = run_cucumber_claude(prompt, model, lot_tools(values),
                                                       str(_env_int("CUCUMBER_FIX_MAX_TURNS", 10)), run_dir, effort,
                                                       db_log=lot.setdefault("base", []),
                                                       db_step="correction d'un run importé",
                                                       mcp_step="cucumber-import-fix")
    report_token_usage(work_key, "cucumber-import-fix", model, usage, len(prompt), returncode, effort)
    # Ce que la correction a fait (bilan après le prochain import) : corrections, restantes, réalignés, constats
    fixed = cucumber_diagnostic.parse_fix_result(output)
    skills.record_use(fixed.get("competences_utilisees") or [])
    cucumber_tools.normalize_constats(fixed)
    lot["correction"] = {"corrections": [c for c in fixed.get("corrections") or [] if isinstance(c, dict)][:30],
                         "restantes": [str(r) for r in fixed.get("restantes") or []][:30],
                         "realignes": [str(r) for r in fixed.get("realignes") or []][:30],
                         "constats": fixed["constats"]}
    on_usage(usage)
    if data and db_available:
        enforce_db_proofs(worktree, lot, data, fixed, before, db_start, label)
    for error in cucumber_a_revoir.check_corrections(worktree, before):
        print(f"[LOT {label}] ⛔ {error}")
    hold_meaning_changes(values.get("client_name", ""), worktree, before, values.get("client_tag", ""), label, lot)
    return list(dict.fromkeys(files + cucumber_tools.lot_files(worktree, [])))


def fix_own_init(client: str, worktree: str, init: dict, verify_mode: str, init_tags: str, verify_sources: dict,
                 profile: dict, state: dict, cucumber_std_dir: str, std_java: dict, step_code: dict,
                 token_saving_rules: str, python_exe: str, workspace_dir: str, work_key: str,
                 console: str = "", extra_files: list = None) -> dict:
    """
    Correction autonome des compléments d'init de l'agent (cucumber_init_fix) : seulement si l'init échoue dans ses
    propres compléments. Chaque tentative : un appel Claude borné aux fichiers autorisés, contrôles Python
    (fichiers hors liste rétablis, aucun échec sur une dépendance non confirmée, lecture seule, aucun scénario ni
    tag retiré, compilation), commit dédié, push sur la branche de travail, init rejouée seule. Renvoie le dernier
    résultat de l'init ; state["init_corrigee"] : fichiers corrigés (livrés dans le patch, à relire en premier).
    """
    files = list(dict.fromkeys(cucumber_init_fix.own_files(worktree, client) + list(extra_files or [])))
    if not (cucumber_init_fix.enabled() and cucumber_init_fix.fixable(init.get("echecs") or [], files)):
        failed = ", ".join(sorted({f.get("fichier") or "?" for f in init.get("echecs") or []})) or "aucun échec"
        reason = ("correction autonome de l'init désactivée (CUCUMBER_INIT_SELF_FIX=0)"
                  if not cucumber_init_fix.enabled() else
                  f"échec dans {failed}, hors des fichiers que l'agent peut corriger ({', '.join(files) or 'aucun'})")
        if init.get("echecs") and not files:
            reason = (f"⛔ Erreur de l'agent : aucun fichier corrigeable trouvé dans {worktree} alors que l'init en "
                      f"échec ({failed}) est la sienne")
        if init.get("echecs"):
            print(f"[CUCUMBER INIT] {reason}.")
        return {**init, "ok": False, "message": init.get("message") or reason, "action": reason}
    run_dir = cucumber_tools.cache_dir(client)
    model = os.getenv("CLAUDE_MODEL_CUCUMBER", "").strip() or "sonnet"
    effort = claude_effort("CLAUDE_EFFORT_CUCUMBER")
    compile_cmd = os.getenv("CUCUMBER_COMPILE_CMD")
    compile_cmd = cucumber_tools.DEFAULT_COMPILE_CMD if compile_cmd is None else compile_cmd.strip()
    agent_compile = ""
    if compile_cmd and os.getenv("CUCUMBER_AGENT_COMPILE", "1").strip() != "0":
        cucumber_compile.write_context(client, worktree, cucumber_std_dir, compile_cmd)
        agent_compile = f'"{python_exe}" "{COMPILE_TOOL}" {client}'
    values = {"client_name": client, "token_saving_rules": token_saving_rules, "worktree": worktree,
              "donnees_test": cucumber_test_data.prompt_block(profile),
              "java_std": std_java["java_std"], "sources_std": step_code["sources"],
              "check_expression": cucumber_environment.check_expression(client),
              "recreation_expression": cucumber_environment.recreation_expression(client),
              "compilation_agent": agent_compilation_block(agent_compile),
              "console": console or os.path.join(os.path.dirname(worktree), "verification", "init-console.txt"),
              "fichiers": "\n".join(f"- {f}" for f in files), "tentatives": cucumber_init_fix.attempts(),
              # Lecture seule de la base de test : confirmer une dépendance au lieu de la laisser « non confirmée »
              "db_block": build_db_block("", python_exe, workspace_dir, step="generate-cucumber-client",
                                         profile="cucumber"),
              "logs_block": build_logs_block(python_exe, workspace_dir)}
    errors, corrected = [], state.setdefault("init_corrigee", {"fichiers": [], "tentatives": []})
    turns, start_head = 0, cucumber_tools.rev_parse(worktree, "HEAD")
    first_failure = cucumber_init_fix.failure_lines(init.get("echecs") or [])
    for attempt in range(1, cucumber_init_fix.attempts() + 1):
        print(f"[CUCUMBER INIT] Correction des compléments d'init par l'agent, tentative {attempt} : "
              f"{', '.join(files)}")
        before = cucumber_init_fix.snapshot(worktree, files)
        gc_block = build_mcp_logs_block("cucumber-init-fix", client, init.get("echecs") or [],
                                        build=init.get("build", ""))
        prompt = render_prompt("cucumber_init_correction", **{**values, "logs_block": values["logs_block"] + gc_block},
                               tentative=attempt,
                               competences=skills.prompt_block("cucumber-init", first_failure),
                               echecs=cucumber_init_fix.failure_lines(init.get("echecs") or [])
                               + cucumber_incidents.context_block(client, init.get("echecs") or []),
                               erreurs="\n".join(f"- {e}" for e in errors) or "aucune (première tentative)")
        returncode, output, usage, limit_hit = run_cucumber_claude(prompt, model, lot_tools(values),
                                                                   str(_env_int("CUCUMBER_FIX_MAX_TURNS", 10) * 2),
                                                                   run_dir, effort,
                                                                   db_log=corrected.setdefault("base", []),
                                                                   db_step="correction de l'initialisation",
                                                                   mcp_step="cucumber-init-fix")
        report_token_usage(work_key, "cucumber-init-fix", model, usage, len(prompt), returncode, effort)
        turns += int((usage or {}).get("tours") or 0)
        if limit_hit:
            print("[CUCUMBER INIT] ⛔ Quota ou budget atteint pendant la correction de l'init.")
            break
        result = cucumber_diagnostic.parse_fix_result(output)
        skills.record_use(result.get("competences_utilisees") or [])
        errors = cucumber_init_fix.check_correction(worktree, client, files, before)
        if not errors and compile_cmd:
            try:
                build = cucumber_tools.verify_build(cucumber_tools.build_dir(client, worktree, cucumber_std_dir),
                                                    compile_cmd)
            except RuntimeError as e:
                build = {"ok": False, "environnement": True, "erreurs": [str(e)]}
            if not build["ok"] and not build.get("environnement"):
                errors = build["erreurs"]
        if errors:
            print(f"[CUCUMBER INIT] Correction refusée par les contrôles : {errors[0]}")
            # Fichiers autorisés remis à leur état d'avant l'appel : la tentative suivante repart proprement
            for path, text in before.items():
                with open(os.path.join(worktree, *path.split("/")), "w", encoding="utf-8", newline="") as f:
                    f.write(text)
            continue
        if not cucumber_init_fix.commit(worktree, files, client, attempt):
            print("[CUCUMBER INIT] Aucune modification proposée par l'agent : arrêt.")
            break
        corrected["fichiers"] = sorted(set(corrected["fichiers"]) | {
            p for p in files if cucumber_init_fix.snapshot(worktree, [p])[p] != before.get(p)})
        corrected["tentatives"].append({"tentative": attempt, "cause": result.get("cause", ""),
                                        "corrections": result.get("corrections") or [],
                                        "restantes": result.get("restantes") or []})
        cucumber_tools.save_state(client, state)
        if not verify_mode:
            # Sans exécution par l'agent (correction depuis un import) : correction commitée, à vérifier par le run
            return {"ok": None, "message": "compléments d'init corrigés, à vérifier par un run", "build": "",
                    "corrige": True}
        push_error = cucumber_checks.push_for_verification(
            worktree, profile["verify_branch"], f"Cucumber : correction de l'initialisation ({attempt})")[0] \
            if profile.get("verify_branch") else ""
        if push_error:
            # Correction commitée mais non vérifiable sur Jenkins (réseau, droits) : livrée en patch, à vérifier
            print(f"[CUCUMBER INIT] ⚠️ Init non rejouée : {push_error}")
            return {"ok": None, "message": f"compléments d'init corrigés, non vérifiés ({push_error})", "build": "",
                    "corrige": True}
        sources = verify_sources
        if profile.get("verify_branch"):
            head = cucumber_tools.rev_parse(worktree, "HEAD")
            sources = {**verify_sources, "CUCUMBER_SPEC_COMMIT": head,
                       profile.get("verify_branch_param") or cucumber_profile.DEFAULT_VERIFY_BRANCH_PARAM:
                           profile["verify_branch"]}
        init = cucumber_verify.run_init(verify_mode, worktree, cucumber_tools.rev_parse(worktree, "HEAD"),
                                        lambda: cucumber_tools.build_dir(client, worktree, cucumber_std_dir),
                                        init_tags, sources)
        print(f"[CUCUMBER INIT] {'✅' if init['ok'] else '🌐'} Après correction {attempt} : {init['message']}")
        if init["ok"]:
            learn_skill(client, "cucumber-init", f"Échec de l'initialisation :\n{first_failure}\n\nCorrections :\n"
                        + "\n".join(f"- tentative {t['tentative']} : cause {t['cause']} ; "
                                     f"{'; '.join(map(str, t['corrections']))}" for t in corrected["tentatives"]),
                        "initialisation rejouée sur Jenkins et passée après correction", worktree, start_head,
                        run_dir, work_key, turns)
            return init
        if not cucumber_init_fix.fixable(init.get("echecs") or [], files):
            print(f"[CUCUMBER INIT] L'échec restant est hors des fichiers que l'agent peut corriger "
                  f"({', '.join(files)}) : {init.get('message')}")
            break
        errors = [f"l'init échoue encore : {init['message']}"]
    return init


def init_jobs_checker(client: str, client_root: str, std_root: str, version: str):
    """
    Contrôle des jobs KIS des features d'init (cucumber_jobs) : base du client (schémas du projet), code de son
    application, Standard à sa version. Renvoie une fonction (worktree, chemins) -> résultat, qui journalise.
    """
    project = cucumber_tools._read_json(os.path.join(cucumber_tools.cache_dir(client), "projet.json"), {}) or {}
    schemas = [project.get("source_schema", ""), project.get("db_schema", "")]

    def check(worktree: str, paths: list) -> dict:
        result = cucumber_jobs.apply(worktree, paths, client_root, schemas, std_root, version)
        for line in cucumber_jobs.summary(result):
            print(f"[CUCUMBER INIT] Jobs : {line}")
        # Règle générale d'ordre : partenaire, secteur, règle, site référencés après leur création par l'init
        texts = {p: _read_text(os.path.join(worktree, *p.split("/"))) for p in paths
                 if os.path.exists(os.path.join(worktree, *p.split("/")))}
        data = {}
        for path in texts:
            folder = os.path.join(worktree, *path.replace("/features/", "/files/", 1).rsplit("/", 1)[0].split("/"))
            for root, _, names in os.walk(folder):
                for name in names:
                    if name.lower().endswith((".csv", ".xml", ".xlsx", ".xlsm")):
                        # Cellules des fichiers de données (classeurs compris), lues sans dépendance externe
                        try:
                            rows = cucumber_init_data.read_rows(os.path.join(root, name))
                        except Exception:  # noqa: BLE001 - fichier illisible : aucune preuve tirée de lui
                            rows = []
                        data[os.path.join(root, name)] = chr(10).join(" ".join(r) for r in rows)
        result["references"] = cucumber_jobs.reference_order(texts, data)
        for ref in result["references"]:
            print(f"[CUCUMBER INIT] Ordre : {ref['fichier'].rsplit('/', 2)[-2]}/{ref['fichier'].rsplit('/', 1)[-1]} "
                  f"— {ref['raison']}")
        return result
    return check


def fix_init_jobs(args, numero: int, cucumber_repo_dir: str, client_root: str, std_root: str,
                  cucumber_std_dir: str, version: str):
    """
    Init du run importé n° `numero` en échec sur un job KIS absent : chaque job des features d'init de la base
    (profil) est prouvé présent chez le client (cucumber_jobs), les autres sont commentés (TODO-JOB) dans l'espace
    d'init (repart de la base), commit dédié, patch <client>-cucumber-init-correction.patch ; puis, si l'agent
    exécute les tests (branche de travail du profil), push sur cette branche et init rejouée seule sur Jenkins.
    Renvoie None si l'échec ne vient pas d'un job (autre correction), sinon le code de sortie.
    """
    client = args.client_name
    analysis = cucumber_import.load_analysis(client, numero)
    init = analysis.get("init_en_echec") or {}
    if "KisJob" not in (init.get("message") or ""):
        return None
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    base = cucumber_tools.base_ref(cucumber_repo_dir, args.cucumber_base_branch)
    print(f"[CUCUMBER INIT] Import n° {numero} : init en échec sur un job KIS absent ({init.get('message')[:120]}) "
          f"— contrôle de chaque job de l'init sur {base}")
    worktree = cucumber_tools.add_worktree(cucumber_repo_dir, cucumber_init.init_worktree_dir(client),
                                           cucumber_init.init_branch(client), base, reset=True)
    paths = [p for p in profile.get("init_features") or [] if p.endswith(".feature")]
    result = init_jobs_checker(client, client_root, std_root, version)(worktree, paths)
    if result.get("indetermines"):
        # Recherche de preuve en erreur (réseau, Bitbucket) : rien n'est commenté sur une absence non établie
        print(f"[CUCUMBER INIT] ❌ {len(result['indetermines'])} usage(s) de job indéterminé(s) (recherche de preuve en "
              f"erreur) : correction arrêtée, rien n'est modifié ni poussé. Relancez quand Bitbucket répond.")
        return 1
    # Désactivation par job inopérante avec la bibliothèque du client : steps du projet (suspension de tous les
    # jobs autour de la purge, comme le Standard aligné ; attente tolérante pour les autres usages)
    project_steps = cucumber_jobs.apply_project_steps(worktree, paths, client, cucumber_std_dir)
    print(f"[CUCUMBER INIT] Steps de jobs : {project_steps['raison']}"
          + (f" — {len(project_steps['notes'])} step(s) passé(s) aux steps du projet" if project_steps["notes"] else ""))
    for note in project_steps["notes"]:
        print(f"    {note}")
    # Règles importées avant l'init (pas de dossier de règles) ; jobs reliés à un service dont la connexion est
    # fournie par le job Jenkins (ADDITIONAL_ARGLINE du dernier build du client) : laissés actifs
    reference = cucumber_job.reference_parameters(cucumber_verify.verification_job(profile), args.cucumber_repo,
                                                  agent_branch=profile.get("verify_branch", ""))
    if not reference:
        print("[CUCUMBER INIT] ❌ Paramètres du dernier build du client illisibles sur Jenkins (injoignable, ou aucun "
              "build du client) : connexions ADDITIONAL_ARGLINE inconnues, correction arrêtée, rien n'est poussé.")
        return 1
    argline = " ".join(str(v) for k, v in (reference.get("parametres") or {}).items() if "ARGLINE" in k.upper())
    environment = cucumber_jobs.apply_environment_rules(worktree, paths, cucumber_jobs.arg_properties(argline),
                                                        cucumber_jobs.client_imports(client_root),
                                                        profile=profile)
    print(f"[CUCUMBER INIT] Règles et services externes (build de référence n° {reference.get('numero') or '?'}) : "
          + (f"{len(environment['notes'])} changement(s)" if environment["notes"] else "aucun changement"))
    for note in environment["notes"]:
        print(f"    {note}")
    result["fichiers"] = list(dict.fromkeys(result["fichiers"] + project_steps["fichiers"] + environment["fichiers"]))
    if not result["fichiers"]:
        print("[CUCUMBER INIT] Tous les jobs de l'init sont prouvés présents chez le client : la cause est ailleurs.")
        return None
    cucumber_tools._git(worktree, "add", "--", *result["fichiers"])
    commit = cucumber_tools._git(worktree, "commit", "-m", f"Cucumber : jobs de l'init absents chez {client} "
                                                           f"commentés (TODO-JOB)")
    if commit.returncode != 0:
        print(f"[CUCUMBER INIT] ❌ Commit impossible : {commit.stderr.strip()[:300]}")
        return 1
    patch = os.path.join(cucumber_tools.WORKSPACE_DIR, f"{client}-cucumber-init-correction.patch")
    cucumber_tools.format_patch(worktree, f"{base}..HEAD", patch)
    print(f"[CUCUMBER INIT] {len(result['non_prouves'])} usage(s) de job commenté(s) dans "
          f"{', '.join(result['fichiers'])} ; patch : {patch}")
    state = cucumber_tools.load_state(client)
    state["init_corrigee"] = {"import": numero, "fichiers": result["fichiers"], "tentatives": [
        {"tentative": 1, "cause": "jobs absents chez le client", "corrections": cucumber_jobs.summary(result)[1:]}]}
    cucumber_tools.save_state(client, state)
    mode, message = cucumber_verify.execution_mode(profile, args.cucumber_base_branch)
    if mode != "branche" or not profile.get("verify_branch"):
        print(f"[CUCUMBER INIT] Init corrigée, non rejouée sur Jenkins : {message}. Renseignez la branche de travail "
              f"de l'agent dans le profil client (verify_branch), ou appliquez le patch et relancez le job.")
        return 0
    # Même correction déjà poussée sur la branche de travail (tentative précédente) : reprise telle quelle, le push
    # sans forcer d'un commit au contenu identique serait refusé
    cucumber_tools._git(worktree, "fetch", "-q", "origin", profile["verify_branch"])
    remote = f"origin/{profile['verify_branch']}"
    same = (cucumber_tools._git(worktree, "rev-parse", "--verify", "--quiet", remote).returncode == 0
            and cucumber_tools._git(worktree, "diff", "--quiet", remote, "HEAD").returncode == 0)
    exists = cucumber_tools._git(worktree, "rev-parse", "--verify", "--quiet", remote).returncode == 0
    if same:
        cucumber_tools._git(worktree, "reset", "-q", "--hard", remote)
        print(f"[CUCUMBER INIT] Correction identique déjà sur {profile['verify_branch']} : reprise de "
              f"{cucumber_tools.rev_parse(worktree, 'HEAD')[:8]}.")
    elif exists:
        # Branche de travail de l'agent déjà poussée (correction précédente) : la nouvelle correction devient un
        # commit au-dessus d'elle (contenu = base corrigée), poussé sans forcer
        cucumber_tools._git(worktree, "reset", "-q", "--soft", remote)
        cucumber_tools._git(worktree, "commit", "-q", "-m", f"Cucumber : jobs de l'init de {client} contrôlés "
                                                             f"(ordre de création, définition déployée)")
    tags = profile.get("init_tags") or cucumber_verify.init_tags()

    def replay(label: str) -> dict:
        error = cucumber_checks.push_for_verification(worktree, profile["verify_branch"], label)[0]
        if error:
            return {"ok": False, "message": f"init non rejouée : {error}", "build": "", "pousse": False}
        head = cucumber_tools.rev_parse(worktree, "HEAD")
        sources = {**cucumber_verify.branch_sources(profile, args.cucumber_repo), "CUCUMBER_SPEC_COMMIT": head,
                   profile.get("verify_branch_param") or cucumber_profile.DEFAULT_VERIFY_BRANCH_PARAM:
                       profile["verify_branch"]}
        print(f"[CUCUMBER INIT] Init rejouée seule sur Jenkins ({tags}, branche {profile['verify_branch']} @ "
              f"{head[:8]})")
        out = cucumber_verify.run_init(mode, worktree, head,
                                       lambda: cucumber_tools.build_dir(client, worktree, cucumber_std_dir),
                                       tags, sources)
        print(f"[CUCUMBER INIT] {'✅' if out['ok'] else '❌'} {out['message']}"
              + (f" — {out.get('build')}" if out.get("build") else ""))
        return {**out, "pousse": True}

    # Diagnostic temporaire (liste des jobs de l'environnement avant la désactivation) : gardé à chaque run tant
    # que l'init échoue, retiré de la branche dès qu'elle passe
    print("[CUCUMBER INIT] Diagnostic temporaire « "
          f"{cucumber_jobs.DIAGNOSTIC_STEP} » gardé jusqu'à ce que l'init passe.")
    java = cucumber_jobs.diagnostic_java_path(client)
    with open(os.path.join(worktree, *java.split("/")), "w", encoding="utf-8", newline=chr(10)) as f:
        f.write(cucumber_jobs.diagnostic_java(client))
    for path in paths:
        full = os.path.join(worktree, *path.split("/"))
        if os.path.exists(full):
            text = _read_text(full)
            with open(full, "w", encoding="utf-8", newline="") as f:
                f.write(cucumber_jobs.with_diagnostic(text))
    diagnostic = replay("TEMPORAIRE : diagnostic des jobs de l'init (à retirer)")
    console = (secret_tools.mask_secrets(jenkins_tools.build_bytes(diagnostic["build"], "consoleText")
                                         .decode("utf-8", "replace"))[0] if diagnostic.get("build") else "")
    listed = cucumber_jobs.diagnostic_lines(console)
    print(f"[CUCUMBER INIT] Jobs présents sur l'environnement avant la désactivation ({len(listed)} ligne(s)) :")
    for line in listed[:200]:
        print(f"    {line}")
    on_env = {line.split(" | ", 1)[0] for line in listed[1:]}
    wanted = sorted({u["nom"] for u in result["prouves"] if u["preuve"] == "nom"})
    if listed:
        absent = [n for n in wanted if n not in on_env]
        print("[CUCUMBER INIT] Jobs de l'init absents de l'environnement : " + (", ".join(absent) or "aucun"))
    if not diagnostic["ok"]:
        print("[CUCUMBER INIT] Init toujours en échec : diagnostic gardé sur la branche de travail pour le prochain "
              "run.")
        return 1
    # Init passée : diagnostic retiré, la branche revient à la correction seule
    cucumber_tools._git(worktree, "revert", "--no-edit", "HEAD")
    error = cucumber_checks.push_for_verification(worktree, profile["verify_branch"],
                                                  "Retrait du diagnostic temporaire des jobs")[0]
    print("[CUCUMBER INIT] Init passée : diagnostic retiré de la branche de travail." if not error else
          f"[CUCUMBER INIT] ⚠️ Retrait du diagnostic non poussé : {error}")
    return 0


def _batch_size(args) -> int:
    """Spécifiques par lot : --taille-lot de cette exécution (série tâche par tâche : 1), sinon CUCUMBER_BATCH_SIZE."""
    return max(1, int(getattr(args, "taille_lot", 0) or 0) or _env_int("CUCUMBER_BATCH_SIZE", 3))


def apply_excluded_modules(client: str, value) -> set:
    """
    Modules exclus du périmètre testé au démarrage : `value` (--modules-exclus, transmis par l'IHM) enregistré dans
    le profil client s'il en diffère ; sans argument, ceux du profil. Affichés en tête du journal. Renvoie les codes.
    """
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    current = cucumber_modules.excluded(profile)
    if value is not None:
        wanted = cucumber_modules.parse_cli(value)
        if wanted != current:
            cucumber_modules.save_excluded(client, wanted)
            print(f"[MODULES] Profil de {client} mis à jour depuis l'IHM : "
                  f"{cucumber_modules.excluded_line(current)} → {', '.join(sorted(wanted)) or 'aucun'}")
        current = wanted
    print(f"[MODULES] {cucumber_modules.excluded_line(current)}")
    return current


def remote_branch_head(repo_dir: str, branch: str) -> str:
    """Commit de `branch` sur origin lu par git ls-remote ('' si absente ou dépôt injoignable)."""
    if not branch:
        return ""
    out = cucumber_tools._git(repo_dir, "ls-remote", "origin", f"refs/heads/{branch}")
    return out.stdout.split()[0] if out.returncode == 0 and out.stdout.strip() else ""


def reference_import(client: str, numero: int) -> int:
    """Run de référence de la correction de l'init : le DERNIER import (un import plus ancien n'est pas rejoué)."""
    latest = max((e["numero"] for e in cucumber_import.load_index(client).get("imports") or []), default=0)
    if latest > numero:
        print(f"[CUCUMBER INIT] Import n° {numero} demandé, mais l'import n° {latest} est plus récent : la correction "
              f"s'appuie sur le dernier import (n° {latest}).")
        return latest
    return numero


def _build_number(build: str) -> str:
    match = re.search(r"/(\d+)/?$", build or "")
    return f"#{match.group(1)}" if match else (build or "?")


def init_failure_line(init: dict, action: str) -> str:
    """Bilan d'une init en échec, jamais vide : fichier, step, message, action faite."""
    rel = (init.get("id") or init.get("fichier") or "").split("::", 1)[0]
    short = "/".join(rel.split("/")[-3:]) or "init"
    return (f"{short} — step « {init.get('step') or 'inconnu'} » — "
            f"{(init.get('message') or 'message absent du rapport')[:300]} — action : {action or 'aucune'}")


def _failure_step(run: dict) -> str:
    failure = next(iter(run.get("echecs") or []), {}) or run.get("init_en_echec") or {}
    return str(failure.get("step") or "")


def clear_lock_failure(run: dict) -> bool:
    """Le run a échoué sur la purge de l'init en conflit de verrouillage (« Batch update returned unexpected row
    count »…)."""
    return cucumber_env_diagnosis.is_clear_lock_failure(_failure_step(run), cucumber_incidents.failure_text(run))


def clear_lock_failures(client: str, run: dict) -> int:
    """Échec du clear du run noté (environnement.json) ; nombre d'échecs consécutifs sur ce schéma (0 : autre échec)."""
    if not clear_lock_failure(run):
        return 0
    schema, table = cucumber_env_diagnosis.statement_target(cucumber_incidents.failure_text(run))
    return cucumber_env_diagnosis.record_clear_failure(client, run.get("build", ""), schema, table)


def purge_server_logs(client: str, run: dict, numero: int, schema: str, table: str, builds: list) -> str:
    """
    Logs serveur de la purge, résumés : extrait du dossier de l'import (logs-serveur.txt, 0 token), sinon
    Groundcover (serveur MCP, lecture seule, étape de diagnostic) ; sinon la raison pour laquelle ils n'ont pas été lus.
    """
    if numero:
        extract = os.path.join(cucumber_import.imports_dir(client), str(numero), cucumber_server_logs.EXTRACT_NAME)
        if os.path.exists(extract):
            lines = [line.strip() for line in _read_text(extract).splitlines()
                     if re.search(r"\b(ERROR|WARN)\b", line) and (not table or table in line.lower()
                                                                 or cucumber_incidents.is_lock_conflict(line))]
            if lines:
                return "extrait du serveur : " + " | ".join(secret_tools.mask_secrets(line)[0][:200]
                                                             for line in lines[:2])
    failures = run.get("echecs") or []
    block = build_mcp_logs_block("cucumber-init-fix", client, failures, build=run.get("build", ""))
    if not block:
        reason = mcp_servers.unavailable_reason() or "désactivé"
        return f"non lus (Groundcover : {reason} ; extrait serveur absent de l'import)"
    prompt = render_prompt("env_purge_logs", client_name=client, schema=schema or "?", table=table or "?",
                           erreur=cucumber_incidents.failure_text(run)[:400], logs_block=block,
                           builds=", ".join(builds) or "?")
    model = os.getenv("CLAUDE_MODEL_ENV_DIAGNOSIS", "").strip() or "haiku"
    code, output, usage, _ = run_claude(prompt, model, [], [], ("--max-turns", "6"), mcp_step="cucumber-init-fix")
    report_token_usage(client, "env-diagnosis", model, usage, len(prompt), code)
    found = re.search(r"LOGS_PURGE\s*:\s*(.+)", output or "")
    return found.group(1).strip()[:400] if found else f"non lus (réponse sans LOGS_PURGE, code {code})"


def diagnose_environment(client: str, run: dict, numero: int = 0) -> dict:
    """
    Clear de l'init en échec reproductible : diagnostic de la base en lecture seule (contraintes de clé étrangère et
    déclencheurs comparés à un autre schéma, copies de base vers ce schéma, logs serveur de la purge), conclusion
    « environnement corrompu », init bloquée jusqu'à la réparation. Rien n'est modifié dans l'init ni dans les tests.
    """
    text = cucumber_incidents.failure_text(run)
    schema, table = cucumber_env_diagnosis.statement_target(text)
    schema = schema or (run.get("concurrence") or {}).get("schema", "")
    builds = [f["build"] for f in cucumber_env_diagnosis.clear_failures(client) if f.get("schema") == schema] or \
        [b for b in (run.get("build_initial"), run.get("build")) if b]
    print(f"[ENVIRONNEMENT] Clear en échec reproductible ({', '.join(builds)}) : diagnostic de la base "
          f"(lecture seule) du schéma {schema or '?'}, table {table or '?'}.")
    logs = purge_server_logs(client, run, numero, schema, table, builds)
    diag = cucumber_env_diagnosis.diagnose(client, schema, table, builds, logs=logs)
    cucumber_env_diagnosis.block(client, diag)
    for proof in diag["preuves"]:
        print(f"[ENVIRONNEMENT]   - {proof}")
    print(f"[ENVIRONNEMENT] ⛔ {diag['conclusion']}. Action : {diag['action']} Aucune modification de l'init ni "
          f"des tests.")
    return diag


def run_init_and_import(client: str, profile: dict, worktree: str, repository: str, mode: str,
                        lock_retry: bool = True, applied: dict = None) -> dict:
    """
    Init du profil (tags d'init, modules exclus écartés par run_expression) lancée sur la branche de travail de
    l'agent, à sa tête, puis build importé et analysé : le prochain essai s'appuie sur ce run. Conflit de
    verrouillage : une relance automatique (`lock_retry`), puis vérification de la concurrence s'il persiste. Le
    résultat alimente le registre des incidents (cucumber_incidents.observe ; `applied` : incident connu dont la
    correction vient d'être appliquée). Renvoie {ok, message, build, numero, init_en_echec, incident, concurrence}.
    """
    blocked = cucumber_env_diagnosis.blocked(client)
    if blocked:
        # Environnement déclaré corrompu : l'init ne peut pas réussir, elle n'est plus relancée
        print(f"[ENVIRONNEMENT] ⛔ Init non relancée — {cucumber_env_diagnosis.line(blocked)}")
        return {"ok": False, "message": blocked.get("conclusion", ""), "build": "", "numero": 0, "init_en_echec": {},
                "environnement": blocked, "bloque": True, "incident": {}}
    work = profile["verify_branch"]
    head = cucumber_tools.rev_parse(worktree, "HEAD")
    tags = profile.get("init_tags") or cucumber_verify.init_tags()
    sources = {**cucumber_verify.branch_sources(profile, repository), "CUCUMBER_SPEC_COMMIT": head,
               profile.get("verify_branch_param") or cucumber_profile.DEFAULT_VERIFY_BRANCH_PARAM: work}

    def once() -> dict:
        print(f"[CUCUMBER INIT] Run Jenkins de l'init {tags} sur {work} @ {head[:8]}…")
        return cucumber_verify.run_init(mode, worktree, head, lambda: worktree, tags, sources)

    def concurrency(run: dict) -> dict:
        return cucumber_incidents.check_concurrency(client, run.get("build", ""), jenkins_tools.exclusive_jobs(
            cucumber_verify.verification_job(profile)), cucumber_incidents.failure_text(run))

    def already_retried(run: dict) -> bool:
        # Clear en échec au build précédent avec la même erreur : la relance a déjà eu lieu (erreur reproductible)
        return clear_lock_failures(client, run) >= 2
    out = cucumber_incidents.run_with_lock_retry(once, concurrency, already_retried=already_retried) if lock_retry \
        else once()
    if out.get("relance") and not out.get("ok"):
        clear_lock_failures(client, out)
    result = {**out, "numero": 0, "init_en_echec": {}}
    if out.get("build"):
        try:
            imported = cucumber_import.import_files(client, cucumber_import.build_files(out["build"]), out["build"])
        except Exception as e:  # noqa: BLE001 - build injoignable : le bilan garde le résultat du run
            imported = {"numero": 0, "messages": [str(e)]}
        if imported.get("numero"):
            analysis = cucumber_import.analyse(client, imported["numero"], cucumber_tools.load_state(client),
                                               cucumber_tools.worktree_dir(client))
            result["numero"] = imported["numero"]
            result["init_en_echec"] = analysis.get("init_en_echec") or {}
    if result.get("ok"):
        cucumber_env_diagnosis.reset_failures(client)
    elif out.get("concurrence") and clear_lock_failure(out):
        # Clear en échec après UNE relance : plus de relance, diagnostic de la base en lecture seule
        result["environnement"] = diagnose_environment(client, out, result.get("numero", 0))
    observed = cucumber_incidents.observe(client, profile, result, worktree, applied)
    result["incident"] = observed["incident"]
    if not result.get("ok"):
        print(f"[INCIDENTS] {cucumber_incidents.line(observed['incident'])}")
    for numero in observed["enregistres"]:
        print(f"[INCIDENTS] Incident n° {numero} enregistré comme résolu (preuve : build {result.get('build') or '?'}).")
    return result


def revalidate_version(client: str, profile: dict, worktree: str, repository: str, mode: str,
                       no_init: bool = False) -> bool:
    """
    Revalidation de la version du client (cucumber_incidents.carry_over) avant toute génération : steps de
    contournement de l'ancienne version appliqués au worktree, puis run d'init. Vert : réglages prouvés pour la
    nouvelle version. Rouge : écart de version, avec l'ancien réglage et sa preuve ; False (rien n'est généré).
    True s'il n'y a rien à revalider.
    """
    pending = cucumber_incidents.pending(client, cucumber_incidents.version_of(profile))
    if not pending:
        return True
    print(f"[VERSION CLIENT] {cucumber_incidents.revalidation_line(pending)}")
    if no_init or mode != "branche":
        print("[VERSION CLIENT] ⚠️ Revalidation impossible (" + ("init décochée" if no_init else
                                                                 "aucun run Jenkins de l'agent sur sa branche")
              + ") : génération lancée sur des réglages reportés non revalidés.")
        return True
    carried = cucumber_incidents.apply_carried_steps(client, worktree)
    if carried["fichiers"]:
        print(f"[VERSION CLIENT] Steps de contournement reportés : {', '.join(carried['fichiers'])}")
    for error in carried["erreurs"]:
        print(f"[VERSION CLIENT] ⚠️ Step de contournement non reporté (code différent à cette version) : {error}")
    run = run_init_and_import(client, profile, worktree, repository, mode)
    if run.get("ok"):
        print(f"[VERSION CLIENT] ✅ {cucumber_incidents.revalidation_line(cucumber_incidents.revalidation(client))}")
        return True
    failure = run.get("init_en_echec") or next(iter(run.get("echecs") or []), {}) or {"message": run.get("message")}
    for text in cucumber_incidents.version_gap(client, failure, run.get("build", "")):
        print(f"[VERSION CLIENT] ⛔ {text}")
    print("[VERSION CLIENT] ⛔ Aucune génération tant que l'init de la nouvelle version n'est pas verte : corrigez "
          "l'init (onglet Cucumber, étape init) puis relancez.")
    return False


def init_workspace(args, cucumber_repo_dir: str, profile: dict) -> tuple:
    """
    Espace d'init de l'agent (worktree_init) repartant de la branche de travail de l'agent sur origin (là où vit
    l'init qu'il a générée et corrigée), à défaut de la branche de base. Renvoie (worktree, start).
    """
    client = args.client_name
    work = (profile.get("verify_branch") or "").strip()
    cucumber_tools._git(cucumber_repo_dir, "fetch", "-q", "origin")
    base = cucumber_tools.base_ref(cucumber_repo_dir, args.cucumber_base_branch)
    start = f"origin/{work}" if work and cucumber_tools._git(cucumber_repo_dir, "rev-parse", "--verify", "-q",
                                                             f"origin/{work}").returncode == 0 else base
    worktree = cucumber_tools.add_worktree(cucumber_repo_dir, cucumber_init.init_worktree_dir(client),
                                           cucumber_init.init_branch(client), start, reset=True)
    return worktree, start


def deliver_init_correction(args, profile: dict, worktree: str, start: str, changed: list, message: str,
                            init: dict, action: str, lock_retry: bool = True, applied: dict = None) -> int:
    """
    Correction de l'init commitée dans l'espace d'init (`changed` : fichiers ; vide : rien à commiter, init seulement
    rejouée) : patch, push sur la branche de travail de l'agent contrôlé par git ls-remote, init du profil rejouée
    sur Jenkins et build importé. Bilan : numéro du build, résultat, action faite. Renvoie le code de sortie.
    """
    client = args.client_name
    work = (profile.get("verify_branch") or "").strip()
    if changed:
        cucumber_tools._git(worktree, "add", "--", *changed)
        commit = cucumber_tools._git(worktree, "commit", "-q", "-m", message)
        if commit.returncode != 0:
            print(f"[CUCUMBER INIT] ⛔ {init_failure_line(init, f'commit impossible : {commit.stderr.strip()[:200]}')}")
            return 1
    patch = os.path.join(cucumber_tools.WORKSPACE_DIR, f"{client}-cucumber-init-correction.patch")
    if changed:
        cucumber_tools.format_patch(worktree, f"{start}..HEAD", patch)
    mode, why = cucumber_verify.execution_mode(profile, args.cucumber_base_branch)
    if mode != "branche" or not work:
        why = why or "branche de travail de l'agent absente du profil (verify_branch)"
        print(f"[CUCUMBER INIT] Correction non poussée ({why})" + (f" : patch {patch}" if changed else ""))
        print(f"[CUCUMBER INIT] Bilan : {init_failure_line(init, action + ', non vérifiée sur Jenkins')}")
        return 0 if changed else 1
    head = cucumber_tools.rev_parse(worktree, "HEAD")
    if changed:
        error = cucumber_checks.push_for_verification(worktree, work, message)[0]
        remote = remote_branch_head(worktree, work)
        if error or remote != head:
            reason = error or f"{work} est à {remote[:8] or 'absente'} sur origin (git ls-remote), attendu {head[:8]}"
            print(f"[CUCUMBER INIT] ⛔ {init_failure_line(init, f'{action} ; push refusé : {reason}')}")
            return 1
        print(f"[CUCUMBER INIT] ✅ Poussé sur {args.cucumber_repo or 'le dépôt Cucumber du client'} : {work} @ "
              f"{head[:8]} (vérifié par git ls-remote)")
    run = run_init_and_import(client, cucumber_profile.effective_profile(cucumber_profile.load_profile(client)),
                              worktree, args.cucumber_repo, mode, lock_retry, applied)
    after = run.get("init_en_echec") or {}
    print(f"[CUCUMBER INIT] Bilan : build {_build_number(run.get('build'))} "
          f"({run.get('build') or 'non lancé'}) — " + ("✅ init verte" if run.get("ok") else
                                                        f"❌ {run.get('message') or 'init en échec'}")
          + (f" — import n° {run['numero']}" if run.get("numero") else ""))
    print(f"[CUCUMBER INIT] Action faite : {action}")
    if not run.get("ok"):
        if run.get("concurrence"):
            print(f"[CUCUMBER INIT] ⛔ Conflit de verrouillage persistant : {run['concurrence'].get('message')}")
        if after:
            follow = (f"nouvel échec à analyser : relancez « Corriger l'initialisation » (référence : import "
                      f"n° {run.get('numero')}) — {cucumber_incidents.line(run.get('incident') or {})}")
            print(f"[CUCUMBER INIT] ⛔ Init toujours en échec : {init_failure_line(after, follow)}")
        return 1
    return 0


def fix_init_excluded_modules(args, numero: int, cucumber_repo_dir: str) -> object:
    """
    Avant toute analyse de l'échec : steps d'init d'un module exclu (clear « tms/all », configuration, init et jobs du
    module), actifs ou commentés, retirés des inits des autres modules — sans correction à la main. L'espace d'init
    repart de la branche de travail de l'agent (à défaut de la base) ; la correction y est poussée (contrôlée par
    git ls-remote), puis l'init du profil est rejouée sur Jenkins et son build importé. Renvoie None si aucun module
    n'est exclu ou si rien ne le concerne (l'analyse continue), sinon le code de sortie.
    """
    client = args.client_name
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    out = cucumber_modules.excluded(profile)
    if not out:
        return None
    init = cucumber_import.load_analysis(client, numero).get("init_en_echec") or {}
    step_out = cucumber_modules.is_out(cucumber_modules.step_modules(f"    Given {init.get('step') or ''}", profile),
                                       out)
    worktree, start = init_workspace(args, cucumber_repo_dir, profile)
    state = cucumber_tools.load_state(client)
    # Jobs définis seulement dans un module exclu : constats de la preuve des jobs (bilans, notes TODO-JOB)
    findings = [str(c) for t in (state.get("init_corrigee") or {}).get("tentatives") or []
                for c in t.get("corrections") or []]
    jobs = cucumber_modules.module_jobs(findings + list(cucumber_modules.worktree_features(worktree).values()),
                                        profile)
    changed, removed = [], []
    for code in sorted(out):
        for item in cucumber_modules.retag_plan(worktree, profile, code, jobs=jobs):
            with open(os.path.join(worktree, *item["fichier"].split("/")), "w", encoding="utf-8", newline="") as f:
                f.write(item["texte"])
            changed.append(item["fichier"])
            removed += item["retires"]
            cucumber_modules.add_retired(client, code, item["retires"])
    changed = list(dict.fromkeys(changed))
    if not changed and not step_out:
        return None
    print(f"[CUCUMBER INIT] {cucumber_modules.excluded_line(out)} — init de {start}")
    if not changed:
        print(f"[CUCUMBER INIT] Le step en échec « {init.get('step')} » concerne un module exclu mais n'est plus dans "
              f"l'init de {start} : l'import n° {numero} est antérieur à son retrait — init rejouée pour un résultat "
              f"à jour.")
    for item in removed:
        print(f"    - {item['fichier']} l. {item['ligne']} retirée ({item['module']} décoché) : "
              f"{item['lignes'][-1].strip()[:120]}")
    action = (f"{len(removed)} step(s) du module exclu retiré(s) de {', '.join(changed)}" if changed else
              "aucun retrait (déjà fait)")
    return deliver_init_correction(args, profile, worktree, start, changed,
                                   f"Cucumber : steps d'init des modules exclus ({', '.join(sorted(out))}) retirés "
                                   f"des inits de {client}", init, action)


def fix_init_known_incident(args, numero: int, cucumber_repo_dir: str) -> object:
    """
    Registre des incidents résolus, consulté avant toute autre analyse de l'init en échec (0 token) : correction
    connue du client (valeur du profil, version KIS, paramètre du job, step du projet) appliquée dans l'espace d'init,
    puis init rejouée et importée (run de vérification) ; conflit de verrouillage sans incident connu : relance
    unique, puis vérification de la concurrence. None si l'échec est un incident nouveau, ou si la correction connue
    ne s'applique plus : l'analyse habituelle continue, avec les incidents proches en contexte.
    """
    client = args.client_name
    init = cucumber_import.load_analysis(client, numero).get("init_en_echec") or {}
    if not init:
        return None
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    match = cucumber_incidents.lookup(client, init.get("step", ""), init.get("message", ""),
                                      cucumber_incidents.version_of(profile))
    lock = cucumber_incidents.is_lock_conflict(init.get("message", ""))
    if not (match.get("applicable") or lock):
        print(f"[INCIDENTS] Import n° {numero} : {cucumber_incidents.line(match)} — « {init.get('step')} » : "
              f"analyse habituelle.")
        return None
    worktree, start = init_workspace(args, cucumber_repo_dir, profile)
    if not match.get("applicable"):
        imported_run = {"build": cucumber_import.load_analysis(client, numero).get("build", "") or f"import {numero}",
                        "echecs": [init], "message": init.get("message", "")}
        if clear_lock_failure(imported_run):
            # Clear en échec dans ce build importé : la relance suivante est la seule ; si elle échoue aussi,
            # diagnostic de la base au lieu d'une nouvelle relance (run_init_and_import)
            clear_lock_failures(client, imported_run)
            print(f"[INCIDENTS] Import n° {numero} : clear en conflit de verrouillage — relance unique de l'init ; "
                  f"si elle échoue aussi, diagnostic de l'environnement (lecture seule), sans autre relance.")
            return deliver_init_correction(args, profile, worktree, start, [], "", init,
                                           "relance unique (clear en conflit de verrouillage)", lock_retry=True)
        print(f"[INCIDENTS] Import n° {numero} : conflit de verrouillage ({cucumber_incidents.line(match)}) — relance "
              f"automatique de l'init, une fois.")
        return deliver_init_correction(args, profile, worktree, start, [], "", init,
                                       "relance automatique (conflit de verrouillage)", lock_retry=False)
    applied = cucumber_incidents.apply(client, match["incident"], worktree, commit=False)
    if applied["erreurs"]:
        print(f"[INCIDENTS] ⚠️ Correction connue n° {match['numero']} non applicable "
              f"({' ; '.join(applied['erreurs'])[:300]}) : analyse habituelle.")
        return None
    print(f"[INCIDENTS] Import n° {numero} : {applied['action']} — sans appel à Claude, init rejouée pour vérification.")
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    return deliver_init_correction(args, profile, worktree, start, applied["fichiers"],
                                   f"Cucumber : correction connue de l'incident n° {match['numero']} dans l'init de "
                                   f"{client} ({match['incident']['signature'].get('motif', '')[:80]})", init,
                                   applied["action"], lock_retry=not applied["relance"], applied=match["incident"])


def fix_init_known_waits(args, numero: int, cucumber_repo_dir: str) -> object:
    """
    Correction connue « délai dépassé » (cucumber_wait_steps, 0 token) : l'init échoue par ConditionTimeoutException
    dans un step d'attente de la bibliothèque à la correction connue → step du projet de nom unique, délai
    paramétrable, suivi des éléments attendus et échec immédiat sur erreur, dans l'init de la branche de travail de
    l'agent ; livré et vérifié comme toute correction de l'init. None si le cas ne s'applique pas.
    """
    client = args.client_name
    init = cucumber_import.load_analysis(client, numero).get("init_en_echec") or {}
    message = init.get("message") or ""
    if not (cucumber_wait_steps.is_library_timeout(message) and cucumber_wait_steps.known_step(init.get("step"))):
        return None
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    worktree, start = init_workspace(args, cucumber_repo_dir, profile)
    rel = (init.get("id") or "").split("::", 1)[0]
    paths = list(dict.fromkeys([rel] + [p for p in profile.get("init_features") or [] if p.endswith(".feature")]))
    result = cucumber_wait_steps.apply(worktree, paths, client, message)
    print(f"[CUCUMBER INIT] Correction connue « délai dépassé » : « {init.get('step')} » "
          f"({cucumber_wait_steps.timeout_seconds(message) or '?'} s) → step du projet, délai {result['delai']} s, "
          f"suivi des fichiers intégrés, échec immédiat sur erreur")
    for note in result["notes"]:
        print(f"    {note}")
    if not result["fichiers"]:
        print(f"[CUCUMBER INIT] Le step « {init.get('step')} » n'est plus dans l'init de {start} : init rejouée pour "
              f"un résultat à jour.")
    action = (f"step d'attente remplacé par « {cucumber_wait_steps.project_expression(client, init['step'])} » "
              f"(délai {result['delai']} s) dans {', '.join(result['fichiers'])}" if result["fichiers"] else
              "aucun remplacement (déjà fait)")
    return deliver_init_correction(args, profile, worktree, start, result["fichiers"],
                                   f"Cucumber : attente de la bibliothèque dépassée dans l'init de {client} — step du "
                                   f"projet à délai paramétrable (correction connue)", init, action)


def fix_init_from_import(args, numero: int, local_cucumber_std_repo: str, odatio_version: str,
                         token_saving_rules: str, python_exe: str, workspace_dir: str,
                         cucumber_repo_dir: str = "") -> int:
    """
    Init en échec dans un run importé (n° `numero`), uniquement dans les compléments de l'agent : correction de ces
    fichiers (fix_own_init), commitée dans le worktree, puis — si l'agent exécute les tests (CUCUMBER_AGENT_JENKINS=1
    et branche de travail) — init rejouée sur Jenkins ; sinon patch <client>-cucumber-init-correction.patch à
    appliquer, pousser et vérifier par un run. Renvoie 0 si corrigé (et vérifié le cas échéant), 1 sinon, 2 si rien
    n'est corrigeable.
    """
    client = args.client_name
    analysis = cucumber_import.load_analysis(client, numero)
    init = analysis.get("init_en_echec") or {}
    worktree, start = cucumber_tools.worktree_dir(client), ""
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    rel = (init.get("id") or "").split("::", 1)[0]
    # Init du client (hors compléments) : corrigée là où elle vit, dans l'espace d'init qui repart de la branche de
    # travail de l'agent — l'espace de génération peut ne pas la contenir (branche de couverture plus ancienne)
    if init and cucumber_repo_dir and not cucumber_init_fix.is_complements(rel):
        worktree, start = init_workspace(args, cucumber_repo_dir, profile)
    if not init or not os.path.exists(os.path.join(worktree, ".git")):
        print(f"[CUCUMBER INIT] Import n° {numero} : " + ("aucun échec d'initialisation." if not init else
                                                         "aucun espace de travail : lancez d'abord une génération."))
        return 2
    rel, title = (init["id"].split("::", 1) + [""])[:2]
    result = (analysis.get("resultats") or {}).get(init["id"]) or {}
    failure = {"fichier": rel, "titre": title, "step": init.get("step", ""), "message": init.get("message", ""),
               "journal": result.get("journal", "")}
    state = cucumber_tools.load_state(client)
    std_java = cucumber_tools.standard_java_catalogue(local_cucumber_std_repo, odatio_version)
    step_code = cucumber_tools.std_step_code(local_cucumber_std_repo, odatio_version)
    mode, message = cucumber_verify.execution_mode(profile, args.cucumber_base_branch)
    if mode and mode != "branche":
        mode = ""
    print(f"[CUCUMBER INIT] Import n° {numero} : init en échec dans {rel} — {init.get('step')} — "
          f"{(init.get('message') or '')[:160]}")
    folder = os.path.join(cucumber_import.imports_dir(client), str(numero))
    consoles = sorted(n for n in os.listdir(folder) if "console" in n.lower()) if os.path.isdir(folder) else []

    def agent_commits() -> list:
        base = start or state.get("base") or ""
        log = _git_out(worktree, "log", "--format=%H %s", f"{base}..HEAD" if base else "-20")
        return [c for c in log.splitlines() if "compléments d'initialisation" in c and "par l'agent" in c]
    files = cucumber_init_fix.own_files(worktree, client)
    # Init du client (hors compléments) : corrigeable par l'agent sauf si elle est PROUVÉE écrite à la main ; dans ce
    # cas la correction est proposée en diff (patch), rien n'est poussé
    extra = []
    if rel.endswith(".feature") and not cucumber_init_fix.is_complements(rel):
        author = cucumber_init_fix.init_author(worktree, rel)
        if not os.path.exists(os.path.join(worktree, *rel.split("/"))):
            # Init en échec absente de l'espace de l'agent : jamais une raison de ne rien corriger
            print(f"[CUCUMBER INIT] ⛔ Erreur de l'agent : {rel} (en échec) est absente de son espace "
                  f"{worktree} ({start or 'espace de génération'}) — fichiers corrigeables introuvables. "
                  + init_failure_line(init, "aucune correction : espace de l'agent à réaligner sur la branche de "
                                            "travail"))
            return 1
        extra = [rel]
        if author["auteur"] == "main":
            mode = ""
            print(f"[CUCUMBER INIT] {rel} : init écrite à la main (créée par {author['commit'][:8]} « "
                  f"{author['message'][:80]} ») — correction proposée en diff, rien n'est poussé.")
        else:
            print(f"[CUCUMBER INIT] {rel} : init " + (
                f"générée par l'agent ({author['commit'][:8]} « {author['message'][:80]} »)"
                if author["auteur"] == "agent" else "d'auteur non prouvé (historique absent)")
                  + " — l'agent la corrige.")
    # Correction déjà faite (tentative précédente non poussée) et conforme : patch seulement, sans nouvel appel
    already = agent_commits() and not cucumber_init_fix.check_correction(
        worktree, client, files, cucumber_init_fix.snapshot(worktree, files))
    if already:
        print("[CUCUMBER INIT] Correction déjà présente dans l'espace de travail (non poussée) : patch régénéré.")
    out = {"ok": None, "corrige": True, "message": ""} if already else fix_own_init(client, worktree, {"ok": False, "message": "", "echecs": [failure]}, mode,
                       profile.get("init_tags") or cucumber_verify.init_tags(),
                       cucumber_verify.branch_sources(profile, args.cucumber_repo), profile, state,
                       local_cucumber_std_repo, std_java, step_code, token_saving_rules, python_exe, workspace_dir,
                       cucumber_tools.work_id(client), os.path.join(folder, consoles[0]) if consoles else "",
                       extra_files=extra)
    # Init rejouée sur Jenkins : son build devient le run de référence du prochain essai
    if out.get("build"):
        try:
            imported = cucumber_import.import_files(client, cucumber_import.build_files(out["build"]), out["build"])
            if imported.get("numero"):
                cucumber_import.analyse(client, imported["numero"], cucumber_tools.load_state(client),
                                        cucumber_tools.worktree_dir(client))
                print(f"[CUCUMBER INIT] Build {_build_number(out['build'])} importé (n° {imported['numero']}).")
        except Exception as e:  # noqa: BLE001 - build illisible : le bilan garde le résultat du run
            print(f"[CUCUMBER INIT] ⚠️ Build {out['build']} non importé : {e}")
    # Import traité (écran minimal : la correction n'est plus proposée pour ce run)
    state.setdefault("init_corrigee", {"fichiers": [], "tentatives": []})["import"] = numero
    cucumber_tools.save_state(client, state)
    if out.get("ok") is False and not out.get("corrige"):
        last = (out.get("echecs") or [failure])[0]
        action = out.get("action") or "correction tentée par l'agent, init rejouée"
        print(f"[CUCUMBER INIT] ⛔ Init toujours en échec : {init_failure_line({**last, 'step': last.get('step') or failure['step'], 'message': last.get('message') or out.get('message') or failure['message']}, action)}")
        return 1 if (state.get("init_corrigee") or {}).get("tentatives") else 2
    patch = os.path.join(cucumber_tools.WORKSPACE_DIR, f"{client}-cucumber-init-correction.patch")
    commits = agent_commits()
    if commits and cucumber_tools.format_patch(worktree, f"{commits[-1].split()[0]}~1..{commits[0].split()[0]}",
                                               patch):
        print(f"[CUCUMBER INIT] Patch de la correction de l'init (à relire, appliquer et pousser) : {patch}")
    print("[CUCUMBER INIT] " + ("✅ Init vérifiée sur Jenkins après correction." if out.get("ok") else
                                "Correction faite, non vérifiée sur Jenkins : relisez et appliquez le patch, poussez et "
                                "relancez votre job, puis importez le résultat."))
    # Correction de l'init déposée dans le répertoire de connaissances partagé
    corrected = state.get("init_corrigee") or {}
    body = (f"# Correction de l'initialisation de {client} (run importé n° {numero})\n\n"
            f"- Échec : {rel} — {init.get('step', '')} — {(init.get('message') or '')[:400]}\n"
            f"- Résultat : " + ("vérifiée sur Jenkins après correction" if out.get("ok") else
                                "corrigée, non vérifiée sur Jenkins") + "\n"
            + "".join(f"- Fichier corrigé : {f}\n" for f in corrected.get("fichiers") or [])
            + "".join(f"- Tentative : {json.dumps(t, ensure_ascii=False)[:600]}\n"
                      for t in (corrected.get("tentatives") or [])[-3:])
            + (f"\n## Patch\n\n```diff\n{_read_text(patch)[:20000]}\n```\n" if os.path.exists(patch) else ""))
    share_knowledge(body, (getattr(args, "project", "") or "").strip().upper() or client.upper(), "cucumber-correction-init",
                    f"Correction de l'initialisation {client} (run n° {numero})", client=client, tags=["cucumber"])
    return 0


def check_server_log(client: str, path: str, scenario: str) -> int:
    """
    Import d'un export de logs serveur (0 token) : l'export couvre-t-il l'heure du step en échec du scénario
    `scenario` (identifiant ou tag) de la dernière génération ? Rappelle la fenêtre et le filtre conseillés.
    Renvoie 0 si l'export couvre le step, 1 sinon, 2 si le scénario ou le fichier est introuvable.
    """
    items = [item for lot in cucumber_tools.load_state(client).get("lots", [])
             for tag, item in ((lot.get("execution") or {}).get("scenarios") or {}).items()
             if scenario in (tag, item.get("id"))]
    if not items or not os.path.exists(path):
        print(f"[CUCUMBER LOGS] ❌ {'Scénario ' + scenario if not items else 'Fichier ' + path} introuvable.")
        return 2
    item = items[-1]
    print(f"[CUCUMBER LOGS] {item['id']} : {item.get('step') or 'step inconnu'} — heure "
          f"{item.get('heure') or 'inconnue'} (UTC)")
    print(f"[CUCUMBER LOGS] Export conseillé : {cucumber_verify.log_request(item)}")
    with open(path, encoding="utf-8", errors="replace") as f:
        covered, message = cucumber_verify.log_coverage(f.read(), item.get("heure", ""))
    print(f"[CUCUMBER LOGS] {'✅' if covered else '❌'} {message}")
    return 0 if covered else 1


def run_cucumber_health(client: str, local_cucumber_std_repo: str, cucumber_repo_dir: str, base: str,
                        project: str = "") -> int:
    """
    Bilan de santé du dépôt client (0 token, cucumber_checks.health_report) : compilation et dry-run avec les
    commandes de la génération (CUCUMBER_COMPILE_CMD, dry-run toujours lancé). Renvoie 0 si le dépôt est sain, 1 sinon.
    """
    compile_cmd = os.getenv("CUCUMBER_COMPILE_CMD")
    compile_cmd = cucumber_tools.DEFAULT_COMPILE_CMD if compile_cmd is None else compile_cmd.strip()
    subprocess.run(["git", "-C", cucumber_repo_dir, "fetch", "origin", "--prune"], capture_output=True)
    print(f"[CUCUMBER SANTÉ] Bilan de {client}-cucumber à {base}" + ("" if compile_cmd else
                                                                     " (sans compilation : CUCUMBER_COMPILE_CMD vide)"))
    try:
        profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
        report = cucumber_checks.health_report(client, cucumber_repo_dir, base, local_cucumber_std_repo, compile_cmd,
                                               cucumber_tools.DEFAULT_DRY_RUN_CMD, cucumber_profile.conventions(profile))
    except RuntimeError as e:
        print(f"[CUCUMBER SANTÉ] ❌ {e}")
        return 2
    for title, errors in report["sections"].items():
        print(f"[CUCUMBER SANTÉ] {'✅' if not errors else '⚠️'} {title} : {len(errors)}")
        print("\n".join(f"    {e}" for e in errors[:10]))
    if report["ecart_version"]:
        print(f"[CUCUMBER SANTÉ] ⚠️ Bibliothèque de steps : {report['ecart_version']}")
    steps_report = report["ecarts_steps"]
    if steps_report["avertissement"]:
        print(f"[CUCUMBER SANTÉ] ⚠️ {steps_report['avertissement']}")
    elif steps_report["ref_bibliotheque"]:
        print(f"[CUCUMBER SANTÉ] {'⚠️' if steps_report['ecarts'] else '✅'} Steps utilisés : "
              f"{len(steps_report['ecarts'])} écart(s) entre {steps_report['ref_bibliotheque']} et le Standard aligné")
        print("\n".join(f"    {cucumber_versions.difference_line(d)}" for d in steps_report["ecarts"][:10]))
    if report["todo_version"]:
        print(f"[CUCUMBER SANTÉ] {len(report['todo_version'])} marqueur(s) {cucumber_versions.TODO_MARKER} dans le "
              f"dépôt client")
    if report["decale"]:
        print("[CUCUMBER SANTÉ] ⚠️ Features existantes en échec de compilation ou de dry-run (steps non définis ou "
              "ambigus) : détail dans le rapport (pas un problème de génération).")
    print(f"[CUCUMBER SANTÉ] Rapport : {report['fichier']}")
    share_file(report["fichier"], project or client.upper(), "cucumber-sante", f"Santé du dépôt {client}-cucumber",
               client=client, tags=["cucumber"], depots=knowledge_tools.repo_commits(cucumber_repo_dir))
    return 0 if report["ok"] else 1


def deliver_std_data(client: str, worktree: str, cucumber_std_dir: str, profile: dict, no_init: bool = False) -> list:
    """
    Avant le patch : fichiers de données lus par TOUTES les features du client (de l'agent ou écrites à la main)
    absents du worktree. Présents au Standard : copiés et commités (livrés) ; sinon signalés. Sans init (`no_init`) :
    jamais copiés (les codes du Standard n'existent pas dans l'environnement), signalés. Renvoie les copies.
    """
    root = profile.get("features_root") or f"{cucumber_checks.FEATURES_ROOT}{client}"
    result = cucumber_checks.check_data_files(worktree, cucumber_checks.suite_features(
        worktree, profile.get("tag_client", ""), root), cucumber_std_dir, no_init=no_init)
    copied = [target for target, _ in result["copies"]]
    if copied:
        cucumber_tools._git(worktree, "add", "-f", "--", *copied)
        cucumber_tools._git(worktree, "commit", "-q", "-m",
                            f"Cucumber : fichiers de données du Standard lus par les features de {client}")
        print(f"[CUCUMBER] {len(copied)} fichier(s) de données manquant(s) copié(s) depuis le Standard : "
              f"{', '.join(copied[:5])}")
    if result["erreurs"]:
        print(f"[CUCUMBER] ⚠️ {len(result['erreurs'])} fichier(s) de données introuvable(s), y compris au Standard :")
        print("\n".join(f"    {e}" for e in result["erreurs"][:20]))
    return copied


def check_delivery(client: str, worktree: str, state: dict, profile: dict, cucumber_std_dir: str) -> list:
    """
    Contrôles de livraison sur TOUTES les features exécutées par la suite du client (0 token) : désactivations pour
    cause prouvée maintenues sans preuve de disparition (commitées), fichiers lus présents, créations rejouables,
    données créées avant d'être utilisées. Bloquant (renvoyé) pour les features que le patch livre ; avertissement
    pour les autres, dont les échecs portent la cause à l'import. Renvoie les erreurs bloquantes.
    """
    root = profile.get("features_root") or f"{cucumber_checks.FEATURES_ROOT}{client}"
    tag = profile.get("tag_client", "")
    features = cucumber_checks.suite_features(worktree, tag, root)
    if tag:
        kept = cucumber_disabled.enforce_repo(worktree, sorted(set(features) | set(
            cucumber_checks.client_feature_files(worktree, root))), tag, cucumber_job.load_deployment(client),
            state.get("base", ""))
        if kept["fichiers"]:
            cucumber_tools._git(worktree, "add", "--", *kept["fichiers"])
            cucumber_tools._git(worktree, "commit", "-q", "-m", "Cucumber : désactivations pour cause prouvée "
                                                                "maintenues (cause non disparue)")
        for line in cucumber_disabled.summary(kept["actions"]):
            print(f"[CUCUMBER] Désactivation : {line}")
        features = cucumber_checks.suite_features(worktree, tag, root)
    init = cucumber_tools._read_json(cucumber_init_data.init_path(client), {})
    files = cucumber_checks.check_data_files(worktree, features, cucumber_std_dir, copy=False)["erreurs"]
    data = cucumber_data_rules.data_errors(worktree, features, client, init)
    errors = files + data["idempotence"] + data["creation"]
    delivered = cucumber_checks.changed_since(worktree, state["base"]) if state.get("base") else set(features)
    blocking = [e for e in errors if e.split(":", 1)[0].split(" ", 1)[0] in delivered]
    others = [e for e in errors if e not in blocking]
    if others:
        print(f"[CUCUMBER] ⚠️ {len(others)} défaut(s) de données dans des features que ce patch ne modifie pas "
              f"(leurs échecs porteront cette cause à l'import) :")
        print("\n".join(f"    {e}" for e in others[:20]))
    return blocking


def launch_full_run(client: str, profile: dict, worktree: str, repository: str = "", base_branch: str = "",
                    client_root: str = "", tags: str = None) -> dict:
    """
    Run complet de la suite active lancé par l'agent (worktree poussé, filtre = tag client seul ; `tags` : autre
    filtre, ex. l'init seule), importé et analysé avec son bilan. Renvoie l'analyse, {"erreur"} si rien n'a abouti.
    """
    run = cucumber_run.launch(client, worktree, profile, profile.get("tag_client", "") if tags is None else tags,
                              repository=repository,
                              base_branch=base_branch, inventory=cucumber_tools.load_inventory(client),
                              client_root=client_root)
    print(f"[RUN JENKINS] {'✅' if run['ok'] else '⛔'} {run['message']}" + (f" — {run['build']}" if run["build"] else ""))
    if not run["ok"]:
        return {"erreur": run["message"] or "run non lancé"}
    imported = cucumber_import.import_files(client, cucumber_import.build_files(run["build"]), run["build"])
    if not imported["numero"]:
        return {"erreur": "build sans console ni rapport importable"}
    analysis = cucumber_import.analyse(client, imported["numero"], cucumber_tools.load_state(client), worktree)
    print_import(analysis)
    return analysis


def latest_full_run(client: str) -> dict:
    """Analyse du dernier import d'un run complet de la suite active ({} si aucun)."""
    for entry in sorted(cucumber_import.load_index(client).get("imports") or [], key=lambda e: -e["numero"]):
        analysis = cucumber_import.load_analysis(client, entry["numero"])
        if analysis.get("run_complet") and not analysis.get("non_analyse"):
            return analysis
    return {}


def last_full_run_delivery(state: dict) -> dict:
    """Dernière livraison qui a obtenu un run complet de la branche de travail ({} si aucune)."""
    for delivery in reversed(state.get("livraisons") or []):
        if delivery.get("commit") and any(r.get("type") == "complet" and r.get("import")
                                          for r in delivery.get("runs") or []):
            return delivery
    return {}


def full_run_decision(state: dict, worktree: str, profile: dict, now: datetime = None) -> tuple:
    """
    Run complet groupé (cucumber_delivery.full_run_due) : (lancer le run complet et la promotion maintenant, motif).
    Référence : la dernière livraison qui a obtenu un run complet ; code partagé modifié depuis son commit (depuis
    la base de la génération si la branche a été recréée), lots terminés et heures écoulées depuis elle.
    """
    last = last_full_run_delivery(state)
    start = last.get("commit", "")
    if start and cucumber_tools._git(worktree, "merge-base", "--is-ancestor", start, "HEAD").returncode != 0:
        start = ""
    init = profile.get("init_features_tous") or profile.get("init_features") or []
    shared = cucumber_delivery.shared_changes(worktree, start or state.get("base", ""), init)
    hours, lots = None, 0
    if last.get("date"):
        since = datetime.fromisoformat(last["date"])
        hours = max(0.0, ((now or datetime.now()) - since).total_seconds() / 3600)
        lots = sum(1 for lot in state.get("lots") or [] if lot.get("statut") == "termine"
                   and (lot.get("fin") or "") >= last["date"])
    return cucumber_delivery.full_run_due(shared, lots, hours)


def autonomous_delivery(client: str, state: dict, worktree: str, profile: dict, guarded: dict = None,
                        repository: str = "", base_branch: str = "", client_root: str = "", project: str = "",
                        launch=None, promote=None, decision: bool = False, init_run=None,
                        allow_equal: bool = False, label: str = "livraison autonome") -> dict:
    """
    Livraison autonome (profil « livraison_autonome », désactivée par défaut) : commits de la branche de travail
    (verify_branch) poussés par la garde d'écriture sans décision humaine, run(s) complet(s) sur cette branche, puis
    promotion par fusion rapide vers la branche cible (« branche_cible », à défaut `base_branch`) SEULEMENT si
    cucumber_delivery.promotion_verdict l'accepte. Sinon la branche de travail reste en l'état. Résultat dans
    l'état (« livraisons »), le journal d'écriture, le bilan et les connaissances partagées. `launch` / `promote` :
    remplaçables (tests). `decision` : action lancée par une personne (ex. nettoyage d'un module décoché, qui
    touche l'init globale). `init_run()` : run de l'init avant le run complet (montée de version) ; `allow_equal` :
    pas plus d'échecs qu'avant suffit. Renvoie le résultat ({} si la livraison autonome est désactivée).
    """
    if not profile.get("livraison_autonome"):
        return {}
    launch = launch or (lambda: launch_full_run(client, profile, worktree, repository, base_branch, client_root))
    promote = promote or cucumber_delivery.promote
    work, target = (profile.get("verify_branch") or "").strip(), (profile.get("branche_cible") or base_branch or "")
    result = {"date": datetime.now().isoformat(timespec="seconds"), "branche_travail": work, "cible": target,
              "ok": False, "promu": False, "motif": "", "runs": [], "commit": "", "par": cucumber_delivery.launched_by()}
    pause = cucumber_delivery.paused()
    if pause:
        result["motif"] = f"écriture en pause (par {pause.get('par')})"
    elif not work or not target or work == target:
        result["motif"] = "branche de travail ou branche cible non renseignée (ou identiques) dans le profil client"
    elif guarded and not guarded.get("ok"):
        result["motif"] = f"garde-fou de non-régression : {guarded.get('motif')}"
    else:
        error, _ = cucumber_checks.push_for_verification(worktree, work, f"Cucumber {client} : {label}",
                                                         decision=decision)
        if error:
            result["motif"] = error
        else:
            result["commit"] = cucumber_tools.rev_parse(worktree, "HEAD")
            reference = (cucumber_import.load_analysis(client, guarded["reference"])
                         if guarded and guarded.get("reference") else latest_full_run(client))
            runs = [cucumber_import.load_analysis(client, r["import"]) for r in (guarded or {}).get("runs") or []
                    if r.get("import")]
            needed = 2 if not cucumber_delivery.failing(reference) and not allow_equal else 1
            init = init_run() if init_run else None
            if init is not None:
                init = {**init, "run_complet": True}
                print(f"[LIVRAISON] Init sur {work} : " + ("en échec" if init.get("init_en_echec") or
                      cucumber_delivery.failing(init) or init.get("erreur") else "verte"))
            while init is None or not (init.get("erreur") or init.get("init_en_echec")
                                       or cucumber_delivery.failing(init)):
                if len(runs) >= needed:
                    break
                print(f"[LIVRAISON] Run complet {len(runs) + 1}/{needed} sur {work}…")
                run = launch() or {"erreur": "aucun résultat"}
                runs.append(run)
                if run.get("erreur") or run.get("non_analyse"):
                    break
                refused = cucumber_delivery.refused_by_run(reference, run, allow_equal)
                if refused and len(runs) < needed:
                    print(f"[LIVRAISON] ⏭ Run complet {len(runs) + 1}/{needed} non lancé : {refused}, la promotion "
                          f"est déjà impossible.")
                    break
            result["runs"] = [{"type": "init", "import": init.get("numero"), "build": init.get("build", ""),
                               "echecs": len(cucumber_delivery.failing(init)), "erreur": init.get("erreur", "")}
                              ] if init is not None else []
            result["runs"] += [{"type": "complet", "import": r.get("numero"), "build": r.get("build", ""),
                                "echecs": len(cucumber_delivery.failing(r)), "erreur": r.get("erreur", "")}
                               for r in runs]
            result["reference"] = reference.get("numero")
            if init is not None and (init.get("erreur") or init.get("init_en_echec") or cucumber_delivery.failing(init)):
                runs = [{**init, "init_en_echec": init.get("init_en_echec") or {"id": "init"}}]
            result["casse"] = sorted(cucumber_delivery.failing(runs[-1]) - cucumber_delivery.failing(reference))                 if runs else []
            verdict = cucumber_delivery.promotion_verdict(reference, runs, allow_equal)
            result["motif"] = verdict["motif"]
            if verdict["ok"]:
                promoted = promote(worktree, target, client, decision=decision)
                result.update(ok=promoted["ok"], promu=promoted["ok"], avant=promoted.get("avant", ""),
                              motif=promoted["motif"] if not promoted["ok"] else f"{verdict['motif']} — "
                                                                                  f"{promoted['motif']}")
    builds = [r["build"] for r in result["runs"] if r.get("build")]
    cucumber_delivery.log_event(client, "promotion" if result["promu"] else "non_promu", cible=target,
                                branche=work, commit=result["commit"], avant=result.get("avant", ""),
                                motif=result["motif"], builds=builds,
                                run_branche=(result["runs"][-1] or {}).get("import") if result["runs"] else None)
    print(f"[LIVRAISON] {'✅ Promu vers ' + target if result['promu'] else '⏸ Pas de promotion'} : {result['motif']}"
          + (f" — {builds[-1]}" if builds else ""))
    state.setdefault("livraisons", []).append(result)
    cucumber_tools.save_state(client, state)
    share_knowledge(cucumber_bilan.delivery_markdown([result]), project, "cucumber-livraison",
                    f"Livraison Cucumber {client}", client=client, tags=["cucumber", "livraison"])
    return result


def library_compile_check(client: str, worktree: str, cucumber_std_dir: str, dry_run: bool = False) -> list:
    """Erreurs de compilation (mvn test-compile) du worktree, puis du dry-run strict de toutes ses features."""
    compile_cmd = cucumber_tools.delivery_compile_cmd()
    features = list(cucumber_modules.worktree_features(worktree)) if dry_run else None
    try:
        build = cucumber_tools.verify_build(cucumber_tools.build_dir(client, worktree, cucumber_std_dir), compile_cmd,
                                            features, cucumber_tools.DEFAULT_DRY_RUN_CMD if dry_run else "")
    except RuntimeError as e:
        return [f"compilation impossible : {e}"]
    return [] if build["ok"] else ([f"{build['etape']} : {e}" for e in build["erreurs"]] or [build["etape"]])


def library_fix(client: str, worktree: str, errors: list, old: str, new: str, cucumber_std_dir: str,
                attempt: int, attempts: int) -> list:
    """Appel Claude borné : erreurs de compilation corrigées dans les steps et classes du projet. Corrections."""
    compile_cmd = cucumber_tools.delivery_compile_cmd()
    cucumber_compile.write_context(client, worktree, cucumber_std_dir, compile_cmd)
    model = os.getenv("CLAUDE_MODEL_CUCUMBER", "").strip() or "sonnet"
    prompt = render_prompt("cucumber_bibliotheque", client_name=client, ancienne=old, nouvelle=new,
                           erreurs="\n".join(f"- {e}" for e in errors[:30]), worktree=worktree, tentative=attempt,
                           tentatives=attempts, token_saving_rules="")
    returncode, output, usage, _ = run_cucumber_claude(prompt, model, CUCUMBER_TOOLS,
                                                       str(_env_int("CUCUMBER_FIX_MAX_TURNS", 10) * 3),
                                                       cucumber_tools.cache_dir(client), cucumber_fix_effort())
    report_token_usage(f"{client}-bibliotheque", "bibliotheque", model, usage, len(prompt), returncode,
                       cucumber_fix_effort())
    return list(cucumber_diagnostic.parse_fix_result(output).get("corrections") or [])


def align_library(client: str, cucumber_repo_dir: str, base: str, cucumber_std_dir: str, repository: str = "",
                  client_root: str = "", project: str = "", force: bool = False, versions=None, check=None,
                  fix=None, launch=None, init_launch=None, promote=None) -> dict:
    """
    Bibliothèque Cucumber du pom.xml alignée sur la version du Standard du client (cucumber_library_upgrade) :
    version cible (Jenkins, à défaut l'application), version publiée retenue, SEULE la version changée dans le pom,
    compilation corrigée dans les steps et classes du projet, contournements TODO-VERSION devenus inutiles
    proposés, dry-run strict ; puis, livraison autonome activée : push de la branche de travail, run de l'init, run
    complet, promotion seulement si init verte, aucun nouvel échec et pas plus d'échecs qu'avant. Sinon patch.
    `versions`, `check`, `fix`, `launch`, `init_launch`, `promote` : remplaçables (tests). Renvoie le résultat.
    """
    document = cucumber_profile.load_profile(client)
    profile = cucumber_profile.effective_profile(document)
    state = cucumber_tools.load_state(client)
    target = cucumber_library_upgrade.target_version(document)
    result = {"cible": target["version"], "source": target["source"], "avertissement": target["avertissement"],
              "ancienne": "", "nouvelle": "", "livree": False, "motif": "", "corrections": [], "contournements": [],
              "runs": [], "casse": []}

    def done(motif: str, keep: bool = True) -> dict:
        result["motif"] = motif
        print(f"[BIBLIOTHÈQUE] {'✅' if result['livree'] else '⏸'} {motif}")
        if keep:
            saved = cucumber_tools.load_state(client)
            cucumber_library_upgrade.record(saved, result)
            cucumber_tools.save_state(client, saved)
        return result
    if target["avertissement"]:
        print(f"[BIBLIOTHÈQUE] ⚠️ {target['avertissement']}")
    if not target["version"]:
        return done("version du Standard du client non détectée : rien n'est changé")
    work = (profile.get("verify_branch") or "").strip()
    start = f"origin/{work}" if work and cucumber_tools._git(cucumber_repo_dir, "rev-parse", "--verify", "-q",
                                                             f"origin/{work}").returncode == 0 else base
    worktree = cucumber_tools.add_worktree(cucumber_repo_dir, os.path.join(cucumber_tools.cache_dir(client),
                                                                           "worktree_bibliotheque"),
                                           f"cucumber_{client}_bibliotheque", start, reset=True)
    pom_path = os.path.join(worktree, "pom.xml")
    pom = _read_text(pom_path)
    result["ancienne"] = cucumber_library.pom_library_version(pom)
    if not force and not cucumber_library_upgrade.gap(result["ancienne"], target["version"]):
        return done(f"bibliothèque {result['ancienne']} déjà sur la ligne de la cible {target['version']}", keep=False)
    available = versions() if versions else cucumber_library_upgrade.available_versions()
    if available.get("erreur"):
        return done(f"versions publiées illisibles ({available['erreur']}) : rien n'est changé")
    chosen = cucumber_library_upgrade.choose_version(available["versions"], target["version"])
    if not chosen["version"]:
        return done(f"{chosen['motif']} : rien n'est changé")
    if chosen["version"] == result["ancienne"]:
        return done(f"déjà à la version publiée retenue {chosen['version']} ({chosen['motif']})", keep=False)
    result["nouvelle"] = chosen["version"]
    print(f"[BIBLIOTHÈQUE] {result['ancienne']} → {chosen['version']} ({chosen['motif']}, cible {target['version']} "
          f"d'après {target['source']} : {target['detail']})")
    new_pom, _ = cucumber_library_upgrade.set_pom_version(pom, chosen["version"])
    with open(pom_path, "w", encoding="utf-8", newline="") as f:
        f.write(new_pom)
    check = check or (lambda dry=False: library_compile_check(client, worktree, cucumber_std_dir, dry))
    fix = fix or (lambda errors, attempt, attempts: library_fix(client, worktree, errors, result["ancienne"],
                                                                 chosen["version"], cucumber_std_dir, attempt,
                                                                 attempts))
    errors, attempts = check(), _env_int("CUCUMBER_FIX_ATTEMPTS", 2)
    for attempt in range(1, attempts + 1):
        if not errors:
            break
        result["corrections"] += fix(errors, attempt, attempts)
        # Seuls les steps et classes du projet peuvent changer (pom : la version seule)
        status = cucumber_tools._git(worktree, "status", "--porcelain", "-uall").stdout.splitlines()
        outside = [line[3:] for line in status if not line[3:].startswith("src/test/java/") and line[3:] != "pom.xml"]
        for path in outside:
            cucumber_tools._git(worktree, "checkout", "--", path)
            cucumber_tools._git(worktree, "clean", "-fq", "--", path)
        if outside:
            print(f"[BIBLIOTHÈQUE] ⚠️ Fichier(s) hors des steps du projet annulé(s) : {', '.join(outside)}")
        if _read_text(pom_path) != new_pom:
            with open(pom_path, "w", encoding="utf-8", newline="") as f:
                f.write(new_pom)
        errors = check()
    if not errors:
        errors = check(True)
    if errors:
        result["casse"] = errors[:20]
        return done(f"montée {result['ancienne']} → {chosen['version']} non livrée : {len(errors)} erreur(s) de "
                    f"compilation ou de dry-run restante(s)")
    cucumber_tools._git(worktree, "add", "-A", "--", "pom.xml", "src/test/java")
    message = (f"Cucumber {client} : bibliothèque Cucumber {result['ancienne']} → {chosen['version']}\n\n"
               f"Cible {target['version']} ({target['source']} : {target['detail']}) ; {chosen['motif']}.\n"
               + "".join(f"- {c}\n" for c in result["corrections"])
               + (f"\nLancé-par: {cucumber_delivery.launched_by()}\n" if cucumber_delivery.launched_by() else ""))
    cucumber_tools._git(worktree, "commit", "-q", "-m", message)
    # Contournements TODO-VERSION que la nouvelle version rend inutiles : proposés, jamais retirés seuls
    ref = cucumber_versions.library_ref(cucumber_std_dir, chosen["version"]) if cucumber_std_dir else ""
    index = cucumber_versions._step_index(cucumber_versions.std_snapshot(cucumber_std_dir, ref)) if ref else {}
    markers = cucumber_versions.todo_markers(worktree)
    texts = {p: _read_text(os.path.join(worktree, *p.split("/"))) for p in {m["fichier"] for m in markers}}
    result["contournements"] = cucumber_library_upgrade.workaround_proposals(
        markers, texts, lambda step: bool(index) and bool(cucumber_versions._definition(step, index)))
    patch = os.path.join(cucumber_tools.WORKSPACE_DIR, f"{client}-cucumber-bibliotheque.patch")
    cucumber_tools.format_patch(worktree, f"{start}..HEAD", patch)
    if not profile.get("livraison_autonome"):
        return done(f"montée prête ({patch}) ; livraison autonome désactivée : patch à appliquer, runs à lancer")
    init_tags = profile.get("init_tags") or cucumber_verify.init_tags()
    delivered = autonomous_delivery(
        client, cucumber_tools.load_state(client), worktree, profile, None, repository, base, client_root, project,
        launch=launch, promote=promote, allow_equal=True, label=f"bibliothèque {chosen['version']}",
        init_run=init_launch or ((lambda: launch_full_run(client, profile, worktree, repository, base, client_root,
                                                          tags=init_tags)) if init_tags else None))
    result.update(livree=bool(delivered.get("promu")), runs=delivered.get("runs") or [],
                  casse=delivered.get("casse") or [])
    return done(delivered.get("motif") or "livraison non tentée")


def maybe_align_library(client: str, cucumber_repo_dir: str, base: str, cucumber_std_dir: str,
                        repository: str = "", client_root: str = "", project: str = "") -> dict:
    """Déclenchement à la détection : écart pom / cible, coche activée, pas déjà tenté pour ce couple de versions."""
    document = cucumber_profile.load_profile(client)
    profile = cucumber_profile.effective_profile(document)
    target = cucumber_library_upgrade.target_version(document)
    current = profile.get("library_version", "")
    tried = {(i.get("ancienne"), i.get("cible")) for i in cucumber_tools.load_state(client).get("bibliotheque") or []}
    if not cucumber_library_upgrade.enabled(profile) or not cucumber_library_upgrade.gap(current, target["version"]) \
            or (current, target["version"]) in tried:
        return {}
    print(f"[BIBLIOTHÈQUE] Écart détecté : pom {current}, version du client {target['version']} — montée lancée.")
    return align_library(client, cucumber_repo_dir, base, cucumber_std_dir, repository, client_root, project)


@contextlib.contextmanager
def java21_environment():
    """JDK 21 des compilations locales : CUCUMBER_JAVA21_HOME (JAVA_HOME et PATH), à défaut le JDK courant."""
    home = os.getenv("CUCUMBER_JAVA21_HOME", "").strip()
    if not home:
        yield
        return
    saved = {k: os.environ.get(k) for k in ("JAVA_HOME", "PATH")}
    os.environ["JAVA_HOME"] = home
    os.environ["PATH"] = os.path.join(home, "bin") + os.pathsep + (saved["PATH"] or "")
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def parse_environment(text: str) -> dict:
    """« composant_version=1.2;kis_version=26.16 » -> {"composant_version": "1.2", "kis_version": "26.16"}."""
    out = {}
    for part in (text or "").split(";"):
        key, sep, value = part.partition("=")
        if sep and key.strip():
            out[key.strip()] = value.strip()
    return out


def java21_dir(client: str) -> str:
    return os.path.join(cucumber_tools.cache_dir(client), "java21")


def java21_dry_run(build: str, dry_run_cmd: str, features: list) -> dict:
    """Dry-run strict de toutes les features : {ok, signature {id: steps}, erreurs, environnement}."""
    for old in cucumber_verify._report_files(build):
        os.remove(old)
    paths = ",".join(cucumber_checks.feature_dirs(features))
    code, output = cucumber_tools.run_maven(
        f'{dry_run_cmd} "-Dcucumber.features={paths}" -Dcucumber.execution.dry-run=true', build)
    errors = cucumber_tools.dry_run_errors(output)
    report = [r for path in cucumber_verify._report_files(build) for r in cucumber_verify._read_report(path)]
    if code != 0 or errors or not report:
        return {"ok": False, "signature": {}, "environnement": not errors,
                "erreurs": errors or [line.strip() for line in output.strip().splitlines()[-3:]]
                or ["aucun rapport de dry-run"]}
    return {"ok": True, "signature": cucumber_java21.dry_run_signature(report), "erreurs": [],
            "environnement": False}


def java21_local_checks(client: str, worktree: str, cucumber_std_dir: str, pom_before: str, pom_path: str) -> dict:
    """
    Compilation et dry-run en Java 21, avant (pom d'origine) puis après (pom migré) : {"erreur", "compilation",
    "dry_run"}. Une erreur de compilation n'est jamais corrigée : elle est rapportée pour décision humaine.
    """
    out = {"erreur": "", "compilation": [], "dry_run": {}}
    features = [p for p in cucumber_tools._git(worktree, "ls-files", "*.feature").stdout.splitlines() if p]
    compile_cmd = cucumber_tools.delivery_compile_cmd()
    with java21_environment():
        code, version_output = cucumber_tools.run_maven("mvn -v", worktree)
        jdk = cucumber_java21.jdk_version(version_output)
        if jdk < cucumber_java21.TARGET_JAVA:
            out["erreur"] = (f"compilation locale en Java 21 impossible : Maven tourne sur Java {jdk or '?'} — "
                             f"renseignez CUCUMBER_JAVA21_HOME (dossier d'un JDK 21, onglet Configuration)")
            return out
        build = cucumber_tools.build_dir(client, worktree, cucumber_std_dir)
        migrated = _read_text(pom_path)
        with open(pom_path, "w", encoding="utf-8", newline="") as f:
            f.write(pom_before)
        try:
            before_build = cucumber_tools.verify_build(build, compile_cmd)
            before = java21_dry_run(build, cucumber_tools.DEFAULT_DRY_RUN_CMD, features) if before_build["ok"] \
                else {"ok": False, "erreurs": before_build["erreurs"], "environnement": before_build["environnement"]}
        finally:
            with open(pom_path, "w", encoding="utf-8", newline="") as f:
                f.write(migrated)
        if not before["ok"]:
            out["erreur"] = ("le projet ne compile pas ou son dry-run échoue AVANT migration (pom d'origine) : "
                             "rien n'est comparable — " + "; ".join(before["erreurs"][:3]))
            return out
        after_build = cucumber_tools.verify_build(build, compile_cmd)
        if not after_build["ok"]:
            if after_build["environnement"]:
                out["erreur"] = "compilation Java 21 impossible (environnement Maven) : " + "; ".join(
                    after_build["erreurs"][:3])
            else:
                out["compilation"] = cucumber_java21.compile_findings(after_build["erreurs"])
                out["erreur"] = (f"{len(out['compilation'])} erreur(s) de compilation en Java 21 : non corrigées "
                                 f"dans le code des tests, décision humaine attendue (voir le rapport)")
            return out
        after = java21_dry_run(build, cucumber_tools.DEFAULT_DRY_RUN_CMD, features)
    if not after["ok"]:
        out["erreur"] = "dry-run strict en échec après migration : " + "; ".join(after["erreurs"][:3])
        return out
    out["dry_run"] = cucumber_java21.compare_dry_runs(before["signature"], after["signature"])
    if not out["dry_run"]["ok"]:
        out["erreur"] = ("dry-run différent avant / après migration : "
                         + "; ".join((out["dry_run"]["manquants"] + out["dry_run"]["ajoutes"]
                                      + out["dry_run"]["steps"])[:5]))
    return out


def java21_push(client: str, worktree: str, branch: str) -> str:
    """Branche de migration poussée sans forcer (garde d'écriture) ; '' si poussée ou déjà identique, sinon le motif."""
    cucumber_tools._git(worktree, "clean", "-fdq", "-e", "target", "-e", "**/target/")
    remote = cucumber_tools._git(worktree, "ls-remote", "origin", f"refs/heads/{branch}").stdout.split()
    if remote:
        cucumber_tools._git(worktree, "fetch", "-q", "origin", f"refs/heads/{branch}")
        same = cucumber_tools._git(worktree, "diff", "--quiet", "FETCH_HEAD", "HEAD").returncode == 0
        return "" if same else (f"la branche {branch} existe déjà sur le dépôt client avec un autre contenu : "
                                f"supprimez-la, ou choisissez une autre branche (profil « java21_branche »)")
    refused = cucumber_delivery.check_push(worktree, branch, client, decision=True)
    if refused:
        return f"push refusé par la garde d'écriture : {refused}"
    push = cucumber_tools._git(worktree, "push", "origin", f"HEAD:refs/heads/{branch}")
    if push.returncode != 0:
        return f"push de {branch} refusé : {' '.join((push.stderr.strip().splitlines() or ['?'])[-1].split())[:200]}"
    cucumber_delivery.log_event(client, "push", branche=branch, commit=cucumber_tools.rev_parse(worktree, "HEAD"),
                                message="migration Java 21 (pom.xml seul)")
    return ""


def java21_run(client: str, worktree: str, profile: dict, branch: str, values: dict, roles: dict,
               repository: str = "", tags: str = None, extra_arguments: str = "") -> dict:
    """Run Jenkins de la comparaison (branche, environnement imposé), importé et analysé ; {"erreur"} sinon."""
    run = cucumber_run.launch(client, worktree, profile, profile.get("tag_client", "") if tags is None else tags,
                              repository=repository, push=False, branch=branch,
                              overrides=cucumber_java21.overrides(values, roles), extra_arguments=extra_arguments)
    print(f"[JAVA 21] {'✅' if run['ok'] else '⛔'} {run['message']}" + (f" — {run['build']}" if run["build"] else ""))
    if not run["ok"]:
        return {"erreur": run["message"] or "run non lancé", "build": run.get("build", "")}
    if tags == cucumber_java21.ESSAI_TAG:
        return {"build": run["build"],
                "console": jenkins_tools.build_bytes(run["build"], "consoleText").decode("utf-8", "replace")}
    imported = cucumber_import.import_files(client, cucumber_import.build_files(run["build"]), run["build"])
    if not imported["numero"]:
        return {"erreur": "build sans console ni rapport importable", "build": run["build"]}
    analysis = cucumber_import.analyse(client, imported["numero"], cucumber_tools.load_state(client), worktree)
    analysis["build_url"] = run["build"]
    return analysis


def java21_reference(client: str, branch: str, avant: dict, roles: dict) -> dict:
    """Run AVANT réutilisable (run complet vert récent, même branche, même environnement) ; {} sinon."""
    entries = sorted(cucumber_import.load_index(client).get("imports") or [], key=lambda e: -e["numero"])[:20]
    items = [{"entry": e, "analyse": cucumber_import.load_analysis(client, e["numero"])} for e in entries]
    found = cucumber_java21.reference_import(
        items, branch, avant, roles, lambda e: jenkins_tools.build_parameters(e.get("url", "")) if e.get("url")
        else {}, cucumber_java21.reference_days())
    if found:
        entry = next(e for e in entries if e["numero"] == found.get("numero"))
        found = {**found, "build_url": entry.get("url", "")}
    return found


def run_java21_migration(client: str, cucumber_repo_dir: str, target: str, cucumber_std_dir: str,
                         repository: str = "", project: str = "", avant: dict = None, apres: dict = None,
                         steps: dict = None) -> dict:
    """
    Migration Java 21 et contrôle de non-régression (cucumber_java21, docstring du module). `target` : branche lue
    par le job ; `avant` / `apres` : {composant_version, kis_version} confirmés par l'utilisateur. `steps` :
    étapes remplaçables (tests) — "prepare", "local", "push", "run", "reference", "pull_request". La branche de
    migration n'est jamais fusionnée : sans régression, une PR est proposée pour validation humaine.
    Renvoie le résultat (aussi dans etat.json « java21 », .tmp/cucumber/<client>/java21/java21.md).
    """
    steps = steps or {}
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    branch = (profile.get("java21_branche") or cucumber_java21.DEFAULT_BRANCH).strip()
    avant, apres = avant or {}, apres or {}
    data = {"date": datetime.now().isoformat(timespec="seconds"), "branche": branch, "cible": target, "motif": "",
            "verdict": {}, "lignes": [], "changements": [], "compilation": [], "dry_run": {}, "pr": "",
            "avant": avant, "apres": apres, "outillage": "non vérifié",
            "avant_libelle": ", ".join(f"{k} {v}" for k, v in avant.items()),
            "apres_libelle": ", ".join(f"{k} {v}" for k, v in apres.items())}

    def finish(motif: str = "") -> dict:
        data["motif"] = motif or data["motif"]
        report = cucumber_java21.report_markdown(client, data)
        os.makedirs(java21_dir(client), exist_ok=True)
        with open(os.path.join(java21_dir(client), cucumber_java21.REPORT_FILE), "w", encoding="utf-8") as f:
            f.write(report)
        # A_REVOIR.md de l'espace de l'agent (jamais la branche de migration : son diff ne touche que pom.xml)
        agent_worktree = cucumber_tools.worktree_dir(client)
        if os.path.isdir(agent_worktree):
            path = os.path.join(agent_worktree, cucumber_a_revoir.A_REVOIR_FILE)
            with open(path, "w", encoding="utf-8") as f:
                f.write(cucumber_java21.a_revoir_section(_read_text(path), report))
        share_knowledge(report, project or client.upper(), "migration-java21", f"Migration Java 21 de {client}",
                        client=client)
        state = cucumber_tools.load_state(client)
        state.setdefault("java21", []).append({k: v for k, v in data.items() if k not in ("lignes", "diff_pom")}
                                              | {"ecarts": (data["verdict"] or {}).get("ecarts")})
        cucumber_tools.save_state(client, state)
        print(f"[JAVA 21] {'⛔ ' + data['motif'] if data['motif'] and not data['verdict'] else data['verdict'].get('libelle', '')}")
        print(f"[JAVA 21] Rapport : {os.path.join(java21_dir(client), cucumber_java21.REPORT_FILE)}")
        return data

    # 2. Préalables : job, rôles et environnements confirmés
    job = cucumber_run.run_job(profile)
    if not jenkins_tools.jenkins_configured() or not job:
        return finish("Jenkins ou job du client non configuré (JENKINS_URL, « job Jenkins » du profil client)")
    job_info = steps["prepare"]() if "prepare" in steps else cucumber_job.prepare(job, profile)
    roles = job_info.get("roles") or {}
    errors = job_info.get("erreurs", []) + cucumber_java21.environment_errors(avant, apres, roles)
    if errors:
        return finish(" ; ".join(errors))
    # Branche lue par le job pour ce client : celle de son dernier build, à défaut la branche d'intégration
    if "prepare" not in steps and roles.get("branche"):
        reference = cucumber_job.reference_parameters(
            job, repository or f"{cucumber_tools.java_package_segment(client)}-cucumber", job_info["definitions"],
            agent_branch=profile.get("verify_branch", ""))
        read_branch = ((reference or {}).get("parametres") or {}).get(roles["branche"], "").strip()
        if read_branch and read_branch != target:
            print(f"[JAVA 21] Branche lue par le job pour {client} (build n° {reference['numero']}) : {read_branch}.")
            target = data["cible"] = read_branch
    # 1. Migration du pom sur la branche dédiée, créée depuis la branche lue par le job
    cucumber_tools._git(cucumber_repo_dir, "fetch", "-q", "origin", "--prune")
    start = cucumber_tools.base_ref(cucumber_repo_dir, target)
    if not start:
        return finish(f"branche {target} lue par le job introuvable dans le dépôt client")
    worktree = cucumber_tools.add_worktree(cucumber_repo_dir, os.path.join(java21_dir(client), "worktree"),
                                           f"cucumber_{client}_java21", start, reset=True)
    pom_path = os.path.join(worktree, "pom.xml")
    if not os.path.exists(pom_path):
        return finish("le dépôt client n'a pas de pom.xml (exécuté en surcouche du Standard) : la migration "
                      "concerne le Cucumber Standard, hors périmètre de ce contrôle")
    pom_before = _read_text(pom_path)
    migrated = cucumber_java21.migrate_pom(pom_before)
    if migrated["erreur"]:
        return finish(migrated["erreur"])
    data["changements"] = migrated["changements"]
    run_branch = branch
    if migrated["changements"]:
        with open(pom_path, "w", encoding="utf-8", newline="") as f:
            f.write(migrated["pom"])
        cucumber_tools._git(worktree, "add", "--", "pom.xml")
        cucumber_tools._git(worktree, "commit", "-q", "-m",
                            f"Cucumber {client} : migration Java 21 (pom.xml seul)\n\n"
                            + "".join(f"- {c['element']} : {c['avant']} -> {c['apres']} ({c['raison']})\n"
                                      for c in migrated["changements"]))
    else:
        print(f"[JAVA 21] pom.xml déjà en Java {cucumber_java21.java_version(pom_before)} : aucune branche de "
              f"migration, les runs APRÈS lisent {target}.")
        run_branch = target
    changed = [p for p in cucumber_tools._git(worktree, "diff", "--name-only", start, "HEAD").stdout.splitlines() if p]
    data["diff_pom"] = cucumber_tools._git(worktree, "diff", start, "HEAD", "--", "pom.xml").stdout[:6000]
    git_pom = lambda ref: cucumber_tools._git(worktree, "show", f"{ref}:pom.xml").stdout  # noqa: E731
    refused = cucumber_java21.branch_errors(changed, git_pom(start), git_pom("HEAD"))
    if refused:
        return finish("contrôle de la branche : " + " ; ".join(refused))
    if migrated["changements"]:
        local = steps["local"](worktree) if "local" in steps else java21_local_checks(
            client, worktree, cucumber_std_dir, pom_before, pom_path)
        data["compilation"], data["dry_run"] = local.get("compilation") or [], local.get("dry_run") or {}
        if local.get("erreur"):
            return finish(local["erreur"])
        # Contrôle refait juste avant le push : rien d'autre que le pom n'a pu entrer dans la branche
        changed = [p for p in cucumber_tools._git(worktree, "diff", "--name-only", start, "HEAD").stdout.splitlines()
                   if p]
        refused = cucumber_java21.branch_errors(changed, git_pom(start), git_pom("HEAD"))
        if refused:
            return finish("contrôle de la branche avant push : " + " ; ".join(refused))
        pushed =steps["push"](worktree, branch) if "push" in steps else java21_push(client, worktree, branch)
        if pushed:
            return finish(pushed)
    run = steps.get("run") or (lambda branch_, values, tags=None, extra="": java21_run(
        client, worktree, profile, branch_, values, roles, repository, tags, extra))
    # 2. Outillage du job : version de javac lue dans la console d'un essai (aucun scénario sélectionné)
    essai = run(run_branch, apres, cucumber_java21.ESSAI_TAG)
    tool = cucumber_java21.toolchain(essai.get("console", ""))
    data["outillage"] = (f"Java {tool['version']} ({tool['preuve']})" if tool["version"] else tool["preuve"]
                         or "version illisible") + (f" — essai {essai.get('build')}" if essai.get("build") else "")
    if essai.get("erreur") and not essai.get("console"):
        return finish(f"essai de compilation sur Jenkins non abouti : {essai['erreur']}")
    if tool["ok"] is False:
        return finish(f"l'outillage du job ne compile pas en Java 21 ({data['outillage']}) : faites installer un "
                      f"JDK 21 sur l'agent Jenkins")
    if tool["ok"] is None:
        return finish("version de javac illisible dans la console de l'essai : faites afficher la version de Java "
                      "par le job (mvn -V ou java -version) avant de relancer")
    # 3. Runs de comparaison : AVANT (référence récente réutilisée, sinon relancé), APRÈS, relance des écarts
    reference = steps["reference"](target, avant, roles) if "reference" in steps else java21_reference(
        client, target, avant, roles)
    before = reference or run(target, avant)
    data["avant_reutilise"] = bool(reference)
    data["build_avant"] = before.get("build_url") or before.get("build", "")
    if before.get("erreur") or before.get("non_analyse") or not before.get("resultats"):
        return finish(f"run AVANT inexploitable : {before.get('erreur') or before.get('non_analyse') or 'aucun résultat'}")
    after = run(run_branch, apres)
    data["build_apres"] = after.get("build_url") or after.get("build", "")
    if after.get("erreur") or after.get("non_analyse") or not after.get("resultats"):
        return finish(f"run APRÈS inexploitable : {after.get('erreur') or after.get('non_analyse') or 'aucun résultat'}")
    rows = cucumber_java21.compare_results(before["resultats"], after["resultats"])
    differing = cucumber_java21.to_rerun(rows)
    rerun = {}
    if differing:
        print(f"[JAVA 21] {len(differing)} scénario(s) au résultat différent : relance unique en APRÈS.")
        selection = cucumber_java21.rerun_selection(
            differing, lambda rel: _read_text(os.path.join(worktree, *rel.split("/"))))
        again = run(run_branch, apres, None, selection)
        data["build_relance"] = again.get("build_url") or again.get("build", "")
        rerun = {i: r for i, r in (again.get("resultats") or {}).items() if i in set(differing)}
        rows = cucumber_java21.compare_results(before["resultats"], after["resultats"], rerun)
    for row in rows:
        if row["categorie"] in ("nouvel_echec", "instable"):
            row["classement"] = cucumber_java21.classify_failure(row)
    data["lignes"] = rows
    data["contextes"] = {r["id"]: cucumber_java21.scenario_context(
        _read_text(os.path.join(worktree, *r["id"].split("::", 1)[0].split("/"))), r["id"].split("::", 1)[1])
        for r in rows if r["categorie"] != "identique"}
    data["durees"] = cucumber_java21.compare_durations(
        (before.get("durees") or {}).get("par_scenario") or {}, (after.get("durees") or {}).get("par_scenario") or {})
    data["verdict"] = cucumber_java21.verdict(rows)
    # 5. Livraison : jamais de fusion ; sans régression, PR proposée vers la branche lue par le job
    if not data["verdict"]["regression"] and run_branch != target:
        project_key, repo_slug = cucumber_java21.repo_coordinates(cucumber_delivery.push_url(worktree))
        payload = cucumber_java21.pull_request_payload(project_key, repo_slug, branch, target, client,
                                                       cucumber_java21.report_markdown(client, data))
        try:
            data["pr"] = steps["pull_request"](payload) if "pull_request" in steps else \
                bitbucket_rest.create_pull_request(project_key, repo_slug, payload)
            cucumber_delivery.log_event(client, "pr_migration_java21", branche=branch, cible=target, pr=data["pr"])
        except Exception as e:  # noqa: BLE001 - PR non créée : la branche reste à proposer à la main
            data["pr"] = f"non créée ({e}) : proposez la branche {branch} vers {target} à la main"
    return finish()


def simple_record(client: str, step: str, status: str, result: str, detail: dict = None) -> dict:
    """Résultat d'une étape de l'onglet « Cucumber » simplifié, affiché et gardé dans etat.json."""
    state = cucumber_tools.load_state(client)
    entry = cucumber_simple.record_step(state, step, status, result, detail)
    cucumber_tools.save_state(client, state)
    print(f"[ÉTAPE {step.upper()}] {cucumber_simple.STATES[status]} — {result}")
    return entry


def run_simple_depot(client: str, client_repo_arg: str, client_root: str, action: str, base_branch: str,
                     helpers: dict = None) -> int:
    """
    Étape 2 (cucumber_repo_setup) : `action` « verifier » (constat et plan), « creer » (dépôt absent : droits,
    création, contenu minimal sur la branche de la version), « branche » (branche de la version créée depuis
    `base_branch`), « aligner » (bibliothèque et runner, diff validé par l'utilisateur). OK quand mvn
    test-compile passe. `helpers` (tests) : "call" (HTTP Bitbucket), "versions", "compile", "clone_url".
    """
    h = helpers or {}
    call = h.get("call")
    project = bitbucket_std.project_key(client_repo_arg)
    slug = f"{client}-cucumber"
    deduction = client_version.saved(client).get("deduction") or {}
    branch = cucumber_repo_setup.version_branch(deduction.get("version_client", ""))
    target = (deduction.get("standard") or {}).get("version", "")
    base_branch = base_branch or "integration"
    if not project:
        simple_record(client, "depot", "echec", "Projet Bitbucket du client illisible : renseignez son adresse "
                                                "(…/projects/<CLÉ>) à l'étape 1.")
        return 1
    if not (branch and target):
        simple_record(client, "depot", "echec", "Version du client ou du Standard non déterminée : terminez l'étape 1.")
        return 1
    available = h["versions"]() if "versions" in h else cucumber_library_upgrade.available_versions()
    chosen = cucumber_library_upgrade.choose_version(available.get("versions") or [], target)
    if not chosen["version"]:
        simple_record(client, "depot", "echec", f"Aucune bibliothèque Cucumber publiée pour le Standard {target} : "
                                                f"{available.get('erreur') or chosen['motif']}.")
        return 1
    library = chosen["version"]
    disabled = cucumber_verify.a_revoir_tag()
    detail = {"projet": project, "depot": slug, "branche": branch, "bibliotheque": library,
              "choix_bibliotheque": chosen["motif"]}
    try:
        exists = cucumber_repo_setup.repo_exists(project, slug, call)
    except cucumber_repo_setup.RepoError as e:
        simple_record(client, "depot", "echec", f"Bitbucket : {e}.", detail)
        return 1
    local = os.path.join(client_root, slug)
    url = h.get("clone_url") or f"{os.getenv('BITBUCKET_URL', '').rstrip('/')}/scm/{project.lower()}/{slug}.git"
    auth = _git_auth_args()
    # Écritures (création, branche, pushes) : jeton distinct, contrôlé avant toute action qui écrit
    write_auth = [] if "call" in h else _git_auth_args(write=True)
    pushed = []

    def writable() -> bool:
        missing = "" if "call" in h else cucumber_repo_setup.write_token_missing(slug)
        if missing:
            simple_record(client, "depot", "echec", missing[0].upper() + missing[1:] + ".", detail)
        return not missing

    def compile_check(worktree: str) -> int:
        result = h["compile"](worktree) if "compile" in h else cucumber_tools.verify_build(
            worktree, cucumber_tools.delivery_compile_cmd())
        head = cucumber_tools._git(worktree, "rev-parse", "HEAD").stdout.strip()
        detail["commit"] = (f"{head[:10]} poussé sur {', '.join(pushed)}" if pushed else
                            f"{head[:10]} (tête de {branch}, rien à pousser)") if head else ""
        detail["compilation"] = "réussie (mvn test-compile)" if result["ok"] else "en échec" + (
            " (environnement Maven)" if result.get("environnement") else "")
        if result["ok"]:
            simple_record(client, "depot", "ok", f"Dépôt {slug}, branche {branch} : compilation réussie "
                                                 f"(bibliothèque {library}).", detail)
            return 0
        simple_record(client, "depot", "echec", f"Dépôt {slug}, branche {branch} : la compilation échoue"
                      + (" (environnement Maven)" if result.get("environnement") else "") + ".",
                      {**detail, "erreurs": result["erreurs"][:20]})
        return 1

    def push(worktree: str, to: str = "") -> str:
        to = to or branch
        refused = cucumber_delivery.check_push(worktree, to, client, decision=True)
        if refused:
            return f"push refusé par la garde d'écriture : {refused}"
        done = subprocess.run(["git", *write_auth, "-C", worktree, "push", "origin", f"HEAD:refs/heads/{to}"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        if done.returncode == 0:
            pushed.append(to)
            return ""
        return f"push refusé : {(done.stderr.strip().splitlines() or ['?'])[-1][:200]}"

    if not exists:
        try:
            allowed = cucumber_repo_setup.can_create(project, call)
        except cucumber_repo_setup.RepoError as e:
            simple_record(client, "depot", "echec", f"Droits du compte illisibles : {e}.", detail)
            return 1
        if not allowed:
            simple_record(client, "depot", "echec", f"Le dépôt {slug} n'existe pas et le compte du jeton Bitbucket n'a "
                          f"pas le droit d'en créer dans le projet {project} : demandez ce droit, ou faites créer le "
                          f"dépôt, puis revérifiez.", detail)
            return 1
        if action != "creer":
            simple_record(client, "depot", "a_faire", f"Le dépôt {slug} n'existe pas : il sera créé dans le projet "
                          f"{project}, branche {branch}, bibliothèque {library}.", {**detail, "plan": {"action": "creer"}})
            return 0
        if not writable():
            return 1
        try:
            url = cucumber_repo_setup.create_repo(project, slug, call) or url
        except cucumber_repo_setup.RepoError as e:
            simple_record(client, "depot", "echec", f"Création refusée : {e}.", detail)
            return 1
        cucumber_delivery.log_event(client, "creation_depot", depot=f"{project}/{slug}", branche=branch)
        os.makedirs(local, exist_ok=True)
        cucumber_tools._git(local, "init", "-q", "-b", branch)
        cucumber_tools._git(local, "remote", "add", "origin", url)
        for rel, text in cucumber_repo_setup.scaffold_files(client, library, disabled).items():
            path = os.path.join(local, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        cucumber_delivery.apply_identity()
        cucumber_tools._git(local, "add", "-A")
        cucumber_tools._git(local, "commit", "-q", "-m", f"Cucumber {client} : contenu minimal du dépôt (bibliothèque "
                                                         f"{library}, version client {deduction.get('version_client')})")
        cucumber_delivery.register_repo(client, local)
        # Branche de la version et branche d'intégration sur le même commit
        refused = push(local) or push(local, base_branch)
        if refused:
            simple_record(client, "depot", "echec", f"Dépôt {slug} créé, mais {refused}.", detail)
            return 1
        return compile_check(local)
    # Dépôt présent : clone ou mise à jour, branche de la version, alignement, compilation
    if not os.path.isdir(os.path.join(local, ".git")):
        done = subprocess.run(["git", *auth, "clone", "-q", url, local], capture_output=True, text=True)
        if done.returncode != 0:
            simple_record(client, "depot", "echec", f"Clone de {slug} impossible.", {**detail, "erreur": done.stderr[-300:]})
            return 1
    subprocess.run(["git", *auth, "-C", local, "fetch", "-q", "origin", "--prune"], capture_output=True)
    cucumber_delivery.register_repo(client, local)
    # Convention de nommage déjà présente dans le dépôt (ex. « 1.3 » créée à la main) : jamais deux branches
    remote_branches = [r.split("/", 1)[1] for r in cucumber_tools._git(
        local, "for-each-ref", "--format=%(refname:lstrip=2)", "refs/remotes/origin").stdout.split()
        if "/" in r and not r.endswith("/HEAD")]
    branch = detail["branche"] = cucumber_repo_setup.version_branch(deduction.get("version_client", ""),
                                                                    remote_branches)
    has_branch = cucumber_tools._git(local, "rev-parse", "--verify", "-q", f"origin/{branch}").returncode == 0
    if not has_branch:
        start = cucumber_tools.base_ref(local, base_branch)
        if not start:
            simple_record(client, "depot", "echec", f"Branche d'intégration {base_branch} introuvable dans {slug}.", detail)
            return 1
        if action != "branche":
            simple_record(client, "depot", "a_faire", f"La branche {branch} n'existe pas dans {slug} : elle sera créée "
                          f"depuis {base_branch}.", {**detail, "plan": {"action": "branche"}})
            return 0
        if not writable():
            return 1
        done = subprocess.run(["git", *write_auth, "-C", local, "push", "origin", f"{start}:refs/heads/{branch}"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        if done.returncode != 0:
            simple_record(client, "depot", "echec", f"Création de la branche {branch} refusée.",
                          {**detail, "erreur": done.stderr[-300:]})
            return 1
        cucumber_delivery.log_event(client, "creation_branche", branche=branch, depuis=base_branch)
        pushed.append(f"{branch} (créée depuis {base_branch})")
        subprocess.run(["git", *auth, "-C", local, "fetch", "-q", "origin"], capture_output=True)
    worktree = cucumber_tools.add_worktree(local, os.path.join(cucumber_tools.cache_dir(client), "worktree_version"),
                                           f"cucumber_{client}_version", f"origin/{branch}", reset=True)
    runners = [p for p in cucumber_tools._git(worktree, "ls-files", "*Runner*.java", "*RunnerTest*.java").stdout.splitlines() if p]
    files = {"pom.xml": _read_text(os.path.join(worktree, "pom.xml"))}
    files.update({p: _read_text(os.path.join(worktree, *p.split("/"))) for p in runners[:1]})
    plan = cucumber_repo_setup.align_plan(files, library, disabled, client)
    if plan["files"]:
        if action != "aligner":
            simple_record(client, "depot", "a_faire", f"Dépôt {slug}, branche {branch} : à aligner ("
                          + " ; ".join(plan["motifs"]) + "). Relisez le diff puis validez.",
                          {**detail, "plan": {"action": "aligner", "diff": plan["diff"]}})
            return 0
        if not writable():
            return 1
        for rel, text in plan["files"].items():
            path = os.path.join(worktree, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text)
        cucumber_delivery.apply_identity()
        cucumber_tools._git(worktree, "add", "--", *plan["files"])
        cucumber_tools._git(worktree, "commit", "-q", "-m", f"Cucumber {client} : alignement validé — "
                            + " ; ".join(plan["motifs"]))
        refused = push(worktree)
        if refused:
            simple_record(client, "depot", "echec", f"Alignement non livré : {refused}.", detail)
            return 1
    elif plan["motifs"]:
        detail["remarques"] = plan["motifs"]
    return compile_check(worktree)


def simple_clear_decision(client_root: str, std_root, version: str, tested: list) -> dict:
    """
    Étape 4 : clear décidé d'après les routes du code de l'application du client à sa version (bundle.list à la
    référence de la version choisie, contribs importées et classes REST de clear lues dans le Standard à sa version).
    """
    failed = {"mode": "", "routes": [], "preuves": [], "motif": ""}
    bundles = []
    for name, repo in cucumber_tools.git_repos(client_root).items():
        if "cucumber" in name.lower():
            continue
        ref = cucumber_tools.client_ref(repo)
        if not ref:
            continue
        for path in cucumber_tools._git(repo, "ls-tree", "-r", "--name-only", ref).stdout.splitlines():
            if path.endswith("bundle.list") and "/test/" not in path:
                bundles.append((f"{name}@{ref.rsplit('/', 1)[-1]} {path}",
                                cucumber_tools._git(repo, "show", f"{ref}:{path}").stdout))
    if not bundles:
        return {**failed, "erreur": "aucun bundle.list lisible dans l'application du client à sa version"}
    std = bitbucket_std.standard_source(std_root)
    candidates = cucumber_jobs._std_candidates(version)
    try:
        deployed = cucumber_simple_init.deployed_clears(
            bundles, lambda artifact: cucumber_jobs._contrib_bundle(std, artifact, candidates))
        repos = (list(dict.fromkeys(r for r, _ in std.search(cucumber_simple_init.CLEAR_PREFIX)))
                 if hasattr(std, "search") else std.repos())
        sources = {module: [] for module in deployed}
        for repo in repos:
            ref = std.ref(repo, candidates)
            for path in (std.files(repo, ref) if ref else []):
                if path.endswith(".java") and "/clear/" in path and "/test/" not in path:
                    for module in [m for m in sources if f"/{m}/" in path]:
                        sources[module].append(std.show(repo, ref, path))
    except bitbucket_std.BitbucketUnavailable as e:
        return {**failed, "erreur": f"Standard illisible : {e}"}
    return cucumber_simple_init.decide_clear(deployed, cucumber_simple_init.clear_routes(sources), tested)


def _module_of_init(rel: str, text: str, codes) -> str:
    """Module d'une feature d'init du client : dossier 01-Contexte/<MOD>/, à défaut tag @INIT_<CLIENT>_<MOD>."""
    folder = re.search(r"/01-Contexte/([A-Za-z]+)/", rel)
    if folder and folder.group(1).upper() in codes:
        return folder.group(1).upper()
    tags = {t.upper() for line in text.splitlines() if line.lstrip().startswith("@") for t in line.split()}
    return next((c for c in sorted(codes) if any(t.startswith("@INIT_") and t.endswith(f"_{c}") for t in tags)), "")


def _std_init_usable(texts: dict, decision: dict, profile: dict, excluded: set, snapshots: tuple) -> str:
    """
    '' si l'init du Standard d'un module convient TELLE QUELLE au client (aucune copie) : purge du Standard
    (clear « full/all » déployé), aucun step d'un module exclu, aucun step absent de la bibliothèque du client. Sinon
    la raison pour laquelle une init du client est nécessaire.
    """
    if decision.get("mode") != "standard":
        return f"clear propre au client ({', '.join(decision.get('routes') or [])}) au lieu de la purge du Standard"
    for text in texts.values():
        if cucumber_modules.strip_excluded_steps(text, profile, excluded)[1]:
            return f"steps d'un module exclu ({', '.join(sorted(excluded))}) à retirer"
        if snapshots[0] and cucumber_init.mark_version_gaps(text, *snapshots)[1]:
            return "steps absents de la bibliothèque Cucumber du client"
    return ""


def copied_init_plan(client: str, worktree: str, plan: dict) -> dict:
    """
    Plan de l'étape 4 en configuration copiée : chaque feature d'init (copie du Standard, init existante,
    compléments) réduite aux steps sans effet destructeur (cucumber_copied_config.copied_feature) ; aucun fichier de
    données copié, aucune init du Standard lancée telle quelle (elle purge).
    """
    changes = {}
    available = copied_connection_checker(client)
    for rel, text in {**plan.get("present", {}), **plan.get("complements", {}), **plan.get("changes", {})}.items():
        if not rel.endswith(".feature"):
            changes[rel] = text
            continue
        reduced, removed = cucumber_copied_config.copied_feature(text, client, available)
        # Init déjà réduite et poussée : seuls les steps de branchement sur l'environnement de test sont réactivés
        restored = cucumber_copied_config.restored_connections(text, reduced)
        if (removed or restored) and _read_text(os.path.join(worktree, *rel.split("/"))) != reduced:
            changes[rel] = reduced
            reason = f"{removed} step(s) commenté(s) (configuration copiée : aucune purge ni initialisation)" \
                if removed else ""
            if restored:
                reason += ("" if not reason else " ; ") + (f"{restored} step(s) de branchement sur l'environnement "
                                                           f"de test réactivé(s)")
            plan.setdefault("reasons", []).append(f"{rel.rsplit('/', 1)[-1]} : {reason}")
        elif rel in plan.get("changes", {}):
            changes[rel] = reduced
    plan["changes"] = changes
    plan["binaries"] = {}
    plan["standard"] = {}
    plan.setdefault("remarks", []).append("configuration copiée : désactivations de jobs, branchement sur les "
                                          "services de test (colisage, transport, partenaires) et contrôles en "
                                          "lecture seule seulement ; codes de référence lus dans la copie")
    # Branchements de la copie vers les services externes du client (relevés à l'étape 3) : à neutraliser par l'init
    reference = cucumber_copied_config.reference(
        cucumber_profile.effective_profile(cucumber_profile.load_profile(client)))
    for line in cucumber_copied_config.connections_lines(reference.get("branchements") or []):
        plan["remarks"].append(f"branchement externe de la copie à neutraliser : {line}")
    return plan


def _simple_init_plan(client: str, worktree: str, cucumber_std_dir: str, version: str, tested: list,
                      excluded: set, profile: dict, decision: dict, force_copy=(), version_ref: str = "",
                      std_files=None, copy_files=(), studio_modules=()) -> dict:
    """
    Plan de l'étape 4 sur le worktree de l'agent (branche de la version + ses commits) : {"present" {rel: texte} des
    inits des modules testés, "complements" {rel: texte} (99-Complements-initialisation*, à part), "standard"
    {module: {tags, textes}} (init du Standard utilisée telle quelle, sans copie), "changes" {rel: texte},
    "binaries" {rel: source}, "reasons", "remarks", "gaps"}. `force_copy` : modules dont l'init du Standard ne peut
    pas être lancée par le job (copie adaptée à la place). `version_ref` : branche de la version (origin/<v>) ; une
    init écrite par l'agent (absente de cette branche) est régénérée, ses fichiers devenus inutiles retirés
    (« deletions »). `std_files()` : step du projet qui charge les fichiers de données du Standard ({"chemin",
    "texte"} ou {"erreur"}) : la copie adaptée n'embarque alors AUCUN fichier de données ; `copy_files` : modules
    dont les fichiers du Standard sont illisibles à l'exécution (copiés, comme avant). `studio_modules` : modules
    dont l'init reçoit les composants Studio et la configuration du client (cucumber_init_studio) : l'init du
    Standard ne peut pas y être lancée telle quelle.
    """
    library = cucumber_checks.library_version(worktree)
    std = cucumber_init.std_init_files(cucumber_std_dir) if cucumber_std_dir else {}
    added = set(cucumber_tools._git(worktree, "diff", "--name-only", "--diff-filter=A", version_ref, "HEAD", "--")
                .stdout.splitlines()) if version_ref else set()
    present, complements, owned = {}, {}, {}
    for feature in cucumber_init_data.client_init(worktree, client)["features"]:
        text = _read_text(os.path.join(worktree, *feature["chemin"].split("/")))
        if _module_of_init(feature["chemin"], text, set(tested) | set(excluded)) in tested:
            if cucumber_init_fix.is_complements(feature["chemin"]):
                complements[feature["chemin"]] = text
            elif feature["chemin"] in added:
                owned[feature["chemin"]] = text            # init de l'agent, pas encore sur la branche de la version
            else:
                present[feature["chemin"]] = text
    modules_present = {_module_of_init(rel, text, set(tested)) for rel, text in present.items()}
    deletions = []
    std_step = {}
    standard = {}
    tag = profile.get("tag_client", "")
    std_texts = {m: {cucumber_init.client_path(r, client): cucumber_simple_init.client_feature(
        _read_text(os.path.join(cucumber_std_dir, *r.split("/"))), m, client, decision, tag)
        for r in std.get(m, []) if r.endswith(".feature")} for m in tested}
    changes, binaries, reasons, remarks, gaps = {}, {}, [], [], []
    snapshots = cucumber_init._library_snapshots(cucumber_std_dir, library) if cucumber_std_dir else (None, None, "")
    for module in tested:
        if module not in modules_present:
            if not std.get(module):
                remarks.append(f"{module} : aucune init dans le Cucumber Standard {version}")
                continue
            raw = {rel: _read_text(os.path.join(cucumber_std_dir, *rel.split("/")))
                   for rel in std[module] if rel.endswith(".feature")}
            why = ("le job n'exécute pas l'init du Standard (aucun scénario au dernier run)" if module in force_copy
                   else _std_init_usable(raw, decision, profile, excluded, snapshots)
                   or ("processus Studio et configuration du client à importer" if module in studio_modules else ""))
            segment = cucumber_tools.java_package_segment(client)
            folders = tuple(f"{cucumber_init.RESOURCES_DIR}/{kind}/{segment}/{cucumber_init.INIT_DIR}/{module}/"
                            for kind in ("features", "files"))
            if not why:
                # L'init du Standard suffit : lancée telle quelle, aucune copie dans le dépôt du client (une copie
                # écrite plus tôt par l'agent est retirée)
                standard[module] = {"tags": cucumber_simple_init.init_tags(raw, excluded), "textes": raw}
                remarks.append(f"{module} : init du Standard {version} utilisée telle quelle "
                               f"({standard[module]['tags']}) — aucune copie dans le dépôt du client")
                stale = sorted(p for p in added if p.startswith(folders) and not cucumber_init_fix.is_complements(p))
                if stale:
                    deletions += stale
                    reasons.append(f"init {module} : copie écrite par l'agent retirée ({len(stale)} fichier(s)), "
                                   f"init du Standard utilisée telle quelle")
                continue
            # Init absente et Standard insuffisant : celle du Standard adaptée (écarts du client seulement) ; ses
            # fichiers de données sont lus dans le Standard par un step du projet, sinon copiés
            if module not in copy_files and std_files is not None and not std_step:
                std_step.update(std_files())
            use_std = module not in copy_files and bool(std_step.get("texte"))
            if module not in copy_files and std_step.get("erreur"):
                remarks.append(f"{module} : fichiers de données copiés (step des fichiers du Standard non écrit : "
                               f"{std_step['erreur'][:200]})")
            elif module in copy_files:
                remarks.append(f"{module} : fichiers de données copiés (ceux du Standard sont illisibles à "
                               f"l'exécution, dernier run)")
            wanted = set()
            for rel in std[module]:
                target = cucumber_init.client_path(rel, client)
                if rel.endswith(".feature"):
                    text, _ = cucumber_modules.strip_excluded_steps(std_texts[module][target], profile, excluded)
                    if snapshots[0]:
                        text, notes = cucumber_init.mark_version_gaps(text, *snapshots)
                        remarks += [f"{target.rsplit('/', 2)[-2]} : {n}" for n in notes]
                    if use_std:
                        text = cucumber_simple_init.use_standard_files(text, module)
                    wanted.add(target)
                    if _read_text(os.path.join(worktree, *target.split("/"))) != text:
                        changes[target] = text
                elif not use_std:
                    wanted.add(target)
                    if not os.path.exists(os.path.join(worktree, *target.split("/"))):
                        binaries[target] = os.path.join(cucumber_std_dir, *rel.split("/"))
            if use_std and _read_text(os.path.join(worktree, *std_step["chemin"].split("/"))) != std_step["texte"]:
                changes[std_step["chemin"]] = std_step["texte"]
            # Fichiers de l'init écrits par l'agent et devenus inutiles (copies des données du Standard) : retirés
            stale = sorted(p for p in added if p.startswith(folders) and p not in wanted
                           and not cucumber_init_fix.is_complements(p))
            deletions += stale
            if changes or binaries or stale:
                state_label = "de l'agent régénérée" if any(p in owned for p in wanted) else "absente"
                reasons.append(f"init {module} {state_label} : celle du "
                               f"Standard {version} adaptée au client ({why})"
                               + (" ; fichiers de données lus dans le Standard, aucune copie" if use_std else "")
                               + (f" ; {len(stale)} copie(s) de fichiers du Standard retirée(s)" if stale else ""))
            continue
        for rel, text in present.items():
            if _module_of_init(rel, text, set(tested)) != module:
                continue
            fixed, notes = cucumber_simple_init.apply_clear(text, decision)
            if fixed != text:
                changes[rel] = fixed
                reasons += [f"{module} : {n}" for n in notes]
            remarks += [f"{module} {w}" for w in cucumber_simple_init.outdated_workarounds(text, library)]
            reference = cucumber_modules.strip_excluded_steps(next(iter(std_texts[module].values()), ""), profile,
                                                              excluded)[0]
            gap = cucumber_simple_init.step_gaps(text, reference) if reference else {}
            if cucumber_simple_init.summary(gap):
                gaps.append(f"{module} ({rel.rsplit('/', 1)[-1]}) : {cucumber_simple_init.summary(gap)}"
                            + "".join(f" ; − {s[:90]}" for s in gap["standard_seulement"][:3])
                            + "".join(f" ; + {s[:90]}" for s in gap["client_seulement"][:3]))
    # Init existante qui lit les fichiers du Standard alors qu'ils sont illisibles pendant le run (dernier run,
    # `copy_files`) : steps du Standard rétablis sur le dossier de la feature, fichiers et règles de l'init du Standard
    # copiés dans le dépôt du client
    segment = cucumber_tools.java_package_segment(client)
    for rel, text in {**present, **owned}.items():
        module = _module_of_init(rel, text, set(tested))
        current = changes.get(rel, text)
        if module not in copy_files or rel in deletions or not cucumber_simple_init.uses_standard_files(current):
            continue
        changes[rel] = cucumber_simple_init.use_feature_files(current)
        copied = 0
        for std_rel in std.get(module, []):
            target = cucumber_init.client_path(std_rel, client)
            if not std_rel.endswith(".feature") and not os.path.exists(os.path.join(worktree, *target.split("/"))):
                binaries[target] = os.path.join(cucumber_std_dir, *std_rel.split("/"))
                copied += 1
        rules_root = os.path.join(cucumber_std_dir or "", *cucumber_init.RESOURCES_DIR.split("/"), "rules", module,
                                  cucumber_init.INIT_DIR)
        for folder, _, names in os.walk(rules_root) if cucumber_std_dir else ():
            for name in sorted(names):
                sub = os.path.relpath(os.path.join(folder, name), rules_root).replace(os.sep, "/")
                target = f"{cucumber_init.RESOURCES_DIR}/rules/{segment}/{cucumber_init.INIT_DIR}/{module}/{sub}"
                if not os.path.exists(os.path.join(worktree, *target.split("/"))):
                    binaries[target] = os.path.join(folder, name)
                    copied += 1
        reasons.append(f"{rel.rsplit('/', 1)[-1]} : fichiers du Standard illisibles pendant le run, steps du Standard "
                       f"rétablis et {copied} fichier(s) de données et de règles de l'init {module} copiés")
    # Step des fichiers du Standard déjà présent (branche de la version ou de l'agent) mais non conforme (lecture du
    # disque seulement, par exemple) alors qu'une init l'utilise : réécrit, quelle que soit la branche qui le porte
    java_rel = cucumber_simple_init.std_files_java_path(client)
    java_path = os.path.join(worktree, *java_rel.split("/"))
    used = any(cucumber_simple_init.uses_standard_files(changes.get(rel, t)) for rel, t in {**present, **owned}.items())
    if used:
        # Init qui lit les fichiers du Standard mais encore les règles du dossier de la feature : règles du Standard
        for rel, text in {**present, **owned}.items():
            if rel in changes or rel in deletions or not cucumber_simple_init.uses_plain_rules(text):
                continue
            module = _module_of_init(rel, text, set(tested))
            if module:
                changes[rel] = cucumber_simple_init.use_standard_files(text, module)
                reasons.append(f"{rel.rsplit('/', 1)[-1]} : règles lues dans le Standard (rules/{module}/01-Contexte)")
    if used and java_rel not in changes and os.path.exists(java_path) and std_files is not None:
        problems = cucumber_simple_init.check_std_files_java(_read_text(java_path))
        if problems:
            if not std_step:
                std_step.update(std_files())
            if std_step.get("texte") and std_step["texte"] != _read_text(java_path):
                changes[java_rel] = std_step["texte"]
                reasons.append(f"{java_rel.rsplit('/', 1)[-1]} réécrit ({problems[0]})")
            elif std_step.get("erreur"):
                remarks.append(f"{java_rel.rsplit('/', 1)[-1]} non conforme ({problems[0]}) et non réécrit : "
                               f"{std_step['erreur'][:200]}")
    # Step de purge par route (clear du client) : écrit s'il manque, complété s'il n'accepte pas les routes
    if decision["mode"] == "client":
        candidates = cucumber_tools._git(worktree, "grep", "-l", "-F", cucumber_simple_init.CLEAR_STEP, "--",
                                         "*.java").stdout.splitlines()
        definitions = {p: _read_text(os.path.join(worktree, *p.split("/"))) for p in candidates}
        definitions = {p: t for p, t in definitions.items() if cucumber_simple_init.defines_clear_step(t)}
        own = cucumber_init.clear_step_path(client)
        if not definitions:
            changes[own] = cucumber_simple_init.clear_java(client, decision["routes"], decision["preuves"])
            reasons.append(f"step de purge par route ajouté ({own.rsplit('/', 1)[-1]})")
        for path, text in definitions.items():
            missing = cucumber_simple_init.missing_routes(text, decision["routes"])
            if missing and path == own:
                changes[own] = cucumber_simple_init.clear_java(client, decision["routes"], decision["preuves"])
                reasons.append(f"{path.rsplit('/', 1)[-1]} : routes {', '.join(missing)} ajoutées")
            elif missing:
                remarks.append(f"{path} définit le step de purge sans accepter {', '.join(missing)} : à corriger")
    # Init de l'agent : lancée comme celle du client (mêmes tags)
    present_all = {**present, **{rel: text for rel, text in owned.items() if rel not in deletions}}
    return {"present": present_all, "complements": complements, "standard": standard, "changes": changes,
            "binaries": binaries, "deletions": deletions, "reasons": reasons, "remarks": remarks, "gaps": gaps,
            "library": library}


SIMPLE_INIT_DELIVERABLE_FINDINGS = ("initializer", "controle_environnement", "champ_personnalise")


def version_branch_write() -> bool:
    """CUCUMBER_VERSION_BRANCH_WRITE (défaut 1) : l'agent écrit directement sur la branche de la version du dépôt
    <client>-cucumber (v1.1, v1.2… : des tests seulement), jamais sur la branche d'intégration ; 0 : branche de l'agent
    et patch à appliquer."""
    return os.getenv("CUCUMBER_VERSION_BRANCH_WRITE", "1").strip() != "0"


def simple_init_branch(profile: dict, branch: str) -> str:
    """
    Branche où l'agent écrit l'init de la version `branch` : la branche de la version elle-même (réglage par défaut,
    jamais « integration »), sinon « <branche de travail>-init-<version> ».
    """
    if version_branch_write() and branch and branch.strip().lower() not in ("integration", "master", "main", "develop"):
        return branch
    work = (profile.get("verify_branch") or "feature/agent-cucumber").strip().rstrip("/")
    return f"{work}-init-{branch.replace('/', '-')}"


def simple_init_patch_path(client: str, branch: str) -> str:
    """Livrable de l'étape 4 : patch à appliquer sur la branche de la version (par l'utilisateur)."""
    return os.path.join(cucumber_tools.cache_dir(client), f"{client}-cucumber-init-{branch.replace('/', '-')}.patch")


def simple_init_std_files_step(client: str, worktree: str, cucumber_std_dir: str, profile: dict, version: str,
                               previous_failure: str = "") -> dict:
    """
    Step du projet qui charge les fichiers de données de l'init du Standard sans les copier (appel Claude borné qui
    lit la définition du step du Standard, contrôlé en Python puis compilé), gardé en cache par version du
    Standard. {"chemin", "texte"} ; {"erreur"} si impossible (les fichiers sont alors copiés). Le worktree est
    laissé tel quel : la classe est livrée par le plan, après validation du diff.
    """
    rel = cucumber_simple_init.std_files_java_path(client)
    cache = os.path.join(cucumber_tools.cache_dir(client), "fichiers_standard_step.json")
    saved = cucumber_tools._read_json(cache, {}) or {}
    key = f"{version}/{cucumber_simple_init.STD_FILES_PROMPT_VERSION}"
    if saved.get("version") == key and saved.get("texte") and \
            not cucumber_simple_init.check_std_files_java(saved["texte"]):
        return {"chemin": rel, "texte": saved["texte"]}
    if not cucumber_std_dir:
        return {"erreur": "Cucumber Standard local introuvable"}
    # Les fichiers seront lus dans la bibliothèque (test-jar) pendant le run : elle doit les embarquer
    library = cucumber_checks.library_version(worktree)
    jar = cucumber_simple_init.library_jar(library) if library else ""
    if jar and not any(cucumber_simple_init.jar_has_data(jar, m) for m in ("WMS", "TMS", "OMS")):
        return {"erreur": f"la bibliothèque {os.path.basename(jar)} n'embarque pas les fichiers de données de l'init "
                          f"du Standard (cucumber/files/<MOD>/01-Contexte/)"}
    path = os.path.join(worktree, *rel.split("/"))
    before = _read_text(path) if os.path.exists(path) else None
    if before is not None:
        os.remove(path)                    # réécrite à neuf : jamais l'ancienne version conservée telle quelle
    std_java = cucumber_tools.standard_java_catalogue(cucumber_std_dir, profile.get("server_version", ""))
    clear_java = os.path.join(worktree, *cucumber_init.clear_step_path(client).split("/"))
    values = {"client_name": client, "worktree": worktree, "java_path": path,
              "package": f"cucumber.features.{cucumber_tools.java_package_segment(client)}",
              "clear_step_java": clear_java if os.path.exists(clear_java) else "aucun",
              "java_std": std_java["java_std"], "std_step": cucumber_simple_init.GLOBAL_INIT_STEP,
              "expression": cucumber_simple_init.STD_FILES_EXPRESSION,
              "std_rules_step": cucumber_simple_init.RULES_STEP,
              "rules_expression": cucumber_simple_init.STD_RULES_EXPRESSION,
              "echec_precedent": previous_failure or "aucun",
              "delai": str(cucumber_wait_steps.delay(360)),
              "exemple_attente": cucumber_wait_steps.java(client)[
                  cucumber_wait_steps.java(client).index("    @Given"):].rstrip().rstrip("}").rstrip()}
    label = "Step des fichiers du Standard"
    errors = write_init_steps(client, worktree, "cucumber_init_fichiers_standard", values,
                              lambda: cucumber_simple_init.check_std_files_java(_read_text(path)
                                                                                if os.path.exists(path) else ""),
                              init_features(worktree), cucumber_std_dir, label, "cucumber-init-fichiers-standard")
    text = _read_text(path) if os.path.exists(path) else ""
    if before is None:
        if os.path.exists(path):
            os.remove(path)
    else:
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(before)
    if errors:
        return {"erreur": "; ".join((INIT_REMAINING.get(label) or [])[:1] or errors[:1])}
    cucumber_tools._write_json(cache, {"version": key, "texte": text})
    return {"chemin": rel, "texte": text}


def simple_init_studio(client: str, worktree: str, client_root: str, cucumber_std_dir: str, profile: dict,
                       tested: list, helpers: dict = None) -> dict:
    """
    Mode « standard + import » (CLAUDE.md § 11, cucumber_init_studio) : composants du dépôt studio du client à sa
    version et configuration qu'ils exigent, à créer par la feature d'init. Renvoie {} si désactivé ou sans dépôt
    studio ; sinon {"plan", "modules", "config_todo", "studio_todo", "java", "remarques"}. La classe des steps est
    écrite par un appel Claude borné (prompts/cucumber_init_studio.md), contrôlée en Python puis compilée, gardée en
    cache tant que les steps attendus ne changent pas ; le worktree est laissé tel quel (livrée par le plan).
    """
    if not cucumber_init_studio.enabled():
        return {}
    helpers = helpers or {}
    repos = cucumber_tools.git_repos(client_root) if client_root and os.path.isdir(client_root) else {}
    studios = cucumber_init_studio.studio_repos(repos, cucumber_tools.client_ref)
    if not studios:
        return {"remarques": ["Studio : aucun dépôt studio du client (export.metadata) dans " + (client_root or "?")]}
    components = []
    for name, (path, ref) in studios.items():
        components += cucumber_init_studio.read_studio(path, ref, name)
    ref = ((profile.get("version_client") or {}).get("deduction") or {}).get("ref_client") or ""
    app_repos = {n: p for n, p in repos.items() if n not in studios}
    missing = cucumber_init_studio.missing_components(app_repos, f"origin/{ref}" if ref and "/" not in ref else ref) \
        if ref else set()
    plan = cucumber_init_studio.plan(components, missing)
    # Modules qui reçoivent un bloc : composants importés, configuration, composants écartés (lignes TODO gardées)
    modules = ({c["module"] for c in plan["composants"] + plan["configuration"]}
               | {cucumber_init_studio.module_of(e["nom"]) for e in plan["exclus"]}) & set(tested)
    remarks = [f"Studio : {', '.join(f'{n}@{r}' for n, (_p, r) in studios.items())} — {len(plan['composants'])} "
               f"composant(s) importable(s), {len(plan['exclus'])} écarté(s), {len(plan['configuration'])} "
               f"configuration(s) exigée(s)"]
    remarks += [f"Studio : {e['cle']} non importé — {e['raison']}" for e in plan["exclus"][:20]]
    endpoint, source = cucumber_init_studio.import_endpoint(), cucumber_init_studio.studio_source()
    studio_todo = (cucumber_init_studio.NO_ENDPOINT if not endpoint else
                   cucumber_init_studio.NO_SOURCE if not source else "")
    expected = cucumber_init_studio.expected_expressions(plan, client, with_studio=not studio_todo)
    result = {"plan": plan, "modules": modules, "config_todo": {}, "studio_todo": studio_todo, "java": {},
              "remarques": remarks}
    if not expected:
        return result
    written = helpers["studio_java"](worktree, plan, expected) if "studio_java" in helpers else \
        simple_init_studio_java(client, worktree, cucumber_std_dir, profile, plan, expected, endpoint, source,
                                not studio_todo)
    if written.get("erreur"):
        reason = f"steps non livrés ({written['erreur'][:200]})"
        result["config_todo"] = {(c["categorie"], c["code"]): reason for c in plan["configuration"]}
        result["studio_todo"] = studio_todo or f"step d'import non livré ({written['erreur'][:200]})"
        return result
    result["java"] = {"chemin": written["chemin"], "texte": written["texte"]}
    result["config_todo"] = cucumber_init_studio.remaining_todo(plan, written.get("restantes") or [])
    if not studio_todo and any(r.startswith("composant") for r in written.get("restantes") or []):
        result["studio_todo"] = "import non livré : " + next(r for r in written["restantes"]
                                                              if r.startswith("composant"))[:200]
    return result


def simple_init_studio_java(client: str, worktree: str, cucumber_std_dir: str, profile: dict, plan: dict,
                            expected: list, endpoint: str, source: str, with_studio: bool) -> dict:
    """
    Classe des steps Studio écrite par Claude ({"chemin", "texte", "restantes"} ou {"erreur"}), en cache tant que
    les steps attendus, l'endpoint et le prompt sont les mêmes.
    """
    import hashlib
    rel = cucumber_init_studio.java_path(client)
    cache = os.path.join(cucumber_tools.cache_dir(client), "init_studio_step.json")
    key = hashlib.sha1(json.dumps([expected, [(c["categorie"], c["code"]) for c in plan["configuration"]],
                                   endpoint, source, cucumber_init_studio.PROMPT_VERSION]).encode()).hexdigest()
    std_expressions = cucumber_versions.std_snapshot(cucumber_std_dir, "HEAD")["steps"] if cucumber_std_dir else []
    saved = cucumber_tools._read_json(cache, {}) or {}
    if saved.get("cle") == key and saved.get("texte") and not cucumber_init_studio.check_java(
            saved["texte"], expected, std_expressions, endpoint if with_studio else ""):
        return {"chemin": rel, "texte": saved["texte"], "restantes": saved.get("restantes") or []}
    if not cucumber_std_dir:
        return {"erreur": "Cucumber Standard local introuvable"}
    xml_dir = os.path.join(cucumber_tools.cache_dir(client), "init_studio_xml")
    shutil.rmtree(xml_dir, ignore_errors=True)
    xml_paths = {}
    for item in plan["composants"]:
        target = os.path.join(xml_dir, item["nom"], "customized.xml")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as f:
            f.write(item["xml"])
        xml_paths[item["cle"]] = target
    configuration = "\n".join(
        f"- « {cucumber_init_studio.config_expression(client, c['categorie'])} » avec \"{c['code']}\" "
        f"({c['categorie']}{' de ' + c['entite'] if c.get('entite') else ''}) : "
        + " ; ".join(f"'{xml_paths.get(k, k)}' ligne {n}" for k, n in c["exige_par"][:3])
        for c in plan["configuration"]) or "aucun"
    if with_studio:
        studio = (f"Une méthode « {cucumber_init_studio.studio_expression(client)} » : importe le composant nommé "
                  f"par le paramètre par l'endpoint REST confirmé « {endpoint} », à partir de ses fichiers "
                  f"(export.metadata pour kind, originKey, description et commentaire ; customized.xml, "
                  f"customized.json, original.xml, original.json du dossier du composant) lus pendant le run depuis "
                  f"« {source} ». Lis d'abord le composant installé : déjà présent avec le même customized.xml, rien "
                  f"à faire. Un refus de l'import (dépendance non installée, Standard d'origine absent) fait échouer "
                  f"le step avec le message de l'application. Composants appelés, dans l'ordre : "
                  + ", ".join(c["nom"] for c in plan["composants"]) + ".")
    else:
        studio = "Aucun : l'import des composants Studio n'est pas à écrire (lignes commentées sous TODO-STUDIO)."
    path = os.path.join(worktree, *rel.split("/"))
    before = _read_text(path) if os.path.exists(path) else None
    if before is not None:
        os.remove(path)
    std_java = cucumber_tools.standard_java_catalogue(cucumber_std_dir, profile.get("server_version", ""))
    clear_java = os.path.join(worktree, *cucumber_init.clear_step_path(client).split("/"))
    values = {"client_name": client, "worktree": worktree, "java_path": path,
              "package": f"cucumber.features.{cucumber_tools.java_package_segment(client)}",
              "clear_step_java": clear_java if os.path.exists(clear_java) else "aucun",
              "java_std": std_java["java_std"], "steps_example": std_java["steps_example"] or "aucune",
              "studio_titre": " ET L'IMPORT DE CES PROCESSUS" if with_studio else "",
              "configuration": configuration, "studio": studio}
    label = "Steps Studio de l'init"
    errors = write_init_steps(client, worktree, "cucumber_init_studio", values,
                              lambda: cucumber_init_studio.check_java(_read_text(path) if os.path.exists(path) else "",
                                                                      expected, std_expressions,
                                                                      endpoint if with_studio else ""),
                              init_features(worktree), cucumber_std_dir, label, "cucumber-init-studio")
    text = _read_text(path) if os.path.exists(path) else ""
    if before is None:
        if os.path.exists(path):
            os.remove(path)
    else:
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(before)
    remaining = list(INIT_REMAINING.get(label) or [])
    if errors:
        return {"erreur": "; ".join(remaining[:1] or errors[:1])}
    cucumber_tools._write_json(cache, {"cle": key, "texte": text, "restantes": remaining})
    return {"chemin": rel, "texte": text, "restantes": remaining}


def apply_init_studio(client: str, worktree: str, plan: dict, studio: dict, tested: list) -> dict:
    """
    Bloc de cucumber_init_studio inséré (ou remplacé) dans chaque feature d'init des modules testés du plan de
    l'étape 4 ; classe des steps Studio ajoutée aux changements. Une feature déjà à jour ne change pas.
    """
    if not studio.get("plan"):
        plan.setdefault("remarks", []).extend(studio.get("remarques") or [])
        return plan
    changes = plan.setdefault("changes", {})
    touched = 0
    for rel, text in {**plan.get("present", {}), **changes}.items():
        if not rel.endswith(".feature") or cucumber_init_fix.is_complements(rel):
            continue
        current = changes.get(rel, text)
        module = _module_of_init(rel, current, set(tested))
        indent, eol = cucumber_init_studio.indent_eol(current)
        block = cucumber_init_studio.feature_lines(studio["plan"], client, module, indent, eol,
                                                   studio.get("config_todo"), studio.get("studio_todo", ""))
        updated = cucumber_init_studio.insert_block(current, block)
        if updated == _read_text(os.path.join(worktree, *rel.split("/"))):
            # Déjà à jour dans le dépôt (feature de l'agent régénérée puis bloc remis) : aucun changement
            changes.pop(rel, None)
        elif updated != current or rel in changes:
            changes[rel] = updated
            touched += updated != current
    java = studio.get("java") or {}
    if java.get("texte") and _read_text(os.path.join(worktree, *java["chemin"].split("/"))) != java["texte"]:
        changes[java["chemin"]] = java["texte"]
    if touched:
        plan.setdefault("reasons", []).append(
            f"{touched} feature(s) d'init : {cucumber_init_studio.summary(studio['plan'], studio.get('config_todo'), studio.get('studio_todo', ''))}")
    plan.setdefault("remarks", []).extend(studio.get("remarques") or [])
    plan["studio"] = cucumber_init_studio.findings(studio["plan"], studio.get("config_todo"),
                                                   studio.get("studio_todo", ""))
    return plan


def simple_init_complement_findings(client: str, worktree: str, plan: dict, profile: dict) -> list:
    """
    Sujets propres au client que l'init (celle du Standard ou celle du client) ne couvre pas, livrables en
    compléments : données d'initializers effacées par le clear, dépendances d'environnement, champs personnalisés.
    Les compléments déjà présents comptent. [] si rien à compléter.
    """
    facts = cucumber_detection.init_facts(worktree, client, profile, cucumber_tools.load_inventory(client))
    for module, std in (plan.get("standard") or {}).items():
        facts["features"] += [cucumber_detection.feature_facts(cucumber_init.client_path(rel, client), text)
                              for rel, text in std["textes"].items()]
    if not facts["features"]:
        return []
    status = cucumber_detection.init_status(facts, profile, client, None, cucumber_import.imports_dir(client))
    return [f for f in status.get("constats") or [] if f["type"] in SIMPLE_INIT_DELIVERABLE_FINDINGS]


def simple_init_build_complements(client: str, local: str, worktree: str, client_root: str, cucumber_std_dir: str,
                                  profile: dict, plan: dict, findings: list, tested: list) -> dict:
    """
    Compléments des sujets propres au client, dans UNE feature à part (99-Complements-initialisation), jamais dans
    l'init : à côté de l'init du client, taguée comme elle ; avec l'init du Standard, sous
    features/<client>/01-Contexte/<MOD>/ avec le tag @INIT_<CLIENT>_<MOD>_COMPLEMENT (lancée après l'init du
    Standard, dans un run séparé). Commit sur la branche locale de l'agent, rien n'est poussé. {"patch", "fichiers",
    "avertissements"} ; patch '' si rien n'est livrable.
    """
    base = cucumber_tools._git(worktree, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if plan["present"]:
        anchors = sorted(plan["present"])
        module = ""
    else:
        module = next(m for m in tested if m in plan["standard"])
        anchors = [cucumber_init.client_path(next(iter(plan["standard"][module]["textes"])), client)]
    result = cucumber_init.build_init_complements(
        local, cucumber_std_dir, client, base, profile, {"constats": findings}, anchors,
        cucumber_import.imports_dir(client),
        lambda wt, items: recreate_initializer_data(client, wt, items, client_root, cucumber_std_dir, profile),
        lambda wt, checks, manual: write_environment_steps(client, wt, checks, manual, cucumber_std_dir, profile))
    if not result.get("patch"):
        return {"patch": "", "fichiers": [], "avertissements": result.get("avertissements") or []}
    init_wt = cucumber_init.init_worktree_dir(client)
    if module:
        # Init du Standard : tag propre aux compléments (run séparé, après l'init du Standard)
        segment = cucumber_tools.java_package_segment(client).upper()
        tags = [f"@INIT_{segment}_{module}_COMPLEMENT"] + ([profile["tag_client"]] if profile.get("tag_client") else [])
        for rel in result["fichiers"]:
            if rel.endswith(".feature"):
                path = os.path.join(init_wt, *rel.split("/"))
                lines = _read_text(path).splitlines(keepends=True)
                if lines and lines[0].lstrip().startswith("@"):
                    lines[0] = " ".join(tags) + ("\r\n" if lines[0].endswith("\r\n") else "\n")
                with open(path, "w", encoding="utf-8", newline="") as f:
                    f.write("".join(lines))
                cucumber_tools._git(init_wt, "add", "--", rel)      # seulement ce fichier (jamais commit -a)
    # Seuls les fichiers du projet de test (src/test) sont livrés : sorties de compilation ou rapports suivis par
    # le dépôt (target/…) retirés du commit
    stray = [p for p in cucumber_tools._git(init_wt, "diff", "--name-only", f"{base}", "HEAD", "--").stdout.splitlines()
             if not p.startswith("src/test/")]
    if stray:
        cucumber_tools._git(init_wt, "reset", "-q", base, "--", *stray)
    if not [p for p in cucumber_tools._git(init_wt, "diff", "--cached", "--name-only", base, "--").stdout.splitlines()
            if p.startswith("src/test/")]:
        # Rien du projet de test à livrer : aucun complément
        cucumber_tools._git(init_wt, "reset", "-q", "--hard", base)
        return {"patch": "", "fichiers": [], "avertissements": result.get("avertissements") or []}
    if module or stray:
        cucumber_tools._git(init_wt, "commit", "-q", "--amend", "--no-edit")
        cucumber_tools.format_patch(init_wt, f"{base}..HEAD", result["patch"])
    saved = os.path.join(cucumber_tools.cache_dir(client), "init_complements.patch")
    shutil.copyfile(result["patch"], saved)
    return {"patch": saved, "fichiers": result["fichiers"], "avertissements": result.get("avertissements") or []}


SIMPLE_INIT_CHAIN = ("appliquer", "completer", "corriger", "lancer", "verifier")
# Bornes de l'enchaînement « auto » : appels de run_simple_init et runs Jenkins (un seul job à la fois, ~10 min chacun)
SIMPLE_INIT_AUTO_STEPS = 10
SIMPLE_INIT_AUTO_RUNS = 3


def simple_init_environment_line(label: str, diag: dict) -> str:
    """Bilan de l'étape 4 quand l'environnement est en cause : conclusion, preuve, action humaine en une phrase."""
    return (f"Init impossible : environnement ({label}) — {cucumber_env_diagnosis.CONCLUSION} "
            f"(schéma {diag.get('schema') or '?'}). Preuve : " + " ; ".join((diag.get("preuves") or ["?"])[:3])[:500]
            + f". Action : {diag.get('action', '')}")


def run_simple_init_auto(client: str, client_root: str, cucumber_std_dir: str, std_root, version: str,
                         helpers: dict = None, run_step=None) -> int:
    """
    Bouton de l'étape 4 : enchaîne sans s'arrêter aux validations (choix de l'utilisateur : agent autonome) —
    vérification, écriture des fichiers de l'init et des compléments (poussés sur la branche de l'init, patch livré),
    puis run Jenkins avec les cases et la branche de l'init, et corrections connues proposées sur échec, jusqu'à une
    init verte. S'arrête sur un échec sans suite connue, sur une étape qui se répète à l'identique, ou aux bornes
    (SIMPLE_INIT_AUTO_STEPS appels, SIMPLE_INIT_AUTO_RUNS runs Jenkins). Le diff de chaque écriture reste dans le
    journal et dans le patch. `run_step(action)` (tests) remplace run_simple_init.
    """
    run_step = run_step or (lambda act: run_simple_init(client, client_root, cucumber_std_dir, std_root, version, act,
                                                        helpers))
    action, seen, runs, code = "verifier", set(), 0, 1
    for _ in range(SIMPLE_INIT_AUTO_STEPS):
        print(f"[ÉTAPE INIT] Enchaînement automatique : {action}")
        code = run_step(action)
        runs += action in ("lancer", "corriger")
        entry = (cucumber_tools.load_state(client).get("simple") or {}).get("init") or {}
        status = entry.get("etat", "")
        following = ((entry.get("detail") or {}).get("plan") or {}).get("action", "")
        if status == "ok":
            return 0
        key = (action, status, following, str(entry.get("resultat", ""))[:300])
        if following not in SIMPLE_INIT_CHAIN or key in seen:
            if key in seen:
                print(f"[ÉTAPE INIT] ⛔ Arrêt : « {action} » donne le même résultat qu'avant ({entry.get('resultat', '')[:200]})")
            return code or 1
        if following in ("lancer", "corriger") and runs >= SIMPLE_INIT_AUTO_RUNS:
            print(f"[ÉTAPE INIT] ⛔ Arrêt après {runs} run(s) Jenkins de l'init : {entry.get('resultat', '')[:200]}")
            return code or 1
        if status == "echec" and following == action == "lancer":
            # Échec du run sans correction connue : relancer à l'identique ne changerait rien
            return code or 1
        seen.add(key)
        action = following
    print(f"[ÉTAPE INIT] ⛔ Arrêt après {SIMPLE_INIT_AUTO_STEPS} étapes sans init verte.")
    return code or 1


def run_simple_init(client: str, client_root: str, cucumber_std_dir: str, std_root, version: str, action: str,
                    helpers: dict = None) -> int:
    """
    Étape 4 (cucumber_simple_init). L'agent n'écrit QUE sur sa branche d'init (« <branche de travail>-init-<version> »,
    partie de la branche de la version de l'étape 2, jamais forcée) et livre un patch à appliquer par l'utilisateur
    sur la branche de la version. `action` :
    - « verifier » : clear décidé ; init du Standard lancée TELLE QUELLE quand elle suffit (purge du Standard, aucun
      écart pour ce client), sinon init du Standard adaptée (diff) ; init existante comparée ; sujets propres au
      client non couverts : compléments à part (diff) ;
    - « appliquer » : diff de l'init validé, commité, poussé sur la branche de l'agent, compilé, patch produit ;
    - « completer » : compléments validés, poussés, compilés, patch mis à jour ;
    - « lancer » : runs Jenkins (init du Standard, init du client, puis compléments), importés ;
    - « corriger » : correction connue du dernier échec, validée, poussée, puis relance.
    Rien n'est poussé sans validation. `helpers` (tests) : "clear", "run", "compile", "push", "complements".
    """
    h = helpers or {}
    depot = (cucumber_tools.load_state(client).get("simple") or {}).get("depot") or {}
    branch = (depot.get("detail") or {}).get("branche", "")
    slug = (depot.get("detail") or {}).get("depot") or f"{client}-cucumber"
    if depot.get("etat") != "ok" or not branch:
        simple_record(client, "init", "echec", "Dépôt ou branche de la version non prêts : terminez l'étape 2.")
        return 1
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    excluded = cucumber_modules.excluded(profile)
    std_modules = set(cucumber_init.std_init_files(cucumber_std_dir)) if cucumber_std_dir else set()
    codes = (cucumber_modules.codes(profile) - excluded) or (cucumber_init.client_modules(
        client_root, cucumber_tools.load_inventory(client), std_modules or cucumber_init.INIT_MODULES) - excluded)
    tested = cucumber_simple_init.ordered_modules(codes)
    work = simple_init_branch(profile, branch)
    patch_path = simple_init_patch_path(client, branch)
    last = (cucumber_tools.load_state(client).get("simple") or {}).get("init") or {}
    # Init du Standard jugée non exécutable par le job : verdict gardé seulement s'il a été rendu avec les cases du
    # Standard cochées (suites_standard) ; un verdict plus ancien (cases reprises du build de référence) est réessayé
    force_copy = set((last.get("detail") or {}).get("standard_indisponible") or []) \
        if (last.get("detail") or {}).get("suites_standard") else set()
    # Repli sur la copie : seulement pour le step qui a échoué ; un step réécrit (consigne plus récente) est réessayé
    cached_step = (cucumber_tools._read_json(os.path.join(cucumber_tools.cache_dir(client),
                                                          "fichiers_standard_step.json"), {}) or {})
    failed_step = (last.get("detail") or {}).get("step_en_echec") or ""
    copy_files = set((last.get("detail") or {}).get("fichiers_copies") or []) if failed_step and (
        str(cached_step.get("version", "")).endswith(cucumber_simple_init.STD_FILES_PROMPT_VERSION)
        and cucumber_simple_init.step_signature(cached_step.get("texte", "")) == failed_step) else set()
    if "std_files" in h:
        copy_files = set((last.get("detail") or {}).get("fichiers_copies") or [])
    detail = {"branche": branch, "branche_agent": work}
    if force_copy:
        detail.update(standard_indisponible=sorted(force_copy), suites_standard=True)
    if copy_files:
        detail["fichiers_copies"] = sorted(copy_files)
    if (last.get("detail") or {}).get("echec_fichiers_standard"):
        detail["echec_fichiers_standard"] = last["detail"]["echec_fichiers_standard"]
    copied = cucumber_copied_config.active(profile)
    if copied:
        # Configuration copiée (mode déprécié, CLAUDE.md § 11) : aucune purge ni clear ; la copie de référence doit être
        # valide avant tout run
        print(f"[CONFIG COPIÉE] ⚠️ {cucumber_copied_config.DEPRECATED}")
        if cucumber_copied_config.check_source_version(client, profile, force=True):
            profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
        problem = cucumber_copied_config.reference_problem(profile)
        if problem and cucumber_copied_config.recopy_source(profile):
            # Copie périmée : refaite par l'agent depuis la même source, sans validation humaine
            problem = cucumber_copied_config.autonomous_recopy(client, profile, problem,
                                                               lambda m: print(f"[CONFIG COPIÉE] {m}"))
            profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
            problem = problem or cucumber_copied_config.reference_problem(profile)
        if problem:
            simple_record(client, "init", "echec", f"Configuration copiée : {problem}.", detail)
            return 1
        decision = {"mode": "copie", "routes": [], "motif": "configuration copiée du client : aucun clear",
                    "preuves": [f"copie de référence du "
                                f"{cucumber_copied_config.reference(profile).get('date', '?')[:16].replace('T', ' ')}"
                                f" dans {cucumber_copied_config.test_schema(profile)}"]}
        force_copy = set(tested)
        copy_files = set()
    else:
        decision = h["clear"]() if "clear" in h else simple_clear_decision(client_root, std_root, version, tested)
    if decision.get("erreur"):
        simple_record(client, "init", "echec", f"Clear non déterminé : {decision['erreur']}. Rien n'est généré sans "
                                               f"le clear prouvé du client.",
                      {**detail, "preuves_clear": decision.get("preuves")})
        return 1
    detail.update(clear=f"{', '.join(decision['routes'])} — {decision['motif']}", preuves_clear=decision["preuves"])
    local = os.path.join(client_root, slug)
    if not os.path.isdir(os.path.join(local, ".git")):
        simple_record(client, "init", "echec", f"Clone de {slug} absent : relancez l'étape 2.", detail)
        return 1
    # Dépôt autorisé pour la garde d'écriture : relevé sur le clone à chaque fois (une redétection du profil, après un
    # changement de version, ne le garde pas)
    cucumber_delivery.register_repo(client, local)
    subprocess.run(["git", *_git_auth_args(), "-C", local, "fetch", "-q", "origin", "--prune"], capture_output=True)
    # Espace de l'agent : sa branche d'init si elle existe (ses commits), mise à jour avec la branche de la version
    has_work = cucumber_tools._git(local, "rev-parse", "--verify", "-q", f"origin/{work}").returncode == 0
    worktree = cucumber_tools.add_worktree(local, os.path.join(cucumber_tools.cache_dir(client), "worktree_version"),
                                           f"cucumber_{client}_version", f"origin/{work}" if has_work
                                           else f"origin/{branch}", reset=True)
    if has_work:
        cucumber_delivery.apply_identity()
        merged = cucumber_tools._git(worktree, "merge", "-q", "--no-edit", f"origin/{branch}")
        if merged.returncode != 0:
            cucumber_tools._git(worktree, "merge", "--abort")
            simple_record(client, "init", "echec", f"La branche de l'agent {work} ne se met pas à jour avec {branch} "
                                                   f"(conflit) : appliquez d'abord le patch de l'init sur {branch}.",
                          detail)
            return 1
    step_cache = {}

    def std_files() -> dict:
        if not step_cache:
            step_cache.update(h["std_files"](worktree) if "std_files" in h else
                              simple_init_std_files_step(client, worktree, cucumber_std_dir, profile, version,
                                                         (last.get("detail") or {}).get("echec_fichiers_standard", "")))
        return step_cache

    studio_cache = {}

    def studio() -> dict:
        """Mode « standard + import » (CLAUDE.md § 11) : calculé une fois par init, jamais en configuration copiée."""
        if not studio_cache:
            studio_cache.update(simple_init_studio(client, worktree, client_root, cucumber_std_dir, profile, tested,
                                                   h) or {"desactive": True})
        return studio_cache

    def make_plan() -> dict:
        if copied:
            built = _simple_init_plan(client, worktree, cucumber_std_dir, version, tested, excluded, profile,
                                      decision, force_copy, f"origin/{branch}", None, copy_files)
            return copied_init_plan(client, worktree, built)
        imported = studio()
        built = _simple_init_plan(client, worktree, cucumber_std_dir, version, tested, excluded, profile, decision,
                                  force_copy, f"origin/{branch}", std_files, copy_files,
                                  studio_modules=imported.get("modules") or ())
        return apply_init_studio(client, worktree, built, imported, tested)
    plan = make_plan()
    detail.update(bibliotheque=plan["library"], remarques=plan["remarks"][:30], ecarts_standard=plan["gaps"][:10])
    if plan.get("studio") is not None:
        # Composants et configurations non importés : constats du bilan (cucumber_bilan, section Studio)
        detail["studio"] = plan["studio"][:50]
        state = cucumber_tools.load_state(client)
        state["init_studio"] = {"date": datetime.now().isoformat(timespec="seconds"), "branche": branch,
                                "constats": plan["studio"]}
        cucumber_tools.save_state(client, state)

    def write_patch() -> None:
        """Patch des commits de l'agent par rapport à la branche de la version ; supprimé s'il n'y en a plus."""
        if cucumber_tools._git(worktree, "rev-list", "--count", f"origin/{branch}..HEAD").stdout.strip() in ("", "0"):
            if os.path.exists(patch_path):
                os.remove(patch_path)
            detail.pop("patch", None)
            return
        # Un seul commit, état net par rapport à la branche de la version (pas la série de l'agent : une copie
        # ajoutée puis retirée n'apparaît pas)
        cucumber_delivery.apply_identity()
        squashed = cucumber_tools._git(worktree, "commit-tree", "HEAD^{tree}", "-p", f"origin/{branch}", "-m",
                                       f"Cucumber {client} : init de la version {branch}").stdout.strip()
        if not squashed or cucumber_tools._git(worktree, "diff", "--quiet", f"origin/{branch}", squashed).returncode == 0:
            if os.path.exists(patch_path):
                os.remove(patch_path)
            detail.pop("patch", None)
            return
        cucumber_tools.format_patch(worktree, f"origin/{branch}..{squashed}", patch_path)
        detail["patch"] = patch_path

    pushed = {"branche": has_work}

    def push() -> str:
        refused = _push()
        pushed["branche"] = pushed["branche"] or not refused
        return refused

    def _push() -> str:
        if "push" in h:
            return h["push"](worktree, work)
        missing_token = cucumber_repo_setup.write_token_missing(slug)
        if missing_token:
            return missing_token
        refused = cucumber_delivery.check_push(worktree, work, client, decision=True)
        if refused:
            return f"push refusé par la garde d'écriture : {refused}"
        done = subprocess.run(["git", *_git_auth_args(write=True), "-C", worktree, "push", "origin",
                               f"HEAD:refs/heads/{work}"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        return "" if done.returncode == 0 else f"push refusé : {(done.stderr.strip().splitlines() or ['?'])[-1][:200]}"

    def deliver(changes: dict, binaries: dict, message: str, deletions: list = ()) -> str:
        for rel, text in changes.items():
            path = os.path.join(worktree, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text)
        for rel, source in binaries.items():
            path = os.path.join(worktree, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            shutil.copyfile(source, path)
        cucumber_delivery.apply_identity()
        if deletions:
            cucumber_tools._git(worktree, "rm", "-q", "--", *deletions)
        if changes or binaries:
            cucumber_tools._git(worktree, "add", "--", *changes, *binaries)
        if cucumber_tools._git(worktree, "commit", "-q", "-m", message).returncode != 0:
            return "commit impossible"
        return push()

    def compiled() -> bool:
        built = h["compile"](worktree) if "compile" in h else cucumber_tools.verify_build(
            worktree, cucumber_tools.delivery_compile_cmd())
        if not built["ok"]:
            simple_record(client, "init", "echec", f"Init poussée sur {work}, mais la compilation échoue.",
                          {**detail, "erreurs": built["erreurs"][:20]})
        return built["ok"]

    def pushed_line() -> str:
        head = cucumber_tools.rev_parse(worktree, 'HEAD')[:10]
        if work == branch:
            return f"{head} poussé sur {branch} (branche de la version)"
        return f"{head} poussé sur {work} (branche de l'agent) ; patch à appliquer sur {branch} : {patch_path}"

    if plan["changes"] or plan["binaries"] or plan["deletions"]:
        if action != "appliquer":
            diff = "".join(cucumber_repo_setup._diff(rel, _read_text(os.path.join(worktree, *rel.split("/"))), text)
                           for rel, text in plan["changes"].items())
            listed = "".join(f"+ {rel} (fichier de données du Standard)\n" for rel in plan["binaries"]) + "".join(
                f"- {rel} (retiré : copie écrite par l'agent, devenue inutile)\n" for rel in plan["deletions"])
            simple_record(client, "init", "a_faire", f"Init de {branch} : à mettre à jour ("
                          + " ; ".join(plan["reasons"]) + "). Relisez le diff puis validez : il sera poussé "
                          + (f"directement sur la branche de la version {branch}." if work == branch else
                             f"sur la branche de l'agent {work}, et un patch vous sera livré pour {branch}."),
                          {**detail, "plan": {"action": "appliquer", "diff": diff + listed}})
            return 0
        refused = deliver(plan["changes"], plan["binaries"],
                          f"Cucumber {client} : init de la version — " + " ; ".join(plan["reasons"])[:300],
                          plan["deletions"])
        if refused:
            simple_record(client, "init", "echec", f"Init non livrée : {refused}.", detail)
            return 1
        if not compiled():
            return 1
        write_patch()
        detail["commit"] = pushed_line()
        plan = make_plan()
    # Compléments validés (diff relu) : appliqués tels quels, poussés sur la branche de l'agent
    if action == "completer":
        stored = ((last.get("detail") or {}).get("plan") or {}).get("complements") or ""
        if not (stored and os.path.exists(stored)):
            simple_record(client, "init", "a_faire", "Compléments introuvables : revérifiez l'init.",
                          {**detail, "plan": {"action": "verifier"}})
            return 0
        cucumber_delivery.apply_identity()
        if cucumber_tools._git(worktree, "am", "-q", "--3way", stored).returncode != 0:
            cucumber_tools._git(worktree, "am", "--abort")
            simple_record(client, "init", "echec", "Compléments non applicables sur la branche à jour : revérifiez "
                                                   "l'init.", {**detail, "plan": {"action": "verifier"}})
            return 1
        touched = cucumber_tools._git(worktree, "diff", "--name-only", "HEAD~1", "HEAD", "--").stdout.splitlines()
        outside = [p for p in touched if not p.startswith("src/test/")]
        if outside and len(outside) == len(touched):
            # Patch d'une version antérieure sans aucun fichier du projet de test : rien à livrer
            cucumber_tools._git(worktree, "reset", "-q", "--hard", "HEAD~1")
            simple_record(client, "init", "a_faire", "Aucun complément à livrer (le patch préparé ne contenait que des "
                                                     "sorties de compilation) : revérifiez l'init.",
                          {**detail, "plan": {"action": "verifier"}})
            return 0
        if outside:
            # Patch de compléments produit par une version antérieure (sorties de compilation embarquées) : nettoyé
            cucumber_tools._git(worktree, "reset", "-q", "HEAD~1", "--", *outside)
            cucumber_tools._git(worktree, "commit", "-q", "--amend", "--no-edit")
            cucumber_tools._git(worktree, "checkout", "-q", "--", *outside)
        refused = push()
        if refused:
            simple_record(client, "init", "echec", f"Compléments non livrés : {refused}.", detail)
            return 1
        if not compiled():
            return 1
        write_patch()
        detail["commit"] = pushed_line()
        plan = make_plan()
    # Sujets propres au client non couverts par l'init : compléments à part (jamais dans l'init), diff à valider
    elif action == "verifier":
        findings = (h["complements"]("constats", worktree, plan) if "complements" in h
                    else simple_init_complement_findings(client, worktree, plan, profile))
        signature = cucumber_simple_init.step_signature(json.dumps(
            sorted([f.get("type", ""), sorted(f.get("codes") or [])] for f in findings), ensure_ascii=False))
        if findings and (last.get("detail") or {}).get("complements_sans_livrable") == signature:
            # Mêmes sujets que la dernière fois, sans rien de livrable : pas de nouvel appel
            detail["complements_sans_livrable"] = signature
            detail["avertissements"] = [f"à traiter à la main — {f['message']}" for f in findings][:10]
        elif findings:
            built = (h["complements"]("construire", worktree, plan) if "complements" in h else
                     simple_init_build_complements(client, local, worktree, client_root, cucumber_std_dir,
                                                   profile, plan, findings, tested))
            if built.get("patch"):
                diff = cucumber_tools._git(worktree, "apply", "--stat", built["patch"]).stdout + "\n" + \
                    _read_text(built["patch"])
                simple_record(client, "init", "a_faire", "Sujets propres au client non couverts par l'init ("
                              + " ; ".join(f["message"] for f in findings)[:400] + "). Compléments écrits À PART "
                              "(l'init n'est pas modifiée) : relisez le diff puis validez.",
                              {**detail, "plan": {"action": "completer", "diff": diff[:20000],
                                                  "complements": built["patch"]},
                               "avertissements": built.get("avertissements", [])[:10]})
                return 0
            detail["avertissements"] = ([f"à traiter à la main — {f['message']}" for f in findings]
                                        + built.get("avertissements", []))[:10]
            detail["complements_sans_livrable"] = signature
    # Runs, dans l'ordre : init du Standard telle quelle, init du client, puis compléments (chacun purge ou dépend de
    # la précédente : runs séparés)
    std_tags = " or ".join(s["tags"] for s in plan["standard"].values() if s["tags"])
    client_tags = cucumber_simple_init.init_tags(plan["present"], excluded)   # compléments du client : même tag
    complement_tags = " or ".join(t for t in cucumber_simple_init.init_tags(plan["complements"], excluded).split(" or ")
                                  if t.upper().endswith("_COMPLEMENT"))
    groups = [(label, tags) for label, tags in (("init du Standard", std_tags), ("init du client", client_tags),
                                                 ("compléments", complement_tags)) if tags]
    detail["tags"] = " ; ".join(f"{label} : {tags}" for label, tags in groups)
    if not groups:
        simple_record(client, "init", "echec", f"Aucune init (Standard ou client) taguée @INIT_… pour "
                                               f"{', '.join(tested)} sur {branch}.", detail)
        return 1
    write_patch()
    if action == "corriger":
        fix = (last.get("detail") or {}).get("correction") or {}
        if not fix:
            simple_record(client, "init", "a_faire", "Aucune correction connue à appliquer : relancez l'init.",
                          {**detail, "plan": {"action": "lancer"}})
            return 0
        result = cucumber_wait_steps.apply(worktree, fix["fichiers"], client, fix["message"])
        written = result["fichiers"] + cucumber_tools._git(worktree, "ls-files", "-o",
                                                           "--exclude-standard").stdout.splitlines()
        changes = {rel: _read_text(os.path.join(worktree, *rel.split("/"))) for rel in dict.fromkeys(written)}
        refused = deliver(changes, {}, f"Cucumber {client} : attente de la bibliothèque dépassée dans l'init — step "
                                       f"du projet à délai paramétrable (correction connue)") if changes else \
            "aucun fichier à corriger (déjà fait)"
        if refused or not compiled():
            if refused:
                simple_record(client, "init", "echec", f"Correction non livrée : {refused}.", detail)
            return 1
        write_patch()
        detail["commit"] = pushed_line()
        action = "lancer"
    pending = f" Patch à appliquer sur {branch} : {patch_path}." if detail.get("patch") else ""
    if action != "lancer":
        simple_record(client, "init", "a_faire", f"Init prête ({detail['tags']}), clear "
                                                 f"{', '.join(decision['routes'])} conforme aux routes de "
                                                 f"l'application : lancez-la sur Jenkins.{pending}",
                      {**detail, "plan": {"action": "lancer"}})
        return 0
    if not pushed["branche"]:
        # Init du Standard seule, rien à commiter : la branche de l'agent (lue par le job) part de celle de la version
        refused = push()
        if refused:
            simple_record(client, "init", "echec", f"Branche de l'agent {work} non créée : {refused}.", detail)
            return 1
    run_profile_base = {**profile, "verify_branch": work}
    builds = []
    for label, tags in groups:
        # Init du Standard : cases INIT_<MODULE> et Standard cochés ; init du client et compléments : Standard décoché
        run_profile = {**run_profile_base, "init_tags": tags,
                       "init_standard_modules": sorted(plan["standard"]) if label == "init du Standard" else []}
        if "run" in h:
            run = h["run"](run_profile, worktree)
        else:
            mode, why = cucumber_verify.execution_mode(run_profile, "")
            if mode != "branche":
                simple_record(client, "init", "echec", f"Run Jenkins impossible : {why}", detail)
                return 1
            run = run_init_and_import(client, run_profile, worktree, slug, mode)
        builds.append(run.get("build", ""))
        detail["build"] = run.get("build", "") or detail.get("build", "")
        detail["builds"] = [b for b in builds if b]
        if run.get("ok"):
            continue
        if run.get("environnement"):
            # Clear en échec reproductible : l'environnement est en cause, pas l'init — rien n'est modifié, l'init
            # n'est plus relancée tant que l'environnement n'est pas réparé
            diag = run["environnement"]
            simple_record(client, "init", "echec", simple_init_environment_line(label, diag),
                          {**detail, "cause_echec": "environnement", "action_humaine": diag.get("action", ""),
                           "environnement": {k: diag.get(k) for k in ("schema", "table", "builds", "preuves",
                                                                       "action", "conclusion", "copie_en_cause")},
                           "plan": {}})
            return 1
        message_run = run.get("message", "")
        if run.get("concurrence"):
            # Conflit de verrouillage persistant après la relance automatique : concurrence vérifiée et dite
            message_run += f" — conflit de verrouillage persistant après relance : {run['concurrence']['message']}"
            detail["concurrence"] = run["concurrence"]
        if label == "init du Standard" and "aucun scénario" in message_run:
            # Le job ne lance pas les features du Standard : copie adaptée proposée à la place
            simple_record(client, "init", "a_faire", f"Le job n'a exécuté aucun scénario de l'init du Standard "
                                                     f"({tags}) : une init du client adaptée du Standard va être "
                                                     f"proposée. Revérifiez.",
                          {**detail, "standard_indisponible": sorted(plan["standard"]), "suites_standard": True,
                           "plan": {"action": "verifier"}})
            return 1
        failure = next(iter(run.get("echecs") or []), {})
        if not failure and cucumber_simple_init.standard_files_error(run.get("console_erreur", "")) and any(
                cucumber_simple_init.uses_standard_files(t) for t in plan["present"].values()):
            # Build sans rapport Cucumber : l'exception du step des fichiers du Standard est lue dans la console
            failure = {"step": cucumber_simple_init.STD_FILES_STEP, "message": run["console_erreur"]}
        message = failure.get("message") or ""
        detail["erreur"] = (f"{label} — {failure.get('fichier', '')} — {failure.get('step', '')} — {message}"[:600]
                            if failure else f"{label} — {message_run}")
        if (failure.get("step") or "").startswith(cucumber_simple_init.STD_FILES_STEP) and \
                cucumber_wait_steps.is_library_timeout(message):
            # Délai fixe de la bibliothèque dépassé (les fichiers sont bien lus) : step réécrit avec une attente suivie
            cache = os.path.join(cucumber_tools.cache_dir(client), "fichiers_standard_step.json")
            if os.path.exists(cache):
                os.remove(cache)
            simple_record(client, "init", "a_faire", f"Init en échec : l'intégration des fichiers du Standard a dépassé "
                                                     f"l'attente fixe de la bibliothèque ({message[:160]}). Le step va être "
                                                     f"réécrit avec une attente suivie (délai "
                                                     f"{cucumber_wait_steps.delay(360)} s, échec immédiat sur erreur). "
                                                     f"Revérifiez.",
                          {**detail, "echec_fichiers_standard": message[:500], "plan": {"action": "verifier"}})
            return 1
        if (failure.get("step") or "").startswith(cucumber_simple_init.STD_FILES_STEP):
            # Fichiers du Standard illisibles à l'exécution : copie des fichiers proposée à la place
            modules = sorted({m for rel, text in plan["present"].items() if cucumber_simple_init.uses_standard_files(text)
                              for m in [_module_of_init(rel, text, set(tested))] if m})
            simple_record(client, "init", "a_faire", f"Les fichiers de données du Standard ne sont pas lisibles "
                                                     f"pendant le run ({message[:200]}) : la copie des fichiers va être "
                                                     f"proposée à la place. Revérifiez.",
                          {**detail, "fichiers_copies": sorted(copy_files | set(modules)),
                           "echec_fichiers_standard": message[:500],
                           "step_en_echec": cucumber_simple_init.step_signature(std_files().get("texte", "")
                                                                                if "std_files" not in h else ""),
                           "plan": {"action": "verifier"}})
            return 1
        own_files = {**plan["present"], **plan["complements"]}
        if label != "init du Standard" and cucumber_wait_steps.is_library_timeout(message) and \
                cucumber_wait_steps.known_step(failure.get("step")):
            files = [failure["fichier"]] if failure.get("fichier") in own_files else list(own_files)
            expression = cucumber_wait_steps.project_expression(client, failure["step"])
            simple_record(client, "init", "echec", f"Init en échec ({label}) : « {failure['step']} » a dépassé "
                                                   f"l'attente fixe de la bibliothèque. Correction connue proposée : "
                                                   f"« {expression} », délai paramétrable. Validez pour la pousser "
                                                   f"puis relancer l'init.",
                          {**detail, "correction": {"fichiers": files, "message": message},
                           "plan": {"action": "corriger"}})
            return 1
        # Registre des incidents résolus : correction connue du client appliquée sans Claude (une fois par incident),
        # puis relance de l'init pour vérification ; sinon incident nouveau, signalé comme tel
        match = cucumber_incidents.lookup(client, failure.get("step", ""), message or message_run,
                                          cucumber_incidents.version_of(profile))
        detail["incident"] = cucumber_incidents.line(match)
        if match.get("applicable") and (last.get("detail") or {}).get("incident_applique") != match["numero"]:
            applied = cucumber_incidents.apply(client, match["incident"], worktree, commit=False)
            changes = {rel: _read_text(os.path.join(worktree, *rel.split("/"))) for rel in applied["fichiers"]}
            refused = "" if applied["erreurs"] or not changes else deliver(
                changes, {}, f"Cucumber {client} : correction connue de l'incident n° {match['numero']} dans l'init")
            if not applied["erreurs"] and not refused and (not changes or compiled()):
                if changes:
                    write_patch()
                    detail["commit"] = pushed_line()
                simple_record(client, "init", "a_faire", f"Init en échec ({label}) : {applied['action']} — sans appel à "
                                                         f"Claude ; l'init va être relancée pour vérification.",
                              {**detail, "incident_applique": match["numero"], "plan": {"action": "lancer"}})
                return 1
            detail["incident"] += " — non applicable : " + (" ; ".join(applied["erreurs"]) or refused)[:200]
        simple_record(client, "init", "echec", f"Init en échec à cause de l'init ({label}) : {message_run} — "
                                               f"{detail['incident']}"[:600],
                      {**detail, "cause_echec": "init", "plan": {"action": "lancer"}})
        return 1
    simple_record(client, "init", "ok", f"Init verte sur {work} ({detail['tags']}).{pending}", detail)
    # Clear prouvé par ce run vert (route de l'application ou du socle KIS / init-data) : valide, gardé au profil
    cucumber_profile.record_proven_clear(client, decision.get("routes") or [], detail.get("build", ""),
                                         decision.get("preuves") or [], decision.get("motif", ""))
    print(f"[CUCUMBER INIT] Clear prouvé par l'init verte, enregistré dans le profil : "
          f"{', '.join(decision.get('routes') or []) or '—'}.")
    return 0


def check_promoted_regression(client: str, analysis: dict, build_params: dict = None, revert=None) -> dict:
    """
    Run importé sur la branche cible après une promotion de l'agent : échecs nouveaux (face au dernier run de la
    branche de travail promue) dans une feature touchée par les commits promus → commit d'annulation (git revert)
    poussé sans forcer. Une promotion n'est contrôlée qu'une fois. Renvoie {revert, motif} ({} si rien à contrôler).
    """
    profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    checked = {e.get("commit") for e in cucumber_delivery.events(client, ("controle_promotion",))}
    promotion = next((e for e in reversed(cucumber_delivery.events(client, ("promotion",)))
                      if e.get("commit") not in checked), None)
    if not profile.get("livraison_autonome") or not promotion or analysis.get("non_analyse"):
        return {}
    target = promotion.get("cible", "")
    params = build_params if build_params is not None else jenkins_tools.build_parameters(analysis.get("build", ""))
    values = {str(v).strip() for v in (params or {}).values()}
    if target not in values or promotion.get("branche") in values:
        return {}
    worktree = cucumber_tools.worktree_dir(client)
    previous = cucumber_import.load_analysis(client, promotion.get("run_branche")) if promotion.get("run_branche") \
        else {}
    touched = cucumber_delivery.touched_files(worktree, promotion.get("avant", ""), promotion.get("commit", ""))
    verdict = cucumber_delivery.regression_to_revert(previous, analysis, promotion, touched)
    out = {"revert": verdict["revert"], "motif": verdict["motif"]}
    if verdict["revert"]:
        revert = revert or (lambda: cucumber_delivery.revert_on_target(
            cucumber_tools.add_worktree(worktree, os.path.join(cucumber_tools.cache_dir(client), "worktree_livraison"),
                                        f"cucumber_{client}_livraison", f"origin/{target}", reset=True),
            target, promotion["avant"], promotion["commit"], verdict["motif"], client))
        done = revert()
        out.update(ok=done["ok"], commit=done.get("commit", ""), motif=f"{verdict['motif']} — {done['motif']}")
        cucumber_delivery.log_event(client, "annulation" if done["ok"] else "annulation_impossible", cible=target,
                                    commit=done.get("commit", ""), annule=promotion["commit"], motif=out["motif"],
                                    builds=[analysis.get("build", "")])
        print(f"[LIVRAISON] {'↩️ Promotion annulée' if done['ok'] else '⛔ Annulation impossible'} : {out['motif']}")
    cucumber_delivery.log_event(client, "controle_promotion", commit=promotion["commit"], motif=out["motif"],
                                builds=[analysis.get("build", "")])
    return out


def guard_corrections(client: str, state: dict, worktree: str, profile: dict, repository: str = "",
                      base_branch: str = "", client_root: str = "") -> dict:
    """
    Garde-fou de non-régression des lots « correction » d'un import (cucumber_guard) : deux runs complets lancés
    après les corrections, sinon corrections annulées. Rien tant que des lots de correction restent à faire.
    """
    marker = state.get("garde_fou_debut") or {}
    pending = [lot for lot in state.get("lots") or [] if lot.get("type") == "correction"
               and str(lot.get("import")) == str(marker.get("import")) and lot.get("statut") != "termine"]
    if not marker or pending:
        return {}
    reference = cucumber_import.load_analysis(client, marker["import"])
    cucumber_tools.save_state(client, state)
    result = cucumber_guard.guard(state, reference, worktree, marker["commit"],
                                  lambda: launch_full_run(client, profile, worktree, repository, base_branch,
                                                          client_root),
                                  os.path.join(cucumber_import.imports_dir(client), str(marker["import"])),
                                  cucumber_verify.agent_runs_tests())
    # Les imports des runs du garde-fou ont pu écrire l'état : on repart de lui, garde-fou ajouté
    saved = cucumber_tools.load_state(client)
    saved["garde_fou"] = state.get("garde_fou") or []
    if result.get("en_attente"):
        # Run complet non obtenu (environnement) : corrections gardées, garde-fou rejoué au prochain lancement
        saved["garde_fou_debut"] = marker
    else:
        saved.pop("garde_fou_debut", None)
    state.clear()
    state.update(saved)
    cucumber_tools.save_state(client, state)
    last = next((r for r in reversed(result.get("runs") or []) if r.get("import")), None)
    analysis = cucumber_import.load_analysis(client, last["import"] if last else marker["import"])
    bilan = cucumber_bilan.after_import(client, analysis, state, worktree)
    print(f"[GARDE-FOU] Bilan : {bilan['fichier']}")
    return result


def require_db_proof(results: list, prompt: str, fixed_values: dict, model: str, max_turns, run_dir: str,
                     effort: str, system_file: str, lot: dict, label: str, work_key: str, on_usage=None) -> list:
    """
    « non_couvert » pour donnée absente ou « non vérifiable » sans requête en base citée, alors que l'accès base est
    disponible : renvoyé UNE fois à l'agent (même lot, consigne cucumber_preuve_base) pour trouver la table dans le
    code, l'interroger et écrire le test ou prouver l'absence. Les résultats renvoyés remplacent les premiers.
    """
    creations = {r["id"]: cucumber_testability.missing_creation(r) for r in results or []}
    creations = {k: v for k, v in creations.items() if v}
    if not fixed_values.get("db_block") and not creations:
        return results
    pending = {r["id"]: cucumber_testability.missing_db_proof(r) for r in results or []}
    if not fixed_values.get("db_block"):
        pending = {}
    pending = {k: v for k, v in pending.items() if v}
    worktree = fixed_values.get("worktree") or ""

    def cited(result: dict) -> list:
        texts = [_read_text(os.path.join(worktree, *str(f).split("/")))
                 for f in result.get("fichiers") or [] if str(f).endswith(".feature") and worktree]
        return cucumber_testability.referenced_data_files(texts)
    references = {r["id"]: cucumber_testability.missing_reference_proof(r, cited(r)) for r in results or []}
    references = {k: v for k, v in references.items() if v and k not in pending} if fixed_values.get("db_block") else {}
    if not (pending or references or creations):
        return results
    if creations:
        print(f"[LOT {label}] 🛠️ {len(creations)} tâche(s) non couverte(s) faute de données ou de paramétrage à créer "
              f"({', '.join(creations)}) : création demandée à l'agent.")
    if pending:
        print(f"[LOT {label}] 🔎 {len(pending)} tâche(s) jugée(s) non couverte(s) pour une donnée absente sans requête "
              f"en base ({', '.join(pending)}) : vérification en base demandée à l'agent.")
    if references:
        print(f"[LOT {label}] 🔎 Fichiers de données sans codes vérifiés en base ({', '.join(references)}) : codes de "
              f"référence à reprendre de la base.")
    reference_text = ("Pour " + ", ".join(references) + ", tu as livré des fichiers de données ("
                      + " ; ".join(f"{k} : {', '.join(v)}" for k, v in references.items())
                      + ") sans requête en base citée : vérifie en base CHAQUE code de référence qu'ils contiennent "
                        "(site, donneur d'ordres, statut administratif, partenaire, article, emplacement…), remplace "
                        "tout code absent par un code existant et cohérent pris dans la base (inspire-toi des "
                        "enregistrements présents), et cite les requêtes (source « base »). Un fichier repris du "
                        "Standard (cité par ta feature, copié tel quel sinon) : écris-en TA version sous le dossier "
                        "de données du client, avec des codes vérifiés en base, au lieu de garder ses codes "
                        "(site VDA, donneur d'ordres SO-1… n'existent pas forcément chez le client).\n") if references else ""
    covered_text = ("Pour " + ", ".join(pending) + ", tu as conclu « non_couvert » en invoquant une donnée absente "
                    "ou « non vérifiable » (" + " ; ".join(f"{k} : {', '.join(v)}" for k, v in pending.items())
                    + ") sans requête en base : ce n'est pas accepté.\n") if pending else ""
    creation_text = ("Pour " + ", ".join(creations) + ", tu as renoncé faute de données ou de paramétrage ("
                     + " ; ".join(f"{k} : {', '.join(v)}" for k, v in creations.items())
                     + ") : ce n'est pas un blocage, c'est à toi de les créer. Paramétrage ou lien manquant en base "
                       "(ex. document sans échange associé) : trouve dans les endpoints du Standard celui qui le crée, "
                       "et le step qui l'appelle (ou écris-en un dans le projet), puis crée-le dans le Background, de "
                       "façon idempotente (lecture puis création si absent), avec des valeurs inspirées des "
                       "enregistrements existants. Fichiers de données manquants : écris les tiens sous le dossier "
                       "de données de la feature, à partir du modèle le plus proche, avec des codes vérifiés en base "
                       "(classeur .xlsm/.xlsx : " + fixed_values.get("donnees_tool", xlsm_command())
                     + " show / copy). Codes du jeu de test du Standard absents de l'environnement (site, emplacements, palette "
                       "ou support, poste de travail, donneur d'ordres, article…) : ce n'est pas un blocage, trouve "
                       "leurs ÉQUIVALENTS en base — pour chaque code, la table qui le stocke (Grep de l'entité dans "
                       "le code), une requête qui liste les enregistrements existants du même type (même type "
                       "d'emplacement, même zone, poste du même process…), puis choisis-en un, cohérent avec les "
                       "autres (même site, même donneur d'ordres) ; cite chaque requête et la correspondance "
                       "« code Standard → code client » dans « recherches ». « donnee_impossible » n'est accepté qu'avec les recherches d'endpoint et de "
                       "step citées dans sa preuve.\n") if creations else ""
    extra = render_prompt("cucumber_preuve_base", ids=", ".join(dict.fromkeys([*pending, *references, *creations])),
                          references=reference_text + creation_text, non_couverts=covered_text)
    pending = {**pending, **references, **creations}
    returncode, output, usage, limit_hit = run_cucumber_claude(prompt + extra, model, lot_tools(fixed_values),
                                                               max_turns, run_dir, effort, system_file,
                                                               lot.setdefault("base", []), "preuve en base")
    report_token_usage(work_key, "cucumber-lot-preuve-base", model, usage, len(prompt) + len(extra), returncode,
                       effort)
    if on_usage:
        on_usage(usage)
    again = cucumber_tools.parse_lot_result(output) if returncode == 0 and not limit_hit else None
    if not again:
        print(f"[LOT {label}] ⚠️ Vérification en base sans réponse exploitable : premiers résultats conservés.")
        return results
    by_id = {r["id"]: r for r in again if r.get("id") in pending}
    for spec_id, result in by_id.items():
        print(f"[LOT {label}] {spec_id} après vérification en base : {result.get('statut')}"
              + (f" — {result.get('resume')}" if result.get("resume") else ""))
    return [by_id.get(r["id"], r) for r in results]


NO_INIT_BLOCK = """=== ENVIRONNEMENT SANS INITIALISATION ===
L'option « Initialisation » est décochée : aucune init ni aucun clear n'est lancé avant tes tests ; l'environnement où
Jenkins les joue contient déjà les données du client.
- Une donnée, un document, un paramétrage, un besoin ou un champ personnalisé PRÉSENT dans la base de l'environnement
  (accès en lecture seule ci-dessus : vérifie-le par une requête) est DISPONIBLE : utilise-le tel quel, ne le recrée
  pas, et ne conclus jamais « donnee_impossible », « non livré » ni « non déployé » pour lui.
- Cite la requête et son résultat dans « recherches », source « base » (en plus des 6 sources ci-dessous).
- Ne crée dans le Background que ce qui manque réellement en base.
- Fichiers de données des tests : aucune init ne crée les codes du « PROFIL CLIENT » ; prends TOUS les codes de
  référence (site, donneur d'ordres, statut administratif…) dans la base, comme indiqué plus bas.
- Tes tests CRÉENT leurs propres objets métier (OP, commandes, UP, campagnes de lancement…) avec des codes uniques :
  n'utilise JAMAIS un objet métier existant du client (ex. « le premier OP à lancer du site »). Le prendre le consomme
  (campagne laissée en base, réserve épuisée) et rend le test dépendant de données qui changent. Seules les données de
  référence (site, donneur d'ordres, articles, stock, emplacements, transporteurs, paramétrage) sont reprises de la base.
- Aucun clear entre deux exécutions : les objets que tes tests CRÉENT (OP, commandes, UP, SSCC, palettes, besoins…)
  restent en base d'un run à l'autre ; un code fixe (ex. OP « SPEC-APB-1 ») échoue dès le 2e run (« already
  associated », « déjà existant »). Leurs codes doivent être UNIQUES à chaque exécution : cherche d'abord le mécanisme
  du Standard (Grep dans les steps : aléatoire, random, unique, horodat, timestamp, variable, contexte, ${, #{) ; sinon
  écris un step du projet qui copie le fichier de données sous target/ en suffixant ces codes par un identifiant du run,
  l'intègre comme le step du Standard, et garde les codes générés dans le contexte du scénario pour les steps suivants.

"""


def run_cucumber_client(args, work_key: str, local_client_repo: str, local_std_repo: str,
                        local_cucumber_std_repo: str, odatio_version: str, cucumber_repo_dir: str,
                        token_saving_rules: str, python_exe: str, workspace_dir: str) -> int:
    """
    Couverture Cucumber des spécifiques d'un client. Python fait tout le déterministe (inventaire, catalogues,
    extraits Jira, git, récapitulatif) ; Claude n'écrit que les tests, par lots, avec un appel neuf par lot.
    Reprise : les lots terminés (etat.json) ne sont pas refaits. Complément (--complete) : nouveaux lots ajoutés à
    la génération existante, sans repartir de la base. Renvoie le code de sortie.
    """
    client = args.client_name
    project = args.project.strip().upper()
    if args.server_log:
        return check_server_log(client, args.server_log, args.log_scenario)
    if args.import_run is not None or args.import_url:
        return run_cucumber_import(client, args.import_run or [], args.import_url, project)
    if args.patch_only:
        worktree = cucumber_tools.worktree_dir(client)
        base = cucumber_tools.base_ref(cucumber_repo_dir, args.cucumber_base_branch)
        subprocess.run(["git", "-C", worktree, "fetch", "-q", "origin"], capture_output=True)
        if not base or not os.path.exists(os.path.join(worktree, ".git")):
            print("[CUCUMBER] Aucun espace de travail ou branche d'intégration introuvable : rien à livrer.")
            return 2
        relocated = cucumber_stray.relocate(cucumber_tools.cache_dir(client), worktree)
        for source, target in relocated:
            print(f"[CUCUMBER] ⚠️ Fichier écrit hors du dépôt {source} → rapatrié dans le dépôt : {target}")
        if relocated:
            cucumber_tools._git(worktree, "add", "--", *[t for _, t in relocated])
            cucumber_tools._git(worktree, "commit", "-q", "-m",
                                f"Cucumber : {len(relocated)} fichier(s) de l'agent rapatrié(s) dans le dépôt")
        if local_cucumber_std_repo:
            deliver_std_data(client, worktree, local_cucumber_std_repo,
                             cucumber_profile.effective_profile(cucumber_profile.load_profile(client)))
        if cucumber_tools.write_patch(worktree, base, cucumber_tools.patch_path(client), client):
            print(f"[CUCUMBER] Patch régénéré (un commit, écart net avec {base}) : {cucumber_tools.patch_path(client)}")
            return 0
        print(f"[CUCUMBER] Rien à livrer par rapport à {base}.")
        return 2
    if args.fix_init_from_import:
        # Run de référence : le dernier import ; essai identique au précédent (même import, même branche de
        # travail, mêmes modules exclus) : dit, sans refaire la même analyse
        args.fix_init_from_import = reference_import(client, args.fix_init_from_import)
        # Registre des incidents résolus d'abord : correction connue appliquée sans Claude, relance sur verrouillage
        code = fix_init_known_incident(args, args.fix_init_from_import, cucumber_repo_dir)
        if code is not None:
            return code
        code = fix_init_excluded_modules(args, args.fix_init_from_import, cucumber_repo_dir)
        if code is not None:
            return code
        # Corrections connues (0 token) : attente de la bibliothèque à délai fixe dépassé
        code = fix_init_known_waits(args, args.fix_init_from_import, cucumber_repo_dir)
        if code is not None:
            return code
        profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
        work = (profile.get("verify_branch") or "").strip()
        key = {"import": args.fix_init_from_import, "branche": work,
               "commit": remote_branch_head(cucumber_repo_dir, work),
               "espace": cucumber_tools.rev_parse(cucumber_tools.worktree_dir(client), "HEAD")
               if os.path.isdir(cucumber_tools.worktree_dir(client)) else "",
               "exclus": sorted(cucumber_modules.excluded(profile))}
        state = cucumber_tools.load_state(client)
        last = state.get("essai_init") or {}
        if last.get("cle") == key and last.get("code") not in (0, None):
            init = cucumber_import.load_analysis(client, key["import"]).get("init_en_echec") or {}
            print(f"[CUCUMBER INIT] Aucune modification depuis le dernier essai ({last.get('date', '')[:16]}) : même "
                  f"import n° {key['import']}, même branche {work or '—'} @ {key['commit'][:8] or '—'}, mêmes modules "
                  f"exclus — même analyse non refaite.")
            print(f"[CUCUMBER INIT] ⛔ {init_failure_line(init, last.get('action') or 'aucune nouvelle action')}. "
                  f"Importez un nouveau run ou modifiez l'init avant de relancer.")
            return 1
        # Jobs KIS absents chez le client (« … pour KisJob ») : correction déterministe (0 token) avant toute autre
        code = fix_init_jobs(args, args.fix_init_from_import, cucumber_repo_dir, local_client_repo,
                             STD_READER[0] or local_std_repo, local_cucumber_std_repo, odatio_version)
        if code is None:
            code = fix_init_from_import(args, args.fix_init_from_import, local_cucumber_std_repo, odatio_version,
                                        token_saving_rules, python_exe, workspace_dir, cucumber_repo_dir)
        state = cucumber_tools.load_state(client)
        state["essai_init"] = {"cle": key, "code": code, "date": datetime.now().isoformat(timespec="seconds"),
                               "action": "analyse de l'échec et correction tentée"}
        cucumber_tools.save_state(client, state)
        return code
    if args.run_jenkins and args.run_dry:
        return preview_cucumber_jenkins(client, args.run_tags, args.cucumber_repo, args.cucumber_base_branch,
                                        not args.run_no_push, args.run_branch)
    if args.run_jenkins:
        code = run_cucumber_jenkins(client, args.run_tags, project, args.cucumber_repo, args.cucumber_base_branch,
                                    local_client_repo, not args.run_no_push, args.run_branch)
        if code != 2 and not args.run_no_push:
            # Échecs dus à l'agent : boucle de correction autonome avec agent-dev-tool-savoye (processus détaché)
            cucumber_boucle_run.declencher(client, sys.argv[1:])
        return code
    base = cucumber_tools.base_ref(cucumber_repo_dir, args.cucumber_base_branch)
    if not base:
        print(f"❌ Branche '{args.cucumber_base_branch}' introuvable dans {cucumber_repo_dir}.")
        if args.detect_only:
            cucumber_detection.save_error(client, f"branche '{args.cucumber_base_branch}' introuvable dans "
                                                  f"{args.cucumber_repo}")
        return 2
    if args.detect_only:
        subprocess.run(["git", "-C", cucumber_repo_dir, "fetch", "origin", "--prune"], capture_output=True)
        base = cucumber_tools.base_ref(cucumber_repo_dir, args.cucumber_base_branch)
        commits = cucumber_detection.repo_commits(local_client_repo, cucumber_repo_dir, base, local_cucumber_std_repo)
        if not args.detect_force and cucumber_detection.up_to_date(client, cucumber_detection.fingerprint(commits)):
            print(f"[CUCUMBER DÉTECTION] Commits inchangés ({cucumber_detection.fingerprint(commits)}) : détection "
                  f"en cache conservée.")
            return 0
    if args.init_only:
        return run_cucumber_init(args, local_client_repo, local_cucumber_std_repo, cucumber_repo_dir, base,
                                 odatio_version)
    if args.health_only:
        return run_cucumber_health(client, local_cucumber_std_repo, cucumber_repo_dir, base, project)
    if args.align_library:
        subprocess.run(["git", "-C", cucumber_repo_dir, "fetch", "origin", "--prune"], capture_output=True)
        aligned = align_library(client, cucumber_repo_dir, base, local_cucumber_std_repo, args.cucumber_repo,
                                local_client_repo, project, force=True)
        return 0 if aligned.get("livree") or not aligned.get("casse") else 1
    if args.java21:
        result = run_java21_migration(client, cucumber_repo_dir, args.cucumber_base_branch, local_cucumber_std_repo,
                                      args.cucumber_repo, project, parse_environment(args.java21_avant),
                                      parse_environment(args.java21_apres))
        return 0 if result.get("verdict") and not result["verdict"]["regression"] else 1
    if args.module_tag.strip():
        subprocess.run(["git", "-C", cucumber_repo_dir, "fetch", "origin", "--prune"], capture_output=True)
        return retag_module(client, cucumber_repo_dir, base, args.module_tag.strip().upper(), args.module_tag_restore)
    if args.profile_only:
        subprocess.run(["git", "-C", cucumber_repo_dir, "fetch", "origin", "--prune"], capture_output=True)
        return 0 if detect_cucumber_profile(client, cucumber_repo_dir, base, local_cucumber_std_repo,
                                            odatio_version, local_client_repo) else 1
    complete_state = cucumber_tools.load_state(client) if args.complete else {}
    if args.complete and not complete_state.get("lots"):
        print("❌ Aucune génération à compléter : lancez d'abord une génération.")
        return 2
    reprise_state = cucumber_tools.load_state(client) if args.reprise else {}
    if args.reprise and not (reprise_state.get("lots") and args.specifics):
        print("❌ Reprise impossible : aucune génération existante, ou --specifics absent.")
        return 2
    resume_state = cucumber_tools.load_state(client) if args.resume and not args.complete else {}
    if args.resume and not args.complete and not cucumber_tools.pending_lots(resume_state):
        print("[CUCUMBER] Aucun lot à reprendre.")
        return 0
    if args.fix_client_tags:
        return fix_client_tags(client, local_cucumber_std_repo)
    if not (args.inventory_only or args.detect_only):
        # Environnement de l'agent contrôlé avant tout lot, sans rien modifier : un problème = aucun lot lancé
        compile_cmd = os.getenv("CUCUMBER_COMPILE_CMD")
        compile_cmd = cucumber_tools.DEFAULT_COMPILE_CMD if compile_cmd is None else compile_cmd.strip()
        problems = cucumber_preflight.check(local_client_repo, compile_cmd, local_cucumber_std_repo,
                                            cucumber_tools.outside_inventory)
        if problems:
            for problem in problems:
                print(f"{CUCUMBER_ENV_PREFIX} {problem}")
            requested = ([i.strip() for i in args.specifics.split(",") if i.strip()] if args.specifics else
                         [i for lot in cucumber_tools.pending_lots(resume_state) for i in lot["ids"]] if resume_state
                         else cucumber_tools.completable_specifics(complete_state) if complete_state else [])
            cucumber_results.record_interruption(client, requested, problems[0], "corriger l'environnement puis "
                                                 "relancer" if len(problems) == 1 else
                                                 f"corriger les {len(problems)} problèmes d'environnement signalés, "
                                                 f"puis relancer")
            print(f"[CUCUMBER] ⛔ Génération interrompue avant tout lot : {len(problems)} problème(s) "
                  f"d'environnement ; aucun lot lancé, l'état des tâches est inchangé.")
            return 3

    # 1. Pré-calculs (0 token). Reprise ou sélection faite sur un inventaire : celui-ci est réutilisé tel quel
    subprocess.run(["git", "-C", cucumber_repo_dir, "fetch", "origin", "--prune"], capture_output=True)
    inventory = cucumber_tools.load_inventory(client) if (resume_state or complete_state or args.specifics) else {}
    started = time.time()
    if inventory.get("specifiques"):
        print(f"[CUCUMBER] Inventaire du {inventory['genere_le'].replace('T', ' ')} réutilisé.")
        # Inventaire antérieur au rapprochement avec les tests et endpoints Standard : complété sans le refaire ;
        # complément : rapprochement refait (synonymes, CUCUMBER_STD_MATCH_MIN à jour)
        if complete_state or any("tests_std" not in s for s in inventory["specifiques"]):
            cucumber_tools.attach_std_tests(inventory, local_cucumber_std_repo, odatio_version)
        # Versions Standard des fichiers overridés (inventaire antérieur : complétées si la référence est connue)
        cucumber_tools.export_sources(inventory)
        if "initialiseurs" not in inventory:
            inventory["initialiseurs"] = cucumber_initializers.find_initializers(inventory)
        if any("endpoints_std" not in s for s in inventory["specifiques"]):
            cucumber_tools.attach_endpoints(inventory, local_std_repo, cucumber_tools.standard_endpoints(
                local_cucumber_std_repo, odatio_version))
        cucumber_tools.save_inventory(client, inventory)
    else:
        print("[CUCUMBER] Inventaire des spécifiques, catalogues et extraits Jira...")
        inventory = cucumber_tools.prepare(client, local_client_repo, local_std_repo, local_cucumber_std_repo,
                                           odatio_version, cucumber_repo_dir, base,
                                           cucumber_jira_tickets(client, args.application))
    # Recettes de test applicables et steps Standard candidats de chaque spécifique (0 token), recalculés à chaque
    # exécution
    with_recipes = cucumber_tools.attach_recipes(inventory, local_cucumber_std_repo)
    std_endpoints = cucumber_tools.standard_endpoints(local_cucumber_std_repo, odatio_version)
    with_candidates = cucumber_tools.attach_candidate_steps(inventory, inventory["catalogue_standard"]["steps_std"],
                                                            std_endpoints)
    # Processus Studio : la version DÉPLOYÉE dans la base des tests fait foi, pas le dépôt git (0 token)
    align_studio_on_test_database(client, inventory)
    # Parties modifiées des customized.xml, injectées dans le prompt des lots (0 token)
    with_studio = cucumber_tools.attach_studio_excerpts(
        inventory, _env_int("CUCUMBER_INLINE_STUDIO_LINES", cucumber_tools.DEFAULT_INLINE_STUDIO_LINES))
    cucumber_tools.save_inventory(client, inventory)
    specifics = {s["id"]: s for s in inventory["specifiques"]}
    # Tâches d'un module exclu du périmètre testé (« Données du projet ») : ni proposées, ni générées, ni corrigées
    scope = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
    out_of_scope = {i: cucumber_modules.task_excluded(s, scope) for i, s in specifics.items()}
    out_of_scope = {i: m for i, m in out_of_scope.items() if m}
    if out_of_scope:
        specifics = {i: s for i, s in specifics.items() if i not in out_of_scope}
        print(f"[CUCUMBER] {len(out_of_scope)} tâche(s) hors périmètre (module exclu : "
              f"{', '.join(sorted(set(out_of_scope.values())))}) écartée(s) de la génération et de la correction.")
    counts = {}
    for spec in specifics.values():
        counts[spec["couverture"]] = counts.get(spec["couverture"], 0) + 1
    print(f"[CUCUMBER] {len(specifics)} spécifique(s) en {time.time() - started:.0f} s : "
          + ", ".join(f"{n} {k}" for k, n in sorted(counts.items()))
          + f" — {cucumber_tools.inventory_path(client)}")
    recipes_file = cucumber_tools.recipes_path()
    print(f"[CUCUMBER] Recettes de test : {with_recipes} spécifique(s) concerné(s)"
          + (f" ({recipes_file})" if recipes_file else " (aucun fichier de recettes)"))
    print(f"[CUCUMBER] Steps Standard candidats : {with_candidates} spécifique(s) concerné(s) ; parties modifiées "
          f"de processus Studio : {with_studio} fichier(s)")
    if args.detect_only:
        try:
            facts = detect_init_facts(client, cucumber_repo_dir, base, local_cucumber_std_repo, odatio_version,
                                      local_client_repo)
        except RuntimeError as e:
            print(f"[CUCUMBER DÉTECTION] ❌ {e}")
            cucumber_detection.save_error(client, str(e))
            return 1
        cucumber_detection.save_result(client, commits, facts)
        print_init_status(client, facts)
        # Valeurs connues des 6 sources, puis rétro-analyse de la testabilité des tâches « non couvertes »
        profile = cucumber_profile.effective_profile(cucumber_profile.load_profile(client))
        index = cucumber_testability.known_values(
            client, profile, cucumber_tools.load_inventory(client), cucumber_profile.base_worktree_dir(client),
            std_features_dir(local_cucumber_std_repo), cucumber_testability.document_paths(client))
        cucumber_testability.save_index(client, index)
        # Liens ticket ↔ tâche vérifiés (commit qui modifie ses fichiers, référence explicite) : titres métier
        links = cucumber_coverage.verify_ticket_links(client, inventory, local_client_repo,
                                                      cucumber_tools.cached_tickets(client, max_age_s=10 ** 9) or [],
                                                      jira_tools.fetch_summaries)
        print(f"[CUCUMBER DÉTECTION] Tickets Jira liés de façon vérifiée : {sum(map(len, links.values()))} "
              f"lien(s) sur {len(links)} tâche(s)")
        # Tous les tests du dépôt client (écrits ou non par l'agent), lus sur la branche du job, et leurs rattachements
        tests = cucumber_links.refresh(client, cucumber_repo_dir, profile, inventory,
                                       {i: [l["cle"] for l in ls] for i, ls in links.items()},
                                       args.cucumber_base_branch)
        resolved = cucumber_links.resolve(tests["features"], cucumber_links.load_confirmations(client))
        print(f"[CUCUMBER DÉTECTION] Tests existants sur {tests['branche'] or '?'} : {len(tests['features'])} "
              f"feature(s), {sum(f['scenarios'] for f in tests['features'])} scénario(s) actif(s) ; "
              f"{len(resolved['rattachees'])} rattachée(s) à {len(resolved['par_tache'])} tâche(s), "
              f"{len(resolved['non_rattachees'])} non rattachée(s)")
        if cucumber_tools.load_state(client).get("lots"):
            retro = cucumber_testability.retro(client, index=index, profile=profile)
            print(f"[CUCUMBER TESTABILITÉ] {cucumber_testability.retro_line(retro)}")
        # Bibliothèque Cucumber du pom en retard sur la version du client : montée (coche activée par défaut)
        maybe_align_library(client, cucumber_repo_dir, base, local_cucumber_std_repo, args.cucumber_repo,
                            local_client_repo, project)
        return 0
    if args.inventory_only:
        detect_cucumber_profile(client, cucumber_repo_dir, base, local_cucumber_std_repo, odatio_version,
                                local_client_repo)
        share_knowledge(inventory_markdown(client, specifics), project, "cucumber-inventaire",
                        f"Inventaire des spécifiques {client}", client=client, tags=["cucumber"],
                        depots=knowledge_tools.repo_commits(cucumber_repo_dir))
        return 0

    # Tâches « partielles » de la vue Couverture (rapprochement partiel, scénarios faibles), calculées sur la
    # génération en cours : leur lot doit tester l'EFFET, pas la configuration
    partial = cucumber_coverage.partial_ids(cucumber_coverage.coverage_rows(client, inventory))
    # 2. Lots : complément, reprise, sélection explicite ou, par défaut, tous les spécifiques non couverts ou partiels
    if complete_state and args.from_import:
        state = complete_state
        analysis = cucumber_import.load_analysis(client, args.from_import)
        if analysis.get("non_analyse") or not analysis.get("propositions"):
            print(f"[CUCUMBER] Import n° {args.from_import} : " + (analysis.get("non_analyse") or
                  "aucune correction proposée (ou import inconnu)") + ".")
            return 0
        # Fonctionnalités choisies (IHM, --specifics) : seuls les scénarios de leurs fichiers .feature sont corrigés
        wanted = [i.strip() for i in (args.specifics or "").split(",") if i.strip()]
        files = cucumber_tools.spec_feature_files(state, wanted) if wanted else None
        new_lots = cucumber_import.add_correction_lots(state, analysis, files)
        print(f"[CUCUMBER] Import n° {args.from_import} : {len(new_lots)} lot(s) « correction » ajouté(s) ("
              f"{sum(len(lot['corrections']) for lot in new_lots)} scénario(s)), lots précédents conservés.")
    elif reprise_state:
        # Relance d'un spécifique déjà généré : son test existant est repris (vérifié puis corrigé), jamais régénéré
        state = reprise_state
        wanted = [i for i in (x.strip() for x in args.specifics.split(",")) if i in specifics]
        marked = cucumber_tools.mark_reprise(state, wanted)
        for spec_id in marked["verts"]:
            print(f"[CUCUMBER] ✅ {spec_id} — {specifics[spec_id]['libelle']} : test déjà vert, non relancé.")
        for spec_id in marked["sans_objet"]:
            print(f"[CUCUMBER] ▫️ {spec_id} — {specifics[spec_id]['libelle']} : sans objet prouvé, non généré.")
        if marked["reprises"]:
            print(f"[CUCUMBER] Reprise du test existant : lot(s) {', '.join(map(str, marked['reprises']))} "
                  f"(vérification puis correction, aucune régénération).")
        if marked["absents"]:
            added = cucumber_tools.add_completion_lots(state, marked["absents"], _batch_size(args),
                                                       specifics)
            print(f"[CUCUMBER] Sans test écrit, générés en complément : {', '.join(marked['absents'])} (lot(s) "
                  f"{', '.join(str(lot['numero']) for lot in added)}).")
        if not marked["reprises"] and not marked["absents"]:
            cucumber_tools.save_state(client, state)
            print("[CUCUMBER] Rien à reprendre : tests déjà verts.")
            return 0
    elif complete_state:
        state = complete_state
        cucumber_tools.drop_excluded(state, specifics)
        wanted = [i.strip() for i in args.specifics.split(",") if i.strip()] if args.specifics else \
            cucumber_tools.completable_specifics(state)
        unknown = [i for i in wanted if i not in specifics]
        if unknown:
            print(f"⚠️ Spécifiques inconnus ignorés : {', '.join(unknown)}")
        wanted = [i for i in wanted if i in specifics]
        # Relance en complément d'une génération pas encore livrée : les lots terminés depuis la dernière promotion
        # ne sont pas refaits, ceux en attente sont repris tels quels (pas de lot en double)
        for cancelled, origin, ids in cucumber_tools.restore_unstarted_duplicates(state):
            print(f"[CUCUMBER] Lot {cancelled} annulé : {', '.join(ids)} déjà traité(s) au lot {origin} (terminé, pas "
                  f"encore livré).")
        # Version validée : les scénarios rouges du dernier run complet sont corrigés AVANT tout nouveau spécifique
        stabilisation = cucumber_import.stabilisation_lots(client, state)
        if stabilisation:
            print(f"[CUCUMBER] Version validée : {len(stabilisation)} lot(s) « correction » du run complet n° "
                  f"{stabilisation[0]['import']} placés avant les nouveaux spécifiques ("
                  f"{sum(len(lot['corrections']) for lot in stabilisation)} scénario(s) rouge(s)).")
        queued = {i: lot["numero"] for lot in cucumber_tools.pending_lots(state) for i in lot["ids"]}
        done = {i: n for i, n in cucumber_tools.recently_done(state).items() if i not in queued}
        if args.specifics:
            for i in [i for i in wanted if i in done]:
                print(f"[CUCUMBER] {i} — {specifics[i]['libelle']} : déjà traité au lot {done[i]} (terminé, pas encore "
                      f"livré), non refait — « Reprendre » sur ce lot pour le relancer.")
            for i in [i for i in wanted if i in queued and i not in done]:
                print(f"[CUCUMBER] {i} — {specifics[i]['libelle']} : déjà en attente au lot {queued[i]}, repris tel "
                      f"quel.")
            wanted = [i for i in wanted if i not in done and i not in queued]
        if not wanted:
            if cucumber_tools.pending_lots(state):
                print(f"[CUCUMBER] Complément : aucun nouveau lot ; {len(cucumber_tools.pending_lots(state))} lot(s) "
                      f"non terminé(s) repris.")
            else:
                cucumber_tools.save_state(client, state)
                print("[CUCUMBER] Aucun spécifique à compléter.")
                return 0
        previous = cucumber_tools.latest_results(state)
        if wanted:
            print(f"[CUCUMBER] Complément : {len(wanted)} spécifique(s) à reprendre :")
        for i in wanted:
            reason = " ".join(((previous.get(i) or {}).get("raison") or "").split())
            print(f"  - {i} — {specifics[i]['libelle']}" + (f" : {reason[:160]}" if reason else ""))
        # Tri sans token : un élément Studio sans logique propre ne part jamais dans un lot Claude
        wanted, sorted_out = cucumber_tools.presort(wanted, specifics)
        if sorted_out:
            sorted_lot = cucumber_tools.add_sorted_lot(state, sorted_out)
            cucumber_results.record_lot(state, sorted_lot)
            print(f"[CUCUMBER] Tri sans appel Claude (lot {sorted_lot['numero']}) : " + " ; ".join(
                f"{r['id']} — {r['raison']}" for r in sorted_out))
        if not wanted and not cucumber_tools.pending_lots(state):
            cucumber_tools.save_state(client, state)
            print("[CUCUMBER] Aucun spécifique à confier à un lot Claude.")
            return 0
        if wanted:
            new_lots = cucumber_tools.add_completion_lots(state, wanted, _batch_size(args),
                                                          specifics)
            others = len(cucumber_tools.pending_lots(state)) - len(new_lots)
            print(f"[CUCUMBER] Complément : lot(s) {new_lots[0]['numero']} à {new_lots[-1]['numero']} ajouté(s), "
                  f"lots précédents et commits conservés"
                  + (f" ; {others} lot(s) non terminé(s) repris aussi." if others else "."))
    elif resume_state:
        state = resume_state
        dropped = cucumber_tools.drop_excluded(state, specifics)
        if dropped:
            print(f"[CUCUMBER] {len(dropped)} spécifique(s) absent(s) de l'inventaire actuel retiré(s) des lots.")
        print(f"[CUCUMBER] Reprise : {len(cucumber_tools.pending_lots(state))} lot(s) restant(s).")
    else:
        wanted = [i.strip() for i in args.specifics.split(",") if i.strip()] if args.specifics else [
            i for i, s in specifics.items() if s["couverture"] in ("non_couvert", "partiel")]
        unknown = [i for i in wanted if i not in specifics]
        if unknown:
            print(f"⚠️ Spécifiques inconnus ignorés : {', '.join(unknown)}")
        wanted = [i for i in wanted if i in specifics]
        if not wanted:
            print("[CUCUMBER] Aucun spécifique à traiter.")
            return 0
        # Tri Python (0 token) : listeners / événements sans logique propre, spécifiques purement techniques
        remaining, sorted_out = cucumber_tools.presort(wanted, specifics)
        if sorted_out:
            indirect = sum(1 for r in sorted_out if r["statut"] == "couvert_indirectement")
            print(f"[CUCUMBER] Tri sans appel Claude : {indirect} couvert(s) indirectement (listener / événement "
                  f"sans logique propre), {len(sorted_out) - indirect} technique(s) non couvert(s).")
        # Lots regroupés par test Standard principal puis par domaine ; libellés réunis en un seul lot
        lots = cucumber_tools.make_lots(remaining, _batch_size(args), specifics)
        if sorted_out:
            lots.append(cucumber_tools.presort_lot(sorted_out, len(lots) + 1))
        state = {"client": client, "debut": datetime.now().isoformat(timespec="seconds"), "base": base,
                 "lots": lots}
        # Étapes de l'onglet « Cucumber » simplifié : conservées d'une génération à l'autre
        kept_steps = cucumber_tools.load_state(client).get("simple")
        if kept_steps:
            state["simple"] = kept_steps
        for sorted_lot in (lot for lot in lots if lot.get("tri")):
            cucumber_results.record_lot(state, sorted_lot)
        if cucumber_tools.load_state(client).get("lots"):
            print("⚠️ Nouvelle génération : les lots précédents (worktree, commits, etat.json) sont écrasés.")
    state["partiels"] = sorted(set(state.get("partiels") or []) | {i for lot in cucumber_tools.pending_lots(state)
                                                                    for i in lot["ids"] if i in partial})
    # Analyse statique d'anticipation (0 token) avant toute génération : fonctionnalités à risque signalées
    anticipation = run_anticipation(client, local_client_repo)
    for lot in cucumber_tools.pending_lots(state):
        for spec_id in lot["ids"]:
            for reason in (anticipation.get("a_risque") or {}).get(spec_id, [])[:3]:
                print(f"[ANTICIPATION] ⚠️ {spec_id} à risque avant génération : {reason}")
    # Branche des tests choisie explicitement (IHM, --cucumber-base-branch) : elle remplace celle d'une génération
    # reprise ou complétée, sinon le worktree resterait synchronisé sur l'ancienne branche (ex. v1.5 → v1.9)
    switched = cucumber_tools.switch_base(state, base, cucumber_tools.explicit_option("--cucumber-base-branch"))
    if switched:
        print(f"[CUCUMBER] Branche des tests changée : {switched} → {base} (choix explicite ; vérification et "
              f"livraison partent désormais de {base}).")
    try:
        worktree = cucumber_tools.prepare_worktree(cucumber_repo_dir, client, state["base"], reset=not (resume_state or complete_state or reprise_state))
        # Espace figé des étapes Dépôt / Initialisation : jamais visible pendant les lots (fausse référence pour l'IA)
        cucumber_tools.drop_version_worktree(cucumber_repo_dir, client)
    except RuntimeError as e:
        print(f"❌ {e}")
        return 2
    if args.from_import or resume_state or complete_state or reprise_state:
        # Correction d'un run, reprise ou complément : l'espace de travail est remis sur la branche réelle lue par
        # Jenkins (scénarios écrits ou corrigés hors de l'agent compris) ; sur un conflit, la branche l'emporte
        subprocess.run(["git", "-C", worktree, "fetch", "-q", "origin"], capture_output=True)
        problem = cucumber_failures.sync_with_branch(
            worktree, state["base"],
            lambda kept: print(f"[CUCUMBER] Version de {state['base']} retenue sur conflit (corrections faites "
                               f"depuis, jamais écrasées) : {', '.join(kept)}"))
        print(f"[CUCUMBER] ⚠️ Espace de travail non synchronisé avec {state['base']} : {problem}" if problem else
              f"[CUCUMBER] Espace de travail synchronisé avec {state['base']} (branche lue par Jenkins).")
    # Fichiers égarés par l'agent hors du dépôt lors des générations précédentes : rapatriés s'ils sont plus récents
    for source, target in cucumber_stray.relocate(cucumber_tools.cache_dir(client), worktree):
        print(f"[CUCUMBER] ⚠️ Fichier écrit hors du dépôt {source} → rapatrié dans le dépôt : {target}")
    # Autonomie : décisions techniques restées en attente (données de test) prises par l'agent
    for done in cucumber_decisions.auto_resolve_pending(client, worktree, state["base"]):
        print(f"[CUCUMBER] 🤖 Décision en attente prise par l'agent ({cucumber_decisions.TYPES[done['type']]}) : "
              f"{done['proposition']}")
        cucumber_decisions.sync_state(state, done)
    cucumber_tools.save_state(client, state)

    catalogue = inventory["catalogue_standard"]
    std_java = cucumber_tools.standard_java_catalogue(local_cucumber_std_repo, odatio_version)
    # Code des Step Definitions du Standard (injecté par step candidat) et copie lisible de ses sources de test
    step_code = cucumber_tools.std_step_code(local_cucumber_std_repo, odatio_version)
    # Référence des contrôles de pertinence (steps, scénarios et endpoints du Standard), calculée une fois
    reference = cucumber_verify.std_reference(local_cucumber_std_repo, std_endpoints)
    # Profil client (0 token) : conventions détectées dans le worktree, surchargées par la saisie et le dépôt
    profile = cucumber_profile.client_profile(client, worktree, state["base"], local_cucumber_std_repo,
                                              std_java.get("runners", []), odatio_version, local_client_repo)
    print_profile(profile)
    # Moyen d'exécution des niveaux 2 et 3 (job Jenkins avec patch, job lisant la branche de travail, commande
    # locale, ou aucun)
    verify_mode, verify_message = cucumber_verify.execution_mode(profile, args.cucumber_base_branch)
    print(f"[CUCUMBER] Vérification par exécution : {verify_message}.")
    unverified_status = "non_verifie"
    # Job Jenkins : même dépôt client et mêmes commits de base que l'exécution locale ; job sans patch : branche de
    # travail du profil et dépôt client
    verify_sources = (cucumber_verify.branch_sources(profile, args.cucumber_repo) if verify_mode == "branche" else
                      cucumber_verify.job_sources(
                          args.cucumber_repo, args.cucumber_base_branch,
                          cucumber_tools.rev_parse(worktree, state["base"]),
                          cucumber_tools.rev_parse(local_cucumber_std_repo, "HEAD")))
    # Bibliothèque de steps plus ancienne que le serveur : écarts du catalogue aligné, interrogés par Grep par les lots
    gap_file = ""
    if profile["library_version"] and profile["server_version"] and cucumber_checks.compare_versions(
            profile["library_version"], profile["server_version"]) < 0:
        gap_file = cucumber_versions.library_gap_file(local_cucumber_std_repo, profile["library_version"])
        print(f"[CUCUMBER PROFIL] Écarts du catalogue avec la bibliothèque {profile['library_version']} : "
              f"{gap_file or 'référence de la bibliothèque introuvable dans le dépôt Standard'}")
    no_init = getattr(args, "no_init", False)
    rebuilt_warning = ""
    init_tags = "" if no_init else (profile["init_tags"] or cucumber_verify.init_tags())
    if no_init:
        print("[CUCUMBER] Option « Initialisation » décochée : aucune init lancée, les lots sont jugés sur les données "
              "déjà présentes dans l'environnement.")
        rebuilt_warning = cucumber_simple.client_no_init_warning(client)
        if rebuilt_warning:
            print(f"[CUCUMBER] ⚠️ {rebuilt_warning}")
    # Contrôle de l'initialisation du client (init_tags du profil) avant les lots : en échec, les lots ne sont pas
    # jugés. Ce build ne prépare rien (environnement remonté à chaque build) : l'init est rejouée dans chaque run de
    # vérification d'un lot, dans le même build que ses scénarios (cucumber_verify.verify_lot)
    if profile["verify_branch"]:
        print(f"[CUCUMBER] Vérification sur la branche {profile['verify_branch']} (paramètre "
              f"{profile['verify_branch_param'] or cucumber_profile.DEFAULT_VERIFY_BRANCH_PARAM}) : le worktree y est "
              f"commité et poussé avant chaque vérification.")
        if verify_mode and not (resume_state or complete_state or args.from_import):
            # Nouvelle génération : branche de travail recréée depuis la branche de base (worktree remis à zéro),
            # jamais fusionnée avec les essais précédents ; refusé si elle porte une init absente de la base
            done, line = cucumber_checks.replace_verify_branch(
                worktree, profile["verify_branch"],
                (state["base"].split("/", 1)[-1], profile.get("branche_cible") or ""),
                profile.get("init_features_tous") or profile.get("init_features") or [])
            print(f"[CUCUMBER] {'🌱' if done else '⚠️'} Branche de travail : {line}")
    branch_error = (cucumber_checks.push_for_verification(
        worktree, profile["verify_branch"], f"Cucumber coverage of {client} specifics - initialisation")[0]
                    if verify_mode and profile["verify_branch"] and init_tags and cucumber_tools.pending_lots(state)
                    else "")
    if branch_error:
        print(f"[CUCUMBER] ⛔ Initialisation non vérifiée : {branch_error}")
    # Init déjà vérifiée verte avec les mêmes fichiers d'init et la même référence : pas de build (ni de restauration)
    # séparé, l'init est rejouée en tête du build de chaque lot (lot non jugé si elle échoue)
    init_print = init_fingerprint(worktree, profile)
    if (verify_mode and init_tags and cucumber_tools.pending_lots(state) and not branch_error
            and (state.get("init") or {}).get("ok") and (state.get("init") or {}).get("empreinte") == init_print):
        print(f"[CUCUMBER] ✅ Initialisation déjà vérifiée ({state['init'].get('build', '')}) avec les mêmes fichiers "
              f"et la même référence : pas de build séparé, elle est rejouée dans le build de chaque lot.")
    elif verify_mode and init_tags and cucumber_tools.pending_lots(state) and not branch_error:
        init_base, init_sources = state["base"], verify_sources
        if profile["verify_branch"]:
            init_base = cucumber_tools.rev_parse(worktree, "HEAD")
            init_sources = {**verify_sources, "CUCUMBER_SPEC_COMMIT": init_base,
                            profile["verify_branch_param"] or cucumber_profile.DEFAULT_VERIFY_BRANCH_PARAM:
                                profile["verify_branch"]}
        init = cucumber_verify.run_init(verify_mode, worktree, init_base,
                                        lambda: cucumber_tools.build_dir(client, worktree, local_cucumber_std_repo),
                                        init_tags, init_sources)
        print(f"[CUCUMBER] {'✅' if init['ok'] else '🌐'} {init['message']}" + (f" ({init['build']})" if init["build"]
                                                                               else ""))
        if not init["ok"]:
            # Init en échec dans les compléments écrits par l'agent : il les corrige lui-même (et eux seuls), puis
            # rejoue l'init seule ; au plus CUCUMBER_INIT_FIX_ATTEMPTS tentatives
            init = fix_own_init(client, worktree, init, verify_mode, init_tags, verify_sources, profile, state,
                                local_cucumber_std_repo, std_java, step_code, token_saving_rules, python_exe,
                                workspace_dir, work_key)
        # Dernier résultat connu de l'init (parcours de l'onglet, étape Projet)
        state["init"] = {**init, "date": datetime.now().isoformat(timespec="seconds"), "empreinte": init_print}
        cucumber_tools.save_state(client, state)
        if not init["ok"]:
            verify_mode, verify_message, unverified_status = "", init["message"], "environnement"
    # Connaissances partagées du client (couverture, santé, à revoir, runs importés...), dans la partie fixe des lots
    shared = consult_knowledge(project, client=client, tags=["cucumber"])
    # Codes de données déjà écrits dans les features (règle « données uniques par feature ») : fichier réécrit avant
    # chaque lot, même chemin (le prompt système des lots reste en cache)
    used_codes_file = os.path.join(cucumber_tools.cache_dir(client), cucumber_data_isolation.USED_CODES_FILE)
    isolation_init = profile.get("init_features_tous") or profile.get("init_features") or []
    if cucumber_data_isolation.enabled():
        cucumber_data_isolation.write_used_codes(used_codes_file, worktree, isolation_init)
    fixed_values = {
        "client_name": client, "token_saving_rules": token_saving_rules,
        # Adresse de livraison de test (profil, sinon défaut de l'agent) et données de référentiel jamais inventées :
        # prompt système des lots et prompts de correction
        "donnees_test": cucumber_test_data.prompt_block(profile) + cucumber_lessons.prompt_block(client)
        + test_selection_block(client, worktree) + cleanup_block()
        + (cucumber_data_isolation.prompt_block(used_codes_file) if cucumber_data_isolation.enabled() else ""),
        "knowledge_block": f"\n{shared['bloc']}\n" if shared["bloc"] else "",
        # Documentation développeur ODATiO (lecture seule) : partie variable des lots, corrections et revue (le prompt
        # système des lots, en cache, n'en dépend pas)
        "odatio_docs_block": odatio_docs_block(sys.executable, "cucumber"),
        # Accès base en lecture seule de tous les lots et de leurs corrections (--db-schema), journalisé par lot
        # Base de l'environnement où Jenkins joue les tests (CUCUMBER_DB_*), à défaut la base DB_*
        "db_block": build_db_block(args.db_schema.strip(), python_exe, workspace_dir,
                                   step="generate-cucumber-client", profile="cucumber"),
        # Logs applicatifs de l'environnement de test (groundcover), en lecture seule
        "logs_block": build_logs_block(python_exe, workspace_dir),
        # Option « Initialisation » décochée : les données déjà présentes dans la base de l'environnement font foi
        "environnement_block": (NO_INIT_BLOCK + (f"\nATTENTION : {rebuilt_warning}\n" if rebuilt_warning else ""))
        if no_init else "",
        # Classeurs de données (.xlsm/.xlsx) : lecture et copie adaptée par l'agent (binaire, non éditable par Edit)
        "donnees_tool": xlsm_command(),
        "catalogue_std": catalogue["catalogue_std"], "steps_std": catalogue["steps_std"],
        "features_std": catalogue["features_std"],
        "examples": ", ".join(f"'{e}'" for e in catalogue["examples"]) or "aucun",
        "couverture_existante": inventory["couverture_existante"], "cucumber_repo": args.cucumber_repo,
        "inventaire": cucumber_tools.inventory_path(client),
        "worktree": worktree, "java_std": std_java["java_std"], "endpoints_std": std_endpoints["fichier"],
        "consignes": cucumber_verify.project_guidelines(client),
        "steps_example": std_java["steps_example"] or "aucune", "runner_example": std_java["runner_example"] or "aucun",
        # Conventions du dépôt client, tirées du profil (contrôlées après chaque lot)
        "features_root": profile["features_root"], "client_tag": profile["tag_client"],
        "tag_a_revoir": cucumber_a_revoir.a_revoir_tag(),
        # Seul clear autorisé pour purger l'environnement (profil client)
        "clear_name": cucumber_init.clear_name(profile) or "(non renseigné dans le profil client)",
        # Valeurs connues des 6 sources (profil, init, initializers, dépôt client, Standard, documents) : Grep avant
        # de déclarer une donnée manquante
        "valeurs_connues": write_known_values(client, profile, inventory, worktree, local_cucumber_std_repo),
        "sources_std": step_code["sources"],
    }
    # Initialisation du client vue par les lots : features d'init et codes de référence du profil
    client_init = cucumber_profile.init_view(profile)
    conventions = cucumber_profile.conventions(profile)
    # Sans init : les codes des fichiers de données du Standard (site VDA…) n'existent pas dans l'environnement
    conventions["sans_init"] = bool(no_init)
    # Compléments d'init corrigés par l'agent pendant cette génération : sortis des fichiers protégés (livrés)
    own_init = set((state.get("init_corrigee") or {}).get("fichiers") or [])
    if own_init:
        conventions["protected_files"] = [p for p in conventions.get("protected_files") or [] if p not in own_init]
    # Longueur maximale du code de chaque entité (modèles des dépôts serveur), contrôlée après chaque lot (9b)
    code_lengths = cucumber_rules.code_length_index(client, [local_std_repo, local_client_repo])
    print(f"[CUCUMBER] Longueurs des codes : {len(code_lengths)} entité(s) trouvée(s) dans les modèles "
          f"(défaut {cucumber_rules.DEFAULT_CODE_LENGTH} caractères sinon).")
    # Runner contrôlé avant le premier lot : sa correction éventuelle est livrée avec le premier lot
    runner_check = cucumber_tools.client_java_context(client, worktree, std_java, conventions)
    print(f"[CUCUMBER] Runner et glue : {runner_check['runner_status']}")
    # Contrôle du runner avant le premier lot, repris dans le récapitulatif avec sa modification éventuelle (point 8)
    state["runner"] = {"consigne": runner_check["runner_status"],
                       "chemin": (runner_check.get("runner") or {}).get("path", "")}
    # Contenu injecté : partie fixe (en tête, identique pour tous les lots) et extraits du lot, chacun borné
    inline_max = _env_int("CUCUMBER_INLINE_MAX_CHARS", cucumber_tools.DEFAULT_INLINE_MAX_CHARS)
    recipe_examples = [r["exemple_local"] for s in specifics.values() for r in s.get("recettes") or []
                       if r.get("exemple_local")]
    model = os.getenv("CLAUDE_MODEL_CUCUMBER", "").strip() or "sonnet"
    effort = claude_effort("CLAUDE_EFFORT_CUCUMBER")
    fix_plan = cucumber_fix_plan(model, 1)
    budget = cucumber_budget()
    print(f"[CUCUMBER] Modèle Claude : {model} | Effort : {effort or 'défaut de Claude Code'} "
          f"(revue : {cucumber_fix_effort()} ; correction de compilation : {fix_plan[0][0]}, effort "
          f"{fix_plan[0][1]}" + (f", dernière tentative {model}" if len(fix_plan) > 1 else "") + ")"
          f" | Session allégée : {'oui' if lean_session() else 'non (CLAUDE_LEAN_SESSION=0)'}"
          f" | Budget par appel : {budget + ' $' if budget else 'aucun'}")
    max_turns = str(_env_int("CUCUMBER_MAX_TURNS", DEFAULT_CUCUMBER_MAX_TURNS))
    run_dir = cucumber_tools.cache_dir(client)
    # Variable absente : compilation par défaut ; présente mais vide : pas de compilation
    compile_cmd = os.getenv("CUCUMBER_COMPILE_CMD")
    compile_cmd = cucumber_tools.DEFAULT_COMPILE_CMD if compile_cmd is None else compile_cmd.strip()
    # Dry-run strict par défaut : un step non défini est une erreur de lot (CUCUMBER_DRY_RUN=0 pour le désactiver)
    dry_run_cmd = "" if os.getenv("CUCUMBER_DRY_RUN", "1").strip() == "0" else cucumber_tools.DEFAULT_DRY_RUN_CMD
    # Compilation par l'agent lui-même pendant le lot (CUCUMBER_AGENT_COMPILE, défaut 1 dès qu'on compile)
    agent_compile = ""
    if compile_cmd and os.getenv("CUCUMBER_AGENT_COMPILE", "1").strip() != "0":
        cucumber_compile.write_context(client, worktree, local_cucumber_std_repo, compile_cmd)
        agent_compile = f'"{python_exe}" "{COMPILE_TOOL}" {client}'
    fixed_values["compilation_agent"] = agent_compilation_block(agent_compile)
    print(f"[CUCUMBER] Compilation par l'agent pendant les lots : "
          f"{'oui' if agent_compile else 'non (CUCUMBER_AGENT_COMPILE=0 ou pas de CUCUMBER_COMPILE_CMD)'} | "
          f"code de {len(step_code['steps'])} step(s) Standard disponible ; sources : {step_code['sources']}")
    total = {"tokens_entree": 0, "cache_ecrit": 0, "cache_lu": 0, "tokens_sortie": 0, "cout_usd": 0.0, "tours": 0}
    lots = state["lots"]
    exit_code = 0
    # Début de cette exécution : lots qu'elle a traités (fin ≥ ce moment), pour la décision du run complet
    execution_start = datetime.now().isoformat(timespec="seconds")

    def add_usage(lot: dict, usage: dict) -> None:
        tokens = lot.setdefault("tokens", {})
        for key in total:
            value = (usage or {}).get(key)
            if isinstance(value, (int, float)):
                total[key] += value
                tokens[key] = (tokens.get(key) or 0) + value

    # Garde-fou de non-régression : point de départ des corrections d'un import, annulées si les runs complets
    # lancés après elles ne comptent pas strictement moins d'échecs, ou comptent un nouvel échec
    if args.from_import and complete_state and not state.get("garde_fou_debut") and any(
            lot.get("type") == "correction" and str(lot.get("import")) == str(args.from_import)
            and lot.get("statut") != "termine" for lot in state.get("lots") or []):
        state["garde_fou_debut"] = {"import": args.from_import, "commit": cucumber_tools.rev_parse(worktree, "HEAD")}
        cucumber_tools.save_state(client, state)

    # Changement de version du client : réglages prouvés de l'ancienne version reportés, revalidés par un run d'init
    # AVANT toute génération ; un échec est un écart de version (ancien réglage et sa preuve), rien n'est généré
    if any(lot.get("statut") not in ("termine", "exclu") for lot in lots) and not revalidate_version(
            client, profile, worktree, args.cucumber_repo, verify_mode, no_init):
        return 1
    # Aucune route HTTP sans preuve : index des routes REST de la version testée (Standard à sa version, client à
    # la version choisie) et routes des fonctions de la bibliothèque du pom, construit une fois (cache par commit)
    routes_context = None
    if any(lot.get("statut") not in ("termine", "exclu") for lot in lots):
        routes_context = cucumber_routes.prepare(
            client, STD_LOCAL_ROOT[0], local_client_repo, odatio_version, cucumber_tools.CLIENT_VERSION_REF[0],
            local_cucumber_std_repo, conventions.get("library_version", ""))
    # 3. Un appel Claude neuf par lot, puis compilation (et correction) en Python ; commit après chaque lot
    processed = 0
    # Prévention : colonnes de DataTable du Standard par step, contrôlées par l'agent pendant qu'il écrit
    cucumber_prevention.write_columns(client, reference.get("colonnes_par_step"))
    for lot in lots:
        if lot.get("statut") in ("termine", "exclu"):
            continue
        if args.max_lots and processed >= args.max_lots:
            print(f"\n[CUCUMBER] --max-lots {args.max_lots} atteint : {len(cucumber_tools.pending_lots(state))} lot(s) "
                  f"restant(s), à reprendre.")
            break
        processed += 1
        lot_specs = [{**specifics[i], "partiel": i in (state.get("partiels") or [])} for i in lot["ids"] if i in specifics]
        label = f"{lot['numero']}/{len(lots)}"
        print(f"\n[LOT {label}] " + " ; ".join(s["libelle"] for s in lot_specs))
        java = cucumber_tools.client_java_context(client, worktree, std_java, conventions)
        context = {"init": client_init, "java": java, "conventions": conventions, "reference": reference,
                   "longueurs": code_lengths, "init_tags": init_tags, "routes": routes_context}
        # Plafond de coût par exécution de lot (cucumber_cost) : appels bornés au budget restant
        cucumber_cost.start_lot(lot)
        CURRENT_LOT["lot"] = lot
        lot.pop("blocage_environnement", None)
        state.pop("arret_environnement", None)
        just_written = False  # lot écrit par cette exécution (génération) : son premier contrôle est relevé
        if lot.get("type") == "correction" and lot.get("resultats") is None:
            # Lot « correction » d'un import : scénarios existants, aucune génération
            results = []
            lot.setdefault("tokens", {})
            files = run_correction_lot(lot, label, worktree, {**fixed_values, **java}, model, work_key, run_dir,
                                       lambda usage: add_usage(lot, usage))
        elif lot.get("statut") in ("erreur_compilation", "decision_humaine", cucumber_tools.REPRISE) \
                and lot.get("resultats") is not None:
            # Reprise d'un lot écrit mais qui ne compilait pas, ou arrêté pour décision humaine : correction et
            # vérification seules
            results, files = lot["resultats"], lot.get("fichiers") or []
            print(f"[LOT {label}] Reprise de la correction et de la vérification ({len(files)} fichier(s)).")
        else:
            just_written = True
            if cucumber_data_isolation.enabled():
                # Codes des lots précédents compris
                cucumber_data_isolation.write_used_codes(used_codes_file, worktree, isolation_init)
            # Exemple du lot : la feature Standard la mieux classée, à défaut les exemples globaux
            example = cucumber_tools.lot_example(lot_specs)
            values = {**fixed_values, "examples": f"'{example}'"} if example else fixed_values
            # Partie fixe (prompt système, en cache d'un lot à l'autre) puis partie propre au lot (message)
            references, inlined = cucumber_tools.fixed_references(
                catalogue["catalogue_std"], std_java["steps_example"], recipe_examples, inline_max)
            java_values = {k: java[k] for k in ("java_client", "package_steps", "package_support", "class_suffix")}
            system_prompt = render_prompt("cucumber_client_lot_systeme", **fixed_values, **java_values,
                                          references_injectees=references, max_turns=max_turns,
                                          tour_alerte=warning_turn(int(max_turns)))
            system_file = os.path.join(run_dir, f"prompt_systeme_lot_{lot['numero']}.md")
            with open(system_file, "w", encoding="utf-8") as f:
                f.write(system_prompt)
            prompt = render_prompt("cucumber_client_lot", **values, **java_values, runner_status=java["runner_status"],
                                   competences=skills.prompt_block("cucumber-correction", " ".join(
                                       f"{s.get('libelle', '')} {s.get('dossier', '')}" for s in lot_specs)),
                                   runner_block=cucumber_tools.runner_block(std_java["runner_example"],
                                                                            java["runner_status"], inline_max),
                                   lot_block=cucumber_tools.lot_block(
                                       lot_specs, inline_max, inlined, step_code,
                                       _env_int("CUCUMBER_INLINE_STEP_CODE_CHARS",
                                                cucumber_tools.DEFAULT_INLINE_STEP_CODE_CHARS)),
                                   profil_block="\n".join(filter(None, [
                                       cucumber_profile.profile_block(profile, gap_file=gap_file,
                                                                      known=cucumber_testability.load_index(client)),
                                       cucumber_testability.answers_block(profile)])),
                                   memoire=cucumber_spec_memory.block(client, lot["ids"], cucumber_cost.load(client)),
                                   prevention=cucumber_prevention.block(client, reference.get("colonnes_par_step")),
                                   lot_label=label)
            # Accès limité au dossier de travail du client (worktree, sources, extraits Jira) et aux catalogues
            returncode, output, usage, limit_hit = run_cucumber_claude(prompt, model, lot_tools(fixed_values),
                                                                       max_turns, run_dir, effort, system_file,
                                                                       lot.setdefault("base", []), "écriture")
            report_token_usage(work_key, "cucumber-lot", model, usage, len(system_prompt) + len(prompt), returncode,
                               effort)
            lot["tokens"] = {}
            lot["cout_debut"] = 0.0
            add_usage(lot, usage)
            # Session du lot, reprise par la revue et les corrections (CUCUMBER_RESUME_SESSION)
            lot.update(session=(usage or {}).get("session_id", ""), modele=model, effort=effort, systeme=system_file)
            cucumber_cost.record_context(lot, usage)
            results = cucumber_tools.parse_lot_result(output)
            if returncode != 0 or limit_hit or results is None:
                # Rien n'est commité : le worktree revient au dernier lot, la reprise repart d'un état propre
                cucumber_tools.discard_lot(worktree)
                lot.update(statut="echec", commit=lot.get("commit", False),
                           fin=datetime.now().isoformat(timespec="seconds"),
                           erreur=("plafond de l'exécution atteint" if limit_hit and cucumber_cost.RUN["plafond"]
                                   else "quota atteint" if limit_hit else "budget atteint" if budget_hit(usage)
                                   else f"code {returncode}" if returncode != 0 else "JSON final absent ou invalide"))
                cucumber_tools.save_state(client, state)
                print(f"[LOT {label}] ❌ Échec ({lot['erreur']}) : fichiers du lot annulés, relancez avec « Reprendre ».")
                exit_code = 1
                # Budget : propre à cet appel, les lots suivants sont tentés ; sinon (quota, erreur) arrêt
                if lot["erreur"] == "budget atteint":
                    continue
                break
            results = require_db_proof(results, prompt, fixed_values, model, max_turns, run_dir, effort, system_file,
                                       lot, label, work_key, lambda usage: add_usage(lot, usage))
            files = cucumber_tools.lot_files(worktree, results)
            for result in results:
                for constat in result["constats"]:
                    print(f"[LOT {label}] Constat {result['id']} — {cucumber_tools.constat_line(constat)}")
                    # Test jugé tautologique (et écart spécification / code si le code ne fait pas foi) : soumis à
                    # une décision humaine ; sinon l'écart reste un constat du bilan
                    if not cucumber_decisions.autonomous() and (
                            constat["type"] == "tautologique" or (constat["type"] == "ecart_spec_code"
                                                                  and cucumber_arbitrage.policy() == "decision")):
                        cucumber_decisions.propose(
                            client, constat["type"], f"{specifics.get(result['id'], {}).get('libelle', result['id'])}"
                            f" : {constat['detail']}", spec=result["id"], lot=lot["numero"],
                            fichier=constat.get("fichier", ""))
            # Contrôles de pertinence en Python, puis une revue bornée des seuls scénarios signalés
            review_cucumber_lot(lot, lot_specs, label, worktree, files, results, reference,
                                {**fixed_values, **java}, model, work_key, run_dir, lambda usage: add_usage(lot, usage))
            # Identifiant stable et tags @agent_<client>_<lot>[_<n>] de chaque scénario, pour l'exécuter seul
            new_scenarios = lot["indicateurs"]["scenarios"]
            lot["tags"] = cucumber_verify.tag_scenarios(worktree, new_scenarios, client, lot["numero"])
            spec_of = {cucumber_verify.scenario_id(s["fichier"], s["titre"]): s["spec"] for s in new_scenarios}
            lot["types"] = {tag: specifics.get(spec_of.get(identifier), {}).get("type", "")
                            for tag, identifier in lot["tags"].items()}
            files = list(dict.fromkeys(files + cucumber_tools.lot_files(worktree, [])))

        check = {"ok": True}
        if files:
            # Fichiers des features (0 token, données du Standard copiées), puis compilation si configurée
            check = verify_cucumber_lot(client, label, worktree, state["base"], local_cucumber_std_repo, files,
                                        compile_cmd, dry_run_cmd, {**fixed_values, **java}, model, work_key, run_dir,
                                        lambda usage: add_usage(lot, usage), inspired_of(results), context,
                                        lot.setdefault("base", []), lot, first_check=just_written)
            files = list(dict.fromkeys(files + cucumber_tools.lot_files(worktree, [])))
        # Niveaux 2 et 3 : exécution sur le client, contre-épreuves, correction bornée, retrait des scénarios faibles
        if lot.get("tags") and (check["ok"] or check.get("environnement")):
            verify_execution_lot(lot, lot_specs, label, worktree, state["base"], files, results, verify_mode,
                                 verify_message, client, local_cucumber_std_repo, compile_cmd, dry_run_cmd,
                                 {**fixed_values, **java}, model, work_key, run_dir,
                                 lambda usage: add_usage(lot, usage), verify_sources, unverified_status, context)
            files = list(dict.fromkeys(files + cucumber_tools.lot_files(worktree, [])))
        elif verify_mode and (check["ok"] or check.get("environnement")) and any(
                r.get("statut") == "couvert" for r in results or []):
            # Test écrit, exécution possible, mais aucun scénario du lot identifié : aucun run lancé — erreur de
            # l'agent, jamais un simple « non vérifié »
            lot["execution"] = {"mode": "aucun", "erreur_agent": True, "message": cucumber_bilan.NO_RUN_ERROR}
            print(f"[LOT {label}] ❌ {cucumber_bilan.NO_RUN_ERROR}")
        # A_REVOIR.md du dépôt client (défauts détectés, scénarios désactivés ou faibles, arrêts), livré avec le lot
        if lot.get("arret"):
            lot["statut"] = "decision_humaine"
        if cucumber_a_revoir.write_a_revoir(worktree, state, specifics):
            print(f"[LOT {label}] {cucumber_a_revoir.A_REVOIR_FILE} mis à jour.")
        # Défauts du code client prouvés par les tests : rapport pour l'équipe projet, livré avec le lot
        if cucumber_correctifs.write(worktree, state, client):
            print(f"[LOT {label}] 📝 {cucumber_correctifs.CORRECTIFS_FILE} mis à jour : correctifs à prévoir côté "
                  f"projet ({len(cucumber_correctifs.defects(state))} défaut(s)).")
        # Commit même en erreur de compilation, pour ne rien perdre ; fichiers de test ignorés par le .gitignore du
        # client ajoutés de force, puis aucun fichier ne doit rester hors du commit
        forced = cucumber_checks.ignored_test_files(worktree)
        for rel in forced:
            print(f"[LOT {label}] ⚠️ Fichier ignoré par le .gitignore du dépôt client, ajouté de force au commit : {rel}")
        # Lot de correction : message structuré (cause, correction, run d'origine, tâches, lancé par)
        message = cucumber_delivery.commit_message(
            lot, cucumber_import.load_analysis(client, lot["import"]),
            {i: (specifics.get(i) or {}).get("libelle", "") for i in [lot.get("spec_correction"), *lot["ids"]] if i},
            client) if lot.get("type") == "correction" and lot.get("import") else ""
        committed = cucumber_tools.commit_lot(worktree, client, lot["numero"], forced, message)
        outside = cucumber_checks.uncommitted_files(worktree)
        if outside:
            print(f"[LOT {label}] ❌ {len(outside)} fichier(s) hors du commit (absents du patch) : "
                  f"{', '.join(outside[:10])}")
        lot["hors_commit"] = outside
        # Empreinte des entrées de chaque tâche (code, profil client, réponses) : pas de relance inutile
        for result in results:
            if result.get("id") in specifics:
                result["entrees"] = cucumber_testability.task_inputs(specifics[result["id"]], profile)
        lot.update(resultats=results, fichiers=files, commit=committed or lot.get("commit", False),
                   fin=datetime.now().isoformat(timespec="seconds"),
                   verification={k: check.get(k) for k in ("ok", "etape", "erreurs", "environnement")} if files
                   else None)
        # Résultat obligatoire de la génération de chaque tâche du lot (carte de la tâche)
        cucumber_results.record_lot(state, lot)
        # Mémoire par spécifique (causes ouvertes, pistes écartées, hypothèses, décisions) pour la génération suivante
        cucumber_spec_memory.record_lot(client, lot, state.get("generations"),
                                        {i: (specifics.get(i) or {}).get("libelle", "") for i in lot["ids"]})
        # Coût de cette exécution du lot, cumulé par spécifique (conservé d'une génération à l'autre)
        lot["cout_execution"] = round(cucumber_cost.run_cost(lot), 4)
        cumulated = cucumber_cost.record_lot_run(client, lot, state.get("debut", ""))
        CURRENT_LOT["lot"] = None
        print(f"[LOT {label}] 💰 Coût de cette exécution : {lot['cout_execution']:.2f} $"
              + (f" (plafond {cucumber_cost.lot_budget():g} $ atteint)" if lot.get("plafond_cout") else "")
              + " ; cumul : " + ", ".join(f"{i} {float((cumulated.get(i) or {}).get('total') or 0):.2f} $"
                                        for i in lot["ids"] if i in cumulated) + ".")
        if lot.get("type") == "correction":
            # Résultat explicite de chaque échec corrigé : correction (diff, patch) ou diagnostic nécessaire
            for item in cucumber_failures.record_correction(cucumber_import.imports_dir(client), lot, worktree):
                print(f"[LOT {label}] {cucumber_failures.CATEGORIES[item['categorie']]} — {item['titre']} : "
                      f"{item['cause']}")
        if not check["ok"] and not check.get("environnement"):
            lot.update(statut="erreur_compilation", erreur=f"{check['etape']} : {check['erreurs'][0]}"[:300])
            cucumber_tools.save_state(client, state)
            print(f"[LOT {label}] ⚠️ Erreur de {check['etape']} persistante ({len(check['erreurs'])} erreur(s)), "
                  f"commit fait quand même : « Reprendre » relancera la correction.")
            if check.get("quota"):
                break
            continue
        if lot.get("arret"):
            cucumber_tools.save_state(client, state)
            print(f"[LOT {label}] ✋ Génération arrêtée pour décision humaine (voir "
                  f"{cucumber_a_revoir.A_REVOIR_FILE}) : « Reprendre » relancera la correction et la vérification "
                  f"de ce lot.")
            exit_code = 1
            break
        if check["ok"] and compile_cmd and files:
            # Tout le worktree compile : les lots précédents restés en erreur de compilation sont corrigés
            for other in lots:
                if other.get("statut") == "erreur_compilation" and (other.get("verification") or {}).get(
                        "etape") == "compilation":
                    other.update(statut="termine", verification={**other["verification"], "ok": True, "erreurs": []})
                    other.pop("erreur", None)
        lot.pop("erreur", None)
        lot["statut"] = "termine"
        cucumber_tools.save_state(client, state)
        # Bilan sans contradiction : « couvert » = vérifié vert et probant ; fichiers écrits comptés réellement
        verified = ("" if not files else " — compilation non vérifiée (environnement Maven)"
                    if check.get("environnement") else f" — {check['etape']} OK")
        outcome = cucumber_bilan.lot_outcome(lot, results, files, committed, len(lot_specs))
        # Coût du lot : part due aux recherches en base (une commande = un tour), erreurs comprises
        base_share = cucumber_bilan.db_share(lot.get("base") or [], lot.get("tokens") or {})
        lot["bilan"] = {**{k: v for k, v in outcome.items() if k != "ligne"}, "base": base_share}
        cucumber_tools.save_state(client, state)
        print(f"[LOT {label}] {outcome['ligne']}{verified}.")
        if fixed_values["db_block"]:
            print(f"[LOT {label}] Base consultée : {db_summary(lot.get('base') or [])}.")
            print(f"[LOT {label}] Coût des recherches en base : {base_share['ligne']}.")
        if lot.get("blocage_environnement") and cucumber_decisions.validated_version():
            # Version validée : une cause hors test prouvée sur un scénario (après un essai avec d'autres données)
            # va au rapport « À corriger » ; les autres lots continuent (l'init en échec, elle, arrête toujours)
            for block in lot["blocage_environnement"]:
                lot.setdefault("correction", {}).setdefault("constats", []).append({
                    "type": "a_corriger", "detail": f"{block['scenario']} : blocage hors test prouvé",
                    "fichier": block["scenario"].split("::")[0], "preuve": block["preuve"][:300],
                    "certitude": "prouvé", "correction": block["action"]})
                print(f"[LOT {label}] 📋 {block['scenario']} : blocage hors test signalé au rapport « À corriger » ; "
                      f"la génération continue (version validée).")
            cucumber_tools.save_state(client, state)
        elif lot.get("blocage_environnement"):
            # Cause hors test PROUVÉE : l'environnement est commun à tous les lots, la génération s'arrête
            others = [other["numero"] for other in cucumber_tools.pending_lots(state)]
            print(f"[CUCUMBER] ⛔ Génération arrêtée : blocage d'environnement prouvé au lot {lot['numero']}"
                  + (f" ; lot(s) {', '.join(map(str, others))} non lancé(s)" if others else "") + ".")
            for block in lot["blocage_environnement"]:
                print(f"    - {block['scenario']} : {block['preuve'][:300]}")
                print(f"      Action à faire : {block['action']}")
            state["arret_environnement"] = {"lot": lot["numero"], "blocages": lot["blocage_environnement"],
                                            "date": datetime.now().isoformat(timespec="seconds")}
            cucumber_tools.save_state(client, state)
            exit_code = 1
            break

    # 4. Patch et récapitulatif, produits en Python ; « couvert_indirectement » vérifié sur l'ensemble des lots
    requalified = cucumber_tools.requalify_indirect(state, inventory)
    if requalified:
        print(f"[CUCUMBER] {len(requalified)} spécifique(s) « couvert_indirectement » requalifié(s) non couvert(s) "
              f"(spécifique cité non couvert) : {', '.join(requalified)}")
    if not check_cucumber_selection(client, worktree, local_cucumber_std_repo, profile, state,
                                    dry_run_cmd if compile_cmd else ""):
        exit_code = 1
    guarded = guard_corrections(client, state, worktree, profile, args.cucumber_repo, args.cucumber_base_branch,
                                local_client_repo)
    if guarded and not guarded["ok"]:
        exit_code = 1
    patch_file = cucumber_tools.patch_path(client)
    # Fichiers de l'init globale modifiés par la génération : erreur bloquante, aucun patch livré
    own_init = set((state.get("init_corrigee") or {}).get("fichiers") or [])
    protected = cucumber_checks.check_protected_files(worktree, state["base"],
                                                      [p for p in profile["protected_files"] if p not in own_init],
                                                      restore=False)
    if own_init:
        print(f"[CUCUMBER] ⚠️ Compléments d'initialisation corrigés par l'agent (dans le patch, à relire en premier) : "
              f"{', '.join(sorted(own_init))}")
    state["fichiers_proteges_touches"] = [e.split(" : ", 1)[0] for e in protected["erreurs"]]
    temporary = cucumber_diagnostic.temporary_steps(worktree)
    state["steps_temporaires"] = temporary
    cucumber_tools.save_state(client, state)
    waiting = [t for lot in lots for t in lot.get("diagnostics_en_attente") or []]
    if temporary and set(temporary) <= set(waiting):
        print(f"\n[CUCUMBER] ⏳ Patch non mis à jour : {len(temporary)} step(s) de diagnostic temporaire en attente "
              f"du prochain run (retirés après son import) ; le patch précédent, sans diagnostic, est conservé.")
    elif temporary:
        if os.path.exists(patch_file):
            os.remove(patch_file)
        print(f"\n[CUCUMBER] ⛔ Patch non produit : {len(temporary)} step(s) "
              f"{cucumber_diagnostic.TEMP_PREFIX} encore présent(s) (diagnostic temporaire non retiré) :")
        print("\n".join(f"    {t}" for t in temporary))
        exit_code = 1
    elif protected["erreurs"]:
        if os.path.exists(patch_file):
            os.remove(patch_file)
        print(f"\n[CUCUMBER] ⛔ Patch non produit : {len(protected['erreurs'])} fichier(s) de l'init globale "
              f"modifié(s).")
        print("\n".join(f"    {e}" for e in protected["erreurs"]))
        exit_code = 1
    elif module_traces := cucumber_modules.traces(cucumber_modules.worktree_features(worktree), profile):
        # Module décoché : aucune feature active ne doit plus le référencer (clear, tag d'init, step)
        if os.path.exists(patch_file):
            os.remove(patch_file)
        print(f"\n[CUCUMBER] ⛔ Patch non produit : {len(module_traces)} trace(s) d'un module décoché dans des "
              f"features actives — appliquez le nettoyage du module (« Données du projet », Modules testés) :")
        print("\n".join(f"    {e}" for e in module_traces[:30]))
        exit_code = 1
    elif deliver_std_data(client, worktree, local_cucumber_std_repo, profile, no_init) is not None and (
            blocking := check_delivery(client, worktree, state, profile, local_cucumber_std_repo)):
        if os.path.exists(patch_file):
            os.remove(patch_file)
        print(f"\n[CUCUMBER] ⛔ Patch non produit : {len(blocking)} défaut(s) de données dans les features livrées "
              f"(fichier lu absent, création non rejouable, donnée utilisée jamais créée) :")
        print("\n".join(f"    {e}" for e in blocking[:30]))
        exit_code = 1
    elif deliver_std_data(client, worktree, local_cucumber_std_repo, profile, no_init) is not None and \
            cucumber_tools.write_patch(worktree, state["base"], patch_file, client):
        print(f"\n[CUCUMBER] Patch généré : {patch_file}")
        missing = cucumber_checks.check_patch_files(worktree, state["base"], patch_file, client)
        if missing:
            print(f"[CUCUMBER] ❌ {len(missing)} fichier(s) absent(s) du patch :")
            print("\n".join(f"    {e}" for e in missing))
            exit_code = 1
    else:
        print("\n[CUCUMBER] Aucun test écrit : pas de patch.")
    if QUOTA["atteint"] and os.path.exists(patch_file):
        # Lot inachevé faute de quota : les runs complets ne pourraient que constater ses échecs (restauration et
        # run de livraison pour rien) ; « Reprendre » finit le lot puis livre
        print("[LIVRAISON] ⏸ Livraison non lancée : "
              + (f"plafond de l'exécution ({cucumber_cost.run_budget():g} $) atteint pendant la génération, le lot "
                 "n'est pas fini — « Reprendre » finira le lot puis livrera." if cucumber_cost.RUN["plafond"] else
                 "quota Claude atteint pendant la génération, le lot n'est pas fini — « Reprendre » après la "
                 "réinitialisation du quota finira le lot puis livrera."))
        exit_code = 1
    elif exit_code == 0 and os.path.exists(patch_file):
        # Livraison autonome (profil) : push de la branche de travail, run complet, promotion si non-régression.
        # Run complet groupé : différé tant que le lot n'a pas touché de code partagé (seuils de lots et d'heures) ;
        # les runs du garde-fou des corrections, déjà obtenus, sont toujours utilisés
        due, reason = (True, "") if guarded or not profile.get("livraison_autonome") else             full_run_decision(state, worktree, profile)
        unfinished = [] if guarded else cucumber_delivery.unfinished_execution(lots, execution_start)
        if due and unfinished:
            # Aucun lot abouti (erreur de fichiers, de compilation…) : ~45 min de run complet pour ne rien promouvoir
            due, reason = False, (f"run complet non lancé : aucun lot de cette exécution n'a abouti (lot(s) "
                                  f"{', '.join(map(str, unfinished))} en erreur, rien de vérifié)")
        if due:
            if reason:
                print(f"[LIVRAISON] Run complet lancé : {reason}.")
            state.pop("livraison_differee", None)
            autonomous_delivery(client, state, worktree, profile, guarded, args.cucumber_repo,
                                args.cucumber_base_branch, local_client_repo, project)
        else:
            print(f"[LIVRAISON] ⏭ {reason}. Promotion au prochain run complet groupé (CUCUMBER_RUN_COMPLET=lot pour "
                  f"l'ancien comportement).")
            state["livraison_differee"] = {"date": datetime.now().isoformat(timespec="seconds"), "motif": reason,
                                           "commit": cucumber_tools.rev_parse(worktree, "HEAD")}
            cucumber_tools.save_state(client, state)
    coverage_file = cucumber_tools.write_coverage_summary(client, inventory, state)
    print(f"[CUCUMBER] Récapitulatif : {coverage_file}")
    cucumber_spare.wait_all(print)
    # Connaissances partagées : un document de couverture par génération (pas par lot) et l'A_REVOIR.md livré
    cucumber_knowledge = {"client": client, "tags": ["cucumber"], "sources": shared["documents"],
                          "depots": knowledge_tools.repo_commits(worktree, local_cucumber_std_repo)}
    share_file(coverage_file, project, "cucumber-couverture", f"Couverture Cucumber {client}", **cucumber_knowledge)
    share_file(os.path.join(worktree, cucumber_a_revoir.A_REVOIR_FILE), project, "cucumber-a-revoir",
               f"À revoir Cucumber {client}", **cucumber_knowledge)
    share_file(os.path.join(worktree, cucumber_correctifs.CORRECTIFS_FILE), project, "cucumber-correctifs",
               f"Correctifs à prévoir {client}", **cucumber_knowledge)
    not_compiling = [lot for lot in lots if lot.get("statut") == "erreur_compilation"]
    if not_compiling:
        # Statut historique « erreur_compilation » : l'étape réelle (compilation, fichiers, données…) est affichée
        kinds = sorted({(lot.get("verification") or {}).get("etape") or "compilation" for lot in not_compiling})
        print(f"[CUCUMBER] ⚠️ Lot(s) en erreur ({', '.join(kinds)}), commités tels quels : "
              f"{', '.join(str(lot['numero']) for lot in not_compiling)} (« Reprendre » relance leur correction).")
        exit_code = 1
    cost = f"{total['cout_usd']:.4f} $" if total["cout_usd"] else "?"
    print(f"[TOKENS TOTAL] entrée={total['tokens_entree']} | cache écrit={total['cache_ecrit']} | "
          f"cache lu={total['cache_lu']} | sortie={total['tokens_sortie']} | coût={cost}")
    return exit_code


def finalize_postmerge(args, source_issue: str, summary: str, description_file: str,
                       workspace_dir: str, run_started_at: float, agent_output: str, knowledge: dict = None) -> bool:
    """
    Contrôle le résultat de l'agent : ticket SPEC créé, patch attaché. Rattrape ce que l'agent
    n'a pas fait (création depuis la description, pièce jointe manquante) puis capitalise et dépose la description
    dans les connaissances partagées (`knowledge` : champs communs de l'analyse).
    """
    keys = re.findall(rf"JIRA_KEY=({re.escape(args.jira_target_project)}-\d+)", agent_output or "")
    new_key = keys[-1] if keys else find_jira_issue_by_summary(args.jira_target_project, summary)
    description = _read_text(description_file)

    if not new_key:
        if not description:
            print("[POST-MERGE] ❌ Ni ticket Jira créé, ni description rédigée par l'agent.")
            return False
        print("[POST-MERGE] Ticket non créé par l'agent : création depuis la description rédigée.")
        try:
            new_key, _ = create_or_get_issue(args.jira_target_project, summary, description,
                                             args.jira_component, [args.jira_label])
        except Exception as e:
            print(f"[POST-MERGE] ❌ Création du ticket impossible : {e}")
            return False

    patch_paths = [os.path.join(workspace_dir, f) for f in os.listdir(workspace_dir)
                   if f.startswith(f"{new_key}-") and f.endswith(".patch")
                   and os.path.getmtime(os.path.join(workspace_dir, f)) >= run_started_at]
    if patch_paths:
        try:
            for message in attach_files(new_key, patch_paths):
                print(f"[POST-MERGE] {message}")
        except Exception as e:
            print(f"[POST-MERGE] ⚠️ Vérification des pièces jointes impossible : {e}")
    else:
        print(f"[POST-MERGE] ℹ️ Aucun patch Cucumber généré pour {new_key} (aucune adaptation BDD nécessaire ?).")

    ticket_context = {"summary": summary, "components": [args.jira_component], "description": description}
    _safe_memory(save_cadrage_memory, new_key, args.jira_target_project, cadrage_text=description, jira_context=ticket_context)
    if patch_paths:
        _safe_memory(save_patch_memory, new_key, patch_paths, agent_output=agent_output, final_cadrage=description)
    if knowledge is not None:
        share_knowledge(description, args.jira_target_project, "postmerge-cucumber", summary,
                        **{**knowledge, "tickets": [source_issue, new_key]})

    print(f"\n[POST-MERGE] ✅ Ticket {new_key} prêt pour {source_issue} : {summary}")
    print(f"POSTMERGE_RESULT source={source_issue} jira={new_key} patches={len(patch_paths)}")
    return True


if __name__ == "__main__":
    # Fichiers produits relatifs au dossier courant : AGENT_DATA_DIR
    os.chdir(DATA_DIR)
    try:
        main()
    except cucumber_tools.DeliveryBlocked as blocked:
        # Aucune livraison sans compilation réussie du dépôt client (bibliothèque de son pom) : arrêt explicite
        print(f"❌ {blocked}")
        sys.exit(3)