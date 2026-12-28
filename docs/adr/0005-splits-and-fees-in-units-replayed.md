# Share splits and Fees in units are replayed on read, never written into the Lots

A Share split multiplies the quantities held and a Fee in units lowers them, both at an unchanged total cost. We record each as a dated event and apply it when the history of a Position is replayed, as for Sales (ADR 0001): a Lot keeps the quantity and the price that were typed, and deleting the event undoes it. A Fee in units is shared between the open Lots in proportion to their quantity. On the same day the order is Share splits, purchases, Fees in units, Sales, so every row dated on the day of a split is in the new unit.

## Considered options

- **Rewrite the Lots.** Nothing to replay, but what was typed is lost, a mistake cannot be undone, and importing an old file again would no longer recognise its purchases.
- **Take a Fee in units from the oldest Lots (FIFO).** It would empty Lots without any proceeds, and their cost would have to be moved elsewhere.
- **One type for both.** They change quantities in the same way, but a split also changes the unit of the past prices, and a fee does not.

## Consequences

- Past quantities stay in the unit of their day. A provider divides its past closes by a later split: the closes are converted back, and the quantities are not multiplied. Doing both would count the split twice. Dividends per share are the opposite case: the quantity is converted into the unit of the provider.
- A Share split belongs to an Asset and a date, whatever the Envelopes, because the past prices are common to them. A Fee in units belongs to one Position.
- A purchase corrected by hand must not also have its split recorded. Pécule does not guess: the import shows the quantities before and after.
