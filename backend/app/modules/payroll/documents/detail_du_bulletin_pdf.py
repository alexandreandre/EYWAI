"""Impression détaillée du bulletin : le tableau de l'onglet « Détail », en PDF.

Même source que l'écran (`detail_du_bulletin.construire_detail`) : chaque ligne
de brut, chaque cotisation avec sa base et ses taux salarial et patronal, le
net, l'impôt, les compteurs, les heures et les cumuls. Une valeur absente
s'imprime « — ». Ce n'est pas le bulletin remis au salarié : le titre le dit.
"""

from __future__ import annotations

from html import escape
from typing import Any

STATUTS = {"valide": "validé", "brouillon": "brouillon, non validé"}


def _e(texte: Any) -> str:
    return escape(str(texte if texte is not None else ""))


def nombre_fr(valeur: float | None, decimales: int = 2) -> str:
    """« 1 234,56 » ; « — » quand le bulletin n'a pas la valeur."""
    if valeur is None:
        return "—"
    texte = f"{valeur:,.{decimales}f}".replace(",", " ").replace(".", ",")
    return texte


def taux_fr(valeur: float | None) -> str:
    """Un taux tel qu'enregistré, sans zéros inutiles : « 6,9 », « 0,016 »."""
    if valeur is None:
        return "—"
    texte = f"{valeur:.4f}".rstrip("0").rstrip(".")
    return texte.replace(".", ",")


def _quantite(valeur: float | None) -> str:
    return taux_fr(valeur)


def _cellules(valeurs: list[str], classes: list[str] | None = None) -> str:
    classes = classes or [""] * len(valeurs)
    return "".join(f'<td class="{c}">{v}</td>' for v, c in zip(valeurs, classes))


def _table_brut(brut: dict[str, Any]) -> str:
    lignes = []
    for ligne in brut["lignes"]:
        style = "info" if ligne["information"] else "sous-total" if ligne["sous_total"] else ""
        libelle = _e(ligne["libelle"]) + (" *" if ligne["corrigee"] else "")
        lignes.append(
            f'<tr class="{style}">'
            + _cellules(
                [
                    libelle,
                    _quantite(ligne["quantite"]),
                    taux_fr(ligne["taux"]),
                    nombre_fr(ligne["gain"]) if ligne["gain"] is not None else "",
                    nombre_fr(ligne["retenue"]) if ligne["retenue"] is not None else "",
                ],
                ["", "n", "n", "n", "n"],
            )
            + "</tr>"
        )
    lignes.append(
        '<tr class="total">'
        + _cellules(["SALAIRE BRUT", "", "", nombre_fr(brut["total"]), ""], ["", "n", "n", "n", "n"])
        + "</tr>"
    )
    return (
        "<h2>Salaire brut</h2><table><thead><tr><th>Rubrique</th><th>Quantité / base</th>"
        "<th>Taux</th><th>Gain</th><th>Retenue</th></tr></thead><tbody>"
        + "".join(lignes)
        + "</tbody></table>"
    )


def _table_cotisations(cotisations: dict[str, Any]) -> str:
    lignes = []
    for rubrique in cotisations["rubriques"]:
        lignes.append(f'<tr class="rubrique"><td colspan="6">{_e(rubrique["libelle"])}</td></tr>')
        for ligne in rubrique["lignes"]:
            libelle = _e(ligne["libelle"]) + (" *" if ligne["corrigee"] else "")
            lignes.append(
                "<tr>"
                + _cellules(
                    [
                        libelle,
                        nombre_fr(ligne["base"]),
                        taux_fr(ligne["taux_salarial"]),
                        nombre_fr(ligne["montant_salarial"]),
                        taux_fr(ligne["taux_patronal"]),
                        nombre_fr(ligne["montant_patronal"]),
                    ],
                    ["", "n", "n", "n", "n", "n"],
                )
                + "</tr>"
            )
    lignes.append(
        '<tr class="total">'
        + _cellules(
            [
                "TOTAL DES COTISATIONS ET CONTRIBUTIONS",
                "",
                "",
                nombre_fr(cotisations["total_salarial"]),
                "",
                nombre_fr(cotisations["total_patronal"]),
            ],
            ["", "n", "n", "n", "n", "n"],
        )
        + "</tr>"
    )
    return (
        "<h2>Cotisations et contributions</h2><table><thead><tr><th>Rubrique</th><th>Base</th>"
        "<th>Taux salarial %</th><th>Montant salarial</th><th>Taux patronal %</th>"
        "<th>Montant patronal</th></tr></thead><tbody>"
        + "".join(lignes)
        + "</tbody></table>"
    )


