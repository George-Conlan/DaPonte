# tendon: a sample extension package (spec 14)

`tendon.routing` adds tendon routes (guide points in one frame, length, bend angles, elastic stretch) and a
backend that writes each exported route as CSV. It reuses Veyra's own points, frames and units.

```sh
cd tests/hand
veyra extension list                 # shows the plugin, its effects and "not activated"
veyra extension activate tendon      # allows this exact plugin revision (its SHA-256) to run
veyra build src/hand.vey             # writes finger_flexor.tendon.csv
```

The plugin, `plugin/routing.vey`, is written in Veyra: its top module exports the `routing` module (marked
`@mechanics`, as `[extension]` says), and `routing.lower` is the backend that turns a route into files.
Depending on the package never runs it; any edit to it needs activating again.
