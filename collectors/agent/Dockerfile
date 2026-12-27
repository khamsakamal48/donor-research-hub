# The agent: Claude Code and one private browser per researcher. Build context: collectors/
FROM mcr.microsoft.com/playwright/python:v1.66.1-noble
ARG CLAUDE_CODE_VERSION=2.1.358
RUN apt-get update && apt-get install -y --no-install-recommends \
        xvfb x11vnc openbox novnc nodejs npm bsdextrautils bsdutils tini python3-venv && rm -rf /var/lib/apt/lists/*
RUN npm install -g --no-audit --no-fund "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" && claude --version
# its own Python environment: the base image's packages belong to the operating system
RUN python3 -m venv /opt/agent && /opt/agent/bin/pip install --no-cache-dir "fastapi==0.115.6" "uvicorn[standard]==0.32.1" "httpx==0.28.1" "pydantic>=2.10,<3" \
        "playwright==1.66.1" "mcp>=1.20,<2"
# one Linux user per workspace
RUN for n in $(seq 1 9); do useradd --no-create-home --shell /usr/sbin/nologin "ws$n"; done
# Researchers sign in with the ordinary current Chrome. It is as new as this image: rebuild monthly (CHROME_AS_OF=<date>).
ARG CHROME_AS_OF=2026-12-26
RUN echo "Chrome as of ${CHROME_AS_OF}" && curl -fsSL -o /tmp/chrome.deb https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb \
    && apt-get update && apt-get install -y --no-install-recommends /tmp/chrome.deb && rm -rf /tmp/chrome.deb /var/lib/apt/lists/* \
    && ln -s /opt/google/chrome/google-chrome /usr/local/bin/workspace-chrome && google-chrome-stable --version
COPY agent/policy.json /etc/opt/chrome/policies/managed/hub.json
COPY agent/ /app/agent/
RUN chmod 755 /app/agent/open-in-workspace
ENV PATH=/opt/agent/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app CHROME_BIN=/usr/local/bin/workspace-chrome
WORKDIR /app
VOLUME /profiles
EXPOSE 8000 8080
HEALTHCHECK --interval=30s --timeout=5s CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')" || exit 1
ENTRYPOINT ["tini", "--"]
CMD ["python3", "-m", "agent.service"]
