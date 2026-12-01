#!/usr/bin/env python3
"""
design-lint.py - measurable design lint for websites ("ESLint for design").

Each project's design canon lives in a tokens file (design-tokens.json). The script renders
real pages with Playwright and checks that what is actually SEEN follows the canon: font
sizes and families, text colours, a single grid edge, vertical section rhythm, the section
header system (kicker -> title -> lead -> CTA with fixed gaps) and, optionally, pixel contrast.

Usage
  python3 design-lint.py init <base-url> --out design-tokens.json [--pages /,/blog]
      Inventory of an existing site: writes a tokens file with the dominant values (to prune).
  python3 design-lint.py <base-url> --tokens design-tokens.json [--out dir]
      [--pages a,b] [--viewports 1440,390] [--fast] [--contrast] [--fail-on error|warn|never]
      Checks the canon. Exits 1 on errors (or warnings with --fail-on warn).

Output: console summary + <out>/lint.json + <out>/lint.md. Designed as a deploy gate.
License: MIT.
"""
import argparse, collections, io, json, math, os, re, sys, time

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sys.exit("Missing playwright: pip3 install playwright pillow && python3 -m playwright install chromium")

# ───────────────────────────── in-browser collection ─────────────────────────────
COLLECT_JS = r"""
(cfg) => {
  const vis = e => { const c = getComputedStyle(e); const r = e.getBoundingClientRect();
    return c.display !== 'none' && c.visibility !== 'hidden' && r.width > 0 && r.height > 0 && parseFloat(c.opacity) > 0.05; };
  const skip = cfg.skip.length ? cfg.skip.join(',') : null;
  const inSkip = e => skip && e.closest(skip);
  const box = e => { const r = e.getBoundingClientRect(); return { x: Math.round(r.left), y: Math.round(r.top + scrollY), w: Math.round(r.width), h: Math.round(r.height), bottom: Math.round(r.bottom + scrollY) }; };
  const out = { text: [], sections: [], headers: [] };

  // 1) text: "leaf" elements with their own text
  const TEXT = 'h1,h2,h3,h4,h5,h6,p,a,li,span,label,button,small,strong,b,em,dt,dd,th,td,figcaption,summary,legend';
  for (const e of document.querySelectorAll(TEXT)) {
    if (!vis(e) || inSkip(e)) continue;
    const t = (e.innerText || '').trim(); if (t.length < 2) continue;
    if ([...e.children].some(k => (k.innerText || '').trim().length > 2)) continue;
    const c = getComputedStyle(e);
    out.text.push(Object.assign(box(e), { tag: e.tagName, cls: [...e.classList].slice(0, 4).join('.'), fs: Math.round(parseFloat(c.fontSize) * 10) / 10,
      fw: c.fontWeight, lh: Math.round(parseFloat(c.lineHeight) || 0), color: c.color, fam: c.fontFamily.split(',')[0].replace(/["']/g, '').trim(),
      ta: c.textAlign, txt: t.replace(/\s+/g, ' ').slice(0, 42) }));
  }

  // 2) top-level sections
  const gridSkip = (cfg.gridSkip && cfg.gridSkip.length) ? cfg.gridSkip.join(',') : null;
  const textSkip = (cfg.textSkip && cfg.textSkip.length) ? cfg.textSkip.join(',') : null;
  const all = [...document.querySelectorAll(cfg.sectionSelector)].filter(vis).filter(e => !inSkip(e)).filter(e => !(gridSkip && e.matches(gridSkip)));
  const set = new Set(all);
  const roots = all.filter(e => { let a = e.parentElement; while (a) { if (set.has(a)) return false; a = a.parentElement; } return true; });
  for (const s of roots) {
    const b = box(s); if (b.h < 40) continue;
    const first = [...s.querySelectorAll('h1,h2,h3,p,.paragraph')].find(e => vis(e) && !inSkip(e) && (e.innerText || '').trim().length > 1 && !(textSkip && e.parentElement && e.parentElement.closest(textSkip) && e.parentElement.closest(textSkip) !== s));
    if (!first) continue;
    const fb = box(first); const fc = getComputedStyle(first);
    // real vertical padding: section + chain of inner containers (up to 3 levels)
    let pt = parseFloat(getComputedStyle(s).paddingTop), pb = parseFloat(getComputedStyle(s).paddingBottom), inner = s;
    for (let i = 0; i < 3; i++) { const k = [...inner.children].find(vis); if (!k) break; const kc = getComputedStyle(k);
      if (new RegExp(cfg.innerContainers || 'container|wrapper|wrap|inner|content|padding').test(k.className.toString())) { pt += parseFloat(kc.paddingTop); pb += parseFloat(kc.paddingBottom); inner = k; } else break; }
    out.sections.push({ cls: s.tagName.toLowerCase() + '.' + [...s.classList].slice(0, 3).join('.'), y: b.y, h: b.h, padTop: Math.round(pt), padBottom: Math.round(pb),
      firstX: fb.x, firstOffset: fb.y - b.y, firstTag: first.tagName, firstTa: fc.textAlign, firstTxt: (first.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 36) });
  }

  // 3) system headers
  if (cfg.header && cfg.header.selector) {
    for (const sh of document.querySelectorAll(cfg.header.selector)) {
      if (!vis(sh) || inSkip(sh)) continue;
      const pick = (sel, after) => { for (const e of sh.querySelectorAll(sel)) { if (!vis(e)) continue; if (after && box(e).y < after.y) continue; return e; } return null; };
      const k = pick(cfg.header.kicker); const h = pick(cfg.header.title);
      const lead = h ? pick(cfg.header.lead, box(h)) : null; const ctas = [...sh.querySelectorAll(cfg.header.cta)].filter(vis);
      const leftSel = cfg.header.leftSelector || ''; let isLeft = false; try { isLeft = leftSel ? sh.matches(leftSel) : false; } catch (_) {}
      out.headers.push({ y: box(sh).y, x: box(sh).x, w: box(sh).w, left: isLeft, kick: k ? box(k) : null, title: h ? box(h) : null, lead: lead ? box(lead) : null,
        cta: ctas[0] ? box(ctas[0]) : null, ctas: ctas.length, ta: h ? getComputedStyle(h).textAlign : null,
        label: (k ? (k.tagName === 'IMG' ? 'logo' : (k.innerText || '').trim().slice(0, 24)) : (h ? (h.innerText || '').trim().slice(0, 24) : '?')) });
    }
  }
  // 4) buttons and action links: style signature
  if (cfg.buttons && cfg.buttons.selector) {
    out.buttons = [];
    for (const e of document.querySelectorAll(cfg.buttons.selector)) {
      if (!vis(e) || inSkip(e)) continue;
      const c = getComputedStyle(e); const inner = e.querySelector('.button-text,.button-inner,.minimal-button-text,span,div'); const ic = inner ? getComputedStyle(inner) : c;
      const sig = [c.backgroundColor, c.borderTopWidth + ' ' + c.borderTopColor, c.borderBottomWidth + ' ' + c.borderBottomColor, Math.round(parseFloat(ic.fontSize)), ic.textTransform, ic.fontFamily.split(',')[0].replace(/["']/g, ''), c.borderRadius].join(' | ');
      out.buttons.push({ sig, cls: e.tagName.toLowerCase() + '.' + [...e.classList].slice(0, 3).join('.'), txt: (e.innerText || e.value || '').trim().replace(/\s+/g, ' ').slice(0, 26),
        ok: (cfg.buttons.allowed || []).some(sel => { try { return e.matches(sel); } catch (_) { return false; } }) });
    }
  }
  return out;
}
"""

