"""Copie les fichiers (Storage) de l'ancien Supabase vers celui de la VM.

Lancé par copier-donnees.sh dans le conteneur de l'API (supabase-py y est installé) :

    python copier_fichiers.py LISTE MANIFESTE            copie
    python copier_fichiers.py LISTE MANIFESTE --verifier relit chaque fichier sur la VM

LISTE : une ligne par fichier, « bucket<TAB>chemin<TAB>type MIME », tirée de
storage.objects (les lignes ont déjà été copiées avec data.sql).
MANIFESTE : un JSON par ligne {bucket, chemin, octets, sha256}. Un fichier déjà
présent dans le manifeste n'est pas recopié : la copie reprend où elle s'est arrêtée.
absents.tsv (à côté du manifeste) : fichiers fichés dans la base mais introuvables dans
l'ancien stockage (orphelins). Ils ne bloquent pas : on les liste.

Variables : ANCIEN_SUPABASE_URL, ANCIENNE_SERVICE_KEY (source),
NOUVEAU_SUPABASE_URL, NOUVELLE_SERVICE_KEY (VM, adresse interne).
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time

from supabase import create_client


def _client(url_var: str, cle_var: str):
    url, cle = os.environ.get(url_var), os.environ.get(cle_var)
    if not url or not cle:
        sys.exit(f"{url_var} ou {cle_var} manquant")
    return create_client(url, cle)


def _essayer(action, description: str, essais: int = 4):
    for n in range(1, essais + 1):
        try:
            return action()
        except Exception as exc:  # réseau, 5xx : on retente
            if n == essais:
                raise RuntimeError(f"{description} : {exc}") from exc
            time.sleep(2 * n)


def _lire_liste(chemin: str) -> list[tuple[str, str, str]]:
    fichiers = []
    with open(chemin, encoding="utf-8") as f:
        for ligne in f:
            ligne = ligne.rstrip("\n")
            if not ligne:
                continue
            bucket, nom, mime = (ligne.split("\t") + ["", ""])[:3]
            fichiers.append((bucket, nom, mime or "application/octet-stream"))
    return fichiers


def _lire_manifeste(chemin: str) -> dict[tuple[str, str], dict]:
    deja: dict[tuple[str, str], dict] = {}
    if os.path.exists(chemin):
        with open(chemin, encoding="utf-8") as f:
            for ligne in f:
                if ligne.strip():
                    e = json.loads(ligne)
                    deja[(e["bucket"], e["chemin"])] = e
    return deja


def _absent(exc: Exception) -> bool:
    texte = str(exc).lower()
    return "404" in texte or "not found" in texte or "not_found" in texte


def _chemin_absents(manifeste: str) -> str:
    return os.path.join(os.path.dirname(manifeste) or ".", "absents.tsv")


def _lire_absents(manifeste: str) -> set[tuple[str, str]]:
    chemin = _chemin_absents(manifeste)
    if not os.path.exists(chemin):
        return set()
    with open(chemin, encoding="utf-8") as f:
        return {tuple(ligne.rstrip("\n").split("\t")[:2]) for ligne in f if ligne.strip()}


def _buckets_presents(nouveau, buckets: set[str]) -> None:
    existants = {b.id for b in nouveau.storage.list_buckets()}
    manquants = buckets - existants
    if manquants:
        sys.exit(f"Buckets absents sur la VM (data.sql non restauré ?) : {sorted(manquants)}")


def copier(liste: str, manifeste: str) -> int:
    ancien = _client("ANCIEN_SUPABASE_URL", "ANCIENNE_SERVICE_KEY")
    nouveau = _client("NOUVEAU_SUPABASE_URL", "NOUVELLE_SERVICE_KEY")
    fichiers = _lire_liste(liste)
    deja = _lire_manifeste(manifeste)
    _buckets_presents(nouveau, {b for b, _, _ in fichiers})

    absents = _lire_absents(manifeste)
    a_faire = [f for f in fichiers if (f[0], f[1]) not in deja and (f[0], f[1]) not in absents]
    print(f"{len(fichiers)} fichiers, {len(deja)} déjà copiés, {len(a_faire)} à copier", flush=True)
    erreurs = 0
    nouveaux_absents = 0
    total = 0
    with open(manifeste, "a", encoding="utf-8") as sortie, open(
        _chemin_absents(manifeste), "a", encoding="utf-8"
    ) as liste_absents:
        for i, (bucket, nom, mime) in enumerate(a_faire, 1):
            try:
                contenu = ancien.storage.from_(bucket).download(nom)
            except Exception as exc:
                if _absent(exc):
                    nouveaux_absents += 1
                    liste_absents.write(f"{bucket}\t{nom}\n")
                    liste_absents.flush()
                    continue
                try:
                    contenu = _essayer(
                        lambda: ancien.storage.from_(bucket).download(nom), f"lecture {bucket}/{nom}"
                    )
                except RuntimeError as exc2:
                    erreurs += 1
                    print(f"ERREUR {exc2}", file=sys.stderr, flush=True)
                    continue
            try:
                _essayer(
                    lambda: nouveau.storage.from_(bucket).upload(
                        nom, contenu, {"content-type": mime, "upsert": "true"}
                    ),
                    f"écriture {bucket}/{nom}",
                )
            except RuntimeError as exc:
                erreurs += 1
                print(f"ERREUR {exc}", file=sys.stderr, flush=True)
                continue
            total += len(contenu)
            entree = {
                "bucket": bucket,
                "chemin": nom,
                "octets": len(contenu),
                "sha256": hashlib.sha256(contenu).hexdigest(),
            }
            sortie.write(json.dumps(entree, ensure_ascii=False) + "\n")
            sortie.flush()
            if i % 200 == 0:
                print(f"  {i}/{len(a_faire)} ({total / 1e6:.0f} Mo)", flush=True)
    copies = len(a_faire) - erreurs - nouveaux_absents
    print(
        f"Copie finie : {copies} copiés ({total / 1e6:.0f} Mo), {erreurs} erreurs, "
        f"{nouveaux_absents} absents de l'ancien stockage",
        flush=True,
    )
    return 1 if erreurs else 0


def verifier(liste: str, manifeste: str) -> int:
    nouveau = _client("NOUVEAU_SUPABASE_URL", "NOUVELLE_SERVICE_KEY")
    fichiers = _lire_liste(liste)
    deja = _lire_manifeste(manifeste)
    orphelins = _lire_absents(manifeste)
    absents = [f"{b}/{n}" for b, n, _ in fichiers if (b, n) not in deja and (b, n) not in orphelins]
    differents = []
    for (bucket, nom), e in deja.items():
        try:
            contenu = _essayer(lambda: nouveau.storage.from_(bucket).download(nom), f"relecture {bucket}/{nom}")
        except RuntimeError as exc:
            differents.append(str(exc))
            continue
        if hashlib.sha256(contenu).hexdigest() != e["sha256"]:
            differents.append(f"{bucket}/{nom} : contenu différent")
    print(f"Vérification : {len(deja)} relus, {len(absents)} jamais copiés, {len(differents)} différents ou illisibles")
    for ligne in (absents + differents)[:50]:
        print(f"  {ligne}")
    return 1 if (absents or differents) else 0


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    if "--verifier" in sys.argv[3:]:
        sys.exit(verifier(sys.argv[1], sys.argv[2]))
    sys.exit(copier(sys.argv[1], sys.argv[2]))
