# Writing CNC jobs in Da Ponte

This guide is for writing a machining job by hand. You need three things: a part made with `@cad`, your machine's limits, and your tools' speeds and feeds.

## The template

Copy this, then change the parts marked with `←`.

```dp
module machining {
    import self.my_part as my_part;                        // ← the file with your @cad part

    export @fabricate(process: cnc) module milling {
        import std.cnc as cnc;

        const router = cnc.machine(name: "My router",      // ← your machine
                                   travel: [400 mm, 400 mm, 75 mm],
                                   max_spindle: 24000 rpm,
                                   max_feed: 5000 [mm/min]);

        // ← your tools: number in the tool rack, size, and the speed/feed you trust for your material
        const mill_6mm = cnc.end_mill(number: 1, diameter: 6 mm, flutes: 2, spindle: 18000 rpm, feed: 600 [mm/min]);
        const mill_3mm = cnc.end_mill(number: 2, diameter: 3 mm, flutes: 2, spindle: 20000 rpm, feed: 500 [mm/min]);

        export const job = cnc.job(
            part: my_part.parts.bracket,                    // ← your part
            stock: cnc.stock_for(my_part.parts.bracket, margin: 5 mm, extra_top: 1 mm, material: "6061 aluminium"),
            machine: router,
            steps: [
                cnc.face(tool: mill_6mm),                   // flatten the top down to the part
                cnc.holes(tool: mill_6mm),                  // every hole on the part
                cnc.profile(tool: mill_3mm, tabs: 4)        // cut the outline, leaving 4 tabs to hold it
            ]
        );
    }
}
```

Then run:

```sh
daponte check machining.dp     # finds mistakes before anything is generated
daponte build machining.dp     # writes build/milling_job.nc and build/milling_job.setup.md
```

Read the setup sheet (`.setup.md`) before you touch the machine. It lists the origin, the tools to load, every step, and every default Da Ponte chose.

## Everything you can write

| Write | Means | Required | Optional (default if left out) |
|---|---|---|---|
| `cnc.machine(...)` | your machine | `name`, `travel`, `max_spindle`, `max_feed` | `tool_length_offsets` (false: re-zero Z by hand) |
| `cnc.stock(...)` | a blank of a given size | `size`, `material` | — |
| `cnc.stock_for(part, ...)` | a blank sized to the part | `margin` (each side), `material` | `extra_top` (0 mm), `extra_bottom` (0 mm) |
| `cnc.end_mill(...)` | a flat end mill | `number`, `diameter`, `flutes` | `spindle`, `feed` |
| `cnc.drill_bit(...)` | a drill | `number`, `diameter` | `spindle`, `feed` |
| `cnc.face(tool:)` | flatten the stock top to the part's height | `tool` | `stepover` (40% of ⌀) |
| `cnc.holes(tool:)` | every hole this tool can make: a drill bit makes the holes of its own size, an end mill the ones it fits inside. Holes with a step of their own are left to it. `named: "bolts"` makes only the holes of that name, a whole pattern at once (`bolts_1`, `bolts_2`, …) | `tool` | `named` (every hole) |
| `cnc.helical_bore(hole:, tool:)` | one hole, spiralling down, and its counterbore if it has one | `hole`, `tool` | `pitch` (10% of ⌀) |
| `cnc.drill(hole:, tool:)` | one hole, pecking down | `hole`, `tool` | `peck` (100% of ⌀) |
| `cnc.counterbore(hole:, tool:)` | only the wide top part of a counterbored hole, for a hole you drill | `hole`, `tool` | `pitch` (10% of ⌀) |
| `cnc.pocket(feature:, tool:)` | clear a pocket or slot of any outline | `feature`, `tool` | `depth_per_pass` (50% of ⌀), `stepover` (40% of ⌀), `finish` (0 mm) |
| `cnc.profile(tool:)` | cut around the outside of the part | `tool` | `depth_per_pass` (50% of ⌀), `tabs` (0), `tab_width` (5 mm), `tab_height` (1 mm), `finish` (0 mm) |
| `cnc.flip()` | stop and turn the part over for a second setup | — | `about` (`"y"`: left and right swap; or `"x"`) |
| `cnc.job(...)` | the whole program | `part`, `stock`, `machine`, `steps` | — |
| `cnc.estimated_time(job)` | rough run time | `job` | — |

Every step also accepts `spindle:` and `feed:` to override the tool's values for that step only.

