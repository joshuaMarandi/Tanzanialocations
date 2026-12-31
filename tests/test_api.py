from fastapi.testclient import TestClient

from api.main import ALL, CREDIT, PROMPT, SITE, app

client = TestClient(app)


def get(path, status=200, **params):
    response = client.get(path, params=params)
    assert response.status_code == status, response.text
    return response.json()


def test_counts():
    counts = get("/")["counts"]
    assert (counts["regions"], counts["districts"], counts["wards"]) == (31, 169, 4076)


def test_credit_terms_and_prompt():
    response = client.get("/regions")
    assert CREDIT in response.headers["x-attribution"]
    assert isinstance(response.json(), list)
    link = f'<a href="{SITE}">{CREDIT}</a>'
    for path in ("/terms", "/prompt"):
        page = client.get(path)
        assert page.status_code == 200 and link in page.text
        assert page.headers["content-type"].startswith("text/plain")


def test_browsers_may_send_extra_headers():
    response = client.options(
        "/regions",
        headers={
            "Origin": "https://example.com",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 200


def test_prompt_examples_are_true():
    ward = "/regions/mbeya/districts/rungwe/wards/kiwira"
    assert get(ward)["post_code"] == "53515" and f'"url":"{ward}"' in PROMPT
    assert {"Ibula", "Kanyegele"} <= set(get(f"{ward}/streets/ibula")["places"])
    assert sum(n.level == "ward" and not n.children for n in ALL) == 2


def test_walk_from_region_to_street():
    assert "Dar es Salaam" in [r["name"] for r in get("/regions")]
    url = "/regions/mbeya"
    for level, name in (("districts", "Rungwe"), ("wards", "Kiwira"), ("streets", "Mpandapanda")):
        url = next(x["url"] for x in get(f"{url}/{level}") if x["name"] == name)
    street = get(url)
    assert street["post_code"] == "53515"
    assert "Ilongoboto" in street["places"]
    assert [p["name"] for p in street["parents"]] == ["Mbeya", "Rungwe", "Kiwira"]


def test_every_location_is_complete_and_reachable():
    for node in ALL:
        assert node.slug and node.name
        if node.level != "street":
            assert node.post_code, node.path
    for node in ALL[::200]:
        assert get(node.path)["name"] == node.name


def test_names_work_as_well_as_slugs():
    assert get("/regions/Dar es Salaam") == get("/regions/dar-es-salaam")


def test_ward_post_codes_are_unique_and_match_their_district():
    wards = [n for n in ALL if n.level == "ward"]
    assert len({w.post_code for w in wards}) == len(wards)
    for ward in wards:
        assert len(ward.post_code) == 5 and ward.post_code.startswith(ward.parent.post_code)


def test_zanzibar():
    zanzibar = [n for n in ALL if n.level == "ward" and n.post_code[0] == "7"]
    assert len(zanzibar) == 110
    assert sum(len(w.children) for w in zanzibar) == 388
    ward = get("/regions/kusini-pemba/districts/chake-chake/wards/kibokoni")
    assert ward["post_code"] == "74221"


def test_package_json_matches_the_csvs():
    from mtaa import tanzania

    tree = tanzania.tree()
    wards = [
        ward
        for region in tree.values()
        for district in region["districts"].values()
        for ward in district["wards"].values()
    ]
    assert sorted(w["ward_post_code"] for w in wards) == sorted(
        n.post_code for n in ALL if n.level == "ward"
    )


def test_blank_street_falls_back_to_place():
    assert get("/regions/mara/districts/musoma-cbd/wards/mukendo/streets")


def test_unknown_location_is_404():
    assert "Nowhere" in get("/regions/mbeya/districts/Nowhere", 404)["detail"]


def test_search():
    results = get("/search", q="kariakoo", level="ward")
    assert results[0]["name"] == "Kariakoo"
    assert len(get("/search", q="majengo", limit=5)) == 5
    get("/search", 422, q="--")
    get("/search", 422, q="a")


def test_post_codes():
    assert get("/postcodes/53515")[0]["name"] == "Kiwira"
    assert len(get("/postcodes/23115")) == 1
    get("/postcodes/00000", 404)
