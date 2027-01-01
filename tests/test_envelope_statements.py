"""Where the Statements of an Envelope are, and how to get them: two optional texts."""

from html import unescape
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.import_templates import envelopes_template
from tests.conftest import BASE_URL, Importer

STEPS = "Menu Documents, puis « Avis d'opéré ».\nUn fichier PDF par ordre."
FORM = {
    "name": "PEA Démo",
    "envelope_type": "pea",
    "site": "https://courtier.example",
    "how_to_get_statements": STEPS,
}


def add(client: TestClient, **changes: str) -> None:
    answer = client.post("/settings/envelopes", data={**FORM, **changes}, follow_redirects=False)
    assert answer.status_code == 303, answer.text


def edit_form(client: TestClient, envelope_id: int = 2) -> str:
    return unescape(client.get(f"/settings/envelopes/{envelope_id}/edit").text)


def test_they_are_typed_then_edited(client: TestClient) -> None:
    add(client)
    assert 'value="https://courtier.example"' in edit_form(client)
    assert f">{STEPS}</textarea>" in edit_form(client)

    # A browser sends the line breaks of a text area as CRLF.
    changed = {**FORM, "site": "", "how_to_get_statements": "Un\r\nDeux\r\n"}
    client.post("/settings/envelopes/2", data=changed)
    assert "courtier.example" not in edit_form(client)
    assert ">Un\nDeux</textarea>" in edit_form(client)


def test_the_form_asks_for_no_login_nor_password(client: TestClient) -> None:
    page = unescape(client.get("/settings/envelopes/new").text)
    assert "N'écrivez jamais d'identifiant ni de mot de passe" in page


@pytest.mark.parametrize(("field", "limit"), [("site", 200), ("how_to_get_statements", 2000)])
def test_a_text_that_is_too_long_is_refused_not_cut(
    client: TestClient, field: str, limit: int
) -> None:
    answer = client.post("/settings/envelopes", data={**FORM, field: "a" * (limit + 1)})
    assert answer.status_code == 422
    assert f"{limit} caractères au maximum" in unescape(answer.text)
    add(client, **{field: "a" * limit})


# ---- the CSV files --------------------------------------------------------------------


def export(client: TestClient) -> str:
    return client.get("/export/envelopes.csv").text


def test_the_export_holds_them_after_the_older_columns(client: TestClient) -> None:
    add(client)
    header, _, row = export(client).partition("\n")
    assert header.endswith(",created_at,country,site,how_to_get_statements")
    assert row.endswith(f',https://courtier.example,"{STEPS}"\n')


def test_an_export_gives_them_back_in_an_empty_database(
    client: TestClient, settings: Settings, tmp_path: Path
) -> None:
    add(client)
    file = export(client)
    url = f"sqlite:///{tmp_path}/empty.db"
    empty = create_app(settings.model_copy(update={"database_url": url}))
    with TestClient(empty, base_url=BASE_URL) as other:
        importer = Importer(other, "envelopes")
        page = importer.preview(file).split("Nouvelles lignes (1)")[1]  # after the file itself
        assert "https://courtier.example" in page and STEPS in page
        assert importer.run(file) == 1  # "Compte par défaut" is already there
        assert importer.run(file) == 0  # twice adds nothing
        assert 'value="https://courtier.example"' in edit_form(other)
        assert f">{STEPS}</textarea>" in edit_form(other)


def test_an_older_file_says_nothing_about_them(client: TestClient) -> None:
    importer = Importer(client, "envelopes")
    older = "name,envelope_type\nPEA Démo,pea\nCTO Démo,cto\n"
    add(client)
    assert importer.counts(importer.preview(older)) == {
        "Nouvelles lignes": 1,  # CTO Démo
        "Refusées": 0,
        "Déjà présentes": 1,
    }
    assert importer.run(older) == 1
    assert 'value="https://courtier.example"' in edit_form(client)


def test_a_file_with_another_site_is_not_taken_for_the_same(client: TestClient) -> None:
    add(client)
    importer = Importer(client, "envelopes")
    page = importer.preview("name,envelope_type,site\nPEA Démo,pea,https://autre.example\n")
    assert "avec d'autres valeurs" in importer.refused(page)[2]


def test_the_template_shows_how_to_fill_them_in() -> None:
    header = envelopes_template().partition("\n")[0]
    assert header.endswith(",country,site,how_to_get_statements")


def test_the_site_stays_on_one_line(client: TestClient) -> None:
    Importer(client, "envelopes").run('name,envelope_type,site\nPEA Démo,pea,"un\ndeux"\n')
    assert 'value="un deux"' in edit_form(client, 1)  # "Compte par défaut" gave way to it
