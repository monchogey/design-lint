# design-lint

**An ESLint for design.** Write your site's design canon once (font sizes per viewport, families, palette, grid edge, section rhythm, header system, contrast) in a `design-tokens.json`. design-lint renders the real pages with Playwright and fails the build when what is *rendered* strays from it.

Lighthouse measures performance. Design audits give opinions. design-lint **passes or fails**, so it can sit in front of every deploy.

```
Grid edge · 1 ERROR
  ×  1  edge at x=71 (canon [64])               section.oops.shift «Contact»
Font sizes off canon · 1 warning
  ×  1  H2 at 37px (off canon)                  . «Contact»
Colours off palette · 1 warning
  ×  1  color #7A7A7A off palette               P. «Write to us.»
```

## Why

No-code exports and long-lived sites drift: one we cleaned up declared 75 font sizes, 247 colours and 192 paddings. Reading the CSS doesn't fix that. Measuring what the browser actually renders, against a short explicit canon, does.

## Install

```bash
pip install playwright pillow
python -m playwright install chromium
```

As a Claude Code skill: copy this folder to `~/.claude/skills/design-lint/` (the `SKILL.md` tells the agent how to use it).

## Use

```bash
# 1. Inventory an existing site, then prune the result down to your canon
python3 scripts/design-lint.py init https://example.com --pages /,/about --out design-tokens.json

# 2. Lint (exit code 1 on errors: use it as a deploy gate)
python3 scripts/design-lint.py http://localhost:4321 --tokens design-tokens.json
python3 scripts/design-lint.py https://example.com --tokens design-tokens.json --contrast
```

Pages that fail to load or return HTTP ≥ 400 count as errors, so a broken build never passes.

Try it on the bundled demo:

```bash
cd examples && python3 -m http.server 18765 &
python3 scripts/design-lint.py http://127.0.0.1:18765 --pages /demo.html --viewports 1440 --tokens examples/design-tokens.example.json
```

Rules, token format and the deploy-gate recipe are documented in [SKILL.md](SKILL.md).

## License

MIT © Desenlace
