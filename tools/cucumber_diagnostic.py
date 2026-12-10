"""
Diagnostic des échecs que le message ne tranche pas (point 7, 0 token côté Python).

- Diagnostic temporaire (D7) : pendant une correction, l'agent peut ajouter un step du projet dont l'expression
  commence par « TEMPORAIRE- » et qui AFFICHE l'état réel (scenario.log, aucune assertion). Le scénario est exécuté
  une fois avec ce step ; sa sortie, lue dans le rapport Cucumber, est rendue à la correction suivante. Python
  retire ensuite le step des features et sa méthode Java. Contrôle bloquant : aucun step TEMPORAIRE dans le patch.
- Nature « déploiement » (D8) : jamais déduite du seul message d'échec. Elle n'est retenue que sur un constat de
  l'agent (« constats » du JSON de correction) dont l'extrait cité est présent mot pour mot dans le journal de
  l'exécution du scénario (message d'échec, sorties des steps).
"""
import json
import os
import re

from tools.cucumber_tools import _git, _mask_java, _matching, _read_text_file, _write_text
from tools.cucumber_verify import _STEP_LINE

TEMP_PREFIX = "TEMPORAIRE-"
DEPLOYMENT = "déploiement en retard sur le dépôt"
# Extrait de preuve trop court : il se trouverait n'importe où
MIN_PROOF_CHARS = 15
_TEMP_ANNOTATION = re.compile(r"@(?:Given|When|Then|And|But|Soit|Quand|Alors|Et|Mais)\s*\(\s*(?:value\s*=\s*)?\""
                              + re.escape(TEMP_PREFIX))


def _is_temporary_step(line: str) -> bool:
    step = _STEP_LINE.match(line)
    return bool(step) and step.group(2).startswith(TEMP_PREFIX)


def _test_files(worktree: str) -> list:
    """Features et classes Java suivies ou nouvelles du worktree."""
    out = _git(worktree, "ls-files", "-co", "--exclude-standard", "--", "*.feature", "*.java").stdout.splitlines()
    return [p for p in out if os.path.exists(os.path.join(worktree, *p.split("/")))]


def temporary_steps(worktree: str) -> list:
    """Steps TEMPORAIRE encore présents (« fichier:ligne ») : lignes de features et définitions Java."""
    found = []
    for rel in _test_files(worktree):
        text = _read_text_file(os.path.join(worktree, *rel.split("/")))
        if TEMP_PREFIX not in text:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if (rel.endswith(".feature") and _is_temporary_step(line)) or (
                    rel.endswith(".java") and _TEMP_ANNOTATION.search(line)):
                found.append(f"{rel}:{number}")
    return found


def _strip_feature(text: str) -> str:
    """Feature sans ses steps TEMPORAIRE (avec leur table ou docstring)."""
    out, skipping, docstring = [], False, False
    for line in text.splitlines():
        stripped = line.strip()
        if skipping and (docstring or stripped.startswith(('"""', "|"))):
            if stripped.startswith('"""'):
                docstring = not docstring
            continue
        skipping = _is_temporary_step(line)
        if not skipping:
            out.append(line)
    return "\n".join(out) + "\n"


def _strip_java(text: str) -> str:
    """Classe sans ses méthodes de step TEMPORAIRE (annotations comprises)."""
    masked = _mask_java(text)
    for match in reversed(list(_TEMP_ANNOTATION.finditer(text))):
        brace = masked.find("{", match.end())
        if brace < 0:
            continue
        start = text.rfind("\n", 0, match.start()) + 1
        end = _matching(masked, brace)
        end = end + 1 if text[end:end + 1] == "\n" else end
        text, masked = text[:start] + text[end:], masked[:start] + masked[end:]
    return text


def remove_temporary(worktree: str) -> list:
    """Retire les steps TEMPORAIRE des features et leurs méthodes Java. Renvoie les fichiers modifiés."""
    changed = []
    for rel in _test_files(worktree):
        path = os.path.join(worktree, *rel.split("/"))
        text = _read_text_file(path)
        if TEMP_PREFIX not in text:
            continue
        stripped = _strip_feature(text) if rel.endswith(".feature") else _strip_java(text)
        if stripped != text:
            _write_text(path, stripped)
            changed.append(rel)
    return changed


def diagnostic_lines(item: dict, max_chars: int = 600) -> list:
    """Sorties des steps (diagnostic temporaire compris) d'un scénario, rendues à la correction suivante."""
    outputs = " | ".join(item.get("sorties") or [])
    return [f"  sortie du diagnostic : {' '.join(outputs.split())[:max_chars]}"] if outputs else []


