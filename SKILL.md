---
name: design-lint
description: Measurable design lint for websites, an "ESLint for design". Each project's design canon (font sizes per viewport, families, colour palette, a single grid edge, section padding rhythm, the kicker→title→lead→CTA header system, contrast) lives in a design-tokens.json; the script renders real pages with Playwright and flags everything that strays from it. Use it as a gate BEFORE every deploy, after touching typography/colour/spacing, to clean up no-code exports (Webflow, Framer) full of one-off sizes and colours, and to bootstrap the canon of an existing site with `init`.
---

# design-lint

Lighthouse scores performance and design audits give opinions; this **passes or fails** against an explicit canon. A no-code export can declare 75 font sizes and 247 colours: you don't fix that by reading the CSS, you **measure what is rendered** and close the door on everything outside the canon.

Script: `scripts/design-lint.py` (needs `pip install playwright pillow && python -m playwright install chromium`).

## 1. Bootstrap the canon (`init`)

```bash
python3 scripts/design-lint.py init https://example.com --pages /,/services,/contact --out design-tokens.json
```

Writes the DOMINANT values (sizes covering 97 % of text, colours covering 95 %, the two most common edges and three most common paddings). That file is an inventory, not the canon. The design work is to **prune it with the user** down to a few values (≈6 sizes, ≈8 colours, 1 edge, 2–3 paddings). Everything removed becomes a detectable defect. See `examples/design-tokens.example.json`.

## 2. Check the canon

```bash
python3 scripts/design-lint.py https://example.com --tokens design-tokens.json --out design-lint
python3 scripts/design-lint.py http://localhost:4321 --tokens design-tokens.json --fast      # local build, 6 pages, desktop
python3 scripts/design-lint.py https://example.com --tokens design-tokens.json --contrast    # + per-pixel contrast (slow)
```

- Output: console + `design-lint/lint.md` (grouped by rule and value, with samples and pages) + `lint.json`.
- Exit code 1 on **errors** (`--fail-on warn` to be strict, `never` to only report). Pages that fail to load or return HTTP ≥ 400 count as errors, so a broken build never passes the gate.

## 3. Rules (severity configurable in `severity`)

| Rule | Checks | Default |
|---|---|---|
| `family` | font family not in `typography.families` | error |
| `minFont` | text smaller than `typography.min` (10 px) | error |
| `fontSize` | size not in `typography.sizes[viewport]` (or `byTag`) ± tolerance | warn |
| `color` | text colour not in `colors.palette` (± RGB tolerance) or alpha < `minAlpha` | warn |
| `grid` | first text of each section off `grid.edges[viewport]` (centred allowed if `allowCentered`) | error |
| `rhythm` | section top padding not in `rhythm.top[viewport]` | warn |
| `header` | headers (`header.selector`): kicker→title→lead→CTA order, alignment, a single CTA, `header.gaps` | error |
| `button` | buttons not matching `buttons.allowed` selectors | warn |
| `contrast` | with `--contrast`: text vs sampled real background (worst quartile) < 4.5:1 (3:1 large) | error |

Viewport-keyed dicts (`sizes`, `edges`, `top`, `gaps`) accept any width: the largest key ≤ viewport is used. `grid.innerContainers` is a regex of wrapper class names whose padding is added to the section's own (default `container|wrapper|wrap|inner|content|padding`).

## 4. Use it as a loop

Success criterion: **0 errors** (and warnings under an agreed threshold). Stop condition: max. 4 iterations or the user's call.
1. Run the lint → read `lint.md` top to bottom (errors first).
2. Fix **by rule, not by page**: an off-canon size is usually one theme class; map it to a role (kicker, title, body, label) and fix it once in the CSS.
3. If a value shows up many times and is correct, the canon is wrong: add it to the tokens **with a name** (`"accent": "#6B6580"`), never silence it.
4. Re-run. Report before/after numbers.

## 5. Deploy gate

Build, serve the build locally, run the lint, deploy only if it exits 0:

```bash
npm run build && (npx serve dist -l 4321 & echo $! > .serve.pid) && sleep 2
python3 scripts/design-lint.py http://localhost:4321 --tokens design-tokens.json --fast; ok=$?
kill $(cat .serve.pid); [ $ok -eq 0 ] && npx netlify deploy --prod --dir=dist
```

## 6. What the lint does NOT see

Composition, visual hierarchy between sections, photo quality, generic copy. The lint guarantees that what was decided doesn't break; it doesn't decide. Pair it with a visual review on screenshots.

## 7. Lessons learned
- A more specific rule from an earlier CSS layer wins silently: after introducing a new system, **measure the gaps**, don't trust the declaration.
- Theme classes like `light`, `white`, `is-white` usually mean "on a dark background": never force a colour without looking at the context.
- Match attributes, not strings: attribute order in HTML isn't stable.
- `text-shadow` doesn't fix contrast: darken the overlay.
