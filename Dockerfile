FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml ./
COPY repair_agent ./repair_agent
COPY data ./data
COPY knowledge ./knowledge
COPY queries ./queries
RUN pip install --no-cache-dir -e . \
 && python -c "from repair_agent.rag import MiniLM; MiniLM()" \
 && useradd --create-home app && chown -R app /app
USER app
EXPOSE 8000
HEALTHCHECK --interval=15s CMD python -c "import urllib.request as u; u.urlopen('http://localhost:8000/health')"
CMD ["sh", "-c", "python -m repair_agent.cli setup && exec uvicorn repair_agent.api:app --host 0.0.0.0 --port 8000"]
