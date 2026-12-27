"""Overview (leadership landing page), the pipeline table and person pages."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from .. import process as procs
from ..auth import User, current_user
from ..db import all_, one, tx
from ..services import workspaces as ws

router = APIRouter(prefix="/api", tags=["pipeline"])

LATEST = """(select distinct on (person_id) * from core.research_run order by person_id, version desc)"""
IN_PIPELINE = "exists (select 1 from core.pipeline_membership m where m.person_id=p.id and m.active)"
# funnel stages over each person's latest run
UNDER_WAY = ("collecting", "blocked", "extracting", "awaiting_confirmation", "returned")
CALCULATED = ("calculated", "awaiting_approval")
# There is no approval step any more: a calculated result goes to leadership as it is. Older runs may still carry
# the approval statuses; they count as results too.
READY = ("calculated", "awaiting_approval", "approved")
HAS_FEEDBACK = "exists (select 1 from core.person_feedback fb where fb.person_id=p.id)"
STAGE_WHERE = {
    "not_started": "r.id is null",
    "researched": "r.id is not null",
    "under_way": f"r.status in {UNDER_WAY}",
    "calculated": "r.result is not null",
    "awaiting_approval": "r.status = 'awaiting_approval'",
    "approved": "r.status = 'approved'",
    "ready": f"r.status in {READY}",
    "feedback": HAS_FEEDBACK,
}


@router.get("/funnel")
def funnel(user: User = Depends(current_user)):
    """The one funnel every tab shows: sources feeding in → in pipeline → research under way → results ready →
    leadership feedback, with ready results by class. (The approval counts stay for older runs.)"""
    with tx() as conn:
        # a person in two sources counts in each; the counts below count each person once
        sources = all_(conn, f"""
            select s.id, s.label, s.kind, fv.as_of, coalesce(n.people, 0) as people,
                   coalesce(n.researched, 0) as researched, coalesce(n.under_way, 0) as under_way
            from core.source s
            left join (select m.source_id, count(*) as people,
                              count(*) filter (where r.status in {READY}) as researched,
                              count(*) filter (where r.status in {UNDER_WAY}) as under_way
                       from core.pipeline_membership m left join {LATEST} r on r.person_id = m.person_id
                       where m.active group by m.source_id) n on n.source_id = s.id
            left join lateral (select as_of from raw.feed_version v where v.source_id=s.id
                               order by uploaded_at desc limit 1) fv on true
            order by people desc, s.label""")
        c = one(conn, f"""
            select count(*) as in_pipeline,
                   count(*) filter (where r.id is null) as not_started,
                   count(*) filter (where r.status in {UNDER_WAY}) as under_way,
                   count(*) filter (where r.status in {CALCULATED}) as calculated,
                   count(*) filter (where r.status = 'awaiting_approval') as awaiting_approval,
                   count(*) filter (where r.status = 'approved') as approved,
                   count(*) filter (where r.status in {READY}) as ready,
                   count(*) filter (where {HAS_FEEDBACK}) as with_feedback,
                   count(*) filter (where exists (select 1 from core.person_feedback fb
                                                  where fb.person_id=p.id and fb.status='open')) as feedback_open
            from core.person p left join {LATEST} r on r.person_id = p.id
            where {IN_PIPELINE}""")
        by_class = all_(conn, f"""
            select coalesce(r.classification, 'Insufficient data') as classification, r.status in {READY} as ready, count(*) n
            from core.person p join {LATEST} r on r.person_id = p.id
            where {IN_PIPELINE} and (r.classification is not null or r.status in {READY})
            group by 1, 2 order by 1""")
    return {"sources": sources, "counts": c, "by_class": by_class}



def _person_sources(p) -> set[str]:
    """The sources that say something about the person. A source trusted for published values (exchange rates) does not."""
    return {s.id for s in p.sources} - {t for k in p.fact_keys for t in k.trusted_sources}


@router.get("/research/now")
def research_now(limit: int = Query(8, ge=1, le=50), user: User = Depends(current_user)):
    """Who is being researched at this moment, paused ones first: how many sources are read, which are being read, and
    why a paused one stopped."""
    with tx() as conn:
        rows = all_(conn, f"""
            select r.id as run_id, p.id as person_id, p.full_name, p.current_title, p.current_company, r.status,
                   r.process_id, r.process_version, r.blocked_on, r.runner,
                   case when r.status='blocked' then r.blocked_reason end as paused, count(*) over () as total
            from core.person p join {LATEST} r on r.person_id = p.id
            where {IN_PIPELINE} and r.status in {UNDER_WAY}
            order by (r.status='blocked') desc, r.started_at desc, r.id desc limit %s""", (limit,))
        jobs = all_(conn, "select run_id, source, state from core.source_job where run_id = any(%s) order by id",
                    ([r["run_id"] for r in rows],))
        active = procs.active()
        ruleset = one(conn, "select status from core.ruleset where process_id=%s and version=%s",
                      (active.id, procs.current_ruleset(conn, active.id)))
    total = rows[0]["total"] if rows else 0
    for r in rows:
        proc = procs.installed_or_none(r.pop("process_id"), r.pop("process_version"))
        about = _person_sources(proc) if proc else {j["source"] for j in jobs}
        mine = [j for j in jobs if j["run_id"] == r["run_id"] and j["source"] in about and j["state"] != "switched_off"]
        r["sources"] = len(mine)
        r["read"] = sum(j["state"] in ("done", "empty", "manual", "not_applicable") for j in mine)
        r["reading"] = [j["source"] for j in mine if j["state"] == "running"]
        r["needs"] = [ws.label(x) for x in r["blocked_on"] or []]
        r["sign_in"] = bool(r["blocked_on"]) and set(r["blocked_on"]) <= {"claude", *ws.login_sources()}
        del r["total"]
    return {"total": total, "rows": rows, "sources_checked": len(_person_sources(active)),
            "method_approved": bool(ruleset and ruleset["status"] == "approved")}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return {"email": user.email, "name": user.name, "roles": sorted(user.roles)}


@router.get("/overview")
def overview(user: User = Depends(current_user)):
    with tx() as conn:
        funnel = one(conn, f"""
            select (select count(distinct person_id) from core.pipeline_membership where active) as in_pipeline,
                   count(*) filter (where r.id is not null) as researched,
                   count(*) filter (where r.status in ('collecting','extracting','blocked')) as collecting,
                   count(*) filter (where r.status in ('awaiting_confirmation','calculated','returned')) as with_researcher,
                   count(*) filter (where r.status = 'awaiting_approval') as awaiting_approval,
                   count(*) filter (where r.status = 'approved') as approved
            from {LATEST} r""")
        bands = all_(conn, f"""select coalesce(classification, '—') as classification, count(*) n from {LATEST} r
                               where status = 'approved' group by 1 order by 1""")
        sources = all_(conn, """
            select s.id, s.label, s.kind, fv.as_of,
                   (select count(*) from core.pipeline_membership m where m.source_id=s.id and m.active) as people
            from core.source s left join lateral (select as_of from raw.feed_version v where v.source_id=s.id
                                                  order by uploaded_at desc limit 1) fv on true
            order by s.kind, s.label""")
        overlap = one(conn, """select count(*) n from (select person_id from core.pipeline_membership where active
                               group by person_id having count(*) > 1) x""")["n"]
        recent = all_(conn, """select r.id, r.version, r.status, r.classification, r.headline_value, r.confidence,
                                      coalesce(r.decided_at, r.calculated_at, r.started_at) as at, p.id as person_id,
                                      p.full_name, p.current_company
                               from core.research_run r join core.person p on p.id=r.person_id
                               order by coalesce(r.decided_at, r.calculated_at, r.started_at) desc limit 12""")
        reliability = all_(conn, """
            select source, count(*) as jobs,
                   count(*) filter (where state in ('done','empty')) as ok,
                   count(*) filter (where state = 'needs_login') as needs_login,
                   count(*) filter (where state = 'needs_human') as needs_human,
                   count(*) filter (where state = 'failed') as failed,
                   count(*) filter (where state = 'manual') as manual
            from core.source_job where reused_from_run is null and coalesce(started_at, updated_at) > now() - interval '90 days'
            group by source order by source""")
        corrections = all_(conn, """
            select e.source, count(*) filter (where f.status='corrected') as corrected,
                   count(*) filter (where f.status in ('confirmed','corrected')) as reviewed
            from facts.fact f join raw.evidence e on e.id=f.evidence_id
            where f.extracted_by like 'claude:%%' and f.decided_by is distinct from 'automatic' and f.updated_at > now() - interval '90 days'
            group by e.source order by e.source""")
    return {"funnel": funnel, "bands": bands, "sources": sources, "in_several_sources": overlap, "recent": recent,
            "source_reliability": reliability, "extraction_corrections": corrections}


@router.get("/people")
def people(q: str | None = None, source: str | None = None, status: str | None = None, classification: str | None = None,
           stage: str | None = None, sort: str = "score", limit: int = Query(100, le=500), offset: int = 0,
           user: User = Depends(current_user)):
    where, params = [IN_PIPELINE], []
    if stage:
        if stage not in STAGE_WHERE:
            raise HTTPException(422, f"stage must be one of {sorted(STAGE_WHERE)}")
        where.append(STAGE_WHERE[stage])
    if q:
        where.append("(p.full_name ilike %s or p.current_company ilike %s or p.re_lookup_id = %s)")
        params += [f"%{q}%", f"%{q}%", q]
    if source:
        where.append("exists (select 1 from core.pipeline_membership m where m.person_id=p.id and m.source_id=%s and m.active)")
        params.append(source)
    if status == "not_started":
        where.append("r.id is null")
    elif status == "calculated":
        where.append(f"r.status in {READY}")
    elif status:
        where.append("r.status = %s")
        params.append(status)
    if classification:
        where.append("r.classification = %s")
        params.append(classification)
    order = {"score": "best_score desc nulls last", "name": "p.full_name", "recent": "r.started_at desc nulls last",
             "networth": "r.headline_value desc nulls last"}.get(sort, "best_score desc nulls last")
    order_params: tuple = ()
    if source and sort not in ("name", "recent", "networth"):
        # each source has its own scale, so a source's list is ranked by that source's own score
        order = ("(select m.source_score from core.pipeline_membership m where m.person_id=p.id and m.source_id=%s "
                 "and m.active) desc nulls last, p.id")
        order_params = (source,)
    sql = f"""
        select p.id, p.full_name, p.grad_year, p.degree, p.department, p.current_title, p.current_company, p.city,
               p.country,
               p.needs_merge_review,
               (select json_agg(json_build_object('source', m.source_id, 'reason', m.source_reason, 'score', m.source_score)
                                order by m.source_id)
                from core.pipeline_membership m where m.person_id=p.id and m.active) as sources,
               (select max(m.source_score) from core.pipeline_membership m where m.person_id=p.id and m.active) as best_score,
               r.id as run_id, r.version, r.status, r.classification, r.headline_value, r.confidence,
               r.result->>'incomplete' as incomplete,
               coalesce(r.decided_at, r.calculated_at, r.started_at) as run_updated, r.process_id, r.process_version,
               count(*) over () as total
        from core.person p left join {LATEST} r on r.person_id = p.id
        where {' and '.join(where)}
        order by {order} limit %s offset %s"""
    with tx() as conn:
        rows = all_(conn, sql, (*params, *order_params, limit, offset))
    return {"total": rows[0]["total"] if rows else 0, "rows": rows}


@router.get("/people/{person_id}")
def person(person_id: int, user: User = Depends(current_user)):
    with tx() as conn:
        p = one(conn, "select * from core.person where id=%s", (person_id,))
        if not p:
            raise HTTPException(404)
        p["memberships"] = all_(conn, """select m.source_id, s.label, m.source_reason, m.source_score, m.attributes,
                                                m.first_seen, m.last_seen, m.active
                                         from core.pipeline_membership m join core.source s on s.id=m.source_id
                                         where m.person_id=%s order by s.label""", (person_id,))
        p["runs"] = all_(conn, """select id, version, status, classification, headline_value, confidence, result->>'incomplete' as incomplete, process_id, process_version, ruleset_version,
                                         started_by, started_at, calculated_at, decided_by, decided_at, result_hash
                                  from core.research_run where person_id=%s order by version desc""", (person_id,))
    return p


@router.get("/banding")
def banding(q: str | None = None, classification: str | None = None, status: str | None = None,
            feedback: str | None = None, sort: str = "value", limit: int = Query(50, le=200), offset: int = 0, user: User = Depends(current_user)):
    """Everyone with a calculated result, with status: who they are (graduation, employment), the result fields the
    run's research process declares, and a one-line summary of every confirmed fact, grouped by source."""
    where, params = [IN_PIPELINE, "r.result is not null", "r.result->>'incomplete' is null"], []
    if q:
        where.append("(p.full_name ilike %s or p.current_company ilike %s)")
        params += [f"%{q}%", f"%{q}%"]
    if classification:
        where.append("r.classification = %s")
        params.append(classification)
    if status == "calculated":
        where.append(f"r.status in {READY}")
    elif status:
        where.append("r.status = %s")
        params.append(status)
    if feedback == "open":
        where.append("exists (select 1 from core.person_feedback fb where fb.person_id=p.id and fb.status='open')")
    elif feedback == "any":
        where.append(HAS_FEEDBACK)
    elif feedback == "none":
        where.append(f"not {HAS_FEEDBACK}")
    order = {"value": "r.headline_value desc nulls last", "name": "p.full_name",
             "recent": "coalesce(r.decided_at, r.calculated_at) desc"}.get(sort, "r.headline_value desc nulls last")
    with tx() as conn:
        rows = all_(conn, f"""
            select p.id as person_id, p.full_name, p.grad_year, p.degree, p.department, p.current_title,
                   p.current_company, p.city, p.country,
                   (select json_agg(m.source_id order by m.source_id) from core.pipeline_membership m
                    where m.person_id=p.id and m.active) as pipeline_sources,
                   r.id as run_id, r.version, r.status, r.classification, r.headline_value, r.confidence,
                   r.process_id, r.process_version, r.result, r.calculated_at, r.decided_by, r.decided_at,
                   (select count(*) from core.person_feedback fb where fb.person_id=p.id) as feedback_n,
                   (select count(*) from core.person_feedback fb where fb.person_id=p.id and fb.status='open')
                       as feedback_open,
                   count(*) over () as total
            from core.person p join {LATEST} r on r.person_id = p.id
            where {' and '.join(where)} order by {order} limit %s offset %s""", (*params, limit, offset))
        facts = all_(conn, """
            select f.run_id, f.key, f.value, coalesce(e.source, 'researcher') as source
            from facts.fact f left join raw.evidence e on e.id = f.evidence_id
            where f.run_id = any(%s) and f.status in ('confirmed','corrected') order by f.run_id, f.id""",
                     ([r["run_id"] for r in rows],))
    by_run: dict[int, list] = {}
    for f in facts:
        by_run.setdefault(f["run_id"], []).append(f)
    out = []
    for r in rows:
        d = procs.definition(r["process_id"], r["process_version"]) or {}
        proc = procs.installed_or_none(r["process_id"], r["process_version"])
        labels = {s["id"]: s["label"] for s in d.get("sources", [])}
        res = r.pop("result") or {}
        groups: dict[str, list[str]] = {}
        for f in by_run.get(r["run_id"], []):
            line = None
            if proc is not None:
                try:
                    line = proc.summarize_fact(f["key"], f["value"])
                except Exception:  # noqa: BLE001
                    line = None
            groups.setdefault(f["source"], []).append(line or f["key"])
        order_ = [s["id"] for s in d.get("sources", [])]
        r["summary"] = {f["key"]: res.get(f["key"]) for f in d.get("summary_fields", [])}
        r["explains"] = res.get("explains") or {}
        r["unchecked_sources"] = res.get("unchecked_sources", [])
        r["headline_note"] = res.get("headline_note")
        r["flags"] = len(res.get("flags", []))
        r["found"] = [{"source": s, "label": labels.get(s, s.replace("_", " ").capitalize()), "facts": groups[s]}
                      for s in sorted(groups, key=lambda x: (order_.index(x) if x in order_ else 999, x))]
        out.append(r)
    return {"total": rows[0]["total"] if rows else 0, "rows": out}
