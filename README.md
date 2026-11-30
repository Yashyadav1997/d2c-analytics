# d2c-analytics

Profit and reconciliation checks for in-house D2C marketing teams, from CSV exports. It answers two questions that dashboards tend to blur:

1. **What does a customer really cost, and when is that cost repaid?** Loaded CAC (all acquisition costs over *new* customers), gross margin, break-even ROAS, and cohort payback read from observed profit, not from a formula that assumes a steady repeat rate.
2. **Does the analytics tool agree with finance, and if not, why?** An itemised waterfall between the ledger and an analytics purchase export, in which every row lands in exactly one bucket and the buckets sum exactly. It also warns when large errors of opposite sign are cancelling.

It runs locally on files you give it. It makes no network calls and sends nothing anywhere.

> **Status: version 0.1, early.** It has been tested on seeded, invented data only. The engine (validation, unit economics, reconciliation, rendering) now lives in the shared package [analytics-core](https://github.com/Yashyadav1997/analytics-core), whose 30 tests include one that checks the reconciliation against totals the data generator computed independently; this repository's 4 tests cover the command line. It has not been run on a real business's exports. Treat the first real run as a test of the tool as much as of the business.

## Try it

Python 3.10 or later. The only dependency is `analytics-core`, which `pip install .` fetches from its git repository (while that repository is private, git needs credentials with access to it).

```bash
pip install .                     # or run in place: PYTHONPATH=src python -m d2c_analytics ...
d2c-analytics demo --out demo-data
d2c-analytics reconcile --analytics demo-data/analytics.csv --ledger demo-data/ledger.csv
d2c-analytics unit-economics --orders demo-data/orders.csv --costs demo-data/costs.csv --currency "Rs "
```

Example (invented data, seed 42):

```
Ledger-to-analytics reconciliation

  Ledger revenue (finance)                         10,258,875
  less: ledger orders not seen in analytics        -2,628,482   (2,253 rows)
  value differences on matched orders                 +21,060   (154 rows)
  plus: analytics ids not in the ledger               +50,406   (47 rows)
  plus: repeat copies of a transaction id            +402,242   (348 rows)
  plus: purchase rows with no transaction id         +194,899   (174 rows)
  = Analytics revenue                               8,299,000

Net gap: analytics is -1,959,876 (-19.1%) against the ledger.
```

## Input files

All CSV with a header row. Extra columns are ignored. Bad rows are reported with file, row and column, and nothing is silently coerced.

**orders.csv** (for `unit-economics`)

| Column | Meaning |
|---|---|
| `order_id` | Unique per order |
| `customer_id` | A stable identifier (a hash is fine; no personal data is needed) |
| `order_date` | `YYYY-MM-DD` |
| `gross_value`, `discount`, `cogs` | Money, non-negative; `discount` cannot exceed `gross_value` |
| `status` | `delivered`, `cancelled` or `returned` |

**costs.csv**: `month` (`YYYY-MM`), `category` (`media`, `agency`, `creative`, `tools`, `team`, or anything else, which becomes `other`), `amount`.

**analytics.csv** (for `reconcile`): `value` is required. `transaction_id` and `event_name` are used if present. Rows whose event name is not `purchase` (case and spacing ignored) are ignored, and names that look like purchases (`purchase_complete`) are listed so a naming problem is visible.

**ledger.csv**: `order_id`, `net_revenue`. The ledger and the analytics export must cover the same period and the same definition of revenue; the tool cannot check that for you.

## Definitions

| Quantity | Definition |
|---|---|
| Revenue | `gross_value - discount` on delivered orders |
| Gross profit | revenue less `cogs`, delivered orders |
| New customer | a customer in the month of their first *delivered* order |
| Loaded CAC | all costs in the window over new customers |
| Platform-style CAC | media spend only over new customers |
| Break-even ROAS | 1 / gross margin (a floor on first-order economics, not a target) |
| Cohort payback | the month in which pooled cumulative gross profit per customer reaches the weighted loaded CAC, interpolated, or "not repaid" |

`--window N` matches costs and new customers over a trailing N-month window, which smooths launches.

## What it warns about

- Months with fewer than 30 new customers (their CAC is noisy).
- Cohort ages where fewer than 100 customers contribute.
- A pooled cohort curve that falls (a composition effect, since a single cohort's cumulative profit cannot fall).
- A net reconciliation gap that is small only because large components cancel.
- Purchase-like event names that are not being counted, and values written with thousands separators.

## What it does not do

- **No attribution, no incrementality.** It does not tell you which channel caused sales. For that, see Modules 4 to 6 of the course repository it descends from.
- **Gross profit only.** Returns handling, support, fulfilment beyond COGS and overheads are outside it.
- **One currency, month granularity.** No FX, no weekly view.
- **Costs are matched by calendar month,** not by when a campaign's customers actually arrive.
- **Matching is by transaction id.** If ids differ between systems, the reconciliation will report everything as untracked and phantom.
- **The 'demo' business is invented** and is not a benchmark. In the demo, loaded CAC exceeds gross profit per customer, so it is "not repaid" inside the window; that is a property of the invented data.

## Provenance

The formulas and checks descend from a course repository ([Marketing-Analytics](https://github.com/Yashyadav1997/Marketing-Analytics)): Module 1 (unit economics), Module 3 (tracking audit and ledger reconciliation) and Module 7 (cohort handling and censoring). The engine code is shared with two sibling tools (`agency-analytics`, `consultant-analytics`) through `analytics-core`. That code ran on simulated data; this tool is the first step to applying it to real files.

## Development

```bash
PYTHONPATH=src:../analytics-core/src python -m unittest discover -s tests
```

No licence has been chosen yet; until one is added, all rights are reserved.

## Roadmap (undecided)

Candidates, in no committed order: an experiment sizing and readout command (Module 5), cohort-based value with a holdout check (Modules 7 and 8), a media-mix check (Module 6), and connectors that produce these CSVs directly from common platforms. See `docs/design-notes.md` for what has been decided and what has not.
