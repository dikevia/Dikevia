from io import StringIO
from pathlib import Path
from runpy import run_path

import pytest

outil = run_path(str(Path(__file__).parents[2] / "scripts/mesurer_temps_syndical.py"))
entete = ",".join(outil["CHAMPS"]) + "\n"


def mesure(lignes):
    return outil["mesurer"](StringIO(entete + lignes))


def test_paired_time_keeps_losses_and_work_spent_on_incomplete_deliverables():
    rapport = mesure("DEFENSE,1,600,780,ACCEPTE,ACCEPTE\nDEFENSE,2,900,60,ACCEPTE,INACHEVE\n"
                     "CST,1,1200,900,ACCEPTE,ACCEPTE\n")
    total = rapport["ensemble"]
    assert total["essais"] == 3 and total["paires_comparables"] == 2
    assert total["livrables_acceptes_dikevia"] == 2
    assert total["minutes_gagnees_paires_comparables"] == 2
    assert total["minutes_gagnees_medianes_par_paire"] == 1
    assert total["secondes_dikevia_tous_essais"] == 1740
    assert rapport["par_parcours"]["DEFENSE"]["minutes_gagnees_paires_comparables"] == -3


def test_no_comparable_human_output_yields_no_savings_estimate():
    for essai in ("", "CAP,1,600,500,A_REVOIR,ACCEPTE\n"):
        assert mesure(essai)["ensemble"]["minutes_gagnees_paires_comparables"] is None


@pytest.mark.parametrize("lignes", ["DIVERS,1,23,41,ACCEPTE,ACCEPTE", "CCP,1,0,9,ACCEPTE,ACCEPTE",
                                    "CCP,1,12,10,ACCEPTE,ACCEPTE,extra",
                                    "CCP,1,12,10,ACCEPTE,ACCEPTE\nCCP,1,12,10,ACCEPTE,ACCEPTE"])
def test_malformed_or_duplicate_measurements_fail(lignes):
    with pytest.raises(ValueError):
        mesure(lignes)
