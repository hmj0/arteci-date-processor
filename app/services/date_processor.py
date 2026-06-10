import polars as pl

# Formats supportés en entrée, par priorité.
# Chaque entrée : (format_polars, description)
FORMATS_DMY = [
    "%d/%m/%Y %H:%M:%S",
    "%d-%m-%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%d-%m-%Y %H:%M",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d/%m/%y",
    "%d-%m-%y",
]

FORMATS_MDY = [
    "%m/%d/%Y %H:%M:%S",
    "%m-%d-%Y %H:%M:%S",
    "%m/%d/%Y %H:%M",
    "%m-%d-%Y %H:%M",
    "%m/%d/%Y",
    "%m-%d-%Y",
    "%m/%d/%y",
    "%m-%d-%y",
]

# Formats non ambigus (ISO, timestamps) testés en dernier recours
FORMATS_COMMUNS = [
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y/%m/%d %H:%M:%S",
    "%Y-%m-%d",
    "%Y/%m/%d",
]

# Format de sortie exigé par Artefact : JJ-MM-AAAA HH:mm:ss
OUTPUT_FORMAT = "%d-%m-%Y %H:%M:%S"


def normalize_date_column(df: pl.DataFrame, column: str, declared_format: str) -> pl.DataFrame:
    """
    Normalise une colonne de dates vers le format JJ-MM-AAAA HH:mm:ss.

    Stratégie :
    1. Essayer les formats du type déclaré (DMY ou MDY) en priorité
    2. Essayer les formats de l'autre type (gestion des colonnes mixtes)
    3. Essayer les formats communs (ISO, timestamps)
    4. Si aucun format ne marche pour une cellule, la garder telle quelle
    """
    if declared_format.upper() == "DMY":
        formats_a_essayer = FORMATS_DMY + FORMATS_MDY + FORMATS_COMMUNS
    else:
        formats_a_essayer = FORMATS_MDY + FORMATS_DMY + FORMATS_COMMUNS

    # On part de la colonne originale (en texte)
    col_origine = pl.col(column).cast(pl.Utf8)

    # On construit une expression qui essaie chaque format dans l'ordre :
    # coalesce prend la première valeur non-nulle
    tentatives = [
        col_origine.str.strptime(pl.Datetime, fmt, strict=False)
        for fmt in formats_a_essayer
    ]

    expression = (
        pl.coalesce(tentatives)
        .dt.strftime(OUTPUT_FORMAT)
        # Règle métier : cellule mal formatée -> on la retourne telle quelle
        .fill_null(col_origine)
        .alias(column)
    )

    return df.with_columns(expression)


def process_dates(
    df: pl.DataFrame,
    date_columns: list[str],
    date_formats: list[str],
) -> pl.DataFrame:
    """Normalise toutes les colonnes de dates spécifiées."""
    for column, declared_format in zip(date_columns, date_formats):
        df = normalize_date_column(df, column, declared_format)
    return df

def process_dates_lazy(
    lf: pl.LazyFrame,
    date_columns: list[str],
    date_formats: list[str],
) -> pl.LazyFrame:
    """
    Version lazy/streaming de process_dates : construit le plan de traitement
    sans rien exécuter. L'exécution se fait en streaming via sink_csv.
    """
    expressions = []
    for column, declared_format in zip(date_columns, date_formats):
        if declared_format.upper() == "DMY":
            formats_a_essayer = FORMATS_DMY + FORMATS_MDY + FORMATS_COMMUNS
        else:
            formats_a_essayer = FORMATS_MDY + FORMATS_DMY + FORMATS_COMMUNS

        col_origine = pl.col(column).cast(pl.Utf8)
        tentatives = [
            col_origine.str.strptime(pl.Datetime, fmt, strict=False)
            for fmt in formats_a_essayer
        ]
        expressions.append(
            pl.coalesce(tentatives)
            .dt.strftime(OUTPUT_FORMAT)
            .fill_null(col_origine)
            .alias(column)
        )

    return lf.with_columns(expressions)