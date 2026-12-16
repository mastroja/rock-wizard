-- RockWizard hub: who is who, each profile's card, invites, and who is whose guest.
-- No secrets are kept: a profile's id is derived from its secret (see idOf in src/index.js).

CREATE TABLE profiles (
  id TEXT PRIMARY KEY,            -- 32 hex, sha256("rockwizard profile:" + secret)
  handle TEXT UNIQUE,             -- @handle without the @, or NULL
  name TEXT NOT NULL,             -- from the card, for invite previews
  card TEXT NOT NULL,             -- the card JSON the app last sent
  card_updated INTEGER NOT NULL,  -- ms
  created INTEGER NOT NULL        -- ms
);

CREATE TABLE invites (
  code TEXT PRIMARY KEY,          -- 8 letters and digits, single use
  host TEXT NOT NULL,             -- who invites (profiles.id)
  created INTEGER NOT NULL,
  expires INTEGER NOT NULL,
  used_by TEXT,
  used_at INTEGER
);
CREATE INDEX invites_host ON invites(host);

CREATE TABLE guests (             -- guest is a guest on host's RockWizard
  host TEXT NOT NULL,
  guest TEXT NOT NULL,
  code TEXT,                      -- the invite it came from, so the host's app knows who it was for
  created INTEGER NOT NULL,
  PRIMARY KEY (host, guest)
);
CREATE INDEX guests_guest ON guests(guest);