def parse_fix_result(text: str) -> dict:
    """Bloc JSON final d'une correction ({corrigees, restantes, realignes, constats}), {} s'il est absent."""
    for candidate in re.findall(r"```(?:json)?\s*(.*?)```", text or "", flags=re.S)[::-1] + [text or ""]:
        start, end = candidate.find("{"), candidate.rfind("}")
        if 0 <= start < end:
            try:
                data = json.loads(candidate[start:end + 1])
            except ValueError:
                continue
            if isinstance(data, dict):
                return data
    return {}


def _normalize(text: str) -> str:
    return " ".join(str(text or "").split()).lower()


ENVIRONMENT = "cause hors test prouvée par la correction"


def environment_findings(fix: dict, scenarios: dict, server_log_check=None) -> tuple:
    """
    Constats « environnement » d'une correction (cause hors test : service injoignable, branchement de
    l'environnement…) : retenus seulement si l'extrait cité figure dans le journal de la dernière exécution du
    scénario, ou, à défaut, dans les logs serveur du run (`server_log_check(item, extrait)` → bool, relecture
    bornée en lecture seule). Renvoie ({tag: mise à jour du résultat}, [constats refusés, avec la raison]).
    """
    return _proven_findings(fix, scenarios, server_log_check, "environnement", "environnement", ENVIRONMENT,
                            "constat d'environnement")


def defect_findings(fix: dict, scenarios: dict, server_log_check=None) -> tuple:
    """
    Défauts du code du client PROUVÉS d'une correction (restantes « defaut_code_prouve ») : même vérification de la
    preuve que l'environnement (extrait retrouvé dans le journal ou les logs serveur du run). Renvoie
    ({tag: mise à jour du résultat, statut « defaut_code »}, [refus, avec la raison]).
    """
    constats = [{"tag": e["tag"], "type": "defaut_code_prouve", "detail": e["cause"], "preuve": e["preuve"],
                 "reactivation": e["reactivation"] or "réactiver quand le correctif décrit dans CORRECTIFS.md est livré"}
                for e in parse_remaining(fix) if e["nature"] == "defaut_code_prouve"]
    return _proven_findings({"constats": constats}, scenarios, server_log_check, "defaut_code_prouve",
                            "defaut_code", CODE_DEFECT, "défaut du code client")


def _proven_findings(fix: dict, scenarios: dict, server_log_check, kind: str, status: str, label: str,
                     name: str) -> tuple:
    accepted, refused = {}, []
    for constat in fix.get("constats") or []:
        if not isinstance(constat, dict) or str(constat.get("type", "")).strip().lower() != kind:
            continue
        tag, proof = str(constat.get("tag", "")).strip(), str(constat.get("preuve", "")).strip()
        item = scenarios.get(tag)
        if not item:
            refused.append(f"{tag or '(sans tag)'} : {name} sur un scénario inconnu du lot")
            continue
        if len(_normalize(proof)) < MIN_PROOF_CHARS:
            refused.append(f"{tag} : {name} sans extrait de preuve exploitable (une ligne exacte du "
                           f"journal ou des logs serveur du run)")
            continue
        if _normalize(proof) in _normalize(item.get("journal", "")):
            source = "journal de l'exécution"
        elif server_log_check and server_log_check(item, proof):
            source = "logs serveur du run"
        else:
            refused.append(f"{tag} : extrait « {proof[:120]} » retrouvé ni dans le journal de l'exécution ni dans les "
                           f"logs serveur du run — {name} refusé")
            continue
        detail = " ".join(str(constat.get("detail", "")).split())[:200]
        accepted[tag] = {"statut": status, "preuve_verifiee": True,
                         "reactivation": " ".join(str(constat.get("reactivation", "")).split())[:300],
                         "motif": f"{label} : {detail} — extrait vérifié ({source}) : « {proof[:200]} »"}
    return accepted, refused


VALIDATED_WORKAROUND = (
    "  ⚠️ VERSION VALIDÉE : ce processus fonctionne chez le client, la cause trouvée vient des DONNÉES du test. "
    "Reprends en priorité les données du dernier run où ce scénario était vert (historique git de la feature, "
    "emplacements, réserves, produits) ; une réserve d'une zone exclue du réapprovisionnement convient à un scénario "
    "qui ne passe pas par un réapprovisionnement (déplacement, rangement, inventaire). Sinon, d'autres données réelles "
    "de la copie prouvées en base. Attendus inchangés.")


