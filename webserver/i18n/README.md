# Shared English/German text library

English is the source and default language. The application supports English and
German through **app.en.json** and **app.de.json**. Each file contains messages,
issue-code labels and help topics. These are the only maintained catalogs.

The workspace and public pages load static/station-i18n.js. Its application API is
appI18n; stationI18n remains a compatibility alias for existing station forms.
The former station-catalog URLs return the shared catalog, and the former help
URLs return its help section. No separately maintained copies or runtime package
dependencies are required.

## Text and data

- Add each complete English message and German translation to both catalogs.
  Keep the same named placeholders. Use parameterized sentences, avoiding fragments
  when the word order depends on language.
- Static labels use data-i18n; attributes use data-i18n-title,
  data-i18n-placeholder or data-i18n-aria-label. Put the binding on a text span
  beside a control, never on a parent whose contents include editable controls.
- Dynamic text uses appI18n.t(key, values) and appI18n.set(node, message).
  A function passed to set is evaluated again on a language change. Bind a text
  node when its parent also contains controls or other child elements.
- Use appI18n.plural(one, other, count, values) for singular/plural choices and
  Intl for numbers/dates. Keep observation timestamps explicitly UTC and the
  account monitor explicitly Europe/Berlin; language changes neither reference.
- Registry/API identifiers, station names, notes, original source evidence,
  coordinates and scientific values are data, not text-library keys.
  Translate controlled status labels and UI explanations, never stored records.
- Backend pipeline details and recipe notes may carry a key/values object in an
  additive presentation field. The original English field remains available to
  existing callers. Register every such key and its parameters in both catalogs.

One Language selector and one browser preference apply across public stations,
public weather and model results, sign-in/password changes, workspace,
station management, accounts and help.
Without an explicit choice, English is used regardless of browser language.
The old help preference is migrated once. A supported lang query parameter takes
precedence and is updated when the user changes language, for example
/weather?lang=de. The public forecast help and pipeline statuses use both catalogs.
This preference has no effect on access permissions.

Known user-facing errors are translated. Unknown diagnostics receive a localized
generic failure message rather than an English suffix inside a German sentence;
their original diagnostic is retained in the browser console. Detailed worker
logs remain explicitly labelled English technical logs. Original free record text
and historical provenance retain their source language.

The workspace redraws maps/charts on changes while retaining selections and form
values. Bound nodes and detached chart canvases are released after replacement so
polling views do not retain all previous tables.

## Checks

~~~sh
python3 -B -m unittest webserver.test_i18n
~~~

The contracts check catalog keys/placeholders, all page bindings, literal frontend
message calls, help parity and structured pipeline messages. The existing HTTP
tests cover catalog routes and authorization. The expanded
webserver/test_stations_browser.mjs checks both languages, public release/privacy,
all seven workspace tabs, shared help, login errors, account administration,
form draft preservation and unchanged stored identifiers in a disposable preview.
It requires a fresh local Chrome CDP endpoint; use no real credentials.

English fallback keeps the interface usable if a catalog cannot load. Missing
keys encountered by the translator are available in appI18n.missing; browser
acceptance checks require this set to be empty. Catalog parity alone does not
prove that a newly added interface string has been extracted.


## Infiltration help

Five contextual topics cover method selection, saved-map provenance and each of
the three parameter maps. The conductivity, suction-deficit and impervious-share
headings have their own information buttons. Existing constant-rate help remains
specific to that comparison method. Rainfall, initialization, recipe and result
help distinguish gross rainfall from already prepared effective rainfall.

Help sections may include `links`, a list of `{label, url}` provider references.
The renderer creates text links with `https://` URLs only, in a separate tab with
`noopener noreferrer`; it does not interpret catalog text as HTML. Translate the
link label while retaining the provider URL. Longer dialogs open at the beginning
so their title and schematic remain visible. Both new workflow diagrams and the
three parameter schematics use the existing canvas drawing primitives.
[Detailed workflow and source evidence](../../docs/green_ampt_workflow.md).


## Consolidated manual editions

The structured `/help` reader follows the same persisted language preference as
the application. Its 16 chapters and 40 source records come from the maintained
English/German Markdown and one source catalog under `docs/manual/`; they are not
additional copies of the application message catalog. Stable chapter/source IDs
allow language changes to retain the selected topic. Both PDFs, offline HTML and
runtime chapter JSON share a build revision, tested anchors and a rendered-file
manifest. [Manual build](../../docs/manual/README.md).