HIDE_TEXT_CSS = "h1,h2,h3,h4,h5,h6,p,a,li,span,label,button,small,strong,b,em,dt,dd,th,td,figcaption,summary,legend{color:transparent!important;-webkit-text-fill-color:transparent!important;text-shadow:none!important}"

# ───────────────────────────── utilities ─────────────────────────────
def parse_rgb(s):
    m = re.findall(r"[\d.]+", s or "")
    if len(m) < 3: return None, 1.0
    return tuple(int(float(v)) for v in m[:3]), (float(m[3]) if len(m) > 3 else 1.0)

def hex_rgb(h):
    h = h.lstrip("#");
    if len(h) == 3: h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

def rgb_hex(rgb): return "#%02X%02X%02X" % rgb

def lum(rgb):
    def ch(c):
        c = c / 255; return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb; return .2126 * ch(r) + .7152 * ch(g) + .0722 * ch(b)

def contrast(a, b):
    la, lb = lum(a), lum(b); hi, lo = max(la, lb), min(la, lb); return (hi + .05) / (lo + .05)

def by_viewport(d, vp):
    """Pick the value of a viewport-keyed dict: the largest key <= vp, else the smallest."""
    if not isinstance(d, dict): return d
    keys = sorted(int(k) for k in d.keys())
    if not keys: return None
    pick = max([k for k in keys if k <= vp] or [keys[0]])
    return d[str(pick)] if str(pick) in d else d[pick]

