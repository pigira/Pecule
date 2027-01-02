"""The extension for Claude Desktop, made when it is downloaded: a zip file (MCPB) of a manifest,
of app/claude_desktop/relay.js and of the texts that script shows. Nothing is built beforehand, and
the same address and language always give the same file."""

import io
import json
import zipfile
from pathlib import Path

from app import APP_NAME
from app.i18n import language, t
from app.security import MCP_PATH

FILE_NAME = "pecule.mcpb"
# To raise with each change of what is in the file: Claude Desktop shows it.
VERSION = "1.0.0"
RELAY = Path(__file__).resolve().parent.parent / "claude_desktop" / "relay.js"
_SAME_DATE = (2027, 1, 1, 0, 0, 0)  # a zip file dates what it holds


def build_extension(address: str, *, language_header: str) -> bytes:
    """In the current language. `address` is only the one suggested at the installation."""
    config = {
        "version": VERSION,
        "path": MCP_PATH,
        "headers": {language_header: language()},
        "texts": _relay_texts(),
    }
    files = {
        "manifest.json": _json(_manifest(address)),
        "server/relay.js": RELAY.read_text(encoding="utf-8"),
        "server/config.json": _json(config),
    }
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        for name, text in files.items():
            entry = zipfile.ZipInfo(name, date_time=_SAME_DATE)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o644 << 16
            archive.writestr(entry, text)
    return content.getvalue()


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _manifest(address: str) -> dict[str, object]:
    """https://github.com/modelcontextprotocol/mcpb/blob/main/MANIFEST.md"""
    return {
        "manifest_version": "0.3",
        "name": "pecule",
        "display_name": APP_NAME,
        "version": VERSION,
        "description": t("Donne à Claude l'accès aux outils de votre Pécule."),
        "author": {"name": "Pierre Giraud (pigira)", "url": "https://github.com/pigira/Pecule"},
        "homepage": "https://github.com/pigira/Pecule",
        "license": "AGPL-3.0-only",
        "server": {
            "type": "node",
            "entry_point": "server/relay.js",
            "mcp_config": {
                "command": "node",
                "args": ["${__dirname}/server/relay.js"],
                "env": {"PECULE_ADDRESS": "${user_config.address}"},
            },
        },
        # Pécule gives the list of its tools, not this file.
        "tools_generated": True,
        "user_config": {
            "address": {
                "type": "string",
                "title": t("Adresse de Pécule"),
                "description": t(
                    "Celle que vous ouvrez dans votre navigateur, sur cet ordinateur ou sur une "
                    "autre machine de votre réseau."
                ),
                "required": True,
                "default": address,
            }
        },
        "compatibility": {
            "platforms": ["darwin", "win32", "linux"],
            "runtimes": {"node": ">=18.0.0"},
        },
    }


def _relay_texts() -> dict[str, str]:
    """relay.js fills {address} in."""
    return {
        "tool_title": t("Connexion à Pécule"),
        "stopped": t(
            "Pécule est arrêté : rien ne répond à l'adresse {address}. Démarrez Pécule, puis "
            "réessayez. S'il est démarré sur une autre machine, vérifiez le port, et qu'il répond "
            "au réseau (option --host 0.0.0.0)."
        ),
        "unreachable": t(
            "Pécule est injoignable : la machine de l'adresse {address} ne répond pas. Vérifiez "
            "qu'elle est allumée, que cet ordinateur est sur le même réseau, et l'adresse dans les "
            "réglages de l'extension. Sur un Mac, autorisez aussi Claude dans Réglages Système, "
            "Confidentialité et sécurité, Réseau local."
        ),
        "too_slow": t(
            "Pécule met trop de temps à répondre à l'adresse {address}. Réessayez ; si cela "
            "continue, redémarrez Pécule."
        ),
        "host_refused": t(
            "Pécule refuse le nom de l'adresse {address}. Sur la machine de Pécule, ajoutez ce nom "
            "à ALLOWED_HOSTS dans le fichier .env, puis redémarrez Pécule."
        ),
        "not_pecule": t(
            "Un programme répond à l'adresse {address}, mais pas comme le serveur MCP de Pécule. "
            "Vérifiez l'adresse dans les réglages de l'extension, et que Pécule est à jour."
        ),
        "bad_address": t(
            "« {address} » n'est pas une adresse. Dans les réglages de l'extension, tapez celle de "
            "Pécule, par exemple http://127.0.0.1:8000."
        ),
        "answers_again": t(
            "Pécule répond. Ses outils refusent tant que son serveur MCP n'est pas activé, dans "
            "Pécule, page Paramètres, section « Outil d'IA ». S'ils n'apparaissent pas, désactivez "
            "puis réactivez l'extension dans les réglages de Claude Desktop."
        ),
    }
