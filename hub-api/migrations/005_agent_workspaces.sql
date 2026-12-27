-- Claude checks sources in a browser, using the logins of the researcher who runs the research.
--
-- The gate: a source that could not be ACCESSED (signed out, blocked, down) pauses the run before anything is read
-- or calculated. "Not found" is an answer and does not pause it.

alter table core.research_run drop constraint research_run_status_check;
alter table core.research_run add constraint research_run_status_check check (status in (
    'collecting', 'blocked', 'extracting', 'awaiting_confirmation', 'calculated', 'awaiting_approval', 'approved', 'returned'));
alter table core.research_run add column runner text;                             -- whose workspace it uses
alter table core.research_run add column stage int not null default 0;            -- 0 = access check
alter table core.research_run add column blocked_on text[] not null default '{}'; -- linkedin | claude | connector | source:<id> ...
alter table core.research_run add column blocked_reason text;

alter table core.source_job drop constraint source_job_state_check;
alter table core.source_job add constraint source_job_state_check check (state in (
    'waiting', 'queued', 'running', 'done', 'empty', 'needs_login', 'failed', 'manual', 'not_applicable', 'switched_off'));
alter table core.source_job add column blocked_by text;            -- what must be fixed: a login, claude, connector, agent
alter table core.source_job add column auto_retries int not null default 0;
alter table core.source_job add column not_before timestamptz;     -- automatic retry time

create table core.workspace (
    user_email  text primary key,
    slot        int not null unique check (slot > 0),               -- its display and browser in the agent container
    created_at  timestamptz not null default now()
);

create table core.workspace_login (
    user_email  text not null references core.workspace (user_email) on delete cascade,
    service     text not null,                                      -- claude | linkedin | pitchbook | ...
    state       text not null default 'unknown' check (state in ('unknown', 'ok', 'needs_login', 'limited')),
    detail      text,
    last_check  timestamptz,
    primary key (user_email, service)
);

create table core.source_switch (                                   -- sources an admin has switched off for everyone
    source      text primary key,
    reason      text not null,
    off_by      text not null,
    off_at      timestamptz not null default now()
);

create table core.heartbeat (                                       -- connector, agent
    name        text primary key,
    last_seen   timestamptz not null
);
