# The build context is this folder: docker build -t practice-agent examples/practice_agent
FROM python:3.13-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOST=0.0.0.0 PORT=8090
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && python -m compileall -q /usr/local/lib/python3.13/site-packages
COPY __init__.py agent.py guard.py practice_agent/
RUN useradd --system --no-create-home practice
USER practice
EXPOSE 8090
CMD ["python", "-m", "practice_agent.agent"]
