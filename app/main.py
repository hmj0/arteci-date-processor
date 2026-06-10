from fastapi import FastAPI

from app.routers import files
from app.telemetry import setup_logging, setup_telemetry

setup_logging()

app = FastAPI(
    title="ARTECI Date Processor API",
    description="API de standardisation des formats de date - Challenge Artefact",
    version="0.1.0",
)

setup_telemetry(app)

app.include_router(files.router)


@app.get("/health")
def health():
    """Endpoint de santé pour vérifier que l'API tourne."""
    return {"status": "ok"}