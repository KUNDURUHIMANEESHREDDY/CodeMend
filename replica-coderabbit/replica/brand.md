# Brand: CodeRabbit replica

Date: 2026-12-05

## Name candidates (20 → 5)

| # | name | style | notes |
|---|------|-------|-------|
| 1 | PullWise | compound | pull requests + wisdom; short, spellable |
| 2 | CodeSift | metaphor | sifting signal from noise in diffs |
| 3 | MergeGuard | compound | guards the merge gate |
| 4 | Revvy | invented | short, friendly review assistant |
| 5 | PullStack | compound | stacked PRs + review |
| 6 | ReviewHaven | metaphor | safe place for reviews |
| 7 | DiffWise | compound | diff-focused wisdom |
| 8 | ShipClear | verb | clear to ship |
| 9 | CodeBeacon | metaphor | signal in the code |
| 10 | PRSift | compound | PR + sift |

**Recommended: PullWise** — not confusingly similar to CodeRabbit in sound, look, or meaning. No shared letters trick, no "-ly" twin, no pun on "rabbit".

## Checks to run (not assumed)

| check | where | status |
|---|---|---|
| US trademark (class 9, 42) | tmsearch.uspto.gov | to run |
| EU trademark | euipo.europa.eu eSearch / TMview | to run |
| Canada trademark | ised-isde.canada.ca | to run |
| Global | WIPO Global Brand Database | to run |
| domain | whois / registrar search | to run |
| App Store / Play | exact-name search | to run |
| handles | X, Instagram, TikTok, GitHub | to run |
| web search | "name + code review" | to run |

Never write "available" for a check nobody ran. A trademark lawyer should do proper clearance before spending money.

## Palette

New palette written into `replica/design/tokens.json` token roles. Primary brand hue is **orange** (`#f97316`) — a different hue family than CodeRabbit's (their mark is more of a warm orange/red; we keep a distinct neutral slate + orange but will finalize with replica-brand sweep).

The original's brand colours are added to `brand.json` so `sweep.py` catches any survivors.

Zero WCAG AA failures required on every text/background pair before launch.

## Logo brief

- Idea: a pull-request branch symbol merged with a checkmark — "reviewed and safe to merge"
- Mark type: symbol plus wordmark
- Must work at 16px (favicon) and 1024px (app icon)
- Deliverables: SVG, 1024x1024 app icon (no transparency, iOS), favicon set, 1200x630 social image
- Must not resemble CodeRabbit's mark: no shared shape, colour pair, or letterform trick. Place original's logo next to drafts and check.

## Voice

Three words: **direct, calm, precise**

- direct, not blunt — say what the finding is, no hedging
- calm, not passive — urgent issues stand out without alarm
- precise, not pedantic — file:line pointers, actionable suggestions

Do / don't:
1. Do name the file and line. Don't say "there's an issue somewhere."
2. Do suggest a fix. Don't just say "consider refactoring."
3. Do use the user's words (their repo, their style). Don't echo marketing fluff.
4. Do keep empty states helpful. Don't leave them blank.
5. Do confirm actions. Don't silently succeed.

10 most-seen strings rewritten in this voice (fresh, none echoing CodeRabbit):
1. Sign up → "Create your PullWise account"
2. Connect repository → "Link your GitHub repo"
3. No findings → "All clear — nothing to fix"
4. Fix with AI → "Apply suggested fix"
5. Dismiss → "Dismiss this finding"
6. Review pending → "Waiting on review"
7. Approved → "Approved — safe to merge"
8. Changes requested → "Needs changes before merge"
9. Error loading PR → "Could not load this pull request"
10. Verify failed → "Verify tests did not pass"

## Sweep

After writing `replica/brand.json`, run:
```bash
python3 sweep.py . --config replica/brand.json
```
It searches file contents and file names for the original's name, domains, and colours (skipping `node_modules`, build output, and `replica/` planning folder). Exit 1 means leftovers remain — fix until clean. Also check by eye: favicon, page titles, email templates, OG image, app icon.

## Output

`replica/brand.json` + this `replica/brand.md`. Updated tokens. Clean sweep. Next: `/replica-launch` (after replica-build / replica-test / replica-deploy).