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
