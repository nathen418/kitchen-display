# Kitchen Display

A small self-hosted web app for a kitchen wall panel (built for a Crestron touch panel, but any
device with a browser works). Paste a recipe link into Home Assistant, press **Send to display**,
and the panel shows it a few seconds later.

- **Recipe view**: the server fetches the page, reads its schema.org recipe data (JSON-LD,
  falling back to microdata) and shows a large, ad-free card with ingredients on the left and
  steps on the right. Tap an ingredient to tick it off; tap a step to mark where you are.
  Follows the device's light/dark setting and stacks into one column on portrait screens.
- **Full website**: the original site, shown inside the page when the site allows embedding.
  Most big sites don't (they send `X-Frame-Options` or a CSP `frame-ancestors` rule), so for those
  the display shows the page title and picture with a **QR code** to open it on your phone. The
  display never navigates away, so the next link always shows up without a reboot.
- **Recent**: the last links (12 by default) with a tap to bring one back. A new link from Home
  Assistant always takes over the screen; **Latest** jumps back to it.
- **A− / A+** change the text size, and ticked ingredients and the current step are remembered on
  the device per recipe (they survive a reload or reboot).
- Built to sit inside a **Home Assistant dashboard** (webpage card): set `FRAME_ANCESTORS` to
  your Home Assistant address. Only those origins can embed the page.

If recipe view can't read a recipe (no recipe data on the page, or the site blocks non-browser
requests with a bot challenge), it falls back to the full website (embedded or QR card).

## How it works

```
Home Assistant dashboard --(button press)--> automation --> rest_command (POST + secret)
                                                                   |
Panel (boot URL) <-- polls /api/current every 4 s --------- Kitchen Display container
```

Home Assistant pushes to the app. The app never connects to Home Assistant and holds no Home
Assistant credentials. The latest link is saved in `data/state.json`, so the panel shows it
again after a reboot or container restart.

## API

| Method | Path           | Auth                             | Purpose                              |
|--------|----------------|----------------------------------|--------------------------------------|
| GET    | `/`            | none                             | Display page (use as the boot URL)   |
| GET    | `/api/current` | none                             | Current link, mode and parsed recipe |
| GET    | `/api/history` | none                             | Recent links (summaries, newest first) |
| GET    | `/api/entry/<id>` | none                          | One recent link in full              |
| GET    | `/api/qr/<id>.svg` | none                         | QR code for a recent link            |
| POST   | `/api/set`     | `Authorization: Bearer <secret>` | Set the link (body below)            |
| GET    | `/healthz`     | none                             | Health check (and version)           |

`POST /api/set` body: `{"url": "https://...", "mode": "Recipe view"}`. `mode` is
`Recipe view` / `recipe` or `Full website` / `site`; it defaults to recipe view. The reply has
`show` (`recipe` or `site`), `frame` (`ok`, `blocked` or `unknown`: whether the site can be
embedded) and `error` (why recipe view wasn't possible, if it wasn't).

### Settings (`.env`)

| Variable          | Default | Meaning                                                         |
|-------------------|---------|-----------------------------------------------------------------|
| `KITCHEN_SECRET`  | (none)  | Required, 32+ characters. Protects `POST /api/set`.             |
| `FRAME_ANCESTORS` | (none)  | Space-separated origins allowed to embed the page, e.g. `https://homeassistant.example.com`. The app's own origin is always allowed. |
| `HISTORY_MAX`     | `12`    | How many recent links to keep.                                  |

The app sends `Content-Security-Policy: frame-ancestors 'self' <FRAME_ANCESTORS>`. If your
reverse proxy adds its own `X-Frame-Options` header, turn that off for this host (in NPMplus:
X-Frame-Options = `upstream`), or browsers will refuse to embed the page.

```sh
curl -X POST https://kitchen.example.com/api/set \
  -H "Authorization: Bearer $KITCHEN_SECRET" -H "Content-Type: application/json" \
  -d '{"url": "https://www.example.com/some-recipe", "mode": "Recipe view"}'
```

