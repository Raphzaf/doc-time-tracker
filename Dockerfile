FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY doctime ./doctime
COPY migrations ./migrations
COPY scripts ./scripts
COPY app.py .
COPY .streamlit ./.streamlit

RUN useradd --create-home app && chown -R app /app
USER app

EXPOSE 8000 8501
# Par défaut l'API. Le dashboard est lancé par docker-compose avec une autre commande.
CMD ["sh", "-c", "python -m doctime.migrate && uvicorn doctime.api:app --host 0.0.0.0 --port 8000"]
