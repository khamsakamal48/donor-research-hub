"""Settings from the environment. On the server they come from deploy/podman/settings/hub.env."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _list(name: str) -> list[str]:
    return [x.strip() for x in os.environ.get(name, "").split(",") if x.strip()]


def _named(name: str) -> dict[str, str]:
    """"claude-kamal=tok1,claude-ops=tok2" -> {"tok1": "claude-kamal", ...}"""
    out = {}
    for item in _list(name):
        label, _, token = item.partition("=")
        if label.strip() and token.strip():
            out[token.strip()] = label.strip()
    return out


@dataclass(frozen=True)
class Settings:
    database_url: str = os.environ.get("HUB_DATABASE_URL", "postgresql://hub_app:hub@localhost:5432/donor_hub")
    # auth: "entra" in production; "dev" trusts an X-Dev-User header (never enable on the internet)
    auth_mode: str = os.environ.get("HUB_AUTH_MODE", "entra")
    entra_tenant_id: str = os.environ.get("ENTRA_TENANT_ID", "")
    entra_api_audience: str = os.environ.get("ENTRA_API_AUDIENCE", "")      # api://<app-client-id>
    entra_client_id: str = os.environ.get("ENTRA_CLIENT_ID", "")            # SPA client id (served to the web app)
    # service tokens (feeds, collectors, on-prem connector); compared in constant time
    feed_tokens: list[str] = field(default_factory=lambda: _list("HUB_FEED_TOKENS"))
    collector_tokens: list[str] = field(default_factory=lambda: _list("HUB_COLLECTOR_TOKENS"))
    # agents (Claude through the hub MCP server): "name=token,..." — data work only, see auth.AGENT_MAY
    agent_tokens: dict[str, str] = field(default_factory=lambda: _named("HUB_AGENT_TOKENS"))
    # n8n: one webhook that fans a source job out to the right collector
    n8n_job_webhook: str = os.environ.get("N8N_JOB_WEBHOOK", "")
    n8n_webhook_secret: str = os.environ.get("N8N_WEBHOOK_SECRET", "")
    public_url: str = os.environ.get("HUB_PUBLIC_URL", "http://127.0.0.1:8080")
    # fixed look-ups (rates, filings index) go straight to collector-web when no n8n webhook is set
    collector_web_url: str = os.environ.get("COLLECTOR_WEB_URL", "").rstrip("/")
    collector_secret: str = os.environ.get("COLLECTOR_SHARED_SECRET", "")
    # shown to the researcher; the address itself is fixed in the n8n workflow
    database_team: str = os.environ.get("DATABASE_TEAM_EMAIL", "it.operations@iitbacr.com")
    # the agent container: Claude and a browser, one private workspace per researcher
    agent_url: str = os.environ.get("AGENT_URL", "").rstrip("/")                 # hub -> agent, internal
    agent_public_url: str = os.environ.get("AGENT_PUBLIC_URL", "").rstrip("/")   # "" = same origin, behind nginx
    max_workspaces: int = int(os.environ.get("MAX_WORKSPACES", "9"))
    alert_webhook: str = os.environ.get("ALERT_WEBHOOK", "")                     # told when research pauses
    # Claude
    claude_model: str = os.environ.get("HUB_CLAUDE_MODEL", "claude-opus-5-5")
    claude_effort: str = os.environ.get("HUB_CLAUDE_EFFORT", "high")
    claude_enabled: bool = os.environ.get("HUB_CLAUDE_ENABLED", "1") == "1"
    sweep_seconds: int = int(os.environ.get("HUB_SWEEP_SECONDS", "30"))          # 0 = off (tests)
    raw_file_retention_months: int = int(os.environ.get("HUB_RAW_FILE_RETENTION_MONTHS", "12"))
    static_dir: str = os.environ.get("HUB_STATIC_DIR", "")


settings = Settings()
