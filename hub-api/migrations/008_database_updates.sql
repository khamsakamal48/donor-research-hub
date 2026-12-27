-- Why a fact was rejected. "The same entry twice" says nothing about Salesforce; "wrong or out of date" does.
alter table facts.fact add column reject_kind text
    check (reject_kind in ('duplicate', 'wrong', 'other_person', 'not_needed'));

-- Corrections sent to the database team, so Salesforce is put right and the next research starts from clean data.
create table core.database_update (
    id          bigserial primary key,
    run_id      bigint not null references core.research_run(id) on delete cascade,
    person_id   bigint not null references core.person(id) on delete cascade,
    items       jsonb not null,                -- what was asked for, exactly as sent
    note        text,
    status      text not null check (status in ('sending', 'sent', 'failed')),
    error       text,
    sent_by     text not null,
    created_at  timestamptz not null default now(),
    finished_at timestamptz
);
create index on core.database_update (person_id, status);
