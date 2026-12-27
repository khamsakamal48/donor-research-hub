-- Run once on the server's Postgres as a superuser:  psql -f deploy/db/init.sql
-- Then set the password:  \password hub_app
create role hub_app login;
create database donor_hub owner hub_app;
\connect donor_hub
-- Read-only role for reporting / backups checks (optional)
create role hub_readonly login;
alter default privileges for role hub_app grant select on tables to hub_readonly;
