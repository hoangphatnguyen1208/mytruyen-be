FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./search_harness/
USER 65534
CMD ["uvicorn", "search_harness.service:app", "--host", "0.0.0.0", "--port", "8091"]
