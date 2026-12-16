# RockWizard hub

A small Cloudflare Worker with a D1 (SQLite) database. It keeps each RockWizard's card and
@handle, makes invite codes, and tells each app which cards belong to its guests. It never holds
audio, charts, folders or settings, and it stores no secrets: an app sends its profile secret, and
the profile id is worked out from it (`idOf` in `src/index.js`, `identity.id_of` in the app).

The app's side is `chc/hub.py` (calls) and the hub section of `chc/server.py` (sync every 5 minutes
while the hub is on in Settings > You).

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
| `GET /i/{code}` | (no key) A page that tells someone what to do with a code |
