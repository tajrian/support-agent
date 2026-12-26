FROM python:3.15-slim
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
COPY fde-data-pack/orders.csv fde-data-pack/mock_payments.py fde-data-pack/
COPY fde-data-pack/policies fde-data-pack/policies
COPY docker-compose.yml .
COPY deploy deploy
RUN useradd --system agent
USER agent
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
