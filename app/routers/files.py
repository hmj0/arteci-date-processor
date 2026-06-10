import logging
import os
import tempfile

import polars as pl
from fastapi import APIRouter, HTTPException, Query
from minio.error import S3Error
from pydantic import BaseModel, Field

from app.services.date_processor import process_dates_lazy
from app.services.minio_client import get_minio_client
from app.telemetry import get_tracer

router = APIRouter()
tracer = get_tracer(__name__)
logger = logging.getLogger("arteci.files")


def _download_to_temp(bucket: str, file: str) -> str:
    """Télécharge un fichier MinIO vers un fichier temporaire local. Retourne le chemin."""
    client = get_minio_client()

    with tracer.start_as_current_span("minio.download") as span:
        span.set_attribute("minio.bucket", bucket)
        span.set_attribute("minio.file", file)

        if not client.bucket_exists(bucket):
            logger.error(f"Bucket introuvable : {bucket}")
            raise HTTPException(
                status_code=404,
                detail=f"Le bucket '{bucket}' est introuvable sur MinIO.",
            )

        tmp = tempfile.NamedTemporaryFile(suffix=".csv", delete=False)
        tmp.close()

        try:
            client.fget_object(bucket, file, tmp.name)
            span.set_attribute("file.size_bytes", os.path.getsize(tmp.name))
            logger.info(f"Fichier téléchargé : {bucket}/{file}")
            return tmp.name
        except S3Error as e:
            os.unlink(tmp.name)
            if e.code == "NoSuchKey":
                logger.error(f"Fichier introuvable : {bucket}/{file}")
                raise HTTPException(
                    status_code=404,
                    detail=f"Le fichier '{file}' est introuvable dans le bucket '{bucket}'.",
                )
            logger.error(f"Erreur MinIO : {e}")
            raise HTTPException(status_code=500, detail=f"Erreur MinIO : {e}")


@router.get("/columns")
def get_columns(
    bucket: str = Query(..., description="Nom du bucket MinIO"),
    file: str = Query(..., description="Chemin du fichier dans le bucket"),
):
    """Retourne la liste des colonnes présentes dans un fichier stocké dans MinIO."""
    chemin = _download_to_temp(bucket, file)
    try:
        with tracer.start_as_current_span("csv.read_header"):
            df = pl.read_csv(chemin, separator=";", n_rows=0)
        logger.info(f"Colonnes lues : {bucket}/{file} ({len(df.columns)} colonnes)")
        return {"columns": df.columns}
    except pl.exceptions.ComputeError as e:
        logger.error(f"Fichier illisible comme CSV : {bucket}/{file}")
        raise HTTPException(
            status_code=422,
            detail=f"Impossible de lire le fichier '{file}' comme CSV : {e}",
        )
    finally:
        os.unlink(chemin)


class ProcessDateRequest(BaseModel):
    date_columns: list[str] = Field(..., description="Liste des colonnes de dates du fichier")
    date_formats: list[str] = Field(..., description="Formats de chaque colonne (DMY ou MDY), même ordre que date_columns")
    bucket: str = Field(..., description="Nom du bucket MinIO contenant le fichier")
    file: str = Field(..., description="Chemin complet du fichier dans le bucket")


@router.post("/processDate")
def process_date(request: ProcessDateRequest):
    """
    Traite les colonnes de dates du fichier, met à jour le fichier dans MinIO
    et retourne les 100 premières lignes normalisées.
    """
    if len(request.date_columns) != len(request.date_formats):
        raise HTTPException(
            status_code=422,
            detail="date_columns et date_formats doivent avoir la même longueur.",
        )

    for fmt in request.date_formats:
        if fmt.upper() not in ("DMY", "MDY"):
            raise HTTPException(
                status_code=422,
                detail=f"Format non supporté : '{fmt}'. Formats acceptés : DMY, MDY.",
            )

    logger.info(f"Début du traitement : {request.bucket}/{request.file}, colonnes={request.date_columns}")

    chemin_entree = _download_to_temp(request.bucket, request.file)
    chemin_sortie = chemin_entree + ".out.csv"

    try:
        with tracer.start_as_current_span("csv.validate_columns"):
            colonnes = pl.read_csv(chemin_entree, separator=";", n_rows=0).columns
            colonnes_absentes = [c for c in request.date_columns if c not in colonnes]
            if colonnes_absentes:
                logger.error(f"Colonnes inexistantes : {colonnes_absentes}")
                raise HTTPException(
                    status_code=422,
                    detail=f"Colonnes inexistantes dans le fichier : {colonnes_absentes}. "
                           f"Colonnes disponibles : {colonnes}",
                )

        with tracer.start_as_current_span("dates.process_streaming") as span:
            span.set_attribute("date.columns", str(request.date_columns))
            span.set_attribute("date.formats", str(request.date_formats))
            lf = pl.scan_csv(chemin_entree, separator=";", infer_schema=False)
            lf = process_dates_lazy(lf, request.date_columns, request.date_formats)
            lf.sink_csv(chemin_sortie, separator=";")

        with tracer.start_as_current_span("minio.upload") as span:
            span.set_attribute("minio.bucket", request.bucket)
            span.set_attribute("minio.file", request.file)
            span.set_attribute("file.size_bytes", os.path.getsize(chemin_sortie))
            client = get_minio_client()
            try:
                client.fput_object(
                    request.bucket,
                    request.file,
                    chemin_sortie,
                    content_type="text/csv",
                )
            except S3Error as e:
                logger.error(f"Échec de l'écriture dans MinIO : {e}")
                raise HTTPException(status_code=500, detail=f"Erreur lors de l'écriture dans MinIO : {e}")

        with tracer.start_as_current_span("csv.preview"):
            preview = pl.read_csv(chemin_sortie, separator=";", n_rows=100, infer_schema=False)

        logger.info(f"Traitement terminé : {request.bucket}/{request.file}")
        return {"preview": preview.to_dicts()}

    except pl.exceptions.ComputeError as e:
        logger.error(f"Erreur de traitement : {e}")
        raise HTTPException(
            status_code=422,
            detail=f"Erreur lors du traitement du fichier '{request.file}' : {e}",
        )
    finally:
        for chemin in (chemin_entree, chemin_sortie):
            if os.path.exists(chemin):
                os.unlink(chemin)