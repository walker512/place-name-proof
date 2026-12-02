"""Look up multilingual aliases in a local gazetteer without guessing."""
import argparse
from collections import defaultdict
import csv
from dataclasses import dataclass
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
import sys
from unicodedata import category, normalize

MAX_FILE = 1024 * 1024
MAX_ROWS = 5000
MAX_LABEL = 160
FIELDS = ("place_id", "area_id", "locale", "label", "source_ref")
KEY = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}\Z", re.ASCII)
# Intentional subset: language, optional script, optional region. No guesses
# about omitted regions/scripts, legacy tags or private-use syntax.
LOCALE = re.compile(r"[a-z]{2,3}(?:-[a-z]{4})?(?:-(?:[a-z]{2}|[0-9]{3}))?\Z",
                    flags=re.ASCII | re.IGNORECASE)
DANGEROUS_BIDI = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


class InputError(Exception):
    """Validation failure safe to report without echoing source contents."""


def identifier(value):
    if not KEY.fullmatch(value):
        raise InputError("bad place, area or source identifier")
    return value


def locale_key(value):
    if not LOCALE.fullmatch(value):
        raise InputError("bad locale: expected language[-script][-region]")
    return value.lower()


def label_key(value):
    if (not value or value != value.strip() or len(value) > MAX_LABEL
            or not any(category(char)[0] in "LNS" for char in value)
            or any(category(char) in {"Cc", "Cs", "Zl", "Zp"} or char in DANGEROUS_BIDI
                   for char in value)):
        raise InputError("bad label: use a non-empty single line, without edge whitespace")
    return normalize("NFC", value)


@dataclass(frozen=True, order=True)
class Alias:
    place_id: str
    area_id: str
    locale: str
    label: str
    source_ref: str

    def evidence(self):
        return {"place_id": self.place_id, "area_id": self.area_id,
                "label": self.label, "source_ref": self.source_ref}


class Gazetteer:
    def __init__(self, records, digest):
        self.records = tuple(sorted(records))
        self.digest = digest
        self.index = defaultdict(list)
        for alias in self.records:
            self.index[alias.locale, label_key(alias.label)].append(alias)

    @classmethod
    def parse(cls, data):
        if len(data) > MAX_FILE:
            raise InputError("gazetteer exceeds 1 MiB")
        reader = csv.reader(StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
        if tuple(next(reader, ())) != FIELDS:
            raise InputError("expected the exact CSV header from demo.csv")
        records = []
        known_areas = {}
        seen = set()
        for index, fields in enumerate(reader, 2):
            if index > MAX_ROWS + 1:
                raise InputError("gazetteer exceeds 5000 records")
            try:
                if len(fields) != len(FIELDS):
                    raise InputError("row does not have five fields")
                place, area, tag, label, source = fields
                place, area, tag, source = (identifier(place), identifier(area),
                                            locale_key(tag), identifier(source))
                label_key(label)
                if known_areas.setdefault(place, area) != area:
                    raise InputError("same place ID has inconsistent areas")
                record = Alias(place, area, tag, label, source)
                if record in seen:
                    raise InputError("duplicate alias evidence row")
                records.append(record)
                seen.add(record)
            except InputError as exc:
                raise InputError(f"record {index}: {exc}") from exc
        if not records:
            raise InputError("gazetteer has no alias records")
        return cls(records, sha256(data).hexdigest())

    def result(self, tag, norm, candidates, area):
        matches = [entry.evidence() for entry in candidates if area is None or entry.area_id == area]
        places = sorted({match["place_id"] for match in matches})
        return {"locale": tag, "label_nfc": norm, "area_id": area,
                "status": ("not_found" if not places else "resolved" if len(places) == 1 else "ambiguous"),
                "resolved_place_id": places[0] if len(places) == 1 else None,
                "matches": matches}

    def resolve(self, locale, label, area=None):
        tag, norm = locale_key(locale), label_key(label)
        if area is not None:
            identifier(area)
        return {"schema": "place-name-resolution/v1", "gazetteer_sha256": self.digest,
                **self.result(tag, norm, self.index.get((tag, norm), ()), area)}

    def audit(self):
        conflicts = []
        for (tag, norm), candidates in sorted(self.index.items()):
            result = self.result(tag, norm, candidates, None)
            if result["status"] == "ambiguous":
                result["areas_still_ambiguous"] = sorted(
                    area for area in {entry.area_id for entry in candidates}
                    if len({entry.place_id for entry in candidates if entry.area_id == area}) > 1
                )
                conflicts.append(result)
        return {"schema": "place-name-collisions/v1", "gazetteer_sha256": self.digest,
                "aliases": len(self.records), "ambiguities": conflicts}


def load(path):
    if not path.is_file() or path.is_symlink():
        raise InputError("gazetteer must be a regular non-symlink file")
    with path.open("rb") as file:
        return Gazetteer.parse(file.read(MAX_FILE + 1))


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="mode", required=True)
    audit = commands.add_parser("audit", help="list collisions by locale in the whole gazetteer")
    audit.add_argument("gazetteer", type=Path)
    find = commands.add_parser("resolve", help="resolve one label or explicitly refuse ambiguity")
    find.add_argument("gazetteer", type=Path)
    find.add_argument("--locale", required=True)
    find.add_argument("--label", required=True)
    find.add_argument("--area")
    args = cli.parse_args(argv)
    try:
        book = load(args.gazetteer)
        if args.mode == "audit":
            out = book.audit()
            exit_code = 3 if out["ambiguities"] else 0
        else:
            out = book.resolve(args.locale, args.label, args.area)
            exit_code = {"resolved": 0, "ambiguous": 3, "not_found": 4}[out["status"]]
        print(json.dumps(out, ensure_ascii=True, indent=2))
        return exit_code
    except InputError as exc:
        print(str(exc), file=sys.stderr)
    except (OSError, UnicodeError, csv.Error):
        print("could not read the gazetteer as valid UTF-8 CSV", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
