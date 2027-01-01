# Pécule

A single-user portfolio tracker: what you own, what it cost, what it is worth today, what you have already realized by selling, and the income it paid, all in EUR.

## Language

"Called X in the interface" gives the French word. The English interface uses the term itself, unless the entry says otherwise.

**Asset**:
A security as listed on one exchange, identified by its ISIN and exchange together. The same ISIN on two exchanges is two Assets.
_Avoid_: Security, instrument, ticker

**Envelope**:
A named tax wrapper of one Envelope type, opened at one broker, that holds Lots, Sales and Income. It may have the country where it is held, which only the Tax report uses, and two free texts: the site where its Statements are, and how to get them. Called "Compte" in the interface, "Account" in English.
_Avoid_: Account, contract, wrapper, broker

**Envelope type**:
The legal kind of an Envelope (PEA, PEA-PME, CTO, Assurance-vie, PER, …). It suggests default cost properties; the Envelope's own values are the ones that count.
_Avoid_: Account type, regime

**Exit-taxed Envelope**:
A PEA, a PEA-PME or an assurance-vie: what happens inside is not taxed, only the money taken out is. Selling one Asset to buy another there is not a taxable event, nor a new contribution. A PER is not counted as one.
_Avoid_: Tax-free account, capitalization envelope

**Lot**:
One acquisition of an Asset inside one Envelope, with an original quantity and a remaining quantity. Called "Achat" in the interface, "Purchase" in English, whatever its Origin; "purchase" below means the same. A sale is never a Lot.
_Avoid_: Transaction, buy order, line

