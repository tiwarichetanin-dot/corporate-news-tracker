# Filed — product brief

Working notes for the product, kept in the repo so they survive any single
conversation. Upload this into a Claude Project's knowledge to brainstorm
without re-explaining anything.

*(Name is a placeholder.)*

---

## 1. What it is

Indian corporate announcements — NSE/BSE regulatory filings — read, filtered,
and explained in plain English, delivered as a short daily brief rather than a
list.

**The one-line pitch:** nobody's opinion, just what the company itself told the
exchange, in words you can read.

## 2. Who it's for

> "People who are not all-time into investment but want to invest and are
> interested in corporate."
> — Chetan, the founder and the first user

Concretely: retail investors who hold shares, care, but can't parse a
Regulation 30 filing and don't want a firehose. Today they rely on YouTube,
Telegram tips, and Moneycontrol — sources with opinions and agendas.

**Success bar set by the founder:** *"If it helps 100 or 500 people, that is a
win."* Not a unicorn thesis. This shapes every decision below.

## 3. Why it can exist now

Translating ~1,400 filings a day into plain English costs a few hundred rupees
a month with an LLM. Three years ago it needed a newsroom. That is the whole
"why now".

## 4. The core insight — the funnel, not the list

The first working version wrote 1,422 rows a day into a spreadsheet. The
founder's verdict: *"a loud list of something I cannot use."* That reaction
reshaped the product.

```
~1,400 filings/day
   ↓  event-type rules (free, instant)     — bins newspaper ads, meeting notices
   ↓  watchlist (free)                     — only companies the user cares about
   ↓  Claude reads what survives (paid)    — plain sentence + 1-5 materiality score
   ↓
   6-10 things that mattered today
```

Order matters for cost as much as noise: reading everything is roughly twenty
times the price of reading what survives.

**The spreadsheet is the archive, not the product.** The brief is the product.

## 5. Product shape

Two surfaces, and the order is a deliberate decision:

1. **Brief** — opens first. Six to ten items, ranked. **It ends.** Reaching the
   bottom and being done is the feeling being sold.
2. **Everything** — the full feed, scrollable, filterable. Where you dig.

The founder's instinct was feed-first, Instagram-style. Argued against, and
provisionally settled brief-first, because an endless feed rebuilds the exact
firehose the product exists to remove. Instagram works because photos cost no
attention; filings are text and every card costs real attention.

**Still unvalidated** — the founder has not yet given a verdict after holding
the prototype.

Prototypes:
- Static concept: https://claude.ai/code/artifact/02cc0f7b-5ffc-4e95-a8a0-55d9d6caab68
- Working two-tab phone app: https://claude.ai/code/artifact/85e03887-6a8f-4a78-8e78-410f524123a9

## 6. Decisions already made

| Decision | Why |
|---|---|
| Brief first, feed second | An endless feed rebuilds the firehose |
| Show the exchange's original wording under every summary | Trust, and legal protection — a summary *of an attached public document* |
| Never say buy/sell | Regulatory. Information, not advice |
| Settings live in the sheet, not in code | Founder must be able to change things by typing in a cell |
| Web app, not native | One link, no app store, works everywhere, push still possible |
| NSE only for now | BSE's API stopped answering; NSE covers most large companies |
| Rules before LLM | 20x cost difference |
| Unknown event types go to Claude, never binned | Silently dropping real news is the unacceptable failure |

## 7. Money

Four models discussed, ranked by how realistic they look:

1. **Small advisers and sub-brokers** — they already send clients daily updates
   by hand. Reachable by phone. Ten customers is a business. *Most realistic.*
2. **Consumer subscription, freemium** — needs ~50,000 free users to get 1,000
   paying. Slow.
3. **Data feed / API to other fintechs** — small market, high margin, later.
4. **Broker affiliate referrals** — real money, but earning per account opened
   quietly corrupts the "no agenda" positioning. Deliberately deferred.

**Costs:** roughly ₹150–3,500/month for Claude depending on whether a watchlist
is used, plus ₹500–1,500 hosting. Costs barely grow with users, because each
filing is read once and served to everyone. The constraint is customers, never
compute.

## 8. Risks, honestly

**Competitive — the strongest argument against.** The data is public. The edge
is the translation layer, which Tickertape or Zerodha could add in a quarter
and ship to millions. *It's a feature, not a moat.* The counter is to aim at
firms, where relationships and customisation are the moat.

**The honest brief has boring days.** Some days there is one item. Every media
product faces this; most solve it by padding, which destroys the thing that
made it good. Needs discipline.

**Regulatory.** SEBI regulates investment advice. Summarising public
disclosures is information; "positive 4/5" edges toward a recommendation.
Mitigations in place: no buy/sell language in the prompt, signal describes the
*business* not the share price, source always attached. **Still needed: an hour
with a SEBI-literate lawyer before taking any money.**

**Accuracy.** Claude will misread a filing eventually. Mitigation is
architectural: the original is always one tap away, and summaries should be
logged and sample-checked.

**Founder is not a developer.** Real constraint on iteration speed. A technical
partner or a budget for one is worth planning for.

## 9. Constraints that shape the build

- **NSE blocks most cloud/datacentre IPs.** The fetcher likely has to run from
  an Indian consumer connection — a laptop, or a Raspberry Pi. The app itself
  can be hosted anywhere. This is the single biggest architectural constraint.
- **No evasion.** If NSE ever blocks deliberately, the answer is BSE
  redundancy or licensed data, not proxy rotation. A business adjacent to a
  regulator cannot be built on evading an exchange.
- **Announcement times are IST**; the founder's laptop is not. Dates must be
  resolved in exchange time. (This already caused one bug.)

## 10. Where the build actually is

**Working:** NSE fetching, de-duplication, event-type filtering, Google Sheets
archive, watchlist support, Focus tab, the Claude reading layer, .env secrets,
a Windows scheduler script. 71 automated tests.

**Not done:** running unattended (script written, not installed), BSE, health
monitoring, and everything about being a multi-user product — hosting,
accounts, database, the web app itself.

**Blocked on:** an Anthropic API key. The reading layer has never actually run.

## 11. Open questions

1. Brief-first or feed-first — verdict after holding the prototype?
2. Six items, ten, or three?
3. On tapping a card: is "why it matters" the right thing, or price impact,
   or history?
4. Watchlist for the founder's own month of testing, or watch everything?
5. What is it called?
6. The learning/glossary feature — how central? It may be the strongest idea:
   it is product, retention, *and* regulatory cover simultaneously, because
   education sits on far safer ground than advice.
7. Notifications — the sheet is a pull; the product probably wants to push.

## 12. The next real step

Two weeks of hand-writing the brief and sending it to 20 people on WhatsApp,
before building anything else. If they chase you when it's late, build. If
nobody notices when you stop, that answer cost two weeks instead of three
months.
