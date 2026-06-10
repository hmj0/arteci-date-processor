import polars as pl

from app.services.date_processor import process_dates, process_dates_lazy


def test_format_mdy_simple():
    """Une date MDY évidente est normalisée."""
    df = pl.DataFrame({"D": ["07/17/2019"]})
    result = process_dates(df, ["D"], ["MDY"])
    assert result["D"][0] == "17-07-2019 00:00:00"


def test_format_dmy_simple():
    """Une date DMY évidente est normalisée."""
    df = pl.DataFrame({"D": ["25/03/2020"]})
    result = process_dates(df, ["D"], ["DMY"])
    assert result["D"][0] == "25-03-2020 00:00:00"


def test_formats_mixtes_dans_une_colonne():
    """Règle métier : DMY et MDY mélangés dans la même colonne."""
    df = pl.DataFrame({"D": ["25/03/2020", "07/17/2019"]})
    result = process_dates(df, ["D"], ["DMY"])
    assert result["D"][0] == "25-03-2020 00:00:00"  # DMY
    assert result["D"][1] == "17-07-2019 00:00:00"  # MDY détecté malgré déclaration DMY


def test_date_ambigue_suit_le_format_declare():
    """05/03/2020 est ambigu : c'est le format déclaré qui tranche."""
    df = pl.DataFrame({"D": ["05/03/2020"]})
    assert process_dates(df, ["D"], ["DMY"])["D"][0] == "05-03-2020 00:00:00"
    assert process_dates(df, ["D"], ["MDY"])["D"][0] == "03-05-2020 00:00:00"


def test_cellule_invalide_conservee():
    """Règle métier : une cellule mal formatée est retournée telle quelle."""
    df = pl.DataFrame({"D": ["pas une date"]})
    result = process_dates(df, ["D"], ["DMY"])
    assert result["D"][0] == "pas une date"


def test_cellule_vide_conservee():
    """Une cellule vide ne doit pas faire échouer le traitement."""
    df = pl.DataFrame({"D": ["25/03/2020", ""]})
    result = process_dates(df, ["D"], ["DMY"])
    assert result["D"][0] == "25-03-2020 00:00:00"


def test_format_iso_avec_heure():
    """Les timestamps ISO sont supportés et l'heure est conservée."""
    df = pl.DataFrame({"D": ["2021-06-15 14:30:00"]})
    result = process_dates(df, ["D"], ["DMY"])
    assert result["D"][0] == "15-06-2021 14:30:00"


def test_plusieurs_colonnes_formats_differents():
    """Chaque colonne suit son propre format déclaré."""
    df = pl.DataFrame({"A": ["05/03/2020"], "B": ["05/03/2020"]})
    result = process_dates(df, ["A", "B"], ["DMY", "MDY"])
    assert result["A"][0] == "05-03-2020 00:00:00"
    assert result["B"][0] == "03-05-2020 00:00:00"


def test_colonne_non_demandee_intacte():
    """Les colonnes hors date_columns ne sont pas modifiées."""
    df = pl.DataFrame({"D": ["07/17/2019"], "NOM": ["Sam Leroy"]})
    result = process_dates(df, ["D"], ["MDY"])
    assert result["NOM"][0] == "Sam Leroy"


def test_version_lazy_equivalente():
    """La version streaming (lazy) produit le même résultat que la version eager."""
    data = {"D": ["25/03/2020", "07/17/2019", "invalide", "2021-06-15 14:30:00"]}
    eager = process_dates(pl.DataFrame(data), ["D"], ["DMY"])
    lazy = process_dates_lazy(pl.LazyFrame(data), ["D"], ["DMY"]).collect()
    assert eager["D"].to_list() == lazy["D"].to_list()