"""Every NIFTY route refuses anonymous and forged requests, and survives hostile input."""

from urllib.parse import quote

from test.test_nifty_algo_safety_center import client as client
from test.test_nifty_algo_safety_center import login
from test.test_nifty_algo_safety_center import store as store

JSON = {"Accept": "application/json"}
# Discord cannot sign in: its Ed25519 signature is the credential, so it is CSRF exempt.
SIGNED = "/api/nifty-algo/discord/interactions/"
HOSTILE = ("' OR '1'='1", "1; DROP TABLE nifty_algo_state; --", "..%2f..%2fetc", "-1", "9" * 40)


def routes(client):
    """(method, path) for every NIFTY API route, with path parameters filled in."""
    found = []
    for rule in client.application.url_map.iter_rules():
        if not rule.rule.startswith("/api/nifty-algo"):
            continue
        values = {
            name: 1 if type(converter).__name__ == "IntegerConverter" else "a" * 32
            for name, converter in rule._converters.items()
        }
        path = client.application.url_map.bind("localhost").build(rule.endpoint, values)
        found += [(method, path) for method in rule.methods - {"HEAD", "OPTIONS"}]
    assert len(found) > 50, "the sweep must see the whole blueprint"
    return found


def test_every_route_refuses_an_anonymous_caller(client):
    token = {**JSON, "X-CSRFToken": client.get("/fixture-csrf").json["token"]}
    for method, path in routes(client):
        response = client.open(path, method=method, json={}, headers=token)
        assert response.status_code == 401, (method, path, response.status_code)


def test_every_write_refuses_a_signed_in_request_without_a_csrf_token(client):
    login(client)
    writes = [(m, p) for m, p in routes(client) if m != "GET" and not p.startswith(SIGNED)]
    assert writes
    for method, path in writes:
        response = client.open(path, method=method, json={}, headers=JSON)
        assert response.status_code == 400, (method, path, response.status_code)


def test_hostile_path_and_query_values_never_cause_a_server_error(client, store):
    login(client)
    reads = [path for method, path in routes(client) if method == "GET"]
    assert reads
    for path in reads:
        for value in HOSTILE:
            query = "&".join(
                f"{name}={quote(value)}"
                for name in ("start", "end", "limit", "offset", "before", "year", "mode", "period")
            )
            for url in (f"{path}?{query}", path.replace("a" * 32, quote(value, safe=""))):
                response = client.get(url, headers=JSON)
                assert response.status_code < 500, (url, response.status_code)
    assert store.ensure_user  # the store is still usable after every probe
    assert store.safety_status("security-probe") is not None


def test_a_number_too_large_for_the_database_is_refused_not_a_server_error(client, store):
    headers = {**JSON, **login(client)}
    client.application.config["PROPAGATE_EXCEPTIONS"] = False
    big = "9" * 40
    probes = [(m, p.replace("/1", "/" + big)) for m, p in routes(client) if "/1" in p]
    probes.append(("GET", f"/api/nifty-algo/calendar/versions?year={big}"))
    assert len(probes) > 5
    for method, url in probes:
        response = client.open(url, method=method, json={}, headers=headers)
        assert response.status_code < 500, (method, url, response.status_code)
