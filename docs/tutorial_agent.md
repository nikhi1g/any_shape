# The first ten minutes with an agent

One real run, start to finish: a prompt, every command an agent ran, and what each one printed.
Outputs are trimmed where a line says `...`. The token count of a step is the characters of the
command and its whole, untrimmed output divided by 4, rounded up: what the agent reads and writes.
The run was on 2026-12-12, headless (`ANYSHAPE_NO_DAEMON=1`), in a fresh folder. The design it
made is [`examples/desk_lamp`](../examples/desk_lamp/design.py); `tests/test_examples_f.py`
reruns it.

## The prompt

> a desk lamp with a weighted base and a 300 mm arm that tilts, LED strip powered from USB, budget 35 dollars

## 1. Read the short guide

```
$ anyshape guide --short
START
  guide [--short | look|change|check|make|person]
  new NAME [--from TEMPLATE] [--prompt TEXT] [--budget USD] [--gap TEXT] | --list
  project [budget=USD] [gap=TEXT] [root=REF] [name=N] [settings.SECTION.KEY=VALUE] ... (- clears) |
      agents
  open [--sheet] [--url]
...
CHECK
  check [--only NAME,...] [--all] [--list]
...
MAKE
  bom [PATH] [--csv] [--links] [--cut]
  source find QUERY [--all] | add KEY --supplier S --price X [--pn P --url U --date D --pack N
      --kind listing|estimate] | list [KEY|--missing] | rm KEY
...
  draw [PATH|--all] [--sheet A3] [--section] [--detail [VIEW:]X,Y,R[,SCALE]] [--pdf --svg --dxf]
  report [--open] [--no-make] [--no-pdf] [--out DIR]
...
```

Every verb on one screen. A lamp that tilts is parts on a joint, so the agent starts from the
assembly template.

## 2. Make the project

```
$ anyshape new desk_lamp --from assembly --budget 35 --gap 'a desk lamp with a weighted base and a 300 mm arm that tilts, LED strip powered from USB'
new dir=desk_lamp template=assembly root=design:desk_lamp budget_usd=35
```

The template is a base and an arm on a `revolute` joint, root `design:desk_lamp`.

## 3. Write the design

The agent replaces the template's `design.py` with the lamp (12,706 characters,
[the file](../examples/desk_lamp/design.py)). Its decisions:

- **Weight.** A 2.5 lb (1,134 g, the listing's rating) cast iron weight plate sits in a printed
  PETG dish; a boss through the plate's hole carries the post's bore.
- **Post and arm.** Both are cut from one 36 in oak dowel, 3/4 in across: 260 mm of post, 300 mm
  of arm.
- **Tilt.** A printed block caps the post; a printed fork on the arm straddles it on an M5 bolt
  with a nylon insert nut, tightened until the arm holds its angle, level to 60 degrees up
  (friction holds it there, not a stop; the file says so in a `ponytail:` note). The
  arm's dowel starts 40 mm from the pivot, more than 25 mm from the hinge and the post, so the
  safety check finds no finger gap (ISO 13854).
- **Light.** 250 mm of a 5 V USB LED strip, cut at a 50 mm mark, under the arm. The strip's own
  lead runs to a USB port, so there is nothing to wire.
- **Four requirements**, each a function the check runs:

```python
@requirement
def does_not_tip_with_the_arm_level(design):
    "Does not tip with the arm level, with a hand pressing 2 N down on the end of the arm."
    ...
    r = statics.tipping(design, force=(0.0, 0.0, -PRESS_N), at=tip, payload=False)

@requirement
def led_current_within_usb(design):
    "The LED strip draws no more than a USB 2.0 port supplies (500 mA), with 20 % to spare."
    ...
    i, limit = STRIP["w_per_m"] * length / 1000 / STRIP["v"], USB_A  # I = P / V

@requirement
def hinge_holds_the_arm(design):
    "The hinge's friction holds the arm level against its own weight, with the nut tightened by fingers alone."
    ...
    clamp = torque / (MU_PETG * r_f / 1000 * 2)  # two faces
    nut = NUT_K * clamp * 0.005

@requirement
def post_holds_the_press(design):
    "The post and the base's printed collar keep a safety factor of 3 in bending with the arm level and 2 N on its end."
    ...
```

The strip's 6 W/m is an estimate (a typical listing value for 5 V 2835 strips, 60 LEDs/m, not read
from a datasheet); the 500 mA is the USB 2.0 specification's high-power port (section 7.2.1). The
hinge's friction (0.2, PETG on PETG) is an estimate; its nut factor (0.2) is Shigley's; the oak's
strength (99 MPa) is the USDA Wood Handbook's.

