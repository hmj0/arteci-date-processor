import os


class Settings:
    """Configuration de l'application, lue depuis les variables d'environnement."""

    MINIO_ENDPOINT: str = os.getenv("MINIO_ENDPOINT", "localhost:9005")
    MINIO_ACCESS_KEY: str = os.getenv("MINIO_ACCESS_KEY", "admin")
    MINIO_SECRET_KEY: str = os.getenv("MINIO_SECRET_KEY", "password123")
    MINIO_SECURE: bool = os.getenv("MINIO_SECURE", "false").lower() == "true"
    # Observabilité : si vide, les traces s'affichent dans la console (debug)
    OTEL_SERVICE_NAME: str = os.getenv("OTEL_SERVICE_NAME", "arteci-date-processor")
    OTEL_EXPORTER_OTLP_ENDPOINT: str = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")



settings = Settings()