"""Microsoft 365 single sign-on.

The web app signs the user in with MSAL (Entra ID) and sends the access token for this API. The API
validates it against the tenant's signing keys and reads the user's app roles (assigned in Entra →
Enterprise applications → Users and groups):

    Researcher   start research, confirm facts and routes, ask/challenge nodes
    HeadDR       everything a researcher can do, plus approve bands and rulesets
    Fundraiser   upload a list of alumni to research and follow its status (research requests)
    Viewer       read-only (leadership); can record feedback on a result
    Admin        feeds, Excel templates, browser accounts

Service callers (feed pushes, collectors, the on-prem connector) use static bearer tokens instead.

Agents (Claude, through the hub's MCP server) also use a bearer token, one per agent (HUB_AGENT_TOKENS). An
agent is a user with the single role "agent", so every action it takes is audited under its own name. It
does data work only: read, start research, retry or paste a source, add facts (which stay *proposed* until a
person confirms them), recalculate, and add people to the pipeline (feeds, Excel sources). It cannot set
routes, confirm or correct facts, submit, approve, or change the methodology.
"""
from __future__ import annotations

import hmac
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256

import jwt
from fastapi import Depends, Header, HTTPException, Request

from .config import settings
from .db import tx

ROLE_MAP = {"fundraiser": "fundraiser", "researcher": "researcher", "headdr": "head_dr", "head_dr": "head_dr", "viewer": "viewer", "admin": "admin"}


@dataclass(frozen=True)
class User:
    id: int
    email: str
    name: str
    roles: frozenset[str]

    @property
    def is_agent(self) -> bool:
        return "agent" in self.roles

    def can(self, *roles: str) -> bool:
        return bool(self.roles & set(roles)) or "admin" in self.roles


@lru_cache(maxsize=1)
def _jwks() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"https://login.microsoftonline.com/{settings.entra_tenant_id}/discovery/v2.0/keys")


def _claims_from_entra(token: str) -> dict:
    key = _jwks().get_signing_key_from_jwt(token).key
    # Accept v2 tokens (aud = API client id) and v1 tokens (aud = api://<client id>, sts.windows.net issuer):
    # which one Entra issues depends on the API registration's accessTokenAcceptedVersion.
    aud = settings.entra_api_audience
    audiences = [aud, aud.removeprefix("api://")]
    tid = settings.entra_tenant_id
    claims = jwt.decode(token, key, algorithms=["RS256"], audience=audiences,
                        options={"verify_iss": False, "require": ["exp", "iss", "aud"]})
    if claims["iss"] not in (f"https://login.microsoftonline.com/{tid}/v2.0", f"https://sts.windows.net/{tid}/"):
        raise jwt.InvalidIssuerError("Token is not from the IIT Bombay tenant")
    return claims


def _upsert(oid: str, email: str, name: str, roles: list[str]) -> User:
    with tx() as conn:
        row = conn.execute(
            """insert into core.app_user (entra_oid, email, name, roles, last_seen) values (%s,%s,%s,%s,now())
               on conflict (entra_oid) do update set email=excluded.email, name=excluded.name,
                   roles=excluded.roles, last_seen=now()
               returning id""", (oid, email, name, roles)).fetchone()
    return User(row["id"], email, name, frozenset(roles))


def _agent(authorization: str | None) -> str | None:
    got = (authorization or "")
    if not got.lower().startswith("bearer ") or not settings.agent_tokens:
        return None
    got = got.split(" ", 1)[1].strip()
    for token, name in settings.agent_tokens.items():
        if hmac.compare_digest(got, token):
            return name
    return None


def current_user(request: Request, authorization: str | None = Header(None),
                 x_dev_user: str | None = Header(None)) -> User:
    if (agent := _agent(authorization)) is not None:
        return _upsert(f"agent:{agent}", f"agent:{agent}", f"Claude ({agent})", ["agent"])
    if settings.auth_mode == "dev":
        # "email|Name|role1,role2" — local development only
        email, name, roles = (x_dev_user or "dev@iitb.local|Dev User|admin").split("|")
        return _upsert(f"dev:{email}", email, name, [ROLE_MAP.get(r.strip().lower(), r) for r in roles.split(",")])
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Sign in with your Microsoft 365 account")
    try:
        c = _claims_from_entra(authorization.split(" ", 1)[1])
    except Exception as e:  # noqa: BLE001 — any validation failure is a 401
        raise HTTPException(401, f"Invalid token: {e}") from None
    roles = sorted({ROLE_MAP[r.lower()] for r in c.get("roles", []) if r.lower() in ROLE_MAP})
    if not roles:
        raise HTTPException(403, "Your account has no role in the Donor Research hub. Ask the hub admin for access.")
    return _upsert(c["oid"], c.get("preferred_username") or c.get("upn") or c.get("email", ""), c.get("name", ""), roles)


def require(*roles: str):
    def dep(user: User = Depends(current_user)) -> User:
        if not user.can(*roles):
            raise HTTPException(403, f"Needs role: {' or '.join(roles)}")
        return user
    return dep


def _service(tokens: list[str], authorization: str | None) -> None:
    got = (authorization or "").removeprefix("Bearer ").strip()
    if not got or not any(hmac.compare_digest(got, t) for t in tokens):
        raise HTTPException(401, "Invalid service token")


def feed_service(authorization: str | None = Header(None)) -> str:
    """Feed pushes come from hub-push (feed token) or from an agent."""
    if (agent := _agent(authorization)) is not None:
        return f"agent:{agent}"
    _service(settings.feed_tokens, authorization)
    return "feed-token"


def collector_service(authorization: str | None = Header(None)) -> str:
    _service(settings.collector_tokens, authorization)
    return "collector-token"


def job_token(collector_token: str, job_id: int, kind: str = "job") -> str:
    """A token that can report on one source job (or lookup) and do nothing else (given to the agent's browser tools)."""
    return hmac.new(collector_token.encode(), f"{kind}:{job_id}".encode(), sha256).hexdigest()


def job_service(job_id: int, authorization: str | None = Header(None)) -> str:
    _service([*settings.collector_tokens, *(job_token(t, job_id) for t in settings.collector_tokens)], authorization)
    return "collector-token"


def lookup_service(lookup_id: int, authorization: str | None = Header(None)) -> str:
    _service([*settings.collector_tokens, *(job_token(t, lookup_id, "lookup") for t in settings.collector_tokens)], authorization)
    return "collector-token"
