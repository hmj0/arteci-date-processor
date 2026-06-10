from minio import Minio
from minio.error import S3Error

from app.config import settings


def get_minio_client() -> Minio:
    """Crée et retourne un client MinIO."""
    return Minio(
        settings.MINIO_ENDPOINT,
        access_key=settings.MINIO_ACCESS_KEY,
        secret_key=settings.MINIO_SECRET_KEY,
        secure=settings.MINIO_SECURE,
    )


def check_connection() -> bool:
    """Vérifie que la connexion à MinIO fonctionne."""
    try:
        client = get_minio_client()
        client.list_buckets()
        return True
    except S3Error:
        return False
    except Exception:
        return False