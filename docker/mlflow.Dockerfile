# MLflow server with the Postgres driver (the stock image has none).
FROM python:3.12-slim
RUN pip install --no-cache-dir mlflow==3.19.0 psycopg2-binary==2.9.10
EXPOSE 5000
