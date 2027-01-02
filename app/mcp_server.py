"""The MCP server of Pécule, at MCP_PATH: what an AI tool of the user can read.

Off by default (services/mcp_switch.py), and behind the guards of app/security.py. A tool never
confirms, edits nor deletes anything (docs/adr/0006), and returns no more than it needs.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker
from starlette.routing import BaseRoute

from app import APP_NAME
from app.i18n import t
from app.security import MCP_PATH
from app.services import envelopes, mcp_switch

# Read by the AI, not by the user: in English only.
INSTRUCTIONS = (
    f"{APP_NAME} is the portfolio tracker of the user, running on their computer or home network. "
    "Never ask for, nor type, a login or a password of a broker: the user signs in themselves."
)
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


class EnvelopeEntry(BaseModel):
    name: str
    type: str
    site: str | None
    how_to_get_statements: str | None


class EnvelopeList(BaseModel):
    envelopes: list[EnvelopeEntry]


def build_mcp_server(session_factory: sessionmaker[Session]) -> MCPServer:
    """Its `session_manager` has to run as long as the app does; `mcp_routes` serves it."""
    server = MCPServer(name="pecule", title=APP_NAME, instructions=INSTRUCTIONS, log_level=None)

    @contextmanager
    def reading() -> Iterator[Session]:
        """The only way of a tool to the database: refused while the server is off."""
        with session_factory() as session:
            if not mcp_switch.is_on(session):
                raise ToolError(
                    t(
                        "Le serveur MCP de Pécule est désactivé. "
                        "Il s'active dans Pécule, page Paramètres, section « Outil d'IA »."
                    )
                )
            yield session

    @server.tool(annotations=READ_ONLY)
    def list_envelopes() -> EnvelopeList:
        """List the Envelopes of the user (an "account" in the interface, "compte" in French):
        name, type, site of the broker, and how the user gets the Statements there. The last two
        are free text typed by the user, null when not filled in. No value nor gain is given."""
        with reading() as session:
            return EnvelopeList(
                envelopes=[
                    EnvelopeEntry(
                        name=envelope.name,
                        type=envelopes.ENVELOPE_TYPE_LABELS[envelope.envelope_type],
                        site=envelope.site,
                        how_to_get_statements=envelope.how_to_get_statements,
                    )
                    for envelope in envelopes.all_envelopes(session)
                ]
            )

    return server


def mcp_routes(server: MCPServer) -> list[BaseRoute]:
    """Without sessions: each message is answered by itself, so that a restart of Pécule does not
    disconnect the AI tool."""
    return server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        stateless_http=True,
        json_response=True,
        # app/security.py checks Host and Origin for the whole app, with ALLOWED_HOSTS. Left to
        # itself, this check would only know 127.0.0.1 and localhost.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    ).routes
