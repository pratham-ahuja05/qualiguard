# Report rendering and the browser check. Not part of the running product.
FROM python:3.12-slim
ENV PLAYWRIGHT_BROWSERS_PATH=/browsers PYTHONDONTWRITEBYTECODE=1
WORKDIR /tools
COPY requirements.txt .
# libatomic1 is needed by the Node runtime bundled with Playwright.
RUN pip install --no-cache-dir --require-hashes -r requirements.txt \
 && apt-get update \
 && apt-get install -y --no-install-recommends libatomic1 fonts-liberation poppler-utils \
 && playwright install --with-deps --only-shell chromium \
 && rm -rf /var/lib/apt/lists/*
COPY *.py *.css ./
