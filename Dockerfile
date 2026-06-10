# ---------- Stage 1 : build des dépendances ----------
FROM python:3.12-slim AS builder

# uv : installation rapide et reproductible des dépendances
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

# Copier uniquement les fichiers de dépendances d'abord
# (le cache Docker n'est invalidé que si elles changent)
COPY pyproject.toml uv.lock ./

# Installer les dépendances dans un venv, sans le code
RUN uv sync --frozen --no-dev --no-install-project

# ---------- Stage 2 : image finale minimale ----------
FROM python:3.12-slim

# Bonne pratique sécurité : ne pas tourner en root
RUN useradd --create-home --shell /bin/bash appuser

WORKDIR /app

# Récupérer le venv du stage builder
COPY --from=builder /app/.venv /app/.venv

# Copier le code de l'application
COPY app/ ./app/

ENV PATH="/app/.venv/bin:$PATH"
ENV PYTHONUNBUFFERED=1

USER appuser

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
