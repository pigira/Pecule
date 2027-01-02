# Pécule

A single-user, local-first portfolio tracker: one page showing what you own,
what it cost, what it is worth today and what selling has already earned, in EUR.

- **Purchases** ("lots") are entered by hand: ISIN, date, quantity, unit price, fees,
  and the **Envelope** they were bought in ("compte" in the interface: PEA, CTO,
  assurance-vie…). Envelopes are managed in Paramètres, with their fees and the
  tax due on their gains if they were emptied today (defaults per type, editable).
  "Ajouter un achat" first searches the assets you already know, by name, ticker or ISIN: a known one
  takes one line, and only the purchase is left to type, in the Envelope of its last purchase.
- **Confirmations**: every purchase, sale or Envelope added, edited or deleted, every income deleted
  and every price typed is confirmed for 6 seconds, without any amount.
- **Sales** are entered from the position they reduce ("Vendre"). They consume the
  oldest purchases of the same asset in the same Envelope first (FIFO), and can
  never exceed what was held on their date. The "Ventes" page (`/ventes`, opened from the
  dashboard, not in the navigation) lists them with their realized P/L, by Envelope and asset,
  including those of positions sold in full; they are edited and deleted there.
- **History lists** ("Ventes" and "Dividendes"): beyond 10 rows, one group per year with its total,
  the last one open. On a phone, a row takes two lines, and a tap opens the rest.
- **Income** ("Revenus": dividends, reinvested dividends, interest, compensation) is imported from a
  CSV file ("Importer des dividendes", in Paramètres). A preview shows what each row will do before
  anything is written, and importing the same file twice adds nothing. A reinvested dividend
  creates its DRIP purchase, or is attached to the one you already typed. Income is listed in
  "Dividendes" and on the page of its asset. It counts in the total gain, the total performance and
  the gain of each period, on its payment date; the unrealised and realized P/L stay without it.
- **Real estate** ("Immobilier", in the navigation): each property with its country, its use, its
  price and the share you own, its acquisition costs and its works. It shows the total cost and what
  it is made of, for the whole property and for your share. A main home in the Netherlands also
  keeps its WOZ value of each year and the date you moved in, for the Tax report. It is kept apart
  from the portfolio, and Pécule does not know what a property is worth today.
- **Loans** of a property ("Prêts"): constant instalments, constant capital or interest only, with
  changes of rate and early repayments. The page shows the outstanding capital, today and over time,
  the capital repaid, the interest paid, the next instalment, the full schedule on demand, and what
  you paid out of pocket ("Mis de votre poche"). Everything is worked out from the terms of the loan:
  actual payments are not tracked.
- **CSV imports** (Paramètres): purchases and sales, Envelopes, income and properties, each with a
  template to download and the same preview. The four exports rebuild everything in an empty database.
- **Dividends** ("Dividendes", in the navigation): what was received this year and in total (net),
  what is expected over 12 months (gross) and the yield on cost; those that should
  have been paid and were not ("En attente"); a chart of the dividends expected month by month,
  stacked by Envelope, with every one of them behind "Afficher le détail"; and everything received, by
  Envelope, asset and year, with a yearly chart, where each income can be deleted.
  An amount that is not published is marked "estimé".
