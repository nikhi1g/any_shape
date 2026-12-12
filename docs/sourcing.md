# Where the bill buys from

Each bought line goes to the supplier with the best standing that offers the part. Price decides only
between suppliers of one standing.

| Standing | Who | Order |
|---|---|---|
| `major` | large general stores and component distributors | first |
| `specialist` | established trade shops | second |
| `maker` | the manufacturer's own store | third |
| `general` | everything else, and any supplier the table does not name | only when nobody above has the part |

The table is [`anyshape/bom/suppliers.json`](../anyshape/bom/suppliers.json): name, web domains, country,
standing and why. An offer is matched by its link's domain first, then by its supplier's name; what follows
a comma or a bracket in the name is the seller on a marketplace (`Walmart, NAME`).

## The choice

1. Standing, over the project's offers, the design's own (`buy(..., supplier=)`) and the library together.
2. Within a standing: what arrives by `settings.bom.needed_by`, then the project's offer before the
   design's before the library's, then the lowest cost for the quantity, then the latest read.
3. If that leaves a `general` shop, an equivalent the project names in `settings.bom.alternates` from a
   better supplier stands in, and the line says so (`alt=`).

What costs nothing (owned, or included with another item) has no standing and is never replaced.
Moving lines together to save shipping keeps each line's standing.

## A project's own opinion

In `anyshape.json`, by name or domain:

```json
"settings": {"bom": {"suppliers": {"eBay": "specialist", "example.com": "exclude"},
                     "alternates": {"part_key": ["equivalent_key"]}}}
```

`exclude` bars a supplier: a part only it offers is unpriced, and the bill says why.

## What says so

`anyshape bom` and `out/bom.csv` carry `standing` on each bought line. `anyshape check` warns
`sourcing.general` once for each line left to a general shop, with the shop and the date its offer was read.

## Recording an offer

Read the public page: no account, no cart, no message to the shop. Record supplier, part number, price,
link and date. `datasheet` is a price read on the listing itself; anything else, such as a price in a
search result, is `estimate`, and the note says where it came from. On a marketplace the note names the
seller. A store that refuses to be read is left to a person: do not work around the refusal.
