-- The same job found in several sources is counted once. A fact merged into others is 'rejected' by 'automatic' and
-- names the facts that cover it; merge_note says why, or why a fact could not be settled without a researcher.
alter table facts.fact add column same_as bigint[], add column merge_note text;

-- A page without its menus and adverts, for people to read. Only words that are on the page; raw.evidence is untouched.
create table facts.readable_page (
    person_id       bigint not null references core.person(id) on delete cascade,
    evidence_sha256 text not null,
    prompt_version  text not null,
    blocks          jsonb not null,
    left_out        int not null default 0,      -- lines dropped because they are not on the page word for word
    created_at      timestamptz not null default now(),
    primary key (person_id, evidence_sha256, prompt_version)
);
