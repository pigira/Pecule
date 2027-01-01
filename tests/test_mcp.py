"""The MCP server: its switch in Paramètres, its guards, and its only tool so far."""

import re
from html import unescape
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from app.config import Settings
from app.main import create_app
from tests.conftest import BASE_URL, EUR_ETF_LOT

HOME_SERVER = "http://nas.local:8000"
PEA = {
    "name": "PEA Démo",
    "envelope_type": "pea",
    "broker": "Courtier Démo",
    "site": "https://courtier.example",
    "how_to_get_statements": "Menu Documents.\nUn PDF par ordre.",
    "order_fee_pct": "0,5",
}


def ask(client: TestClient, method: str, headers: dict[str, str] | None = None, **params: Any):
    """One message, as an AI tool sends it."""
    message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    accept = {"Accept": "application/json, text/event-stream"}
    return client.post("/mcp", json=message, headers={**accept, **(headers or {})})


def call(client: TestClient, tool: str = "list_envelopes", **headers: str) -> dict[str, Any]:
    answer = ask(client, "tools/call", headers, name=tool, arguments={})
    assert answer.status_code == 200, answer.text
    return answer.json()["result"]


def turn(client: TestClient, on: bool) -> Response:
    data = {"mcp": "on" if on else "off"}
    return client.post("/settings/mcp", data=data, follow_redirects=False)


def envelopes_read(client: TestClient) -> list[dict[str, Any]]:
    result = call(client)
    assert not result.get("isError"), result
    return result["structuredContent"]["envelopes"]


def tools(client: TestClient) -> list[dict[str, Any]]:
    return ask(client, "tools/list").json()["result"]["tools"]


# ---- the switch -----------------------------------------------------------------------


def test_it_is_off_on_a_new_database_and_every_tool_refuses(client: TestClient) -> None:
    names = [tool["name"] for tool in tools(client)]
    assert names == ["list_envelopes"]
    for name in names:
        result = call(client, name)
        assert result["isError"]
        assert "Le serveur MCP de Pécule est désactivé" in result["content"][0]["text"]
        assert "Compte par défaut" not in str(result)


def test_it_answers_once_on_and_refuses_as_soon_as_it_is_off(client: TestClient) -> None:
    assert turn(client, on=True).headers["location"] == "/settings#mcp"
    assert [envelope["name"] for envelope in envelopes_read(client)] == ["Compte par défaut"]
    turn(client, on=False)
    assert call(client)["isError"]


def test_it_stays_on_after_a_restart(client: TestClient, settings: Settings) -> None:
    turn(client, on=True)
    with TestClient(create_app(settings), base_url=BASE_URL) as restarted:
        assert envelopes_read(restarted)


def test_an_unknown_choice_changes_nothing(client: TestClient) -> None:
    turn(client, on=True)
    client.post("/settings/mcp", data={"mcp": "maybe"})
    client.post("/settings/mcp", data={})
    assert envelopes_read(client)


# ---- what the tool gives --------------------------------------------------------------


def test_the_envelopes_are_read_without_any_figure(client: TestClient) -> None:
    client.post("/settings/envelopes", data=PEA)
    client.post("/lots", data={**EUR_ETF_LOT, "envelope_id": "2"})
    turn(client, on=True)
    assert envelopes_read(client) == [
        {
            "name": "Compte par défaut",
            "type": "CTO",
            "site": None,
            "how_to_get_statements": None,
        },
        {
            "name": "PEA Démo",
            "type": "PEA",
            "site": "https://courtier.example",
            "how_to_get_statements": "Menu Documents.\nUn PDF par ordre.",
        },
    ]


def test_every_tool_only_reads(client: TestClient) -> None:
    assert all(tool["annotations"]["readOnlyHint"] for tool in tools(client))


# ---- Paramètres -----------------------------------------------------------------------


def section(client: TestClient) -> str:
    page = unescape(client.get("/settings").text)
    return page.split('id="mcp"')[1].split("</section>")[0]


def command(client: TestClient) -> str:
    return re.search(r"<code>(claude mcp add .*?)</code>", section(client))[1]


def test_the_page_warns_before_it_is_turned_on(client: TestClient) -> None:
    off = section(client)
    warning = "vos relevés et tout ce que les outils renvoient quittent cet ordinateur"
    assert off.index(warning) < off.index("Activer le serveur MCP")
    assert "claude mcp add" not in off

    turn(client, on=True)
    assert "Désactiver le serveur MCP" in section(client) and warning in section(client)


def test_the_command_has_the_address_pecule_was_opened_with(settings: Settings) -> None:
    hosts = settings.model_copy(update={"allowed_hosts": "127.0.0.1,nas.local"})
    app = create_app(hosts)
    with TestClient(app, base_url=HOME_SERVER) as client:
        turn(client, on=True)
        assert command(client) == (
            "claude mcp add --transport http --scope user pecule http://nas.local:8000/mcp"
        )
        assert envelopes_read(client)


def test_in_english_the_command_asks_for_english_answers(client: TestClient) -> None:
    client.cookies.set("pecule_language", "en")
    turn(client, on=True)
    assert command(client).endswith('/mcp --header "Pecule-Language: en"')
    turn(client, on=False)
    client.cookies.clear()
    text = call(client, **{"Pecule-Language": "en"})["content"][0]["text"]
    assert "Pécule's MCP server is turned off" in text


# ---- the guards -----------------------------------------------------------------------


@pytest.mark.parametrize("on", [True, False])
def test_an_unknown_host_is_refused(client: TestClient, on: bool) -> None:
    turn(client, on=on)
    answer = ask(client, "tools/list", {"Host": "evil.example"})
    assert answer.status_code == 400 and "list_envelopes" not in answer.text


@pytest.mark.parametrize("origin", ["https://evil.example", "http://127.0.0.1:9999", "null"])
@pytest.mark.parametrize("method", ["POST", "GET", "DELETE", "OPTIONS"])
def test_the_origin_of_another_site_is_refused(
    client: TestClient, method: str, origin: str
) -> None:
    turn(client, on=True)
    answer = client.request(method, "/mcp", headers={"Origin": origin})
    assert answer.status_code == 403
    assert "access-control-allow-origin" not in answer.headers


def test_the_address_of_pecule_is_an_accepted_origin(client: TestClient) -> None:
    turn(client, on=True)
    assert ask(client, "tools/list", {"Origin": BASE_URL}).status_code == 200


def test_another_site_cannot_turn_it_on(client: TestClient) -> None:
    answer = client.post(
        "/settings/mcp", data={"mcp": "on"}, headers={"Origin": "https://evil.example"}
    )
    assert answer.status_code == 403
    assert call(client)["isError"]
