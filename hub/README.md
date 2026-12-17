# RockWizard hub

A small Cloudflare Worker with a D1 (SQLite) database. It keeps each RockWizard's card and
@handle, makes invite codes, and tells each app which cards belong to its guests. It never holds
audio, charts, folders or settings, and it stores no secrets: an app sends its profile secret, and
the profile id is worked out from it (`idOf` in `src/index.js`, `identity.id_of` in the app).

The app's side is `chc/hub.py` (calls) and the hub section of `chc/server.py` (sync every 5 minutes
while the hub is on in Me > Account).

## Try it on this PC

```
cd hub
npm install
npm run dev
```

That runs the hub at http://127.0.0.1:8787 with a local database in `.wrangler/`. Point a
RockWizard at it by setting `"hub_url": "http://127.0.0.1:8787"` in its `~/.rockwizard.json`.

## Put it online (hub.rockwizard.org)

Once, on the Cloudflare account that has rockwizard.org:

```
cd hub
npx wrangler login
npx wrangler d1 create rockwizard-hub
```

Put the `database_id` it prints into `wrangler.toml`, and uncomment the `routes` line. Then, each
time the hub changes:

```
npm run deploy
```

It fits the free Workers plan (100,000 requests a day): an app with the hub on makes about three
requests every 5 minutes.

## The relay: `<handle>.rockwizard.org`

With "Reach my RockWizard from anywhere" on (Me > Account), a PC keeps one WebSocket open to the hub
(`GET /v1/relay`, `chc/relay.py` on the PC side, `src/relay.js` here). A visitor to
`jacob.rockwizard.org` is handed to Jacob's PC through it: the request goes down, the answer comes
back up, and nothing is stored. The PC makes nothing reachable from outside: it connects out, like a
Cloudflare Tunnel. When the PC is off, a browser gets an "asleep" page and the app gets a 503.

- **One Durable Object per RockWizard** holds that PC's connection. The wire format is at the top of
  `src/relay.js`. Response bytes are acknowledged back to the PC (a window of 2 MB), so a slow phone
  can't make the hub hold a whole song. Uploads are capped at 50 MB, and 24 requests can be in flight
  per PC.
- **Owners' phones** carry the app's pairing key, exactly as through any tunnel. The hub doesn't read it.
- **Guests** (people the owner invited) go to Places in their own app, which calls
  `POST /v1/visit/{host id}` for a one-time link. It signs the guest in on that browser, and from then
  on the hub marks each request with `x-rw-guest` and a signature made with a key only that PC holds
  (given to it when it connected). The PC checks it, and that the guest is still a guest, before it
  lets them in. Anything a visitor sends in an `x-rw-*` header is dropped. Removing a guest ends their
  session on the next request.

Turning it on, once, on the Cloudflare account that has rockwizard.org:

1. In the Cloudflare dashboard, DNS for rockwizard.org: add a proxied (orange cloud) record named `*`
   (an `A` record to `192.0.2.1` is the usual placeholder). Records that already exist, such as the
   tunnel at the apex and `hub`, keep winning over it. Check that nothing else uses a subdomain:
   the Worker answers every `<name>.rockwizard.org` that doesn't have a record of its own.
2. Uncomment the `*.rockwizard.org/*` route in `wrangler.toml`.
3. `npm run deploy` (it also adds the `profiles.relay_seen` column).

Durable Objects with SQLite storage are available on the free plan. Local testing: `npm run dev`
with `--var RELAY_DEV:1` lets a request choose its handle with an
`x-relay-host` header, since `127.0.0.1` has no subdomain.

## API (all JSON; `Authorization: Bearer <profile secret>` unless noted)

| Call | What it does |
|---|---|
| `PUT /v1/me {card}` | Send your card (the card's id must be yours) |
| `GET /v1/me` | Your handle, guests, the apps you're a guest on, open invites |
| `DELETE /v1/me` | Take your card, handle, invites and guest links off the hub |
| `PUT /v1/me/handle {handle}` | Claim or change your @handle ("" to drop it) |
| `POST /v1/invites` | A one-use invite code, good for a week |
| `GET /v1/invites/{code}` | Whose invite it is |
| `POST /v1/invites/{code}/accept` | Become their guest: they get your card |
| `DELETE /v1/invites/{code}` | Cancel an invite you made |
| `GET /v1/guests?since=ms` | Your guests, with cards that changed since then |
| `DELETE /v1/guests/{id}` | Take someone off your app |
| `DELETE /v1/hosts/{id}` | Leave someone's app |
| `GET /v1/relay` | (WebSocket) A PC's standing connection for the relay |
| `POST /v1/visit/{host id}` | A one-time link into a RockWizard you're a guest on |
| `GET /i/{code}` | (no key) A page that tells someone what to do with a code |
