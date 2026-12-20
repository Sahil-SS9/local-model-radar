# Model Radar console: rethink and moves (round 2)

Sahil's verdict on round 1 (18/12/26): picked option 4 (A's leaderboard with B's machine panels on top),
but "really don't like the design": looks AI sloppy, endless scrolling instead of compact, tab-based and
sectioned, no improvements to themes, backgrounds, shaders, typography, animation or card design, and
"no visibility of these relevant recipes/finetunes except for a worth testing/watching list".

## What was wrong with round 1 (forensic)
- One long page per design: 2,400 px tall at 1440 wide. Nothing fitted a screen.
- Equal-weight cards in a grid, no focal object, no depth, flat ground (cream or navy, no texture).
- System font only; one radius; no styled scrollbars, selection or focus.
- 241 model uploads and 38 recipes were in the data, but only 4 + 27 were shown.
- Motion: none beyond hover tooltips.

## Jobs, in order of frequency
1. Monday read (3 min): did anything new beat what runs on each machine?
2. Dig into one model or family: every variant, recipe and score behind a verdict.
3. Check the evidence: which leaderboards agree, what is one-source only.
4. Team view: best local option for each lead's work.
5. Trust check: are the sources healthy, what rules decided this.

## Places (sidebar, plain words)
Overview · Leaderboard (Chart, Table) · Variants & recipes (Variants, Recipes, Engines) · Watchlist ·
Teams · Sources & rules. Every page fits 1440x900 without page scroll; long lists scroll inside their card.

## Layers
Command palette (Ctrl+K) · model peek drawer · compare tray (up to 4) · settings drawer (look, light/dark,
motion) · toasts with undo · route progress bar · gliding nav and tab markers.

## Measured anchors (research/anchors, captured 18/12 at 1440x900)
| Anchor | Type (measured) | Ground / ink | Moves taken |
|---|---|---|---|
| Artificial Analysis home + leaderboard | Victor Serif display 30-80px; Suisse Intl 11-16px; tables 13px (1,566 nodes at 13/400) | white, black ink, plum rgb(67,0,59) + amber rgb(251,191,36) accents | serif display over grotesk UI; dense 13px tables; chart card = tab pills + title + method caption + "N of M models" pill |
| Epoch AI benchmarking hub | Messina Sans 14-18px, h1 44px/600/-0.8px | white, ink rgb(7,23,26), mint CTA | KPI card = big numeral + baseline caption + "Go to ..." action; scatter with direct labels coloured by an encoding picked in a "Colour by" control |
| OpenRouter rankings | Plus Jakarta 14px/450; geistMono numerals | ink #03080a, grape #7624f4, foil gradient | rankings sub-navigation rail; hatched bar for the unfinished period; scale toggle on charts |
| Linear | Inter Variable 13px, weights 510/590 | #08090a ground, #f7f8f8 text, #8a8f98 muted | custom weights, 13px UI, header blur 20px, near-black ground |
Not captured as motion (stills only): these are product pages, not scroll scenes; motion is specified below.

## Moves (each a build requirement)
1. Display face for titles and hero numbers, a UI grotesk, and a mono for every figure (AA, OpenRouter).
2. Six type sizes at most: 11, 12.5, 14, 18, 28, 44 (AA uses 11-16 for UI).
3. Tables at 13-14px, tabular numerals, right-aligned figures (AA).
4. Every chart card: title, one-line method caption, "N of M" count, controls top right (AA, OpenRouter).
5. Points labelled directly in their series colour; colour encoding chosen by the user (Epoch).
6. KPI = big numeral + one-line meaning + where to go next (Epoch).
7. The unfinished day is hatched, never shown as a full day (OpenRouter).
8. Sub-pages nest in the sidebar under their section (OpenRouter rankings rail).
9. Near-black ground, near-white text, one muted grey (Linear), with a live background behind glass.
10. One focal object per page: the radar scope (Overview), the scatter (Leaderboard), the list (others).

## Looks (themes of one app, chosen in Settings, each with dark and light)
- Phosphor (default): a radar instrument. League Gothic caps, Geist UI, JetBrains Mono figures; phosphor
  green on black; dithered charts; scope sweep with afterglow (ported from the React Bits Radar shader).
- Riso: a two-ink print. Instrument Serif, Inter Tight, IBM Plex Mono; fluoro pink and riso blue;
  halftone charts and a drifting halftone screen (technique from dithercn halftone).
- Aurora: frosted glass. Syne, Geist, Geist Mono; violet, cyan and mint; smooth gradient charts; soft
  aurora field (ported from React Bits SoftAurora).

## Forbidden (seen in round 1)
Long single-page scroll · equal tiles with no focal point · system font · flat untextured ground ·
"1 src" text repeated on every bar · default scrollbars · a funnel of centred blobs · emoji icons.
