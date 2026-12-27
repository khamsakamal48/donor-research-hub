-- "Ask Claude to find it": one missing detail, looked up when a researcher asks. It has its own table so that finished
-- research stays finished while Claude looks, and whatever happens to the search.
create table core.lookup (
    id              bigserial primary key,
    run_id          bigint not null references core.research_run(id) on delete cascade,
    fact_id         bigint not null references facts.fact(id) on delete cascade,          -- what it is about: a job without pay
    asked_by        text not null,                                                        -- whose Claude it uses
    instruction     text,                                                                 -- the researcher's own words to Claude, if any
    told            text,                                                                 -- everything Claude was told, word for word
    steps           jsonb not null default '[]',                                          -- what it did: searches made, pages opened
    state           text not null check (state in ('queued', 'running', 'reading', 'found', 'none', 'failed')),
    detail          text,                                                                 -- what Claude said it did
    error           text,                                                                 -- why it could not look
    result_fact_id  bigint references facts.fact(id) on delete set null,
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now(),
    finished_at     timestamptz
);
create unique index lookup_one_open on core.lookup (fact_id) where state in ('queued', 'running', 'reading');
create index on core.lookup (run_id);

-- Pages saved by a lookup are read for that one detail only. The research itself leaves them alone, also in later
-- versions, where the lookup they came from is not copied: so no foreign key.
alter table raw.evidence add column lookup_id bigint;
