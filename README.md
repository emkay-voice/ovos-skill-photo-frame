# <img src='https://raw.githubusercontent.com/emkay-voice/ovos-skill-photo-frame/main/icon.png' card_color='#E05C8A' width='50' height='50' style='vertical-align:bottom'/> Photo Frame

> **Concept** – an idea being tried out: built, but not yet used day to day.
> It may change a lot, or be dropped. Not in the Emkay store yet.

**Your own pictures on the screen, one at a time, each fading gently into the next.** They come by
themselves when the assistant has been quiet for a while, like a screensaver – or right away, when
you say "show my pictures". The pictures come from a folder on the device and from web addresses,
and you add new ones in the control panel. Made for [Emkay](https://emkay.ai), works on any
OpenVoiceOS with a screen that can show web pages.

## Examples

```
"show my pictures"                          the pictures, right away
"show the pictures from Summer"             one album
"next picture" / "previous picture"
"pause the pictures"                        this one stays
"continue the pictures"
"stop the pictures"
"how many pictures do you have?"            and which albums
"turn off the photo frame as screensaver" / "turn on the photo frame as screensaver"

"vis mine billeder", "vis billederne fra Sommer", "næste billede",
"sæt billederne på pause", "stop billederne", "hvor mange billeder har du?"      (Danish)
```

Pictures you asked for stay until you stop them or another skill takes the screen, so you can say
"next picture" while they're on. As a screensaver they step aside the moment you talk to the
assistant.

## Where the pictures come from

- **The folder** – the photo frame's own folder on the device, or one you choose. Its sub-folders
  are albums.
- **Uploads** – on the photo frame's page in the control panel. Before a picture is kept it is
  made smaller (longest side 1920 pixels unless you choose otherwise), turned the right way and
  stripped of its location and every other hidden detail (the camera, the phone, the software) –
  only the date it was taken stays, for the corner of the screen.
- **Web addresses** – one or more of:
  - a picture,
  - a web folder that lists pictures (Apache, nginx, Caddy …),
  - an `index.json`: a list of addresses, or `{"pictures": ["a.jpg", {"url": "https://…/b.jpg"}]}`
    (relative addresses count from the index),
  - a public Nextcloud (or ownCloud) share link, `https://cloud.example/s/<token>`.

  They are fetched when the skill starts and every few hours, made smaller and stripped the same
  way, and kept on the device – so the frame keeps working without the network.

JPEG, PNG, WebP and GIF are shown. A GIF is kept as it is, so one that moves keeps moving.

## On the screen

Each picture stays 20 seconds and fades into the next over 2. A picture that doesn't have the
screen's shape is shown whole, with a blurred, darkened copy of itself behind it instead of black
bars – or, if you'd rather, fills the screen. A slow zoom, a small clock and the date the picture was
taken can be turned on. The whole picture drifts a few pixels now and then so nothing burns into
the screen.

## When it comes, and when it goes

As a screensaver it comes when the assistant has been quiet for a while (5 minutes unless you
change it): nobody has said the wake word, nothing has been said, no other skill has shown
anything, and no media is playing. A skill that keeps the screen – the exercise coach during a
workout, karaoke's words – holds it back. It can stay away at night.

**With [Hygge](https://github.com/emkay-voice/ovos-skill-hygge)**: when there are pictures and the
photo frame is on as screensaver, it comes instead of Hygge's scenes (Hygge steps aside for it, as it
does for any skill that keeps the screen). Turn the photo frame off as screensaver to have Hygge
again – "show my pictures" still works.

## Settings

On the photo frame's page in the control panel (under Everyday), and by voice: on and off. The page
also shows how many pictures there are, lists them (with a filter by album) to show one or delete
it, and takes uploads.

## Without the control panel

The settings are in `~/.config/mycroft/skills/ovos-skill-photo-frame.emkay-voice/settings.json`:

| Setting | Default | What it does |
|---|---|---|
| `enabled` | `true` | Show the pictures when it's quiet |
| `idle_minutes` | `5` | Quiet minutes before they come, 1–60 |
| `seconds` | `20` | Seconds each picture stays, 5–300 |
| `fade` | `2` | Seconds for the fade, 0–6 |
| `order` | `"shuffle"` | `"shuffle"`, `"date"` (oldest first) or `"name"` (by album and name) |
| `fit` | `"whole"` | `"whole"`: the whole picture with a blurred copy behind. `"fill"`: fill the screen, the edges may be cut |
| `zoom` | `false` | Slow zoom over each picture |
| `clock` | `false` | A small clock in the corner |
| `date` | `false` | The date the picture was taken |
| `night` | `false` | Not at night, between `night_from` and `night_to` |
| `night_from` | `"23:00"` | When the night begins |
| `night_to` | `"07:00"` | When it ends |
| `urls` | `[]` | Web addresses to fetch pictures from: a picture, a web folder, an `index.json` or a public Nextcloud share link |
| `refresh_hours` | `6` | Fetch them again this often, in hours |
| `folder` | `""` | Your own folder of pictures; sub-folders are albums. `""` is the photo frame's own folder |
| `size` | `1920` | The longest side a fetched or uploaded picture is kept in, in pixels. `0` keeps it as it is |
| `quality` | `85` | The JPEG quality it is kept in, 50–95 |

For example, the pictures of a folder, one a minute, and none at night:

```json
{
  "folder": "/home/me/Pictures/frame",
  "seconds": 60,
  "night": true
}
```

OpenVoiceOS makes the file the first time the skill runs: add your lines inside its `{ }` and keep
the rest. Changes work at once.

## How it works

The skill puts the pictures into one web page – `frame/frame.html` with the pictures in it – and
shows it with OpenVoiceOS' standard `SYSTEM_HtmlFrame`. From then on the screen's own browser shows
them and fades between them: nothing goes over the bus while they run. Many pictures go in pages of
up to 12 (about 6 MB); when one page has been shown, the next takes over, starting with the
picture that's on the screen, so there's never a jump.

It needs a screen that shows web pages in `SYSTEM_HtmlFrame`: Emkay (ovos-gui-visage in the
browser) and ovos-shell do.

Pictures are made smaller with [Pillow](https://python-pillow.org). Where Pillow isn't installed
(Emkay in the browser, for now) they're kept at their own size, and a JPEG's hidden details –
location included – are still removed.

The skill tells the bus `ovos.photoframe.shown` and `ovos.photoframe.hidden`; the control panel uses
`ovos.photoframe.status`, `.pictures`, `.start`, `.stop`, `.next`, `.previous`, `.show`, `.delete`,
`.refresh` and `.upload`.

## Languages

Catalan, Danish, Dutch, English, French, Galician, German, Italian, Norwegian (bokmål), Portuguese
(Brazil and Portugal), Spanish, Swedish and Basque. Everything except English and Danish is
machine translated – corrections are very welcome, at
[OVOS Localize](https://openvoiceos.github.io/ovos-localize/).

## Category

**Entertainment**

## Tags

#photos #pictures #photo-frame #slideshow #screensaver #emkay

## Questions and ideas

Ask, share an idea or show what you made in [Store & Skills](https://github.com/orgs/emkay-voice/discussions/categories/store-skills) in Emkay's discussions – reading needs no account. Something that doesn't work goes in this repo's [issues](https://github.com/emkay-voice/ovos-skill-photo-frame/issues).

## License

Apache-2.0. Made by [emkay-voice](https://github.com/emkay-voice), maintained by Andreas Lorensen.