## 4. Price printing as a hobbyist does

```
$ anyshape project settings.fab.rates=hobby
project changed=settings.fab.rates
```

The person prints the three PETG parts at home: $7.25 of filament and machine time, against $60.23
from a print service (step 11).

## 5. Check

```
$ anyshape check
warn code=budget.unknown msg="5 lines have no price, so the total is a lower bound" value=5 unit=lines kind=computed hint="`anyshape bom` lists them; `anyshape source add` prices them"
warn code=sourcing.no_offer path=arm/dowel msg="design:dowel: no offer" kind=computed hint="`anyshape source find '3/4 in oak dowel cut to length'`, then `anyshape source add design:dowel ...`"
...
info code=requirement.ok msg="does_not_tip_with_the_arm_level: arm end at 340 mm, 2 N down on it; line of action 34.4 mm inside the base's edge; mass 1363 g (estimate)" value=34.37 limit=0 unit=mm kind=estimate
info code=requirement.ok msg="led_current_within_usb: 300 mA for 250 mm of strip at 6 W/m and 5 V (estimate), against 500 mA (USB 2.0 specification 7.2.1)" value=0.3 limit=0.417 unit=A kind=estimate
info code=requirement.ok msg="hinge_holds_the_arm: the arm turns the pivot with 0.14 N m; two faces (friction 0.2 estimate, radius 7.7 mm) hold it with 44 N of clamp, 0.044 N m on the M5 nut (nut factor 0.2, Shigley); fingers give about 0.5 N m (estimate)" value=0.044 limit=0.25 unit="N m" kind=estimate
info code=requirement.ok msg="post_holds_the_press: 0.82 N m on the post; oak dowel 1.2 MPa, safety factor 82; printed collar 0.7 MPa, safety factor 33 with layers pulled apart (half strength, estimate)" value=33.2 limit=3 kind=estimate
summary errors=0 warns=6 infos=16 hidden="12 (--all)" checks=16 ms=1772 slowest=safety:445ms
```

All four requirements pass. The six warnings are one thing: five bought items have no price yet.

## 6. The bill, before prices

```
$ anyshape bom
made key=design:base name="Printed foot" qty=1 unit=5.73 ext=5.73 kind=estimate process=fdm
made key=design:fork name="Printed fork at the arm's root" qty=1 unit=0.89 ext=0.89 kind=estimate process=fdm
made key=design:hinge_block name="Printed cap over the post's top" qty=1 unit=0.63 ext=0.63 kind=estimate process=fdm
bought key="M5 x 35 bolt and nyloc nut" qty=1 status=unknown why="no offer: run `anyshape source find 'M5 x 35 bolt and nyloc nut'`"
...
bought key=usb_led_strip_5v qty=1 status=unknown why="no offer: run `anyshape source find 'usb led strip 5v'`"
total made=7.25 bought=0 total=7.25 budget=35 left=27.75 unknown=5
```

## 7. Record where to buy

One offer per item, each with its supplier, link, the date it was read and its kind. Only the
dowel's price was read on a listing; the rest say they are estimates. `--stock 914.4` tells the
bill the dowel is sold as 36 in bars to cut.

