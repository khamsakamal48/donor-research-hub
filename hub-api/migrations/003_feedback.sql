-- Feedback on an alum's result from leadership (CEO, VPs, vertical heads), captured against the person and the
-- research version it was given on. Kept as written; Claude reads it later when the workflow or data points change.

create table core.person_feedback (
    id            bigserial primary key,
    person_id     bigint not null references core.person (id) on delete cascade,
    run_id        bigint references core.research_run (id) on delete set null,
    given_by      text not null,                 -- who gave it (may be relayed by someone else)
    given_by_role text not null check (given_by_role in ('ceo', 'vp', 'vertical_head', 'other')),
    kind          text not null default 'comment' check (kind in ('agree', 'too_high', 'too_low', 'missing_info', 'comment')),
    body          text not null,
    status        text not null default 'open' check (status in ('open', 'addressed')),
    entered_by    text not null,                 -- the signed-in user who recorded it
    created_at    timestamptz not null default now(),
    addressed_by  text,
    addressed_at  timestamptz,
    addressed_note text
);
create index on core.person_feedback (person_id, created_at desc);
create index on core.person_feedback (status);
