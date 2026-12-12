# gripper

A two-finger parallel gripper for a small robot arm. One MG996R servo turns a printed module 1, 20
tooth pinion; two printed racks mesh on opposite sides of it, so both jaws open and close together
(`a.couple("jaw_a", "pinion", ratio=0.1745)`, mm a degree). A finger screwed to each rack's end closes
on the can. The racks slide on a printed palm between two guide walls; the palm stands on the servo's
tabs on two printed standoffs. Opens 26 to 60 mm. Budget $45.

The can is modeled: a slim 250 ml can, 53 mm across and 134 mm tall (estimate), 300 g (the brief).
`anyshape set .can=0` takes it out; then `anyshape sim sweep pinion` sweeps 0 to 97.4 deg with no
collision. With the can in, the fingers stop on it at 77.35 deg.

## Requirements (anyshape check, 2026-12-12)

| requirement | result | basis |
| --- | --- | --- |
| `holds_the_can` | holds: 4.95 times the can's weight, 2 required | 24.3 N a finger from half the stall torque through the pinion; friction 2 x 0.3 x 24.3 N against 2.94 N (estimate: friction and the hold share) |
| `opens_60_mm` | holds: 60.0 mm | 2 x (13 mm + 0.1745 mm/deg x 97.4 deg) (computed) |
| `pinion_and_racks_mesh` | holds: 2.74 times the yield | `gears.mesh` at 10 mm to the pitch line, contact ratio 1.77; Lewis bending at half the stall torque, `gears.strength` (computed) |
| `fingers_take_the_squeeze` | holds: 2.51 times the yield, 1.90 mm | the full stall squeeze, 48.6 N, at the can's contact centre 37 mm over the finger's 16 x 6 mm tab; `calc beam_cantilever_point` (computed) |

`check` exits 0 with no warning. Bill $15.42 of $45 (`anyshape bom`). A micro servo (SG90) fails
`holds_the_can`: 0.196 N m gives 4.4 N a finger, 0.90 times the weight.

## Numbers and their sources

| number | value | kind | source |
| --- | --- | --- | --- |
| MG996R stall torque | 1.079 N m at 6 V | datasheet | the catalog's drive facts, Waveshare SKU 15299 |
| MG996R no-load speed | 333.6 deg/s | datasheet | the same, 0.18 s per 60 deg |
| held torque | half the stall | estimate | a servo held at stall overheats |
| rack and pinion efficiency | 0.9 | estimate | printed, dry |
| PETG on a painted can | mu 0.3 | estimate | plastics on metal 0.2 to 0.4, not measured |
| can | 53 x 134 mm, 300 g | estimate, the brief | typical slim can; the brief's mass |
| PETG yield, modulus | 47 MPa, 1500 MPa | datasheet | `anyshape/lib/materials.json` |

## Open

- Nothing holds the racks down but gravity and the fingers' weight. Upgrade: a lip on each guide wall
  over the rack's back.
- The grip is a calculation: the simulator does not model a held object slipping
  (`docs/review/gripper.md`, item 7). Test it: hang 600 g in the closed grip.