## Install

Requires Docker with the Compose plugin.

```sh
git clone <this repo> kitchen-display && cd kitchen-display
cp .env.example .env
# put a long random value in .env, e.g.: openssl rand -base64 36
chmod 600 .env
mkdir -p data && sudo chown 10080 data     # the container runs as uid 10080
docker compose up -d --build
```

The app listens on port 8080. Put it behind a reverse proxy with TLS (Nginx Proxy Manager,
Caddy, Traefik, ...) and use that address everywhere below; `kitchen.example.com` is a
placeholder.

### Security notes

- The display page and `/api/current` are unauthenticated by design so a panel can show them
  without logging in. Keep the app on your local network; don't expose it to the internet.
- `/api/set` requires the secret. Anyone holding it can make the server fetch any URL
  (that is how recipe view works), so treat it like a password.

## Home Assistant

Files in [`homeassistant/`](homeassistant/):

1. Create three helpers (Settings > Devices & services > Helpers):
   - Text: **Kitchen Display URL** (`input_text.kitchen_display_url`, max length 255)
   - Dropdown: **Kitchen Display Mode** (`input_select.kitchen_display_mode`) with options
     `Recipe view` and `Full website`
   - Button: **Kitchen Display Send** (`input_button.kitchen_display_send`)
2. Add [`rest_command.yaml`](homeassistant/rest_command.yaml) to `configuration.yaml` with your
   address, and put `kitchen_display_auth: "Bearer <KITCHEN_SECRET>"` in `secrets.yaml`.
   Restart Home Assistant (a new `rest_command` is not picked up by a YAML reload).
3. Add the automation from [`automation.yaml`](homeassistant/automation.yaml). It sends the link
   when the button is pressed and raises a notification if the app returns an error.
4. Add the card from [`dashboard-card.yaml`](homeassistant/dashboard-card.yaml) to a dashboard.

## Panel setup

Either point the panel's boot/home URL straight at `https://kitchen.example.com/`, or (to switch
between recipes and other Home Assistant controls on the same screen) put the page in a Home
Assistant dashboard with a **Webpage** card and boot the panel into that dashboard. See
[`homeassistant/display-dashboard.yaml`](homeassistant/display-dashboard.yaml) for an example
with a Recipes view and a Lights view, and
[`homeassistant/trusted-networks.yaml`](homeassistant/trusted-networks.yaml) for letting only the
panel open it without logging in.

## Panel dashboard

[`dashboard/`](dashboard/) builds a complete touch dashboard for the panel, with three tabs in the
header bar:

- **Recipes**: this app, full screen (a Webpage card alone in a panel view).
- **Lights**: one column per area of tall touch buttons (an "All <area>" group button, the
  individual lights, and an "All off" button for every light on the page). Tap toggles; drag
  across a dimmable light sets its brightness. Text and icons are sized to read across a kitchen.
- **Spotify**: a full-screen player in the style of a car Spotify player: album art, the art
  blurred as background, title / artist, a progress bar, big round controls (shuffle, previous,
  play/pause, next, repeat), volume, the device it is playing on, and a **Library & speakers**
  button that opens Home Assistant's player dialog (speaker picker and **Browse media** for
  playlists, liked songs and so on).

It is generated from a small JSON config, so your entity IDs and addresses stay out of the code:

```sh
cd dashboard
cp config.example.json config.json      # config.json is git-ignored; edit it (see below)
python generate.py config.json --print  # print the dashboard config (JSON is valid YAML)

pip install websocket-client            # only needed for --apply
HA_URL=https://homeassistant.example.com HA_TOKEN=<admin long-lived token> \
  python generate.py config.json --apply   # create/update the dashboard in Home Assistant
```

With `--print`, paste the output into a dashboard's raw configuration editor instead
(Edit dashboard > three dots > Raw configuration editor). Boot the panel to
`https://homeassistant.example.com/<url_path>/recipes`.

