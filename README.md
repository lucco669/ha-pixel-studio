# Pixel Studio

One Home Assistant studio for cheap LED gadgets: pixel panels, LED curtains and
(soon) strips, flexible screens and more. Effects, text, clocks, home screens,
drawings and schedules are shared; each device gets a driver that speaks its own
protocol, so everything you make plays on every device.

Everything runs locally over Home Assistant's Bluetooth: a USB adapter or an
ESPHome Bluetooth proxy near the device.

## Supported devices

| Device | Phone app | Bluetooth name | What works |
|---|---|---|---|
| iPixel Color LED panels (16x16 to 448x32), also Action's B.K. Light "LED fun screen" (64x16, item 3226274) | iPixel Color | `LED_BLE_*` | live frames (5 to 10 fps), GIFs it plays by itself, GIF slots, its own clocks, scoreboard, stopwatch, brightness, orientation |
| Joined screens: 2 to 4 iPixel screens as one picture, side by side or stacked (the app's "double fun") | - | (its screens) | live frames, everything streamed (GIFs, clocks, text), brightness, power; Blink lights the screens red, green, blue, yellow in their order; a screen that drops out reconnects and catches up while the others keep playing, and the Device tab shows every screen's link |
| Hello Fairy 20x20 LED curtain | Hello Fairy | `Hello Fairy-*` | live frames (about 1 s for a full picture, faster when few pixels change), its 106 built-in scenes, music mode, solid colours |

Recognised but not driven yet: CoolLED signs and flexible screens, LED name badges,
ELK-BLEDOM, Triones, Zengge / Magic Home and SP-series strip controllers.

## Finding devices

The **Devices** tab lists every Bluetooth adapter and ESPHome proxy, how many
connection slots each has free, and every device each of them hears, with its signal
strength. Supported devices get **Add** and **Blink** buttons; devices another
integration already drives are marked so two integrations never fight over one
Bluetooth link.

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
- **The device's own features**: whatever it has, such as brightness, orientation,
  built-in clocks, scoreboard, stopwatch and GIF slots (iPixel), or built-in scenes,
  music mode and solid colours (Hello Fairy).
- **Library, playlists and a weekly schedule** (sunrise/sunset aware).
- **Any way up**: turn and mirror the pictures for a device hung upside down or seen
  from behind (see [Orientation and mirror](#orientation-and-mirror)).

## Live or smooth (iPixel panels)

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
2. Open **Pixel Studio** in the sidebar: the Devices tab shows what is in range, with
   an Add button. Devices are also discovered under Settings → Devices & services, or
   can be added by hand (Add integration → Pixel Studio) with their Bluetooth address.

Close the device's phone app: these devices accept one connection at a time. A
Hello Fairy curtain already set up in Curtain Studio or Hello Fairy BLE must be
disabled there first.

### No Bluetooth near the panel?

Any ESP32 running ESPHome's Bluetooth proxy will do. A ready config is in
[`esphome/bt-proxy.example.yaml`](esphome/bt-proxy.example.yaml); keep it within a few
metres of the device. Each proxy holds 3 connections by default, and every streaming
device takes one.

## Orientation and mirror

On the Device tab, or with the *Orientation* select and the *Mirror* switch:

- **Orientation** turns every picture clockwise: 0, 90, 180 or 270 on every device.
  Square iPixel panels turn by themselves; everything else is turned in software right
  before each picture is sent. A quarter turn of a long device swaps its width and
  height: a 64x16 screen (or two joined into 128x16) hung on its side draws as 16x64
  (16x128), and what it shows starts again at that size.
- **Mirror** swaps left and right, for a device seen from behind or hung back to front.
  It is always done in software, live frames and uploaded GIFs alike.

Effects, text, clocks, Home screens, pictures, playlists and the schedule all follow.
The preview on the page keeps showing the picture the way the room sees it. What a
device draws by itself (its own clocks, text, scoreboard, built-in scenes and music
mode) can be turned only by a panel that rotates on its own, and never mirrored.

Both settings are kept with the device's entry and survive restarts.

Anything that keeps playing (an effect, a picture, a playlist, the AI usage screen) starts
again by itself after Home Assistant restarts. Stop, off, a solid colour and things that end
by themselves are not brought back.

## Status board

The *Status* tab turns a device into a status board. Each zone (each light panel or
bar segment, or a tile on a pixel screen) watches one part of your home or servers and
shows green when it's fine, orange on a warning, red on an error and blue when there is
no data. Print a label for each zone and the wall tells you at a glance what needs a look.

A zone holds one or more checks, and the worst one wins. A check reads an entity's state
or one of its attributes, or a template, and judges it by one of three rules:

- **Number with limits**: a warning and an error limit, higher is worse or lower is worse
  (for example CPU temperature warns at 80 and errors at 90, edge connections warn at 3
  and error at 0).
- **States**: which states mean an error or a warning, or which ones alone are OK.
- **Template level**: a template that already says `ok`, `warn`, `err` or `none`.

An entity that stays silent longer than a set number of minutes counts as no data.
Use that only for sensors that report all the time: one that reports only on a change would
look dead while it is fine. Devices
with a switch-off timer (the Wi-Fi light panels and bars) get it renewed every minute, so
if Home Assistant or Pixel Studio stops, the board goes dark after 5 minutes instead of
showing old colours. The
board repaints when a colour changes, sends the same colours again every minute in case
the device lost them, pauses while the device is switched off,
and steps aside (switches itself off) when anything else starts on the device.
Schedule rules for all devices leave it alone; a rule made for this device shows for its time,
then the board comes back. Turn it on and off from the tab or with
`switch.*_status_board`, whose attributes list every zone's level and the reason.
Colours can be changed on the tab.

## Entities

- `light.*`: power, brightness, a solid colour and every effect (plus the built-in
  scenes on devices that have them).
- `sensor.*_status` and `sensor.*_now_showing`.
- `text.*_message`: type a message to show it, styled by the *Text mode* and
  *Text colour* selects.
- `select.*_orientation` and `switch.*_mirror` (see above), `button.*_stop`,
  `button.*_show_clock`, `switch.*_schedule`, `switch.*_status_board`.

## Actions

`pixel_studio.show_effect`, `show_picture`, `show_text`, `show_image`, `show_pixels`,
`show_clock`, `show_home`, `show_live`, `show_now_playing`, `show_camera`,
`show_web_image`, `play`, `play_action`, `store_gif`, `show_slot`, `delete_slot`,
`panel_clock`, `scoreboard`, `stopwatch`, `settings`, `stop`, `resume_schedule`,
`speed_test`, `identify`, `show_scene`, `music_mode`. Device features a device lacks
are refused with a clear message.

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
| `scene` | `scene`, `speed` (built-in scenes) |
| `music` | `mode` (1-4), `sensitivity`, `hue`, `saturation`, `auto` |
| `item`, `playlist` | `id` (or name) |
| `off` | |

Colours are names (`white`, `amber`, `sky`...), `#rrggbb`, `[r, g, b]` or `rainbow`.

## Credits

The iPixel protocol is documented by [pypixelcolor](https://github.com/lucagoc/pypixelcolor)
by lucagoc (MIT licence); Pixel Studio has its own implementation of it. The Hello
Fairy driver shares its protocol code with
[Curtain Studio](https://github.com/lucco669/ha-curtain-studio) (same author).

## Licence

MIT
