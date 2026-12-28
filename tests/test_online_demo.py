"""The demo site on the internet (DEMO_SITE=1, render.yaml)."""
import os

from app.extensions import db
from app.models import PortfolioPhoto, User
from app.services import demo_photos

JPG = b"\xff\xd8\xff\xe0" + b"0" * 50


def emails(app):
    with app.app_context():
        return {user.email for user in User.query.all()}


def test_a_real_site_never_gets_the_demo_accounts(app):
    app.config.update(IS_PRODUCTION=True, DEMO_SITE=False)
    result = app.test_cli_runner().invoke(args=["seed", "--demo"])
    assert result.exit_code != 0 and "Not allowed in production" in result.output
    assert "couple@ayojon.test" not in emails(app)


def test_the_demo_site_has_no_admin_with_the_public_password(app, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAIL", "boss@example.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "a-long-secret-password")
    app.config.update(IS_PRODUCTION=True, DEMO_SITE=True)
    result = app.test_cli_runner().invoke(args=["seed", "--demo"])
    assert result.exit_code == 0, result.output
    found = emails(app)
    assert {"couple@ayojon.test", "shapla@ayojon.test", "boss@example.com"} <= found
    assert "admin@ayojon.test" not in found


def test_photos_come_back_after_a_restart(app, tmp_path, monkeypatch):
    """Render empties the uploads folder. The copies from the build step bring the photos back."""
    asked = []
    monkeypatch.setattr(demo_photos, "download", lambda *photo: asked.append(photo) or JPG)
    monkeypatch.setattr(demo_photos, "_cached", lambda photo_id, w, h: str(tmp_path / "cache" / f"{photo_id}-{w}x{h}.jpg"))
    app.test_cli_runner().invoke(args=["seed", "--demo"])
    with app.app_context():
        total = demo_photos.fill_cache()
        assert total == len(os.listdir(tmp_path / "cache")) == len(asked)
        demo_photos.add_demo_photos()
        rows = PortfolioPhoto.query.count()
        files = os.listdir(app.config["UPLOAD_FOLDER"])
        for name in files:
            os.remove(os.path.join(app.config["UPLOAD_FOLDER"], name))
        demo_photos.add_demo_photos()
        assert sorted(os.listdir(app.config["UPLOAD_FOLDER"])) == sorted(files)
        assert PortfolioPhoto.query.count() == rows and len(asked) == total      # no second copy, no new download
        db.session.rollback()
