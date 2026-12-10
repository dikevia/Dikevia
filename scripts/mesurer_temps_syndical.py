"""Comparer localement des temps de travail appariés sur des cas fictifs FPT."""
import argparse
import csv
import json
from pathlib import Path
from statistics import median

CHAMPS = ("parcours", "essai", "secondes_habituelles", "secondes_dikevia", "qualite_habituelle", "qualite_dikevia")
PARCOURS = {"RECHERCHE", "DEFENSE", "COURRIER", "CST", "CAP", "CCP", "F3SCT"}
QUALITES = {"ACCEPTE", "A_REVOIR", "INACHEVE"}


def bilan(paires):
    acceptes = [p for p in paires if p[2] == p[3] == "ACCEPTE"]
    ecarts = [habituel - dikevia for habituel, dikevia, _, _ in acceptes]
    reference = sum(p[0] for p in acceptes)
    return {
        "essais": len(paires),
        "livrables_acceptes_habituels": sum(p[2] == "ACCEPTE" for p in paires),
        "livrables_acceptes_dikevia": sum(p[3] == "ACCEPTE" for p in paires),
        "paires_comparables": len(acceptes),
        "secondes_habituelles_tous_essais": sum(p[0] for p in paires),
        "secondes_dikevia_tous_essais": sum(p[1] for p in paires),
        "minutes_gagnees_paires_comparables": round(sum(ecarts) / 60, 2) if ecarts else None,
        "minutes_gagnees_medianes_par_paire": round(median(ecarts) / 60, 2) if ecarts else None,
        "gain_pourcent_du_temps_habituel_comparable": round(100 * sum(ecarts) / reference, 1) if reference else None,
    }


def mesurer(fichier):
    lignes = csv.DictReader(fichier)
    if tuple(lignes.fieldnames or ()) != CHAMPS:
        raise ValueError("En-tête CSV invalide.")
    essais = {}
    for numero, ligne in enumerate(lignes, 2):
        try:
            parcours = ligne["parcours"]
            essai = int(ligne["essai"])
            durees = int(ligne["secondes_habituelles"]), int(ligne["secondes_dikevia"])
            qualites = ligne["qualite_habituelle"], ligne["qualite_dikevia"]
            if (None in ligne or parcours not in PARCOURS or essai < 1 or min(durees) <= 0
                    or not set(qualites) <= QUALITES or (parcours, essai) in essais):
                raise ValueError
        except (ValueError, TypeError):
            raise ValueError(f"Essai invalide ou dupliqué à la ligne {numero}.") from None
        essais[parcours, essai] = (*durees, *qualites)
    return {
        "ensemble": bilan(essais.values()),
        "par_parcours": {nom: bilan([p for (parcours, _), p in essais.items() if parcours == nom])
                        for nom in sorted({parcours for parcours, _ in essais})},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path, help="Relevés anonymes en secondes, conservés localement")
    args = parser.parse_args()
    try:
        with args.csv.open(encoding="utf-8-sig", newline="") as fichier:
            resultat = mesurer(fichier)
    except (OSError, ValueError, csv.Error) as erreur:
        parser.error(str(erreur))
    print(json.dumps(resultat, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
