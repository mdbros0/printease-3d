from test_api_slices import env  # noqa: F401  (env is a fixture)


def test_projects_api_round_trip(env):
    app, c, tmp = env
    app.state.db.execute("insert into models (id, name, source, sha256, ext, created, status) values "
                         "('m1','Chota','upload','abc','3mf','2026-01-01','ready')")
    pid = c.post("/api/projects", json={"name": "Chota set"}).json()["id"]
    assert c.post("/api/projects", json={"name": ""}).status_code == 422
    item = c.post(f"/api/projects/{pid}/items", json={"model_id": "m1", "plate": 1, "copies": 2}).json()
    assert item["status"] == "to_print" and item["copies"] == 2
    assert c.post(f"/api/projects/{pid}/items", json={"model_id": "zz", "plate": 1}).status_code == 404
    assert c.patch(f"/api/projects/{pid}/items/{item['id']}", json={"copies": 0}).status_code == 422
    assert c.patch(f"/api/projects/{pid}/items/{item['id']}", json={"copies": 1}).json()["copies"] == 1
    got = c.get(f"/api/projects/{pid}").json()
    assert got["total"] == 1 and got["items"][0]["model_name"] == "Chota"
    assert c.get("/api/projects").json()[0]["name"] == "Chota set"
    assert c.patch(f"/api/projects/{pid}", json={"name": "Renamed"}).json()["name"] == "Renamed"
    assert c.delete(f"/api/projects/{pid}/items/{item['id']}").status_code == 200
    assert c.delete(f"/api/projects/{pid}").status_code == 200
    assert c.get(f"/api/projects/{pid}").status_code == 404