| Setting                | Meaning                                                                       |
|------------------------|-------------------------------------------------------------------------------|
| `dashboard`            | `url_path`, sidebar `title`, `icon`, `show_in_sidebar` (used by `--apply`)    |
| `title`                | Dashboard title                                                               |
| `recipes_url`          | Address of this app (must be allowed by its `FRAME_ANCESTORS`)                |
| `kiosk_user`           | The panel user's display **name** (not username): gets the kiosk layout       |
| `theme`, `background`  | View theme and background for Recipes / Lights (e.g. the same as your main dashboard) |
| `lights`               | Areas: `title`, `icon`, optional `group` entity, and `lights` (`entity`, `name`, optional `icon`, `dimmable: false` for on/off lights) |
| `all_off`              | Add the "All off" button (default `true`)                                     |
| `spotify_entity`       | Spotify `media_player` entity; leave it out to skip the Spotify tab           |
| `spotify_refresh_seconds` | While the Spotify tab is open and playing/paused, refresh every N seconds (default `10`, `0` = off) |

Frontend plugins it uses (HACS): [Bubble Card](https://github.com/Clooos/Bubble-Card) (Lights),
[button-card](https://github.com/custom-cards/button-card) (Spotify) and
[kiosk-mode](https://github.com/NemesisRE/kiosk-mode) (hides the sidebar, menu and search for the
panel user; admins keep the normal UI, and `?disable_km` turns it off temporarily).

Notes:

- The Spotify tab needs Home Assistant's Spotify integration (Spotify Premium). Spotify only takes
  commands while one of your devices is active, so the controls are dimmed until something plays:
  pick a speaker under **Library & speakers** first, then **Browse media**. Phones can only be
  picked while the Spotify app is open on them; an always-on Spotify Connect speaker (for example
  a Raspberry Pi running raspotify, logged in with saved credentials) works every time.
- Commands from the panel take about 2-3 s to show (the Spotify integration confirms them with
  Spotify first); buttons press in visibly when tapped. The integration itself only polls Spotify every
  30 s, so while the Spotify tab is on screen and something is playing or paused, the card asks
  Home Assistant to refresh the player every `spotify_refresh_seconds` (default 10): changes made
  elsewhere (e.g. skipping on your phone) show within that time. This is a data refresh over the
  existing connection, not a page reload, and it stops on the other tabs, when the page is hidden
  and when Spotify is idle. Spotify publishes no request limit (it counts calls in a rolling
  30-second window, per developer account in development mode), so keep it modest.
- Spotify refuses volume commands for iPhones and iPads, so the volume row is dimmed while playing
  on one of those; it works for speakers such as a Raspberry Pi running raspotify.
- The progress bar is animated by the browser at real speed and re-synced on every update from
  Spotify (at least every 30 seconds and on each track change). The elapsed time (left) and the time
  remaining (right, e.g. `-1:44`) tick every second the same way (a CSS counter; browsers without `CSS.registerProperty` show it per Spotify update).
- The background is a blurred copy of the album art over the theme background: it crossfades to
  the new art over a few seconds when the track changes and drifts slowly while playing.
- The Spotify tab uses the same `theme` and `background` as the other tabs: the player itself is
  transparent, with a soft blurred copy of the album art over it while something plays. Glass-style
  themes draw an edge on every card; the player turns that off for its own buttons.
- Home Assistant's header bar follows the browser's selected theme (or the default theme set with
  the `frontend.set_theme` action), not the dashboard, so set the theme there if the panel's header
  should match.

## Development

The app is plain Python 3.13 with one dependency (`aiohttp`). To run it locally:

```sh
pip install aiohttp segno
KITCHEN_SECRET=$(python -c "import secrets; print(secrets.token_urlsafe(36))") \
DATA_DIR=./data python app/app.py
```

`app/recipe.py` (the recipe extractor) has no dependencies outside the standard library.

Tests (no network access needed):

```sh
pip install aiohttp segno
python -m unittest discover -s tests
```

## License

[MIT](LICENSE)
