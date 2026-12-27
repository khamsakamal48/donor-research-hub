-- Unified Donor Research hub — schema v1.
-- Three layers: raw (as collected, any shape) → facts (typed, confirmed by a researcher) → core (app + results).
-- The rules engine reads only confirmed facts.* rows; nothing in raw.* ever reaches the calculation directly.

create schema if not exists raw;
create schema if not exists facts;
create schema if not exists core;

create table if not exists core.schema_migration (
    version     text primary key,
    applied_at  timestamptz not null default now()
);

-- ------------------------------------------------------------------ users and audit
create table core.app_user (
    id          bigserial primary key,
    entra_oid   text unique not null,          -- Microsoft Entra object id
    email       text not null,
    name        text not null,
    roles       text[] not null default '{}',  -- researcher | head_dr | viewer | admin (from Entra app roles)
    created_at  timestamptz not null default now(),
    last_seen   timestamptz
);

create table core.audit_log (
    id          bigserial primary key,
    at          timestamptz not null default now(),
    actor       text not null,                 -- user email, 'claude', 'collector:<name>', 'feed:<source>'
    action      text not null,
    entity      text not null,
    entity_id   text,
    detail      jsonb not null default '{}'
);
create index on core.audit_log (entity, entity_id);

-- ------------------------------------------------------------------ pipeline sources and feeds
create table core.source (
    id           text primary key,             -- prominent_alums | propensity | excel:<template>
    label        text not null,
    description  text not null default '',
    kind         text not null check (kind in ('feed', 'excel')),
    created_at   timestamptz not null default now()
);

create table core.excel_template (
    id           bigserial primary key,
    source_id    text not null unique references core.source(id),
    sheet        text,                          -- null = first sheet
    header_row   int not null default 1,
    column_map   jsonb not null,               -- {"full_name": "Name", "linkedin_url": "LinkedIn", ...}
    key_columns  text[] not null,              -- columns that make a stable source_key
    reason_columns text[] not null default '{}',
    score_column text,
    created_by   text not null,
    created_at   timestamptz not null default now()
);

create table raw.feed_version (
    id            bigserial primary key,
    source_id     text not null references core.source(id),
    as_of         date not null,
    generated_at  timestamptz not null,
    generator     text not null,
    row_count     int not null,
    sha256        text not null,
    manifest      jsonb not null,
    uploaded_by   text not null,
    uploaded_at   timestamptz not null default now(),
    unique (source_id, sha256)
);

create table raw.feed_row (
    feed_version_id bigint not null references raw.feed_version(id) on delete cascade,
    source_key      text not null,
    payload         jsonb not null,             -- the FeedRow exactly as received
    person_id       bigint,
    primary key (feed_version_id, source_key)
);

-- ------------------------------------------------------------------ people and pipeline
create table core.person (
    id                bigserial primary key,
    full_name         text not null,
    re_lookup_id      text unique,
    re_constituent_id text unique,
    linkedin_url      text unique,
    grad_year         int,
    department        text,
    degree            text,
    current_title     text,
    current_company   text,
    city              text,
    country           text,
    needs_merge_review boolean not null default false,   -- matched on name + batch only
    created_at        timestamptz not null default now(),
    updated_at        timestamptz not null default now()
);
create index on core.person (lower(full_name));
create index on core.person (grad_year);

create table core.pipeline_membership (
    person_id        bigint not null references core.person(id) on delete cascade,
    source_id        text not null references core.source(id),
    source_key       text not null,
    feed_version_id  bigint not null references raw.feed_version(id),
    source_reason    text not null,
    source_score     double precision,
    attributes       jsonb not null default '{}',
    first_seen       timestamptz not null default now(),
    last_seen        timestamptz not null default now(),
    active           boolean not null default true,      -- false once a newer feed version drops them
    primary key (person_id, source_id)
);
create index on core.pipeline_membership (source_id, active);

-- ------------------------------------------------------------------ rulesets
create table core.ruleset (
    version      text primary key,
    hash         text not null,
    yaml         text not null,
    status       text not null check (status in ('draft', 'approved', 'retired')),
    notes        text not null default '',
    approved_by  text,
    approved_at  timestamptz,
    created_at   timestamptz not null default now()
);

-- ------------------------------------------------------------------ research runs
create table core.research_run (
    id               bigserial primary key,
    person_id        bigint not null references core.person(id) on delete cascade,
    version          int not null,                       -- 1, 2, ... per person
    parent_run_id    bigint references core.research_run(id),
    status           text not null check (status in (
                        'collecting', 'extracting', 'awaiting_confirmation', 'calculated',
                        'awaiting_approval', 'approved', 'returned')),
    ruleset_version  text references core.ruleset(version),
    routes           text[] not null default '{}',       -- confirmed by the researcher
    route_suggestion jsonb,                              -- Claude's suggestion with reasons
    inputs           jsonb not null default '{}',        -- hints given at start: RE id, LinkedIn, company
    started_by       text not null,
    started_at       timestamptz not null default now(),
    calculated_at    timestamptz,
    facts_hash       text,
    result_hash      text,
    result           jsonb,                              -- full engine output incl. graph nodes
    net_worth_cr     numeric,
    band             text,
    ask_band         text,
    confidence       text,
    decided_by       text,
    decided_at       timestamptz,
    decision_note    text,
    unique (person_id, version)
);
create index on core.research_run (status);

