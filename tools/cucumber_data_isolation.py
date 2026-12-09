"""
Isolation des données entre features (règle « données uniques par feature »), sans token :

- liste des codes de données déjà écrits dans les features du dépôt (OP, UM, commandes, fichiers : « TOW-730 »),
  donnée aux lots pour qu'ils choisissent des codes propres à leur feature ;
- contrôle de lot : une feature du lot qui introduit un code déjà écrit dans une autre feature est une erreur de
  lot (corrigée par l'agent comme les autres erreurs de contrôle).

Les codes des features d'init (références communes voulues), les clés de tickets citées en tag et les codes repris
par au moins cucumber_import.SHARED_MAX autres features (site, donneur d'ordres, poste) restent partagés. C'est ce
qui permet de vérifier un lot sans rejouer toute la suite après lui (run complet groupé, cucumber_delivery).
"""
import os
import re

from tools import cucumber_import
from tools.cucumber_tools import _git, _read_text_file

USED_CODES_FILE = "codes_utilises.md"


def enabled() -> bool:
    """Contrôle actif sauf CUCUMBER_DATA_ISOLATION=0."""
    return os.getenv("CUCUMBER_DATA_ISOLATION", "1").strip() != "0"


def _features(worktree: str) -> dict:
    """
    {feature: texte} des features du worktree (suivies ou nouvelles, hors ignorées et hors sorties de compilation
    `target/` : copie Maven de chaque feature, qui en doublerait tous les codes).
    """
    out = {}
    for rel in _git(worktree, "ls-files", "-co", "--exclude-standard", "--", "*.feature").stdout.splitlines():
        if "target" in rel.split("/")[:-1]:
            continue
        out[rel] = _read_text_file(os.path.join(worktree, *rel.split("/")))
    return out


def _common(texts: dict, init_features) -> set:
    """Codes partagés par construction : ceux des features d'init et les clés de tickets citées en tag."""
    common = set()
    for rel in init_features or ():
        common |= cucumber_import._feature_codes(texts.get(rel, ""))
    for text in texts.values():
        common.update(t.lstrip("@") for t in re.findall(r"@[\w.-]+", text))
    return common


def used_codes(worktree: str, init_features=()) -> dict:
    """{code: [features]} des codes de données écrits dans les features du dépôt, hors codes partagés."""
    if not worktree or not os.path.isdir(worktree):
        return {}
    texts = _features(worktree)
    common, init = _common(texts, init_features), set(init_features or ())
    out = {}
    for rel, text in texts.items():
        if rel in init:
            continue
        for code in cucumber_import._feature_codes(text) - common:
            out.setdefault(code, []).append(rel)
    return {code: sorted(features) for code, features in sorted(out.items())
            if len(features) <= cucumber_import.SHARED_MAX}


def write_used_codes(path: str, worktree: str, init_features=()) -> str:
    """Écrit la liste des codes déjà utilisés (une ligne par code : « CODE<TAB>feature, … ») ; renvoie `path`."""
    codes = used_codes(worktree, init_features)
    lines = [f"{code}\t{', '.join(f.rsplit('/', 1)[-1] for f in features)}" for code, features in codes.items()]
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("# Codes de données déjà utilisés par les features du dépôt (code, features)\n"
                + "\n".join(lines) + ("\n" if lines else ""))
    return path


def prompt_block(path: str) -> str:
    """Règle des prompts de lot : codes propres à la feature, jamais repris d'une autre feature."""
    return "\n".join([
        "",
        "DONNÉES UNIQUES PAR FEATURE (contrôle automatique, la suite complète n'est pas rejouée après chaque lot) :",
        f"- Les codes que ta feature CRÉE ou modifie (OP, UM, UP, OL, commandes, réceptions, fichiers de données…) "
        f"lui sont propres : avant d'en choisir un, cherche-le par Grep dans '{path}' (codes déjà écrits dans les "
        f"autres features du dépôt). Un code présent dans ce fichier est interdit dans ta feature.",
        "- Construis tes codes à partir d'un préfixe propre à la feature (ex. « <SPEC>-<n°> »), jamais en reprenant "
        "ou en incrémentant le code d'une autre feature. Les codes d'UM générés au run (um_codes) restent permis.",
        "- Restent partagés : les références de l'init du client (site, donneur d'ordres, emplacements, postes, "
        "produits de référence) et les clés de tickets en tag.",
        "- Une feature du lot qui reprend un code déjà écrit dans une autre feature est une ERREUR du lot : renomme "
        "le code dans la feature ET dans ses fichiers de données.",
    ])


def _base_codes(worktree: str, base: str, rel: str) -> set:
    """Codes de la feature à la référence `base` (vide si la feature n'y existait pas)."""
    if not base:
        return set()
    shown = _git(worktree, "show", f"{base}:{rel}")
    return cucumber_import._feature_codes(shown.stdout) if shown.returncode == 0 else set()


def check_lot(worktree: str, base: str, files, init_features=()) -> list:
    """
    Erreurs de lot : codes INTRODUITS par une feature du lot (absents de sa version à `base`) et déjà écrits dans
    une autre feature du dépôt (codes partagés exclus, voir used_codes). Une erreur par feature.
    """
    features = [f for f in dict.fromkeys(files or ()) if f.endswith(".feature") and f not in set(init_features or ())]
    if not enabled() or not features or not worktree or not os.path.isdir(worktree):
        return []
    codes = used_codes(worktree, init_features)
    errors = []
    for rel in features:
        mine = cucumber_import._feature_codes(_read_text_file(os.path.join(worktree, *rel.split("/"))))
        added = mine - _base_codes(worktree, base, rel)
        clashes = {code: [f for f in codes.get(code, []) if f != rel] for code in sorted(added)}
        clashes = {code: others for code, others in clashes.items() if others}
        if clashes:
            detail = " ; ".join(f"{code} (aussi dans {', '.join(o.rsplit('/', 1)[-1] for o in others[:3])})"
                                for code, others in list(clashes.items())[:10])
            errors.append(f"{rel} : données uniques par feature : {len(clashes)} code(s) déjà utilisé(s) par d'autres "
                          f"features — {detail}. Donne à cette feature des codes qui lui sont propres (feature et "
                          f"fichiers de données) ; seules les références de l'init restent partagées")
    return errors
