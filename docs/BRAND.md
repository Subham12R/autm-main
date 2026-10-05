# Brand: the orb, the mascot and the logo

## The agent is an orb (since 2026-10-06)

<img src="brand/orb-states.png" width="900" alt="The orb in every state and palette">

In the app, Autm is a living orb, Grok-voice style (`AUTM/Agents/Orb.metal`, drawn by `BlobView`): a sphere of slow
luminous nebula (domain-warped noise wrapped on the sphere), a hot core, a fresnel rim, a highlight that leans toward
the pointer, and a soft bloom. States change its energy, churn and tint: listening swells with your voice, speaking
pulses with Autm's own, thinking sweeps a bright arc around the rim, done pops, alert turns rose and shivers, sleep
dims. Palettes (Settings › Appearance › The orb, `AUTMAgentColor`): Nebula (default: white core, blue-violet rim),
Aurora, Ember, Rose, Violet, Solar, Ice, Mono. The menu-bar icon is a ring with a core. `-AUTMOrbSnapshot <dir>`
(debug builds) renders every state and palette.

The logo and app icon below still show the earlier screen-face mascot until they're redrawn as the orb.

## The earlier mascot (logo and app icon)

<img src="brand/autm-logo.png" width="220" alt="Autm logo: the mascot peeking up, head tilted"> <img src="brand/autm-app-icon.png" width="220" alt="Autm app icon">

Autm lives in the notch, so the mascot **is** a notch: a graphite, wider-than-tall head with a vivid screen for a face. It is mostly face, with a small dome of shoulders underneath. When it sits in the real notch, the shell melts into the black and only the glowing face shows. On its own (logo, app icon, Settings) you see the whole character: the head, its side sensor pods and the shoulders.

The same character is the in-app mascot (`AUTM/Agents/`), the menu-bar icon (`AUTM/App/StatusMenu.swift`), the app icon (`AUTM/Assets.xcassets/AppIcon.appiconset`) and the logo (`docs/brand/`). `scripts/brand.py` renders the static assets from the same geometry and palette as the Swift renderer.

## Colors

The shell, eyes and mouth are always neutral graphite. Only the screen takes a color. **Graphite is the default and the brand color**, and users pick another face color in **Settings › General › Appearance**. The choice is saved under `AUTMAgentColor` in UserDefaults, and every mascot follows it live: the notch, Settings, onboarding and About.

<img src="brand/mascot-colors.png" width="900" alt="The eight face colors">

| Color | Hue | Saturation | Screen (top → bottom) |
|---|---|---|---|
| Graphite (default) | n/a | 0 | white 0.95 → 0.74 |
| Orange | 0.07 | 0.85 | brightness 1.0, then saturation +0.12 at brightness 0.9 |
| Yellow | 0.13 | 0.85 | 〃 |
| Green | 0.33 | 0.75 | 〃 |
| Mint | 0.47 | 0.75 | 〃 |
| Blue | 0.58 | 0.80 | 〃 |
| Violet | 0.74 | 0.65 | 〃 |
| Pink | 0.93 | 0.70 | 〃 |

The faces stay vivid: full brightness at the top, and a deeper version of the same hue at the bottom, never darkened toward brown or grey. The shell runs from white 0.27 (lit) to 0.08 (shade). Eyes and mouth are white 0.08, and highlights are white. Adding a color means one line in `AgentStyle.all` (and in `PALETTES` in `scripts/brand.py`).

## Geometry

Units: 1 = half the mascot's square frame, y down.

| Part | Shape |
|---|---|
| Screen (face) | Superellipse, half-size 0.70 × 0.44, power 3 (`Silhouette.screen`), centered just below the frame center (+0.02) |
| Shell rim | The screen outline stroked 2 × 0.13 wide with round joins: a true offset, so the corners stay round at any thickness |
| Sensor pods | Rounded rects 0.09 × 0.26 on both sides of the head |
| Shoulders | Small dome: ellipse 1.04 × 1.24, top at +0.58. Below 82% of the frame's height it fades out, so the body dissolves into whatever is behind instead of ending in a hard edge |
| Eyes | Upright rounded capsules 0.095 × 0.15 of the frame, 24° apart on a virtual sphere 0.82 wide, so gaze turns move and foreshorten them |
| Mouth | Flat-topped smile 0.15 × 0.065 of the frame, 0.29 below the face center |

## Light and shadow

The light comes from the upper left. Shading adds depth without dulling the colors:

