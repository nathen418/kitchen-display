"""Spotify tab: one full-screen custom:button-card styled like a car-style Spotify player.

Left: album art. Right: title / artist, progress, big round controls, volume, "Playing on <device>"
and a "Library & speakers" button. Background: the album art, blurred and darkened.

Needs the custom:button-card frontend plugin (HACS) and the Home Assistant Spotify integration
(Spotify Premium). The integration only accepts transport commands while a Spotify device is
active, so the controls are dimmed and ignore taps while nothing is playing.
"""

GREEN = "#1DB954"
# Glass-style themes draw an edge on every card with ha-card::before; the player's own cards skip it
# (the view background still follows the theme).
FLAT = "ha-card::before, ha-card::after { display: none !important; }"
# Spotify takes ~2-3 s to confirm a command: the button visibly presses in so the tap feels registered
PRESS = "ha-card { transition: transform .12s ease, filter .12s ease; } ha-card:active { transform: scale(.86); filter: brightness(.75); }"
# Spotify refuses volume commands for iPhones/iPads (403 VOLUME_CONTROL_DISALLOW) though the entity offers them
NO_VOLUME_JS = "/iphone|ipad/i.test(entity.attributes.source||'')"
BG_CSS = """
.kd-bg { position: absolute; inset: -10%; background-position: center; background-size: cover;
  filter: blur(80px) brightness(.6) saturate(1.4); opacity: .45;
  animation: kd-drift 40s ease-in-out infinite alternate; }
.kd-in { animation: kd-fade-in 4s ease forwards, kd-drift 40s ease-in-out infinite alternate; }
.kd-out { animation: kd-fade-out 4s ease forwards; }
@keyframes kd-fade-in { from { opacity: 0; } to { opacity: .45; } }
@keyframes kd-prog { from { width: 0%; } to { width: 100%; } }
.kd-t { animation-name: kd-count; animation-timing-function: linear; animation-fill-mode: both;
  /* integer properties round to nearest: the count starts 0.5s late so --kd-s is the floored
     elapsed time (elapsed + remaining = track length); (s - 30) / 60 rounds to floor(s / 60) */
  --kd-m: calc((var(--kd-s) - 30) / 60); --kd-ss: calc(var(--kd-s) - var(--kd-m) * 60);
  counter-reset: kdm var(--kd-m) kds var(--kd-ss); font-variant-numeric: tabular-nums; }
.kd-t::after { content: counter(kdm) ":" counter(kds, decimal-leading-zero); }
.kd-r { --kd-r: calc(var(--kd-dur) - var(--kd-s)); --kd-rm: calc((var(--kd-r) - 30) / 60);
  --kd-rs: calc(var(--kd-r) - var(--kd-rm) * 60); counter-reset: kdrm var(--kd-rm) kdrs var(--kd-rs); }
.kd-r::after { content: "-" counter(kdrm) ":" counter(kdrs, decimal-leading-zero); }
@keyframes kd-count { from { --kd-s: 0; } to { --kd-s: var(--kd-dur); } }
@keyframes kd-fade-out { from { opacity: .45; } to { opacity: 0; } }
@keyframes kd-drift { 0% { transform: scale(1.1) translate(0, 0) rotate(0deg); }
  50% { transform: scale(1.3) translate(-4%, 3%) rotate(8deg); }
  100% { transform: scale(1.15) translate(4%, -3%) rotate(-6deg); } }
"""
# The elapsed-time counter animates integer custom properties. @property rules are ignored inside
# shadow roots, so they are registered from JavaScript (document-wide, once).
REGISTER_JS = ("if(window.CSS&&CSS.registerProperty&&window.__kdProps!==2){window.__kdProps=2;"
               "['--kd-s','--kd-m','--kd-ss','--kd-r','--kd-rm','--kd-rs'].forEach(n=>{try{CSS.registerProperty({name:n,"
               "syntax:'<integer>',inherits:false,initialValue:'0'})}catch(e){}});}")