create table core.source_job (
    id               bigserial primary key,
    run_id           bigint not null references core.research_run(id) on delete cascade,
    source           text not null,                      -- raisers_edge | linkedin | pitchbook | tracxn | ...
    required         boolean not null default true,
    state            text not null check (state in (
                        'queued', 'running', 'done', 'empty', 'needs_login', 'failed', 'manual', 'not_applicable')),
    attempts         int not null default 0,
    last_error       text,
    detail           text,                               -- human-readable: what was searched, what came back
    n8n_execution_id text,
    reused_from_run  bigint references core.research_run(id),   -- snapshot reused rather than re-collected
    started_at       timestamptz,
    finished_at      timestamptz,
    updated_at       timestamptz not null default now(),
    unique (run_id, source)
);

-- ------------------------------------------------------------------ raw evidence (any shape)
create table raw.evidence (
    id              bigserial primary key,
    person_id       bigint not null references core.person(id) on delete cascade,
    run_id          bigint references core.research_run(id) on delete set null,
    source_job_id   bigint references core.source_job(id) on delete set null,
    source          text not null,
    url             text,
    title           text,
    fetched_at      timestamptz not null,
    sha256          text not null,
    content_type    text not null,                       -- text/html, application/json, application/pdf, text/plain
    payload         jsonb,                               -- structured responses (API, DB rows, paste forms)
    body            text,                                -- page text, extracted PDF text
    file            bytea,                               -- original PDF / screenshot, when kept
    collector       text not null,                       -- collector-browser@linkedin-1, onprem-connector, researcher:<email>
    created_at      timestamptz not null default now()
);
create index on raw.evidence (person_id, source);
create index on raw.evidence (sha256);

-- ------------------------------------------------------------------ extracted facts (typed)
create table facts.fact_key (
    key          text primary key,                       -- dotted path into the engine's Facts model
    value_type   text not null,
    description  text not null
);

create table facts.fact (
    id              bigserial primary key,
    run_id          bigint not null references core.research_run(id) on delete cascade,
    person_id       bigint not null references core.person(id) on delete cascade,
    key             text not null,                       -- e.g. roles[2].annual_comp, founder_stakes[0].valuation
    value           jsonb not null,
    evidence_id     bigint references raw.evidence(id) on delete set null,
    quote           text,                                -- the exact text the value was read from
    quote_verified  boolean,                             -- quote found verbatim in the evidence
    validation_error text,                               -- value does not fit the key's model (must be fixed)
    note            text,                                -- extractor's note (assumption, ambiguity)
    extracted_by    text not null,                      -- claude:<model> | researcher:<email> | connector:raisers_edge
    prompt_version  text,
    status          text not null check (status in ('proposed', 'confirmed', 'corrected', 'rejected')),
    original_value  jsonb,                               -- what Claude proposed, when corrected
    decided_by      text,
    reason          text,
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now()
);
create index on facts.fact (run_id, status);

create table facts.extraction_cache (
    evidence_sha256 text not null,
    prompt_version  text not null,
    model           text not null,
    output          jsonb not null,
    created_at      timestamptz not null default now(),
    primary key (evidence_sha256, prompt_version, model)
);

-- Researcher corrections, reused as examples in later extraction prompts (self-improvement loop 1).
create table core.correction_example (
    id              bigserial primary key,
    fact_id         bigint references facts.fact(id) on delete set null,
    source          text not null,
    key             text not null,
    evidence_excerpt text not null,
    wrong_value     jsonb,
    right_value     jsonb not null,
    reason          text not null,
    created_by      text not null,
    created_at      timestamptz not null default now()
);
create index on core.correction_example (source, key);

-- ------------------------------------------------------------------ conversation on nodes (loop 2)
create table core.node_thread (
    id          bigserial primary key,
    run_id      bigint not null references core.research_run(id) on delete cascade,
    node_id     text not null,
    kind        text not null check (kind in ('ask', 'challenge', 'rule_wrong')),
    status      text not null default 'open' check (status in ('open', 'answered', 'resolved')),
    created_by  text not null,
    created_at  timestamptz not null default now()
);
create index on core.node_thread (run_id, node_id);

create table core.thread_message (
    id          bigserial primary key,
    thread_id   bigint not null references core.node_thread(id) on delete cascade,
    author      text not null,                           -- user email or 'claude'
    body        text not null,
    created_at  timestamptz not null default now()
);

-- ------------------------------------------------------------------ methodology review queue (loop 3)
create table core.review_item (
    id              bigserial primary key,
    kind            text not null check (kind in ('rule_flag', 'override_cluster', 'sop_gap', 'proposal')),
    rule_id         text,
    title           text not null,
    body            text not null,
    evidence        jsonb not null default '[]',         -- [{run_id, node_id, thread_id}]
    proposed_change jsonb,                               -- {rule_id, from, to, rationale}
    status          text not null default 'open' check (status in ('open', 'proposed', 'accepted', 'rejected')),
    decided_by      text,
    decided_at      timestamptz,
    decision_note   text,
    created_by      text not null,
    created_at      timestamptz not null default now()
);

-- ------------------------------------------------------------------ logged-in browser accounts
create table core.browser_account (
    id          text primary key,                        -- linkedin-1, pitchbook-1, tracxn-1
    source      text not null,
    container   text not null,                           -- hostname of the collector-browser container
    novnc_path  text not null,                           -- proxied path for the re-login screen
    state       text not null default 'unknown' check (state in ('ok', 'needs_login', 'unknown', 'disabled')),
    last_check  timestamptz
);

-- ------------------------------------------------------------------ retention (DPDP)
-- Drop raw files (not the text/quotes) N months after the run is approved.
create or replace function raw.purge_files(months int) returns int language sql as $$
    with d as (
        update raw.evidence e set file = null
        from core.research_run r
        where e.run_id = r.id and r.status = 'approved' and e.file is not null
          and r.decided_at < now() - make_interval(months => months)
        returning 1)
    select count(*)::int from d;
$$;

insert into core.schema_migration (version) values ('001');
