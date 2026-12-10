FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py analysis_core.py site_fetcher.py company_search.py usage_history.py ./
COPY scripts/verify_cloud_sql.py ./scripts/verify_cloud_sql.py

EXPOSE 8080

CMD ["sh", "-c", "streamlit run app.py --server.address=0.0.0.0 --server.port=${PORT:-8080} --server.headless=true --client.showErrorDetails=none"]
