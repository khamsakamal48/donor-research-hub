-- Research processes as swappable, versioned blocks.
-- Every run is pinned to the process id and version that made it; rulesets belong to a process;
-- the hub's own columns use generic names (headline_value, classification) instead of net worth / band.

create table core.process (
    id          text not null,
    version     text not null,
    label       text not null,
    definition  jsonb not null,          -- stages, sources, fact keys, routes, result classes (what the dashboard draws)
    installed   boolean not null default true,
    first_seen  timestamptz not null default now(),
    last_seen   timestamptz not null default now(),
    primary key (id, version)
);

-- rulesets are per process
alter table core.research_run drop constraint if exists research_run_ruleset_version_fkey;
alter table core.ruleset add column process_id text not null default 'hni-networth';
alter table core.ruleset alter column process_id drop default;
alter table core.ruleset drop constraint ruleset_pkey;
alter table core.ruleset add primary key (process_id, version);

-- runs are pinned to a process version
alter table core.research_run add column process_id text not null default 'hni-networth';
alter table core.research_run add column process_version text not null default '1.0';
alter table core.research_run alter column process_id drop default;
alter table core.research_run alter column process_version drop default;
alter table core.research_run add constraint research_run_ruleset_fkey
    foreign key (process_id, ruleset_version) references core.ruleset (process_id, version);
alter table core.research_run rename column net_worth_cr to headline_value;
alter table core.research_run rename column band to classification;
alter table core.research_run drop column ask_band;
create index on core.research_run (process_id, process_version);

-- what Claude learns from, and what the methodology owner rules on, is per process
alter table core.correction_example add column process_id text not null default 'hni-networth';
alter table core.correction_example alter column process_id drop default;
alter table core.review_item add column process_id text not null default 'hni-networth';
alter table core.review_item alter column process_id drop default;