def workaround_lines(tag: str, entry: dict) -> list:
    """Consigne de la correction suivante pour un défaut du code client prouvé, pas encore contourné."""
    if entry.get("version_validee"):
        return [f"  ⚠️ CAUSE HORS TEST TROUVÉE : {entry.get('cause', '')[:400]}", VALIDATED_WORKAROUND]
    return [f"  ⚠️ DÉFAUT DU CODE DU CLIENT PROUVÉ : {entry.get('cause', '')}"
            + (f" — preuve : « {entry['preuve'][:300]} »" if entry.get("preuve") else "")
            + ". CONTOURNE CE DÉFAUT (règle 7, « contournement ») : même objectif métier, autres données réelles de "
              "la copie qui ne passent pas par la branche défectueuse (prouvées en base), attendus inchangés, ligne "
              "« # Contournement du défaut : … » au-dessus du scénario, champ « contournement » dans « corrections ». "
              "Aucun contournement ne garde l'objectif du scénario : ne modifie rien et redis-le dans « restantes » "
              "(nature « defaut_code_prouve »)."] + (
        # Version validée (cucumber_decisions.validated_version, lu ici sans import : dépendance circulaire)
        [VALIDATED_WORKAROUND] if os.getenv("CUCUMBER_VERSION_VALIDEE", "1").strip() != "0" else [])


def deployment_findings(fix: dict, scenarios: dict) -> tuple:
    """
    Constats « deploiement » d'une correction appliqués aux scénarios ({tag: résultat}) : retenus seulement si
    l'extrait cité figure dans le journal de la dernière exécution du scénario. Renvoie ({tag: mise à jour du
    résultat}, [constats refusés, avec la raison]).
    """
    accepted, refused = {}, []
    for constat in fix.get("constats") or []:
        if not isinstance(constat, dict) or str(constat.get("type", "")).strip().lower() != "deploiement":
            continue
        tag, proof = str(constat.get("tag", "")).strip(), str(constat.get("preuve", "")).strip()
        item = scenarios.get(tag)
        if not item:
            refused.append(f"{tag or '(sans tag)'} : constat de déploiement sur un scénario inconnu du lot")
        elif len(_normalize(proof)) < MIN_PROOF_CHARS:
            refused.append(f"{tag} : constat de déploiement sans extrait de preuve exploitable")
        elif _normalize(proof) not in _normalize(item.get("journal", "")):
            refused.append(f"{tag} : extrait « {proof[:120]} » absent du journal de l'exécution — constat de "
                           f"déploiement refusé")
        else:
            detail = " ".join(str(constat.get("detail", "")).split())[:200]
            accepted[tag] = {"statut": "deploiement", "preuve_verifiee": True,
                             "motif": f"{DEPLOYMENT} : {detail} — extrait vérifié dans le log : « {proof[:200]} »"}
    return accepted, refused


# ---------------------------------------------------------------------------
# « restantes » d'une correction : format structuré (nature, cause, preuve), ancien format accepté
# ---------------------------------------------------------------------------
REMAINING_NATURES = {"hors_test_prouvee": "Cause hors test prouvée",
                     "defaut_code_prouve": "Défaut du code client prouvé",
                     "validation_humaine": "Validation humaine demandée",
                     "a_verifier": "À vérifier au prochain run"}
# Défaut du code du client (Studio, règle, profil, code spécifique) prouvé par une ligne du run : le test le
# contourne une fois (autres données réelles), le défaut va au rapport CORRECTIFS.md
CODE_DEFECT = "Défaut du code client prouvé"
_AGENT_TAG = re.compile(r"@agent_\w+")


def _flat(value, limit: int = 600) -> str:
    return " ".join(str(value or "").split())[:limit]


def parse_remaining(fix: dict) -> list:
    """
    « restantes » d'une réponse de correction en entrées normalisées {tag, nature, cause, preuve, reactivation,
    valeur}. Nouveau format : objets {tag, nature: hors_test_prouvee | validation_humaine | a_verifier, cause,
    preuve, reactivation, valeur: {step, avant, apres}} ; nature inconnue → a_verifier. Ancien format (chaînes) :
    a_verifier, tag repris du texte s'il y est cité.
    """
    out = []
    for raw in (fix or {}).get("restantes") or []:
        if isinstance(raw, dict):
            nature = str(raw.get("nature", "")).strip().lower()
            value = raw.get("valeur") if isinstance(raw.get("valeur"), dict) else {}
            entry = {"tag": _flat(raw.get("tag"), 80), "nature": nature if nature in REMAINING_NATURES else "a_verifier",
                     "cause": _flat(raw.get("cause")), "preuve": _flat(raw.get("preuve")),
                     "reactivation": _flat(raw.get("reactivation"), 300),
                     "correction_a_faire": _flat(raw.get("correction_a_faire"), 600),
                     "valeur": {k: _flat(value.get(k), 300) for k in ("step", "avant", "apres") if value.get(k)}}
        else:
            text = _flat(raw)
            found = _AGENT_TAG.search(text)
            entry = {"tag": found.group(0) if found else "", "nature": "a_verifier", "cause": text, "preuve": "",
                     "reactivation": "", "correction_a_faire": "", "valeur": {}}
        if entry["cause"] or entry["preuve"]:
            out.append(entry)
    return out