def _table_net(net: dict[str, Any]) -> str:
    lignes = [
        f'<tr><td>{_e(l["libelle"])}</td><td class="n">{nombre_fr(l["montant"])}</td></tr>'
        for l in net["lignes"]
    ]
    for ligne in net["apres_cotisations"]:
        lignes.append(
            f'<tr><td>{_e(ligne["libelle"])}</td><td class="n">{nombre_fr(ligne["montant"])}</td></tr>'
        )
    impot = net["impot"]
    lignes.append(
        "<tr><td>Impôt sur le revenu prélevé à la source — base "
        f'{nombre_fr(impot["base"])}, taux {taux_fr(impot["taux"])} %</td>'
        f'<td class="n">{nombre_fr(impot["montant"])}</td></tr>'
    )
    lignes.append(
        f'<tr class="total"><td>NET À PAYER</td><td class="n">{nombre_fr(net["net_a_payer"])}</td></tr>'
    )
    lignes.append(
        f'<tr><td>Coût total employeur</td><td class="n">{nombre_fr(net["cout_employeur"])}</td></tr>'
    )
    lignes.append(
        "<tr><td>dont allègements de cotisations patronales</td>"
        f'<td class="n">{nombre_fr(net["allegements"])}</td></tr>'
    )
    return (
        '<h2>Net et impôt</h2><table class="etroit"><tbody>' + "".join(lignes) + "</tbody></table>"
    )


def _table_compteurs(compteurs: dict[str, Any] | None) -> str:
    if not compteurs:
        return "<h2>Compteurs</h2><p>Compteurs non enregistrés sur ce bulletin.</p>"
    entetes = "".join(
        f'<th class="n">{_e(c["titre"])}{"<br/><small>" + _e(c["periode"]) + "</small>" if c.get("periode") else ""}</th>'
        for c in compteurs["colonnes"]
    )
    lignes = []
    for cle, libelle in (("acquis", "Acquis"), ("pris", "Pris"), ("solde", "Solde")):
        cellules = "".join(f'<td class="n">{nombre_fr(c[cle])}</td>' for c in compteurs["colonnes"])
        lignes.append(f"<tr><td>{libelle}</td>{cellules}</tr>")
    date = compteurs.get("date_reference")
    notes = "".join(f"<li>{_e(n)}</li>" for n in compteurs.get("notes") or [])
    return (
        f'<h2>Compteurs{" au " + _e(date) if date else ""}</h2>'
        f"<table><thead><tr><th></th>{entetes}</tr></thead><tbody>{''.join(lignes)}</tbody></table>"
        + (f"<ul>{notes}</ul>" if notes else "")
    )


def _table_valeurs(titre: str, lignes: list[dict[str, Any]] | None, vide: str, aide: str = "") -> str:
    if not lignes:
        return f"<h2>{_e(titre)}</h2><p>{_e(vide)}</p>"
    corps = "".join(
        f'<tr><td>{_e(l["libelle"])}</td><td class="n">'
        f'{nombre_fr(l["valeur"]) if l["valeur"] is None or isinstance(l["valeur"], (int, float)) else _e(l["valeur"])}'
        f'{" " + _e(l["unite"]) if l["valeur"] is not None else ""}</td></tr>'
        for l in lignes
    )
    note = f'<p class="aide">{_e(aide)}</p>' if aide else ""
    return f'<h2>{_e(titre)}</h2><table class="etroit"><tbody>{corps}</tbody></table>{note}'


