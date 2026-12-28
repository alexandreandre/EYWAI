"""Pays de naissance d'un salarié né à l'étranger, lu dans son numéro de sécurité sociale.

Un NIR de personne née hors de France porte « 99 » à la place du département, puis le
code du pays de naissance au Code officiel géographique (COG) de l'INSEE. La DSN veut le
code ISO à deux lettres (S21.G00.30.015) avec « 99 » en département (S21.G00.30.014).

Sources, INSEE, COG au 1er janvier 2026 (https://www.insee.fr/fr/information/8740222),
ouvertes le 27/12/2026 : `v_pays_territoire_2026.csv` (code COG et code ISO) et
`v_codes_extension_2026.csv` (seconds codes d'un pays dont la première série est pleine :
353 pour l'Algérie, 380 pour le Maroc). Les territoires sans code ISO dans le fichier
n'y sont pas : pour eux, rien ne se déduit.
"""

from __future__ import annotations

import re
from typing import Tuple

#: Code ISO du pays → ses codes COG, sans le « 99 » de tête.
_CODES_PAR_PAYS = {
    "AD": "130 630",
    "AE": "247",
    "AF": "212 272",
    "AG": "441",
    "AL": "125 625",
    "AM": "252",
    "AO": "395",
    "AQ": "699",
    "AR": "415 611",
    "AT": "010 110 610 710",
    "AU": "501 651",
    "AW": "431",
    "AX": "160",
    "AZ": "253",
    "BA": "118",
    "BB": "434",
    "BD": "246",
    "BE": "131 631 731",
    "BF": "331",
    "BG": "111 711",
    "BH": "249",
    "BI": "321 721",
    "BJ": "327",
    "BN": "225",
    "BO": "418",
    "BQ": "443",
    "BR": "416 612",
    "BS": "436",
    "BT": "214",
    "BW": "347",
    "BY": "148",
    "BZ": "429",
    "CA": "401 661",
    "CD": "312 722",
    "CF": "323 646",
    "CG": "324 654",
    "CH": "140 640",
    "CI": "326 603",
    "CK": "520",
    "CL": "417",
    "CM": "322",
    "CN": "216 716",
    "CO": "419",
    "CR": "406",
    "CU": "407",
    "CV": "396",
    "CW": "444",
    "CY": "254 643",
    "CZ": "116",
    "DE": "009 109 609 709",
    "DJ": "399",
    "DK": "101 701",
    "DM": "438",
    "DO": "408",
    "DZ": "352 353 354 355 356 357 358 359 360",
    "EC": "420",
    "EE": "106",
    "EG": "301 801",
    "EH": "389",
    "ER": "317",
    "ES": "034 134 170 313 634 734",
    "ET": "315",
    "FI": "105 705",
    "FJ": "508",
    "FM": "516",
    "FO": "158",
    "GA": "328",
    "GB": "032 132 190 632 732",
    "GD": "435",
    "GE": "255",
    "GH": "329",
    "GI": "133",
    "GL": "430",
    "GM": "304",
    "GN": "330",
    "GQ": "314 714",
    "GR": "126 626",
    "GT": "409",
    "GW": "392",
    "GY": "428",
    "HK": "230",
    "HN": "411",
    "HR": "119",
    "HT": "410 616",
    "HU": "112 712",
    "ID": "231",
    "IE": "136 636",
    "IL": "207",
    "IN": "223 663",
    "IO": "308",
    "IQ": "203 653",
    "IR": "204 607",
    "IS": "102 702",
    "IT": "027 127 175 527 627 727",
    "JM": "426",
    "JO": "222",
    "JP": "217",
    "KE": "332",
    "KG": "257",
    "KH": "234 834",
    "KI": "513",
    "KM": "397",
    "KN": "442",
    "KP": "238",
    "KR": "239",
    "KW": "240",
    "KZ": "256",
    "LA": "241 641",
    "LB": "205 650",
    "LC": "439",
    "LI": "113 613",
    "LK": "235",
    "LR": "302",
    "LS": "348",
    "LT": "108",
    "LU": "137 637",
    "LV": "107",
    "LY": "316",
    "MA": "350 370 371 380 381 382 383 384 387 388",
    "MC": "138 638",
    "MD": "151",
    "ME": "120",
    "MG": "333 604",
    "MH": "515",
    "MK": "156 656",
    "ML": "335 605",
    "MM": "224",
    "MN": "242",
    "MO": "232",
    "MR": "336 736",
    "MT": "144 644",
    "MU": "390",
    "MV": "229",
    "MW": "334",
    "MX": "405 655",
    "MY": "227",
    "MZ": "393",
    "NA": "311",
    "NE": "337",
    "NG": "338",
    "NI": "412",
    "NL": "035 135 635",
    "NO": "103 703",
    "NP": "215",
    "NR": "507",
    "NU": "521",
    "NZ": "502",
    "OM": "250",
    "PA": "413",
    "PE": "422",
    "PG": "510",
    "PH": "220",
    "PK": "213",
    "PL": "022 122 622 662",
    "PN": "503",
    "PS": "261",
    "PT": "039 139 185 319 639 739",
    "PW": "517",
    "PY": "421",
    "QA": "248",
    "RO": "114 614",
    "RS": "121 621",
    "RU": "123 623",
    "RW": "340",
    "SA": "201",
    "SB": "512",
    "SC": "398",
    "SD": "343 361",
    "SE": "104 704",
    "SG": "226",
    "SH": "306",
    "SI": "145",
    "SK": "117",
    "SL": "342",
    "SM": "128",
    "SN": "341 645",
    "SO": "318",
    "SR": "437",
    "SS": "349",
    "ST": "394",
    "SV": "414",
    "SX": "445",
    "SY": "206 706",
    "SZ": "391",
    "TD": "344",
    "TG": "345",
    "TH": "219",
    "TJ": "259",
    "TL": "262",
    "TM": "260",
    "TN": "351 385 386",
    "TO": "509",
    "TR": "208 602 658",
    "TT": "433",
    "TV": "511",
    "TW": "236",
    "TZ": "309",
    "UA": "155",
    "UG": "339",
    "US": "404 601",
    "UY": "423",
    "UZ": "258",
    "VA": "129",
    "VC": "440",
    "VE": "424",
    "VN": "243 606",
    "VU": "514",
    "WS": "506",
    "YE": "251",
    "ZA": "303",
    "ZM": "346",
    "ZW": "310",
}