# Correction connue mais pas faite, écrite en clair dans la cause (« Correction à faire : … Je ne l'ai pas faite »)
_PENDING_TEXT = re.compile(r"correction à faire\s*:\s*(.+?)(?:\.\s*je ne l'ai pas faite|$)", re.I | re.S)


def pending_corrections(fix: dict, tags: set = None) -> list:
    """
    Corrections identifiées mais non appliquées d'une réponse : [{tag, correction, preuve, cause}] (champ
    « correction_a_faire » des restantes, à défaut « Correction à faire : … » écrit dans la cause). Hors test
    prouvé ou défaut du code client prouvé : jamais (rien à corriger dans le test).
    """
    out = []
    for entry in parse_remaining(fix):
        if entry["nature"] in ("hors_test_prouvee", "defaut_code_prouve") or (
                tags is not None and entry["tag"] not in tags):
            continue
        correction = entry.get("correction_a_faire", "")
        if not correction:
            found = _PENDING_TEXT.search(entry["cause"])
            correction = found.group(1).strip() if found else ""
        if correction:
            out.append({"tag": entry["tag"], "correction": correction, "preuve": entry["preuve"],
                        "cause": entry["cause"]})
    return out


def apply_pending_prompt(pending: list) -> str:
    """Prompt de l'appel court qui applique les corrections identifiées, avec la preuve déjà obtenue."""
    lines = ["APPLIQUE MAINTENANT les corrections que tu as identifiées à l'appel précédent. La preuve est DÉJÀ "
             "obtenue : aucune nouvelle requête de preuve (base, logs) sauf pour lire une valeur indispensable à la "
             "correction elle-même. Les attendus (Then) ne changent pas. Vérifie la compilation si l'outil est "
             "disponible, puis réponds avec le MÊME format JSON que l'appel précédent (« corrections » décrit ce "
             "que tu as changé, « cause_prouvee » repris de la preuve ci-dessous)."]
    for item in pending:
        lines.append(f"- {item['tag']} : {item['correction']}"
                     + (f" — preuve : « {item['preuve'][:400]} »" if item.get("preuve") else "")
                     + (f" — cause : {item['cause'][:400]}" if item.get("cause") else ""))
    return "\n".join(lines)


def merge_applied(fix: dict, applied: dict) -> dict:
    """Réponse de correction complétée par celle de l'appel court : corrections ajoutées, restantes remplacées
    pour les scénarios corrigés."""
    out = dict(fix or {})
    corrections = [c for c in applied.get("corrections") or [] if isinstance(c, dict)]
    fixed = {str(c.get("tag", "")).strip() for c in corrections}
    out["corrections"] = list(out.get("corrections") or []) + corrections
    out["corrigees"] = int(out.get("corrigees") or 0) + int(applied.get("corrigees") or len(corrections) or 0)
    kept = [r for r in out.get("restantes") or [] if not (isinstance(r, dict) and str(r.get("tag", "")).strip() in fixed)]
    out["restantes"] = kept + list(applied.get("restantes") or [])
    for key in ("preuves_base", "constats", "realignes", "competences_utilisees"):
        out[key] = list(out.get(key) or []) + list(applied.get(key) or [])
    return out


def remaining_constats(remaining: list) -> list:
    """Entrées « hors_test_prouvee » au format des constats « environnement » (même vérification de la preuve)."""
    return [{"tag": e["tag"], "type": "environnement", "detail": e["cause"], "preuve": e["preuve"],
             "reactivation": e["reactivation"]} for e in remaining if e["nature"] == "hors_test_prouvee"]


def remaining_line(entry: dict) -> str:
    """Ligne de bilan d'une entrée restante : [nature] tag : cause — preuve."""
    return (f"[{REMAINING_NATURES[entry['nature']]}] " + (f"{entry['tag']} : " if entry.get("tag") else "")
            + entry["cause"] + (f" — preuve : « {entry['preuve'][:200]} »" if entry.get("preuve") else "")
            + (f" — {entry['valeur'].get('step', '')} : « {entry['valeur'].get('avant', '')} » → "
               f"« {entry['valeur'].get('apres', '')} »" if entry.get("valeur") else ""))


def remaining_markdown(lots: list) -> list:
    """Section du bilan : points restants des corrections et diagnostics du dernier run, groupés par nature."""
    entries = [(lot.get("numero", "?"), e) for lot in lots or []
               for e in (lot.get("correction") or {}).get("restantes_detail") or []]
    if not entries:
        return []
    lines = ["## Points restants des corrections", ""]
    for nature, label in REMAINING_NATURES.items():
        mine = [(n, e) for n, e in entries if e.get("nature") == nature]
        if mine:
            lines += [f"### {label}", ""] + [
                f"- Lot {n}" + (f" ({e['source']})" if e.get("source") else "") + f" : {remaining_line(e)}"
                for n, e in mine] + [""]
    return lines
