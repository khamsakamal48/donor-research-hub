-- Facts that cannot change the result are accepted without a researcher (decided_by = 'automatic').
-- Whether the page was surely about this alum decides that, so it is kept on its own instead of only inside the note.
alter table facts.fact add column identity text;
update facts.fact set identity = coalesce(substring(note from '^\[identity ([a-z_]+):'), 'confirmed')
 where extracted_by like 'claude:%';