```
$ anyshape source add design:weight_plate --supplier Walmart --price 7.53 --pn 'CAP RWP-002.5' --url 'https://www.walmart.com/search?q=CAP+Barbell+2.5+lb+standard+plate' --date 2026-12-12 --kind estimate --note 'single 2.5 lb plate seen in a search result; listing not opened'
offer key=design:weight_plate supplier=Walmart price=7.53 pack=1 pn="CAP RWP-002.5" date=2026-12-12 kind=estimate url="https://www.walmart.com/search?q=CAP+Barbell+2.5+lb+standard+plate"

$ anyshape source add design:dowel --supplier 'Home Depot' --price 6.98 --stock 914.4 --pn '3/4 in x 36 in Oak Round Dowel 10001548' --url 'https://www.homedepot.com/p/3-4-in-x-3-4-in-x-36-in-Oak-Round-Dowel-10001548/206016633' --date 2026-12-12 --kind listing --note 'price from the listing in a search result'
offer key=design:dowel supplier="Home Depot" price=6.98 pack=1 pn="3/4 in x 36 in Oak Round Dowel 10001548" stock_mm=914.4 date=2026-12-12 kind=datasheet url=https://www.homedepot.com/p/3-4-in-x-3-4-in-x-36-in-Oak-Round-Dowel-10001548/206016633

$ anyshape source add usb_led_strip_5v --supplier Amazon --price 7.99 --url 'https://www.amazon.com/s?k=usb+led+strip+5v+warm+white+1m' --date 2026-12-12 --kind estimate --note '1 m 5 V USB LED strip, 2835, 60 LEDs/m, with its lead and plug; typical price, no listing read'
offer key=usb_led_strip_5v supplier=Amazon price=7.99 pack=1 date=2026-12-12 kind=estimate url="https://www.amazon.com/s?k=usb+led+strip+5v+warm+white+1m"

$ anyshape source add 'M5 x 35 bolt and nyloc nut' --supplier 'Home Depot' --price 1.50 --url 'https://www.homedepot.com/s/m5%20x%2035%20bolt' --date 2026-12-12 --kind estimate --note 'one bolt, two washers and a nylon insert nut from the bins; no listing read'
offer key="M5 x 35 bolt and nyloc nut" supplier="Home Depot" price=1.5 pack=1 date=2026-12-12 kind=estimate url=https://www.homedepot.com/s/m5%20x%2035%20bolt
```

## 8. The bill, priced

```
$ anyshape bom
...
bought key=design:dowel name="3/4 in oak dowel cut to length" qty=1 per=bar unit=6.98 ext=6.98 supplier="Home Depot" pn="3/4 in x 36 in Oak Round Dowel 10001548" date=2026-12-12 kind=datasheet
bought key=design:weight_plate name="2.5 lb standard (1 in) cast iron weight plate" qty=1 unit=7.53 ext=7.53 supplier=Walmart pn="CAP RWP-002.5" date=2026-12-12 kind=estimate
bought key=usb_led_strip_5v qty=1 unit=7.99 ext=7.99 supplier=Amazon date=2026-12-12 kind=estimate
total made=7.25 bought=24 total=31.25 budget=35 left=3.75
```

$31.25 of $35. Post and arm come out of one dowel: one bar on the bill.

## 9. Check again

```
$ anyshape check
info code=requirement.ok msg="does_not_tip_with_the_arm_level: arm end at 340 mm, 2 N down on it; line of action 34.4 mm inside the base's edge; mass 1363 g (estimate)" value=34.37 limit=0 unit=mm kind=estimate
info code=requirement.ok msg="led_current_within_usb: 300 mA for 250 mm of strip at 6 W/m and 5 V (estimate), against 500 mA (USB 2.0 specification 7.2.1)" value=0.3 limit=0.417 unit=A kind=estimate
info code=requirement.ok msg="hinge_holds_the_arm: the arm turns the pivot with 0.14 N m; two faces (friction 0.2 estimate, radius 7.7 mm) hold it with 44 N of clamp, 0.044 N m on the M5 nut (nut factor 0.2, Shigley); fingers give about 0.5 N m (estimate)" value=0.044 limit=0.25 unit="N m" kind=estimate
info code=requirement.ok msg="post_holds_the_press: 0.82 N m on the post; oak dowel 1.2 MPa, safety factor 82; printed collar 0.7 MPa, safety factor 33 with layers pulled apart (half strength, estimate)" value=33.2 limit=3 kind=estimate
summary errors=0 warns=0 infos=18 hidden="14 (--all)" checks=16 ms=1725 slowest=safety:449ms
```

