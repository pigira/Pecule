"""The switch of the MCP server, in Paramètres. Read at each call, so that it applies at once."""

from sqlalchemy.orm import Session

from app.models import McpSwitch

_ONLY_ROW = 1


def is_on(session: Session) -> bool:
    """Off until the user turns it on."""
    switch = session.get(McpSwitch, _ONLY_ROW)
    return switch is not None and switch.is_on


def turn(session: Session, *, on: bool) -> None:
    session.merge(McpSwitch(id=_ONLY_ROW, is_on=on))
    session.commit()
