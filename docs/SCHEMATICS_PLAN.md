# Schematics in Da Ponte: research and plan (roadmap item 173)

A schematic that is 99 % right is worse than none: one swapped pin builds a board that does not work. So the rule
for everything below is that Da Ponte never trusts its own output. Every schematic it writes is read back by KiCad, and
the connections KiCad finds must equal the connections the source declared, pin for pin.

## What the research settled

**The pin transform, measured rather than assumed.** Published descriptions disagree on whether symbol coordinates
are y-up or y-down. Da Ponte measured it against KiCad 10's own connectivity engine (`kicad-cli sch export netlist`):
twelve placements of a symbol (four rotations, no mirror, mirror x, mirror y), with a label written where each of
eight candidate transforms puts every pin. Exactly one candidate put every label on exactly its own pin, for both a
two-pin resistor (24/24) and an asymmetric three-pin connector (36/36):

    sheet = at + mirror( rotate_by(-angle)( x, -y ) )

Library coordinates are y-up; the sheet is y-down; the rotation is counter-clockwise on screen; the mirror (`x`
flips the sheet's y, `y` flips its x) applies last. The experiment is kept as a test so a KiCad change is caught.

**Other rules found by experiment:**
- The sub-units inside an embedded symbol (`Conn_01x03_1_1`) must carry the parent's own name; renaming only the
  parent makes the schematic fail to load.
- A label placed exactly on a pin's connection point connects to it, no wire needed.
- Of KiCad 10's 224 symbol libraries, 12,318 symbols are derived (`extends`): reading a symbol means flattening its
  parent's units and pins under its own properties.
- KiCad 10 writes format version 20250114 and reads it natively.

**What goes wrong in practice** (Altium, Elektor, Cadence and KiCad forum sources): symbol and footprint pin numbers
that do not match (a SOT-23-3 footprint under a SOT-23-5 part, a transistor's pins in another maker's order); pin 1
reversed; power inputs with nothing driving them; floating pins nobody decided about; and a board that drifted from
its schematic.

**How others do it.** atopile (a language with modules, typed interfaces such as power rails and I²C, units and
tolerances, and `assert ... within` checks) and SKiDL (Python, ERC, netlists) both describe circuits as code and
leave layout to KiCad. atopile's typed interfaces and tolerance assertions are the closest to Da Ponte, which already
has units and tolerances.

## The design

1. **Real parts.** Symbols come from KiCad's installed libraries (`share/kicad/symbols/*.kicad_sym`), derived
   symbols flattened, multi-unit parts by unit; footprints from `share/kicad/footprints/*.pretty`. A part names both.
2. **Every pin accounted for.** A net lists pins as `"U1.SDA"` or `"U1.4"` (a name must be unambiguous). Every pin
   of every part is in exactly one net or declared unused (`unused: [...]`, written as KiCad no-connect flags); any
   other pin is an error, not a silent float.
3. **Symbol pins against footprint pads.** Every symbol pin number must be a pad of the part's footprint, and every
   pad a pin (or declared mechanical): the SOT-23 trap, caught before KiCad sees it.
4. **Power that is driven.** A net is a power net when its source is declared (a regulator's output, a battery
   connector); Da Ponte writes the `PWR_FLAG` where the power enters, only there.
5. **Electrical sense, in Da Ponte's units.** Nets may carry a voltage with a tolerance (`5 V ± 5%`); a pin may state
   its limits; Da Ponte checks every pin on a net against the net's range (a 5 V output into a 3.3 V input fails).
6. **A schematic people can read.** Parts on a grid with room for their labels; a short wire from each pin, outward
   along the pin's own direction, to a net label. Every connection is a label, so nothing depends on wire routing.
7. **Proof, every build.** `kicad-cli sch erc` must report no errors, and `kicad-cli sch export netlist` must give
   back exactly the declared nets. A difference is a build failure.
8. **One design, schematic to board.** `std.board` takes its nets and footprints from the schematic, and KiCad's DRC
   with `--schematic-parity` confirms the board matches it.
9. **Whole robots.** A robot's `@device` bindings, `fw.body` pins and `@electrical` power tree already describe its
   wiring; Da Ponte generates the robot's schematic from them, one sheet per subsystem, checked the same way.

## Sources

- KiCad file formats and CLI: https://docs.kicad.org/10.0/en/cli/cli.html ; KiCad's own demo schematics and symbol
  libraries in the KiCad 10 install.
- Symbol transforms: https://docs.kicad.org/doxygen/symb__transforms__utils_8cpp_source.html ;
  https://forum.kicad.info/t/inverted-y-axis-in-part-library-editor/3403/14 (disagreeing claims, settled by the
  experiment above).
- Schematic parity: https://docs.kicad.org/doxygen/drc__test__provider__schematic__parity_8cpp_source.html
- ERC and PWR_FLAG: https://forum.kicad.info/t/power-input-pin-not-driven/26316 ;
  https://fosdem.org/2026/events/attachments/3999GS-kicad-erc-love-letter/slides/267701/presentat_lyne5sk.pdf
- Circuits as code: https://github.com/atopile/atopile ; https://hackaday.com/2024/02/06/atopile-wants-you-to-code-schematics ;
  https://pypi.org/pypi/skidl
- Footprint and pinout mistakes: https://resources.altium.com/p/diabolical-footprint-mistakes-and-how-avoid-them-altiumlive-2022 ;
  https://www.elektormagazine.com/index.php/articles/error-analysis-triple-check-footprints-twice
