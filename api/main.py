"""Read-only HTTP API for Tanzania locations. Run: uvicorn api.main:app"""
from enum import Enum
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from .data import LEVELS, Location, load, slugify

SITE = "https://tzlocations.note.co.tz"
CREDIT = "Location data: Tanzania Locations API by NOTE TZ"
TERMS = (Path(__file__).parent / "terms.txt").read_text(encoding="utf-8")
PROMPT = (Path(__file__).parent / "prompt.txt").read_text(encoding="utf-8")

DESCRIPTION = f"""
Regions, districts, wards, streets and places of Tanzania, including Zanzibar. Free, with no API key.

### Credit is required

Show this where users of your app or website can see it:

```html
<a href="{SITE}">{CREDIT}</a>
```

By using the API you accept the [terms of use](/terms).

### Using an AI coding agent?

Paste this [ready-made prompt](/prompt) into Claude, Cursor, Copilot or another agent, and it will know how to use the API.
"""

app = FastAPI(
    title="Tanzania Locations API by NOTE TZ",
    description=DESCRIPTION,
    terms_of_service=f"{SITE}/terms",
    version="1.0.0",
)
# Public, read-only data: let any website call it, whatever headers its HTTP library adds.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
    expose_headers=["X-Attribution", "Link"],
)


@app.middleware("http")
async def add_credit(request, call_next):
    response = await call_next(request)
    response.headers["X-Attribution"] = f"{CREDIT} ({SITE})"
    response.headers["Link"] = f'<{SITE}/terms>; rel="terms-of-service"'
    return response


TANZANIA = load()
ALL = list(TANZANIA.walk())
# (level, searchable slug, name, location); a place points at its street.
SEARCH_INDEX = [(n.level, n.slug, n.name, n) for n in ALL] + [
    ("place", slug, name, n) for n in ALL for slug, name in n.places.items()
]


class Item(BaseModel):
    slug: str
    name: str
    post_code: Optional[str] = None
    url: str


class Parent(BaseModel):
    level: str
    slug: str
    name: str


class Detail(Item):
    level: str
    parents: List[Parent]
    children_count: int


class Street(BaseModel):
    slug: str
    name: str
    url: str
    places: List[str]


class StreetDetail(Street):
    level: str
    post_code: Optional[str]
    parents: List[Parent]


class SearchResult(BaseModel):
    level: str
    name: str
    post_code: Optional[str]
    parents: List[Parent]
    url: str


class SearchLevel(str, Enum):
    region = "region"
    district = "district"
    ward = "ward"
    street = "street"
    place = "place"


def post_code(node: Location) -> Optional[str]:
    """Streets have no code of their own; they use their ward's."""
    return node.parent.post_code if node.level == "street" else node.post_code


def parents(nodes: List[Location]) -> List[dict]:
    return [{"level": n.level, "slug": n.slug, "name": n.name} for n in nodes]


def item(node: Location) -> dict:
    return {"slug": node.slug, "name": node.name, "post_code": post_code(node), "url": node.path}


def detail(node: Location) -> dict:
    return {
        **item(node),
        "level": node.level,
        "parents": parents(node.ancestors),
        "children_count": len(node.children),
    }


def street_item(node: Location) -> dict:
    return {**item(node), "places": sorted(node.places.values())}


def children(node: Location) -> List[Location]:
    return sorted(node.children.values(), key=lambda n: n.name)


def find(*names: str) -> Location:
    """Walk down from the country. Accepts slugs or names, in any case."""
    node = TANZANIA
    for level, name in zip(LEVELS, names):
        found = node.children.get(slugify(name))
        if found is None:
            raise HTTPException(404, f"No {level} '{name}' in {node.name}")
        node = found
    return node


@app.get("/", tags=["info"])
def index():
    counts = {f"{level}s": sum(n.level == level for n in ALL) for level in LEVELS}
    return {
        "name": app.title,
        "docs": "/docs",
        "prompt": "/prompt",
        "terms": "/terms",
        "credit": f"{CREDIT} ({SITE})",
        "counts": counts,
    }


@app.get("/terms", response_class=PlainTextResponse, tags=["info"])
def terms():
    """Terms of use, including the credit to show."""
    return TERMS


@app.get("/prompt", response_class=PlainTextResponse, tags=["info"])
def prompt():
    """A prompt to paste into an AI coding agent so that it can use this API."""
    return PROMPT


@app.get("/regions", response_model=List[Item], tags=["locations"])
def list_regions():
    return [item(n) for n in children(TANZANIA)]


@app.get("/regions/{region}", response_model=Detail, tags=["locations"])
def get_region(region: str):
    return detail(find(region))


@app.get("/regions/{region}/districts", response_model=List[Item], tags=["locations"])
def list_districts(region: str):
    return [item(n) for n in children(find(region))]


@app.get("/regions/{region}/districts/{district}", response_model=Detail, tags=["locations"])
def get_district(region: str, district: str):
    return detail(find(region, district))


@app.get(
    "/regions/{region}/districts/{district}/wards", response_model=List[Item], tags=["locations"]
)
def list_wards(region: str, district: str):
    return [item(n) for n in children(find(region, district))]


@app.get(
    "/regions/{region}/districts/{district}/wards/{ward}",
    response_model=Detail,
    tags=["locations"],
)
def get_ward(region: str, district: str, ward: str):
    return detail(find(region, district, ward))


@app.get(
    "/regions/{region}/districts/{district}/wards/{ward}/streets",
    response_model=List[Street],
    tags=["locations"],
)
def list_streets(region: str, district: str, ward: str):
    return [street_item(n) for n in children(find(region, district, ward))]


@app.get(
    "/regions/{region}/districts/{district}/wards/{ward}/streets/{street}",
    response_model=StreetDetail,
    tags=["locations"],
)
def get_street(region: str, district: str, ward: str, street: str):
    node = find(region, district, ward, street)
    return {**detail(node), **street_item(node)}


@app.get("/search", response_model=List[SearchResult], tags=["lookup"])
def search(
    q: str = Query(min_length=2, max_length=100, description="Part of a name, e.g. kariakoo"),
    level: Optional[SearchLevel] = None,
    limit: int = Query(20, ge=1, le=100),
):
    """Find locations by name. Exact matches first, then prefixes, then the rest."""
    term = slugify(q)
    if not term:
        raise HTTPException(422, "q must contain letters or digits")
    hits = [
        hit for hit in SEARCH_INDEX if term in hit[1] and (level is None or hit[0] == level.value)
    ]
    # Stable sort: within a rank, larger areas stay ahead of places.
    hits.sort(key=lambda hit: 0 if hit[1] == term else 1 if hit[1].startswith(term) else 2)
    return [
        {
            "level": kind,
            "name": name,
            "post_code": post_code(node),
            "parents": parents(node.ancestors + ([node] if kind == "place" else [])),
            "url": node.path,
        }
        for kind, _, name, node in hits[:limit]
    ]


@app.get("/postcodes/{code}", response_model=List[Detail], tags=["lookup"])
def by_post_code(code: str):
    """The region, district or ward with this post code (Dar es Salaam's 11 is a region and a district)."""
    found = [n for n in ALL if n.level != "street" and n.post_code == code]
    if not found:
        raise HTTPException(404, f"No location with post code '{code}'")
    return [detail(n) for n in found]
