FROM python:3.12-slim
WORKDIR /srv
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-fra && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend /srv/backend
COPY frontend /srv/frontend
COPY corpus_national /srv/corpus_national
COPY scripts /srv/scripts
# PDF source archive stays in the controlled repository/workflows, not in the web runtime.
# Its text and page metadata are already indexed in the existing Neon corpus.
COPY database /srv/database
ENV PYTHONPATH=/srv/backend
EXPOSE 8000
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000"]
COPY frontend/auth-config.render.js /srv/frontend/auth-config.js
