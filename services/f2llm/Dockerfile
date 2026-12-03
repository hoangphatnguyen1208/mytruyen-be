FROM python:3.12-slim
RUN pip install --no-cache-dir onnxruntime==1.32.0 tokenizers==0.23.3 numpy==2.5.5 fastapi==0.135.1 uvicorn==0.42.0 asyncpg==0.31.0 aio-pika==9.6.2
WORKDIR /opt/f2
ADD --checksum=sha256:c6788c28f73ea776129f5a47b73df4fc974b880db73dca75e402002ffaa47913 https://huggingface.co/Sr-Carlos/F2LLM-v2-80M-ONNX/resolve/6dcc8939ec423ce1e8b9d159b633aae63e86378d/onnx/model_int8.onnx model/model.onnx
ADD --checksum=sha256:7e295e5bb91a3d35335f92fa4294a6e4e0ab4aa586db853e14312a62135bfddc https://huggingface.co/codefuse-ai/F2LLM-v2-80M/resolve/ad88d7a126711f1490cd4bad645dc9d3acc2af6a/tokenizer.json model/tokenizer.json
RUN chmod -R a+rX model
COPY __init__.py api.py encoder.py embedding_jobs.py ./f2llm/
USER nobody
CMD ["python","-m","uvicorn","f2llm.api:app","--host","0.0.0.0","--port","8090"]
