"""The About page and the links to it."""
from .conftest import make_couple


def test_about_page_tells_our_story(client):
    page = client.get("/about").get_data(as_text=True)
    assert "আয়োজন" in page and "So we made Ayojon." in page
    for name in ("Iftekhar Ahmed", "Dill Afrose Sultana", "Zinia Ahmed Toushy", "Alamnash Noor Roza"):
        assert name in page


def test_about_is_easy_to_find(client):
    assert client.get("/").get_data(as_text=True).count('href="/about"') >= 3      # menu, top of the page, footer
    make_couple(client)
    assert 'href="/about"' in client.get("/couple/").get_data(as_text=True)
    assert client.get("/about").status_code == 200
