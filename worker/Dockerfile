FROM python:3.12-slim
WORKDIR /opt/astra
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && python -c "from zoneinfo import ZoneInfo; ZoneInfo('America/New_York')"
COPY *.py ./
COPY selective-plan.json ./data/selective-plan.json
USER 65534:65534
CMD ["python","-Bu","cloud_worker.py"]
