FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.11.15 /uv /bin/uv
WORKDIR /opt/f2
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache
ENV PATH="/opt/f2/.venv/bin:$PATH"
ADD --checksum=sha256:c6788c28f73ea776129f5a47b73df4fc974b880db73dca75e402002ffaa47913 https://huggingface.co/Sr-Carlos/F2LLM-v2-80M-ONNX/resolve/6dcc8939ec423ce1e8b9d159b633aae63e86378d/onnx/model_int8.onnx model/model.onnx
ADD --checksum=sha256:7e295e5bb91a3d35335f92fa4294a6e4e0ab4aa586db853e14312a62135bfddc https://huggingface.co/codefuse-ai/F2LLM-v2-80M/resolve/ad88d7a126711f1490cd4bad645dc9d3acc2af6a/tokenizer.json model/tokenizer.json
RUN chmod -R a+rX model
COPY src ./src
USER nobody
CMD ["python","-m","uvicorn","src.main:app","--host","0.0.0.0","--port","8090"]
