FROM python:3.13-slim

WORKDIR /app

ARG PORT=3128
ENV PORT=${PORT}

COPY pyproject.toml README.md ./
COPY webhook_distributor ./webhook_distributor
RUN pip3 install --no-cache-dir .

# Mount or bake a config: webhook-distributor.toml (preferred) or legacy webhooks.txt.
# Secrets referenced as ${VAR} come from the container environment (env_file in compose).
EXPOSE ${PORT}

CMD ["sh", "-c", "exec wd serve --host 0.0.0.0 --port ${PORT} --log-file ''"]
