# model-watch

Monthly canopy graph: checks facet's pinned models and package versions for
newer releases or better models per capability, and queues one update spec
per finding into the `facetmedia-next-registry` queue. It never changes code
itself; applying updates is out of scope.

## Watched-pin list

[watched-pins.toml](watched-pins.toml): one `[[pin]]` row per `[[models]]`
entry across `packages/*/package.toml` (package, model id, current
revision/URL/sha256, and the public `check` endpoint: Hugging Face API, PyPI
JSON, or GitHub releases). Only public release information is used, and no
credentials are required. When a manifest gains a pin, add its row here.

## Cadence

Monthly, on the 1st at 08:00: `0 8 1 * *`. The cron trigger is applied live
after import (it is not stored in `graph.json`).

## Register (graph import)

From the registry root:

```sh
canopy graph import graphs/model-watch/graph.json --workdir "$PWD"
```

Import never overwrites an existing graph. After import, set the monthly cron
trigger (`0 8 1 * *`) live from the TUI or a graph trigger update, and bind
the `CheckPins` agent node to a platform/model (it ships without a harness so
the operator picks one with quota). Each run writes
`graphs/model-watch/last-report.md` (current versus latest per pin) and
queues exactly one spec per worthwhile finding into queue
`11cf01d0-3a16-47c4-9b7b-7bc225c8df6e`.
