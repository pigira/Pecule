# Decisions

Choices made where the specification was silent or ambiguous. Each one is the
simplest option that seemed reasonable; the "why" is given so it can be revisited.

## Product

| # | Decision | Why |
|---|---|---|
| 1 | The app is called **Pécule** (French for "nest egg"), with a hand-drawn ring logo. | Original name and mark, no existing brand imitated. |
| 2 | ~~"Hors dividendes" is written once on the dashboard, under "Gain total".~~ Superseded: Income counts in the gains, see 139 (GitHub issue #29). | It held for every gain of the page; repeating it at each one only added noise (GitHub issue #12). |
| 3 | ~~A free-text **broker** field exists on a purchase and is shown under the date.~~ Superseded: every purchase belongs to an **Envelope** ("Compte"), whose name is shown under the date; the broker is a property of the Envelope (GitHub issue #2). | FIFO, Sale limits and estimated costs all depend on the Envelope. |
| 4 | In edit mode, ISIN, exchange and currency are read-only. Name, type, ticker and the manual-price flag are editable and apply to the asset, hence to all its lots. | Changing the identity of an asset under existing lots would silently re-value them. |
| 5 | Adding a lot to an existing (ISIN, exchange) reuses the asset and updates its name, type, ticker and manual flag from the form. A different currency is refused with a message. | "Last write wins" is predictable; a currency mismatch would corrupt valuations. |
| 6 | An asset without listing (manual fund) has `exchange = ''`, not NULL. | SQLite treats NULLs as distinct, which would defeat `unique(isin, exchange)`. |
| 7 | Dates are typed as `jj/mm/aaaa` in a text field with an automatic mask; a button opens the browser's calendar. | `<input type="date">` follows the browser language and would show mm/dd/yyyy in an English browser. |
| 8 | Numbers are typed with a decimal comma or point ("1 234,56" and "1234.56" both work). | French UI, but brokers' statements use both. |
| 9 | The CSV export is comma-separated with ISO dates and decimal points. It holds what was typed, nothing computed: a Sale is a `type=sell` row with its Envelope and a positive quantity, and an empty `origin` (only a Lot has one). A recorded Share split is a `type=split` row with its `ratio` (#266), a Fee in units a `type=fee_units` row (#273, #278). Every export can be imported again (#137, #180). | It is a machine-readable backup, not a report. |
| 10 | `python -m app.seed_demo` refuses to run on a database that already has transactions. | It must never pollute real data. |

## Prices and currencies

| # | Decision | Why |
|---|---|---|
| 11 | A pence-quoted listing is stored as currency **GBP** with `price_scale = 0.01`. The form shows it as "GBX". Unit price and fees are typed in **pounds**. | The specification applies `price_scale` to quotes only, so cost stays in the major unit. |
| 12 | `price_history.price` holds the raw quote (8250 for pence); scaling happens in `calc.py`. | Keeps the cache faithful to the provider. |
| 13 | When a quote arrives in the same currency but another unit than recorded, the asset's `price_scale` is corrected. When it arrives in another currency, the price is rejected and the asset flagged. | A listing typed by hand as "GBP" although quoted in pence would be wrong by a factor 100; a wrong currency cannot be repaired automatically. |
| 14 | A manual-price asset always has `price_scale = 1` and is never flagged stale by age. | The owner types its price in the major unit and decides when to update it. |
| 15 | An asset with no price at all is valued at its latest purchase price, with the "périmé" badge explaining so. | Totals stay meaningful; the alternative was to exclude it and understate the portfolio. |
| 16 | `fx_rates` has one extra column, `fetched_at`. | Needed to apply the 15-minute TTL to rates, as required for prices. |
| 17 | A rate looked up for a past purchase or Sale date is cached under that date. It is treated as "current" only if it was fetched on the day it is dated. | Otherwise an old rate fetched a minute ago for a form prefill would pass for today's rate. |
| 18 | The weekend rule is implemented twice: Frankfurter answers a Saturday with Friday's rate by itself (verified live), and the service also walks back day by day, up to 7 days, when a provider returns nothing. | The rule must hold for any provider, including the Yahoo fallback. |
| 19 | `fx_source` is `ecb`, `yahoo` or `mock` when the prefilled rate is kept, and `manual` as soon as the user edits it. | The specification names `ecb` and `manual`; the other two say which provider answered. |
| 20 | On-demand refreshes respect the TTL. The background task and the CLI ignore it. A ticker that just failed is not retried by the automatic page-load refresh, only by the button. | Avoids one timeout per page view for a dead ticker, while keeping a manual retry. |
| 21 | The reason of the last failed refresh is kept in memory, not in the database. | It only feeds a tooltip; no extra table for it. |
| 22 | "Today" (which cache row is today's, whether a purchase or Sale date is in the future) is taken in `DISPLAY_TIMEZONE`. Datetimes are stored as naive UTC. | SQLite has no time-zone type; one convention avoids off-by-one days around midnight. |
| 23 | `PRICE_PROVIDER=mock` also switches FX to the mock (and `demo` to the demo) unless `FX_PROVIDER` says otherwise. | "Mock" should mean fully offline. |

## Yahoo and Frankfurter (checked against the live services)

| # | Decision | Why |
|---|---|---|
| 24 | "Rechercher la cotation" searches by ISIN with `yfinance.Search`, then searches the long name of the result to find the same security on other exchanges. Name matches are flagged "ISIN à vérifier". | Yahoo returns a single listing per ISIN (the London USD line for an ETF held in Amsterdam). The name search finds the others but can also return an ADR. |
| 25 | If `yfinance.Search` raises or returns nothing, Yahoo's search endpoint is called with httpx. | Asked for as the fallback. |
| 26 | A quote is one `Ticker.history(period="5d")` call; price and currency are read from its metadata, key by key. | One request per ticker with our own timeout. Copying the metadata object whole would trigger a second, slow request. |
| 27 | yfinance is configured to raise errors instead of printing them. | So that the real cause reaches the tooltip. `raise_errors=` is deprecated in yfinance 1.8. |
| 28 | Quotes are fetched in parallel, 8 at a time. | With a 5 s timeout each, a sequential refresh of a slow provider would take minutes. |
| 29 | Frankfurter is called as `GET {base}/{date}?base=EUR&symbols=USD`. HTTP 404 means "no rate", anything else unexpected is an error that triggers the Yahoo fallback. | Matches the v1 API. |

## Calculations

| # | Decision | Why |
|---|---|---|
| 30 | Every FX split shows both EUR amounts that add up exactly (local gain converted at the purchase rate, plus the FX effect on the current value) and the factors of the specification in %. | The specification defines the split as percentages only; the KPI needs an amount that can be summed. |
| 31 | The portfolio "Effet de change total" in % is the FX amount divided by the value the portfolio would have at purchase rates. | Local performance cannot be summed across currencies, so the asset formula does not extend to the portfolio. The FX part of the Realized P/L of several Sales follows the same rule (#74). |
| 32 | A division by zero returns 0 instead of failing. | The form forbids zero quantities and prices; the calc layer must still never crash the page. |
| 33 | A `sell` transaction is a **Sale**: it consumes the oldest Lots of the same Asset in the same Envelope (FIFO). The allocation, what is left of each Lot and the Realized P/L are derived on every read, never stored. Details: #64 to #76. | See `docs/adr/0001-derived-fifo-allocation.md`. |

## Interface

| # | Decision | Why |
|---|---|---|
| 34 | ~~Both the € and the % value are rendered; a "€ / %" toggle shows one. Same for the FX split, behind an "Effet de change" switch.~~ Superseded: both toggles are gone. A gain always shows € and % side by side, with one arrow for the two; "Gain total" shows € only, because its % ("Performance totale") has another base than the coming Period performance. The FX split is always on the page of the Asset (#118), and under the P/L of each foreign Lot and Sale (GitHub issues #11 and #12). | Two controls less, and nothing to switch to see a figure. |
| 35 | The expanded row is the one of the selected Asset (#78); only "Modifier le prix actuel" opens another one, until the next selection (#81). "Plus de chiffres" is remembered in memory only: it survives a redraw of the dashboard, not a page reload. | One state instead of two; "collapsed by default". |
| 36 | Column sorting is done in the browser and survives a refresh of the table. It covers the columns left: name, value, Period gain (of the chosen Period) and Unrealized P/L in €. | Optional feature, kept small. What moved into the expanded row (quantity, PRU, costs) and the P/L in % can no longer be sorted by. |
| 37 | The donut shows at most 6 named slices and folds the rest into a grey "Autres". Slice colours follow a fixed order. | With this palette, 6 is the largest count whose neighbouring colours stay distinguishable for colour-blind readers (checked with a contrast and colour-vision validator), including the first and last slice, which touch. |
| 38 | The table next to the donut is the legend and the accessible equivalent of the chart. Two Assets with the same name get their ticker appended, there and in the positions table. | Colour alone must not carry identity, and a closed row no longer shows the ISIN and the ticker. |
| 39 | Gains and losses always carry a sign and an arrow (one arrow for a € and % pair, #34). A value that rounds to 0,00 is neutral. | Never colour-only; no red "−0,00 €". |
| 40 | Loading skeletons are used where content is fetched on demand (listing search, FX rate). During a refresh the dashboard keeps its figures, dimmed. | Replacing existing figures by placeholders would make the page jump. |
| 41 | Below 760 px each Position ~~and each Sale~~ becomes a card. ~~Up to 1400 px, Lots become grids of labelled values.~~ Superseded for Lots by 244 (GitHub issue #68): a table down to 861 px, two lines below. Up to 1240 px, "Positions par compte" becomes such a grid; the positions table has few enough columns to stay a table. Nothing scrolls sideways, except the Envelope bar, #113 and #143. The lists of Sales and Income have their own layout: see 234 (GitHub issue #66). | ~~A Lot has nine columns: too many next to the sidebar.~~ It has six since #68. |
| 232 | Paramètres shows "Comptes", "Vos données", "Affichage", then "Informations techniques", folded, which also holds the path of the database. | GitHub issue #70. What is used comes first; the technical settings are read-only. |

## Technical

| # | Decision | Why |
|---|---|---|
| 42 | Endpoints, SQLAlchemy and providers are synchronous. FastAPI runs them in its thread pool; the background task runs in a worker thread. | yfinance is synchronous, and sync code is easier to read and debug. |
| 43 | Extra packages beyond the listed stack: uvicorn, jinja2, python-multipart (forms), pydantic-settings (.env), tzdata (time zones on Windows). | Each is the standard companion of the listed stack. |
| 44 | `create_app(settings)` builds the app; `app = create_app()` at module level serves `uvicorn app.main:app`. Engine, providers and templates live on `app.state`. | Tests build an isolated app on a temporary database without globals. |
| 45 | Two guards replace authentication: requests with an unknown `Host` header are refused, and so are writes whose `Origin` is another site. | A no-login app on localhost is otherwise exposed to DNS rebinding and cross-site form posts from any web page the owner visits. |
| 46 | CDN scripts are pinned to exact versions with Subresource Integrity hashes. | A changed file on the CDN is refused by the browser. |
| 47 | The property test uses `random` with a fixed seed, not Hypothesis. | No extra dependency; failures are reproducible. |
| 48 | `python -m app.smoke_live` was added. | A one-command check of the unofficial Yahoo integration. |
| 49 | Migrations run inside `init_db`, at start-up, in one SQLite transaction opened explicitly (DDL included). Version 2 rebuilds `transactions` to make `envelope_id` NOT NULL, turns each distinct broker into a CTO Envelope and puts lots without broker in "Compte par défaut". It is refused, and nothing changes, if the number of copied purchases differs from the original. | pysqlite does not open a transaction before DDL by itself; without it, a failure halfway would leave a half-migrated file. |
| 50 | A database always holds at least one Envelope: "Compte par défaut" (CTO) is created when none exists, and the last Envelope cannot be deleted. | The first purchase must be possible without visiting Paramètres. |
| 51 | An Envelope's opening date is optional. When set, a purchase dated before it is refused, and so is an opening date later than one of its purchases. | Migrated and default envelopes have no known opening date; the oldest purchase stands in for it. |
| 52 | Envelope names are unique. | The CSV export and the purchase form identify an Envelope by its name. |
| 53 | ~~"Par actif / Par compte": both tables are rendered, CSS shows the chosen one, the choice is saved in localStorage.~~ Superseded by the selection (#78): the page of an Envelope shows what its subtotals said. The "Par compte" donut tab is gone too: the Envelope bar gives the values, and the share of the portfolio is under the "Valeur totale" of an Envelope (GitHub issue #13). | One control for the whole page instead of a switch per table. |
| 54 | Default exit tax per Envelope type, as of 21/11/2026: CTO 31.4 % (single rate); PEA and PEA-PME 31.4 % before 5 years, 18.6 % after; assurance-vie 30.0 % before 8 years, 24.7 % after; PER none. That is the 12.8 % PFU plus 18.6 % social charges, which stay at 17.2 % on assurance-vie; 7.5 % income tax on assurance-vie after 8 years. Sources (service-public.gouv.fr): F2329 (social charges 2026, checked 30/06/2026), F22449 and F2385 (PEA, PEA-PME), F22414 and F15274 (assurance-vie). The PEA rate after 5 years is the general 18.6 % of F2329: no page names it explicitly. Fees have no default. | Rates change (they did in 2026) and contracts differ: defaults are only suggestions, labelled "valeurs indicatives", and every value stays editable. Allowances (4 600 / 9 200 €), the 150 000 € premium threshold and the progressive-scale option are ignored, so the tax is an upper bound as long as nothing was sold (#75). |
| 55 | A fee left empty is no fee; an exit tax left empty is unknown, not zero ("—"); a total that includes it keeps the known part as a lower bound (#56). The exit tax is empty, a single rate, or a rate before + a threshold in whole years (1 to 30) + a rate after; the rate after applies from the anniversary of the effective opening date (28 February for an Envelope opened on 29 February). "Réappliquer les valeurs par défaut" sends the form as typed and shows it again with the exit tax of the type picked in it; it saves nothing, and fees stay (defaults have none). On a new purchase of a known Asset, an empty "Frais courants" keeps the stored value; emptying it when editing a purchase clears it. | A 0 € tax would read as "no tax", which no French Envelope has. |
| 56 | Estimated costs are shown, never subtracted from the P/L: "Coût annuel" and "Coût de sortie" in the expanded row of every Position and Consolidated position and a "Coûts estimés" card for the whole selection, with the breakdown of both in tooltips. An exit cost whose tax is unknown shows "—"; a total that misses some Envelope's tax shows the known part as a lower bound, "≥ X €", and its tooltip names those Envelopes. Lot sub-rows have no cost: costs belong to a Position. | An unknown tax is never negative, so the known part is a true lower bound; "—" everywhere would hide what is known. |
| 57 | On a new purchase or Sale, fees are suggested from the Envelope: max(order fee % x amount, minimum), plus entry fee % x amount on a purchase only, the € minimum converted at the FX rate of the form. Recomputed when quantity, price, rate, currency or Envelope change, until the user types in the field or clears it, which a validation error does not forget; never on an edited purchase or Sale. | The schedule is known; typing it again for every order invites mistakes. |
| 58 | Before migrating an existing database, `init_db` copies it to `backups/` next to it (`portfolio-v3-<date>-<time>.db`), then checks its integrity and the row count of every table. If anything is wrong, it does not migrate and the app does not start. The write lock is taken before the copy. Backups are never deleted. | A migration runs by itself at start-up: nobody would think of making a copy first. |
| 59 | A Lot has an Origin (standard, ESPP, RSU, DRIP) and an optional Market price. ESPP requires it; an RSU shows a single price, stored as both the Purchase price and the Market price; empty means "same as the Purchase price", hence no Discount gain. Schema 4 leaves it empty on existing Lots. | Inventing a market price for old Lots would be false data. |
| 60 | The ESPP discount (%) belongs to the Asset and is shown only on an ESPP purchase. It suggests the Market price, price paid / (1 - discount), until the user types one. Each Lot stores its own Market price. | One employer, one plan; changing the percentage must not rewrite past Lots. |
| 61 | The Discount gain is shown on the page of the Asset ("Gain de décote") and under the P/L of Lots, subtotals by origin and the "Plus-value latente" card ("dont décote"), in EUR at the purchase rate, and only when it is not zero. It is never added to the P/L. It covers the open quantity; the discount on the quantity sold is part of the Realized P/L, and is not shown apart. | The P/L is measured from the Purchase price: it already contains the discount. |
| 62 | The Latent exit tax leaves out the (positive) Discount gain of ESPP Lots, on the open quantity; in an Exit-taxed Envelope, on the quantity sold too (#280). A standard or DRIP Lot bought under the market gets no such treatment. | The ESPP discount is taxed as income at the purchase; taxing it again would overstate the Exit cost. Still an estimate, not a tax computation. |
| 63 | The origin filter (`/?origin=espp`) sits in the "Filtrer" menu, whose button names the active origin. It combines with the selection (#78): it reduces the positions table and adds a "Total filtré"; KPIs, donuts, "Vendre" and "Ventes et revenus" keep describing the whole selection (#71), and costs show "—". | Costs belong to a whole Position: sharing them by origin would look more precise than it is. |

## Selling

| # | Decision | Why |
|---|---|---|
| 64 | Sales live in `transactions` with `type='sell'` and a positive quantity. A Sale belongs to the Envelope of the Position it is sold from. On the same day purchases count before Sales; other ties follow the order of entry, and an edited row keeps its place. | The schema already allowed it: no migration. |
| 65 | The purchase fees of a Lot sold in part, and the fees of a Sale over several Lots, are shared by quantity. A Sale has its own FX rate; its cost stays at the rate of each purchase, so the Realized P/L has the same FX split as the Unrealized P/L. | Nothing is lost or counted twice between what is sold and what is left. |
| 66 | A Sale cannot exceed the Open quantity at its own date, nor be dated in the future. Every add, edit, move or delete of a Lot or a Sale is first simulated on the history of the Envelopes it touches, and refused if a Sale would then exceed it; the message names the first one. Everything else is allowed, including a new price, fee or FX rate on a sold Lot. | Never a short position; the rest is only a correction, and the Realized P/L rewrites itself. |
| 67 | Quantities closer than 1e-8 are the same: 0.1 + 0.2 bought is 0.3 sold. | Floats differ in the last digits; 8 decimals is the precision of the forms. |
| 68 | Should a Sale above the Open quantity exist anyway (inserted by hand), only the quantity held counts as sold, with its share of the proceeds. | The page must not crash, nor show a profit on shares never bought. |
| 69 | The Asset and the Envelope of a Sale are read-only: to change them, delete it and enter it again. | It would be another Sale, on another history. |
| 70 | A Closed position leaves the table, the donuts, the costs and the price refresh; its Sales stay listed and count in the KPIs. ~~A Lot sold in full cannot be reached in the interface.~~ Superseded by #116: it is on the page of its Asset. "Votre portefeuille est vide" means no transaction at all. | The dashboard is about what is held. |
| 71 | "Vendre" and "Ventes et revenus" ignore the origin filter: the menu of Envelopes gives whole Open quantities, and every Sale stays counted. | FIFO ignores the Origin, so a Sale has none. |
| 72 | "Ventes" lists the most recent Sale first. The Envelope bar shows the largest Envelope first, then those with only Closed positions or only Income, by name, at 0,00 €. | An emptied Envelope stays selectable, for its Sales and its Realized P/L. |
| 73 | In the Sale form, "Position ouverte" and "Tout vendre" give the Open quantity at the date typed, leaving out the Sale being edited. The unit price starts empty. | That is the limit the Sale is checked against. The price is the one on the broker's statement, not today's quote. |
| 74 | "Investi" covers the open quantity only. "Plus-value réalisée" and "Performance totale" appear with the first Sale. The realized % is measured on the cost of what was sold, the total % on the cost of everything ever bought (in an Exit-taxed Envelope, see #257), the realized FX % as in #31. With a foreign Sale, the card shows the FX part. | Before any Sale, the two cards would repeat the others or show zero. |
| 75 | Estimated costs cover the open quantity, and the Latent exit tax ignores the Realized P/L (superseded in an Exit-taxed Envelope by #260). ~~Once a Sale exists, its tooltip says so and no longer calls the tax an upper bound.~~ Superseded by 262: only a Sale outside an Exit-taxed Envelope counts. | ~~An Envelope taxed only at exit (PEA, assurance-vie) will also owe tax on gains already realized.~~ That tax is now estimated (GitHub issue #74). |
| 76 | Three key figures show at once, "Valeur totale", the Period gain and "Gain total"; the others wait behind "Plus de chiffres". Those are three to six cards: their number of columns depends on the width and on how many there are, so that they fill their rows. | With automatic columns, a card could sit alone on its row. |
| 77 | The actions of a Position are in one "⋯" menu, a native popover holding ordinary links and buttons (no `role="menu"`). With several Envelopes, "Vendre" is a list of them in that same menu. ~~Each Lot keeps its own edit and delete buttons in the expanded row.~~ Superseded by #118: they are on the page of the Asset. | The browser gives Escape, the return of the focus and the expanded state for free; `role="menu"` would need arrow keys. |

## Selection

| # | Decision | Why |
|---|---|---|
| 78 | One selection drives the page, Tous › Compte › Actif, and lives in the address with the origin filter: `/?envelope=2&asset=1&origin=rsu`. Every redraw reads it from there. `/` is "Tous", and nothing is saved. An Envelope without transaction, or an Asset without open Position there, falls back one level. | Opening the app starts at "Tous", while a refresh, a deletion or a new manual price keeps the selection. |
| 79 | With an Asset selected, the key figures and "Ventes et revenus" are about that Asset. The positions table and "Répartition" stay at the level above. | The table is where one switches to another Asset, and the allocation of a single Asset would always be 100 %. |
| 80 | From "Tous", the Sales of an Asset include those of its Closed positions in other Envelopes. | Otherwise its Total gain would miss what was realized there. For an Asset still held somewhere, "Tous" is then the sum of its Envelopes. |
| 81 | A click anywhere on a row works like its chevron. A click on the selected row collapses it and goes back up one level. "Modifier le prix actuel" opens a row without selecting it, and it stays open once the price is saved. | Selected and expanded are one state; typing a price is not a reason to change what the page is about. |
| 82 | A redraw keeps the clicked control at the same height on screen, and the Envelope bar scrolled where it was. When a refresh answers after something else was selected, or while that is still being asked for, its answer is dropped and the current selection is asked for again. | The row expanded before may collapse above the pointer. A refresh from Yahoo takes seconds: it would silently undo the selection. |

## History

| # | Decision | Why |
|---|---|---|
| 83 | Past closes and rates go into `price_history` and `fx_rates`, with a `source` ending in `-history`. The current price and rate ignore these rows, even when they are newer than the last live one. | No new table, hence no migration. "Dernier cours" and "périmé" behave as before, whatever the backfill did. |
| 84 | What is missing is worked out from the stored rows, never recorded. A fetch always runs from the first missing day to yesterday, so everything up to the last backfilled day is known to have been asked for. The days asked for in vain (holidays, a security Yahoo knows only since later) are remembered in memory: a restart asks once more. | The only thing a table would add is that one request. |
| 85 | Stored: every close of the last 3 months, before that the last of each week and of each year, the first one, and those of the days with a purchase or a Sale. Points that leave the 3 months are not deleted. | Without the close of the day itself, a purchase in mid-week would look like a gain or a loss until the Friday. |
| 86 | The browser asks for the backfill (`POST /history`) once the page is displayed; the background task and the cron command run it too. After a failure it waits `PRICE_TTL_MINUTES`, or the "Actualiser" button. | The page never waits for it, and no job queue is needed. |
| 87 | When the quoted unit of an Asset changes (pence or pounds), its stored prices are converted. When its ticker changes, its backfilled closes are dropped and fetched again. A history in another currency than the Asset is refused. | A curve reads all the rows with the Asset's one `price_scale`; one row in another unit would be a spike of 100 times. |
| 88 | On a curve, a close or a rate holds until the next one. An Asset without quotes (manual price, unknown to Yahoo, or before its first close) is worth the straight line between its known prices: purchases (Market price, otherwise Purchase price), Sales, typed prices. "Historique estimé" shows as soon as one such Asset, or a missing FX rate, is part of the Period displayed. | An Asset sold in 2022 should not cast doubt on this year's curve. |
| 89 | The last point uses the price and the rate the page shows today, however old, not the last backfilled close. | It must equal "Valeur totale", and what it gives as the gain "Gain total" (with the Income since #139). For the same reason, the page receives the amounts unrounded: rounded twice, one on half a cent showed another cent. |
| 90 | Purchases and Sales count from the end of their own day, and the day before each one is a point of the curve too. YTD starts from the last close of the previous year. | A purchase is then a step on both lines, not a slope over a week. |
| 91 | The whole curve of the selection is in the page (weekly points, then daily) and the browser cuts out the Period, saved in localStorage. An unknown saved Period falls back to YTD. | Changing the Period is instant and works offline; ten years are about 600 points. |
| 92 | While a history is fetched for the first time, the chart says so and draws nothing; for a few missing days, the curve stays and a line of text says it is loading. Then the chart is asked for again, with the Period gains (#102), not the dashboard. | A curve of estimates replaced seconds later would mislead; redrawing everything would close what the user opened meanwhile. |
| 93 | The text equivalent is a sentence on the chart and a table, "Voir les chiffres", of up to 13 dates evenly spread over the Period. The vertical axis does not start at zero, except with "Détailler" (#110). | Every point would be hundreds of rows. The two lines are read against each other; from zero, a year would look flat. |
| 94 | Dates are placed on a plain number axis of Chart.js, with ticks computed in `app.js`. | Its time axis needs one more library. |
| 95 | A failed request (price, rate or history) is tried once more after 1.5 s, at most 4 at a time, before it counts as a failure. A history may take 20 s instead of `HTTP_TIMEOUT_SECONDS`. | Yahoo fails now and then under several requests at once, and yfinance never retries. It also covers "database is locked", which yfinance raises when its brand-new cache is opened by several threads. |
| 96 | When the page is about to refresh today's prices, the past ones are asked for only once that answer is there. When some cannot be fetched, the chart names them with a "Réessayer" button. | Up to 16 requests at once made failures likelier. "Historique estimé" alone did not say that trying again could help. |

## Period gain

| # | Decision | Why |
|---|---|---|
| 97 | A purchase or a Sale counts from the end of its own day (#90). A first purchase inside the Period opens it, fees included. | Same convention as the curve. An Asset bought today has a percentage at once. |
| 98 | A Period performance is the gain divided by the value at the start plus everything bought since, fees counted (superseded in an Exit-taxed Envelope by #257). It replaces the average capital over the Period (Modified Dietz). | Since purchase, it is "Performance totale" and can be checked from the amounts on screen. The average capital of someone who bought regularly is far below what they put in, so its percentage was far above the gain they could see; it also soared after a large Sale (1 000 € sold for 1 020 € on 10 January showed about +236 % in late December). The price: the time the money was there no longer counts, and the proceeds of a Sale used to buy again count twice. |
| 99 | A price estimated for lack of quotes (#88) uses the purchases and Sales of the Asset in every Envelope, whatever is selected. | Otherwise the same fund had two past values, and the gains of the Envelopes did not add up to the one of "Tous". |
| 100 | The starting value is the one of the curve on that day. For an Asset with quotes, it is the last stored close, up to a week old beyond 3 months (#85). For one without quotes, it is on the straight line between its known prices (#88), not the last typed price. | The curve and the key figure must agree. With the last typed price, a year without typing any would put the whole gain in the week when one is typed. |
| 101 | The seven Periods are all in the page, computed by the server, and the browser shows the chosen one. | Like the curve (#91): changing the Period is instant, and the maths stays on the server (#167). |
| 102 | While a history is fetched for the first time, the gains that need it show "…". The answer then replaces the key figure, the cells and the percentages of the Envelope bar, with the chart, and nothing else. Selecting something else cancels it. | Same reasons as #92. An answer about the previous selection would show its gains under the new one. |
| 103 | The gain of a row is the one its selection shows: from "Tous", it includes what the Asset gained in the Envelopes where its Position is now closed. A row reduced to one origin, and "Total filtré", have none. | Consistent with #80. Sales ignore the Origin (#71), so what an origin gained over a Period is unknown. |
| 104 | The key figure says "historique estimé" when the starting value is estimated (#88); the rows and the bar do not. | The chart explains it; repeated on every line, it would be noise. |
| 105 | Each point of the "Performance" curve is the Period performance from the start of the Period to that day. With a first purchase inside the Period, the curve starts from 0 % the day before it. Days with nothing held nor bought since the start leave a gap; when there are no others, a sentence says so. | The last point is then the key figure by construction. The fees of the first purchase already count on its evening: starting there would not be 0 %. |
| 106 | The card is titled "Évolution", and the last view chosen is saved in localStorage, like the Period. | "Valeur dans le temps" named one view only. |
| 167 | `app/gains.py` alone works out the gains over time, the Total gain included: it is the gain "Depuis l'achat". It receives the holdings and all their Income, applies docs/adr/0002 itself, and adds the days a Period gain needs: `curves.py` only suggests days to draw. | Callers had to pass the linked Lots, the Income so far and the right days. Forgetting one gave a wrong gain without any error. |

## Share splits

| # | Decision | Why |
|---|---|---|
| 164 | The splits published by Yahoo, bonus shares included, are stored in `share_splits`. The stored closes stay as received; a past price is put in the unit of the quantities when it is read (`app/splits.py`). | Yahoo divides every close before a split. With bonus shares paid in cash, the quantity never changes: the starting value of a Period was too low, and the Compensation then counted the same gain twice. |
| 165 | Whether the purchases were corrected after a split is worked out from the prices typed with them: split by split, they were corrected if that brings the closes clearly nearer to them. Without a close that day (weekend, holiday), the last one is used. A ratio up to 1.05 is never judged; nor is one below 2 from an ESPP or DRIP Lot without its Market price. In doubt, the purchases count as left alone. | Both ways are legitimate: correcting the purchases, or entering the new shares at 0 €. Asking would be one more field to fill in and to forget. A discount, or the price moves of a day, look like a few bonus shares, never like a split in two; and bonus shares are entered at 0 €, not by correcting the purchases. |
| 166 | The splits are asked for once a day and after a restart, with the past prices. A failure keeps the known ones and is shown like a missing history. | Same rule as #84: only the memory of having asked is lost. |

## Net contributions and breakdown

| # | Decision | Why |
|---|---|---|
| 107 | "Versements" shows the Net contributions since the first purchase, as in "Valeur" and in the same colour, not only those of the Period; its tooltip and its table add what was put in since the start of the Period. It starts from zero the day before a first purchase. | Two curves with the same name must have the same values. |
| 108 | "Détailler" names the five largest by current value; "Autres (n)" holds the rest and, whatever their number, everything without an open Position any more: Assets sold, or emptied Envelopes. There is no button when it would show a single curve. | GitHub issue #16. What is sold is worth nothing today, so it has no rank. A single curve would be the total again. |
| 109 | The parts have the colours of "Par actif"; Envelopes, which "Répartition" does not show, take the same colours in the order of the bar. Each curve also has a number, written on it (several times where there is room) and in the legend. All the lines are solid. | Laid over each other, these colours fail the colour-vision check of #37, which only covers neighbours: the numbers tell them apart. Different dashes were tried, and made the chart harder to read. |
| 110 | In "Valeur" and "Versements", a negative part is stacked down from zero, the others up from zero. The line of the total is their sum. The axis then starts at zero, unlike #93. | Stacked on the others, a negative part would hide them, and no area could be read. |
| 111 | In "Performance", a part starts from 0 % the day before its own first purchase, not that of the selection, and ends on the percentage of its row or of its Envelope. "Autres" is one group: its gains together over its own purchases (over the base of each Envelope when it groups Envelopes, #257). | The curve and the key figure must agree (#105). An average of percentages would ignore the amounts. |
| 112 | The parts are in the page with the curve, computed by the server. "Détailler" stays on during a refresh of the same selection and when the origin filter changes; it is not saved. | Same reasons as #91 and #101. The filter does not change the chart. |
| 113 | With "Détailler", the table of "Voir les chiffres" has one column per curve and scrolls sideways on a phone, its dates staying in place. | An exception to #41: eight columns do not fit, and it is the text equivalent of the chart. |

## Page of an Asset

| # | Decision | Why |
|---|---|---|
| 114 | The page is `/assets/<id>`, "Fiche". Its key figures and its chart are those of `/?asset=<id>`: same computation, same templates. It always covers every Envelope, wherever it was opened from. | GitHub issue #17: the figures must be equal. One address per Asset; "Positions par compte" gives the part of each Envelope. |
| 115 | An Asset sold in full has a page too, reached from its rows on the "Ventes" page (#236), but still cannot be selected on the dashboard (#78). Its value is 0,00 € and its key figures say "Position soldée". | The dashboard has no row to select it from. |
| 116 | "Achats" lists every Lot with its quantity bought and what is left. Cost, value and P/L are about what is left, "—" on a Lot sold in full; so are the subtotals by Origin, which add up to the key figures. What a Lot earned once sold is in the P/L of the Sales. | A Sale spans several Lots: showing its P/L twice would invite adding it up twice. |
| 117 | "Positions par compte" also lists the Envelopes where the Position is closed, last, with their Period gain. | The Period gain from "Tous" includes them (#103): the column adds up to the key figure. |
| 118 | The expanded row keeps the quantity, the PRU, the last price, the costs and a link to the page. The "⋯" menu keeps its entries, with "Ouvrir la fiche" first; typing a manual price still works in the row. | GitHub issue #17. Everything removed from the row was first checked to be on the page. One difference: with an Envelope selected, the row had subtotals by Origin of that Envelope; those of the page cover them all, and "Filtrer" gives the others, without their FX split. |
| 119 | A form opened from the page carries `from_asset=<id>` and goes back there once saved or cancelled; opened from the dashboard, it goes back to "/" as before. A new purchase typed for another Asset leads to the page of that one. | An id rather than an address: nothing can make a form lead to another site. |
| 120 | Deleting the last transaction of an Asset from its page leads to the dashboard, and the confirmation says so beforehand. | Its page no longer exists. The Asset stays known for the purchase form, as before. |
| 121 | An unknown or malformed Asset, or one without any transaction, gives a 404 page with a link back to the dashboard. | An old bookmark or a link from another tab should not end on raw JSON. |

## Private mode

| # | Decision | Why |
|---|---|---|
| 122 | "Mode privé" (the eye in the top bar) hides every amount and every quantity, tooltips and confirmations included. Prices per share (last price, purchase price, PRU), percentages, dates and FX rates stay. | A quantity times a public price is an amount. A price per share says nothing of what is held. |
| 123 | An amount shown with its percentage leaves the percentage alone; any other becomes "•••", without a substitute such as a share of the portfolio. A hidden gain keeps its arrow and colour. | A column always means the same thing. The percentages already tell a gain from a loss. This is not the "€ / %" toggle back (#34): it hides, it does not choose a unit. |
| 124 | The "Valeur" and "Versements" curves stay, without figures on the axis; their amounts are "•••" in the tooltip, the legend and "Voir les chiffres". | Their shape without a scale does not give the amounts. |
| 125 | It protects from a glance or a screenshot, not from someone using the computer: the data of the charts is still in the page. The forms, Paramètres and the CSV export hide nothing. | One cannot type a hidden amount, and opening them is deliberate. |
| 126 | The choice is a cookie, not localStorage: the server writes "•••" itself, in the `money` and `qty` filters; the `price` filter, for prices per share, never hides. The server renews the cookie at each page. | No amount shows for an instant at load, and a new figure is hidden unless one decides otherwise. Safari drops a cookie set by a script after 7 days. |
| 127 | Switching loads the page again, except on a form, which keeps what was typed. A page shown again (another tab, "Back") checks the choice first. "Plus de chiffres" and "Détailler" close (#35, #112). | A redraw could be overtaken by a refresh asked for before the switch, with its amounts. |

## Income

| # | Decision | Why |
|---|---|---|
| 128 | Income is imported from Paramètres and from "Dividendes" (#154). The sidebar has no entry for it. ~~The "Revenus" section also leads to it once it exists.~~ Superseded by 240: the dashboard has no such section any more. | Importing is rare. |
| 129 | The preview writes nothing and asks for no FX rate. The file travels in the page, and "Importer" works everything out again: if the result differs from what was shown, the new preview is shown instead. | Nothing to store or clean up on the server, and nobody imports rows they have not seen. |
| 130 | An import is all or nothing for the rows it announces: one missing FX rate and nothing is saved. An invalid row, by contrast, is left out from the preview on. | A half-done import is hard to check. An invalid row is known beforehand. |
| 131 | Two rows are the same Income with the same Envelope, date, type, ISIN (or title without one), currency and net. Those already in the database are counted, not just looked for: accepting a duplicate once is enough. | GitHub issue #28: importing the same file again must add nothing, accepted duplicates included. |
| 132 | An Income is attached to an Asset only if its ISIN has a purchase in the same Envelope; otherwise it is saved without one, and attached with the first purchase entered later. With several listings, the preview asks. | An ISIN alone does not say which listing is held. |
| 133 | A Reinvested dividend is attached to an existing DRIP Lot of the same Asset and Envelope, at most 7 days and 1 % of the quantity apart; "Créer un autre achat" declines. Otherwise it creates its Lot, without fees, at the price of the file converted into the currency of the Asset. | A Lot already typed by hand would count twice. |
| 134 | A linked Lot is read-only except for its quantity: the new one is typed, and the price follows at constant total cost. | It covers a stock split without letting the Lot and its Income disagree. |
| 135 | Deleting the Income deletes the Lot it created, and only detaches one typed by hand. A linked Lot has no delete button. A deletion that would leave a Sale without shares is refused. | One place to undo an import, and nothing typed by hand disappears with it. |
| 136 | ~~Until the gains include Income, "Revenus" says "non compris dans les gains", and the Lot of a Reinvested dividend counts in the Net contributions like a DRIP Lot typed by hand.~~ Superseded by 139 (GitHub issue #29). | Changing one without the other would have made the gains wrong. |
| 137 | The export of the Income has the columns of the import. The shares and the price of a Reinvested dividend come from its Lot. | It can be imported again, here (0 rows) or in an empty copy. After a split, it holds the corrected quantity. |
| 138 | The dividends demo has its own database, script and providers, and a frozen date accepted only with them. It ignores the environment and never overwrites. Its past prices are flat. | The expected figures depend on the date, and a frozen date on real data would be wrong without anyone noticing. |
| 139 | The gains include Income as docs/adr/0002 says. The part "reinvested" is the cost of the linked Lot on its own date, not the net amount on the payment date. | An attached Lot may differ by a few cents and a few days from its Income. This way the Total gain, the Period gain since the first purchase and the last point of the chart are equal to the cent. |
| 140 | Income paid before the first purchase of the selection counts in "Depuis l'achat", and in the other Periods that contain its payment date. The chart still starts at the first purchase. | Interest can come first. Leaving it out would break the equality above; before it, there is nothing to draw. |
| 141 | An Envelope that only has Income has Period gains in EUR, but no percentage and no chart. "Performance totale" shows "—" when nothing was bought. | Its Total gain is not zero, so "Gain YTD: 0 €" would be wrong; there is no capital to compare it with. |
| 142 | "Performance totale" shows as soon as there is a Sale or some Income. | Without either, it repeats the unrealized P/L. |
| 143 | "Dont revenus" is in the tooltip of the "Valeur" view and in its table, and only when there is Income. On a phone, that table then scrolls sideways like the one of #113. | That view is the one read as a gap between two lines. Its five columns of amounts do not fit in 390 px. |

## Expected dividends

| # | Decision | Why |
|---|---|---|
| 144 | `dividend_events` holds what the provider publishes and nothing else, rewritten at each refresh. The plan, the quantities, what is settled and the statuses are derived on every read (`app/dividends.py`). | GitHub issue #30, and the reasons of docs/adr/0001: a Lot or an Income edited later cannot leave a stale status. |
| 145 | The past dividends and the announcement are two requests. When only the announcement cannot be fetched, the past is updated and the known announcement stays; when Yahoo answers that there is none, it is removed. | Yahoo's calendar is the more fragile of the two, and has nothing for the ETFs tried. "Unknown" is not "withdrawn". |
| 146 | The amounts are in the currency of the quote, in pounds for a quote in pence, unless Yahoo states another one for a dividend. The rate of that currency is then fetched with the dividends. | yfinance passes on such a currency when Yahoo gives one: ignoring it would convert the amount wrongly. |
| 147 | The payment date of an announcement is kept once the dividend is past, and ignored when it is before the Ex-dividend date. | The past dividends have no payment date; Yahoo's calendar can still show the payment of the dividend before. |
| 148 | An Ex-dividend date and a projection are paired closest first. A monthly payer that Yahoo has known for exactly 12 months therefore misses a month: 10 June, without a projection of its own, replaces the one of 10 July, 30 days away. | A date never takes the projection that another one matches better. The gap closes by itself with the 13th dividend. |
| 149 | A payment only settles an Ex-dividend date on which the Position was held the day before. | After selling, a late payment belongs to the last dividend one was entitled to, not to the next one of the company. |
| 150 | A dividend whose amount or FX rate is unknown stays listed, without an amount in EUR, and is left out of the totals. | A new payer can announce a date before any amount exists. Zero would be wrong. |
| 151 | A failed dividend request is counted by `python -m app.refresh`, but does not change its exit code, like a missing history. | What was stored stays in use; an Asset without Yahoo data would otherwise fail every night. A missing current rate does count (exit code 1), as for the prices. |
| 152 | An Asset whose price is typed by hand is not asked for and expects nothing, even with a ticker. | Its ticker is not trusted for the price either. |
| 153 | A cancellation, like any payment, goes to the closest earlier Ex-dividend date. One that arrives after the next Ex-dividend date is therefore charged to that one. | Nothing in the file says which payment is cancelled. |

## "Dividendes" page

| # | Decision | Why |
|---|---|---|
| 154 | The page is `/dividendes`, second in the navigation. Its four key figures always cover everything; the filters are those of the history and its chart, and live in the address. | GitHub issue #31. A figure that says "au total" must not depend on a menu further down. |
| 155 | "En attente" comes before the plan. | It is short, already late, and may call for an action: importing a file or asking the broker. |
| 156 | A month of the plan is that of the Ex-dividend date, even when the payment date is known. Months without anything are left out of the detail; the chart shows them (#164). | The payment date is rarely known: mixing both would put two dividends of the same kind under different rules. |
| 157 | "Estimé" is under the amount per share, the status is about the date alone ("Date confirmée", "Date estimée"). | A confirmed date does not make the amount certain (GLOSSARY.md), and the amount per share stays visible in Private mode. |
| 158 | A row without an amount in EUR (#150) shows "—", and the totals say how many they leave out. A month without any amount shows "—". The Position still counts in the cost of the yield. | The rule is "at least one row in the plan". The yield is then understated, and the note says why. |
| 159 | The chart has one bar per year, years without Income included. The six Envelopes that received the most have a colour each, in that order; "Autres (n)" holds the rest. A filter never changes a colour. | Same palette and limit as "Répartition" (#37). A missing year would look like continuous Income. |
| 160 | ~~The history has no delete button.~~ Superseded: each row can be deleted there (#238, GitHub issue #66). | ~~Deleting an Income may delete a Lot: it stays beside the gains it changes, on the dashboard and on the page of the Asset.~~ The dashboard lists no Income any more (#240). |
| 161 | A refresh is due per Asset, 24 hours after its last request. The time of a request that failed, or that found nothing, is in memory only. | An Asset for which Yahoo has nothing would otherwise be asked for at each opening. A restart asks once more, as for the histories. |
| 162 | After a failure, an Asset or a rate is asked for again when the page is opened `PRICE_TTL_MINUTES` later, or at once with "Réessayer" or "Actualiser". | Same rule as the prices. A rate that is not of today is due too: the plan is said to be at the rate of the day. |
| 163 | The refresh replaces the key figures, "En attente" and the plan, never the history. | Yahoo never creates Income. A filter chosen meanwhile is not lost. |
| 164 | The plan opens as a chart, one bar per month, "Rien" when nothing is expected. "Afficher le détail" shows the table, closed by default; the choice is in memory, like "Plus de chiffres". | GitHub issue #38. The rhythm of the year is read first. The refresh replaces this part of the page without closing the table. |
| 165 | Opened in the middle of a month, the chart has 13 bars: its first and last months are partial. | The 12 months start tomorrow and touch 13 calendar months. Leaving one out, or adding two together, would not match the key figure or the detail. |
| 166 | This chart is HTML and CSS, not Chart.js. On a narrow page its bars lie down. | The amount of each month is written on it, for a screen reader too, at any width. The server hides the amounts in Private mode, and nothing is needed from the CDN. |
| 167 | An estimated amount is hatched, and "estimé" in the tooltip. It is about the amount, not the date (#157). | A colour already means an Envelope, and colour alone is not enough. |
| 168 | Both charts rank the Envelopes together: by Income received, then those that only expect a dividend, by amount expected. | An Envelope has one colour on the page, even before its first Income. |

## Interface language

| # | Decision | Why |
|---|---|---|
| 169 | The language is set once per request, in a context variable read by `t()` and the formats. No cookie or an unknown value means French, whatever the browser asks for. A full page renews the cookie with the value it holds, a fragment does not. | GitHub issue #50. Passing the language down every call would touch all the services. A refresh takes seconds: its answer would undo a language chosen meanwhile. |
| 170 | A request from a page asks for its fragments in the language of that page (header `Pecule-Language`), and a form says in a hidden field which language it was shown in. | The choice may change in another tab. `1,234` must not be read as 1.234 by one and 1234 by the other. |
| 171 | A refused form is shown again in the language it was shown in; the cookie keeps the newer choice. | The typed values are written back as typed: they only make sense in that language. |
| 172 | A failure of a price or a rate is kept as its text and values, and translated when shown. | It outlives the request that saw it. |
| 173 | A sentence is one entry of the catalogue, with placeholders. A count of zero can have its own sentence ("aucun achat"). The legal names of the Envelope types are not translated. | Words glued together do not translate, and French and English do not agree on the plural of zero. |
| 174 | The formats and the reading of typed numbers of the script are in `static/js/format.js`, tested with Node against the server. Without Node the test is skipped; the app never needs it. | The live calculations of the forms must agree with the server, and there is no build step. |
| 175 | A text without a translation fails the tests, and so does an accented French text written outside `t()`. A second test reads every page, empty and error states included, and looks for French words. | GitHub issue #51: a page is never half translated. The catalogue alone cannot see a text that bypasses it. |
| 176 | The setting is a form with two buttons, posted to `/settings/language`, which sets the cookie and shows Paramètres again. An unknown language is ignored. | It applies at once, without JavaScript too, and Safari forgets after 7 days a cookie set by a script. |
| 177 | A page with figures, or Paramètres, that "Back" shows in the former language is loaded again. A form is not. | A form keeps what was typed, and is read in its own language (#170). |
| 178 | "PRU" is "Average cost" in English, "Titre" is "Asset", "{n} revenus" is "{n} income entries". The names of the exported files stay in French. | GLOSSARY.md has no term for the first, avoids "security", and "income" has no plural. The issue wants the same export in both languages. |
| 179 | Names are sorted capitals and accents aside, by the server too ("alpha", "Beta", "Éclair"). | GitHub issue #51. French and English agree on that order; the order of the character codes put "Éclair" after "Zed". |

## Imports from CSV files

GitHub issue #39.

| # | Decision | Why |
|---|---|---|
| 180 | One format per kind of data, the one of its export. A template is the same file without the technical columns. `/import/envelopes` and `/import/transactions` work like the Income import (#129, #130). | Nothing else to learn, and an export is a backup that can be restored. |
| 181 | The separator is read from the header. With semicolons, decimal commas and dd/mm/yyyy dates are read too, for the three imports; with commas, they are refused. The encoding stays UTF-8 only. | A French Excel saves all three together. With commas, 05/06/2026 may come from an American Excel. Guessing an encoding would save wrong names silently. |
| 182 | Besides `manual_price` and `price_scale`, the transactions export gains `typed_prices`: every price typed for an Asset without quotes, by date, on its first row. | The issue names two columns, but also asks for the same key figures after a round trip: no provider can give a typed price back, and the gains of a Period depend on the older ones. |
| 183 | The example rows of a template have the Envelope "EXEMPLE - ligne a supprimer", and are refused as such. | Recognised by what must be changed anyway. Without accents, whatever a spreadsheet does to them. |
| 184 | Two transactions are copies with the same Envelope, ISIN, exchange, type, Origin, date, quantity, price and fees, not the FX rate. ~~Rows of one file with different `transaction_id` are not copies of each other, but are still compared with what is stored.~~ Superseded by 263 to 265: copies are counted. | The rate may be left empty in the file. Two identical orders of one day must survive a round trip without a click, and the same file twice still adds nothing. |
| 185 | A known Asset keeps its properties, whatever the file says, and only gains the typed prices of the days it lacks; another currency for the same listing is refused. A new one is described by its first row with a ticker. | Importing an old file must not undo a correction. The row that holds the typed prices may have been blocked the first time. |
| 186 | Sales are taken from the oldest, and only those in excess are refused. A Sale that would leave a stored one without shares is refused too. | The other rows can still be imported, and no stored Sale is ever left oversold. |
| 187 | A new Asset without a ticker on any row is one whose price is typed by hand. | Nothing can be fetched without a ticker, and older exports do not have `manual_price`. |
| 188 | An Envelope whose name is taken is never imported: left out when identical, refused otherwise. A duplicate cannot be accepted. | Names are unique (#52), and changing an Envelope by importing would be a surprise. |
| 189 | The "Compte par défaut" of a new database, alone, empty and unchanged, is replaced by the Envelopes of the file. The preview says so when it disappears. | A database always has one (#50): after a round trip, it would be an extra Envelope that nobody created. |
| 190 | After a round trip, a DRIP Lot is attached to its Reinvested dividend, no longer "created" by it. | Both are in the files, and the Lot comes first. Deleting the Income then keeps the Lot (#135). |

## Tax report

GitHub issue #40. The rules were read in December 2026, for the income of 2025.

| # | Decision | Why |
|---|---|---|
| 191 | Flat tax: 12.8 % of income tax. Social charges of 18.6 % on the gains of 2025, and of 17.2 % on its dividends and interest. | [Service-Public F2329](https://www.service-public.gouv.fr/particuliers/vosdroits/F2329). The law of 30 December 2025 raised the CSG on income from assets from 2025, and on income levied at source from 1 January 2026 only. The page of the law itself could not be opened, and no official page says it in as many words for the gains of 2025: the report states both rates under "À vérifier". |
| 192 | Taxable gain at the weighted average price, with purchase fees; a Sale does not change it. Sale fees are deducted, and each amount in a foreign currency is converted at the rate of its own day. | [BOI-RPPM-PVBMI-20-10-20-40](https://bofip.impots.gouv.fr/doctrine/BOI-RPPM-PVBMI-20-10-20-40), whose example (103 then 105, gains of 1 050 and 600) is a test. Fees: BOI-RPPM-PVBMI-20-10-20-10 § 40 and -20-10-10-10 § 260. FX: -20-10-10-10 § 20 and -20-10-20-20 § 170. |
| 193 | One average per ISIN and per Envelope: two listings share it, two Envelopes do not. Purchases before Sales on the same day. | Same page, § 40: the administration accepts one average per intermediary, which is what a broker reports. Listings of one ISIN are the same security. |
| 194 | An ESPP Lot costs its Market price, an RSU or DRIP Lot its unit price. | The discount is taxed as a salary, so it would be taxed twice. BOI-RPPM-PVBMI-20-10-20-20 says so for options (§ 160) and free shares (§ 370), not for an ESPP: the report asks to check. |
| 195 | Losses lower gains only: first those of the year, then the typed ones. They never lower dividends. | [BOI-RPPM-PVBMI-20-10-40](https://bofip.impots.gouv.fr/bofip/2841-PGP.html/identifiant=BOI-RPPM-PVBMI-20-10-40-20250410): ten years. One total is typed, not one per year: the oldest are for the owner to drop. |
| 196 | Dividends and interest are declared gross. The credit is the foreign tax withheld, up to the treaty rate and to the French tax. No credit for a country without a known rate. | Notice 2047-NOT (income of 2025), which lists the rates per country. What is above them is claimed from the foreign State, not from France. The report says how much gave no credit. |
| 197 | The country of a dividend is the one that starts the ISIN; interest without an ISIN has that of its Envelope. | It is what the imported files hold. A depositary receipt (an American ISIN for a foreign company) is therefore wrong, and to correct by hand. |
| 198 | 2DC: shares of France or of a treaty country. 2TS: funds, ETFs, other countries. 2TR: interest. A Compensation goes in no box and is listed apart. | Same notice. The difference between 2DC and 2TS changes nothing at the flat rate. A Compensation follows what it compensates for, which the file does not say. |
| 199 | Boxes 2AB, 3VH, 8PL and 8TT are marked "numéro de case à vérifier". | The site of the tax authority was under maintenance: their use could not be read in an official document. The others were. |
| 200 | Every Envelope held outside France, of any type, is one form 3916 – 3916 bis, even without a transaction. | [BOI-CF-CPF-30-20](https://bofip.impots.gouv.fr/bofip/580-PGP.html/identifiant=BOI-CF-CPF-30-20-20210526), [Service-Public A18891](https://www.service-public.gouv.fr/particuliers/actualites/A18891) (box 8UU). An Envelope has no closing date in Pécule: the report says that a closed account counts too. |
| 201 | The country of an Envelope is optional, never guessed. Without it, the Envelope counts as held in France and the report is incomplete. It is the last column of the export; an older file without it still matches. | A broker's name does not tell where the account is held. |
| 202 | The personal amounts (two for France, eleven for the Netherlands: 216, 358) are typed on their own page and stored per country and year. Empty is not zero. They are not in the CSV exports. | A missing amount must not block the report, nor be taken for none. The three exports rebuild the portfolio; the backup holds the rest. |
| 203 | Country and year are in the address, and remembered in two cookies for a year. By default, the last full year with rules (223). | Like the Interface language (#169). |
| 204 | The printable page is a page of its own: light, unfolded, and it hides nothing in Private mode, like the CSV. | It is a download. No dependency makes the PDF: the browser does. |
| 205 | ~~The Netherlands can be chosen, and says that its rules are not there yet.~~ Superseded: it has its report, see 211 to 227. | GitHub issue #41 added it. |
| 206 | ~~A split has no treatment of its own: once the purchases are corrected as Pécule asks, the average follows.~~ Superseded by 270 for a recorded split (GitHub issue #76); still true of corrected purchases. Shares received for nothing lower it. RSU and DRIP Lots join the same average as the others. | BOI-RPPM-PVBMI-20-10-20-40 § 120 does so for bonus shares. The pages read say nothing of a plain split, nor of whether employee shares are kept apart: to check if both were sold in one year. |
| 207 | A box is never negative. Cancellations above what was received lower neither another box nor the tax, and the report states them. | Income of an earlier year that is taken back is corrected on the return of that year; which year it was is not in the file. |
| 208 | An Income or a transaction without its FX rate counts as in EUR, and makes the report incomplete. | Same fallback as the rest of the app, but here it has to be seen. |
| 209 | A dividend whose security was never bought in its Envelope takes the type of the same ISIN in another one. When Pécule does not know it at all, it is counted as a share and marked "type inconnu, à vérifier". | An ISIN does not tell a share from a fund. The tax is the same, only the box changes. |
| 210 | The credit boxes hold the sum of their rows. When cancellations make the estimate deduct less, the report gives both amounts. | The rows must add up to the box, and nothing says which one to lower. |
| 228 | On the page, the Sales, the Income received and the official sources are folded behind "Afficher le détail", whatever their length; the number of rows and the total stay beside the title. "À vérifier" stays open. | GitHub issue #70. They are reference material; what is to be checked can change what is declared. The printable page is as before (#204). |
| 229 | The total of the Sales is their net gain before the losses of earlier years ("Total des ventes"), that of the Income is gross. | They are the sums of the rows behind the button. The taxable amounts are in the key figures. |
| 230 | The Compensations fold too, but the sentence saying that they are in no box stays visible. | They are Income received (GLOSSARY.md), and nobody should miss that they are left out. |
| 231 | These folds are native `<details>` that keep their own state, not the `ui` store. A link to a folded part opens it first, from the address too. | Nothing replaces these parts while the page is open, unlike the plan (#164). They work from the keyboard and without Alpine. |

### France, income of 2020 to 2024

GitHub issue #61. The rules of each year were read in December 2026. What is not here is as in 2025.

| # | Decision | Why |
|---|---|---|
| 335 | Income tax of 12.8 % and social charges of 17.2 %, on gains, dividends and interest alike, for each year from 2020 to 2024. The two notes of the report on two social rates only show for 2025. | Help pages of the official simulator of each year, for [gains](https://simulateur-ir-ifi.impots.gouv.fr/calcul_impot/2021/aides/gains.htm) and for [dividends and interest](https://simulateur-ir-ifi.impots.gouv.fr/calcul_impot/2021/aides/capitaux_mobiliers.htm) (2021 in the address is the income of 2020, and so on to 2025). |
| 336 | The rates per country are those of the notice 2047-NOT of each year, read in full. In the code, a year is written as its differences with the next one. A country whose notice gives two rates, or a rule of its own, gives no credit, as in 2025; except Israel (10 % on interest, the 5 % being for sales on credit) and Russia (15 %, the 10 % needing 76,224.51 EUR invested). | Notices of [2020](https://static.impots.gouv.fr/tdir/static/2026-03-30T16:36:08Z/aide/notices/notices2020/2047/notice2047.pdf), [2021](https://static.impots.gouv.fr/tdir/static/2026-03-30T16:36:08Z/aide/notices/notices2021/2047/notice2047.pdf), [2022](https://static.impots.gouv.fr/tdir/static/2026-03-30T16:36:08Z/aide/notices/notices2022/2047/notice2047.pdf), [2023](https://static.impots.gouv.fr/tdir/static/2026-03-30T16:36:08Z/aide/notices/notices2023/2047/notice2047.pdf) and [2024](https://static.impots.gouv.fr/tdir/static/2026-03-30T16:36:08Z/aide/notices/notices2024/2047/notice2047.pdf). Those of 2020, 2021 and 2022 give the same rates. |
| 337 | What differs from 2025. 2020 to 2024: Kosovo (15 % on dividends) and Sri Lanka (a rule of its own), which the notice of 2025 lists too but its rules here do not: that report was not to change. 2024: no Moldova. 2023: Greece 12.8 % on dividends (14.7 % of the net) and 10 % on interest, Denmark without a treaty (338). 2020 to 2022: no Colombia, Kyrgyzstan 10 %, no rate for the interest from Chile (4 or 5 %) nor from Thailand (nothing said) and the Netherlands ("obligations participatives" only), Philippines 10 % on dividends, and Malawi and Zambia, taxed in France only. | Same notices. Kazakhstan does not change: its table says 17.7 % until 2022, but its text stops the credit at 10 % of the gross. The same for the dividends of the Philippines, whose text says "à 10 ou 15 % du montant brut des dividendes ou intérêts" and is gone from 2023. For Kyrgyzstan, [BOI-INT-CVB-KGZ](https://bofip.impots.gouv.fr/doctrine/BOI-INT-CVB-KGZ) says 15 %: the lower one is kept. Montenegro is printed "176 %", for 17.6 %. |
| 338 | Until 2023, the Danish tax on a dividend or on interest is credited in full, up to the French tax on the same income (30 %). From 2024, the treaty applies: 15 % on dividends, nothing on interest. | Decided by the owner, against the first wording of the issue (no credit in 2023). Denmark had no treaty from 2009 to 2023, but [BOI-INT-CVB-DNK, version of 28 July 2016](https://bofip.impots.gouv.fr/bofip/987-PGP.html/identifiant=BOI-INT-CVB-DNK-20160728) (§ 170 to 200), in force until 21 May 2025, gave a credit equal to the tax paid "conformément à la législation danoise", social charges included in the French tax that limits it. A part that Denmark pays back is not a tax paid: Pécule does not know it. |
| 339 | A share of a company of the European Union goes in 2DC, with or without a treaty. | Notices of every year. It matters for Denmark until 2023. |
| 340 | When a treaty stopped within a year, the payment date decides: Russia on 8 August 2023, Burkina Faso on 8 November 2023, Mali on 5 March 2024, Belarus on 1 June 2024, Niger on 5 June 2024. From that day on, no credit; the report counts these rows and says that a credit is still possible. | BOI-INT-CVB-[RUS](https://bofip.impots.gouv.fr/doctrine/BOI-INT-CVB-RUS) (§ 70), [BFA](https://bofip.impots.gouv.fr/doctrine/BOI-INT-CVB-BFA), [MLI](https://bofip.impots.gouv.fr/doctrine/BOI-INT-CVB-MLI), [BLR](https://bofip.impots.gouv.fr/doctrine/BOI-INT-CVB-BLR) and [NER](https://bofip.impots.gouv.fr/doctrine/BOI-INT-CVB-NER). What counts there is when the dividend was decided (Russia) or earned, which Pécule does not know. |
| 341 | After that day, a share from Russia or Belarus stays in 2DC, one from the three others goes in 2TS. | Russia and Belarus suspended some articles only, and count as countries with a treaty in 2025 too. The box changes nothing at the flat rate. |
| 342 | Boxes 2DC, 2TS, 2TR, 2AB, 3VG, 3VH and 8VL are confirmed for the five years; 8UU and 8TT for 2022 to 2024, and marked "numéro de case à vérifier" for 2020 and 2021. There is no box 8PL. | [Simulator](https://simulateur-ir-ifi.impots.gouv.fr/calcul_impot/2021/complet/index.htm) of each year, and the brochures of [2023](https://web.archive.org/web/20230512013733/https://www.impots.gouv.fr/www2/fichiers/documentation/brochure/ir_2023/pdf_integral/Brochure-IR-2023.pdf) (an archived copy), [2024](https://www.impots.gouv.fr/www2/fichiers/documentation/brochure/ir_2024/pdf_integral/Brochure-IR-2024.pdf) and [2025](https://www.impots.gouv.fr/www2/fichiers/documentation/brochure/ir_2025/pdf_integral/Brochure-IR-2025.pdf). Those of 2021 and 2022 are no longer online. |
| 343 | The weighted average price, the fees, the FX rate and the ten years of the losses are those of 2025. | The versions of the BOFiP pages in force from 2020 to 2024 say the same. |

### Netherlands (box 3)

GitHub issue #41. The rules were read in December 2026, for the wealth of 1 January 2026.

| # | Decision | Why |
|---|---|---|
| 211 | Rates of 2026: 6.00 % on investments and other assets (final), 1.28 % on savings and 2.70 % on debts (both provisional until early 2027, and marked so). Tax of 36 %, allowance of 59,357 EUR and debt threshold of 3,800 EUR per person, both doubled with a tax partner. | [Berekening box 3-inkomen 2026](https://www.belastingdienst.nl/wps/wcm/connect/nl/box-3/content/berekening-box-3-inkomen-2026). The 7.78 % and the lower allowance found elsewhere are those of the first draft of the budget. The page already published for 2027 is not used: ~~no 2027 report for now~~ the report of 2027 holds the main home only (#344). |
| 212 | The Notional return is rounded to whole euros at each step, to the advantage of the taxpayer, and the taxed share is cut at two decimals. | It gives every 2026 example of that page to the euro; they are tests. Another official page (fisin2026) ends 2 EUR higher on its own example, because it rounds two steps the other way. |
| 213 | Actual return = value at the end - value at the start - purchases + Sales + gross income + interest on savings + return of other assets - interest paid on debts. No allowance, no fee deducted (but a Fee in units does lower it, #275); a negative total counts as zero and is not carried over. | [Wat is mijn werkelijk rendement?](https://www.belastingdienst.nl/wps/wcm/connect/nl/box-3/content/wat-is-mijn-werkelijk-rendement) and [its worked examples](https://www.belastingdienst.nl/wps/wcm/connect/nl/box-3/content/rekenvoorbeelden-berekening-werkelijk-rendement), one of which is a test. A purchase is a deposit, a Sale a withdrawal. |
| 214 | The value on 1 January is the quantity held on 31 December at the last close of the year, and at the last FX rate of the year. | [Bezittingen en schulden](https://www.belastingdienst.nl/wps/wcm/connect/fisin/fisin2026/bezittingen_en_schulden_box_3_): the closing value of 2025 for a share listed in Amsterdam. The same is done for the other exchanges. For currencies it asks for the ECB rate of 1 January, a day without one: the last published stands for it. |
| 215 | A close or a rate more than 7 days old does not stand for the day: it is named as missing, and the Position is left out of both returns (of the Actual return only, when it is missing at the end). A price typed by hand is used whatever its age, and its date is shown. | Zero would invent a loss, then a gain. A fund without a listing has no better value than the last one typed. |
| 216 | Seven optional details per year (eleven since #358) instead of the four of the issue: the interest on savings, the return of other assets and the interest on debts were added. Each is only asked for when its amount is not zero. | Without them, the Actual return of someone with savings would be too low, and the comparison wrong. |
| 217 | Every Envelope counts: PEA, PEA-PME, assurance-vie, and PER, which the report asks to confirm. | No official page about the French wrappers was found. Shares, funds and capital insurance are assets of box 3 whoever holds them; a pension whose premiums are deductible belongs to box 1, and nothing says whether a PER is one. |
| 218 | Employee shares count once vested, as a Lot. An ESPP purchase of the year enters at its Market price. | No official page about unvested shares was found, and Pécule does not hold them. The discount is taxed as a salary: it is not a return as well. |
| 219 | Dividends count gross. The foreign tax credit stops at the treaty rate and at the box 3 tax; the Dutch dividend tax may be paid back. A dividend is Dutch when its ISIN starts with NL, and its credit stops at 15 % ([rate](https://www.belastingdienst.nl/wps/wcm/connect/bldcontentnl/belastingdienst/zakelijk/winst/dividendbelasting/als_u_dividend_uitkeert/als_u_dividend_uitkeert)): beyond, it is the tax of another country. The page says that a proportional limit is not applied. What a credit exceeds is carried to a later year, which Pécule does not track. | [Formulier Opgaaf werkelijk rendement](https://fiscaaldienstverleners.belastingdienst.nl/actueel/vraag-en-antwoord/formulier-opgaaf-werkelijk-rendement/), and [Verdragsstaten IB 2026](https://download.belastingdienst.nl/belastingdienst/docs/verdragsstaten_ib_ingezetenen_ib4001z61fd.pdf) for the rates per country. The proportional limit comes from [Te verrekenen belasting](https://www.belastingdienst.nl/wps/wcm/connect/fisin/fisin2026/te_verrekenen_belasting), whose only example is about a pension. Article 25 of the decree (Besluit voorkoming dubbele belasting 2001), read on an unofficial copy, stops at the whole box 3 tax instead, but seems to cover some countries only: the question stays open. Withholding on interest gives no credit here: only the rates on dividends were copied. |
| 220 | Every Income counts, interest and Compensations included. | The Dutch rules tax all that the wealth earned, whatever its name. |
| 221 | The report compares both taxes and says which is lower, as a fact. | The choice belongs to the taxpayer, and this is no tax advice. |
| 222 | With a tax partner, the tax is that of both together. | How they share it changes the total by the rounding only. |
| 223 | The tax page opens on the last full year, or on the latest year with rules when that one has none. | In 2026, the Dutch page would otherwise open on 2025, which has no report. |
| 224 | No box 3 rules after 2026 (the main home has those of 2027: #344). The reform is now announced for 1 January 2029. | [Rijksoverheid](https://www.rijksoverheid.nl/themas/werk/inkomstenbelasting/plannen-werkelijk-rendement-box-3), read in December 2026. Other official pages still say 2028. |
| 225 | In Private mode, the share of the wealth that is taxed is hidden; the allowance and the debt threshold are not. | An exception to 122: beside the allowance, that share gives the wealth. The two amounts are written in the law. |
| 226 | The last price and the last rate of a past year are replaced by the close when they were read on that very day. Not while they are the current price of an Asset still held. | An exception to 83: a price read during the session of 31 December would value the whole portfolio on 1 January. The other days only draw a curve. |
| 227 | The interest on savings may be negative: it holds the FX result of the accounts in another currency. | The questions on the form "Opgaaf werkelijk rendement" count that result, a loss with a minus sign. |

## History lists (Sales and Income)

GitHub issue #66.

| # | Decision | Why |
|---|---|---|
| 233 | Beyond 10 rows, "Ventes" and "Dividendes" group their list by year; the last year that has rows starts open. What is open is in the `ui` store, like "Plus de chiffres": a filter or a deletion keeps it, a page load forgets it. "Ventes" and "Revenus" of the page of an Asset follow the same rule. | GitHub issues #66 and #68. The dashboard has no list any more (239). |
| 234 | Above 860 px, a list is a table whose headers stay under the top bar. Up to 1240 px, the Envelope goes under the name of the Asset. Up to 860 px, a row takes two lines, as on a phone. | Headers need columns. Beside the sidebar, a list at 800 px is hardly wider than on a phone. |
| 235 | On two lines, the name of the Asset is between the date and the amount, cut with "…". The amount of a Sale is what it brought, after fees, in EUR; that of an Income is its net, in its currency, as in the table. | The issue names the date and the amount only: on a list of several Assets, one could not tell the rows apart. Quantity and unit price are one tap away. |
| 236 | "Ventes" (`/ventes`) marks "Portefeuille" in the navigation. Its forms go back there with the same filters: they carry ids (`from_sales=1&envelope=2`), not an address. | Same rule as the page of an Asset: nobody can make a form lead to another site. |
| 237 | A filter without any row left stays, and a sentence says that nothing matches. Only an Envelope or an Asset that does not exist, or what is not a year, is ignored. | After deleting the last row of a filter, the whole list would appear under an address that says otherwise. |
| 238 | After a deletion on "Dividendes", the whole page is redrawn. A refused one scrolls to its message, on every page. | An Income changes the key figures, the plan and the chart. The message is at the top, far from a row at the end of a list. |
| 256 | Up to 860 px, "En attente" and the detail of the plan have the two lines of 234: the Ex-dividend date, the name and the gross amount, then the Envelope and the status. Payment date, amount per share (and whether it is estimated) and quantity are one tap away. | On a phone, each Expected dividend was a card of eight figures. The status stays visible: it says what to do. |

## A lighter dashboard

GitHub issue #67.

| # | Decision | Why |
|---|---|---|
| 239 | The dashboard ends with "Répartition", then "Ventes et revenus": one line for the Sales, one for the Income. No history is listed there. Both links open the page with the same Envelope and Asset. The origin filter does not reduce them (#71), and is not in the links. | The list of the Income was two thirds of the page, above "Répartition". The figures of a line must be the totals of the page it opens, which has no filter by origin. |
| 240 | "Importer" is not on the dashboard any more, nor are the deletion of an Income and the edition and deletion of a Sale. They are on "Dividendes" and "Ventes", one click away. | An action goes with the row it is about. Replaces a part of 128. |
| 241 | "Cette année" is the calendar year, whatever the Period of the chart, and shows 0,00 € when nothing was received. | Same meaning as the key figure of "Dividendes". |
| 242 | The column headers of "Positions" stay under the top bar down to 761 px, not 861 px as in the history lists (#234). | This table keeps its columns down to that width; below, each Position is a card, without headers. |

## A compact page of an Asset

GitHub issue #68.

| # | Decision | Why |
|---|---|---|
| 243 | The heading of the page is the name of the Asset, on one line, cut with "…". "Ajouter un achat" and "Vendre" are at the top, on the line of "‹ Portefeuille"; with several Envelopes, "Vendre" is a menu with the quantity held in each, like #77. On a phone, "Ajouter un achat" loses its icon. | "Fiche" did not say which Asset it was. Without its icon, everything fits on one line at 390 px. |
| 244 | A Lot is a row of six columns that opens, at every width, on the rest of its figures: cost, FX rate, Market price, local performance, FX effect, Discount gain. A figure that does not apply to the Lot is left out. Down to 861 px it is a table, whose headers stay under the top bar; below, two lines like #234: the date and the value, then the Envelope and the P/L. | GitHub issue #68. The remaining quantity is one tap away on a phone, as that of a Sale (#235). |
| 245 | Per Origin, the 10 most recent open Lots, then "Voir les N autres". The Lots sold in full are together at the bottom, whatever their Origin, which is then among their figures. | The headings of the Origins are about what is left. |
| 246 | A subtotal always covers every Lot of its Origin. Its cost is under its value, and its FX split stays visible. An Origin sold in full has no heading and no subtotal: it would be 0. | Nothing of a subtotal may depend on what is folded. The cost no longer has a column. |
| 247 | A link to a row of a list opens the year it is in. | The purchase of a Reinvested dividend links to its Income, which may be in a folded year. |

## A faster purchase form, and confirmations

GitHub issue #69.

| # | Decision | Why |
|---|---|---|
| 248 | "Ajouter un achat" asks "Quel actif ?" and shows nothing else until an Asset is chosen. The list holds 8 Assets at most, those held first, each with its ticker, exchange, currency and ISIN; the others are marked "non détenu". Enter chooses the only Asset found; with several, it goes to the list. | Two listings of one ISIN must never be mixed up by a key pressed too fast. "Non détenu" is also true of an Asset whose purchases were all deleted. |
| 249 | "Nouvel actif" empties the fields and keeps an ISIN typed in the search. "Choisir un actif connu" goes back to the search. "Changer" keeps what was typed about the purchase. | Nothing should be typed twice. |
| 250 | "Modifier les infos" opens the same fields as before, ISIN, exchange and currency included for a new purchase: typing another exchange there still creates another Asset. The line shows what the fields hold. | The issue only locks them on an existing purchase. |
| 251 | The last purchase of an Asset, whose Envelope is suggested, is the latest by date, not the last one typed in. An Envelope chosen by hand stays when the Asset changes, even after a refused form. | An old purchase may be typed in afterwards. The last Envelope used, for a new Asset, is still that of the last purchase typed in. |
| 252 | A new purchase of a known foreign Asset gets the FX rate of the day as soon as the form opens. | It was left empty until the date changed: the form must only ask for the purchase. |
| 253 | A refused purchase puts the focus on its first field in error. Editing a purchase moves no focus. | The field may be far below the message on a phone. An edit may be about any field. |
| 254 | The confirmation travels in a cookie of 60 seconds, set by the answer to the change; the script shows it, then deletes it. It is never in a page, and leaving the page removes it. | In the page or its address, a reload or the Back button would show it again. The same way serves the forms and the deletions, even one that leads to another page. |
| 255 | The confirmation of an Income gives its title, that of an Envelope its name, that of a price the Asset. A refusal removes a confirmation still on screen. | An Income may belong to no Asset. The old confirmation would seem to be about what was refused. |

## Funds held in units

GitHub issue #72, in parts.

| # | Decision | Why |
|---|---|---|
| 257 | In an Exit-taxed Envelope (PEA, PEA-PME, assurance-vie), a percentage is measured on the value at the start of the Period plus the highest rise of the Net contributions since then: of the whole Envelope, at the end of each day, never below zero. The CTO and the PER keep #98. "Tous" adds up the base of each Envelope. | Exchanging one Asset for another brings no new money: 1 000 € that became 1 200 €, all exchanged, showed 9,1 % instead of 20 %. Not the Net contributions themselves: they fall when a Sale is not reinvested, so selling 900 € of the 1 200 € would show 200 %, and selling everything would have no answer (GitHub issue #73). |
| 258 | A single Asset keeps #98, even in an Exit-taxed Envelope, and so does "Autres" when it groups Assets. | Its own purchases are what was invested in it. |
| 259 | The texts beside a percentage name its rule: the purchases, the highest level of the Net contributions, or both when the selection holds the two kinds of Envelope. A purchase dated before the Sale that pays for it still counts twice. | The rule depends on the Envelope. Nothing says which Sale paid for which purchase, and guessing would change figures without a word. |
| 260 | In an Exit-taxed Envelope, the Latent exit tax applies to its Total gain: Unrealized P/L + Realized P/L + Income, Closed positions and interest included, minus the estimated order fees and the discount already taxed (#62, #280). A negative base gives no tax. The CTO and the PER keep #75. | Exchanging every fund brought the tax down to 0 € although the gain is still there, and is taxed when the money is taken out (GitHub issue #74). |
| 261 | That tax is shared between the open Positions in proportion to their value, so a Position at a loss has a share too. Without an open Position, nothing is shown. | Part of the gain belongs to Closed positions: the gains of the open ones cannot share it out. |
| 262 | The tooltip names the base of the known tax: the open Positions, the Total gain, or both when the figure holds the two kinds of Envelope. For an Exit-taxed Envelope it says that past withdrawals are ignored, so the tax is an upper bound. | A withdrawal cannot be told from any other Sale before GitHub issue #59. |

## Identical rows of an import

GitHub issue #75.

| # | Decision | Why |
|---|---|---|
| 263 | Identical rows of a file of transactions are counted, whatever their type: as many as are stored are already there, the others are new and imported without a click. What makes two rows the same is still 184. The import of Income keeps its own rule (131). | GitHub issue #75: two identical rows can be two real movements, and no id is needed to say so. The same file twice, or a longer export, still only adds what is missing. |
| 264 | The preview flags each extra copy that is imported, unless every copy has its own `transaction_id`. | A row copied by mistake would be imported too. Different ids already say that the orders are different. |
| 265 | A row that repeats the `transaction_id` of an identical one stays a duplicate, imported only if ticked. It is counted after the others against what is stored. | It is one row repeated, not a second order. Counted in the order of the file, it would take the place of a real order, which would then be imported again. |

## Recorded Share splits

GitHub issue #76. See [ADR 0005](docs/adr/0005-splits-and-fees-in-units-replayed.md).

| # | Decision | Why |
|---|---|---|
| 266 | The recorded splits are in their own table, not in the one filled from Yahoo. They are deleted with the last transaction of their Asset. | The table of Yahoo is rewritten at each fetch and emptied when the ticker changes. Without a transaction the Asset has no page: a forgotten split would apply to a later purchase with nobody seeing it. |
| 267 | ~~A split is refused when nothing was held the day before it, even if a purchase is dated on its day.~~ Superseded by 281. What is in `envelope`, `quantity`, `unit_price` and `fees` is ignored on its row. | ~~A row of the day of the split is already in the new unit: the split would change nothing.~~ |
| 268 | A published split is the recorded one when the dates are at most 30 days apart and the ratios at most 0.5 % apart, the closest dates first, one for one. It is then never compared with the typed prices (165 still holds for the others). | A ratio may be rounded on one side (1.33 for 4 shares for 3). Two real splits of the same ratio within a month would be told apart by their dates. |
| 269 | The last known price, or that of the last purchase when there is none, is carried over the splits recorded after its day. | A price typed at 300 before a split by 60 would be multiplied by 60 times more shares until someone types the new one. |
| 270 | In the French Tax report, a split divides the weighted average price at an unchanged cost, and is a line of its details. It counts for the shares of its own listing only. | A security held on two exchanges has one average price but two Assets, each with its own row for the split: applied to all the shares, it would count twice. |
| 271 | On the page of the Asset, the Lots still open are in the unit of today (bought, left, price, Market price), and "Saisi" gives what was typed. A Lot sold in full, a Sale and an Income stay as typed. | "119 left out of 2" would make no sense. What is over belongs to its own day. |
| 272 | A split typed twice, or already there, has no box to tick. Another ratio on its date is refused, and the first of the file wins. Ticking another row that changes the quantities shown makes the preview be confirmed again. | An Asset has one split a day. The quantities before and after are what tells a split already corrected by hand: they must be those that were seen. |

## Fees in units

GitHub issue #77. See [ADR 0005](docs/adr/0005-splits-and-fees-in-units-replayed.md).

| # | Decision | Why |
|---|---|---|
| 273 | The Fees in units are in a table of their own, `unit_fees`, and not among the transactions. The migration to version 10 only adds it. | `transactions` accepts purchases and Sales only, and most of the code takes what is not a Sale for a purchase. Rebuilding that table would also put the links of the Income at risk, for nothing. |
| 274 | A Fee in units is refused unless it leaves more than a rounding residue. A change to a purchase, a Sale or a split that would no longer leave room for a recorded fee is refused too, with the date of the fee. Deleting a fee is never refused. | A fee that takes everything would close a Position without any Sale, and lose its cost. Without a fee there are only more shares. |
| 275 | The Dutch Tax report does not add the Fees in units back: the Actual return is lower by their amount. The fees typed with a purchase or a Sale are still left out there. | The shares taken are no longer in the value at the end of the year, and nothing was received for them. The other fees are left out because the rules do not deduct the costs of a trade. |
| 276 | In the French Tax report, a Fee in units is no Sale, no gain and in no box. It raises the weighted average price of the shares left, at an unchanged cost. ~~It is a line of the calculation of that price (`average_fee` in the CSV).~~ Superseded by 282: it has no line. | Without it, the shares taken would stay in the average for ever, and the average would not match the cost in the rest of the app. |
| 277 | The price of a fee only gives the amount shown on the page of the Asset. It is never a known price of the Asset, and its day is not one whose close is kept. Without a price, the currency of the row is not read. | GitHub issue #77: never a guess, never in a gain. |
| 278 | Two fees are the same when their Envelope, Asset, date, quantity and price are. In an export the `transaction_id` of a fee is `fee-` and its number. | Counted like the other rows (#263). The number alone is also that of a transaction, and without an id the preview would flag identical fees as a possible mistake (#264). |
| 279 | On the page of the Asset, the 10 most recent fees, then "Voir les N autres". A fee has no page, and is not counted in Paramètres, like a split. | An Envelope may take one every month, for years. |

## Corrections after the review

GitHub issues #74, #76 and #77.

| # | Decision | Why |
|---|---|---|
| 280 | In an Exit-taxed Envelope, the discount already taxed that is taken off the Total gain is also that of the ESPP shares sold, Closed positions included: for each Sale, of each ESPP Lot it consumed, when positive. | The Total gain holds the Realized P/L, and with it that discount: selling half of the shares taxed it a second time. One Sale can take Lots of several Origins, so its whole Discount gain would be too much. |
| 281 | A split is refused when its Asset was held neither the day before nor on its day. The shares bought on its day are not multiplied, and the preview lists them apart. | GitHub issue #76 only refuses an Asset not held on that date. Such a split changes no quantity, but the past prices are converted with it. |
| 282 | A Fee in units has no line in the French Tax report, neither under a Sale on the page nor in the CSV. The quantity held and the average price of the next line count it. | GitHub issue #77. The fee is on the page of its Asset. |

## Closes that Yahoo did not divide

| # | Decision | Why |
|---|---|---|
| 283 | When the closes read after a published split still move by its ratio within 30 days of its date, they are taken as not divided: Pécule divides them when it reads them, and the split counts from the day they moved (completes 164). Only for a ratio of 2 or more, or of a half or less, and when the move is at least 75 % of the way. Nothing stored changes. | Yahoo published a split by 60 a week late and left the closes before it in the old unit: with corrected purchases, the past values were 60 times too high. A smaller ratio looks like the moves of a price. If Yahoo divides its closes later, those already stored stay right; an earlier purchase added after that could read divided closes, which would be divided twice. |

## Past prices that do not exist

| # | Decision | Why |
|---|---|---|
| 284 | When Yahoo knows a security but has no close on the days asked for, the answer is empty, not a failure. When it has none over more than 14 days, the chart names the Asset as without past prices, and does not offer "Réessayer". | After a restart on the Monday after Christmas, only the holiday and the weekend were missing: every Asset concerned was shown as failed, though its history was complete. Some funds in Frankfurt or Munich only have a price of the day: asking again changes nothing. |
| 285 | The two messages under the chart have a "×", remembered by the browser for each Asset. A failure comes back the next day if it lasts; an Asset without past prices does not. "Historique estimé" has none. | A lasting limit of the source needs to be read once. A failure hidden for good would never be seen again. "Historique estimé" says how to read the figures displayed. |

## Long positions table

| # | Decision | Why |
|---|---|---|
| 286 | Beyond 10 positions, the table of the dashboard shows the first 10 in the chosen order, and the selected one. "Voir les N positions" shows them all until the page is loaded again. "Total filtré" still counts them all. | With many positions, the allocation and the sales were far down the page. 10 is also the limit of the purchases and of the fees on the page of an Asset. |
| 287 | On a phone, the positions are one card with two lines per row, like the lists of 234: the name and the value, then the Envelope and the Period gain. The Unrealized P/L is in the opened row. The headers "Actif", "Valeur" and "Gain" stay above and sort. | One card per position took a quarter of the screen. Two gains do not fit on one line; the Period gain is the one the rest of the page follows. The sort now decides which 10 are shown. |
| 288 | The Net contributions are called "Argent investi net", no longer "Versements" as in 107, 110 and 124. An "i" beside the name says, on hover or on a click, what they mean rather than the formula; how RSU and ESPP Lots count, when there are some; and by how much the Sales exceed the purchases, when they are negative. The calculation does not change. | "Versements" reads as the cash wired to the broker, which is not tracked, and nobody pays in a negative amount. Asking where the money of each Sale went would mean tracking cash. An RSU Lot stays capital at its Purchase price: at zero, its whole value would be a gain. The text under the chart was too long for a figure most people read at a glance. |
| 289 | The card "Investi" of 74 is called "Coût des titres détenus". | Beside "Argent investi net", two close names stood for two different amounts. |
| 290 | The fixed explanations of the key figures and of the chart are behind the "i" of 288, at every width. Amounts, "historique estimé" and the notices stay in sight. | On a phone, these texts filled the cards and hid the figures. One place for them at every width is easier to remember. |
| 291 | The pages "Fiscalité" and "Dividendes" follow 290. Notices, what to declare or compare, and "n lignes sans montant, non comptées" stay in sight; so do all the texts of the printable Tax report. In "Fiscalité", a click on the "i" writes its text in the card, until the next click. | Missing a warning or a step of the tax return costs more than a longer page. Paper has no hover. A tax rule is read more than once, beside its figures: a tip that closes at the next click does not allow it. |

## Real estate

GitHub issue #42.

| # | Decision | Why |
|---|---|---|
| 292 | The Properties are in two tables of their own, `properties` and `property_costs`. The second holds the Acquisition costs and the Works, told apart by `kind`. The migration to version 11 only adds them. No figure of the portfolio reads them. | Both are dated rows with a category, an amount and a note. The page still shows two lists. |
| 293 | The Works have categories too: kitchen, bathroom, heating and insulation, electricity and plumbing, roof and facade, floors and walls, outdoor, other. The database does not check the categories, the form and the import do. | The issue lists only those of the Acquisition costs. A closed list is translated, and keeps the same work under one name. A check in SQLite would mean rebuilding the table to add one. |
| 294 | Every amount is typed and stored for the whole Property. The Ownership share is only applied when an amount is shown, and its column disappears at 100 %. | Correcting the share must not mean typing every amount again. Two identical columns say nothing more. |
| 295 | An amount is above zero, and no date is in the future. The date of a cost may come before the purchase, that of the Works too. | A valuation is paid before the deed, and so can be a deposit to a builder. |
| 296 | Names are unique. A country is required, "Autre pays" included. | The CSV file names the Property of each cost, as it does for the Envelopes (#52). The coming tax issues depend on the country. |
| 297 | The page is one card per Property, without any sum of them. Both lists are folded; after a change, the page comes back to the list concerned, unfolded. | The issue wants no page adding up everything. Years of Works would push the next Property far down. |
| 298 | That Pécule does not know the current value is written once at the top of the page, not behind an "i" as in 290. | The issue asks the page to say so. Taking the Total cost for a value is the mistake to avoid. |
| 299 | One CSV file holds the Properties and their costs, told apart by `type`, like the transactions (#266, #273). A Property whose name is taken is refused when it differs (#188), but still receives the costs of the file that it lacks. Identical costs are counted (#263); each extra copy is flagged, since these rows have no id. | A cost makes no sense without its Property: two files would have to be imported in order. |
| 300 | On a phone, "Ajouter un achat" is "Ajouter" in the navigation; a screen reader still says it in full. | Six links do not fit on a line of 390 px: "Paramètres" was cut. |

## Loans of a Property

GitHub issue #43.

| # | Decision | Why |
|---|---|---|
| 301 | The Loans are in two tables, `loans` and `loan_changes` (changes of rate and Early repayments). The migration to version 12 only adds them. The schedule is worked out on every read (`app/loans.py`), in exact fractions rounded to the cent. | The issue wants only what was typed to be stored. Floats would miss a cent on an amount that ends in half a cent. |
| 302 | Interest is a twelfth of the yearly rate per month, whatever its number of days. The first instalment falls one month after the start, then on the same day, or on the last day of a shorter month. The last instalment takes the rounding. | It is how the schedule of a mortgage is usually written, and it ends at exactly zero. |
| 303 | A change on the day of an instalment counts after it. Between two instalments, the interest of that month is counted by days; its instalment stays the same, and the next one is worked out again. | A bank does not change an instalment already announced. Ignoring the days would be wrong by up to a month of interest on the amount repaid. |
| 304 | A change must fall between the start and the end of the Loan, both excluded, but may be in the future, unlike the other dates (295). An Early repayment cannot exceed the Outstanding capital. What would make a recorded change impossible is refused, with its date, and so is deleting a change that a later one depends on. | The end of a fixed rate is known years ahead. The rule for refusals is that of 274, except for deletions: a recorded repayment larger than what is left would block any later edit of the Loan, and its import. The last change can always be deleted. |
| 305 | An interest-only Loan offers no choice after an Early repayment: its interest falls. | Its capital is repaid at the end, so there is no instalment to keep for a shorter term. |
| 306 | "Prochaine échéance" adds up the next instalment of each Loan, with its date or the range of their dates. | Two Loans on different days are still two amounts to pay within the month. |
| 307 | The term is typed in months, 600 at most, with the usual ones as an example. | A Loan taken over from another one rarely has a whole number of years. |
| 308 | The chart is in steps, with a dot for today. Its text equivalent is a table with the end of each year. | The Outstanding capital only changes on the day of a payment. The full schedule of each Loan is beside it. |
| 309 | The Loans are in the CSV file of the Properties, as three more values of `type` and five columns at the end. Their rows are checked against the schedule, the oldest first. When the row of a Loan is refused because a stored one differs, its new changes are refused too, unlike the costs of 299. | The issue does not ask for it, but the export is described as a backup that rebuilds everything. |

## Main home in the Dutch Tax report

First part of the box 1 work (GitHub issue #44). The amounts to declare only: the tax
they save is the third part.

| # | Decision | Why |
|---|---|---|
| 344 | Years 2026 and 2027. For 2027 the report holds the main home only, and says that box 3 is not worked out yet (amends 211 and 224). | The rules of the home are published for 2027. Those of box 3 are not read yet. |
| 345 | Rates: 0.35 % of the WOZ value up to 1,350,000 EUR in 2026 and 1,370,000 EUR in 2027. Above, 4,725 EUR and 4,795 EUR, plus 2.35 % of what exceeds it. The deduction for a small debt is 71.867 % in 2026 and 67.067 % in 2027. | [Regulation for 2026](https://zoek.officielebekendmakingen.nl/stcrt-2025-40487.html) and [for 2027](https://zoek.officielebekendmakingen.nl/stcrt-2026-43889.html), articles 3.112 and 3.123a. The page of the tax office for 2027 says 4,950 EUR: 0.35 % of 1,370,000 is 4,795, so that page is wrong. |
| 346 | The notional amount is rounded down to the euro, the interest and the costs up, each after the Ownership share is applied. The deduction for a small debt is rounded to the nearest euro. | The notes of the paper returns (M and C forms of 2025) ask for whole euros and allow rounding in one's favour. The nearest euro gives the three official examples of the deduction. |
| 347 | The notional amount counts by days, from "Résidence principale depuis" or, when it is empty, from the purchase date; never before the purchase. The first day is not counted. | The official example counts 107 days from 15 September. A tenant who buys their home was registered there before owning it. |
| 348 | Interest and costs of the year of the purchase count from the purchase, not from the registration; the report asks to check them when the registration came later. In a later year that ends before the registration, nothing is deducted, and the report names what it left out. | A home that is empty or being built, waiting for its owner, gives the right to deduct in the year of the purchase and the three after. Pécule does not know whether it was: for a whole year, it may as well have been let. |
| 349 | The WOZ value is typed, one per year, and dated 1 January. The report of a year reads the one of the year before, and names it when it is missing. No other year and no price stands for it. | The issue. It is the date the tax office uses, and a wrong value would go unseen. |
| 350 | The interest comes from the schedule, by payment date. An amount typed for a year replaces it for that year and that Loan only. | The bank counts days, and gives the amount to declare on its yearly statement. |
| 351 | A Loan gives the right to deduct when it is repaid in full within 360 months, by constant instalments or constant capital. "Intérêts déductibles" on the Loan corrects that, both ways. | The condition of the law since 2013. An older interest-only Loan may keep the right, and a part of a Loan may have paid for something else. |
| 352 | The financial adviser, the valuation, the guarantee and the deed of the Loan count once, the year they are paid, when a Loan of the Property gives the right to deduct. The estate agent, the transfer tax, the deed of purchase and the Works never do. "Autre" is listed, to be checked. | They are deducted because they served to obtain the Loan. The first instalment can fall the year after: the costs do not wait for it. Nothing says which Loan a cost paid for: when another one gives no right, the report asks to check them. |
| 353 | The notary has two categories, the deed of the Loan and the deed of purchase. The costs already stored keep the old one, shown as "à préciser" and offered to them only. They count in no report until corrected. | Only the first can be deducted, and nothing says which one an old row paid for. |
| 354 | With a tax partner all year, the report shows the whole balance and says that both parts must add up to 100 %. Otherwise it applies the Ownership share. The deduction for a small debt follows the same division. | [Fiscaal partnerschap 2026](https://www.belastingdienst.nl/wps/wcm/connect/fisin/fisin2026/fiscaal_partnerschap), section 1.5.1: any division is allowed between partners. The best one is another issue. |
| 355 | WOZ values and typed interest have a table each. The migration to version 13 adds them, and two empty columns: `properties.main_home_since` and `loans.interest_deductible`. | Nothing stored is changed. An empty column means that Pécule works it out, and the report says so. |
| 356 | The CSV of the Properties has two more columns and two more types. An older file is accepted, and a stored row completed since is still recognised in it. | Otherwise, importing an old export again would add its notary costs a second time. |
| 357 | The page offers next year as soon as its rules are known, but still opens on the last full year (223). | 2027 can be prepared before it begins. |

Second part (GitHub issue #100): the Provisional refund, checked against the Home balance.

| # | Decision | Why |
|---|---|---|
| 358 | The refund of each person and the Home balance of their letter are four more optional details of the year (amends 216), without a new table. A corrected letter is typed over the one before. | One per person and per year, no history and no single payment: it is what these details already are. The database stays at version 13. |
| 359 | The balance is typed with the sign of the letter, usually negative. It cannot be saved without the amount of the refund; the amount can be without it, and the report then says that it cannot compare. A positive balance that does not match is accepted, with a warning about its sign. | A balance alone is not a refund. The letter may be at hand without its details. |
| 360 | The letters are compared with the Home balance before the deduction for a small debt: the whole one with a tax partner all year, otherwise the part of the owner. | The letter gives that deduction on its own line. Without a tax partner, the letter of the owner holds their part only (354). |
| 361 | With a tax partner, one letter alone is compared with the whole balance. When both have a letter, both balances are needed. The report says when it counts one letter only. | Someone without a refund has nothing deducted yet. A sum with a part missing would look too low. |
| 362 | Nothing is compared when the computed balance is incomplete, when no main home or several are recorded, when the question of the tax partner has no answer, or when a letter is for a partner and the answer is no. Each reason is named; without a home, the question of the tax partner is not asked. | A verdict drawn from half the figures would push the user to change a refund that is right. |
| 363 | A difference of 100 EUR or more is reported, in Home balance, as too low or too high. Below, the report says that both match. | The issue. The tax belongs to the third part. |
| 364 | The two dates are always shown, each with its year: December of the year of the report for the refund of the next one, spring of the year after for the tax return. | The dates matter also to someone who has not typed their letter. |

Third part (GitHub issue #101): the tax that the Home balance saves, and the Partner split. The
sources were read in December 2026.

| # | Decision | Why |
|---|---|---|
| 365 | Box 1 below the state pension age, contributions included: in 2026, 35.75 % up to 38,883 EUR, 37.56 % up to 78,426 EUR, then 49.50 %; in 2027, 35.84 % up to 39,337 EUR, 38.02 % up to 80,819 EUR, then 49.50 %. | [Box 1, 2026](https://www.belastingdienst.nl/wps/wcm/connect/bldcontentnl/belastingdienst/prive/inkomstenbelasting/heffingskortingen_boxen_tarieven/boxen_en_tarieven/box_1/box_1) and [rates of 2027](https://www.belastingdienst.nl/wps/wcm/connect/nl/voorlopige-aanslag/content/voorlopige-aanslag-tarieven-en-heffingskortingen). |
| 366 | The limit on the rate applies to the interest and the costs, before the notional amount: in the top bracket, they give back 11.94 % (2026) or 11.48 % (2027) of themselves. The notional amount is taxed at the full 49.50 %, and the deduction for a small debt is not limited. | Article 2.10, paragraphs 2 and 3, of the [income tax act](https://wetten.overheid.nl/BWBR0011353/): it names the "aftrekbare kosten" of article 3.120 only. The percentage of 2027 is in the [order of the year](https://zoek.officielebekendmakingen.nl/stcrt-2026-43889.html). |
| 367 | The expat scheme gives nothing more above a gross amount of 262,000 EUR in 2026 and 273,000 EUR in 2027. | Article 31a, paragraph 8, of the wage tax act points to the general maximum of the WNT, [set for 2026 in August 2025](https://zoek.officielebekendmakingen.nl/stcrt-2025-27439.html) and [set for 2027 in August 2026](https://zoek.officielebekendmakingen.nl/stcrt-2026-29611.html). |
| 368 | The estimate is worked out without rounding, then shown to the nearest euro. The Home balance it starts from is the one to declare, already rounded (346). | No rule of rounding was found for this. The law rounds the tax at the start of each bracket, which changes less than 1 EUR. |
| 369 | The tax credits never exceed the tax, so the labour credit is counted too, though the Home balance does not change it. | Article 8.8. Without it, an income of 20,000 EUR would seem to save 3,584 EUR on a balance of -10,000 EUR in 2027, when only 684 EUR of tax was left to pay. It could name the wrong split. |
| 370 | Three optional details per person and per year, beside those of 358: the gross amount, the scheme (27 or 30 %) and the taxable amount of the annual statement. No new table: the database stays at version 13. Zero is an answer; an empty field is a missing one. | They are what these details already are. A missing income does not make the report "Incomplet": the amounts to declare do not need it. |
| 371 | The percentage of the scheme is taken as it is typed, whatever the year. The minimum taxable salary of the scheme and a part of a year are not checked. | Who keeps 30 % in 2027 depends on a date that Pécule does not know; the form says the rule. The annual statement settles the rest. |
| 372 | The best split is looked for among the 101 whole percents. When several save the same, 100 % for one person comes first, and the report says that others save as much. "No real difference" compares the best with the worst of the 101, not rounded. | The saving is not a straight line: it depends on where each income crosses a bracket. The simplest split is the easiest to declare. |
| 373 | The interest and the costs follow the split, like the balance. | Article 2.17 divides the income from the home as one item. |
| 374 | Nothing is estimated in the cases of 362 that concern the home or the tax partner, nor without an income that is needed. Each reason is named. Without a main home, the card is not shown. | Half the figures would name a split at random. |
| 375 | A positive Home balance gives a negative saving, and the page says that it adds tax. | It is the same computation. The best split is then the one that adds the least. |
| 376 | Not counted: the higher credit of a partner born before 1963 (article 8.9), and a loss carried to another year when the deduction exceeds the income. | Both are rare below the state pension age, and need facts that Pécule does not hold. |

## Monthly update with an AI tool

GitHub issue #47. Decided before any code; the terms are in `GLOSSARY.md`.

| # | Decision | Why |
|---|---|---|
| 310 | It comes in steps. First the imports: purchases, Sales and dividends. Then the tools that read the portfolio, for analysis. | The imports are what keeps Pécule up to date. An analysis is worth what the data is worth. |
| 311 | The AI tool only hands over a Prepared import. Pécule shows its preview, and the user confirms it there (`docs/adr/0006-ai-prepares-user-confirms.md`). | An AI can misread a Statement, or follow an instruction hidden in it. |
| 312 | Claude Desktop and Claude Code are tested and documented; other compatible applications may work, without a promise. No connector that the cloud of an AI provider has to reach. | For such a connector, Pécule would have to be reachable from the Internet. |
| 313 | Pécule never asks for, stores or passes on a login or a password of a broker. The user signs in, then downloads the Statements, or lets an AI tool that can drive a browser do it. The update must work without that browser. | As automatic as possible without giving any access away. A broker may block or forbid automated browsing. |
| 314 | An Envelope gets two optional fields: the site of the broker, and how to get the Statements, in free text. No catalogue of brokers. | The AI tool knows where to go and what to download. A built-in catalogue would soon be out of date. |
| 315 | The MCP server is off by default. Turning it on says that, with a hosted AI, the Statements and whatever the tools return leave the computer. The tools return only what they need; Properties and Loans are left out. | A local server does not make the AI local. The user must know it before, not after. |
| 316 | The reading tools of the second step give figures already worked out by Pécule. The analysis, the reasoning and any web search belong to the AI tool, from what the user asks. No tool gives advice. | "Is my PEA diversified?" needs reliable figures; an AI that works them out again would find others. |
| 317 | The first real case is a PEA whose Statements are PDF files: one kind for the orders, another for the dividends. The AI tool reads them; Pécule does not read PDF files. | Each broker has its own layout. Reading them is what the AI tool is good at. |
| 318 | Pécule runs on the same computer as the AI tool, or on another machine of the home network (a NAS, a homelab). Its address is a setting, never assumed. Pécule must already be running: nothing starts it from the AI tool. | Where Pécule runs is the choice of the user. Without Pécule, there is nothing to update. |
| 319 | A Prepared import holds either purchases and Sales, or Income, like the two imports from CSV files. A month with both takes two of them, the purchases first. | Simple to start with: the two previews exist. An Income is attached to an Asset already bought in its Envelope (132). |
| 320 | One Prepared import at a time, for the whole of Pécule. Another one is refused until the first is confirmed or discarded. No queue for now. | Simple, and each preview is worked out from a portfolio that no other waiting import will change. |
| 321 | A row that looks like a stored one is flagged, shown beside it, and not ticked: same Envelope, same Asset, same direction and same quantity, a few days apart; for an Income, a close amount. | Identical rows are recognised only when every number is the same (263). A fee read as 0.99 instead of 1.00 would count a purchase twice. |
| 322 | An Asset already known keeps its own ticker, exchange and name. For a new one, the AI tool suggests them, and the preview marks them as to be checked, with the name and the last price found. | An order confirmation rarely gives a ticker, and a wrong one gives wrong values without any error. |
| 323 | A row cannot be edited in the preview: it is left out, or the AI tool prepares the import again. Each row names the file it comes from. Pécule does not keep the Statements. | Simple to start with; editing may come in a later issue. The file name is enough to check a row. |
| 324 | An Envelope has a date up to which it is known to be complete ("À jour au"). The AI tool suggests it, and it is saved when the user confirms, even without any new operation. Beyond 35 days, Pécule shows it, without sending any notification. | The date of the last operation does not say it: an account without any operation in a month can be complete. |
| 325 | The MCP server is turned on in Paramètres, which shows the configuration to copy for each AI tool and never edits their files. Turned off, every tool refuses to answer. | The user sees what is installed. Turning it off must work without touching the AI tool. |
| 326 | In the first step, the AI tool can read the Envelopes (name, type, site, how to get the Statements, "À jour au"), the known Assets, and the operations of one Envelope over a period. No value, gain or tax figure. | It is what preparing an import needs, and no more (315). |
| 327 | Pécule, and its MCP server with it, is meant for a trusted home network, never for the Internet. A login will be studied in its own issue, as an option to turn on in Paramètres; the monthly update does not wait for it. | On such a network, a login adds safety without being a condition. Protecting the pages is a subject of its own. |
| 328 | Pécule itself serves the MCP server, at its own address. Claude Code connects to it directly. Claude Desktop goes through a small extension, installed on the computer, that asks for the address of Pécule and only passes the calls on. | A connector added by URL in Claude Desktop is called from the cloud of Anthropic, which does not see a home network (312). With one server, the tools are written once. |
| 329 | No access key for the MCP server for now. It stays off by default, and behind the guards of 45. The optional login (327) will have to cover the pages and the MCP server alike. | Whoever reaches Pécule on the network can already open its pages: a key on the MCP server alone would protect little, and complicate the installation. |
| 330 | Handing over a Prepared import returns a link to its preview, for the user to open. Pécule also shows a banner as long as it waits. | On another machine, Pécule cannot open the browser of the user. |
| 331 | An Envelope has two dates "À jour au": one for its purchases and Sales, one for its Income. The preview shows the one it will save, and it can be corrected there. | They are two imports (319): with only the first confirmed, the Envelope is not complete. |
| 332 | A row older than the last operation of its Envelope says so, and stays ticked unless it looks like a stored one (321). | The date is a hint, never a filter: a Statement can hold an older operation that was forgotten. |
| 333 | Five issues, each usable alone: the base (switch, connection of Claude Code, the two fields of 314, reading the Envelopes); the extension for Claude Desktop; purchases and Sales; dividends; "À jour au". Apart from them: the analysis, the optional login, and editing a row in the preview. | Claude Desktop is the main tool: whether its extension works must be known before building on it. |
| 334 | A Prepared import is held in the memory of Pécule until it is confirmed or discarded, never in the database: no table, no migration. A restart loses it, and its link then says to ask the AI tool for it again. | Unlike a CSV file (129), it is sent by one program and opened by another, so it cannot travel in the page. It is usually confirmed at once, and losing it loses nothing of the portfolio. |
