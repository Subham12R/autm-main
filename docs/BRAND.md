# Brand: the mascot and the logo

<img src="brand/autm-logo.png" width="220" alt="Autm logo: the mascot rising from the lower right"> <img src="brand/autm-app-icon.png" width="220" alt="Autm app icon">

Autm lives in the notch, so the mascot **is** a notch: a dark, wider-than-tall head with a lit screen for a face. When it sits in the real notch, the shell melts into the black and only the glowing face shows. On its own (logo, app icon, Settings) you see the whole character: head, side sensor pods and shoulders with a status light, a small operator that does things on your Mac.

The same character is the in-app mascot (`AUTM/Agents/`), the menu-bar icon (`AUTM/App/StatusMenu.swift`), the app icon (`AUTM/Assets.xcassets/AppIcon.appiconset`) and the logo (`docs/brand/`). `scripts/brand.py` renders the static assets from the same geometry and palette as the Swift renderer.

## Palette: one hue

Every color is a tint or shade of **one hue** (`AgentStyle`, HSB). The default is orange (hue 0.075 ≈ 27°). `saturation: 0` gives a grayscale **graphite** variant from the same code.

| Role | Saturation × | Brightness | Orange |
|---|---|---|---|
| `face`: screen, top | 0.80 | 0.99 | `#FC8D32` |
| `faceDeep`: screen, bottom | 0.92 | 0.80 | `#CC6510` |
| `shellLit`: head and shoulders in light | 0.60 | 0.30 | `#4C331F` |
| `shellDeep`: head and shoulders in shade | 0.70 | 0.12 | `#1F1309` |
| `eyeColor`: eyes, mouth, screen marks | 0.80 | 0.16 | `#291708` |
| `shine`: highlights, catchlights, glare | 0.25 | 1.00 | `#FFDCBF` |
| Logo / icon background | 0.10 → 0.16 | 0.98 → 0.93 | `#FAECE1` → `#EDD8C7` |

The shadows under the head are neutral black at 50%, the only color outside the hue.

<img src="brand/mascot-states.png" width="440" alt="The mascot's eight states, orange"> <img src="brand/mascot-states-graphite.png" width="440" alt="The mascot's eight states, graphite">

## Geometry

Units: 1 = half the mascot's square frame, y down.

| Part | Shape |
|---|---|
| Screen (face) | Superellipse, half-size 0.68 × 0.40, power 3.6 (`Silhouette.screen`), centered 0.16 above the frame center |
| Shell rim | The screen outline stroked 2 × 0.14 wide with round joins: a true offset, so the corners stay round at any thickness |
| Sensor pods | Rounded rects 0.11 × 0.28 on both sides of the head, darker than the shell |
| Shoulders | Ellipse 1.44 × 1.4, top at +0.30, cut off by the frame's bottom edge (a bust) |
| Status light | Capsule 0.16 × 0.06 on the chest, in the screen color, with a soft glow |
| Eyes | Upright rounded capsules 0.095 × 0.15 of the frame, 24° apart on a virtual sphere 0.82 wide, so gaze turns move and foreshorten them |
| Mouth | Flat-topped smile 0.15 × 0.065 of the frame, 0.27 below the face center |

## Light and depth

The light comes from the upper left, and the mascot is drawn back to front:

1. **Shoulders:** radial gradient, lit near the upper left.
2. **Head:** the pods plus the shell, as one layer with a soft drop shadow (blur 0.05, offset 0.04) that falls on the shoulders. Vertical gradient from `shellLit` to `shellDeep`.
3. **Sheen:** a blurred highlight along the top of the rim.
4. **Screen:** vertical gradient from `face` to `faceDeep`, dimmed toward the shell by the pose's `glow`. A blurred inner shadow along the top edge makes the screen look set into the shell.
5. **Eyes, mouth, screen marks:** clipped to the screen. Open eyes get a catchlight.
6. **Glass glare:** a soft highlight at the upper left that slides against the gaze, so the screen reads as curved glass.

## States

The head stays put. The screen does the expressing, so the mascot reads at notch size (20 pt).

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

## Menu-bar icon

An 18 pt template image (`StatusMenu.mascot`) shows the bust in outline: the head with a hollow screen, two eyes, a smile and the shoulders. macOS colors it for the menu bar. It is tinted green while working and red while learning, and faded while paused.

## Logo and app icon

- **Logo** (`docs/brand/autm-logo.png`, plus `autm-logo-graphite.png`): square, with the character rising from the lower right and filling most of the frame on a pale tint of the hue. This follows the [ip-as-logo](https://github.com/s1dashu/ip-as-logo-skill) composition: one cute, simple character, two character tones plus one background, readable at 32 × 32.
- **App icon** (`AUTM/Assets.xcassets/AppIcon.appiconset`, `ASSETCATALOG_COMPILER_APPICON_NAME = AppIcon`): the bust on a squircle tile (824/1024 grid) with its own soft drop shadow. It reads at 16 px.

### Regenerating

```sh
uv run --with pillow --with numpy python scripts/brand.py
```

This rewrites `docs/brand/*.png` and the app icon set. If you change a shape, shade or color in `AUTM/Agents/`, make the same change in `scripts/brand.py`, which mirrors `AgentStyle`, `BlobPoses` and `BlobView.draw`, and rerun it.
