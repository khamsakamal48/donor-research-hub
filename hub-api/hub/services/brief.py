"""The research brief: the hub gathers the run's data; the run's research process writes the document.
Nothing here is written by Claude: every line comes from confirmed facts, source jobs and the calculation."""
from __future__ import annotations

from research_process import BriefInput

from ..db import all_, one, tx
from .research import Conflict, _proc


def render(run_id: int, with_log: bool = True) -> tuple[str, str]:
    """`with_log=False` leaves out the technical activity log; it stays in the hub's records and in the Markdown brief."""
    with tx() as conn:
        run = one(conn, "select * from core.research_run where id=%s", (run_id,))
        if not run:
            raise Conflict("No such research run")
        person = one(conn, "select * from core.person where id=%s", (run["person_id"],))
        facts = all_(conn, """select f.*, e.source, e.url, e.title from facts.fact f
                              left join raw.evidence e on e.id=f.evidence_id
                              where f.run_id=%s and f.status in ('confirmed','corrected') order by f.id""", (run_id,))
        jobs = all_(conn, "select * from core.source_job where run_id=%s order by id", (run_id,))
        log = all_(conn, """select at, actor, action, detail from core.audit_log
                            where (entity='research_run' and entity_id=%s)
                               or (entity in ('source_job','fact') and detail->>'run_id' = %s) order by id""",
                   (str(run_id), str(run_id))) if with_log else []
    p = _proc(run)
    return p.render_brief(BriefInput(run=run, person=person, facts=facts, jobs=jobs, log=log), p)
