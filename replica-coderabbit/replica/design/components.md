# Design system components — CodeRabbit replica

Based on `replica/recon.md` screens S01–S12 and flows F01–F04.

## Color roles (from tokens.json)

- `bg` / `surface` / `surface-elevated` — dark slate layers
- `border` / `border-input` — subtle dividers
- `text` / `text-muted` / `text-inverse` — typography
- `accent` / `on-accent` — primary brand (orange, placeholder; replica-brand finalizes)
- `danger` / `success` / `warning` / `info` — status semantics
- `review-pass` / `review-fail` / `review-pending` — review verdict states
- `triage-p0`..`triage-p3` — triage priority pills

## Components

### Button
```
variants   primary, secondary, ghost, danger
sizes      sm 32px, md 40px, lg 48px
states     default, hover, active, focus-visible (2px ring, accent), disabled, loading
tokens     bg accent, text on-accent, radius md, font sm/600
a11y       real <button>, visible focus ring, loading keeps label for screen readers
used on    S02 (login), S07 (save settings), S09 (trigger verify), all CTAs
```

### Badge / Status pill
```
variants   pass, fail, pending, warning, p0, p1, p2, p3
states     static, animated (pulse on pending)
tokens     bg status/10, text status, border status/30
a11y       role="status", visible text label
used on    S04 (verdict), S06 (priority), S09 (run status)
```

### Finding card
```
variants   high, medium, low, blocker
states     open, resolved, dismissed
tokens     border-l severity, surface bg, text muted meta
a11y       keyboard dismiss/resolve, aria-live on status change
used on    S04, S05
```

### YAML editor (config)
```
variants   light, preview
states     valid, invalid, saving
tokens     surface bg, border-input border, mono font
a11y       label + error announcement
used on    S07
```

### Walkthrough
```
variants   collapsed, expanded
states     loading, rendered, error
tokens     surface bg, text muted code blocks
a11y       collapse/expand button, heading structure
used on    S04
```

### Sequence diagram
```
variants   flow view
states     rendered, error
tokens     surface bg, accent connector lines
a11y       alt text / longdesc, keyboard pan
used on    S04
```

### Metric card
```
variants   number + label + trend
states     loading, error
tokens     surface bg, border border, text text
a11y       aria-label with full value
used on    S03
```

### Kanban column
```
variants   backlog, in_review, approved, merged, safe_to_close
states     empty, cards
tokens     surface bg, header tint per column
a11y       drag-and-drop + keyboard reorder fallback
used on    S06
```

### PR card (triage)
```
states     default, hovered, selected
tokens     surface bg, border, priority badge overlay
a11y       clickable row, focus visible
used on    S06
```

### Evidence viewer (Verify)
```
variants   video, screenshots, logs, assertions
states     loading, played, error
tokens     surface bg, controls muted
a11y       captions toggle, transcript, keyboard media controls
used on    S09
```

### Sidebar navigation
```
states     collapsed, expanded, mobile-drawer
tokens     sidebar bg, border-r border
a11y       aria-current on active, skip link
used on    S03–S12
```

### Header
```
states     default, scrolled
tokens     header bg, border-b border
a11y       skip to main, user menu
used on    all
```

## Contrast check

Run:
```bash
python3 contrast.py replica/design/tokens.json
```
Target: zero WCAG AA failures (4.5:1 body text, 3:1 large text and input borders/focus rings).

## Next step

`/replica-build` — build primitives in isolation (Radix / shadcn-ui base) before any screen.