# Pingdesk: Brand & Visual Identity

- **Name (working):** Pingdesk (`NAME`, `SLUG`, `SLOGAN` in `pingdesk/__init__.py` for single-place rename).
- **Slogan:** **"One inbox for your agents."**
- **Mood:** A calm **sorting office on paper, light first** — warm manila desk ground, crisp cardstock panels, pencil-ruled hairlines, typewriter ink, and rubber-stamp claret. Built to scan in three seconds without alarm fatigue.

## Palette (light default, dark optional)

Distinct from every sibling app (no Idlebeat/Hostdeck lime or olive on near-black, no PingBuddy/Printify tangerine, Hourloft coral, SmartMail/Pingset teal, WebYard blue, Hookmill lemon, Plugway oxblood, Refgrove forest, or Tradeloft/Daytrail gold).

| Token | Role | Light (default) | Dark | Measured contrast (on ground / panel / raised) |
|---|---|---|---|---|
| `--ground` | Manila desk canvas | `#F4F0E7` | `#171614` | — |
| `--panel` | Cardstock panel / bar | `#FCFBF8` | `#201E1B` | — |
| `--raised` | Active tab / drawer / input | `#EAE3D5` | `#2A2723` | — |
| `--hover` | Row hover | `#E2D9C6` | `#332F2A` | — |
| `--line` | Ruled hairline | `#D5CCB9` | `#38342E` | — |
| `--line-2` | Strong border / focus | `#A89E8A` | `#575148` | — |
| `--text` | Primary ink | `#1C1A17` | `#F1ECE2` | Light 15.3 / 16.8 / 13.6 · Dark 15.4 / 14.1 / 12.6 |
| `--muted` | Secondary ink / times | `#57524A` | `#ABA396` | Light 6.8 / 7.5 / 6.1 · Dark 7.2 / 6.7 / 6.0 |
| `--faint` | Placeholders / hints | `#6B655B` | `#968E82` | Light 5.1 / 5.6 / 4.5 · Dark 5.6 / 5.1 / 4.6 |
| `--accent` | Stamp claret (brand / primary) | `#7A2E4D` | `#DE84A8` | Light 7.9 / 8.7 / 7.1 · Dark 6.9 / 6.3 / 5.6 |
| `--accent-ink` | Text on `--accent` fill | `#FFFFFF` | `#1F0D15` | Light 9.0:1 · Dark 7.1:1 |
| `--ok` | Resolved / delivered / connected | `#1B6644` | `#58C490` | Light 6.1 / 6.7 / 5.4 · Dark 8.4 / 7.7 / 6.9 |
| `--claimed` | Claimed / in-flight lease | `#28527A` | `#7FA9D6` | Light 7.2 / 7.9 / 6.4 · Dark 7.4 / 6.8 / 6.1 |
| `--warn` | `Needs you` / expiring lease | `#8A5208` | `#E6AA4C` | Light 5.6 / 6.2 / 5.0 · Dark 8.8 / 8.1 / 7.2 |
| `--bad` | Urgent / rejected / failed | `#B3261E` | `#EF756D` | Light 5.8 / 6.3 / 5.1 · Dark 6.4 / 5.9 / 5.3 |

Every text and status token clears WCAG AA (**≥ 4.5:1**) on ground, panel, and raised in both themes.

## Typography (free licences, bundled)

- **UI:** **IBM Plex Sans** (400, 500, 600, 700; SIL OFL-1.1 from `github.com/google/fonts` `ofl/`), bundled as `.woff2` in `pingdesk/web/app/vendor/fonts/` with its licence file; includes rupee sign (`₹`) and tabular figures (`font-variant-numeric: tabular-nums`). Fallback `system-ui, sans-serif`.
- **Data / code:** **IBM Plex Mono** (400, 500; SIL OFL-1.1), bundled as `.woff2` for `kind`, `object`, `lease_id`, timestamps, keys, and `fetch` JSON.
- Flat cardstock panels, `6 px` radius (`4 px` on pills), `1 px` pencil-ruled hairlines, no drop-shadow glows.

## Icon

A crisp **sorting tray** in typewriter ink `#1C1A17` on a `#F4F0E7` rounded square with a **stamp-claret `#7A2E4D` folded dispatch slip** dropping neatly into the tray. Two shapes, readable at 16 px and 24 px. Generated at every size from one `brand/icon.svg`.

## Avoid

- No dark-first default; light paper is primary, dark is the secondary toggle.
- No gradients, glows, glass/blur cards, pulsing dots, or coloured category bars beside headings.
- No lime/olive on black, no purple-to-cyan "AI" look, no sidebar-of-everything, and no comparisons to commercial products.
