FROM ghcr.io/astral-sh/uv:0.13.0-python3.12-trixie-slim
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY *.py ./
COPY sql/ ./sql/
COPY sources.json ./
ENTRYPOINT ["uv", "run", "--locked", "pipeline.py"]