**Origin**:
How a Lot was acquired: standard (an ordinary purchase), ESPP (an employer's share plan, at a discount), RSU (free shares, on their vesting date) or DRIP (reinvested dividends). It tells apart Lots of the same Asset in the same Envelope; it plays no part in FIFO.
_Avoid_: Source, lot type, category

**Purchase price**:
What one share of a Lot cost, and the only basis of its P/L. For an RSU it is the Market price on the vesting date, so its P/L starts there.
_Avoid_: Cost price, strike

**Market price**:
What one share was worth on the market on the day a Lot was acquired. When it is not filled in, it is taken to be the Purchase price. Not today's price.
_Avoid_: FMV, fair value, current price

**Discount gain**:
What a Lot gained at once by costing less than the market: (Market price - Purchase price) x quantity, fees excluded, at the FX rate of purchase. It is a part of the P/L, never an addition to it. On an open Lot it covers the remaining quantity; the discount on the quantity sold is part of the Realized P/L. Called "Gain de décote" in the interface.
_Avoid_: Rebate, bonus, ESPP gain

**Sale**:
A disposal of part or all of an Asset's quantity held in one Envelope. It consumes remaining quantity from that Asset's Lots in the same Envelope, oldest purchase first (FIFO); it never touches Lots in another Envelope. It can never exceed the Position's Open quantity at its own date. On the same day, purchases count before sales. Called "Vente" in the interface.
_Avoid_: Sell transaction, exit

**Position**:
The open holding of one Asset in one Envelope: the sum of the remaining quantities of its Lots there. FIFO, Sale limits and Exit cost all work at this level.
_Avoid_: Holding, line, row

**Open quantity**:
What a Position holds at a given date: its purchases up to that date minus its Sales up to that date. Today it is the sum of its Lots' remaining quantities.
_Avoid_: Available quantity, balance

**Consolidated position**:
One Asset summed over every Envelope that holds it: the sum of its open Positions.
_Avoid_: Total position, aggregate, holding

**Closed position**:
A Position whose Lots are all fully sold. It leaves the dashboard but keeps its Lots and Sales, so its Realized P/L stays visible. An Asset leaves the dashboard only when all its Positions are closed.
_Avoid_: Archived asset, deleted position

**Asset page**:
The page about one Asset, whatever the Envelope: its figures, its Positions, all its Lots and all its Sales. It lasts as long as the Asset has a transaction, even once every Position is closed. Called "Fiche" in the interface.
_Avoid_: Detail page, product page

**Realized P/L**:
The gain or loss locked in by Sales, counting fees on both the purchase and the sale. The purchase fees of a partly sold Lot, and the fees of a Sale that spans several Lots, are shared in proportion to quantity. It follows FIFO, so it is a performance figure, not the taxable gain. Dividends are not included.
_Avoid_: Realized gain, profit taken

**Unrealized P/L**:
The gain or loss on open Positions at today's price, counting purchase fees. Dividends are not included.
_Avoid_: Latent gain, paper gain

**Invested**:
The cost of the open quantity of all Positions, purchase fees included, at the FX rates of purchase. Sold quantities are not part of it. Its card is called "Coût des titres détenus" in the interface.
_Avoid_: Total invested, capital

**Total performance**:
Unrealized P/L plus Realized P/L, plus Income, as a percentage of what was invested: the cost of all Lots, sold quantities included, except those paid for by a recorded Reinvested dividend. For an Exit-taxed Envelope, what was invested is the highest level its Net contributions ever reached at the end of a day, so that selling to buy something else adds nothing. Several Envelopes add up what was invested in each. A single Asset always counts the cost of all its Lots.
_Avoid_: Overall return, total return

**Total gain**:
Unrealized P/L plus Realized P/L plus Income, in EUR. It is the current value minus the Net contributions, plus the Income that was not reinvested.
_Avoid_: Overall gain, total P/L

**Net contributions**:
Everything ever bought minus everything ever sold, fees counted: reinvesting the proceeds of a Sale adds nothing, and neither does a Lot paid for by a recorded Reinvested dividend. Income never lowers it. An RSU Lot counts as capital like any other, at its Purchase price. Called "Argent investi net" in the interface. Negative once the Sales have given back more than the purchases cost. Not the cash wired to a broker, which is not tracked, and not Invested, which ignores Sales proceeds.
_Avoid_: Deposits, payments

**Period**:
The span over which progress is measured, ending today: 1 week, 1 month, 3 months, YTD (since 1 January of the current year), 1 year, 5 years, or since purchase (since the first purchase of whatever is shown: everything, one Envelope or one Asset).
_Avoid_: Range, timeframe

**Period gain**:
What the holdings gained over a Period: the change in their value, minus what was bought and plus what was sold in between, fees counted, plus the Income received. Buying more is never a gain.
_Avoid_: Value change, growth

**Period performance**:
The Period gain as a percentage of what was invested in it: the value at its start, plus everything bought since, fees counted. Sales take nothing off, and a purchase counts in full whatever its date. For an Exit-taxed Envelope, "everything bought since" is replaced by the most its Net contributions rose above their level at the start, at the end of a day, and never less than zero. Since purchase, it is the Total performance.
_Avoid_: Return, yield

**Private mode**:
A way of showing the portfolio that hides its size from anyone looking at the screen: every amount held, gained, paid or charged, and every quantity. Percentages, dates, FX rates and prices per share stay visible. It protects from a glance, not from someone using the computer. Called "Mode privé" in the interface.
_Avoid_: Confidential mode, hidden mode, incognito

**Interface language**:
The language the app speaks to its user: French or English (British). It covers every text of the app and the way numbers, amounts and dates are written. It never changes what the user typed or imported, the CSV files, or the legal names of the Envelope types. Called "Langue" in the interface, "Language" in English.
_Avoid_: Locale, translation

## Income

**Income**:
Money that an Envelope actually received without selling anything, net of what was withheld: a dividend, a Reinvested dividend, interest or a Compensation. It counts on its payment date, and may belong to no Asset (interest). Called "Revenu" in the interface; the screen about it is called "Dividendes".
_Avoid_: Cash movement, coupon, payout

**Reinvested dividend**:
A dividend received as shares instead of cash. It is Income, and it also creates a DRIP Lot, or is attached to one already entered.
_Avoid_: Scrip, capitalized dividend

**Share split**:
Another number of shares for the same value: from one day on, each share becomes `ratio` shares. Above 1, a split or an allotment of bonus shares; below 1, a reverse split, which groups them. It is no gain, and the total cost of the Lots does not change. The fraction of a share paid in cash is a Compensation. Once recorded, it applies to every Envelope that holds the Asset, first of all on its day, and the Lots keep what was typed; one that only the price provider publishes changes no quantity. Called "Division de l'action" in the interface.
_Avoid_: Division, free shares

**Fee in units**:
A fee that an Envelope takes by removing shares of an Asset instead of cash. It lowers the quantity of every open Lot of the Position in the same proportion, at an unchanged total cost; it is neither a Sale nor a withdrawal. Called "Frais en parts" in the interface.
_Avoid_: Management fee (the yearly rate of an Envelope), unit cancellation

**Compensation**:
Money paid by the broker to make up for something, beside the dividend itself. It is Income, but never settles an Expected dividend. Called "Indemnité" in the interface.
_Avoid_: Refund, indemnity

**Ex-dividend date**:
The first day on which buying a share no longer gives the right to its next dividend: what counts is the quantity held the day before. Called "Détachement" in the interface.
_Avoid_: Record date, payment date

**Expected dividend**:
A dividend that a Position should receive, before withholding, and that no Income has settled yet. It is an estimate, never part of a gain. Its date is either confirmed (announced) or estimated (the same dividend a year earlier); a confirmed date does not make its amount certain.
_Avoid_: Forecast income, future dividend

**Pending dividend**:
An Expected dividend whose Ex-dividend date has passed. Beyond 60 days it is reported as not received, but a later payment still settles it. Called "En attente" in the interface.
_Avoid_: Late dividend, missing dividend

## Monthly update

**Statement**:
A file issued by a broker that gives one or more operations of an Envelope: an order confirmation, a dividend notice, a list of transactions, whatever its format, its language and the name the broker gives it. Called "Relevé" in the interface.
_Avoid_: Report (see Tax report), document

**Prepared import**:
Operations that an AI tool has read in Statements and handed to Pécule, waiting for the user to check them. It holds either purchases and Sales, or Income, and there is only one at a time. It counts in no figure until the user confirms it in Pécule. Called "Import à valider" in the interface.
_Avoid_: Pending import (see Pending dividend), draft, automatic import

**Complete until**:
The date up to which an Envelope is known to have all its operations in Pécule. It has one for its purchases and Sales, and one for its Income. Each can be later than the last operation, when nothing happened since. Called "À jour au" in the interface.
_Avoid_: Last operation, last update, last refresh (about the prices)

## Estimated costs

Estimates shown beside the P/L, never subtracted from it, always at today's values.

**Ongoing charges**:
The yearly fee an Asset itself charges (an ETF's or fund's TER), as a percentage of value. It belongs to the Asset, whatever Envelope holds it.
_Avoid_: TER (in prose), management fee

**Annual cost**:
What holding a Position costs per year at today's value: the Envelope's recurring fees (its fixed yearly fee shared by market value) plus the Asset's Ongoing charges.
_Avoid_: Running cost, yearly fees

**Latent exit tax**:
The tax that would be due if the Envelope were emptied today, from its rates and its age. It applies to the gain of the open Positions; in an Exit-taxed Envelope, to its Total gain. It ignores personal allowances and past withdrawals, which overstates it.
The Discount gain of an ESPP Lot, on the shares sold too when the Total gain is taxed, is left out, because it is taxed as income at the purchase.
_Avoid_: Deferred tax, tax liability

**Exit cost**:
What selling a Position today would cost: the estimated order fee plus its share of the Envelope's Latent exit tax, in proportion to its gain among the Positions with a gain, or to its value in an Exit-taxed Envelope.
_Avoid_: Exit fees, liquidation cost

## Tax

Figures that help fill in a tax return. They are estimates, never subtracted from a gain, and never tax advice.

**Tax report**:
What a tax return needs for one Tax country and one calendar year: the amounts to declare, their detail, the estimated tax, and whatever is missing to be complete. Called "Rapport fiscal" in the interface.
It covers what Pécule holds for that year, never a scenario.
_Avoid_: Tax return, declaration, simulation

**Tax country**:
The country whose rules a Tax report applies: France or the Netherlands. It is chosen for each report, together with its year.
_Avoid_: Tax regime, nationality

**Tax partner**:
The person with whom a Dutch Tax report is shared ("fiscaal partner"), which doubles the allowance and the debt threshold. Called "Partenaire fiscal" in the interface.
_Avoid_: Spouse, household

**Taxable gain**:
The gain or loss on a Sale as the Tax country counts it: in France, at the weighted average acquisition price. It is not the Realized P/L, which follows FIFO.
_Avoid_: Realized gain, capital gain

**Carried-forward loss**:
A net loss on the Sales of an earlier year, not used yet, that lowers the Taxable gain of a later one in France, for ten years. Called "Moins-value reportable" in the interface.
_Avoid_: Prior loss, tax credit

**Flat tax**:
The French tax at one rate on dividends, interest and Taxable gains, whatever the rest of the household earns. It applies unless the household chooses the Progressive scale. Called "Taux forfaitaire" in the interface.
_Avoid_: PFU (in prose), withholding

**Progressive scale**:
The French income tax by brackets, which a household may choose for a year instead of the Flat tax, for all its dividends, interest and Taxable gains at once. Called "Barème progressif" in the interface.
_Avoid_: Marginal rate, option 2OP (in prose)

**Household taxable income**:
What a French household is taxed on for a year at the Progressive scale, apart from the investments held in Pécule. It is typed, never computed. Called "Revenu imposable du foyer" in the interface.
_Avoid_: Income (money received from an Envelope), salary

**Notional return**:
The return the Netherlands assumes on the wealth held on 1 January, whatever it actually earned. For 2020 to 2022 it has two methods, the old one by brackets and the new one by kind of wealth. Called "Rendement fictif" in the interface.
_Avoid_: Deemed return, theoretical gain

**Actual return**:
What that wealth really earned over the calendar year, as the Dutch rules count it: income plus changes in value, whether realized or not. Called "Rendement réel" in the interface. Not the Period gain, which counts fees.
_Avoid_: Real return, performance

**Home balance**:
What a main home adds to, or takes off, the taxable income of a year in the Netherlands: a notional amount set from its WOZ value, minus the Loan interest and the costs that can be deducted. Usually negative, which lowers the tax. It is for the whole Property, before any Partner split. Called "Solde du logement" in the interface.
_Avoid_: Mortgage deduction, home income, net cost

**Partner split**:
The part of the Home balance that each Tax partner declares, in percent, adding up to 100. They choose it each year, whoever owns the Property: it is not the Ownership share. Called "Répartition" in the interface.
_Avoid_: Share, allocation

**Provisional refund**:
What the Dutch tax authority pays one person during a year, in monthly parts, ahead of the tax return that settles it ("voorlopige aanslag"). It is an advance on tax, neither Income nor a gain. Called "Avance d'impôt" in the interface.
_Avoid_: Tax credit, monthly income, subsidy

**Work income**:
What one person earns from work in a year, typed only to estimate the tax that the Home balance saves. It counts in no figure of the portfolio. Called "Revenu du travail" in the interface.
_Avoid_: Income (money received from an Envelope), Household taxable income (the French one)

## Real estate

Kept apart from the portfolio: none of these figures counts in a gain, a performance or the Net contributions.

**Property**:
A home or other building owned in full or in part. It is not an Asset, and no Envelope holds it. Called "Bien" in the interface.
_Avoid_: Real estate asset, house

**Ownership share**:
The part of a Property, and of its Loans, that belongs to the owner of the app, in percent. Called "Quote-part" in the interface.
_Avoid_: Stake, split

**Acquisition costs**:
What buying a Property cost beside its price: estate agent, financial adviser, notary, transfer tax, valuation, guarantee. Called "Frais d'achat" in the interface.
_Avoid_: Fees, closing costs

**Works**:
Money spent to improve or repair a Property, usually after its purchase. Called "Travaux" in the interface.
_Avoid_: Investment, renovation

**Total cost**:
The price of a Property plus its Acquisition costs and its Works, Loan interest excluded. It says nothing about what the Property is worth today.
_Avoid_: Property value, invested

**WOZ value**:
The official value of a Dutch Property on one 1 January, set by its municipality and used for tax. A Property has one per year. It is not a market price, nor what the Property would sell for. Called "Valeur WOZ" in the interface.
_Avoid_: Estimated value, market value

**Loan**:
Money borrowed for one Property, with its own Repayment type, rate and term. A Property may have several. Called "Prêt" in the interface.
_Avoid_: Mortgage, credit

**Repayment type**:
How a Loan is paid back: constant instalments (the interest falls while the capital repaid rises), constant capital (the instalment falls), or interest only (the capital is repaid at the end).
_Avoid_: Loan type

**Early repayment**:
Capital of a Loan repaid at a date beside its instalments. The user chooses what follows: lower instalments, or a shorter term. Called "Remboursement anticipé" in the interface.
_Avoid_: Extra payment, prepayment

**Outstanding capital**:
What remains to be repaid on a Loan at a given date. Called "Capital restant dû" in the interface.
_Avoid_: Debt, balance

**Out of pocket**:
What the owner has paid for a Property without borrowing it: its Total cost, minus the amounts borrowed, plus the capital repaid. Interest is shown beside it, never in it. Negative when the Outstanding capital exceeds the Total cost. Called "Mis de votre poche" in the interface.
_Avoid_: Equity, down payment, net value
