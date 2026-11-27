"""Build the kitchen panel dashboard for Home Assistant: Recipes | Lights | Spotify.

    python generate.py config.json --print     # print the dashboard config (JSON is valid YAML)
    python generate.py config.json --apply     # create/update the dashboard in Home Assistant

--apply talks to the Home Assistant websocket API and needs:
    pip install websocket-client
    HA_URL=https://homeassistant.example.com  HA_TOKEN=<long-lived access token of an admin user>

See config.example.json for the settings and the README ("Panel dashboard") for the plugins it uses.
"""
import argparse
import json
import os
import sys
from pathlib import Path

import spotify_player

ROWS = 3  # button height in sections-view rows (fills a 1280x800 panel under the header)
# Bubble Card `styles`: text and icons big enough to read across the kitchen
BIG = """
.bubble-name { font-size: 28px !important; line-height: 32px !important; height: auto !important;
  white-space: normal !important; overflow: visible !important; text-overflow: clip !important; }
.bubble-state { font-size: 20px !important; line-height: 26px !important; height: auto !important; opacity: .85; }
.bubble-name-container { height: auto !important; margin-left: 8px !important; }
.bubble-icon-container { width: 72px !important; height: 72px !important; min-width: 72px !important; }
.bubble-icon { --mdc-icon-size: 44px !important; }
"""


def light_button(entity, name, dimmable=True, icon=None, wide=False):
    c = {"type": "custom:bubble-card", "card_type": "button",
         "button_type": "slider" if dimmable else "switch", "entity": entity, "name": name,
         "show_state": True, "tap_action": {"action": "toggle"},
         "double_tap_action": {"action": "none"}, "hold_action": {"action": "more-info"},
         "card_layout": "large", "rows": ROWS, "styles": BIG, "scrolling_effect": False,
         "grid_options": {"columns": "full" if wide else 6, "rows": ROWS}}
    if icon:
        c["icon"] = icon
    return c


def lights_view(areas, theme, background, all_off=True):
    sections, every = [], []
    for area in areas:
        cards = [{"type": "heading", "heading": area["title"], "heading_style": "title",
                  "icon": area.get("icon", "mdi:lightbulb-group")}]
        if area.get("group"):
            cards.append(light_button(area["group"], "All " + area["title"].lower(), wide=True))
        for lt in area["lights"]:
            cards.append(light_button(lt["entity"], lt["name"], lt.get("dimmable", True), lt.get("icon")))
            every.append(lt["entity"])
        sections.append({"type": "grid", "cards": cards})
    if all_off and sections:
        # one button that turns off every light on this view, in the last section's free slot
        sections[-1]["cards"].append({
            "type": "custom:bubble-card", "card_type": "button", "button_type": "name",
            "name": "All off", "icon": "mdi:lightbulb-group-off", "card_layout": "large", "rows": ROWS,
            "styles": BIG, "scrolling_effect": False, "grid_options": {"columns": 6, "rows": ROWS},
            "tap_action": {"action": "perform-action", "perform_action": "light.turn_off",
                           "target": {"entity_id": every}},
            "hold_action": {"action": "none"}, "double_tap_action": {"action": "none"}})
    view = {"title": "Lights", "path": "lights", "type": "sections",
            "max_columns": max(1, min(4, len(sections))), "sections": sections}
    return _themed(view, theme, background)


def _themed(view, theme, background):
    if theme:
        view["theme"] = theme
    if background:
        view["background"] = background
    return view


def build(cfg):
    theme, background = cfg.get("theme"), cfg.get("background")
    views = [
        # the webpage card alone in a panel view: Home Assistant sizes it to fill the screen
        _themed({"title": "Recipes", "path": "recipes", "type": "panel",
                 "cards": [{"type": "iframe", "url": cfg["recipes_url"], "aspect_ratio": "100%"}]},
                theme, background),
    ]
    if cfg.get("lights"):
        views.append(lights_view(cfg["lights"], theme, background, cfg.get("all_off", True)))
    if cfg.get("spotify_entity"):
        views.append(spotify_player.view(cfg["spotify_entity"], theme=theme, background=background,
                                         refresh_seconds=cfg.get("spotify_refresh_seconds", 10)))
    dash = {"title": cfg.get("title", "Kitchen"), "views": views}
    if cfg.get("kiosk_user"):
        # kiosk-mode (HACS): the panel's user keeps only the header with the view tabs.
        # Admins see the normal UI so they can edit; ?disable_km turns kiosk mode off temporarily.
        dash["kiosk_mode"] = {"user_settings": [{
            "users": [cfg["kiosk_user"]], "hide_sidebar": True, "hide_menubutton": True,
            "hide_search": True, "hide_assistant": True, "hide_overflow": True, "block_context_menu": True}]}
    return dash


def apply(cfg, dash):
    import websocket  # pip install websocket-client

    url, token = os.environ.get("HA_URL", "").rstrip("/"), os.environ.get("HA_TOKEN", "")
    if not url or not token:
        sys.exit("set HA_URL and HA_TOKEN")
    ws = websocket.create_connection(url.replace("http", "ws", 1) + "/api/websocket", timeout=60)
    ws.recv()
    ws.send(json.dumps({"type": "auth", "access_token": token}))
    if json.loads(ws.recv()).get("type") != "auth_ok":
        sys.exit("Home Assistant rejected the token")
    msg_id = 0

    def call(**msg):
        nonlocal msg_id
        msg_id += 1
        ws.send(json.dumps(dict(msg, id=msg_id)))
        while True:
            r = json.loads(ws.recv())
            if r.get("id") == msg_id:
                if not r.get("success", True):
                    sys.exit(f"{msg['type']} failed: {r.get('error')}")
                return r.get("result")

    d = cfg.get("dashboard", {})
    path = d.get("url_path", "kitchen-display")
    if path not in {x["url_path"] for x in call(type="lovelace/dashboards/list")}:
        call(type="lovelace/dashboards/create", url_path=path, title=d.get("title", "Kitchen Display"),
             icon=d.get("icon", "mdi:tablet-dashboard"), show_in_sidebar=d.get("show_in_sidebar", False),
             require_admin=False, mode="storage")
        print("created dashboard", path)
    call(type="lovelace/config/save", url_path=path, config=dash)
    print(f"saved. Boot the panel to {url}/{path}/recipes")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("config", type=Path)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--print", action="store_true", help="print the dashboard config")
    mode.add_argument("--apply", action="store_true", help="create/update the dashboard in Home Assistant")
    args = ap.parse_args()
    cfg = json.loads(args.config.read_text(encoding="utf-8"))
    dash = build(cfg)
    if args.print:
        print(json.dumps(dash, indent=2, ensure_ascii=False))
    else:
        apply(cfg, dash)


if __name__ == "__main__":
    main()
