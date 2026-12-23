# tendon: a sample extension package (spec 14)

`tendon.routing` adds tendon routes (guide points in one frame, length, bend angles, elastic stretch) and a
backend that writes each exported route as CSV. It reuses Da Ponte's own points, frames and units.

```sh
cd tests/hand
daponte extension list                 # shows the plugin, its effects and "not activated"
daponte extension activate tendon      # allows this exact plugin revision (its SHA-256) to run
daponte build src/hand.dp             # writes finger_flexor.tendon.csv
```

The plugin, `plugin/routing.dp`, is written in Da Ponte: its top module exports the `routing` module (marked
`@mechanics`, as `[extension]` says), and `routing.lower` is the backend that turns a route into files.
Depending on the package never runs it; any edit to it needs activating again.
