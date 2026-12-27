-- A site asked for proof of a person (CAPTCHA or similar). The researcher passes it in their own browser window, at
-- the address where it appeared, and the source is then checked again by itself.
alter table core.source_job drop constraint source_job_state_check;
alter table core.source_job add constraint source_job_state_check check (state in (
    'waiting', 'queued', 'running', 'done', 'empty', 'needs_login', 'needs_human', 'failed', 'manual', 'not_applicable',
    'switched_off'));
alter table core.source_job add column check_url text;