1. **Shoulders:** radial gradient, lit near the upper left, plus a soft rim light along the top edge. The screen's light spills onto the chest in its color (22%, dimmed with the screen).
2. **Head:** the pods plus the shell, as one layer with a soft drop shadow (blur 0.05, offset 0.04) that falls on the shoulders. Vertical gradient on the shell.
3. **Sheen:** a faint highlight along the top of the rim.
4. **Screen:** the face gradient, dimmed toward the shell only while asleep (`glow`). A light inner shadow along the top edge sets the screen into the shell.
5. **Eyes, mouth, screen marks:** clipped to the screen. Open eyes get a white catchlight.
6. **Glass glare:** a soft highlight at the upper left that slides against the gaze, so the screen reads as curved glass.

## States

The head stays put. The screen does the expressing, so the mascot reads at notch size (20 pt).

<img src="brand/mascot-states.png" width="660" alt="The mascot's eight states">

| State | Screen | Head |
|---|---|---|
| `idle` | Eyes and smile, gaze wanders, blinks | Breathes, drifts |
| `listening` | Tall pulsing eyes, small "o" mouth | Looks up a little |
| `thinking` | Typing indicator: three dots pulsing in sequence | Still |
| `wink` | One eye shut, smirk | Tilts 6° |
| `happy` | Squinting eyes, big smile | Squashes and bounces |
| `done` | Big smile, quick blink | Pops, then settles |
| `alert` | "!" | Shakes once, then bobs |
| `sleep` | Closed eyes, tiny mouth, screen dimmed to 45% | Nods down |

Changing states morphs every value with a slight overshoot. Poses are plain data (`BlobPose`), so any two states blend. Tune them on the dev board (`BlobDevBoard`, Xcode preview).

## Following the pointer

While the mascot is animating, its eyes follow the mouse pointer anywhere on screen. `ScreenAnchor` finds the mascot's place through a click-through `NSView`, and each frame turns the pointer's offset into a gaze: up to ±28° sideways and −16° to +20° vertically, saturating about 420 pt away. The gaze eases toward the target (time constant ≈ 0.14 s), so the eyes glide instead of snapping. The head shifts a little with them while the shoulders stay put, which reads as the head turning.

It follows in `idle`, `listening`, `wink`, `happy` and `done`, and looks ahead while `thinking`, in `alert` and asleep. Paused mascots (the Settings swatches) don't track.

## Settings picker

The Appearance card (`MascotPicker` in `SettingsView.swift`) shows a large live mascot next to a 4 × 2 grid of swatches. Each swatch is the mascot itself in that color, inside a circle. Hovering lifts a swatch, the selected one is ringed in its face color, and the live preview cheers (`happy`) when you pick a new color.

## Menu-bar icon

An 18 pt template image (`StatusMenu.mascot`) shows the bust in outline: the head with a hollow screen, two eyes, a smile and the shoulders. macOS colors it for the menu bar. It is tinted green while working and red while learning, and faded while paused.

## Logo and app icon

- **Logo** (`docs/brand/autm-logo.png`): graphite, square, with the character centered and peeking up from the bottom edge, its head tilted 10° and its eyes looking up, on a light neutral background. In the spirit of [ip-as-logo](https://github.com/s1dashu/ip-as-logo-skill): one cute, simple character, readable at 32 × 32. `brand.py` renders the character with alpha and tilts it around the head's center, so the background gradient stays straight.
- **README banner** (`docs/brand/banner.png`): the notch at the top with the graphite mascot living in it, *Autm — Automate your workflow from your notch!* in the middle (Inter, vendored in `scripts/brand-fonts/` under the SIL Open Font License), and every face color peeking up from the bottom, looking toward it, with shoulders fading out.
- **App icon** (`AUTM/Assets.xcassets/AppIcon.appiconset`, `ASSETCATALOG_COMPILER_APPICON_NAME = AppIcon`): the graphite bust on a light squircle tile (824/1024 grid) with its own soft drop shadow. It reads at 16 px.

### Regenerating

```sh
uv run --with pillow --with numpy python scripts/brand.py
```

This rewrites `docs/brand/*.png` (logo, app icon, banner, state and color sheets) and the app icon set. If you change a shape, shade or color in `AUTM/Agents/`, make the same change in `scripts/brand.py`, which mirrors `AgentStyle`, `BlobPoses` and `BlobView.draw`, and rerun it.
