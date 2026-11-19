---
name: Протокол собрания
description: A midnight-blue enamel transit diagram for a call recorder, where the host's and the other participants' audio are two lines on a live service map.
colors:
  ink-rail: "#070E24"
  ink-canvas: "#0B1533"
  ink-panel: "#101C42"
  ink-raised: "#172857"
  rule: "#22356C"
  rule-soft: "#182853"
  porcelain: "#EEF2FA"
  porcelain-muted: "#9DAAD0"
  porcelain-dim: "#7685B3"
  scarlet: "#FF5A4F"
  scarlet-deep: "#C93A31"
  cobalt: "#5B93FF"
  amber: "#FFB830"
  green: "#34D17F"
  banner-warn-ground: "#2A2310"
  banner-warn-edge: "#6B5416"
  banner-bad-ground: "#2E1315"
  banner-bad-edge: "#7A2B2B"
typography:
  display:
    fontFamily: "Bahnschrift, Segoe UI, sans-serif"
    fontSize: "24pt"
    fontWeight: 500
    letterSpacing: "0.5px"
  headline:
    fontFamily: "Bahnschrift, Segoe UI, sans-serif"
    fontSize: "20pt"
    fontWeight: 600
    letterSpacing: "-0.2px"
  title:
    fontFamily: "Bahnschrift, Segoe UI, sans-serif"
    fontSize: "13.5pt"
    fontWeight: 600
  body:
    fontFamily: "Bahnschrift, Segoe UI, sans-serif"
    fontSize: "10.5pt"
    fontWeight: 400
  transcript:
    fontFamily: "Segoe UI Variable Text, Segoe UI, sans-serif"
    fontSize: "12pt"
    fontWeight: 400
  hint:
    fontFamily: "Segoe UI Variable Text, Segoe UI, sans-serif"
    fontSize: "10pt"
    fontWeight: 400
  label:
    fontFamily: "Bahnschrift, Segoe UI, sans-serif"
    fontSize: "9.5pt"
    fontWeight: 400
rounded:
  sm: "4px"
  md: "6px"
  lg: "8px"
  pill: "12px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "16px"
  lg: "24px"
  xl: "32px"
components:
  button-default:
    backgroundColor: "{colors.ink-panel}"
    textColor: "{colors.porcelain}"
    rounded: "{rounded.sm}"
    padding: "8px 16px"
  button-default-hover:
    backgroundColor: "{colors.ink-raised}"
  button-primary:
    backgroundColor: "{colors.porcelain}"
    textColor: "{colors.ink-rail}"
    rounded: "{rounded.sm}"
    padding: "10px 20px"
  button-quiet:
    backgroundColor: "transparent"
    textColor: "{colors.porcelain-muted}"
    rounded: "{rounded.sm}"
    padding: "6px 10px"
  input-field:
    backgroundColor: "{colors.ink-rail}"
    textColor: "{colors.porcelain}"
    rounded: "{rounded.sm}"
    padding: "8px 12px"
  transcript-sheet:
    backgroundColor: "{colors.ink-panel}"
    textColor: "{colors.porcelain}"
    rounded: "{rounded.sm}"
    padding: "20px 28px"
  source-chip:
    backgroundColor: "{colors.ink-panel}"
    textColor: "{colors.porcelain}"
    rounded: "{rounded.sm}"
    height: "32px"
  record-button:
    backgroundColor: "{colors.ink-canvas}"
    textColor: "{colors.porcelain}"
    height: "64px"
    width: "250px"
  nav-rail:
    backgroundColor: "{colors.ink-rail}"
    textColor: "{colors.porcelain-muted}"
    width: "168px"
---

# Design System: Протокол собрания

## Overview

**Creative North Star: "The Service Map"**

The two audio channels of a meeting are two lines of a night-time transit diagram. The host's microphone runs as a scarlet line, everyone else as a cobalt one, over a midnight-blue enamel ground, with porcelain-white labels and ticks. The recording screen is a live service map of the call, not a form with meters: the line is laid from the start of the recording up to "now", its stroke swells with level, and a station appears every minute. A silent line turns amber at once, and the app says so in words as well as colour.

The system is dark, calm and dense with information, built for a window that stays open beside a video call. The transcript is the product and gets the space; chrome is enamel-flat, hairline-ruled and quiet. Colour is a signal system, not decoration: four line inks carry all meaning and nothing else on screen is coloured. Geometry is built from round-capped strokes, rings, discs and small corner radii; surfaces are flat.

