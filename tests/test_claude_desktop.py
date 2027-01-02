"""The extension for Claude Desktop: the file that Paramètres gives, then that same file run as
Claude Desktop does, in front of a Pécule that answers, is stopped, is off or cannot be reached."""

import json
import os
import shutil
import socket
import subprocess
import threading
import time
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services import mcp_switch

NODE = shutil.which("node")
# The application needs no Node: only these tests do. They always run in the CI.
needs_node = pytest.mark.skipif(
    NODE is None and "CI" not in os.environ, reason="Node.js is not installed"
)
URL = "/settings/claude-desktop.mcpb"
PROTOCOL = "2025-06-18"


# ---- the file -------------------------------------------------------------------------


def download(client: TestClient) -> zipfile.ZipFile:
    return zipfile.ZipFile(BytesIO(client.get(URL).content))


def manifest(client: TestClient) -> dict[str, Any]:
    return json.loads(download(client).read("manifest.json"))


def test_it_is_a_file_to_save(client: TestClient) -> None:
    answer = client.get(URL)
    assert answer.headers["content-disposition"] == 'attachment; filename="pecule.mcpb"'
    names = download(client).namelist()
    assert names == ["manifest.json", "server/relay.js", "server/config.json"]


def test_the_same_download_gives_the_same_file(client: TestClient) -> None:
    assert client.get(URL).content == client.get(URL).content


def test_only_the_address_is_asked_and_the_one_in_use_is_suggested(settings: Settings) -> None:
    hosts = settings.model_copy(update={"allowed_hosts": "nas.local"})
    with TestClient(create_app(hosts), base_url="http://nas.local:8000") as client:
        asked = manifest(client)["user_config"]
    assert list(asked) == ["address"]
    assert asked["address"]["default"] == "http://nas.local:8000"


def test_it_is_in_the_language_of_the_page(client: TestClient) -> None:
    assert manifest(client)["user_config"]["address"]["title"] == "Adresse de Pécule"
    client.cookies.set("pecule_language", "en")
    assert manifest(client)["user_config"]["address"]["title"] == "Address of Pécule"


def test_parametres_offers_it_once_the_server_is_on(client: TestClient) -> None:
    assert URL not in client.get("/settings").text
    client.post("/settings/mcp", data={"mcp": "on"})
    assert f'href="{URL}"' in client.get("/settings").text


# ---- the extension at work ------------------------------------------------------------


class Extension:
    """The downloaded file, unpacked and started with what its manifest says."""

    def __init__(self, client: TestClient, folder: Path, address: str) -> None:
        download(client).extractall(folder)
        config = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        config = config["server"]["mcp_config"]
        assert config["command"] == "node"
        arguments = [value.replace("${__dirname}", str(folder)) for value in config["args"]]
        variables = {
            name: value.replace("${user_config.address}", address)
            for name, value in config["env"].items()
        }
        self.process = subprocess.Popen(
            [NODE or "node", *arguments],
            env={**os.environ, **variables},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
        )
        self.last_id = 0
        self.notifications: list[str] = []

    def ask(self, method: str, **params: Any) -> dict[str, Any]:
        self.last_id += 1
        self._write({"id": self.last_id, "method": method, "params": params})
        while True:
            message = json.loads(self.process.stdout.readline())
            if message.get("id") == self.last_id:
                return message
            self.notifications.append(message["method"])

    def _write(self, message: dict[str, Any]) -> None:
        self.process.stdin.write(
            json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False) + "\n"
        )
        self.process.stdin.flush()

    def start(self) -> dict[str, Any]:
        client_info = {"name": "test", "version": "1"}
        answer = self.ask(
            "initialize", protocolVersion=PROTOCOL, capabilities={}, clientInfo=client_info
        )
        self._write({"method": "notifications/initialized"})
        return answer["result"]

    def tools(self) -> list[str]:
        return [tool["name"] for tool in self.ask("tools/list")["result"]["tools"]]

    def call(self, name: str) -> tuple[bool, str]:
        """Is it an error, and its text."""
        result = self.ask("tools/call", name=name, arguments={})["result"]
        return bool(result.get("isError")), result["content"][0]["text"]