- **Tax report** ("Fiscalité", in the navigation): choose a tax country and a year to see the estimated
  tax, what it is made of, and each amount to declare with its form, its box and the rows behind it.
  The sales, the income and the official sources are folded, with their number and total; a click on
  an amount to declare opens its rows.
  It prints (or saves as a PDF from the browser) and downloads as a CSV. For now: France, income of
  2020 to 2025, with the progressive scale beside the flat tax if you type three details of your
  household, and the Netherlands: box 3 for 2020 to 2026, and the main home (box 1) for 2026
  and 2027. It also
  checks a Dutch provisional refund, and estimates the tax that the main home saves. Always an estimate to check: see [Tax report](#tax-report).
- **Page of an asset** ("Ouvrir la fiche", in the expanded row and the "⋯" menu, or its name in
  "Ventes"): "Ajouter un achat" and "Vendre" at the top, the same key figures and chart as the
  dashboard, its position in each Envelope, all its purchases with subtotals by origin, all its
  sales and income, its costs, FX effect and codes. A purchase opens on its cost, FX effect and
  discount. The 10 most recent ones of each origin are shown, the others and those sold in full
  are folded. Purchases and sales are edited and deleted there. It also exists for an asset sold in full.
- **Dashboard**: the total value, the gain over the chosen period ("Gain YTD") and the total
  gain first, the other figures behind "Plus de chiffres". Then a short positions table: each row has its actions in a "⋯"
  menu. Beyond 10 positions, only the first 10 in the chosen order are shown, until "Voir les N positions".
  Its column headers stay visible while scrolling, except on a phone, where a row takes two lines and
  a tap opens the rest, unrealized P/L included. Then the allocation donuts
  (by asset, type, currency), and one line each for the sales and the income of the selection, with
  a link to the page that lists them.
- **Value over time**: the value of the selection and its net contributions ("Argent
  investi net": purchases minus sales, fees counted) on one chart, over 1 week to 5 years or since the first
  purchase. The gap between the two lines, plus the income that was not reinvested, is the total
  gain; the tooltip states the income. An asset without past prices is
  drawn from the prices you typed, and the chart then says "historique estimé".
- **Performance over time**: a second view of the same chart, from 0 % at the start of the period
  to the percentage of the key figure.
- **Net contributions over time** ("Argent investi net"): a third view, with what was put in since
  the first purchase, and what was added during the period. The "i" beside the name
  explains it: RSU count at their price on the vesting date, ESPP purchases at the price paid, and
  a negative amount means that the sales gave back more than the purchases cost.
- **"Détailler"** splits any of the three views one level down: the portfolio by Envelope, an
  Envelope by asset. It shows the five largest and "Autres" for the rest, assets sold since
  included. Values and net contributions are stacked up to the total, performances are laid
  over each other.
- **Period gain**: what each asset, each Envelope and the whole portfolio gained over the
  period chosen on the chart, purchases and sales excluded, in € and as a percentage of the
  starting value plus what was bought since: buying more is never a gain. In a PEA, a PEA-PME or an
  assurance-vie, selling one asset to buy another adds nothing to that base.
- **One selection** drives that page: "Tous", or one Envelope picked in the bar at the
  top, then one asset by clicking its row, which also expands a summary. A breadcrumb
  ("Tous › PEA › Microsoft") goes back up. Opening the app starts at "Tous".
- **Origin** of each purchase: standard, ESPP, RSU or DRIP, with a subtotal per
  origin on the page of the asset and a filter ("Filtrer") that combines with the selection.
  The market price on the acquisition date gives the discount gain of an ESPP, shown as a
  part of the P/L.
- **Estimated costs**: what each Position costs per year (Envelope fees and the
  asset's ongoing charges) and what selling it today would cost (order fee and
  tax on the gain), shown beside the P/L, never subtracted from it. In a PEA, a PEA-PME or an
  assurance-vie, that tax is on the total gain of the Envelope (realized gains and income
  included), shared between its Positions by value; past withdrawals are ignored, which
  overstates it.
- **Private mode** (the eye in the top bar) hides every amount and quantity, and leaves the
  percentages and the prices per share. The forms and the CSV export hide nothing.
- **Foreign currencies**: the P/L of a USD or GBP Position, purchase or sale is split
  into local performance and FX effect.
- **Prices** come from Yahoo Finance, **FX rates** from the ECB (Frankfurter API).
  Both are cached in SQLite, so the page always renders, even offline.

The interface is in French or in English, chosen in Paramètres ("Settings"). Code, comments and
documentation are in English; this page quotes the French interface.

Stack: Python 3.11+, FastAPI, SQLAlchemy 2, SQLite, Pydantic v2, Jinja2 + HTMX +
Alpine.js + Chart.js. No Node, no build step, no login.

## Quick start

```bash
python -m venv .venv
```

```bash
source .venv/bin/activate
```

```bash
pip install -r requirements.txt
```

```bash
uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000>. The database `./data/portfolio.db` is created on
first start. On Windows, activate the environment with
`.venv\Scripts\Activate.ps1` instead of the `source` line.

In VS Code, the "Pécule: uvicorn (debug)" launch configuration does the same
with the debugger attached (`.vscode/launch.json`).

### Try it with demo data, offline

One command on macOS or Linux (needs Python 3.11 or newer; it sets up `.venv`,
the demo database and the server, and never touches `data/portfolio.db`):

```bash
./run_demo.sh
```

Then open <http://127.0.0.1:8000>. The manual steps are below.

The dividends demo is another database, `data/demo_dividendes.db`, with fictional accounts, fixed
prices and a date frozen on 30/06/2026:

```bash
./run_demo.sh dividendes
```

It starts without any income: import `fixtures/dividendes_demo.csv` from Paramètres, then
`fixtures/dividendes_demo_doublon.csv` to see a duplicate. "Dividendes" then shows 29,62 € received
in 2026, 225,62 € in total, 210,53 € expected and a yield on cost of 2,37 %. To start again, stop the server and
delete `data/demo_dividendes.db`.

The mock providers return fixed prices, so no network is needed. Use a separate
database file to keep the demo away from your real data:

```bash
DATABASE_URL=sqlite:///./data/demo.db PRICE_PROVIDER=mock python -m app.seed_demo
```

```bash
DATABASE_URL=sqlite:///./data/demo.db PRICE_PROVIDER=mock uvicorn app.main:app --reload
```

PowerShell sets variables differently: run `$env:DATABASE_URL="sqlite:///./data/demo.db"`
and `$env:PRICE_PROVIDER="mock"` first, then the two commands without the prefix.

The demo holds Microsoft (USD, two purchases), an MSCI World ETF bought in
Amsterdam (EUR), the same ETF bought in London where it is quoted in pence
(GBX), and an unlisted fund whose price is typed by hand. Two more ETFs show
sales: one sold in part, over two purchases, and one bought and sold in USD, now
a closed position. They sit in three Envelopes: two CTOs at two brokers and a PER. A fourth one,
"Assurance-vie démo", holds two made-up funds in units: 100 units bought at 99 €, one taken as a fee, a
split by 10, then 6 000 € exchanged for the other fund. It shows a value of 12 870,00 €, a total gain of
+2 970,00 € and +30,00 %.
The empty "Compte par défaut" that every database starts with is listed too; delete
it in Paramètres if you like.
A demo database created by an older version keeps its old content: delete
`data/demo.db` to get the current one.

## Configuration

Copy `.env.example` to `.env` and edit it. Every variable is optional.

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/portfolio.db` | SQLite file. |
| `PRICE_PROVIDER` | `yahoo` | `yahoo` (live, through yfinance), `mock` (offline, deterministic) or `demo` (offline, prices of the dividends demo). |
| `FX_PROVIDER` | `auto` | `auto`, `frankfurter`, `yahoo`, `mock` or `demo`. `auto` means Frankfurter with a Yahoo fallback, or the same as `PRICE_PROVIDER` when that is `mock` or `demo`. |
| `DEMO_TODAY` | none | Date (`2026-06-30`) the app takes for today. Refused unless `PRICE_PROVIDER=demo`. |
| `FRANKFURTER_BASE_URL` | `https://api.frankfurter.dev/v1` | Base URL of the ECB rates API. |
| `HTTP_TIMEOUT_SECONDS` | `5` | Timeout of every outgoing request. |
| `PRICE_TTL_MINUTES` | `15` | On-demand refreshes skip anything fetched more recently. |
| `STALE_AFTER_HOURS` | `24` | Age after which a price gets the "périmé" badge. |
| `BACKGROUND_REFRESH_HOURS` | `6` | Period of the in-process refresh; `0` disables it. |
| `DISPLAY_TIMEZONE` | `Europe/Amsterdam` | Time zone of displayed times and of "today". |
| `ALLOWED_HOSTS` | `127.0.0.1,localhost` | Host names the app answers to, its MCP server included. |

There is no authentication: keep the app bound to `127.0.0.1` (uvicorn's default). To open it from
another computer of a home network you trust, see [Pécule on another machine](#pécule-on-another-machine).

## Interface language

The app speaks French, or British English. Choose in Paramètres, under "Affichage" ("Display"):
"Langue / Language". The choice applies at once to every page, form error, chart and tooltip.
What you typed or imported, the addresses, the legal names of the Envelope types (PEA, CTO…) and
the CSV files stay the same in both languages.

The choice is kept in the `pecule_language` cookie (`fr` or `en`), read by the server before it
writes a page. No cookie, or another value, means French, whatever the browser asks for. Numbers
are written and read as the language does:

| | French | English |
|---|---|---|
| Amount | `1 234,56 €` | `€1,234.56` |
| Negative | `−5,00 €` | `−€5.00` |
| Currency without symbol | `12,00 CHF` | `CHF 12.00` |
| Percentage | `+23,83 %` | `+23.83%` |
| Date | `15/03/2024` | `15/03/2024` |
| Month | `Août 2026` | `August 2026` |

In a form, English takes the point as decimal separator and accepts a comma only between
thousands (`1,234.56`); `1,5` is refused. A form is read in the language it was shown in.

To add a text, write it in French inside `t("…")` (`tn` for a plural, `N_` for one translated
later, `pecule.t` in a script or an Alpine expression), with whole sentences and `{placeholders}`.
The translation goes in `app/translations.py`; `tests/test_translations.py` fails when one
is missing. When one French text has two meanings, a `##` suffix, never shown, tells them apart:
`"Actions##titres"` (see `docs/adr/0004-home-made-translation-catalogue.md`).

## How prices and FX rates are refreshed

- Every refresh writes **today's row** per asset in `price_history` and per
  currency in `fx_rates` (insert or update), so the tables hold one row per day.
- **Page load**: the page renders at once from the cache; if something is older
  than `PRICE_TTL_MINUTES`, the browser then asks for a refresh in the background.
- A request that fails is tried a second time, a moment later. Only a second failure counts.
- **"Actualiser" button**: same refresh, and it also retries tickers that just failed.
- **Background task**: every `BACKGROUND_REFRESH_HOURS` while the server runs.
- **Failures never break the page**: the last known price stays, with a
  "périmé" badge whose tooltip gives the reason.
- An FX rate is "units of foreign currency per 1 EUR" (EUR/USD = 1.09). For a
  weekend or holiday, the rate of the last previous business day is used.

### Past prices, for the curves

- The dashboard or the page of an asset, once displayed, fetches in the background the past closes and rates it
  misses: one request per asset (from its first purchase to yesterday) and one per
  foreign currency. An earlier purchase, or days without the app, are filled the same way.
- They are stored in the same two tables, marked `…-history` in `source`: daily for the last
  3 months, before that one per week, plus the last of each year and those of the days
  you traded.
- They never replace an existing row, and never count as the current price: "Dernier
  cours" and the "périmé" badge ignore them. One exception: the last price or rate of a past year,
  when it was read on that very day, gives way to the close.
- They are asked for after today's prices, not at the same time. When some cannot be fetched,
  the chart names them and offers "Réessayer". It also names the assets whose past Yahoo does not
  have. Both messages can be hidden: the first until the next day, the second until another asset
  is concerned. Once stored, no request is needed to draw a curve.

### Dividends published by Yahoo

- The background task and `python -m app.refresh` also store what Yahoo publishes about the
  assets you hold, or sold less than 12 months ago: past dividends, and the date of the next one
  when it is announced.
- "Dividendes" reads the database only. When an asset was not read for 24 hours, or a rate is not of
  today, the page asks for it in the background once displayed, then updates its figures. If Yahoo fails, the last known
  figures stay, the page names what is concerned and offers "Réessayer"; otherwise they are
  tried again after `PRICE_TTL_MINUTES`.
- What to expect is worked out from them at each reading: every dividend is expected again a year
  later, on the quantity held the day before the ex-dividend date. An announced date replaces the
  closest estimate, within 30 days.
- An imported dividend settles the closest earlier ex-dividend date, up to 120 days. One that
  nothing settles is pending, then "not received" after 60 days. An asset without Yahoo data
  expects nothing. Yahoo never creates income: only your imports do.

**After a stock split**, do one of these two things, never both:

- **Record it**: import a row of type `split` with its ratio
  ([purchases and sales](#purchases-and-sales)). Every account that holds the asset follows. Your
  purchases keep what you typed, and so do the past values. The page of the asset lists its splits,
  and can delete them.
- **Or correct your purchases**: edit each one bought before it, with the new quantity and the new
  price per share (10 shares at 100 € become 20 at 50 €), and the sales made before it the same way.

A split that only Yahoo knows never changes a quantity. Until you do one of the two, the current value
and the expected dividends are wrong.

**Bonus shares** ("attribution gratuite"): enter the shares received as a purchase at 0 € on the day of
the allotment. When there are none, because you were paid in cash, there is nothing to enter but that
income ("indemnité").

### Refresh from cron

`python -m app.refresh` refreshes everything once, ignoring the cache, and fetches the
missing past prices and the dividends. It exits with code 1 if a current price or rate could
not be fetched.

```bash
crontab -e
```

```
# Every weekday at 18:10, after the European close
10 18 * * 1-5  cd /path/to/Finance && .venv/bin/python -m app.refresh >> data/refresh.log 2>&1
```

On Windows, the equivalent is a Task Scheduler task running
`.venv\Scripts\python.exe -m app.refresh` with the project folder as its
start directory.

## Importing from CSV files

Paramètres groups four imports under "Vos données", each with a template to download. Import the
first three in this order; the properties depend on none of them:

| Import | Page | Format |
|---|---|---|
| Accounts ("Importer des comptes") | `/import/envelopes` | the one of `/export/envelopes.csv` |
| Purchases and sales ("Importer des achats et des ventes") | `/import/transactions` | the one of `/export/transactions.csv` |
| Dividends, interest and compensation ("Importer des dividendes") | `/income/import` | the one of `/export/income.csv` |
| Properties ("Importer des biens immobiliers") | `/import/properties` | the one of `/export/properties.csv` |

What they have in common:

- A preview says what each row will do. Nothing is written before you confirm it, then everything
  it announces is saved, or nothing.
- The file is in UTF-8. Commas separate the columns, with decimal points and `yyyy-mm-dd` dates;
  or semicolons do, and decimal commas and `dd/mm/yyyy` dates are read too: in a French Excel,
  save as "CSV UTF-8". The order of the columns is free.
- The example rows of a template are recognised by their account (or their property),
  `EXEMPLE - ligne a supprimer`, and never imported. Put your own name there.
- Importing the same file twice adds nothing.
- An invalid row is reported with its line number and left out; the others can still be imported.

### Accounts

Only `name` and `envelope_type` are required. `country` is the ISO code of the country where the
account is held (`FR`, `DE`…; `ZZ` for one that is not listed). `site` and `how_to_get_statements` are
free texts, of 200 and 2,000 characters at most. An older file without these three columns is accepted. Names are unique: a row whose name is already taken
is left out when it says the same, refused otherwise. The "Compte par défaut" of a new database, if
you never used or changed it, gives way to the accounts of the file.

### Purchases and sales

- Required: `isin`, `name`, `asset_type`, `currency`, `type` (`buy`, `sell`, `split` or
  `fee_units`),
  `trade_date`, `quantity`, `unit_price`, `envelope`. The technical columns of the export are
  optional.
- `envelope` is the name of an existing account; otherwise the row is blocked until you create or
  import it.
- Identical rows are counted: what the file has more of than your portfolio is imported. Two
  identical rows of a new file are two transactions, and the preview flags the second one in case it
  was copied by mistake. A row already saved is left out unless you tick it.
- Rows of one file with different `transaction_id` are different orders. Two identical rows with the
  same one are a single row repeated: the second is left out unless you tick it.
- A sale above the open quantity at its date is refused. The whole file is judged together with what
  is already saved: on one day, splits come first, then purchases, fees in units and sales.
- An empty `fx_rate` is fetched at the trade date. If one cannot be, nothing is saved.
- `currency` is `GBX` for an asset quoted in pence, or `GBP` with a `price_scale` of 0.01. The
  prices of the file are in pounds either way.
- Without a `ticker`, the price of the asset is typed by hand (`manual_price` is 1). The prices
  typed so far are in `typed_prices`, on its first row (`2026-06-01=13.0 2026-11-16=14.1`).
- An asset already known keeps its name, ticker and other properties.

A row of type `split` records a share split, for every account that holds the asset:

- `ratio`, the last column, is what one share becomes: `60` for 60 shares, `0.1` when ten become one.
  It is required on such a row and refused on another. A file without a `split` row does not need the
  column.
- `isin`, `exchange` and `trade_date` say which asset, and when. `quantity`, `unit_price`, `fees` and
  `envelope` are not used, and may be empty. A security held on two exchanges needs one row for each.
- **Every row dated on the day of the split is in the new unit**, its price too: the split comes first
  on its day.
- The preview shows the quantity of each account before and after. Pécule does not guess whether you
  already corrected your purchases: if you did, remove the row, or the split counts twice.
- Shares bought on the day of the split are not multiplied: the preview shows them apart.
- Refused: an asset held neither the day before nor on that day, another ratio on the same date, or a split that
  would leave a sale or a fee in units without enough shares. The same split again is a duplicate, never imported.
- The export holds the splits you recorded, not those of Yahoo.

A row of type `fee_units` records a fee that an account took by removing shares ("Frais en parts"), as an
assurance-vie does:

- `quantity` is the number of shares taken, in the unit of that day. Every purchase still open in that
  account loses the same proportion, and their total cost does not change: 10 shares at 100 € minus 0.1
  leave 9.9 shares at 101,01 €. The fee is therefore a lower unrealized P/L, never a sale.
- `unit_price` is optional: with it, the amount in EUR is shown. It enters no gain and is not a known
  price of the asset. `fees` is not used. An FX rate is only needed for a price in a foreign currency.
- The preview shows the quantity before and after. Refused: a fee that is not below the open quantity at
  its date, or that leaves a later sale without enough shares.
- There is no form: the fee shows on the page of the asset, where it can be deleted. A purchase, a sale
  or a split that a saved fee depends on cannot be changed so that nothing is left for it.
- The yearly rate of the account ("Frais de gestion", in its form) stays an estimate shown beside the P/L.
  It is never subtracted, so that nothing is counted twice.

### Dividends and other income

These columns are required (`fixtures/dividendes_demo.csv` is an example):

```
date_paiement;compte;type;titre;isin;devise;brut;retenue;net;parts_reinvesties;valeur_liquidative;source
```

- `type` is `dividende`, `dividende_reinvesti`, `interet` or `indemnite`.
- `net` must be `brut - retenue`, to the cent. A negative `retenue` is a refund, a negative `net`
  a cancellation.
- `compte` is the name of an account; the preview asks which one an unknown name stands for.
- `parts_reinvesties` and `valeur_liquidative` are for a reinvested dividend, whose asset must
  already have a purchase in that account.
- Two identical rows in one file are reported as a duplicate, imported only if you tick it.
- An income whose asset was never bought in that account is kept without an asset, and attached
  when you enter the first purchase.

A purchase that comes from a reinvested dividend is read-only, except its quantity (after a stock
split), and is deleted with its income.

### Properties

One file for the properties, their acquisition costs, their works, their loans and their WOZ values. `name`, `type`, `date` and
`amount_eur` are required columns.

| `type` | What it is | Other columns |
|---|---|---|
| `purchase` | a property and its price | `country` (ISO code), `use` (`main_home`, `second_home`, `rental`), `share_pct` (100 when empty), `address`, `main_home_since` (the date you were registered there) |
| `acquisition` | one of its acquisition costs | `category`: `estate_agent`, `financial_adviser`, `notary_loan_deed`, `notary_purchase_deed`, `transfer_tax`, `valuation`, `guarantee`, `other`; `note` |
| `works` | one row of its works | `category`: `kitchen`, `bathroom`, `heating_insulation`, `electricity_plumbing`, `roof_facade`, `floors_walls`, `outdoor`, `other`; `note` |
| `loan` | a loan, its amount and its start | `loan` (its name), `months`, `rate_pct` (yearly), `repayment_type`: `constant_instalment`, `constant_capital`, `interest_only`; `interest_deductible`: `yes`, `no`, or empty when Pécule works it out |
| `rate_change` | a new rate, from that date | `loan`, `rate_pct`; `amount_eur` is empty |
| `early_repayment` | capital repaid early | `loan`, `effect`: `lower_instalment` (when empty) or `shorter_term` |
| `woz_value` | the WOZ value on a 1 January, the `date` | |
| `loan_interest` | the interest of a year according to the bank; only the year of `date` counts | `loan` |

- `name` is always the name of the property. A cost needs a property that is already stored, or that
  is in the same file, in any order.
- The amounts are for the whole property, whatever your share.
- The name of a loan is unique within its property. A change of rate or an early repayment that the
  loan cannot have had (outside its term, or more than what is left) is refused.
- Files made before `notary` was split in two are still accepted: such a cost is "à préciser", and
  counts in no report until you say which deed it paid for.
- Names are unique, as for the accounts. Identical costs are counted, as for the purchases: the ones
  already stored are left out, and an extra copy is imported with a warning.

## Connecting an AI tool

Pécule has an MCP server: an AI tool on your computer, such as Claude Desktop or Claude Code, can read
your accounts through it. For now it has one tool, `list_envelopes`, which gives the name and the type of each
account, and the two texts of its form, under "Relevés" ("Statements"): "Site" and "Comment récupérer
les relevés". Never write a login or a password there. No tool gives a value, a gain or a tax, nor the
properties and their loans, and none can change anything.

1. Start Pécule. The AI tool does not start it.
2. In Paramètres, under "Outil d'IA" ("AI tool"), click "Activer le serveur MCP". It is off by default.
3. Connect Claude Code or Claude Desktop, as below.

"Désactiver le serveur MCP" applies at once: the tools refuse to answer, even if the AI tool is still
connected.

### Claude Code

1. Copy the command shown in Paramètres into a terminal, on the computer where Claude Code is
   installed. With the default address, it is:

   ```bash
   claude mcp add --transport http --scope user pecule http://127.0.0.1:8000/mcp
   ```

   When Pécule is in English, the command shown ends with `--header "Pecule-Language: en"`, for the
   messages of its tools to be in English too.
2. In Claude Code, `/mcp` shows `pecule` as connected. Ask for example "Which accounts do I have in
   Pécule?".

To remove it from Claude Code: `claude mcp remove --scope user pecule`.

### Claude Desktop

Claude Desktop goes through a small extension, which passes its calls on to Pécule. It uses the
Node.js that comes with Claude Desktop: there is nothing else to install.

1. Open Pécule on the computer where Claude Desktop is installed. In Paramètres, click "Télécharger
   l'extension" ("Download the extension"): it saves `pecule.mcpb`, in the language of the page.
2. In Claude Desktop, open the settings, then Extensions, the advanced settings, and "Install
   Extension…". Choose the file.
3. Check the address: the one you open Pécule with is already there. Save, and turn the extension on.
4. Ask for example "Which accounts do I have in Pécule?".

When Pécule does not answer, Claude says whether it is stopped, unreachable, or its MCP server off,
and what to do. If Claude Desktop was started first, it only sees a tool named `pecule_connection`
until Pécule answers. If the tools of Pécule do not follow, turn the extension off and on again. On a
Mac, Claude may need to be allowed under System Settings, Privacy & Security, Local Network, to reach
Pécule on another machine.

A new tool in Pécule needs no new extension: restart Claude Desktop if it does not show. Download it
again only to change its language, or to get a newer version of the extension itself.

**How the file is made.** Nothing is built beforehand, and Pécule needs no Node.js: at each download,
`app/services/claude_desktop.py` zips a manifest, `app/claude_desktop/relay.js` as it is, and its texts.
The same version, address and language give the same file. After a change to what it holds, raise
`VERSION` in that module. The tests run the downloaded file, with the Node.js of your computer, and are
skipped without one. To check the manifest with the official tool, unpack the file, then:

```bash
npx @anthropic-ai/mcpb validate manifest.json
```

### What leaves your computer

Pécule itself sends nothing to an AI. But with a hosted AI, such as Claude, whatever the tools return
goes to the company that provides it, and so do the statements you let it read.

### Pécule on another machine

If Pécule runs on another machine of your home network (a NAS, for instance):

1. In the `.env` of that machine, add the name you open Pécule with, without `http://` nor port:
   `ALLOWED_HOSTS=127.0.0.1,localhost,nas.local`.
2. Let Pécule answer to the network, and restart it: `uvicorn app.main:app --host 0.0.0.0`.
3. From your computer, open `http://nas.local:8000/settings`. The command and the extension
   you get there have that address.

An unknown name is refused, and so is a request sent by the page of another website. There is no
password: anyone on that network can open Pécule, and what it sends is not encrypted. Do this only on
a network you trust, and never make Pécule reachable from the Internet.

## Backup

Everything lives in one file, `data/portfolio.db`. SQLite's online backup is
safe while the app is running and needs nothing but Python:

```bash
python -c "import sqlite3; src = sqlite3.connect('data/portfolio.db'); dst = sqlite3.connect('data/portfolio-backup.db'); src.backup(dst); dst.close(); src.close()"
```

When a new version changes the database schema, the app makes such a copy by itself
before migrating, in `data/backups/`, and refuses to start if the copy is not
faithful. Old copies are never deleted: remove them when you no longer want them.

To restore, stop the app and copy the backup over `data/portfolio.db`.

As a second, human-readable safety net, **Paramètres > Exporter CSV** downloads
every purchase, sale, recorded split and fee in units (also available at `/export/transactions.csv`), and **Exporter les
comptes** every Envelope with its fees, its exit tax and how to get its statements (`/export/envelopes.csv`). **Exporter les
revenus** (`/export/income.csv`) the income, **Exporter les biens** (`/export/properties.csv`) the
properties with their costs, works and loans. The CSV holds what you typed; prices and rates are a
cache and can always be fetched again.

To rebuild everything in an empty database, import the four files: accounts, then purchases and
sales, then income, and the properties at any time. Only the ids and the creation dates are lost. Two
income rows that are identical have to be ticked again. A file holds 500 kB, about 3,000 purchases
and sales: split a larger one, the oldest rows first.

## Tests and lint

```bash
pytest
```

```bash
ruff check . && ruff format --check .
```

The tests run offline on temporary databases: Yahoo and Frankfurter are replaced
by fakes, and the mock providers are deterministic.

GitHub runs the same checks on every pull request and on `main` (`.github/workflows/ci.yml`).

## Check the live providers

```bash
python -m app.smoke_live
```

This asks the real Yahoo Finance and Frankfurter services a few known questions
and prints the answers (nothing is written to the database). Run it if prices
stop updating: Yahoo has no official API and changes without notice.

## Calculation rules

All maths is in `app/calc.py` (pure functions, no I/O), except the gains over
time, in `app/gains.py`, the expected dividends, in `app/dividends.py`, and the schedule of a loan, in
`app/loans.py`. Per purchase, with `r_buy` the FX rate at purchase and `r_now` the current one (both 1 for EUR):

```
cost_eur   = (qty * unit_price + fees) / r_buy
value_eur  = qty * last_price * price_scale / r_now
pl_eur     = value_eur - cost_eur            pl_pct = pl_eur / cost_eur
local_perf = value_local / cost_local - 1    fx_effect = r_buy / r_now - 1
(1 + local_perf) * (1 + fx_effect) - 1 == pl_pct
```

Per asset, quantities and EUR amounts are summed and percentages are
recomputed from the sums (never averaged). PRU = total EUR cost / total quantity.
These figures are an unrealised gain, **excluding dividends**: income is added in the total gain,
the total performance and the gain of a period only.

A sale takes its quantity from the oldest purchases first (FIFO), each with its
share of the purchase fees, and the rules above then cover what is left. With
`r_sale` the FX rate on the day of the sale:

```
proceeds_eur = (qty * unit_price - fees) / r_sale
realized_pl  = proceeds_eur - cost_eur of the quantity sold
total_gain   = pl_eur + realized_pl + income
total_pct    = total_gain / cost_eur of everything ever bought
```

For a PEA, a PEA-PME or an assurance-vie, `total_pct` is measured on the highest level its net
contributions ever reached instead (see "Over a Period" below).

On "Dividendes", the yield on cost is the gross amount expected over 12 months, at today's rates,
divided by the `cost_eur` of the open positions with at least one dividend in that plan.

`income` is the net amount of each payment, at the FX rate of its payment date. A purchase paid
for by an imported reinvested dividend is left out of "everything ever bought" and of the net
contributions; a DRIP purchase you typed without its income is not
(see `docs/adr/0002-income-counts-in-gains-not-contributions.md`).

FIFO is a convention of this app: the realized P/L is a performance figure, not
the taxable gain (see `docs/adr/0001-derived-fifo-allocation.md`).

Over time, for the curves, quantities come from the purchases and sales up to each day:

```
value(day)             = sum of quantity * price / fx_rate, all three on that day
net_contributions(day) = cost_eur of everything bought - proceeds_eur of everything sold
total_gain(day)        = value - net_contributions + income received so far and not reinvested
```

Over a Period, from the closing value of its first day to today:

```
period_gain        = value(end) - value(start) - purchases + sales + income in between, fees counted
invested           = value(start) + purchases of the Period, fees counted
period_performance = period_gain / invested
```

In a PEA, a PEA-PME or an assurance-vie, selling one asset to buy another brings no new money, so
the purchases of the Period are replaced by how far the net contributions rose:

```
invested = value(start) + max(0, highest net_contributions(day) of the Period - net_contributions(start))
```

The level is that of the whole Envelope at the end of each day. With 1,000 € paid in, a value of
1,200 € and everything exchanged, the performance is 20 %; in a CTO or a PER, which keep the first
rule, it is 9.1 %. "Tous" adds up the `invested` of each Envelope. A single asset always follows the
first rule: its own purchases are what was invested in it.

A Period that starts before the first purchase starts at that purchase, which then counts in
full: "Depuis l'achat", the period gain is the total gain, income paid before that purchase
included. `period_performance` is then `total_pct`. Income is never
capital: it does not change `invested`. When nothing was held nor bought there is no percentage.

## Tax report

`app/taxation.py` (France) and `app/box3.py` (Netherlands) hold its maths, `app/tax_rules/` the
rules of each country and year with their official sources, which the page links to. A year without
rules has no report: those of another year are never used. For France:

```
average      = cost_eur of everything bought so far / quantity, purchase fees included;
               a sale leaves it unchanged
taxable_gain = proceeds_eur - quantity sold * average
tax          = gains * (income tax + social charges on gains)
             + gross dividends and interest * (income tax + social charges on them)
             - foreign tax credit
```

- The average is per security (ISIN) and per account. The realized P/L of the rest of the app stays
  FIFO: the report shows both (see `docs/adr/0003-taxable-gain-computed-beside-fifo.md`).
- Only the CTO is taxed each year. PEA, PEA-PME, assurance-vie and PER are taxed when money is
  withdrawn, which Pécule does not track.
- Losses only lower gains, first those of the year, then those of the previous years, the oldest
  first, for ten years.
- Pécule works the previous losses out from your sales since 2020, and shows for each year its loss,
  what was used and what is left. It knows neither another broker nor the years before 2020: the
  amount is marked "calculé par Pécule, à vérifier", and the report stays "Incomplet", until you type
  one. What you type always wins, and the following years start from it. Zero means none.
- The foreign tax credit stops at the rate of the tax treaty, and at the French tax. The rates are those
  of the notice of each year; without a treaty until 2023, Denmark gives the whole tax withheld. When a treaty stopped within a year (Russia, Burkina Faso, Mali, Belarus,
  Niger), the payment date decides: from that day on, no credit is counted, and the report says so.
- Two details are optional, per year: previous losses, and tax already paid. Without them, or when an
  account has no country, the report is shown as "Incomplet". They are not in the CSV exports: only
  the backup of the database holds them.
- Three more only serve the comparison below: the taxable income of the household, its situation and its
  number of parts. Without all three, the report shows the flat tax only, and is not "Incomplet" for that.
- Private mode hides the amounts on the page, not in the printable page nor in the CSV.

In the CSV, each previous loss has four rows, with its year in `date`: `carried_loss`,
`carried_loss_used_before`, `carried_loss_used` and `carried_loss_left`. `name` is `typed_amount` for an
amount you typed, and `to_check` is `computed` as long as none is typed for the year of the report. The rows `average_purchase`, `average_split` and `average_sale` with the `sale_id` of a
`sale` are what its average price is made of. A fee in units raises that average, without a row. Each box is the sum of its rows: `box` for the gross amount or the
gain, `credit_box` for the credit, `net_box` for the net amount (in 2025 only). The rows of a loss are
negative; the box holds it without its sign. `to_check` is `asset_type` for a dividend from a security
that Pécule does not know: it is counted as one from a share, and may be one from a fund.

With the three details of the household, the report also works out the progressive scale (box 2OP), in
`app/progressive.py` and `app/services/french_scale.py`, and says which of the two is lower:

```
income tax = tax of the household with the investments - its tax without them
tax        = income tax + social charges (the same as at the flat rate) - foreign tax credit
added      = gains after losses - allowance for the holding period
             + dividends and interest - 40 % of the dividends of shares
             - 6.8 % of the income whose social charges were withheld in France
```

- Type the income of your tax notice, without the investments that Pécule already holds. The situation
  and the parts are proposed from the nearest year; the income never is.
- The tax follows the brackets of the year, with the cap on the advantage of the parts and the
  relief of small taxes ("décote").
- Shares bought before 2018: 50 % of the gain is left out after two years, 65 % after eight. The oldest
  shares are sold first, and losses first lower the gains without an allowance.
- A fund or an ETF bought before 2018 may qualify too, when it holds more than 75 % of shares. Pécule does
  not know that: it names the fund and counts no allowance.
- The social charges you pay the year after, on gains and on income from accounts abroad, lower the
  taxable income of that next year. The report gives the amount and does not count it.
- Not computed: the contribution on high incomes (from 250,000 EUR alone, 500,000 EUR for a couple),
  your own tax reductions and credits, your investments outside Pécule, to which the option also
  applies, and the special caps on parts (single parent, widowed, disability, child raised alone).
- In the CSV: `household_income`, `household_parts` (`name` is `single` or `couple`), `holding_period` for
  each purchase of the shares sold at a gain, with `holding_allowance_pct`, `holding_period_unknown` for
  the funds, the steps that start with `scale_`, and both totals, `scale_tax` and `flat_tax`.

For the Netherlands, box 3 taxes the wealth held on 1 January, in every account. The page shows
the tax on both returns, each with its steps:

```
notional = (savings * rate + investments and other assets * rate - debts above the threshold * rate)
           * (net wealth - allowance) / net wealth
actual   = value at the end - value at the start - purchases + sales, fees left out
           + gross dividends and interest + what you typed; never below zero, no allowance
tax      = 36 % of either (30 % in 2020, 31 % in 2021 and 2022, 32 % in 2023)
```

Until 2022, the notional return has a second, older method, which only looks at the size of the wealth:

```
old notional = (net wealth - allowance) of each person, taxed by three brackets of return
```

- For 2021 and 2022, the page keeps the method with the lower tax, says which one, and unfolds the other.
- With a tax partner, the old method splits the wealth in two equal parts: its brackets are per person.
- For 2020, "Compléter ou corriger mes informations" asks whether your tax was contested in time, or
  was not final on 24 December 2021. Yes: like 2021. No: the old method only, without the actual
  return. Empty: everything is shown, and the report is "Incomplet".
- The official tables of tax treaties were found for 2024, 2025 and 2026. For 2020 to 2023, no foreign
  tax credit is counted, and the report says so.
- Before 2026, the main home is not worked out.

- 1 January is a day without trading: the last close and FX rate of the year before stand for it. When
  one is missing, the security is named and left out, never counted as zero.
- Savings, other assets, debts, what they earned or cost, and the tax partner are optional details.
  Without them, the report is shown as "Incomplet", with what it leaves out.
- A fee in units lowers the actual return: the shares it took are no longer in the value at the end. Only
  the fees typed with a purchase or a sale are left out.
- Until 31 December, the actual return is marked "à ce jour".
- The CSV has a `kind` per row: `position`, the types of Income, `detail` (what you typed), `step` (both
  computations, in the order of the page) and `missing_price`, `missing_rate`, `missing_detail`.
  `to_check` flags a provisional rate, an FX rate counted as 1, a dividend taxed abroad in a year
  without its table of treaties (`no_treaty_table`), the `lower` of the taxes, and the `kept_method` when that is not the
  lowest one. The steps of the old
  method start with `old_`; `old_bracket_1` to `3` are for one person.

A main home in the Netherlands belongs to box 1, with the income from work. The report gives the
amounts to declare, not a tax:

```
home balance = WOZ value * rate * days as main home / days of the year
               - loan interest - costs that served to obtain the loan
to declare   = home balance - deduction for a small debt, when the balance is above zero
```

- The WOZ value is the one on 1 January of the year before. Type it in "Immobilier": when it is
  missing, the report says so, and never uses the price instead.
- The days count from the date you were registered there, or from the purchase when it is empty.
- The interest comes from the schedule, by payment date. Type the amount of the bank for a year to
  replace it: the report says which one it used.
- A loan counts when it is repaid in full within 360 months, at least as fast as with constant
  instalments. You can correct this on the loan, for example for one from before 2013.
- The financial adviser, the valuation, the guarantee and the deed of the loan count once, the year
  they were paid. What does not count, or is to be checked, is listed.
- With a tax partner all year, the whole balance is shown, to divide as you both wish. Otherwise, you
  declare your share.
- For 2027, only the main home is worked out: box 3 will come later.
- In the CSV, the rows of the home have its name in `property`: `home_woz_value`, `missing_woz_value`,
  `home_since`, `home_loan_interest`, `home_cost`, and `home_step` for the steps, with the whole
  property in `amount_eur` and your part in `declared_eur`.

The report also checks your provisional refund ("Avance d'impôt", *voorlopige aanslag*), what the Dutch
tax authority pays every month ahead of the tax return:

- Type the amount of the year and the home balance written on the letter, for you and for your tax
  partner, in "Compléter ou corriger mes informations". A new letter replaces the one before.
- The report compares the balance of the letters with its own. When they deduct less, the refund looks
  too low; when they deduct more, it looks too high. Below 100 EUR, it says that both match.
- The difference is one of home balance, not of tax. When something is missing, the report says why it
  cannot compare.
- It reminds you of two dates: December, when the refund of the next year arrives, and spring, when the
  tax return settles it. Pécule sends nothing to the tax authority.
- It is neither income nor a gain: no figure of the portfolio changes.
- In the CSV: `detail` for what you typed, `refund_step` for the comparison, with `too_low` or `too_high`
  in `to_check` (no `difference` row when both match), and `refund_not_comparable` for each reason not to compare.

It then estimates the tax that the home balance saves, and with a tax partner, who could declare it:

```
taxable income = gross amount - expat scheme (27 or 30 %, up to 262,000 EUR in 2026, 273,000 EUR in 2027)
                 or the taxable amount of the annual statement (jaaropgaaf), once typed
saving         = tax without the home balance - tax with it
tax            = brackets of box 1 + limit on the rate of the interest and costs
                 - general and labour tax credits, never below zero
```

- Type the work income of the year, for you and for your tax partner, in "Compléter ou corriger mes
  informations". It is used for this estimate only.
- With a tax partner all year, three lines are compared: you alone, your partner alone, and the best
  partner split in whole percents. Below 50 EUR between the best and the worst, the report says that it makes
  no real difference. Without a partner, only the saving on your ownership share is estimated.
- It is an estimate, not advice: other deductions and the effect of box 3 on the general tax credit are
  left out, and it only holds below the state pension age. The gross amount often overstates the taxable
  income, because pension contributions come off it.
- When something is missing, the report names it and compares nothing.
- In the CSV: `detail` for what you typed, `saving_income` for the taxable incomes (`estimate` or
  `annual_statement` in `to_check`), `saving_split` for the three lines, with the part of the owner in
  `rate` (`no_real_difference` or `tied` in `to_check` of the best one), `saving_step` without a partner, and `saving_not_estimated` for each reason.

## Project layout

```
app/
  main.py            application factory, background refresh task
  config.py          settings (.env)
  db.py, models.py   SQLAlchemy engine and tables
  calc.py            portfolio maths (pure)
  gains.py           Total gain, Period gains and points of the chart (pure)
  dividends.py       expected and pending dividends (pure)
  splits.py          prices around a share split, recorded or published (pure)
  loans.py           schedule of a loan: instalments, changes of rate, early repayments (pure)
  taxation.py        weighted average price, losses, foreign tax credit (pure)
  box1.py            Dutch home balance: notional amount, interest, costs, tax it saves (pure)
  box3.py            Dutch notional and actual returns (pure)
  progressive.py     pure functions: French income tax by brackets, holding period
  tax_rules/         tax rules per country and year, with their sources: france.py, netherlands.py,
                     dutch_home.py
  rounding.py        whole euros of the Dutch report (pure)
  countries.py       countries an account can be held in
  isin.py            ISIN check digit
  schemas.py         validation of the purchase, sale, envelope, property and loan forms
  formatting.py      number, amount and date formatting, per Interface language
  i18n.py            Interface language of the request, t() and plurals
  translations.py    the English catalogue, keyed by the French text
  security.py        Host and Origin checks
  mcp_server.py      MCP server: the tools an AI tool can call
  claude_desktop/    relay.js: the script of the extension for Claude Desktop
  providers/         base.py (interfaces), yahoo.py, frankfurter.py, mock.py, demo.py
  web.py             helpers shared by the routers
  timeutil.py        dates and time zone
  services/          pricing.py (refresh), backfill.py (past prices), fetching.py, fx.py, portfolio.py, lots.py, sales.py,
                     history.py (replays purchases, sales, recorded splits and fees in units),
                     recorded_splits.py, unit_fees.py,
                     curves.py (value over time, its parts, period gains), envelopes.py, export.py,
                     csv_file.py (reading any CSV file), import_templates.py,
                     income.py, income_file.py (CSV format), income_import.py (preview, import),
                     transaction_file.py, transaction_import.py, envelope_import.py (same roles),
                     properties.py ("Immobilier": total cost), loans.py (their loans), property_import.py,
                     expected.py (published dividends: refresh, what is expected),
                     dividends_page.py (what "Dividendes" shows), sales_page.py (what "Ventes" shows),
                     mcp_switch.py (is the MCP server on?),
                     claude_desktop.py (the extension for Claude Desktop, made at each download),
                     history_lists.py (their groups by year and filters), tax_data.py (what both
                     Tax reports read), tax_report.py (the French one), french_scale.py (its
                     progressive scale), dutch_report.py (the Dutch one), dutch_home.py (its main
                     home, the check of the provisional refund, the tax it saves),
                     tax_report_file.py and dutch_report_file.py (their CSV)
  routers/           pages.py, lots.py, sales.py, splits.py, unit_fees.py, income.py, imports.py, tax.py,
                     properties.py (Immobilier), loans.py, yearly_amounts.py (WOZ values,
                     interest of a year), settings.py (Paramètres, Comptes),
                     fragments.py (HTMX)
  templates/, static/  static/js/format.js: texts and formats of the script
  refresh.py         python -m app.refresh
  seed_demo.py       python -m app.seed_demo
  seed_dividends.py  python -m app.seed_dividends
  smoke_live.py      python -m app.smoke_live
fixtures/            fictional data of the dividends demo
tests/
```

`DECISIONS.md` lists the choices made where the specification left room,
`GLOSSARY.md` the vocabulary, `docs/adr/` the larger design decisions.

## Verification report (17 November 2026)

This report describes the first version, before Envelopes, origins and sales.

- `pytest`: 128 tests pass. They cover ISIN validation, the reference vectors,
  the FX decomposition identity (randomised), GBX scaling, the weekend FX
  fallback, CRUD routes, page rendering and provider failures.
- `ruff check` and `ruff format --check`: clean.
- Fresh virtual environment built from `requirements.txt`: tests pass, and the
  app starts with its default settings and creates `data/portfolio.db`.
- Demo seeded with `PRICE_PROVIDER=mock`, server started, every page and
  fragment requested: HTTP 200 with the expected content. The dashboard shows
  the reference figures (MSFT: value 6 818,18 €, P/L +1 172,98 €, +20,78 %).
- Browser check (headless Chromium, libraries loaded from the real CDN with
  their integrity hashes): 42 scripted checks covering add, edit of the manual
  price, delete, the toggles, sorting, refresh and the theme; no console error.
  Screenshots reviewed at 1440, 900 and 390 px, dark and light.
- **Live smoke test: done.** `python -m app.smoke_live`, then the app itself
  with `PRICE_PROVIDER=yahoo`, against the real services:

  | Check | Result |
  |---|---|
  | Yahoo, ISIN lookup through `yfinance.Search` | Works, but returns one listing per ISIN (IWDA.L, USD, for IE00B4L5Y983). |
  | Yahoo, other exchanges of the same security | Found by searching the long name: IWDA.AS, EUNL.DE, SWDA.MI, SWDA.L, SWDA.SW. |
  | Yahoo, search endpoint called with httpx (the fallback) | Works. An unknown ISIN gives an empty list. |
  | Yahoo, quotes | MSFT 517,99 USD; IWDA.AS 129,99 EUR; SWDA.L 10 849 GBp, stored as 108,49 GBP with `price_scale` 0.01. |
  | Frankfurter, Saturday 2024-03-16, EUR/USD | 1.0892 dated 2024-03-15: the API returns the previous business day by itself. |
  | Yahoo FX fallback (`EURUSD=X`), same date | 1.0883 dated 2024-03-15. |

## Known limitations

- Stock splits: until you record the split, correct your purchases or enter the new shares, the
  current value is wrong.
  Past prices follow what you typed, by comparing your purchase prices with the closes of the day.
  A recorded split needs no such comparison. Yahoo must know it for the expected dividends to be
  right: its past amounts per share are taken as being in today's unit.
  When Yahoo publishes a split of 2 or more without dividing the closes before it, Pécule divides
  them itself.
  Purchases corrected for a very small allotment (5 % or less) are not recognized: enter such
  shares at 0 €.
- Beyond 3 months, one close per week is stored: "1A" and "5A" can start from a close a few days
  older than their first day.
- The percentage of a period ignores how long the money was there: a large purchase made yesterday
  lowers it at once. In a CTO, in a PER and for a single asset, selling to buy something else counts
  the same money twice, which lowers it too. In a PEA, a PEA-PME or an assurance-vie, it does so only
  when the purchase is dated before the sale that pays for it.
- Cash is not tracked: a dividend paid in cash and used to buy shares adds to "Argent investi net"
  like any purchase. The total gain stays right.
- Income without an asset (interest) counts for its Envelope but for no asset: the gains of the
  assets then add up to less than the gain of the Envelope. "Gain total" states that part.
- "Rechercher la cotation" finds listings on other exchanges by name. They are
  flagged "même nom, ISIN à vérifier": Yahoo can return a different line of the
  same company (an ADR, for instance), so check the ticker before saving.
- Yahoo Finance is an unofficial source: it can rate-limit or change its
  answers. Prices are then kept and flagged as stale.
- The ECB publishes rates for about 30 currencies, once per business day. Other
  currencies fall back to Yahoo.
- ISIN, exchange and currency of an existing purchase cannot be edited, nor the
  asset and the Envelope of a sale: delete it and enter it again.
- The reason of a failed refresh is kept in memory, so it is lost on restart
  and a failure in the cron command is not shown in the web page.
- HTMX, Alpine.js and Chart.js load from a CDN: the first page view needs
  Internet access (the browser cache covers later ones).
- The schedule of a loan can differ from that of the bank by a few cents, or more when the bank counts
  the exact days of each month. Insurance and penalties are left out.
- Amounts are floats, rounded for display only: check the tax report before you copy a figure from it.
- The French tax report leaves out the contribution on high incomes, withdrawals from
  a PEA, an assurance-vie or a PER, and accounts that Pécule does not know.
- The Dutch tax report assumes a whole year in the Netherlands. It leaves out green investments, unvested shares and credits carried over from earlier years.
  For the main home, it leaves out ground rent, penalties of the bank, the loan of a former home, and
  a home bought or left with someone who was a tax partner for a part of the year only.

## License

Copyright (C) 2026 Pierre Giraud (pigira). Pécule is free software, under the
[GNU Affero General Public License, version 3](LICENSE) (`AGPL-3.0-only`), with the additional
terms of [NOTICE](NOTICE). In short, the two files being what counts:

- You may use, study, change and share Pécule, commercially included.
- If you share it, or let others use a modified version over a network, you give them its source
  code under the same license.
- You keep the author credit, in the files and in the app, and you say what you changed.
- It comes without any warranty. Its figures, tax included, are estimates to check.

A contribution to this repository is accepted under the same terms.