A single hole is named through the part: `my_part.parts.bracket.features.mount_hole`. The name is the one you gave in `cad.hole(..., name: "mount_hole")`.

## Conventions

- **Origin:** X0 Y0 is the middle of the part, and Z0 is the top of the stock. Set your machine's work offset there. It's the middle even when your design has its own origin at a corner. The setup sheet then says where the design's origin ended up.
- **Units:** write any length unit you like (`mm`, `cm`, `m`); the G-code is always in millimetres.
- **Blind holes and pockets** stop at their depth and are cut from the side they open on. A hole more than twice as wide as the tool is cleared from the middle outwards, so no loose core is left next to the cutter.
- **What's left:** the setup sheet's notes list every hole, pocket, counterbore, countersink and thread that no step makes, and corners too tight for the tool.
- **Through-cuts** go 0.5 mm below the stock, so put a spoilboard under it.
- **Order:** steps run in the order you list them. A tool already in the spindle is not changed again.
- **Tool length:** by default you set Z0 with the first tool, and the program stops (`M0`) after every later tool change so you can touch off Z again. If your machine keeps a tool table, write `tool_length_offsets: true` on `cnc.machine`; the program then uses `G43 H<tool number>` and does not stop.
- **Tabs:** `tabs: 4` leaves four small bridges holding the part to the stock, so it doesn't come loose on the last pass. Cut them with a saw or knife afterwards and file the edges flush. Cut the outline last. If facing the other side would remove the tabs, Da Ponte refuses the job, because the part would come loose. Without tabs, the setup sheet reminds you to hold the part another way.
- **Finishing:** `finish: 0.2 mm` cuts the outline 0.2 mm oversize first, then makes one last lap at the exact size, which gives a cleaner, more accurate wall.
- **Two sides:** put `cnc.flip()` between the steps for the top and the steps for the bottom. The program stops and tells you how to turn the part over. Re-set X0 Y0 at the part centre and Z0 on the new top. After the flip, X is mirrored for you: keep using the design's feature names. Use `extra_bottom:` on `cnc.stock_for` if the blank is thicker underneath too, and put a `cnc.face` after the flip to remove it:

```dp
steps: [
    cnc.face(tool: mill_6mm),          // side 1: face the top
    cnc.holes(tool: mill_6mm),
    cnc.flip(),                        // turn it over (left and right swap)
    cnc.face(tool: mill_6mm),          // side 2: face the other side down to the part
    cnc.profile(tool: mill_3mm, tabs: 4, finish: 0.2 mm)
]
```

## When Da Ponte says no

| Message starts with | What to do |
|---|---|
| `MACHINING_SETUP_INCOMPLETE … has no spindle or feed` | Add `spindle:` and `feed:` to the tool (or the step). |
| `MACHINING_SETUP_INVALID … does not fit in the stock` | Use `cnc.stock_for(...)`, or make `cnc.stock` bigger. |
| `MACHINING_SETUP_INVALID … exceeds … travel` / `tops out at` | The machine can't do it. Choose a smaller stock, a lower speed or another machine. |
| `MACHINING_TOOL_INVALID … too big to helically bore` | Use an end mill about 50–70% of the hole's size. |
| `MACHINING_TOOL_INVALID … the drill bit is ⌀…` | Drill bits must match the hole exactly; use `helical_bore` for other sizes. |
| `MACHINING_SETUP_INVALID … cuts away the tabs` | Put `cnc.profile` after `cnc.flip()` and the `cnc.face`, or make the tabs taller. |
| `MACHINING_TOOL_INVALID … the tool is too wide for pocket` | Use a smaller end mill, or widen the narrowest part of the pocket. |
| `MACHINING_SETUP_INVALID … machine it before cnc.flip()` | A blind hole or pocket is cut from the side it opens on. Move the step. |
| `FEATURE_REFERENCE_INVALID` | The hole name doesn't exist on the part. The message lists the names that do. |
| `MACHINING_SETUP_INVALID … cannot fit … tabs` | Use fewer tabs (`tabs: 2`) or narrower ones (`tab_width: 3 mm`). |
| `MACHINING_SETUP_INVALID … starts with cnc.flip()` | Remove the first `cnc.flip()`: clamp the stock the way the first steps need it. |

## Before running a real machine

The G-code has been checked by Da Ponte, not by your machine. Air-cut it first: spindle off, Z raised, watching the moves. Open the `.nc` file in a G-code viewer. Measure the first part. The setup sheet's "Not checked" section lists what Da Ponte does not model.
