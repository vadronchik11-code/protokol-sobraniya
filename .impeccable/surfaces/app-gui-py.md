---
version: 1
slug: "app-gui-py"
primary_target: "app/gui.py"
related_targets: []
---

## Scope
Operate surface: the whole desktop app (Запись, История, Настройки, dialogs). Windows, PySide6.

## Direction contract
THESIS: The two channels of a meeting are two lines of a transit diagram; the app shows a live service map of the call instead of a form with meters. Refuses the grey tkinter/Fluent-clone shell.
OWN-WORLD: Midnight-blue enamel ground (#0B1530 family), porcelain-white labels and ticks, four line inks only: scarlet (Ведущий), cobalt (Собеседники), amber (delayed/warning), green (ok/final). Bahnschrift for labels and numerals, Segoe UI Variable for transcript text. 45/90-degree geometry, interchange circles, 8-px cell grid.
STORY: The host sees at a glance that both lines are running, hears nothing missing, and reads the live transcript at full size; a silent line turns amber at once.
FIRST VIEWPORT: Left nav rail with three stations (Запись, История, Настройки). Top: source chips, big interchange-circle record button, stop, timer, status. Under it a two-track line diagram (scarlet/cobalt) whose stroke width follows level, minute stations scroll by. Rest: the editable transcript, speaker prefixes coloured by their line.
FORM: wayfinding-cartography-signage-midnight-transit-diagram, challenger (competitive verdict, chosen by user), seed:73dc093678efe6d4
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance

## Unresolved
Dark-only theme (no light variant) for now.
