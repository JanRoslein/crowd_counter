FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# System deps: ffmpeg for video conversion, libgl/libglib for opencv
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libgl1 \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    && rm -rf /var/lib/apt/lists/*

# Install PyTorch CPU wheels (no CUDA)
RUN pip install --upgrade pip && \
    pip install --index-url https://download.pytorch.org/whl/cpu \
        torch==2.7.1 torchvision==0.22.1

COPY requirements.txt /app/requirements.txt
RUN pip install -r /app/requirements.txt

COPY . /app

# Bake the model weights into the image. If weights/ already contains the
# VisDrone fine-tune this is a no-op; otherwise it is downloaded at build time
# so the worker never downloads weights at runtime.
RUN python scripts/download_weights.py

# Compile translation catalogs (.po -> .mo) for Flask-Babel.
RUN pybabel compile -d translations

RUN mkdir -p /app/uploads /app/results /app/weights

EXPOSE 5000

CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "2", "--threads", "8", "--timeout", "300", "wsgi:app"]
