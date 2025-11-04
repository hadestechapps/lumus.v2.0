from __future__ import annotations
import math, random, pathlib
from typing import List, Dict, Any, Tuple
from flask import Blueprint, current_app, jsonify, request
import orjson

catalog_api_bp = Blueprint("catalog_api", __name__)

def _data_root() -> pathlib.Path:
    cfg = current_app.config.get("CATALOG_DATA_ROOT")
    if cfg: return pathlib.Path(cfg)
    return pathlib.Path(__file__).parent / "data"

def _load_all_products(root: pathlib.Path) -> List[Dict[str, Any]]:
    items = []
    for p in root.rglob("*.json"):
        try:
            data = orjson.loads(p.read_bytes())
            if isinstance(data, list):
                for row in data:
                    if isinstance(row, dict):
                        titulo = str(row.get("titulo","")).strip()
                        imagen = str(row.get("imagen","")).strip()
                        sku = str(row.get("sku","")).strip()
                        cat = str(row.get("categorias","")).strip()
                        subcat = str(row.get("subcategoria","")).strip()
                        if not sku and titulo:
                            sku = str(abs(hash(titulo + imagen)))[:13]
                        items.append({"titulo":titulo,"imagen":imagen,"sku":sku,"categorias":cat,"subcategoria":subcat})
        except Exception:
            continue
    return items

def _build_taxonomy(products: List[Dict[str, Any]]):
    cats = {}
    for it in products:
        c = it.get("categorias") or ""
        s = it.get("subcategoria") or ""
        cats.setdefault(c, {})
        cats[c][s] = cats[c].get(s, 0) + 1
    out = []
    for c in sorted(cats.keys()):
        subs = [{"name": s, "count": cats[c][s]} for s in sorted(cats[c].keys())]
        out.append({"category": c, "count": sum(x["count"] for x in subs), "subcategories": subs})
    return out

_PRODUCTS = None
_TAXONOMY = None
_SKU_INDEX = None

def _ensure_loaded():
    global _PRODUCTS, _TAXONOMY, _SKU_INDEX
    if _PRODUCTS is None:
        root = _data_root()
        _PRODUCTS = _load_all_products(root)
        _TAXONOMY = _build_taxonomy(_PRODUCTS)
        _SKU_INDEX = {p["sku"]: p for p in _PRODUCTS if p.get("sku")}

def _apply_filters(rows, args):
    q = (args.get("q") or "").strip().lower()
    cat = (args.get("category") or "").strip().lower()
    subcat = (args.get("subcategory") or "").strip().lower()
    out = rows
    if q:
        out = [r for r in out if q in (r.get("titulo","").lower()) or q in (r.get("sku","").lower())]
    if cat:
        out = [r for r in out if (r.get("categorias","").lower() == cat)]
    if subcat:
        out = [r for r in out if (r.get("subcategoria","").lower() == subcat)]
    return out

def _apply_sort(rows, args):
    sort = (args.get("sort") or "titulo").strip().lower()
    order = (args.get("order") or "asc").strip().lower()
    reverse = order == "desc"
    if sort not in {"titulo", "sku"}: sort = "titulo"
    return sorted(rows, key=lambda r: (r.get(sort) or "").lower(), reverse=reverse)

def _paginate(rows, args):
    import math
    try: page = max(1, int(args.get("page", 1)))
    except: page = 1
    try: page_size = int(args.get("page_size", 20))
    except: page_size = 20
    page_size = max(1, min(page_size, 200))
    total = len(rows)
    pages = max(1, math.ceil(total / page_size))
    if page > pages: page = pages
    start = (page - 1) * page_size
    end = start + page_size
    return rows[start:end], {"page": page, "page_size": page_size, "total": total, "pages": pages}

@catalog_api_bp.get("/health")
def health():
    _ensure_loaded(); return jsonify({"ok": True, "products": len(_PRODUCTS)})

@catalog_api_bp.get("/categories")
def categories():
    _ensure_loaded(); return jsonify(_TAXONOMY)

@catalog_api_bp.get("/products")
def products():
    _ensure_loaded()
    rows = _apply_filters(_PRODUCTS, request.args)
    rows = _apply_sort(rows, request.args)
    page_rows, meta = _paginate(rows, request.args)
    return jsonify({"data": page_rows, "meta": meta})

@catalog_api_bp.get("/products/<sku>")
def product_detail(sku):
    _ensure_loaded()
    item = _SKU_INDEX.get(sku)
    if not item: return jsonify({"error": "not_found"}), 404
    return jsonify(item)

@catalog_api_bp.get("/random")
def random_products():
    _ensure_loaded()
    try: limit = max(1, min(int(request.args.get("limit", 10)), 100))
    except: limit = 10
    import random
    if limit >= len(_PRODUCTS):
        sample = _PRODUCTS[:]; random.shuffle(sample)
    else:
        sample = random.sample(_PRODUCTS, limit)
    return jsonify(sample)

# Servicios internos
def service_categories():
    _ensure_loaded(); return _TAXONOMY

def service_search(q=None, category=None, subcategory=None, page=1, page_size=1000, sort="titulo", order="asc"):
    _ensure_loaded()
    args = {"q": q or "", "category": category or "", "subcategory": subcategory or "", "page": str(page), "page_size": str(page_size), "sort": sort, "order": order}
    rows = _apply_filters(_PRODUCTS, args); rows = _apply_sort(rows, args)
    page_rows, meta = _paginate(rows, args); return page_rows, meta

def service_get(sku): _ensure_loaded(); return _SKU_INDEX.get(sku)


@catalog_api_bp.get("/autocomplete")
def autocomplete():
    _ensure_loaded()
    q = (request.args.get("q") or "").strip()
    try:
        limit = max(1, min(int(request.args.get("limit", 8)), 20))
    except Exception:
        limit = 8
    if not q:
        return jsonify([])
    args = {"q": q.lower(), "category":"", "subcategory":"", "page":"1", "page_size":"200", "sort":"titulo", "order":"asc"}
    rows = _apply_filters(_PRODUCTS, args)
    rows = _apply_sort(rows, args)
    rows = rows[:limit]
    out = [{"sku": r.get("sku"), "titulo": r.get("titulo"), "imagen": r.get("imagen"), "categorias": r.get("categorias"), "subcategoria": r.get("subcategoria")} for r in rows]
    return jsonify(out)
