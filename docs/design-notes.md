# Design notes

## Decided

- **Audience:** in-house D2C marketing and finance teams. One brand, one ledger.
- **First form:** a Python package with a command line, reading CSV files. Chosen because it can be tested on real exports immediately, needs no hosting, no accounts and no handling of other people's customer data, and it forces the input contract to be written down before anything is built on top of it.
- **Standard library only.** The code uses no third-party packages. Its one dependency is the in-house `analytics-core`, so the tool is still easy to audit.
- **Fail loudly on bad input.** Every problem is reported with file, row and column. A report built on silently coerced data is worse than none.
- **Itemise, never net.** The reconciliation shows every bucket and checks that they sum. It warns when large components cancel, because an apparently small net gap can be an accident of offsetting errors.
- **Observed over modelled.** Payback is read from cohort data; no lifetime-value projection is made, because the course's simulations showed how fragile single-number LTV is.

## Shared engine

The validation, unit-economics, reconciliation and rendering code was extracted to `analytics-core` once three products needed it. This repository now holds only the command line. A fix to the engine is made there, with a regression test, and released as a new tag that the products adopt deliberately. The first such fix (months with no cost rows reported a CAC of 0) predates the extraction.

## Not decided (these belong to the product owner)

- Whether to build a hosted version, and with what authentication and storage.
- Which platforms to build connectors for first.
- Pricing, licence and whether to open-source the core.
- How to handle customer-level data under the privacy rules of the markets served. The command line avoids the question by running locally; a hosted product cannot.

## Known gaps

- Never run on a real company's exports.
- No handling of multi-currency, partial refunds as separate lines, or orders split across shipments.
- Cost matching by calendar month. A month with no cost rows has no CAC (unknown, not zero); an earlier version reported 0, which was a bug.
- Installation was verified with `pip install .` into a clean virtual environment (the `d2c-analytics` command, JSON output and error exit code all worked). `pip install --target` failed in the development container because of a Debian setuptools quirk, which is an environment issue, not a package one. Windows and macOS were not tested.
