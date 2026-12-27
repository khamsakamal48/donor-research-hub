-- What Claude did while it checked a source: searches made, pages opened. Researchers see it as it happens.
alter table core.source_job add column steps jsonb not null default '[]';