def near(v, allowed, tol):
    return any(abs(v - a) <= tol for a in allowed)

# ───────────────────────────── collection ─────────────────────────────
def collect(base, tokens, pages, viewports, want_contrast=False, verbose=True):
    data = {}
    cfg = {"skip": tokens.get("skip", []), "sectionSelector": tokens.get("grid", {}).get("selector", "section, header, footer"),
           "gridSkip": tokens.get("grid", {}).get("skip", []), "textSkip": tokens.get("grid", {}).get("textSkip", ["a", "li", "[class*='card']", "[class*='item']", "[class*='slide']"]),
           "header": tokens.get("header"), "buttons": tokens.get("buttons"), "innerContainers": tokens.get("grid", {}).get("innerContainers")}
    from PIL import Image
    with sync_playwright() as p:
        br = p.chromium.launch()
        for vp in viewports:
            ctx = br.new_context(viewport={"width": vp, "height": 900})
            if tokens.get("init_script"): ctx.add_init_script(tokens["init_script"])
            pg = ctx.new_page()
            for u in pages:
                url = base.rstrip("/") + u + ("&" if "?" in u else "?") + "lint=" + str(int(time.time()))
                try:
                    resp = pg.goto(url, wait_until="networkidle", timeout=60000); pg.wait_for_timeout(500)
                    if resp is not None and resp.status >= 400:
                        if verbose: print(f"  ⚠ {vp} {u}: returned HTTP {resp.status}")
                        continue
                except Exception as e:
                    if verbose: print(f"  ⚠ {vp} {u}: failed to load ({str(e)[:60]})"); continue
                if tokens.get("prepare"):
                    try: pg.evaluate("() => { " + tokens["prepare"] + " }")
                    except Exception as e: print("  ⚠ prepare:", str(e)[:80])
                # gentle scroll to trigger lazy-loading and reveal animations
                H = pg.evaluate("document.documentElement.scrollHeight")
                for yy in range(0, min(H, 20000), 700): pg.evaluate(f"window.scrollTo(0,{yy})"); pg.wait_for_timeout(40)
                pg.evaluate("window.scrollTo(0,0)"); pg.wait_for_timeout(250)
                d = pg.evaluate(COLLECT_JS, cfg)
                d["contrast"] = []
                if want_contrast:
                    pg.add_style_tag(content=HIDE_TEXT_CSS); pg.wait_for_timeout(200)
                    im = Image.open(io.BytesIO(pg.screenshot(full_page=True))).convert("RGB"); W, Hs = im.size
                    thr = tokens.get("contrast", {"normal": 4.5, "large": 3.0})
                    for t in d["text"]:
                        x0, y0 = max(0, t["x"]), max(0, t["y"]); x1, y1 = min(W, t["x"] + t["w"]), min(Hs, t["y"] + t["h"])
                        if x1 - x0 < 10 or y1 - y0 < 6: continue
                        col, alpha = parse_rgb(t["color"])
                        if not col or alpha < 0.05: continue
                        px = list(im.crop((x0, y0, x1, y1)).resize((16, 4)).getdata())
                        rs = sorted(contrast(col, q) for q in px); worst = rs[len(rs) // 4]
                        large = t["fs"] >= 24 or (t["fs"] >= 18.66 and int(t["fw"]) >= 700)
                        need = thr["large"] if large else thr["normal"]
                        if worst < need: d["contrast"].append(dict(t, ratio=round(worst, 2), need=need))
                data[(vp, u)] = d
                if verbose: print(f"  {vp:>4} {u:44} texts {len(d['text']):4} · sections {len(d['sections']):2} · headers {len(d['headers']):2}" + (f" · contrast ✗{len(d['contrast'])}" if want_contrast else ""))
            ctx.close()
        br.close()
    return data

# ───────────────────────────── rules ─────────────────────────────
def lint(data, tokens):
    V = []  # violations: dict(rule, sev, vp, page, msg, key, sample)
    sev = tokens.get("severity", {})
    S = lambda rule, default: sev.get(rule, default)
    ty = tokens.get("typography", {}); col = tokens.get("colors", {}); grid = tokens.get("grid") or {}; rh = tokens.get("rhythm") or {}; hd = tokens.get("header") or {}
    fams = set(ty.get("families", [])); fmin = ty.get("min", 10); ftol = ty.get("tolerance", 0.6)
    palette = {n: hex_rgb(h) for n, h in col.get("palette", {}).items()}; ctol = col.get("tolerance", 8); amin = col.get("minAlpha", 0.6)
    diversity = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))

    for (vp, page), d in data.items():
        sizes_global = by_viewport(ty.get("sizes", {}), vp) or []
        by_tag = ty.get("byTag", {})
        edges = by_viewport(grid.get("edges", {}), vp) or []
        tops = by_viewport(rh.get("top", {}), vp) or []
        gaps = by_viewport(hd.get("gaps", {}), vp) or []

        for t in d["text"]:
            diversity[vp]["fs:" + t["tag"]][t["fs"]] += 1; diversity[vp]["color"][t["color"]] += 1; diversity[vp]["family"][t["fam"]] += 1
            if fams and t["fam"] not in fams:
                V.append(dict(rule="family", sev=S("family", "error"), vp=vp, page=page, key=t["fam"], msg=f"font family «{t['fam']}»", sample=f"{t['tag']}.{t['cls']} «{t['txt']}»"))
            if t["fs"] < fmin - 0.01:
                V.append(dict(rule="minFont", sev=S("minFont", "error"), vp=vp, page=page, key=f"{t['fs']}px", msg=f"{t['fs']}px text (min. {fmin})", sample=f"{t['tag']}.{t['cls']} «{t['txt']}»"))
            allowed = by_viewport(by_tag.get(t["tag"], {}), vp) if t["tag"] in by_tag else None
            allowed = allowed if allowed else sizes_global
            if allowed and not near(t["fs"], allowed, ftol):
                V.append(dict(rule="fontSize", sev=S("fontSize", "warn"), vp=vp, page=page, key=f"{t['tag']} {t['fs']}px", msg=f"{t['tag']} at {t['fs']}px (off canon)", sample=f".{t['cls']} «{t['txt']}»"))
            rgb, alpha = parse_rgb(t["color"])
            if rgb and palette:
                if alpha < amin:
                    V.append(dict(rule="color", sev=S("color", "warn"), vp=vp, page=page, key=f"alpha {alpha}", msg=f"text at {int(alpha * 100)}% opacity", sample=f"{t['tag']}.{t['cls']} «{t['txt']}»"))
                elif not any(max(abs(rgb[i] - p[i]) for i in range(3)) <= ctol for p in palette.values()):
                    V.append(dict(rule="color", sev=S("color", "warn"), vp=vp, page=page, key=rgb_hex(rgb), msg=f"color {rgb_hex(rgb)} off palette", sample=f"{t['tag']}.{t['cls']} «{t['txt']}»"))

        for s in d["sections"]:
            diversity[vp]["edge"][s["firstX"]] += 1; diversity[vp]["top"][s["firstOffset"]] += 1
            centered = s["firstTa"] == "center"
            if edges and not (centered and grid.get("allowCentered", True)) and not near(s["firstX"], edges, grid.get("tolerance", 1.5)):
                V.append(dict(rule="grid", sev=S("grid", "error"), vp=vp, page=page, key=f"x={s['firstX']}", msg=f"edge at x={s['firstX']} (canon {edges})", sample=f"{s['cls']} «{s['firstTxt']}»"))
            pt = s.get("padTop", s["firstOffset"])
            diversity[vp]["padTop"][pt] += 1
            if tops and not centered and not near(pt, tops, rh.get("tolerance", 2)):
                V.append(dict(rule="rhythm", sev=S("rhythm", "warn"), vp=vp, page=page, key=f"{pt}px", msg=f"section top padding {pt}px (canon {tops})", sample=f"{s['cls']} «{s['firstTxt']}»"))
        for b in d.get("buttons", []):
            diversity[vp]["button"][b["sig"]] += 1
            if not b["ok"]:
                V.append(dict(rule="button", sev=S("button", "warn"), vp=vp, page=page, key=b["cls"], msg=f"button outside the system: {b['cls']}", sample=f"«{b['txt']}» · {b['sig'][:70]}"))

        for h in d["headers"]:
            lab = h["label"]
            if not h["title"]:
                V.append(dict(rule="header", sev=S("header", "error"), vp=vp, page=page, key="no title", msg="header without title", sample=lab)); continue
            want_center = (hd.get("align", "left") == "center") and not h.get("left")
            pieces = [b for b in (h["kick"], h["title"], h["lead"], h["cta"]) if b]
            if want_center:
                cx = h["x"] + h.get("w", 0) / 2
                offs = [round(abs((b["x"] + b["w"] / 2) - cx)) for b in pieces]
                if offs and max(offs) > 3:
                    V.append(dict(rule="header", sev=S("header", "error"), vp=vp, page=page, key="not centred", msg=f"header should be centred: pieces off centre by {offs}px", sample=lab))
            else:
                xs = [b["x"] for b in pieces]
                if xs and max(xs) - min(xs) > 1.5:
                    V.append(dict(rule="header", sev=S("header", "error"), vp=vp, page=page, key="misaligned", msg=f"header pieces at different x {xs}", sample=lab))
                if h["ta"] == "center":
                    V.append(dict(rule="header", sev=S("header", "error"), vp=vp, page=page, key="centred", msg="centred header (should be left-aligned)", sample=lab))
            if h["ctas"] > 1:
                V.append(dict(rule="header", sev=S("header", "error"), vp=vp, page=page, key="2 CTA", msg=f"{h['ctas']} CTAs in one header", sample=lab))
            order = [b for b in (h["kick"], h["title"], h["lead"], h["cta"]) if b]
            if any(order[i]["y"] > order[i + 1]["y"] for i in range(len(order) - 1)):
                V.append(dict(rule="header", sev=S("header", "error"), vp=vp, page=page, key="order", msg="order is not kicker → title → lead → CTA", sample=lab))
            tol = hd.get("tolerance", 2)
            if gaps and len(gaps) >= 3:
                if h["kick"] and abs((h["title"]["y"] - h["kick"]["bottom"]) - gaps[0]) > tol:
                    V.append(dict(rule="header", sev=S("header", "error"), vp=vp, page=page, key="gap kicker→title", msg=f"kicker→title {h['title']['y'] - h['kick']['bottom']}px (canon {gaps[0]})", sample=lab))
                if h["lead"] and abs((h["lead"]["y"] - h["title"]["bottom"]) - gaps[1]) > tol:
                    V.append(dict(rule="header", sev=S("header", "error"), vp=vp, page=page, key="gap title→lead", msg=f"title→lead {h['lead']['y'] - h['title']['bottom']}px (canon {gaps[1]})", sample=lab))
                if h["cta"]:
                    prev = h["lead"] or h["title"]
                    if abs((h["cta"]["y"] - prev["bottom"]) - gaps[2]) > tol:
                        V.append(dict(rule="header", sev=S("header", "error"), vp=vp, page=page, key="gap →CTA", msg=f"lead→CTA {h['cta']['y'] - prev['bottom']}px (canon {gaps[2]})", sample=lab))

        for c in d.get("contrast", []):
            V.append(dict(rule="contrast", sev=S("contrast", "error"), vp=vp, page=page, key=f"{c['tag']}.{c['cls']}", msg=f"contrast {c['ratio']}:1 (min. {c['need']})", sample=f"«{c['txt']}» {rgb_hex(parse_rgb(c['color'])[0])}"))
    return V, diversity