_PAYS_PAR_CODE = {code: iso for iso, codes in _CODES_PAR_PAYS.items() for code in codes.split()}


#: Collectivités du Pacifique, par leur code INSEE d'aujourd'hui.
_PAYS_PAR_COLLECTIVITE = {"986": "WF", "987": "PF", "988": "NC"}
#: 986 a d'abord été toute l'Océanie française : un NIR garde le code du jour de la
#: naissance (INSEE, `v_tom_depuis_1943.csv`, ouvert le 27/12/2026). 98608, les
#: Nouvelles-Hébrides, n'est plus un territoire français : rien ne se déduit.
_PAYS_PAR_ANCIEN_CODE = {
    **dict.fromkeys(("98601", "98602", "98603", "98604", "98605", "98606"), "PF"),
    "98607": "NC",
    "98608": "",
}
#: Mayotte a porté 985 du 20/05/1977 au 23/02/2007 ; avant 1955, 985 était l'Indochine.
_MAYOTTE = "985"

#: « AJACCIO (2A) », « SAINT PAUL (974) » : le département à la fin du lieu.
_LIEU_ET_DEPARTEMENT = re.compile(r"\s*\((?:(2)0?([AB])|(\d{2,3}))\)\s*$", re.IGNORECASE)


def commune_et_departement(lieu: str) -> Tuple[str, str]:
    """Le lieu de naissance de la fiche, et le département écrit à sa suite (ou vide)."""
    texte = str(lieu or "").strip()
    trouve = _LIEU_ET_DEPARTEMENT.search(texte)
    if not trouve:
        return texte, ""
    corse = f"{trouve.group(1)}{trouve.group(2)}".upper() if trouve.group(1) else ""
    return texte[: trouve.start()].strip(), corse or trouve.group(3)


def _ne_a_mayotte(nir: str) -> bool:
    annee = nir[1:3]
    return annee.isdigit() and (int(annee) >= 77 or int(annee) <= 7)


def naissance_hors_metropole(departement: str, nir: str) -> Tuple[str, str]:
    """(département de la DSN, code ISO du pays) d'un salarié né hors de métropole.

    « 97 » pour l'outre-mer, Mayotte comprise, « 98 » pour les collectivités du
    Pacifique, « 99 » pour l'étranger. Le département écrit sur la fiche d'abord, le
    NIR s'il est plus précis ou si la fiche ne suffit pas. Pays vide : rien ne le dit.
    """
    code_nir = nir[5:10]
    codes = [code_nir] if code_nir.startswith(departement) else [departement, code_nir]
    for code in codes:
        if code.startswith("97"):
            return "97", "FR"
        if code.startswith(_MAYOTTE):
            if code == _MAYOTTE or _ne_a_mayotte(nir):
                return "97", "FR"
        elif code.startswith("98"):
            pays = _PAYS_PAR_ANCIEN_CODE.get(code, _PAYS_PAR_COLLECTIVITE.get(code[:3], ""))
            if pays:
                return "98", pays
        elif code.startswith("99"):
            pays = pays_de_naissance_du_nir(nir)
            if pays:
                return "99", pays
    return (departement[:2] if departement.startswith(("97", "98")) else "99"), ""


def pays_de_naissance_du_nir(nir: str) -> str:
    """Le code ISO du pays de naissance, ou vide : né en France, NIR trop court,
    code inconnu."""
    if len(nir) < 10 or nir[5:7] != "99":
        return ""
    return _PAYS_PAR_CODE.get(nir[7:10], "")