IDLE_JS = "['idle','off','unavailable','unknown','standby'].includes(entity.state)"


def _control(entity, icon, action, data=None, size=64, primary=False, active_js=None, disabled_js=None):
    """A round control button (nested button-card). Dimmed and untappable while idle (or disabled_js)."""
    off = IDLE_JS + (f" || {disabled_js}" if disabled_js else "")
    color = (f"[[[ return {active_js} ? '{GREEN}' : 'rgba(255,255,255,.85)'; ]]]" if active_js
             else ("#000" if primary else "rgba(255,255,255,.9)"))
    return {"card": {
        "type": "custom:button-card", "entity": entity, "icon": icon, "show_name": False, "show_state": False,
        "extra_styles": FLAT + PRESS,
        "tap_action": {"action": "perform-action", "perform_action": action,
                       "target": {"entity_id": entity}, **({"data": data} if data else {})},
        "hold_action": {"action": "none"},
        "styles": {
            "card": [{"width": f"{size}px"}, {"height": f"{size}px"}, {"border-radius": "50%"},
                     {"padding": "0"}, {"box-shadow": "none"}, {"border": "none"},
                     {"background": "#fff" if primary else "transparent"},
                     {"backdrop-filter": "none"}, {"-webkit-backdrop-filter": "none"},
                     # Spotify only accepts these while a device is active: dim + ignore taps when idle
                     {"opacity": f"[[[ return ({off}) ? '.3' : '1'; ]]]"},
                     {"pointer-events": f"[[[ return ({off}) ? 'none' : 'auto'; ]]]"}],
            "icon": [{"width": f"{int(size * (0.55 if primary else 0.6))}px"}, {"color": color}],
        },
    }}


def _refresh_js(entity, seconds):
    """JS run on every render: start (once per card) a timer that refreshes the Spotify entity while
    this card is on screen. `this` is the button-card element; it is disconnected when the view
    changes, which stops the timer."""
    if not seconds:
        return ""
    return ("if(!this.__kdPoll){const card=this;card.__kdPoll=setInterval(()=>{"
            "if(!card.isConnected){clearInterval(card.__kdPoll);card.__kdPoll=null;return;}"
            "if(document.visibilityState!=='visible'||!card.getClientRects().length)return;"
            f"const h=card._hass||card.hass;const st=h&&h.states['{entity}'];"
            "if(!st||!['playing','paused'].includes(st.state))return;"
            f"h.callService('homeassistant','update_entity',{{entity_id:'{entity}'}});"
            f"}},{int(seconds * 1000)});}}")