Start = Callable[[str], Extension]


@pytest.fixture
def start(client: TestClient, tmp_path: Path) -> Iterator[Start]:
    """Starts the extension with the address typed by the user."""
    started = []

    def run(address: str) -> Extension:
        extension = Extension(client, tmp_path / f"extension-{len(started)}", address)
        started.append(extension)
        return extension

    yield run
    for extension in started:
        extension.process.kill()
        extension.process.wait()
        extension.process.stdout.close()


@contextmanager
def pecule(app: FastAPI, port: int = 0) -> Iterator[int]:
    """Pécule on a real port, which it gives."""
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started:
        assert thread.is_alive() and time.monotonic() < deadline, "Pécule did not start"
        time.sleep(0.01)
    try:
        yield server.servers[0].sockets[0].getsockname()[1]
    finally:
        server.should_exit = True
        thread.join()


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def app_on(settings: Settings) -> FastAPI:
    app = create_app(settings)
    with app.state.session_factory() as session:
        mcp_switch.turn(session, on=True)
    return app


@needs_node
def test_it_lists_the_envelopes(app_on: FastAPI, start: Start) -> None:
    with pecule(app_on) as port:
        extension = start(f"http://127.0.0.1:{port}")
        assert extension.start()["serverInfo"]["name"] == "pecule"
        assert extension.tools() == ["list_envelopes"]
        is_error, text = extension.call("list_envelopes")
    assert not is_error and "Compte par défaut" in text


@needs_node
@pytest.mark.parametrize("typed", ["127.0.0.1:{port}", " http://127.0.0.1:{port}/settings#mcp "])
def test_an_address_typed_loosely_is_understood(app_on: FastAPI, start: Start, typed: str) -> None:
    with pecule(app_on) as port:
        extension = start(typed.format(port=port))
        extension.start()
        assert extension.tools() == ["list_envelopes"]


@needs_node
def test_a_tool_added_to_pecule_appears(app_on: FastAPI, start: Start) -> None:
    with pecule(app_on) as port:
        extension = start(f"http://127.0.0.1:{port}")
        extension.start()

        def new_tool() -> str:
            return "new answer"

        app_on.state.mcp_server.add_tool(new_tool)
        assert extension.tools() == ["list_envelopes", "new_tool"]
        assert extension.call("new_tool") == (False, "new answer")


@needs_node
def test_off_it_says_where_to_turn_it_on(settings: Settings, start: Start) -> None:
    with pecule(create_app(settings)) as port:
        extension = start(f"http://127.0.0.1:{port}")
        extension.start()
        is_error, text = extension.call("list_envelopes")
    assert is_error and "Le serveur MCP de Pécule est désactivé" in text


@needs_node
def test_it_starts_before_pecule_then_finds_its_tools(app_on: FastAPI, start: Start) -> None:
    port = free_port()
    extension = start(f"http://127.0.0.1:{port}")
    assert extension.start()["protocolVersion"] == PROTOCOL
    assert extension.tools() == ["pecule_connection"]
    is_error, text = extension.call("pecule_connection")
    assert is_error and "Pécule est arrêté" in text and f"http://127.0.0.1:{port}" in text

    with pecule(app_on, port):
        is_error, text = extension.call("pecule_connection")
        assert not is_error and "Pécule répond" in text and "Paramètres" in text
        assert extension.notifications == ["notifications/tools/list_changed"]
        assert extension.tools() == ["list_envelopes"]
        assert not extension.call("list_envelopes")[0]


