"""
Rapport des correctifs à prévoir : défauts du code du client (personnalisation Studio, règle, profil, code
spécifique) mis en évidence par les tests Cucumber, pour l'équipe projet qui les corrige.

Fichier CORRECTIFS.md à la racine du dépôt client, régénéré à chaque lot, livré avec les tests. Sources (état de la
génération) : constats « defaut_code » des corrections (lot["correction"]["constats"]), et contournements
(lot["contournements"] : {tag: {statut, cause, preuve, scenario, contournement}}). Un défaut contourné par le test
garde sa fiche : le contournement est à retirer quand le correctif est livré.
"""
import os

CORRECTIFS_FILE = "CORRECTIFS.md"

WORKAROUND_STATES = {
    "a_faire": "à faire au prochain lancement : le test n'est pas encore vert",
    "contourne": "appliqué, test vert",
    "echec_contournement": "tenté, le test reste en échec",
    "non_contournable": "impossible sans changer l'objectif du test : scénario désactivé avec la preuve du défaut",
}


def _flat(value, limit: int = 1500) -> str:
    return " ".join(str(value or "").split())[:limit]


def defects(state: dict) -> list:
    """
    Défauts du code client de l'état, un par scénario et par défaut (le plus récent l'emporte) : [{scenario, tag,
    lot, detail, fichier, ligne, extrait, effet, preuve, declencheur, reproduction, correction, certitude,
    contournement: {statut, defaut, evite, donnees, retour_arriere}}].
    """
    found = {}
    for lot in (state or {}).get("lots") or []:
        workarounds = lot.get("contournements") or {}
        for constat in (lot.get("correction") or {}).get("constats") or []:
            if not isinstance(constat, dict) or constat.get("type") != "defaut_code":
                continue
            tag = str(constat.get("tag", "")).strip()
            key = (lot.get("numero"), tag, _flat(constat.get("fichier"), 300) or _flat(constat.get("detail"), 300))
            found[key] = {"lot": lot.get("numero"), "tag": tag,
                          "scenario": constat.get("scenario") or (workarounds.get(tag) or {}).get("scenario") or tag,
                          **{k: _flat(constat.get(k)) for k in ("detail", "fichier", "ligne", "extrait", "effet",
                                                               "preuve", "declencheur", "reproduction",
                                                               "correction", "certitude")},
                          "contournement": _workaround(workarounds.get(tag))}
        # Défaut prouvé sans constat détaillé (ancienne réponse) : fiche minimale depuis le contournement
        for tag, entry in workarounds.items():
            if not any(k[0] == lot.get("numero") and k[1] == tag for k in found):
                found[(lot.get("numero"), tag, "")] = {
                    "lot": lot.get("numero"), "tag": tag, "scenario": entry.get("scenario") or tag,
                    "detail": _flat(entry.get("cause")), "preuve": _flat(entry.get("preuve")), "certitude": "prouvé",
                    **{k: "" for k in ("fichier", "ligne", "extrait", "effet", "declencheur", "reproduction",
                                       "correction")},
                    "contournement": _workaround(entry)}
    return list(found.values())


def _workaround(entry: dict) -> dict:
    if not entry:
        return {}
    detail = entry.get("contournement") if isinstance(entry.get("contournement"), dict) else {}
    return {"statut": entry.get("statut", ""), **{k: _flat(detail.get(k), 600)
                                                  for k in ("defaut", "evite", "donnees", "retour_arriere")}}


def render(items: list, client: str = "") -> str:
    """Contenu de CORRECTIFS.md ('' sans défaut)."""
    if not items:
        return ""
    lines = [f"# Correctifs à prévoir{f' — {client}' if client else ''} (généré par l'agent Cucumber)", "",
             "Défauts du code du client mis en évidence par les tests Cucumber, avec la preuve lue pendant l'exécution "
             "(logs serveur ou journal du run). Ils sont à corriger par l'équipe projet. Tant que le correctif n'est pas "
             "livré, le test contourne le défaut quand c'est possible sans changer son objectif ; le contournement "
             "est signalé par un commentaire « # Contournement du défaut » au-dessus du scénario.", "",
             f"Défauts : {len(items)}", ""]
    for number, d in enumerate(items, 1):
        lines += [f"## {number}. {d['detail'] or 'Défaut du code client'}", "",
                  f"- **Scénario** : {d['scenario']}" + (f" (lot {d['lot']})" if d.get("lot") else ""),
                  f"- **Certitude** : {d['certitude'] or 'non précisée'}"]
        if d["fichier"]:
            lines.append(f"- **Code en cause** : `{d['fichier']}`" + (f", ligne {d['ligne']}" if d["ligne"] else ""))
        if d["extrait"]:
            lines += ["", "  ```", f"  {d['extrait']}", "  ```", ""]
        for key, label in (("effet", "Effet observé"), ("preuve", "Preuve (run)"), ("declencheur", "Déclencheur"),
                           ("reproduction", "Reproduction"), ("correction", "Correctif proposé")):
            if d.get(key):
                lines.append(f"- **{label}** : " + (f"`{d[key]}`" if key == "preuve" else d[key]))
        w = d.get("contournement") or {}
        if w:
            lines.append(f"- **Contournement dans le test** : {WORKAROUND_STATES.get(w['statut'], w['statut'])}")
            for key, label in (("evite", "branche évitée"), ("donnees", "données"),
                               ("retour_arriere", "à faire quand le correctif est livré")):
                if w.get(key):
                    lines.append(f"  - {label} : {w[key]}")
        lines.append("")
    return "\n".join(lines)


def write(worktree: str, state: dict, client: str = "") -> str:
    """Écrit CORRECTIFS.md à la racine du worktree ; renvoie son chemin relatif ('' s'il n'y a aucun défaut)."""
    text = render(defects(state), client)
    if not text:
        return ""
    with open(os.path.join(worktree, CORRECTIFS_FILE), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return CORRECTIFS_FILE