Clean. The plate is what holds the lamp up: with `set .plate=0` the tipping requirement fails, and
with `set arm.strip=400` (480 mA) the current one does; the example's test runs both.

## 10. Drawings

```
$ anyshape draw --all
drawing path=/ sheet=A3 scale=1:5 items=7 files=out/drawings/desk_lamp.pdf,out/drawings/desk_lamp.svg,out/drawings/desk_lamp.dxf
drawing path=base sheet=A3 scale=1:2 holes=2 files=out/drawings/desk_lamp-base.pdf,out/drawings/desk_lamp-base.svg,out/drawings/desk_lamp-base.dxf
drawing path=hinge sheet=A3 scale=2:1 holes=2 files=...
drawing path=arm/fork sheet=A3 scale=2:1 holes=2 files=...
```

## 11. How to make it, packaged

```
$ anyshape make --package
make path=base material=PETG process=fdm usd=5.73 h=7.84 why="the design names fdm" alt=sla:6.71,sls:64.81,cnc:255.58
file path=base file=out/print/desk_lamp-base.3mf
file path=base file=out/print/desk_lamp-base.stl
...
total parts=3 distinct=3 usd=7.25 kind=estimate rates=hobby by="own machine"
orders folder=print/ parts=3 qty=3 usd=7.25 lead="9.8 h on your own machine" service_usd=60.23 service_lead="3 to 7 working days" takes=Craftcloud,JLC3DP,Xometry kind=estimate
orders folder=buy/ parts=4 qty=4 usd=24 takes=Amazon,"Home Depot",Walmart kind=estimate
file path=out/orders/index.html
```

`out/orders/` holds a folder per way of getting things: the print files, and the list to buy from
three shops.

## 12. The report

```
$ anyshape report
file path=out/report.html bytes=484333
file path=out/report.md bytes=20046
file path=out/report.pdf bytes=287270
report path=out/report.html gaps=0 errors=0
```

No gap. The report lists what is not verified: the four requirements rest on estimates (the
masses of most parts, the strip's watts per metre, the hinge's friction, printed layers at half
strength), and strength is shown only for the post and the collar it stands in.

## 13. Show the person

```
$ anyshape open --sheet
error code=app.off msg="the window needs the application process, and ANYSHAPE_NO_DAEMON is set" hint="unset ANYSHAPE_NO_DAEMON"
```

This run was headless, so the window stayed shut, as it should. In a person's terminal the same
command starts the application and shows the model with its materials sheet beside it (not run
here).

## What it cost

| Step | Command | Tokens |
|---|---|---:|
| 0 | the prompt | 27 |
| 1 | `anyshape guide --short` | 589 |
| 2 | `anyshape new desk_lamp` | 55 |
| 3 | write `design.py` | 3,177 |
| 4 | `anyshape project settings.fab.rates=hobby` | 19 |
| 5 | `anyshape check` | 563 |
| 6 | `anyshape bom` | 295 |
| 7 | `anyshape source add design:weight_plate` | 116 |
| 8 | `anyshape source add design:dowel` | 139 |
| 9 | `anyshape source add usb_led_strip_5v` | 107 |
| 10 | `anyshape source add 'M5 x 35 bolt and nyloc nut'` | 105 |
| 11 | `anyshape bom` | 243 |
| 12 | `anyshape check` | 265 |
| 13 | `anyshape draw --all` | 153 |
| 14 | `anyshape make --package` | 266 |
| 15 | `anyshape report` | 43 |
| 16 | `anyshape open --sheet` | 38 |
| | **Total** | **6,200** |

Writing the design is 51 % of it. Every command together, guide included, is about 3,000 tokens.
Not counted: the `lib` searches that chose the parts, and the drafts before the final `design.py`. The
first draft's check found what the final
one fixes: a 9.3 mm finger gap between the arm and the hinge (`safety.pinch`), overhangs on the
base, the hinge and the fork that wanted support (`print.overhang`), and a total of $64.52 with the
base priced at service rates (`budget.over`).
