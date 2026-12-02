"""Les primes que l'ancien logiciel versait chaque mois et que Martine ne calcule pas."""

from __future__ import annotations

from app.modules.payroll.domain.primes_habituelles import (
    deja_saisie,
    message_prime,
    primes_habituelles,
    synonymes_surs,
)


def _bulletin(*lignes):
    return {"calcul_du_brut": [{"libelle": l, "gain": g} for l, g in lignes]}


class TestHabituelles:
    def test_versee_les_deux_mois(self):
        primes = primes_habituelles(
            _bulletin(("Prime de présence", 25)), _bulletin(("Prime de présence", 50))
        )
        assert [(p.libelle, p.montant) for p in primes] == [("Prime de présence", 25.0)]

    def test_versee_un_seul_mois_ignoree(self):
        assert primes_habituelles(_bulletin(("Prime cooptation", 500)), _bulletin()) == []

    def test_anciennete_calculee_par_martine(self):
        assert (
            primes_habituelles(
                _bulletin(("PRIME ANCIENNETE", 100)), _bulletin(("Prime ancienneté", 100))
            )
            == []
        )

    def test_salaire_de_base_ignore(self):
        assert (
            primes_habituelles(_bulletin(("SALAIRE DE BASE", 1)), _bulletin(("SALAIRE DE BASE", 1)))
            == []
        )

    def test_astreinte_comptee(self):
        primes = primes_habituelles(
            _bulletin(("PRIME ASTREINTE", 200)), _bulletin(("Prime astreinte", 250))
        )
        assert [p.libelle for p in primes] == ["PRIME ASTREINTE"]

    def test_gain_nul_ignore(self):
        assert primes_habituelles(_bulletin(("Prime X", 0)), _bulletin(("Prime X", 10))) == []

    def test_bulletin_vide(self):
        assert primes_habituelles(None, {}) == []


class TestDejaSaisie:
    def test_meme_nom(self):
        assert deja_saisie("Prime de présence", ["Prime de presence"])

    def test_nom_proche(self):
        assert deja_saisie("Prime Assiduité Atelier", ["Assiduité"])

    def test_autre_prime(self):
        assert not deja_saisie("Prime de présence", ["Prime de poste"])

    def test_rien_de_saisi(self):
        assert not deja_saisie("Prime de présence", [])


class TestSynonymes:
    """« Prime de présence » dans l'ancien logiciel, « Prime d'assiduité » dans Martine."""

    def test_presence_reconnue_comme_assiduite(self):
        # LEWIS : l'ancien logiciel n'a que la présence, Martine que l'assiduité.
        synonymes = synonymes_surs(
            ["Prime de présence", "Salaire de base"], ["Prime d'assiduité", "Panier"]
        )
        assert deja_saisie("Prime de présence", ["Panier", "Prime d'assiduité"], synonymes)

    def test_dans_l_autre_sens(self):
        synonymes = synonymes_surs(["Prime Assiduité Atelier"], ["Prime de présence"])
        assert deja_saisie("Prime Assiduité Atelier", ["Prime de présence"], synonymes)

    def test_societe_qui_verse_les_deux_primes(self):
        # Mont Blanc : présence ET assiduité, deux primes distinctes, des deux côtés.
        synonymes = synonymes_surs(
            ["Prime de presence", "Prime Assiduité Atelier"],
            ["Prime de présence", "Prime d'assiduité"],
        )
        assert not deja_saisie("Prime de presence", ["Prime d'assiduité"], synonymes)
        assert not deja_saisie("Prime Assiduité Atelier", ["Prime de présence"], synonymes)

    def test_martine_a_deja_une_prime_de_presence(self):
        # L'ancien logiciel n'avait que la présence, mais Martine a les deux rubriques.
        synonymes = synonymes_surs(
            ["Prime de présence"], ["Prime de présence", "Prime d'assiduité"]
        )
        assert not deja_saisie("Prime de présence", ["Prime d'assiduité"], synonymes)

    def test_les_autres_primes_ne_sont_pas_touchees(self):
        synonymes = synonymes_surs(["Prime de présence", "Prime de poste"], ["Prime d'assiduité"])
        assert not deja_saisie("Prime de poste", ["Prime d'assiduité"], synonymes)

    def test_sans_synonymes_mots_communs_seuls(self):
        assert not deja_saisie("Prime de présence", ["Prime d'assiduité"])


def test_message_dit_quoi_faire():
    from app.modules.payroll.domain.primes_habituelles import PrimeHabituelle

    message = message_prime(PrimeHabituelle("Prime de présence", 25.0), "septembre 2026")
    assert "Prime de présence" in message
    assert "25,00 €" in message
    assert "Saisissez-la" in message


def test_les_petits_mots_ne_rapprochent_pas():
    assert not deja_saisie("Prime à la pièce", ["Indemnité à la journée"])
    assert not deja_saisie("Prime au rendement", ["Panier au poste de nuit"])
    assert deja_saisie("Prime à la pièce", ["Prime pièce"])
