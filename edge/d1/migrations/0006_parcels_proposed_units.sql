-- A proposed building's unit count (MOD-IV "PROP." / "PR." descriptions with no
-- state-registered units), kept apart from `units` (existing dwellings).
ALTER TABLE parcels ADD COLUMN proposed_units INTEGER;