The world rejects the grey tkinter shell and the generic Fluent-clone dark theme. It is native Windows PySide6: tokens live in `app/ui/theme.py` as hex constants plus QSS, and the signature elements are custom-painted in `app/ui/widgets.py`.

**Key Characteristics:**
- Midnight-blue ground scale (five steps) with porcelain text tinted toward the ground, never neutral grey.
- Four line inks only: scarlet, cobalt, amber, green. Each has one fixed meaning.
- Interchange circle (ring around a disc) is the one recurring signature: active nav station, record button, "now" station, chosen device.
- Bahnschrift (DIN-style wayfinding sans) for all chrome and numerals; Segoe UI Variable Text for transcript and long hints.
- Flat tonal layering, no shadows; hairline rules separate regions.
- Dark theme only (see Known gaps).

## Colors

A deep midnight-blue enamel ground, porcelain white for text, and four saturated line inks used strictly as signals.

### Primary
- **Scarlet Line** (#FF5A4F): the host's channel (Ведущий): its line, tag dot, swell, transcript name prefix, record/stop core. Also the failure state (error banner, bad labels, dead footer dot). Scarlet therefore reads as "host" or "failed"; never as decoration.
- **Cobalt Line** (#5B93FF): the other participants' channel (Собеседники): line, tag dot, swell, name prefixes. Also the keyboard focus ring, input focus border and text selection.

### Secondary
- **Amber Delay** (#FFB830): delayed or needs-a-look: a silent channel (its line turns amber and dashed), a source chip with no device chosen, warning banners, "warn" state labels.
- **Green Service** (#34D17F): running, ready, finished: status text, progress chunk, "on" toggle, ready footer dot, final-pass-exists marks.

### Tertiary
- **Scarlet Deep** (#C93A31): defined in the theme as a darker scarlet; no shipped surface uses it yet (not canonized as a rule).

### Neutral
- **Rail Black-Blue** (#070E24): deepest ground: nav rail, window title bar, input fields, list wells, primary-button text.
- **Canvas Midnight** (#0B1533): the main canvas, dialogs, record ring fill, minute-station fill.
- **Panel Blue** (#101C42): raised sheets: transcript, tables, source chips, menus, default buttons.
- **Raised Blue** (#172857): hover and selection fills, tooltips, disabled primary fill.
- **Rule** (#22356C): hairlines, scrollbar handles, dotted unrecorded route, default borders.
- **Rule Soft** (#182853): row separators inside tables, progress track, disabled borders.
- **Porcelain** (#EEF2FA): primary text, ticks, interchange rings, primary button fill.
- **Porcelain Muted** (#9DAAD0): secondary text, header cells, inactive nav labels (7+:1 on canvas).
- **Porcelain Dim** (#7685B3): tertiary text, timestamps, hover borders, disabled text (4.7:1 on canvas).
- **Banner grounds** (#2A2310 with #6B5416 edge for warn; #2E1315 with #7A2B2B edge for failure): the only tinted fills, a dark wash of amber or scarlet behind inline notices.

### Named Rules
**The Four Inks Rule.** Scarlet, cobalt, amber and green are the only hues on screen. Each carries one meaning (host, others, delayed, ok), and nothing else is coloured. A new feature gets a word or a porcelain mark, never a fifth ink.

**The Never Colour Alone Rule.** State is always a mark plus a word ("слышно", "есть", "не выбран"). Colour reinforces; it never stands alone.

**The Tinted Porcelain Rule.** Text is porcelain white tinted toward the blue ground (#EEF2FA, #9DAAD0, #7685B3). Pure white (#FFFFFF) appears only as the primary button's hover state.

## Typography

**Display / UI Font:** Bahnschrift (falls back to Segoe UI)
**Text Font:** Segoe UI Variable Text (falls back to Segoe UI)

**Character:** Bahnschrift is a DIN-family wayfinding sans: compact, engineered, signage-like, set in semibold for station names and labels. Segoe UI Variable Text takes over wherever the person reads or edits prose (transcript, hints), where signage proportions would tire the eye. Sizes are in points because the app is native Windows and follows system DPI scaling.

### Hierarchy
- **Display** (500, 24pt, +0.5px tracking): the recording timer only.
- **Headline** (600, 20pt, -0.2px tracking): screen titles (Запись, История, Настройки).
- **Title** (600, 13.5pt): section headings in side panels and settings (H2); 11pt semibold for sub-sections (H3).
- **Body** (400, 10.5pt, Bahnschrift): default UI text, buttons (weight 500), table cells, list rows.
- **Transcript** (400, 12pt, Segoe UI Variable Text, 20px/28px sheet padding): the live, editable protocol; speaker prefixes in DemiBold in the channel's ink, timestamps in Porcelain Dim Bahnschrift, live draft in italic.
- **Hint** (400, 10pt, Segoe UI Variable Text, Porcelain Muted): explanatory paragraphs.
- **Label** (400 to 600, 9 to 11.5pt, Bahnschrift): diagram channel names (11.5 semibold), readouts (9.5), minute stations (8.5 Porcelain Dim), nav stations (11.5, semibold when active), footer status (9.5).

### Named Rules
**The Signage Voice Rule.** Chrome, numerals and station names are Bahnschrift; prose people read or type is Segoe UI Variable Text. Do not set transcript text in Bahnschrift or labels in the text face.

## Layout

An 8-px cell grid. Window minimum 1080 by 660. A fixed left nav rail (168px at default; a 72px compact variant exists in code but is not wired to any breakpoint) holds three stations on one vertical line; the rest is a page with 32px side margins (28px top, 24 to 32px bottom) and 16px base vertical rhythm; side-by-side groups use 8, 10 or 12px gaps; dialogs use 24px margins and 12px spacing.

Recording screen, top to bottom: title with source chips and a quiet "Источники" button; the control row (record button, timer, status; 12 to 16px gaps); the two-track line diagram (54px rows, 176px label column, 4px per second of history); then the transcript sheet filling all remaining height. History is a table (left) plus a fixed 336px detail panel (right) with a 1px vertical rule between. Settings is a scrolling page of sections divided by 1px rules.

The transcript gets the leftover space; nothing outranks it for width or height.

## Elevation & Depth

Flat, tonal layering. Depth comes from the ground scale: rail (#070E24) and wells (inputs, lists) are the deepest, canvas (#0B1533) is the base, panels and sheets (#101C42) sit one step up, hover and selection (#172857) one more. Regions are separated by 1px hairlines (Rule, Rule Soft), not shadows. There is no box-shadow vocabulary, no blur, no glow. The only "lift" is the faint porcelain halo (8% alpha, 5px) around the record ring on hover.

### Named Rules
**The Flat Enamel Rule.** Surfaces are flat at rest and flat on hover; hover is a step up the ground scale or a border shift to Porcelain Dim, never a shadow.

## Shapes

Small, quiet corners with strokes doing the geometric work. Controls, panels, inputs, banners and chips use 4px radius; list and nav hover bands use 6 to 8px; the toggle is a full pill (12px); scrollbar handles and progress use 2 to 4px. The signature forms are circles: rings (porcelain, 2.2 to 3.2px stroke), filled discs and round-capped line strokes (3 to 3.5px). Icons are drawn in code in a 24-unit box at 1.8 stroke with round caps and joins, never glyph characters. Borders are 1px (1.5px for focus rings).

## Components

### Buttons
- **Shape:** 4px radius, 1px border, 500 weight.
- **Default:** Panel Blue fill, Rule border, 8px 16px padding. Hover: Raised Blue fill with Porcelain Dim border. Pressed: Rail fill. Focus: Cobalt border. Disabled: Porcelain Dim text on canvas fill.
- **Primary:** porcelain fill (#EEF2FA), Rail Black-Blue text, 600 weight, 10px 20px padding; hover #FFFFFF, pressed #C9D2EA; disabled Raised Blue fill with dim text. One per region.
- **Quiet:** transparent, Porcelain Muted text, 6px 10px; hover fills Panel Blue and text goes porcelain.
- **Icon buttons:** a drawn icon at the left edge (22px) with the label after it; left padding grows to fit.

### Record button (signature)
A 64px-tall custom control: a 26px-radius interchange ring in porcelain (3.2px stroke) on canvas fill; core is a 14px scarlet disc when idle and an 18px rounded scarlet square while recording, draining or stopping; label in Bahnschrift 12.5pt semibold. Hover adds an 8% porcelain halo. Keyboard focus draws a 1.5px cobalt outline. It is one control for start and stop.

### Navigation rail
Three stations on a single vertical Rule line (3px). The brand mark at top is a scarlet and a cobalt line meeting at a porcelain interchange ring. The active station is a porcelain ring with a filled disc and Rail-coloured core, with a faint porcelain band (7% alpha, 8px radius) behind its label; inactive stations are hollow rings in Porcelain Dim; hover is a 4% band and Muted ring. A footer shows model status as a dot (green, amber, scarlet, or dim) plus a Muted 9.5pt sentence. Keyboard focus draws a cobalt outline around the current station.

### Line diagram (signature)
Two 54px tracks, one per channel. Left column: channel name (semibold), a readout word (green "слышно" while audible), and a tag dot in the line's ink. Route: dotted Rule line before or without recording; a solid 3px line in the channel's ink once recording starts, laid from start to "now" over 700ms. Level is a swell drawn around the line at 42% alpha of the ink, 1.5 to 24px half-height. Minute stations are 4px porcelain-ringed discs with "N мин" labels under the last track; the "now" station is a 7px porcelain ring with an ink core while live. A silent channel switches to amber and a dashed stroke.

### Source chips
32px high, Panel Blue, Rule 1px border, 4px radius: an ink dot, a Muted label (микрофон, системный звук) and the device name in porcelain semibold, elided with the full name in a tooltip. With no device chosen the border, dot and text go amber and read "не выбран".

### Inputs / Fields
Rail Black-Blue fill, Rule 1px border, 4px radius, 8px 12px padding (combo 7px 12px, min height 20px). Hover: border Porcelain Dim. Focus: Cobalt border. Selection: cobalt background with rail text. Disabled: dim text. Combo chevron is drawn 1.8px round-cap.

### Lists, tables and device rows
Wells are Rail fill with Rule border. Device rows (40px) carry a station mark on the left: a hollow dim ring when not chosen; when chosen, a disc in the channel's ink with a porcelain ring and Rail core, plus a 16% ink wash behind the row. Tables use Panel Blue, 1px Rule Soft row separators, Muted 500-weight headers, and Raised Blue selection. Status cells pair a 4px dot (green ok, amber warn, hollow dim for none) with a word.

### Toggle
44 by 24 pill, Rail fill off and green on, 1.5px Rule border (Cobalt on focus), 16px knob animated 160ms OutCubic.

### Banners
Inline notice with 4px radius, 14px by 10px padding, a drawn warning icon: amber banners are #2A2310 with #6B5416 edge; failure banners #2E1315 with #7A2B2B edge. Text stays porcelain.

### Progress
A 4px line, Rule Soft track with a green chunk: a line being laid.

### Motion
Calm during a call. The one authored moment is the 700ms OutExpo laying of the line at record start; the toggle knob (160ms OutCubic) and the level swell (poll every 200ms) are the only other movement. No decorative animation.

## Do's and Don'ts

### Do:
- **Do** use only the four inks (scarlet #FF5A4F, cobalt #5B93FF, amber #FFB830, green #34D17F) for colour, each with its fixed meaning.
- **Do** pair every state with a mark and a word; keep the silent-channel amber-and-dashed treatment loud.
- **Do** put new stations, markers and selections in the interchange vocabulary: ring plus disc, round-capped strokes.
- **Do** draw icons in code at 1.8 stroke with round caps; keep them one weight.
- **Do** build depth by stepping the ground scale (rail, canvas, panel, raised) and by 1px hairlines.
- **Do** give the transcript the leftover space and keep it in Segoe UI Variable Text.
- **Do** use Bahnschrift for chrome and numerals, in points so Windows DPI scaling applies.

### Don't:
- **Don't** introduce a fifth hue or tint a surface with scarlet, cobalt, amber or green except the two banner washes.
- **Don't** use drop shadows, glows or glass blur; hover is a ground-scale step or a border shift.
- **Don't** use glyph characters or emoji as icons.
- **Don't** let the primary button's porcelain fill appear more than once per region.
- **Don't** rely on colour alone for state.
- **Don't** add motion beyond the line-laying, toggle and level swell; no loops, pulses or decorative animation during a call.
- **Don't** drift to the grey tkinter or generic Fluent-clone look: no neutral greys, no pure-black ground.

## Known gaps

These are open at the finish-review ship verdict and are recorded as the build carries them, not as rules.

- **Geometry and transit device are absent from История and Настройки.** The contract promised 45/90-degree geometry and a transit device throughout; today only the rail, the Запись line diagram and the device-row station marks carry it. History and Settings are a table, panels and form rows with no diagonal or line device. This is a review ceiling note, left open.
- **Dark theme only.** No light variant exists; whether to add one is an open decision from the direction contract.
- **Spacing is not strictly 8-px.** The theme docstring says 8-px cells, but gaps of 10, 12, 14 and 28px and paddings of 6, 7, 11px appear. The grid is a tendency, not an enforced rule.
- **Tokens not fully centralised.** Banner colours, #14234D table-row hover, #FFFFFF and #C9D2EA primary hover/pressed are literals inside QSS, and the banner label sets a literal porcelain inline; `SCARLET_DEEP` is unused; the 72px compact rail is not wired to any breakpoint.
