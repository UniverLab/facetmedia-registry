# facet gallery viewer

The gallery viewer renders one folder of assets as a filterable list, one
line per asset grouped under its facet, and keeps itself current while the
tab is visible.

## Contract

The page reads two routes from the folder gallery server:

- `GET /gallery.sig` answers the folder's current signature as plain text.
- `GET /gallery.json` answers the folder object. Beside `folder` and
  `assets`, each card carries `fingerprint` and `updated_at`, and may carry
  a `tools` list of `{label, package}` entries; the folder object carries
  `tool_token`.

Every two seconds while the tab is visible (`document.visibilityState`),
the page fetches `/gallery.sig`. When the answer differs from the signature
it holds, it fetches `/gallery.json` and updates the cards in place: new
cards are inserted, removed cards leave, changed cards refresh their
thumbnail in place. The thumbnail address carries the fingerprint
(`thumb?v=<fingerprint>`), so the browser never shows a stale image. The
scroll position and the selected card do not change. Polling stops while the
tab is hidden and runs once when it becomes visible again.

A card whose `tools` list is not empty shows one button per tool, labelled
with the tool's `label`. Pressing it sends `POST /tool/<n>/<package>` with
the header `X-Facet-Token` set to `tool_token`, and opens the `url` of the
answer in a new tab. An error answer shows its text on the card.

## New cards

A card is marked new while its `fingerprint` is not in the set of opened
fingerprints. The page keeps that set in `localStorage` under the key
`facet-gallery:<folder>`; opening a card adds its fingerprint to the set. A
visible `new` badge marks such cards, and the page title and header show the
count of new cards, for example `(2) facet gallery`.

Every `localStorage` read and write is wrapped: a browser that refuses
storage still shows every card, with nothing marked.