STYLE = """
@page { size: A4; margin: 12mm 10mm; @bottom-right { content: "Page " counter(page) " / " counter(pages); font-size: 8pt; } }
body { font-family: Helvetica, Arial, sans-serif; font-size: 8.5pt; color: #1f2937; }
h1 { font-size: 13pt; margin: 0 0 2mm 0; }
h2 { font-size: 10pt; margin: 5mm 0 1.5mm 0; color: #1e3a5f; }
.entete { margin-bottom: 3mm; }
.entete td { padding: 0.5mm 3mm 0.5mm 0; }
.mention { font-size: 8pt; color: #6b7280; }
table { width: 100%; border-collapse: collapse; }
table.etroit { width: 70%; }
th { background: #e8eef6; text-align: left; padding: 1.2mm 1.5mm; font-weight: bold; border-bottom: 0.3mm solid #9ca3af; }
td { padding: 0.8mm 1.5mm; border-bottom: 0.1mm solid #e5e7eb; vertical-align: top; }
th.n, td.n { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
tr.rubrique td { font-weight: bold; background: #f3f4f6; }
tr.total td { font-weight: bold; border-top: 0.3mm solid #6b7280; }
tr.info td { color: #6b7280; font-style: italic; }
tr.sous-total td { font-style: italic; }
p.aide { font-size: 7.5pt; color: #6b7280; }
thead { display: table-header-group; }
tr { page-break-inside: avoid; }
"""


def detail_en_html(detail: dict[str, Any], statut: str | None = None) -> str:
    entete = detail["entete"]
    titre = f"Bulletin détaillé — {entete['periode']}"
    infos = [
        ("Salarié", entete.get("salarie")),
        ("Matricule", entete.get("matricule")),
        ("Emploi", entete.get("emploi")),
        ("Statut", entete.get("statut")),
        ("Contrat", entete.get("type_contrat")),
        ("Société", entete.get("entreprise")),
        ("Période", f"du {entete['du']} au {entete['au']}" if entete.get("du") and entete.get("au") else None),
        ("Bulletin", STATUTS.get(str(statut or ""), statut)),
    ]
    lignes_entete = "".join(
        f"<tr><td><strong>{_e(libelle)}</strong></td><td>{_e(valeur)}</td></tr>"
        for libelle, valeur in infos
        if valeur
    )
    corps = "".join(
        [
            _table_brut(detail["brut"]),
            _table_cotisations(detail["cotisations"]),
            _table_net(detail["net"]),
            _table_compteurs(detail.get("compteurs")),
            _table_valeurs(
                "Heures du mois",
                detail.get("heures"),
                "Aucune heure lue sur ce bulletin.",
                detail.get("aide_heures") or "",
            ),
            _table_valeurs("Cumuls de l'année", detail.get("cumuls"), "Cumuls non enregistrés sur ce bulletin."),
        ]
    )
    return (
        "<!DOCTYPE html><html lang=\"fr\"><head><meta charset=\"utf-8\"/>"
        f"<title>{_e(titre)}</title><style>{STYLE}</style></head><body>"
        f"<h1>{_e(titre)}</h1>"
        '<p class="mention">Tableau de contrôle tiré du bulletin enregistré dans Martine, '
        "ligne par ligne. Ce n'est pas le bulletin remis au salarié. « — » : valeur absente du "
        "bulletin. * : ligne corrigée à la main.</p>"
        f'<table class="entete">{lignes_entete}</table>'
        f"{corps}</body></html>"
    )


def detail_en_pdf(detail: dict[str, Any], statut: str | None = None) -> bytes:
    from weasyprint import HTML

    return HTML(string=detail_en_html(detail, statut)).write_pdf()