# ───────────────────────────── report ─────────────────────────────
RULE_NAMES = {"family": "Font families", "minFont": "Text below minimum size", "fontSize": "Font sizes off canon", "color": "Colours off palette",
              "grid": "Grid edge", "rhythm": "Vertical section rhythm", "header": "Header system", "contrast": "Contrast", "button": "Buttons outside the system"}

def report(V, diversity, tokens, pages, viewports, out_dir, elapsed):
    os.makedirs(out_dir, exist_ok=True)
    errs = [v for v in V if v["sev"] == "error"]; warns = [v for v in V if v["sev"] == "warn"]
    by_rule = collections.defaultdict(list)
    for v in V: by_rule[v["rule"]].append(v)
    lines = [f"# Design lint · {tokens.get('name', '')}", f"{len(pages)} pages × {len(viewports)} widths · {len(errs)} errors · {len(warns)} warnings · {elapsed:.0f} s", ""]
    console = []
    for rule in ["family", "minFont", "grid", "header", "contrast", "button", "fontSize", "color", "rhythm"]:
        vs = by_rule.get(rule, [])
        if not vs: continue
        sevs = "ERROR" if vs[0]["sev"] == "error" else "warning"
        lines.append(f"## {RULE_NAMES[rule]} · {len(vs)} ({sevs})")
        groups = collections.defaultdict(list)
        for v in vs: groups[v["key"]].append(v)
        console.append(f"\n{RULE_NAMES[rule]} · {len(vs)} {sevs}{'s' if len(vs) != 1 else ''}")
        for key, g in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:20]:
            pgs = sorted({f"{x['vp']}:{x['page']}" for x in g}); ex = g[0]
            lines.append(f"- **{ex['msg']}** ×{len(g)} — {ex['sample']} · " + ", ".join(pgs[:6]) + (" …" if len(pgs) > 6 else ""))
            console.append(f"  ×{len(g):3}  {ex['msg']:58} {ex['sample'][:60]}")
        lines.append("")
    lines.append("## Diversity (how many distinct values are rendered)")
    for vp in viewports:
        dv = diversity.get(vp, {})
        parts = []
        for k in sorted(dv.keys()):
            parts.append(f"{k}: {len(dv[k])}")
        lines.append(f"- {vp}px · " + " · ".join(parts))
        for k in ["fs:H1", "fs:H2", "fs:P", "color", "edge", "padTop", "button"]:
            if k in dv:
                lines.append(f"  - {k}: " + ", ".join(f"{val}×{n}" for val, n in sorted(dv[k].items(), key=lambda kv: -kv[1])[:12]))
    open(os.path.join(out_dir, "lint.md"), "w", encoding="utf-8").write("\n".join(lines))
    json.dump({"errors": len(errs), "warnings": len(warns), "violations": V, "pages": pages, "viewports": viewports,
               "diversity": {str(vp): {k: dict(c) for k, c in d.items()} for vp, d in diversity.items()}}, open(os.path.join(out_dir, "lint.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=str)
    print("\n".join(console))
    print(f"\ndesign-lint · {tokens.get('name', '')} · {len(pages)} pages × {len(viewports)} widths · {len(errs)} errors · {len(warns)} warnings · {elapsed:.0f} s → {out_dir}/lint.md")
    return len(errs), len(warns)

# ───────────────────────────── init (inventory → tokens) ─────────────────────────────
def init_tokens(base, pages, viewports, skip, out):
    tokens = {"name": base, "skip": skip, "grid": {"selector": "section, header, footer"}, "header": None}
    data = collect(base, tokens, pages, viewports)
    fam = collections.Counter(); fs = collections.defaultdict(collections.Counter); cols = collections.Counter(); edges = collections.defaultdict(collections.Counter); tops = collections.defaultdict(collections.Counter)
    for (vp, page), d in data.items():
        for t in d["text"]:
            fam[t["fam"]] += 1; fs[vp][t["fs"]] += 1
            rgb, a = parse_rgb(t["color"])
            if rgb and a >= 0.6: cols[rgb_hex(rgb)] += 1
        for s in d["sections"]:
            if s["firstTa"] != "center": edges[vp][s["firstX"]] += 1; tops[vp][s["firstOffset"]] += 1
    def cover(counter, share):
        total = sum(counter.values()); acc = 0; keep = []
        for k, n in counter.most_common():
            keep.append(k); acc += n
            if acc / max(1, total) >= share: break
        return keep
    tk = {
        "name": base, "base": base, "pages": pages, "viewports": viewports, "init_script": "", "prepare": "", "skip": skip,
        "_notas": "Automatic inventory: PRUNE it down to the canon (few sizes, few colours, one edge). Values are sorted by frequency.",
        "typography": {"families": [f for f, _ in fam.most_common(3)], "min": 10, "tolerance": 0.6,
                       "sizes": {str(vp): sorted(cover(fs[vp], 0.97)) for vp in viewports}, "byTag": {}},
        "colors": {"tolerance": 8, "minAlpha": 0.6, "palette": {f"c{i + 1}": h for i, h in enumerate(cover(cols, 0.95))}},
        "grid": {"selector": "section, header, footer", "edges": {str(vp): [x for x, _ in edges[vp].most_common(2)] for vp in viewports}, "tolerance": 1.5, "allowCentered": True, "skip": [], "innerContainers": "container|wrapper|wrap|inner|content|padding"},
        "rhythm": {"top": {str(vp): [x for x, _ in tops[vp].most_common(3)] for vp in viewports}, "tolerance": 2},
        "header": {"selector": "", "gaps": {str(viewports[0]): [14, 18, 24]}, "tolerance": 2, "kicker": "", "title": "h1, h2", "lead": "p", "cta": "a"},
        "contrast": {"normal": 4.5, "large": 3.0},
        "buttons": {"selector": "a.button, .button, .submit-button, input[type=submit], button, a[class*='button'], a[class*='btn'], a[class*='cta']", "allowed": []},
        "severity": {"family": "error", "minFont": "error", "fontSize": "warn", "color": "warn", "grid": "error", "rhythm": "warn", "header": "error", "contrast": "error", "button": "warn"},
    }
    json.dump(tk, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"initial tokens → {out} · families {tk['typography']['families']} · sizes {[len(v) for v in tk['typography']['sizes'].values()]} · colours {len(tk['colors']['palette'])} · edges {tk['grid']['edges']}")

# ───────────────────────────── main ─────────────────────────────
def main():
    ap = argparse.ArgumentParser(description="Measurable design lint (canon in design-tokens.json)")
    ap.add_argument("target", help="'init' or base URL (https://… or http://localhost:4321)")
    ap.add_argument("url", nargs="?", help="base URL when the first argument is 'init'")
    ap.add_argument("--tokens", help="project design-tokens.json")
    ap.add_argument("--out", default=None, help="output folder (lint.md/lint.json), or tokens file in init mode")
    ap.add_argument("--pages", help="comma-separated list (overrides tokens.pages)")
    ap.add_argument("--viewports", help="comma-separated widths (overrides tokens.viewports)")
    ap.add_argument("--fast", action="store_true", help="desktop only, first 6 pages")
    ap.add_argument("--contrast", action="store_true", help="add the per-pixel contrast scanner (slower)")
    ap.add_argument("--fail-on", default="error", choices=["error", "warn", "never"])
    ap.add_argument("--skip", default="", help="init: comma-separated selectors to ignore")
    a = ap.parse_args()

    if a.target == "init":
        if not a.url: sys.exit("init needs the base URL")
        pages = a.pages.split(",") if a.pages else ["/"]
        vps = [int(v) for v in a.viewports.split(",")] if a.viewports else [1440, 390]
        init_tokens(a.url, pages, vps, [s for s in a.skip.split(",") if s], a.out or "design-tokens.json"); return

    if not a.tokens: sys.exit("missing --tokens design-tokens.json (or run 'init' to create one)")
    tokens = json.load(open(a.tokens, encoding="utf-8"))
    base = a.target
    pages = a.pages.split(",") if a.pages else tokens.get("pages", ["/"])
    vps = [int(v) for v in a.viewports.split(",")] if a.viewports else tokens.get("viewports", [1440, 390])
    if a.fast: pages = pages[:6]; vps = vps[:1]
    out_dir = a.out or os.path.join(os.path.dirname(os.path.abspath(a.tokens)), "design-lint")
    t0 = time.time()
    print(f"design-lint · {tokens.get('name', base)} · {base} · {len(pages)} pages × {vps}" + (" · contrast" if a.contrast else ""))
    data = collect(base, tokens, pages, vps, want_contrast=a.contrast)
    V, div = lint(data, tokens)
    errs, warns = report(V, div, tokens, pages, vps, out_dir, time.time() - t0)
    exp, miss = len(pages) * len(vps), len(pages) * len(vps) - len(data)
    if miss:
        print(f"\n✗ design-lint: {miss} of {exp} pages failed to load · counted as an error")
        errs += miss
    if a.fail_on == "error" and errs: sys.exit(1)
    if a.fail_on == "warn" and (errs or warns): sys.exit(1)

if __name__ == "__main__":
    main()