def view(entity, title="Spotify", path="spotify", theme=None, background=None, refresh_seconds=10):
    """A panel view holding the player for the given Spotify media_player entity.

    While the view is on screen and Spotify is playing or paused, the card asks Home Assistant to
    refresh the player every `refresh_seconds` (0 = off), so changes made elsewhere (e.g. on a phone)
    show quickly; the integration itself only polls every 30 s. It stops when another tab is shown,
    the page is hidden, or Spotify is idle.

    The player is transparent, so the view's theme/background (e.g. a glass theme) shows through;
    while something plays, a soft blurred copy of the album art tints it."""
    idle = IDLE_JS
    pos_js = ("(()=>{const a=entity.attributes;const d=a.media_duration||0;let p=a.media_position||0;"
              "if(entity.state==='playing'&&a.media_position_updated_at){"
              "p+=(Date.now()-Date.parse(a.media_position_updated_at))/1000;}"
              "return Math.max(0,Math.min(d,p));})()")
    fmt = "(s=>{s=Math.floor(s||0);return Math.floor(s/60)+':'+String(s%60).padStart(2,'0');})"
    hint = ("Tap Library & speakers and pick a speaker, then Browse media. "
            "To use your phone, open the Spotify app on it first.")
    card = {
        "type": "custom:button-card",
        "entity": entity,
        "extra_styles": FLAT + BG_CSS,
        "show_icon": False, "show_name": False, "show_state": False,
        "tap_action": {"action": "none"}, "hold_action": {"action": "none"},
        "triggers_update": [entity],
        "custom_fields": {
            # Background glow: crossfades to the new track's art and drifts slowly while playing.
            # The markup only changes when the track changes (keyed on the album art), so other
            # updates (progress, volume, the proxy's rotating token) don't restart the fade. The previous art stays underneath
            # while the new one fades in; when playback stops, the last art fades out.
            "bg": f"[[[ {_refresh_js(entity, refresh_seconds)} const p=entity.attributes.entity_picture||''; const key=p.replace(/([?&])token=[^&]*&?/,'$1');"
                  " const m=(window.__kdBg=window.__kdBg||{cur:'',curUrl:'',prevUrl:''});"
                  " if(m.cur!==key){ m.prevUrl=m.curUrl; m.cur=key; m.curUrl=p; }"
                  " const layer=(u,cls)=>u?`<div class=\"kd-bg ${cls}\" style=\"background-image:url('${u}')\"></div>`:'';"
                  " return p ? layer(m.prevUrl,'kd-prev')+layer(m.curUrl,'kd-in')"
                  " : layer(m.prevUrl||m.curUrl,'kd-out'); ]]]",
            "art": "[[[ const p=entity.attributes.entity_picture; return p ? `<img src=\"${p}\" "
                   "style=\"width:100%;height:100%;object-fit:cover;border-radius:12px;"
                   "box-shadow:0 20px 60px rgba(0,0,0,.6)\">` : `<div style=\"width:100%;height:100%;"
                   "border-radius:12px;background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.12);"
                   "backdrop-filter:blur(20px);-webkit-backdrop-filter:blur(20px);display:flex;align-items:center;"
                   "justify-content:center\"><ha-icon icon=\"mdi:music-note\" "
                   "style=\"--mdc-icon-size:120px;color:rgba(255,255,255,.35)\"></ha-icon></div>`; ]]]",
            "title": f"[[[ return {idle} ? 'Nothing playing' : (entity.attributes.media_title || ''); ]]]",
            "artist": f"[[[ return {idle} ? '{hint}' : [entity.attributes.media_artist, "
                      "entity.attributes.media_album_name].filter(Boolean).join(' • '); ]]]",
            "progress": f"[[[ if ({idle}) return ''; {REGISTER_JS} const d=entity.attributes.media_duration||0; "
                        f"const p={pos_js}; const f={fmt}; const pct=d?(p/d*100):0;"
                        " return `<div style=\"height:6px;border-radius:3px;background:rgba(255,255,255,.25);"
                        f"overflow:hidden\"><div style=\"height:100%;background:{GREEN};width:${{pct}}%;"
                        # while playing, the browser animates the bar to the end of the track at real speed
                        # (negative delay = start at the current position); each update re-syncs it
                        "${entity.state==='playing'&&d?`animation:kd-prog ${d}s linear ${-p}s 1 forwards`:''}\"></div>"
                        "</div><div style=\"display:flex;justify-content:space-between;margin-top:8px;"
                        "font-size:18px;color:rgba(255,255,255,.7)\">"
                        # elapsed time: while playing, a CSS counter ticks every second in the browser
                        # (needs CSS @property; otherwise plain text that updates with Spotify)
                        "${entity.state==='playing'&&d&&window.CSS&&CSS.registerProperty"
                        "?`<span class=\"kd-t\" style=\"--kd-dur:${Math.floor(d)};"
                        "animation-duration:${d}s;animation-delay:${0.5-p}s\"></span>`:`<span>${f(p)}</span>`}"
                        # remaining time (counts down the same way)
                        "${entity.state==='playing'&&d&&window.CSS&&CSS.registerProperty"
                        "?`<span class=\"kd-t kd-r\" style=\"--kd-dur:${Math.floor(d)};"
                        "animation-duration:${d}s;animation-delay:${0.5-p}s\"></span>`"
                        ":`<span>-${f(Math.floor(d)-Math.floor(p))}</span>`}"
                        "</div>`; ]]]",
            "shuffle": _control(entity, "mdi:shuffle-variant", "media_player.shuffle_set",
                                {"shuffle": "[[[ return !entity.attributes.shuffle; ]]]"},
                                active_js="entity.attributes.shuffle"),
            "prev": _control(entity, "mdi:skip-previous", "media_player.media_previous_track", size=80),
            "play": _control(entity, "[[[ return entity.state==='playing' ? 'mdi:pause' : 'mdi:play'; ]]]",
                             "media_player.media_play_pause", size=110, primary=True),
            "next": _control(entity, "mdi:skip-next", "media_player.media_next_track", size=80),
            "repeat": _control(entity, "[[[ return entity.attributes.repeat==='one' ? 'mdi:repeat-once' "
                                       ": 'mdi:repeat'; ]]]",
                               "media_player.repeat_set",
                               {"repeat": "[[[ const r=entity.attributes.repeat; "
                                          "return r==='off'?'all':(r==='all'?'one':'off'); ]]]"},
                               active_js="(entity.attributes.repeat && entity.attributes.repeat!=='off')"),
            "voldown": _control(entity, "mdi:volume-minus", "media_player.volume_set",
                                {"volume_level": "[[[ return Math.max(0, Math.round("
                                                 "((entity.attributes.volume_level||0)-0.1)*100)/100); ]]]"},
                                disabled_js=NO_VOLUME_JS),
            "vol": "[[[ const v=Math.round((entity.attributes.volume_level||0)*100);"
                   f" const dim={NO_VOLUME_JS};"
                   " return `<div style=\"display:flex;align-items:center;gap:14px;opacity:${dim?.3:1}\"><div style=\"flex:1;"
                   "height:6px;border-radius:3px;background:rgba(255,255,255,.25);overflow:hidden\">"
                   "<div style=\"width:${v}%;height:100%;background:#fff\"></div></div>"
                   "<span style=\"font-size:18px;color:rgba(255,255,255,.7);min-width:3em\">${v}%</span>"
                   "</div>`; ]]]",
            "volup": _control(entity, "mdi:volume-plus", "media_player.volume_set",
                              {"volume_level": "[[[ return Math.min(1, Math.round("
                                               "((entity.attributes.volume_level||0)+0.1)*100)/100); ]]]"},
                              disabled_js=NO_VOLUME_JS),
            "browse": {"card": {
                "type": "custom:button-card", "entity": entity, "icon": "mdi:playlist-music",
                "extra_styles": FLAT + PRESS, "name": "Library & speakers", "show_state": False,
                # more-info = speaker picker (always) + "Browse media" (once a Spotify device is active)
                "tap_action": {"action": "more-info"}, "hold_action": {"action": "none"},
                "styles": {"card": [{"background": GREEN}, {"border-radius": "40px"}, {"height": "64px"},
                                    {"padding": "0 28px"}, {"border": "none"}, {"box-shadow": "none"},
                                    {"backdrop-filter": "none"}, {"-webkit-backdrop-filter": "none"}],
                           "grid": [{"grid-template-areas": "'i n'"}, {"grid-template-columns": "40px auto"},
                                    {"column-gap": "12px"}],
                           "icon": [{"width": "32px"}, {"color": "#000"}],
                           "name": [{"color": "#000"}, {"font-size": "22px"}, {"font-weight": "700"},
                                    {"overflow": "visible"}, {"text-overflow": "clip"}]},
            }},
            "device": f"[[[ const s=entity.attributes.source; return ({idle} || !s) ? '' : "
                      f"`<ha-icon icon=\"mdi:speaker\" style=\"--mdc-icon-size:22px;color:{GREEN};"
                      f"margin-right:8px;flex:none\"></ha-icon><span style=\"color:{GREEN};overflow:hidden;"
                      f"text-overflow:ellipsis\">Playing on ${{s}}</span>`; ]]]",
        },
        "styles": {
            "card": [{"height": "calc(100vh - var(--header-height, 56px))"}, {"border-radius": "0"},
                     {"background": "transparent"}, {"border": "none"}, {"box-shadow": "none"},
                     {"overflow": "hidden"}, {"padding": "36px 48px"}, {"color": "#fff"},
                     {"backdrop-filter": "none"},
                     {"font-family": "'Helvetica Neue', Helvetica, Arial, sans-serif"}],
            "grid": [{"position": "relative"}, {"z-index": "1"}, {"height": "100%"},
                     {"grid-template-columns": "min(56vh, 40vw) repeat(5, 1fr)"},
                     {"grid-template-rows": "1fr auto auto auto auto auto auto 1fr"},
                     {"grid-template-areas": "'art . . . . .' 'art title title title title title' "
                                             "'art artist artist artist artist artist' "
                                             "'art progress progress progress progress progress' "
                                             "'art shuffle prev play next repeat' 'art voldown vol vol vol volup' "
                                             "'art device device browse browse browse' 'art . . . . .'"},
                     {"column-gap": "0"}, {"align-items": "center"}],
            "custom_fields": {
                # cover the whole card (undo its 36px/48px padding) so the glow has no visible edges
                "bg": [{"position": "absolute"}, {"inset": "-36px -48px"}, {"z-index": "-1"}, {"overflow": "hidden"}],
                "art": [{"grid-area": "art"}, {"width": "min(56vh, 40vw)"}, {"height": "min(56vh, 40vw)"},
                        {"align-self": "center"}],
                "title": [{"grid-area": "title"}, {"padding-left": "48px"}, {"justify-self": "start"},
                          {"text-align": "left"}, {"font-size": "48px"}, {"font-weight": "700"},
                          {"line-height": "1.1"}, {"white-space": "normal"}, {"display": "-webkit-box"},
                          {"-webkit-line-clamp": "2"}, {"-webkit-box-orient": "vertical"}, {"overflow": "hidden"}],
                "artist": [{"grid-area": "artist"}, {"padding-left": "48px"}, {"justify-self": "start"},
                           {"text-align": "left"}, {"font-size": "26px"}, {"color": "rgba(255,255,255,.7)"},
                           {"margin": "10px 0 28px"}, {"white-space": "normal"}],
                "progress": [{"grid-area": "progress"}, {"width": "calc(100% - 48px)"}, {"justify-self": "end"},
                             {"margin-bottom": "18px"}],
                "shuffle": [{"grid-area": "shuffle"}, {"justify-self": "center"}, {"margin-left": "48px"}],
                "prev": [{"grid-area": "prev"}, {"justify-self": "center"}],
                "play": [{"grid-area": "play"}, {"justify-self": "center"}],
                "next": [{"grid-area": "next"}, {"justify-self": "center"}],
                "repeat": [{"grid-area": "repeat"}, {"justify-self": "center"}],
                "voldown": [{"grid-area": "voldown"}, {"justify-self": "center"}, {"margin-top": "26px"},
                            {"margin-left": "48px"}],
                "vol": [{"grid-area": "vol"}, {"width": "100%"}, {"margin-top": "26px"}],
                "volup": [{"grid-area": "volup"}, {"justify-self": "center"}, {"margin-top": "26px"}],
                "browse": [{"grid-area": "browse"}, {"justify-self": "end"}, {"margin-top": "28px"}],
                # stays left of the button: shortens with "..." instead of running underneath it
                "device": [{"grid-area": "device"}, {"padding-left": "48px"}, {"justify-self": "stretch"},
                           {"align-self": "center"}, {"margin-top": "28px"}, {"margin-right": "16px"},
                           {"font-size": "20px"}, {"display": "flex"}, {"align-items": "center"},
                           {"min-width": "0"}, {"overflow": "hidden"}, {"white-space": "nowrap"}],
            },
        },
    }
    v = {"title": title, "path": path, "type": "panel", "cards": [card]}
    if theme:
        v["theme"] = theme
    if background:
        v["background"] = background
    return v
