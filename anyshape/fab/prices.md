# The cost models against published prices

Run 2026-12-12 against the examples in `docs/research/prices.md` (read the same day). Model numbers
are computed by `anyshape.fab.cost.estimate` with the rates in `rates.json`; published numbers are
the sources' own. `tests/test_fab_prices.py` holds each band, so a rate change that leaves it fails.

| Part | Published | Model (service) | Ratio | What it says |
|---|---|---|---|---|
| 5052 aluminium, 0.250 in, 4 x 2 in, laser, q 1 and q 100 | 7.23 and 5.16 USD each, SendCutSend (datasheet) | 7.20 and 5.13 USD | 1.00 | fitted: per-order setup 2.09 USD, per-part handling 3 USD, sheet at 3 times raw stock; deburr (0.80 USD) is not modelled. First run, before the fit: 5.98 USD at q 1, 1.03 USD at q 100 |
| PA12 30 mm cube, MJF or SLS | 7.05 USD, JLC3DP at 0.275 USD/g (datasheet) | 10.56 USD | 1.50 | JLC3DP is the low end; post-processing is priced separately there and included here |
| PLA print, filament term | 0.06 per g, University of Waterloo lab (estimate: the page names no currency, likely CAD) | 0.06 USD/g | 1.00 | the material rate is the lab's; the service total (13.81 USD for 28 g) adds 8 USD handling and machine time, which a cost-recovery lab does not charge |
| PETG print at home, filament term | 25.49 USD/kg, Prusament (datasheet) | 25.49 USD/kg | 1.00 | power at 80 W is cents per print; the hobby machine rate is mostly wear (estimate) |
| Simple aluminium CNC bracket, q 1 | from about 100 USD (Protolabs); 350 USD each at q 10 (RapidDirect, estimate) | 187.55 USD | inside | two setups and an hour of programming at 80 USD/h dominate |
| Same bracket, q 1,000 | about 9.05 USD each (RapidDirect, estimate, part unnamed) | 13.98 USD | 1.54 | setups spread over the batch, and cutting time per part on a 90 % learning curve (Wright 1936), 0.35 of the first part's at 1,000. Before the curve the model had 35 USD for a 60 x 40 x 40 L bracket at 1,000 (review N19). RapidDirect's 350 USD each at q 10 is not met (the model gives 37.32): the two RapidDirect points imply a 3,440 USD fixed cost that no single-part quote shows |
| Bracket in 304 stainless, 0.048 in to 0.060 in, same outline | 3.58 to 4.07 USD, +0.49 (+14 %) (SendCutSend blog, read again 2026-12-12: the bracket is 304 stainless, not mild steel; its size is not stated) | 5.91 to 6.12 USD for a 100 x 50 mm plate, +0.21 (+3.6 %) | 1.65 at 0.048 in | **gap**: the flat 3 USD part handling, fitted to a quarter inch aluminium part, is too much for thin sheet, and the sheet price is linear in thickness; services price thin gauges in steps. Before the material was corrected the comparison read +1.5 % |

Before this comparison the SLS model was 3.5 times JLC3DP (24.99 USD for the cube); its per-volume rate
now comes from JLC3DP's published per-gram price and its handling fee was cut to 3 USD.

## Quantity and orders (modelled since 04:00)

- `estimate` spreads CNC setups and programming, and laser and sheet order handling, over every
  identical part made at once: the copies in the design (congruent copies modeled in place count)
  times `settings.fab.units` or `make --units N`. CNC cutting time per part follows a 90 % learning
  curve over that batch. `make` prints `per_unit`: one copy of the design at 1, 10 and 100 made.
- An order under a service's minimum (laser 29 USD, datasheet; sheet 29 USD and CNC 100 USD,
  estimates) is billed at the minimum: `make` prints an `order` row and adds the difference.

## Finishing (modelled)

- `finish=` on a part or where it is added prices anodise, powder coat and bead blast in
  `fab.finish`: one lot charge per finish (anodise and powder coat 100 USD, the low end of the one
  published figure, 100 to 500+ USD a batch, docs/research/prices.md; estimates), then each part's
  surface area at the finish's rate.
  `make` shows the rows and counts them; the bill and `per_unit` carry the same. A finish with no
  rate here is an unpriced row with a note, never free.

## Not modelled yet

- Deburr as its own step (SendCutSend 0.80 USD on the 5052 part), and plating.
- Print services charge handling per part (the 8 USD setup) whatever the quantity; their real
  quantity breaks are not read.
- Thin sheet: the laser model is about 1.65 times SendCutSend on a thin stainless bracket (the row above).
