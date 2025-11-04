from __future__ import annotations
from flask_sqlalchemy import SQLAlchemy

# Globals bound at runtime
db: SQLAlchemy | None = None
NightComanda = None  # will be set by init_models

def init_models(db_instance: SQLAlchemy):
    """Bind SQLAlchemy and define models dynamically to avoid app context at import time."""
    global db, NightComanda
    if NightComanda is not None:
        return NightComanda  # already initialized
    db = db_instance

    class _NightComanda(db.Model):  # type: ignore
        __tablename__ = "night_comanda"
        id = db.Column(db.Integer, primary_key=True)
        owner_id = db.Column(db.Integer, nullable=False, index=True)
        created_at = db.Column(db.DateTime, default=db.func.now(), index=True)

        producto = db.Column(db.String(200), nullable=False)
        cantidad = db.Column(db.Float, nullable=False, default=1.0)
        unidad = db.Column(db.String(20), nullable=False, default="pz")
        hora_texto = db.Column(db.String(10), nullable=True)
        periodo_num = db.Column(db.Integer, nullable=True)
        nombre_cliente = db.Column(db.String(120), nullable=True)
        order_ref = db.Column(db.String(64), nullable=True)
        categoria = db.Column(db.String(50), nullable=True)
        status = db.Column(db.String(20), default="pendiente")
        created_by = db.Column(db.String(120), nullable=True)

    NightComanda = _NightComanda
    return NightComanda
