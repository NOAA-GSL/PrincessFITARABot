"""PSC, NAICS, salient characteristics and the FAR 8.002 person-checks on the intake."""
import pytest


def _create(client, pr="PR-SRC"):
    client.post("/api/intake", json={"requisition_number": pr, "procurement_name": "Task chairs"})
    return pr


def test_new_intake_has_empty_codes_and_unchecked_person_checks(client):
    data = client.get(f"/api/intake/{_create(client)}").json()["data"]
    assert data["psc_code"] is None and data["naics_code"] is None
    assert data["salient_characteristics"] is None
    assert data["checked_agency_inventory"] is False
    assert data["checked_excess_property"] is False


def test_codes_are_normalised(client):
    pr = _create(client)
    data = client.put(f"/api/intake/{pr}", json={
        "psc_code": " 7110 ", "naics_code": "337214",
        "salient_characteristics": [" Mesh back ", "", "  ", "300 lb capacity"],
    }).json()["data"]
    assert data["psc_code"] == "7110"
    assert data["naics_code"] == "337214"
    assert data["salient_characteristics"] == ["Mesh back", "300 lb capacity"]


def test_psc_is_upper_cased(client):
    pr = _create(client)
    assert client.put(f"/api/intake/{pr}", json={"psc_code": "d302"}).json()["data"]["psc_code"] == "D302"


@pytest.mark.parametrize("body", [
    {"psc_code": "71100"}, {"psc_code": "71-0"}, {"naics_code": "33721"},
    {"naics_code": "33721A"}, {"naics_code": "３３５９９９"}, {"salient_characteristics": ["x" * 201]},
    {"salient_characteristics": [f"c{i}" for i in range(11)]},
])
def test_malformed_values_are_refused(client, body):
    pr = _create(client)
    assert client.put(f"/api/intake/{pr}", json=body).status_code == 422


def test_a_persons_edit_clears_the_suggestion_reason(client, temp_output_dir):
    import json

    pr = _create(client)
    path = temp_output_dir / "sessions" / f"intake-{pr}.json"
    stored = json.loads(path.read_text())
    stored.update(psc_code="7110", psc_code_reason="Office furniture.")
    path.write_text(json.dumps(stored))

    data = client.put(f"/api/intake/{pr}", json={"psc_code": "7125"}).json()["data"]
    assert data["psc_code"] == "7125" and data["psc_code_reason"] is None


def test_an_explicit_null_clears_a_code(client):
    pr = _create(client)
    client.put(f"/api/intake/{pr}", json={"naics_code": "337214", "salient_characteristics": ["a"]})
    data = client.put(f"/api/intake/{pr}", json={"naics_code": None, "salient_characteristics": None}).json()["data"]
    assert data["naics_code"] is None and data["salient_characteristics"] is None


def test_an_update_without_the_codes_leaves_them(client):
    pr = _create(client)
    client.put(f"/api/intake/{pr}", json={"psc_code": "7110"})
    assert client.put(f"/api/intake/{pr}", json={"office": "GSL"}).json()["data"]["psc_code"] == "7110"


def test_person_checks_can_be_ticked_and_unticked(client):
    pr = _create(client)
    assert client.put(f"/api/intake/{pr}", json={"checked_agency_inventory": True}).json()["data"]["checked_agency_inventory"] is True
    assert client.put(f"/api/intake/{pr}", json={"checked_agency_inventory": False}).json()["data"]["checked_agency_inventory"] is False


def _seed(temp_output_dir, pr, **fields):
    import json

    path = temp_output_dir / "sessions" / f"intake-{pr}.json"
    stored = json.loads(path.read_text())
    stored.update(fields)
    path.write_text(json.dumps(stored))


def test_a_lone_reason_is_ignored_and_an_existing_reason_survives(client, temp_output_dir):
    pr = _create(client)
    _seed(temp_output_dir, pr, psc_code="7110", psc_code_reason="Office furniture.")
    data = client.put(f"/api/intake/{pr}", json={"psc_code_reason": "sneaky"}).json()["data"]
    assert data["psc_code_reason"] == "Office furniture."
    data = client.put(f"/api/intake/{pr}", json={"office": "GSL"}).json()["data"]
    assert data["psc_code_reason"] == "Office furniture."


def test_a_lone_reason_without_a_stored_code_is_not_stored(client):
    pr = _create(client)
    data = client.put(f"/api/intake/{pr}", json={"naics_code_reason": "x"}).json()["data"]
    assert data["naics_code_reason"] is None


def test_a_cleared_code_clears_its_reason_even_if_the_update_carries_one(client):
    pr = _create(client)
    data = client.put(f"/api/intake/{pr}", json={"naics_code": None, "naics_code_reason": "x"}).json()["data"]
    assert data["naics_code"] is None and data["naics_code_reason"] is None


def test_salient_characteristics_reason_follows_the_same_rule(client, temp_output_dir):
    pr = _create(client)
    _seed(temp_output_dir, pr, salient_characteristics=["a"], salient_characteristics_reason="Because.")
    data = client.put(f"/api/intake/{pr}", json={"salient_characteristics": ["b"]}).json()["data"]
    assert data["salient_characteristics"] == ["b"] and data["salient_characteristics_reason"] is None
    data = client.put(f"/api/intake/{pr}", json={
        "salient_characteristics": ["c"], "salient_characteristics_reason": "Suggested.",
    }).json()["data"]
    assert data["salient_characteristics_reason"] == "Suggested."
    data = client.put(f"/api/intake/{pr}", json={"salient_characteristics": None}).json()["data"]
    assert data["salient_characteristics"] is None and data["salient_characteristics_reason"] is None
