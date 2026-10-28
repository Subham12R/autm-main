# Brand: the cloud

<img src="brand/banner.png" width="900" alt="The Autm banner: the notch with the cloud in its wing, the name and tagline, and the cloud in each of its moods along the bottom">

## Autm is a cloud (since 2026-10-28)

<img src="brand/cloud-states.png" width="900" alt="The cloud idle, listening, thinking, happy, winking, alert and asleep">

A puffy cloud, blue at the top left through lavender to pink at the bottom right, with a glossy sheen, soft shade
underneath and two big white eyes with black pupils. One shape and one palette everywhere: the notch, Home,
onboarding, Settings, the menu bar, Autm's cursor and the app icon. There is no palette or mascot picker.

- **Geometry and colors**: `AUTM/Agents/Cloud.swift` (five puffs over a flat-bottomed body, eyes, gradient stops).
  `scripts/brand.py` holds the same numbers; change one, change the other.
- **Drawing**: `BlobView` → `CloudPainter` (SwiftUI `Canvas`): shadow, gradient body, sheen and shade clipped to the
  outline, a glint, then the eyes. No shader, so it renders the same in `ImageRenderer` snapshots and costs little at
  notch size (12 fps at rest, 30 while moving).
- **Moods** (`BlobPoses`, morphed with a slight overshoot): idle blinks, breathes and follows your pointer with its
  pupils; listening swells with your voice; speaking pulses; thinking looks up and to the side while its puffs churn;
  wink; happy and done close into ^ ^ and hop; alert turns rose and shivers; asleep shuts its eyes, dims and lets a
  small z drift up. Reduce Motion keeps the expressions and drops the bounce.
- **Menu bar**: the cloud's silhouette as a template image with its eyes cut out; green while working, eyes shut and
  dimmed while paused.
- **Cursor**: the arrow in the cloud's gradient with a lavender ring.

## App icon, logo and banner

<img src="brand/autm-app-icon.png" width="220" alt="Autm app icon: the cloud on a deep indigo tile"> <img src="brand/autm-logo.png" width="220" alt="Autm logo">

- **App icon** (`AUTM/Assets.xcassets/AppIcon.appiconset`): the cloud, looking at you, on a deep indigo squircle
  glowing lavender behind it (the 824/1024 grid), with a hairline of light on its edge and a soft drop shadow.
- **Logo** (`docs/brand/autm-logo.png`): the same art on a rounded square, without the shadow.
- **Banner** (`docs/brand/banner.png`): the notch with an equalizer in one wing and the listening cloud in the other,
  *Autm* and *Automate your workflow from your notch!* (Inter, vendored in `scripts/brand-fonts/` under the SIL Open
  Font License), and the cloud's moods along the bottom.

### Regenerating

```sh
uv run --with pillow --with numpy python scripts/brand.py      # icon set, logo, banner, state sheet
# the live cloud in every state, at every size the app uses (debug build):
build/dd/Build/Products/Debug/autm-main.app/Contents/MacOS/autm-main -AUTMMascotSnapshot "$PWD/build/mascot"
```

## Earlier

The orb (2026-10-06, a Metal shader with eight palettes) and the robot head (2026-10-10, a port of robot-heads) were
retired for the cloud; before them, a graphite head with a screen for a face. Their code is in git history.
