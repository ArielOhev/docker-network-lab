# Lab portal v2: FastAPI app in a multi-stage image.
# Build and run: docker compose up -d --build   (image docker-network-lab/portal:2.0)

# ---------- Stage 1 "build": make a virtual env with the Python packages ----------

# 1. Pinned base image: Python 3.13.18 on Debian slim. "AS build" names the
#    stage so stage 2 can copy from it.
FROM python:3.13.18-slim AS build

# 2. A virtual env in /opt/venv: every package lands in one folder that
#    stage 2 can copy as a whole.
RUN python -m venv /opt/venv

# 3. Only the requirements file first. The slow pip install below is then
#    cached until requirements.txt itself changes.
COPY requirements.txt .

# 4. Install the pinned packages into the venv. --no-cache-dir keeps pip's
#    download cache out of the layer.
RUN /opt/venv/bin/pip install --no-cache-dir -r requirements.txt

# ---------- Stage 2 "runtime": the image we ship ----------

# 5. Start again from the same clean base. Nothing from stage 1 comes along
#    unless we copy it.
FROM python:3.13.18-slim

# 6. No .pyc files (the app folder is read-only), log lines show up in
#    `docker logs` at once, and the venv's programs come first on PATH.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

# 7. A system user with no home and no login shell: the app never runs as root.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin portal

# 7a. Security patches: install Debian's fixed versions of OS packages
#     (glibc, OpenSSL, zstd) that a Trivy scan flagged, then drop the apt lists.
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/*

# 8. Take only the finished venv from stage 1.
COPY --from=build /opt/venv /opt/venv

# 8a. pip is only needed to build. Removing it (from the venv and from the base
#     image) also removes the libraries it bundles, which Trivy flagged.
#     Full paths: PATH puts the venv first, so a bare "python" is the venv one.
RUN /opt/venv/bin/python -m pip uninstall -y pip \
 && /usr/local/bin/python -m pip uninstall -y pip

# 9. The app's folder inside the image; the next paths are relative to it.
WORKDIR /srv

# 10. App code, then the website last because it changes most often. The files
#     stay owned by root, so the app user can read them but not change them.
COPY app/ app/
COPY site/ site/

# 11. Everything from here on, including the running app, uses the portal user.
USER portal

# 12. Documentation: uvicorn listens on port 8000 inside the container.
EXPOSE 8000

# 13. Docker marks the container unhealthy if /api/health stops answering.
#     The slim image has no curl or wget, so Python's own urllib does the check.
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2)"]

# 14. Start the app: uvicorn serves app/main.py's `app` on all interfaces.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
