# Place Name Proof

An offline check for teams maintaining multilingual visitor maps, signs, and
itineraries. Each supplied alias belongs to a stable place ID and a source
reference. If a label can refer to two places, the resolver returns both with
evidence instead of silently picking the first.

## Run

Python 3.10+, standard library only. The included gazetteer is **entirely
fictional**.

```sh
python place_name_proof.py audit demo.csv
python place_name_proof.py resolve demo.csv --locale en --label "Lantern Hall"
python place_name_proof.py resolve demo.csv --locale en --label "Lantern Hall" --area demo-south
python place_name_proof.py resolve demo.csv --locale zh-Hant --label "紙燈廳"
python -m unittest -v
```

The first lookup refuses to pick either Lantern Hall; the scoped lookup
returns `demo-south-hall`. Supplying the area is not a blanket override:
`Willow Way` still refers to two places within `demo-west`. Repeated evidence
for the same ID is not a collision. The audit identifies where an area
disambiguates a label and where it cannot.

## Supply your own gazetteer

Use UTF-8 CSV and the exact header from `demo.csv`.

| Column | Meaning |
| --- | --- |
| `place_id` | Stable ID; every alias for a place shares it. |
| `area_id` | One known area per place. An area filters matches only when explicitly supplied. |
| `locale` | Language, optional script, optional region (such as `zh-Hant` or `en-GB`). |
| `label` | An alias as written in that source and locale. |
| `source_ref` | Short local ID for the source (for example, `sign-inventory-v3`), not a URL. |

ID fields use lowercase ASCII letters, digits, and `._-`. Label comparisons
use Unicode NFC so composed and decomposed spelling match. They remain
case-sensitive and preserve diacritics, script, and width. The locale tag
itself is case-insensitive, but there is **no fallback** to another language,
script, or region. Add explicit aliases to your data when multiple forms
really do denote the same place. Source labels appear in JSON as Unicode
strings (non-ASCII characters may appear escaped).

The JSON includes the input bytes' SHA-256, matching stable IDs, aliases as
written, and supplied source references. The hash identifies the snapshot; it
does not validate data accuracy or verify a source document. A resolution
only asserts that exactly one ID matched this snapshot and scope.

| Exit | Meaning |
| --- | --- |
| 0 | Unique match; or audit found no collisions. |
| 2 | Malformed or unavailable input. |
| 3 | Ambiguous lookup; or audit detected a collision. |
| 4 | No matching alias in the selected locale and area. |

No translation, fuzzy matching, homograph detection, route generation, or
external geocoding. Run on a trusted local file. The CSV is bounded to 1 MiB
and 5,000 alias rows. Output contains supplied labels and references; do not
publish records you are not authorized to share.

MIT · walker512