@needs_node
def test_pecule_stopped_then_started_again(
    app_on: FastAPI, settings: Settings, start: Start
) -> None:
    with pecule(app_on) as port:
        extension = start(f"http://127.0.0.1:{port}")
        extension.start()
        assert not extension.call("list_envelopes")[0]
    is_error, text = extension.call("list_envelopes")
    assert is_error and "Pécule est arrêté" in text
    with pecule(create_app(settings), port):  # the switch is kept in the database
        assert not extension.call("list_envelopes")[0]
    # It may have been updated meanwhile: Claude reads the list of the tools again.
    assert extension.notifications == ["notifications/tools/list_changed"]


@needs_node
def test_a_separator_that_json_allows_does_not_cut_a_message(app_on: FastAPI, start: Start) -> None:
    with pecule(app_on) as port:
        extension = start(f"http://127.0.0.1:{port}")
        extension.start()

        def echo(text: str) -> str:
            return text

        app_on.state.mcp_server.add_tool(echo)
        text = "one\u2028two\u2029é"
        answer = extension.ask("tools/call", name="echo", arguments={"text": text})
    assert answer["result"]["content"][0]["text"] == text


@needs_node
def test_a_machine_that_is_not_found_is_unreachable(start: Start) -> None:
    extension = start("http://pecule.invalid:8000")
    extension.start()
    is_error, text = extension.call("list_envelopes")
    assert is_error and "Pécule est injoignable" in text


@needs_node
def test_a_name_that_pecule_does_not_know(settings: Settings, start: Start) -> None:
    hosts = settings.model_copy(update={"allowed_hosts": "nas.local"})
    with pecule(create_app(hosts)) as port:
        extension = start(f"http://127.0.0.1:{port}")
        extension.start()
        is_error, text = extension.call("list_envelopes")
    assert is_error and "ALLOWED_HOSTS" in text


@contextmanager
def other_program(status: int) -> Iterator[int]:
    class Other(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.send_response(status)
            self.end_headers()
            self.wfile.write(b"<html>null</html>")

        def log_message(self, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Other)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()


@needs_node
@pytest.mark.parametrize(
    ("status", "message"),
    [(200, "Un programme répond"), (404, "Un programme répond"), (502, "Pécule est arrêté")],
)
def test_another_program_or_a_proxy_at_that_address(
    start: Start, status: int, message: str
) -> None:
    with other_program(status) as port:
        extension = start(f"http://127.0.0.1:{port}")
        extension.start()
        is_error, text = extension.call("list_envelopes")
    assert is_error and message in text


@needs_node
def test_https_typed_for_http_is_not_called_unreachable(app_on: FastAPI, start: Start) -> None:
    with pecule(app_on) as port:
        extension = start(f"https://127.0.0.1:{port}")
        extension.start()
        is_error, text = extension.call("list_envelopes")
    assert is_error and "Vérifiez l'adresse" in text and "injoignable" not in text


@needs_node
def test_what_is_typed_is_not_an_address(start: Start) -> None:
    extension = start("mon Pécule")
    extension.start()
    is_error, text = extension.call("pecule_connection")
    assert is_error and "« mon Pécule » n'est pas une adresse" in text


@needs_node
def test_it_stops_with_claude_desktop_while_pecule_is_missing(start: Start) -> None:
    extension = start(f"http://127.0.0.1:{free_port()}")
    extension.start()
    assert extension.tools() == ["pecule_connection"]
    extension.process.stdin.close()
    assert extension.process.wait(timeout=5) == 0


@needs_node
def test_it_answers_in_english(client: TestClient, settings: Settings, start: Start) -> None:
    client.cookies.set("pecule_language", "en")
    with pecule(create_app(settings)) as port:
        extension = start(f"http://127.0.0.1:{port}")
        extension.start()
        assert "Pécule's MCP server is turned off" in extension.call("list_envelopes")[1]
    assert "Pécule is stopped" in extension.call("list_envelopes")[1]


def test_no_text_of_the_file_is_left_unused(client: TestClient) -> None:
    archive = download(client)
    script = archive.read("server/relay.js").decode()
    texts = json.loads(archive.read("server/config.json"))["texts"]
    assert [name for name in texts if name not in script] == []
