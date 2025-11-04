from __future__ import annotations
from flask import current_app
from .routes import nightboards_bp
from . import models

__all__ = ["nightboards_bp", "init_nightboards", "models"]

def init_nightboards(app, db):
    """Bind DB, create models and tables once the app exists (no app context at import)."""
    with app.app_context():
        models.init_models(db)  # defines models.NightComanda dynamically
        db.create_all()
