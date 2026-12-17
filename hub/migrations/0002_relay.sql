-- The relay: when each RockWizard's PC last had its connection to the hub open (ms), for the "asleep" page.
ALTER TABLE profiles ADD COLUMN relay_seen INTEGER NOT NULL DEFAULT 0;
