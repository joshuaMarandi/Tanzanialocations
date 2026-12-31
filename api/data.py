"""Loads locations/*.csv into an in-memory tree: region > district > ward > street.
"""
import csv
import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterator, List, Optional

LOCATIONS_DIR = Path(__file__).resolve().parent.parent / "locations"
LEVELS = ("region", "district", "ward", "street")

QUOTES = str.maketrans({"’": "'", "‘": "'", "´": "'", "“": '"', "”": '"', "–": "-", "‐": "-"})
# Names that the source spells in a way the general rules can't tidy.
NAME_FIXES = {
    "DAR-ES-SALAAM": "Dar es Salaam",
    "MPANDA -CBD": "Mpanda CBD",
    "WANGING'O MBE": "Wanging'ombe",
}


# Cached: names repeat on most of the 68,000 rows, and this dominates load time.
@lru_cache(maxsize=65536)
def clean(text: str) -> str:
    """Collapse whitespace (some cells contain line breaks) and use plain quotes."""
    return " ".join(text.translate(QUOTES).split())


@lru_cache(maxsize=65536)
def display_name(raw: str) -> str:
    if raw in NAME_FIXES:
        return NAME_FIXES[raw]
    # str.title() would turn NG'OMBE into Ng'Ombe.
    name = re.sub(r"(?<![\w'])\w", lambda m: m.group().upper(), raw.lower())
    return re.sub(r"\bCbd\b", "CBD", name)


@lru_cache(maxsize=65536)
def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.translate(QUOTES))
    text = text.encode("ascii", "ignore").decode().lower().replace("'", "")
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


@dataclass
class Location:
    level: str
    name: str
    slug: str
    parent: Optional["Location"] = None
    children: Dict[str, "Location"] = field(default_factory=dict)
    places: Dict[str, str] = field(default_factory=dict)  # streets only: slug -> name
    post_code: Optional[str] = None

    @property
    def ancestors(self) -> List["Location"]:
        """From the region down to the direct parent."""
        return self.parent.ancestors + [self.parent] if self.parent else []

    @property
    def path(self) -> str:
        return "".join(f"/{n.level}s/{n.slug}" for n in self.ancestors + [self])

    def child(self, level: str, raw_name: str, code: Optional[str] = None) -> "Location":
        name = display_name(raw_name)
        slug = slugify(name)
        node = self.children.get(slug)
        if node is None:
            node = self.children[slug] = Location(
                level, name, slug, self if self.level != "country" else None, post_code=code
            )
        return node

    def walk(self) -> Iterator["Location"]:
        for node in self.children.values():
            yield node
            yield from node.walk()


def load(directory: Path = LOCATIONS_DIR) -> Location:
    files = sorted(directory.glob("*.csv"))
    if not files:
        raise FileNotFoundError(f"No location CSV files in {directory}")

    country = Location("country", "Tanzania", "tanzania")
    for file in files:
        with open(file, encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            next(reader)  # header
            for row in reader:
                region, r_code, district, d_code, ward, w_code, street, place = map(clean, row)
                node = (
                    country.child("region", region, r_code)
                    .child("district", district, d_code)
                    .child("ward", ward, w_code)
                )
                # Some wards leave the street column blank and only fill in the
                # place; use the place as the street so that it stays reachable.
                if not slugify(street):
                    street, place = place, ""
                if not slugify(street):
                    continue
                node = node.child("street", street)
                if slugify(place):
                    node.places.setdefault(slugify(place), display_name(place))
    return country
