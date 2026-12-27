-- Research requests: a fundraiser's list of alumni to research (an offline Excel / CSV file).
--
-- Upload → every row is matched to the hub's people by ID and sorted into a group that says what will happen
-- (new person, already in the pipeline, research under way, researched recently / long ago, needs a pick).
-- The uploader reviews that, then submits; only then are people added and research queued. Afterwards the
-- request shows its live status (already researched / in progress / queued / result ready).

-- Identifiers after the Salesforce migration. The Salesforce account ID is the preferred key; the Alma ID and the
-- RE lookup ID are accepted while records move. The SPOC is the account owner: shown, never used to match.
alter table core.person add column salesforce_account_id text unique;
alter table core.person add column alma_id text unique;
alter table core.person add column account_owner text;

create table core.research_request (
    id            bigserial primary key,
    label         text not null,
    file_name     text not null,
    file_sha256   text not null,
    column_map    jsonb not null,
    status        text not null default 'draft' check (status in ('draft', 'submitted', 'cancelled')),
    created_by    text not null,
    created_at    timestamptz not null default now(),
    submitted_at  timestamptz,
    source_id     text references core.source (id)       -- set on submit: "request:<id>"
);
create index on core.research_request (created_by, created_at desc);

create table core.request_row (
    id             bigserial primary key,
    request_id     bigint not null references core.research_request (id) on delete cascade,
    row_no         int not null,                         -- 1-based line in the file (after the header)
    input          jsonb not null,                       -- the mapped fields as given
    match_how      text,                                 -- salesforce_account_id | alma_id | re_lookup_id | linkedin_url | name | null
    candidates     bigint[] not null default '{}',       -- for name-only rows: people with that name
    person_id      bigint references core.person (id),   -- the person this row is (chosen or matched)
    grp            text not null check (grp in ('new', 'pick', 'not_researched', 'in_progress', 'researched_recent',
                                                'researched_stale', 'duplicate', 'invalid')),
    note           text,                                 -- the plain-language reason for the group
    existing_run_id bigint references core.research_run (id),   -- the latest run at upload time
    rerun          boolean not null default false,       -- researched people: research again (new version)
    skip           boolean not null default false,       -- left out by the uploader
    outcome        text check (outcome in ('queued', 'existing_result', 'linked_in_progress', 'skipped', 'failed')),
    run_id         bigint references core.research_run (id),    -- the run this request started (queued rows)
    outcome_note   text,
    unique (request_id, row_no)
);
create index on core.request_row (request_id);
create index on core.request_row (person_id);
