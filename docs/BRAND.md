# Brand: the orb

<img src="brand/banner.png" width="900" alt="The Autm banner: the notch with the orb in its wing, and every palette rising below">

## The agent is an orb (since 2026-10-06)

<img src="brand/orb-states.png" width="900" alt="The orb in every state and palette">

Autm is a living orb, Grok-voice style (`AUTM/Agents/Orb.metal`, drawn by `BlobView`): a sphere of slow luminous
nebula (domain-warped noise wrapped on the sphere), a hot core, a fresnel rim, a highlight that leans toward the
pointer, and a soft bloom. States change its energy, churn and tint: listening swells with your voice, speaking
pulses with Autm's own, thinking sweeps a bright arc around the rim, done pops, alert turns rose and shivers, sleep
dims. Palettes (Settings › Appearance › The orb, `AUTMAgentColor`): Nebula (the default and the brand: white core,
blue-violet rim), Aurora, Ember, Rose, Violet, Solar, Ice, Mono. The menu-bar icon is a ring with a core.

## In the app, the mascot is a robot head (since 2026-10-10)

The notch, Home, Settings and onboarding draw a glossy TV-headed robot by default (`AUTM/Agents/Robot/`, a Swift
port of [robot-heads](https://github.com/fayazara/robot-heads) by Fayaz Ahmed, MIT): a lit 3D shell, knob ears, a
springy antenna whose light follows the state, and an LED face per state (listening shows an equaliser that follows
the mic, speaking a mouth, thinking dots, alert red X eyes, sleep z's; wink and done are Autm's own). Settings ›
Appearance › The mascot switches between Robot and Orb and customizes the robot: shape (rectangle, square, circle,
hexagon), shell, trim and screen colors (presets or any color), antenna, speed (`AUTMMascot`, `AUTMRobot*`). Below
28 pt (the closed notch) it drops the antenna's stem and keeps the knob. Autm's cursor and the Home card take the
robot's colors. The app icon, logo and banner are still the orb.

## App icon, logo and banner

<img src="brand/autm-app-icon.png" width="220" alt="Autm app icon: the orb centered on a night-blue tile"> <img src="brand/autm-logo.png" width="220" alt="Autm logo">

- **App icon** (`AUTM/Assets.xcassets/AppIcon.appiconset`): the Nebula orb, happy and bright, centered on a night-blue
  squircle (navy glowing behind the orb, near black at the edges; the 824/1024 grid) with a hairline
  of light on its edge and a soft drop shadow. It reads at 16 px as a glowing ball.
- **Logo** (`docs/brand/autm-logo.png`): the same art on a rounded square, without the shadow.
- **Banner** (`docs/brand/banner.png`): the notch at the top with an equalizer in one wing and the orb in the other,
  *Autm* and *Automate your workflow from your notch!* (Inter, vendored in `scripts/brand-fonts/` under the SIL Open
  Font License), and every palette rising from the bottom edge, warm to cool.

The orb isn't redrawn by hand: it's the shader itself. A debug build renders it to transparent PNGs, and
`scripts/brand.py` composes the art from them.

### Regenerating

```sh
# 1. the orb, straight from the shader (debug build): docs/brand/orb/orb-hero.png + orb-<palette>.png
build/dd/Build/Products/Debug/autm-main.app/Contents/MacOS/autm-main -AUTMBrandSnapshot "$PWD/docs/brand/orb"
# 2. icon set, logo and banner (+ the earlier mascot's sheets)
uv run --with pillow --with numpy python scripts/brand.py
```

`-AUTMOrbSnapshot <dir>` renders the state and palette sheet above.

## Earlier: the screen-face mascot (retired 2026-10-06)

<img src="brand/mascot-states.png" width="660" alt="The earlier mascot's states">

Before the orb, Autm was a graphite, wider-than-tall head with a vivid screen for a face. It is no longer in the app,
the logo or the icon; what follows records how it was drawn (`scripts/brand.py` still renders its sheets, and draws
the old logo and icon if the orb renders are missing).

### Colors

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

### Geometry

Units: 1 = half the mascot's square frame, y down.

| Part | Shape |
|---|---|
| Screen (face) | Superellipse, half-size 0.70 × 0.44, power 3 (`Silhouette.screen`), centered just below the frame center (+0.02) |
| Shell rim | The screen outline stroked 2 × 0.13 wide with round joins: a true offset, so the corners stay round at any thickness |
| Sensor pods | Rounded rects 0.09 × 0.26 on both sides of the head |
| Shoulders | Small dome: ellipse 1.04 × 1.24, top at +0.58. Below 82% of the frame's height it fades out, so the body dissolves into whatever is behind instead of ending in a hard edge |
| Eyes | Upright rounded capsules 0.095 × 0.15 of the frame, 24° apart on a virtual sphere 0.82 wide, so gaze turns move and foreshorten them |
| Mouth | Flat-topped smile 0.15 × 0.065 of the frame, 0.29 below the face center |

### Light and shadow

The light comes from the upper left. Shading adds depth without dulling the colors:

1. **Shoulders:** radial gradient, lit near the upper left, plus a soft rim light along the top edge. The screen's light spills onto the chest in its color (22%, dimmed with the screen).
2. **Head:** the pods plus the shell, as one layer with a soft drop shadow (blur 0.05, offset 0.04) that falls on the shoulders. Vertical gradient on the shell.
3. **Sheen:** a faint highlight along the top of the rim.
4. **Screen:** the face gradient, dimmed toward the shell only while asleep (`glow`). A light inner shadow along the top edge sets the screen into the shell.
5. **Eyes, mouth, screen marks:** clipped to the screen. Open eyes get a white catchlight.
6. **Glass glare:** a soft highlight at the upper left that slides against the gaze, so the screen reads as curved glass.

### States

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

### Following the pointer

While the mascot is animating, its eyes follow the mouse pointer anywhere on screen. `ScreenAnchor` finds the mascot's place through a click-through `NSView`, and each frame turns the pointer's offset into a gaze: up to ±28° sideways and −16° to +20° vertically, saturating about 420 pt away. The gaze eases toward the target (time constant ≈ 0.14 s), so the eyes glide instead of snapping. The head shifts a little with them while the shoulders stay put, which reads as the head turning.

It follows in `idle`, `listening`, `wink`, `happy` and `done`, and looks ahead while `thinking`, in `alert` and asleep. Paused mascots (the Settings swatches) don't track.

### Settings picker

The Appearance card (`MascotPicker` in `SettingsView.swift`) shows a large live mascot next to a 4 × 2 grid of swatches. Each swatch is the mascot itself in that color, inside a circle. Hovering lifts a swatch, the selected one is ringed in its face color, and the live preview cheers (`happy`) when you pick a new color.

### Menu-bar icon

An 18 pt template image (`StatusMenu.mascot`) shows the bust in outline: the head with a hollow screen, two eyes, a smile and the shoulders. macOS colors it for the menu bar. It is tinted green while working and red while learning, and faded while paused.
