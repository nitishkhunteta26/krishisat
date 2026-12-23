# KrishiSat — crop monitoring (FastAPI). Production image.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MPLBACKEND=Agg \
    MPLCONFIGDIR=/tmp/mpl \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# rasterio ships its own GDAL, but that GDAL still links against libexpat from
# the OS — absent in python:*-slim, so `import rasterio` fails without this.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libexpat1 \
    && rm -rf /var/lib/apt/lists/*

# Dependencies first (better layer caching). gunicorn is the prod server.
COPY requirements.txt .
RUN pip install -r requirements.txt gunicorn

# App code + frontend (data/ is a mounted volume, .env is injected as env vars).
COPY app ./app
COPY static ./static
RUN mkdir -p data/uploads

EXPOSE 8000

# 2 workers: each loads numpy/matplotlib (~150 MB), so this stays a good
# neighbour on a shared 4 GB box. --timeout 180 covers slow Copernicus calls
# and PDF/map rendering.
CMD ["gunicorn", "app.main:app", \
     "-k", "uvicorn.workers.UvicornWorker", \
     "-w", "2", "-b", "0.0.0.0:8000", \
     "--timeout", "180", "--graceful-timeout", "30", \
     "--access-logfile", "-", "--error-logfile", "-"]
