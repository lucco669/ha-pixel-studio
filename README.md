# Pixel Studio for iPixel LED panels

A Home Assistant integration for the cheap Bluetooth RGB LED pixel panels sold on
AliExpress and elsewhere that work with the **iPixel Color** app (they show up as
`LED_BLE_xxxxxxxx`). 16x16, 32x32, 64x64, 32x16, 64x16, 96x16, 128x32 and the other
sizes the protocol knows are supported; the panel tells Pixel Studio its size.

Everything runs locally over Home Assistant's Bluetooth: a USB adapter or an
ESPHome Bluetooth proxy near the panel.

## What it can show

- **Effects**: 50+ animated effects (plasma, fire, aurora, starfield, Game of Life,
  fireworks, aquarium, Christmas tree...), each with its own settings.
- **Gallery**: about 70 pixel-art pictures, many of them animated.
- **Text**: static pages or smooth scrolling, several pixel fonts with Polish letters,
  any colour or a rainbow.
- **Clocks**: big digits, analog, binary, neon, date, countdown, weather and more,
  with seconds as a dot or a border.
- **Home screens**: sensor values, graphs from history, gauges, bars and icons, rotating.
- **Now playing**: the cover of what a media player plays, with a progress bar, a
  scrolling title, a spinning record or equaliser bars.
- **Camera and web images**: camera snapshots or a picture from an address (a weather
  radar), refreshed every few seconds.
- **Images and GIFs**: upload, fit, zoom, rotate and colour-tune, then play.
- **Drawing**: a pixel editor with frames, onion skin, fill, mirror drawing and undo.
- **The panel's own features**: brightness, power, orientation, its built-in clocks,
  scoreboard, stopwatch and GIF slots.
- **Library, playlists and a weekly schedule** (sunrise/sunset aware).

## Live or smooth

Pixel Studio can play things two ways:

- **Live**: Home Assistant renders every frame and sends it as a small PNG. About
  5 to 6 frames per second for busy full-screen frames, more for simple ones. Clocks,
  sensors, now playing and templates always play live.
- **Smooth**: animations, gallery animations, loopable effects and scrolling text can
  be baked into a GIF and uploaded once. The panel then loops it by itself, perfectly
  smooth and with no Bluetooth traffic. Uploading takes a few seconds (about 5 KB/s).
  GIFs can also be stored in the panel's slots so they keep playing without Home
  Assistant.

## Installation

1. HACS → Integrations → three dots → Custom repositories → add this repository as an
   *Integration*, install **Pixel Studio**, restart Home Assistant.
2. The panel is discovered over Bluetooth; confirm it under Settings → Devices &
   services. Or add it by hand (Add integration → Pixel Studio) and enter its
   Bluetooth address: that works before any adapter hears it, and it connects as
   soon as one does.
3. Open **Pixel Studio** in the sidebar.

Close the iPixel Color app on your phone: the panel accepts one connection at a time.

### No Bluetooth near the panel?

Any ESP32 running ESPHome's Bluetooth proxy will do. A ready config is in
[`esphome/pixel-bt-proxy.yaml`](esphome/pixel-bt-proxy.yaml); keep it within a few
metres of the panel.

## Entities

- `light.*`: power, brightness (the panel dims itself), a solid colour and every effect.
- `sensor.*_status` and `sensor.*_now_showing`.
- `text.*_message`: type a message to show it, styled by the *Text mode* and
  *Text colour* selects.
- `select.*_orientation`, `button.*_stop`, `button.*_show_clock`, `switch.*_schedule`.

## Actions

`pixel_studio.show_effect`, `show_picture`, `show_text`, `show_image`, `show_pixels`,
`show_clock`, `show_home`, `show_live`, `show_now_playing`, `show_camera`,
`show_web_image`, `play`, `play_action`, `store_gif`, `show_slot`, `delete_slot`,
`panel_clock`, `scoreboard`, `stopwatch`, `settings`, `stop`, `resume_schedule`,
`speed_test`.

```yaml
action: pixel_studio.show_now_playing
data:
  entity: media_player.living_room
  style: vinyl
```

```yaml
action: pixel_studio.show_text
data:
  text: "Dinner is ready!"
  color: rainbow
  speed: 20
  loops: 3
```

```yaml
action: pixel_studio.play_action
data:
  action:
    type: effect
    effect: aurora
    params: {palette: aurora}
    playback: native
  duration: 600
```

### Action format

Services, the library, playlists, the schedule and the page share one format:

| type | fields |
|---|---|
| `picture` | `frame` (base64 RGB), `w`, `h` |
| `animation` | `frames`, `durations` (ms), `loops`, `w`, `h`, `playback` |
| `text` | `text`, `mode`, `font`, `color`, `background`, `scale`, `hold`, `speed`, `loops`, `playback` |
| `clock` | `style`, `hours_color`, `minutes_color`, `accent_color`, `background`, `seconds`, `lang`, `target`, `label`, `weather_entity`, `temperature_entity` |
| `home` | `screens`, `seconds`, `background` |
| `live` | `template`, `mode`, `font`, `color`, `interval` |
| `effect` | `effect`, `params`, `playback` |
| `gallery` | `id`, `playback` |
| `nowplaying` | `entity`, `style` |
| `camera` | `entity`, `interval`, `fit` |
| `image` | `url`, `interval`, `fit` |
| `slot` | `slot` |
| `native_clock` | `style` (0-8), `show_date`, `format_24` |
| `scoreboard` | `p1`, `p2` |
| `item`, `playlist` | `id` (or name) |
| `off` | |

Colours are names (`white`, `amber`, `sky`...), `#rrggbb`, `[r, g, b]` or `rainbow`.

## Credits

The panel protocol is documented by [pypixelcolor](https://github.com/lucagoc/pypixelcolor)
by lucagoc (MIT licence); Pixel Studio has its own implementation of it.
Pixel Studio is a sibling of [Curtain Studio](https://github.com/lucco669/ha-curtain-studio).

## Licence

MIT
