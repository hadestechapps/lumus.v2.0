from __future__ import annotations
from datetime import datetime, time as dtime, timedelta
from flask import Blueprint, render_template, request, jsonify, abort
from flask_login import login_required, current_user
from sqlalchemy import func
from . import models

nightboards_bp = Blueprint("nightboards", __name__,
                           template_folder="templates/nightboards",
                           static_folder="static/nightboards")

def _require_model():
    if models.NightComanda is None or models.db is None:
        abort(500, description="NightBoards no inicializado. Llama init_nightboards(app, db) al arrancar.")
    return models.db, models.NightComanda

def _night_window(now=None):
    NIGHT_START = dtime(20,30)
    NIGHT_END = dtime(7,0)
    now = now or datetime.now()
    tt = now.time()
    is_night = (tt >= NIGHT_START) or (tt < NIGHT_END)
    if is_night:
        start = datetime.combine(now.date(), NIGHT_START)
        end = datetime.combine((now + timedelta(days=1)).date(), NIGHT_END)
    else:
        start = datetime.combine((now - timedelta(days=1)).date(), NIGHT_START)
        end = datetime.combine(now.date(), NIGHT_END)
    return start, end

@nightboards_bp.route("/")
@login_required
def board():
    db, NightComanda = _require_model()
    start, end = _night_window()
    items = db.session.query(NightComanda).filter(
        NightComanda.owner_id == current_user.id,
        NightComanda.created_at >= start,
        NightComanda.created_at < end
    ).order_by(NightComanda.created_at.desc()).all()
    return render_template("nightboards/board.html", items=items, start=start, end=end)

@nightboards_bp.route("/summary")
@login_required
def summary():
    db, NightComanda = _require_model()
    start, end = _night_window()
    resumen = db.session.query(
        NightComanda.producto, NightComanda.unidad,
        func.sum(NightComanda.cantidad).label("total")
    ).filter(
        NightComanda.owner_id == current_user.id,
        NightComanda.created_at >= start,
        NightComanda.created_at < end
    ).group_by(NightComanda.producto, NightComanda.unidad).all()

    detalles = {}
    rows = db.session.query(NightComanda).filter(
        NightComanda.owner_id == current_user.id,
        NightComanda.created_at >= start,
        NightComanda.created_at < end
    ).order_by(NightComanda.created_at.desc()).all()
    for r in rows:
        key = (r.producto, r.unidad)
        detalles.setdefault(key, []).append(r)
    return render_template("nightboards/summary.html", resumen=resumen, detalles=detalles, start=start, end=end)

@nightboards_bp.route("/create", methods=["POST"])
@login_required
def create():
    db, NightComanda = _require_model()
    data = request.get_json(force=True)
    nc = NightComanda(
        owner_id=current_user.id,
        producto=(data.get("producto") or "").strip(),
        cantidad=float(data.get("cantidad") or 1),
        unidad=(data.get("unidad") or "pz"),
        hora_texto=data.get("hora") or "",
        periodo_num=data.get("periodo"),
        nombre_cliente=data.get("cliente"),
        order_ref=data.get("order_ref"),
        categoria=(data.get("categoria") or "otro").lower(),
        created_by=getattr(current_user, "email", None)
    )
    if not nc.producto:
        return jsonify({"ok": False, "error": "producto requerido"}), 400
    db.session.add(nc); db.session.commit()
    return jsonify({"ok": True, "id": nc.id})

@nightboards_bp.route("/toggle/<int:item_id>", methods=["POST"])
@login_required
def toggle(item_id:int):
    db, NightComanda = _require_model()
    it = db.session.get(NightComanda, item_id)
    if not it: abort(404)
    if it.owner_id != current_user.id: abort(403)
    it.status = "surtido" if it.status != "surtido" else "pendiente"
    db.session.commit()
    return jsonify({"ok": True, "status": it.status})

@nightboards_bp.route("/delete/<int:item_id>", methods=["POST"])
@login_required
def delete(item_id:int):
    db, NightComanda = _require_model()
    it = db.session.get(NightComanda, item_id)
    if not it: abort(404)
    if it.owner_id != current_user.id: abort(403)
    db.session.delete(it); db.session.commit()
    return jsonify({"ok": True})

@nightboards_bp.route("/alerts")
@login_required
def alerts():
    db, NightComanda = _require_model()
    start, end = _night_window()
    pendientes = db.session.query(NightComanda).filter(
        NightComanda.owner_id == current_user.id,
        NightComanda.created_at >= start,
        NightComanda.created_at < end,
        NightComanda.status == "pendiente"
    ).count()
    faltantes = db.session.query(NightComanda).filter(
        NightComanda.owner_id == current_user.id,
        NightComanda.categoria == "faltante",
        NightComanda.status == "pendiente"
    ).count()
    return jsonify({"nocturnas_pendientes": pendientes, "items_faltantes": faltantes})
