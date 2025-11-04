
import os, json
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash, send_from_directory, jsonify, abort

# === Helpers for flexible JSON import on Editar producto ===

ALLOWED_PRODUCT_FIELDS = {'sku', 'nombre', 'categoria', 'subcategoria', 'comentarios', 'image_url', 'image_file'}

FIELD_ALIASES = {
    # Imagen → image_url
    'imagen': 'image_url',
    'image': 'image_url',
    'foto': 'image_url',
    'img': 'image_url',
    'thumbnail': 'image_url',
    'main_image': 'image_url',
    # Categorías → categoria / subcategoria
    'categorias': 'categoria',
    'category': 'categoria',
    'categoria_nombre': 'categoria',
    'category_name': 'categoria',
    'categoriaName': 'categoria',
    'subcategoria': 'subcategoria',
    'subcategory': 'subcategoria',
    'sub_category': 'subcategoria',
    'subCategoria': 'subcategoria',
    'subCategory': 'subcategoria',
}


def _normalize_product_payload(row: dict) -> dict:
    """Mapea alias (p.ej. 'imagen') a campos reales del modelo y descarta llaves desconocidas."""
    row = row or {}
    data = {}
    for k, v in row.items():
        if k is None:
            continue
        key = str(k).strip()
        key = FIELD_ALIASES.get(key, key)  # mapear alias a image_url
        if key in ALLOWED_PRODUCT_FIELDS:
            # Limpieza básica de strings vacíos
            if isinstance(v, str):
                v = v.strip() or None
            data[key] = v
    return data


def _json_loads_loose(s):
    try:
        return json.loads(s)
    except Exception:
        try:
            fixed = s.replace("'", '"')
            return json.loads(fixed)
        except Exception:
            return None

def _ensure_obj(payload):
    if isinstance(payload, list):
        return payload[0] if payload and isinstance(payload[0], dict) else {}
    return payload if isinstance(payload, dict) else {}

def _dig_first(d, candidates):
    for path in candidates:
        cur = d
        ok = True
        for part in str(path).split('.'):
            if isinstance(cur, list) and part.isdigit():
                idx = int(part)
                if 0 <= idx < len(cur):
                    cur = cur[idx]
                else:
                    ok = False; break
            elif isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                ok = False; break
        if ok:
            return cur
    return None

def _extract_from_json(obj):
    obj = _ensure_obj(obj) or {}
    image_candidates = [
        'image_url', 'image', 'imagen', 'foto', 'photo', 'thumbnail', 
        'main_image', 'img', 'media.url', 'image.url', 'images.0', 'images.0.url', 'pictures.0.url'
    ]
    categoria_candidates = ['categoria', 'category', 'categoria_nombre', 'category_name', 'categoriaName']
    subcat_candidates = ['subcategoria', 'subcategory', 'sub_category', 'subCategoria', 'subCategory']

    image_url = _dig_first(obj, image_candidates)
    if isinstance(image_url, dict):
        image_url = _dig_first(image_url, ['url', 'src', 'href'])
    if isinstance(image_url, list):
        first = image_url[0] if image_url else None
        image_url = first.get('url') if isinstance(first, dict) else first

    categoria = _dig_first(obj, categoria_candidates)
    subcategoria = _dig_first(obj, subcat_candidates)

    image_url = (image_url or '').strip() or None if isinstance(image_url, str) else (str(image_url).strip() or None if image_url is not None else None)
    categoria = (categoria or '').strip() or None if isinstance(categoria, str) else (str(categoria).strip() or None if categoria is not None else None)
    subcategoria = (subcategoria or '').strip() or None if isinstance(subcategoria, str) else (str(subcategoria).strip() or None if subcategoria is not None else None)

    return {'image_url': image_url, 'categoria': categoria, 'subcategoria': subcategoria}







# === End helpers ===

from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, login_user, logout_user, login_required, current_user, UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from PIL import Image
import pandas as pd
import boto3
from botocore.client import Config

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('FLASK_SECRET', 'dev-secret-change-me')

MYSQL_URL = os.environ.get('MYSQL_URL')
if MYSQL_URL:
    app.config['SQLALCHEMY_DATABASE_URI'] = MYSQL_URL
else:
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(BASE_DIR, 'data.db')  # fallback dev only
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 100 * 1024 * 1024  # 100MB
app.config.setdefault('CATALOG_DATA_ROOT', None)

db = SQLAlchemy(app)

# --- REGISTRAR BLUEPRINT NIGHTBOARDS ---
from nightboards import nightboards_bp, init_nightboards
init_nightboards(app, db)  # crea la tabla NightComanda si no existe
app.register_blueprint(nightboards_bp, url_prefix="/nightboards")
login_manager = LoginManager(app)
login_manager.login_view = 'login'

from catalog_api import catalog_api_bp, service_categories, service_search, service_get
app.register_blueprint(catalog_api_bp, url_prefix='/api')



# ---------------- Models ----------------
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default='usuario')  # admin, bodeguero, usuario
    name = db.Column(db.String(120), nullable=True)
    def set_password(self, password): self.password_hash = generate_password_hash(password)
    def check_password(self, password): return check_password_hash(self.password_hash, password)

class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    sku = db.Column(db.String(64), unique=True, nullable=False, index=True)
    nombre = db.Column(db.String(200), nullable=False, index=True)
    categoria = db.Column(db.String(100), nullable=True)
    subcategoria = db.Column(db.String(100), nullable=True) 
    comentarios = db.Column(db.Text, nullable=True)
    image_url = db.Column(db.String(500), nullable=True)  # imagen del producto (URL)
    image_file = db.Column(db.String(255), nullable=True)  # imagen subida
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class ProductLocation(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey('product.id'), nullable=False)
    tipo = db.Column(db.String(20), nullable=False)  # bodega, piso, trastienda
    pasillo = db.Column(db.String(50), nullable=True)
    rack = db.Column(db.String(50), nullable=True)
    cantidad = db.Column(db.Integer, default=0)
    product = db.relationship('Product', backref=db.backref('locations', lazy=True))

class ProductLocationPhoto(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    location_id = db.Column(db.Integer, db.ForeignKey('product_location.id'), nullable=False)
    filename = db.Column(db.String(255), nullable=False)
    location = db.relationship('ProductLocation', backref=db.backref('photos', lazy=True))

class Order(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    requested_by = db.Column(db.String(120), nullable=False)  # nombre o email del solicitante
    requested_for_time = db.Column(db.String(50), nullable=True)  # hora deseada (select 8:00-20:30)
    status = db.Column(db.String(20), default='pendiente')  # pendiente, entregado

class OrderItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey('order.id'), nullable=False)
    sku = db.Column(db.String(64), nullable=True)  # puede no existir en catálogo
    nombre = db.Column(db.String(200), nullable=False)
    cantidad = db.Column(db.Integer, nullable=False)
    order = db.relationship('Order', backref=db.backref('items', lazy=True))

class OrderItemPhoto(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    order_item_id = db.Column(db.Integer, db.ForeignKey('order_item.id'), nullable=False)
    filename = db.Column(db.String(255), nullable=False)
    item = db.relationship('OrderItem', backref=db.backref('photos', lazy=True))

class Planograma(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    titulo = db.Column(db.String(200), nullable=False)
    contenido = db.Column(db.Text, nullable=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class Curso(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    titulo = db.Column(db.String(200), nullable=False)
    descripcion = db.Column(db.Text, nullable=True)

class CursoMedia(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    curso_id = db.Column(db.Integer, db.ForeignKey('curso.id'), nullable=False)
    filename = db.Column(db.String(255), nullable=False)
    media_type = db.Column(db.String(20), nullable=False)
    curso = db.relationship('Curso', backref=db.backref('media', lazy=True))

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

def ensure_admin():
    admin_email = os.environ.get('ADMIN_EMAIL', 'admin@ian.mx')
    admin_pass = os.environ.get('ADMIN_PASSWORD', 'adonis')
    admin = User.query.filter_by(email=admin_email).first()
    if not admin:
        admin = User(email=admin_email, role='admin', name='Administrador')
        admin.set_password(admin_pass)
        db.session.add(admin); db.session.commit()

with app.app_context():
    db.create_all(); ensure_admin()

# Helpers
def role_required(*roles):
    from functools import wraps
    def wrapper(fn):
        @wraps(fn)
        def decorated(*args, **kwargs):
            if not current_user.is_authenticated:
                return login_manager.unauthorized()
            if current_user.role not in roles:
                abort(403)
            return fn(*args, **kwargs)
        return decorated
    return wrapper


# --- Wasabi (S3 compatible) config ---
WASABI_ENDPOINT = os.getenv('WASABI_ENDPOINT')
WASABI_REGION = os.getenv('WASABI_REGION', 'us-east-1')
WASABI_KEY = os.getenv('WASABI_ACCESS_KEY_ID')
WASABI_SECRET = os.getenv('WASABI_SECRET_ACCESS_KEY')
WASABI_BUCKET = os.getenv('WASABI_BUCKET')

def wasabi_enabled():
    return all([WASABI_ENDPOINT, WASABI_BUCKET, WASABI_KEY, WASABI_SECRET])

def upload_wasabi(file_storage, key):
    s3 = boto3.client(
        's3',
        endpoint_url=WASABI_ENDPOINT,
        region_name=WASABI_REGION,
        aws_access_key_id=WASABI_KEY,
        aws_secret_access_key=WASABI_SECRET,
        config=Config(s3={'addressing_style': 'virtual'})
    )
    file_storage.stream.seek(0)
    s3.put_object(
        Bucket=WASABI_BUCKET,
        Key=key,
        Body=file_storage.stream.read(),
        ContentType=file_storage.mimetype or 'application/octet-stream',
        ACL='public-read'
    )
    return f"{WASABI_ENDPOINT.rstrip('/')}/{WASABI_BUCKET}/{key}"

def _save_file_impl(file_storage):
    filename = secure_filename(file_storage.filename or '')
    if not filename:
        return None
    if wasabi_enabled():
        ts = datetime.utcnow().strftime('%Y/%m/%d')
        key = f"uploads/{ts}/{filename}"
        try:
            url = upload_wasabi(file_storage, key)
            return url  # devolvemos URL pública
        except Exception as e:
            # Fallback local si falla Wasabi
            try:
                file_storage.stream.seek(0)
            except Exception:
                pass
    # Local fallback
    path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    file_storage.save(path)
    try:
        img = Image.open(path); img.thumbnail((1600,1600)); img.save(path)
    except Exception:
        pass
    return filename

# Files
@app.route('/uploads/<path:filename>')
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

# ----------------- Public pages -----------------
@app.route('/')
def home():
    pasillos = db.session.query(ProductLocation.pasillo).distinct().all()
    pasillos = sorted([p[0] for p in pasillos if p[0]])
    planograma = Planograma.query.first()
    return render_template('home.html', pasillos=pasillos, planograma=planograma)

# Login/Logout
@app.route('/login', methods=['GET','POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email','').strip().lower()
        password = request.form.get('password','')
        user = User.query.filter_by(email=email).first()
        if user and user.check_password(password):
            login_user(user); return redirect(url_for('home'))
        flash('Credenciales inválidas', 'danger')
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

# ----------------- Inventario -----------------
@app.route('/inventario')
@login_required
def inventario():
    return redirect(url_for('inventario_categorias'))

@app.route('/inventario/categorias')
@login_required
def inventario_categorias():
    taxonomy = service_categories()
    categorias = []
    for cat in taxonomy:
        nombre = cat["category"] or "Sin categoría"
        items, _ = service_search(category=cat["category"], page_size=1)
        img = items[0].get("imagen") if items else None
        categorias.append({"nombre": nombre, "imagen": img, "total": cat["count"]})
    return render_template('inventario_categorias.html', categorias=categorias)

@app.route('/inventario/categoria/<path:categoria>')
@login_required
def inventario_subcategorias(categoria):
    cat_key = None if categoria == 'Sin categoría' else categoria
    taxonomy = service_categories()
    subcats = []
    for cat in taxonomy:
        if (cat["category"] or None) == cat_key:
            for s in cat["subcategories"]:
                sub_disp = s["name"] or "Sin subcategoría"
                items, _ = service_search(category=categoria, subcategory=s["name"], page_size=1)
                img = items[0].get("imagen") if items else None
                subcats.append({"nombre": sub_disp, "imagen": img, "total": s["count"], "categoria": categoria})
            break
    return render_template('inventario_subcategorias.html', categoria=categoria, subcategorias=subcats)


@app.route('/inventario/categoria/<path:categoria>/<path:subcategoria>')
@login_required
def inventario_por_subcategoria(categoria, subcategoria):
    cat_key = None if categoria == 'Sin categoría' else categoria
    sub_key = None if subcategoria == 'Sin subcategoría' else subcategoria
    items, _ = service_search(category=cat_key, subcategory=sub_key, page_size=5000, sort="titulo", order="asc")
    class VM: pass
    productos = []
    for it in items:
        vm = VM()
        vm.id = it.get("sku") or it.get("titulo")
        vm.sku = it.get("sku")
        vm.nombre = it.get("titulo")
        vm.categoria = it.get("categorias")
        vm.subcategoria = it.get("subcategoria")
        vm.descripcion = None
        vm.image_url = it.get("imagen")
        productos.append(vm)
    stock_map = {p.id: 0 for p in productos}
    return render_template('inventario_subcategoria_grid.html', categoria=categoria, subcategoria=subcategoria, productos=productos, stock_map=stock_map)
# --- FIN SUBCATEGORÍAS ---

















@app.route('/producto/nuevo', methods=['GET','POST'])
@login_required
@role_required('admin','bodeguero')
def producto_nuevo():
    if request.method == 'POST':
        sku = request.form.get('sku','').strip()
        nombre = request.form.get('nombre','').strip()
        categoria = request.form.get('categoria','').strip()
        comentarios = request.form.get('comentarios','').strip() or None
        image_url = request.form.get('image_url','').strip() or None
        image_file_upload = request.files.get('image_file')
        if not sku or not nombre:
            flash('SKU y nombre son obligatorios', 'danger'); return redirect(request.url)
        if Product.query.filter_by(sku=sku).first():
            flash('SKU ya existe', 'danger'); return redirect(request.url)
        p = Product(sku=sku, nombre=nombre, categoria=categoria, comentarios=comentarios)
        if image_url: p.image_url = image_url
        if image_file_upload and image_file_upload.filename:
            fn = save_file(image_file_upload); 
            if fn: p.image_file = fn
        db.session.add(p); db.session.commit()
        flash('Producto creado. Ahora agrega ubicaciones y fotos por área.', 'success')
        return redirect(url_for('producto_editar', product_id=p.id))
    return render_template('producto_form.html', producto=None)

@app.route('/producto/<int:product_id>/editar', methods=['GET','POST'])
@login_required
@role_required('admin','bodeguero')
def producto_editar(product_id):
    p = Product.query.get_or_404(product_id)
    if request.method == 'POST':

        # --- JSON import (optional) ---
        # Accept JSON pasted in textarea 'json_text' or 'json', or uploaded as 'json_file'
        json_payload = None
        jt = request.form.get('json_text') or request.form.get('json')
        if jt:
            json_payload = _json_loads_loose(jt)
        if not json_payload:
            jf = request.files.get('json_file')
            if jf and jf.filename:
                try:
                    json_payload = json.load(jf)
                except Exception:
                    try:
                        json_payload = _json_loads_loose(jf.read().decode('utf-8', 'ignore'))
                    except Exception:
                        json_payload = None
        if json_payload:
            extracted = _extract_from_json(json_payload)
            if extracted.get('image_url'):
                p.image_url = extracted['image_url']
            if extracted.get('categoria') and extracted.get('subcategoria'):
                p.categoria = f"{extracted['categoria']} > {extracted['subcategoria']}"
            elif extracted.get('categoria'):
                p.categoria = extracted['categoria']
            elif extracted.get('subcategoria') and not p.categoria:
                p.categoria = extracted['subcategoria']
        p.nombre = request.form.get('nombre', p.nombre)
        p.categoria = request.form.get('categoria', p.categoria)
        p.comentarios = request.form.get('comentarios', p.comentarios)
        image_url = request.form.get('image_url','').strip() or None
        if image_url: p.image_url = image_url
        image_file_upload = request.files.get('image_file')
        if image_file_upload and image_file_upload.filename:
            fn = save_file(image_file_upload); 
            if fn: p.image_file = fn
        db.session.commit()
        flash('Producto actualizado', 'success')
    return render_template('producto_form.html', producto=p)


























@app.route('/producto/<int:product_id>/borrar', methods=['POST'])
@login_required
@role_required('admin')
def producto_borrar(product_id):
    p = Product.query.get_or_404(product_id)
    db.session.delete(p)
    db.session.commit()
    flash('Producto eliminado', 'warning')
    return redirect(url_for('inventario'))
@app.route('/producto/<int:product_id>/ubicacion/agregar', methods=['POST'])
@login_required
@role_required('admin','bodeguero')
def producto_agregar_ubicacion(product_id):
    p = Product.query.get_or_404(product_id)
    tipo = request.form.get('tipo')
    pasillo = request.form.get('pasillo')
    rack = request.form.get('rack')
    cantidad = int(request.form.get('cantidad') or 0)
    loc = ProductLocation(product=p, tipo=tipo, pasillo=pasillo, rack=rack, cantidad=cantidad)
    db.session.add(loc); db.session.commit()
    for f in request.files.getlist('fotos_area'):
        fn = save_file(f)
        if fn: db.session.add(ProductLocationPhoto(location=loc, filename=fn))
    db.session.commit()
    flash('Ubicación agregada', 'success')
    return redirect(url_for('producto_editar', product_id=p.id))


@app.route('/ubicacion/<int:loc_id>/editar', methods=['POST'])
@login_required
@role_required('admin','bodeguero')
def ubicacion_editar(loc_id):
    loc = ProductLocation.query.get_or_404(loc_id)
    loc.tipo = request.form.get('tipo', loc.tipo)
    loc.pasillo = request.form.get('pasillo', loc.pasillo)
    loc.rack = request.form.get('rack', loc.rack)
    try:
        loc.cantidad = int(request.form.get('cantidad') or loc.cantidad or 0)
    except Exception:
        pass
    for f in request.files.getlist('fotos_area'):
        fn = save_file(f)
        if fn:
            db.session.add(ProductLocationPhoto(location=loc, filename=fn))
    db.session.commit()
    flash('Ubicación actualizada', 'success')
    return redirect(url_for('producto_editar', product_id=loc.product_id))

@app.route('/ubicacion/<int:loc_id>/borrar', methods=['POST'])
@login_required
@role_required('admin')
def ubicacion_borrar(loc_id):
    loc = ProductLocation.query.get_or_404(loc_id)
    pid = loc.product_id
    db.session.delete(loc)
    db.session.commit()
    flash('Ubicación eliminada', 'warning')
    return redirect(url_for('producto_editar', product_id=pid))

@app.route('/ubicacion/foto/<int:photo_id>/borrar', methods=['POST'])
@login_required
@role_required('admin')
def ubicacion_foto_borrar(photo_id):
    ph = ProductLocationPhoto.query.get_or_404(photo_id)
    pid = ph.location.product_id
    db.session.delete(ph)
    db.session.commit()
    flash('Foto eliminada', 'warning')
    return redirect(url_for('producto_editar', product_id=pid))
@app.route('/producto/<int:product_id>')
def producto_detalle(product_id):
    p = Product.query.get_or_404(product_id)
    stock_total = sum(loc.cantidad for loc in p.locations)
    cat = p.categoria or 'Sin categoría'
    sub = p.subcategoria or 'Sin subcategoría'
    return render_template('producto_detalle.html',
                           p=p, stock_total=stock_total,
                           categoria=cat, subcategoria=sub)


# ----------------- Buscador (público) -----------------
@app.route('/buscar')
def buscar():
    return render_template('buscar.html')

@app.route('/api/search')
def api_search():
    term = request.args.get('q','').strip()
    if not term: return jsonify([])
    filt = db.or_(Product.nombre.ilike(f'%{term}%'), Product.sku.ilike(f'%{term}%'))
    if len(term) == 4 and term.isdigit():
        filt = db.or_(filt, Product.sku.ilike(f'%{term}'))  # últimos 4
    products = Product.query.filter(filt).limit(12).all()
    data = []
    for p in products:
        stock = sum(loc.cantidad for loc in p.locations)
        loc = next((l for t in ['piso','trastienda','bodega'] for l in p.locations if l.tipo==t), None)
        pasillo = loc.pasillo if loc else None
        rack = loc.rack if loc else None
        foto_area = None
        if loc and loc.photos: foto_area = url_for('uploaded_file', filename=loc.photos[0].filename)
        prod_img = p.image_url or (url_for('uploaded_file', filename=p.image_file) if p.image_file else None)
        data.append({"id": p.id, "sku": p.sku, "nombre": p.nombre, "stock": stock, "pasillo": pasillo, "rack": rack, "foto_area": foto_area, "foto_producto": prod_img})
    return jsonify(data)

# ----------------- Comandas -----------------
def time_slots():
    slots = []
    for h in range(8, 21):  # 8..20
        slots.append(f"{h:02d}:00"); slots.append(f"{h:02d}:30")
    return slots

@app.route('/comanda/nueva', methods=['GET','POST'])
def comanda_nueva():
    if request.method == 'POST':
        requested_by = request.form.get('requested_by','').strip() or 'anonimo'
        requested_for_time = request.form.get('requested_for_time','')
        items_raw = request.form.get('items_json','[]')
        try:
            items = json.loads(items_raw)
        except Exception:
            items = []
        if not items:
            flash('Agrega al menos un producto', 'danger'); return redirect(request.url)
        order = Order(requested_by=requested_by, requested_for_time=requested_for_time, status='pendiente')
        db.session.add(order); db.session.commit()
        for it in items:
            oi = OrderItem(order=order, sku=it.get('sku'), nombre=it.get('nombre'), cantidad=int(it.get('cantidad',1)))
            db.session.add(oi); db.session.commit()
            for field_name in it.get('photo_fields', []):
                fs = request.files.get(field_name)
                if fs and fs.filename:
                    fn = save_file(fs); 
                    if fn: db.session.add(OrderItemPhoto(order_item_id=oi.id, filename=fn))
        db.session.commit()
        flash('Comanda creada. Quedará PENDIENTE hasta que bodega la entregue.', 'success')
        return redirect(url_for('comanda_ver', order_id=order.id))
    return render_template('comanda_nueva.html', time_slots=time_slots())

@app.route('/comanda/<int:order_id>')
@login_required
def comanda_ver(order_id):
    o = Order.query.get_or_404(order_id)
    if not (current_user.role in ['admin','bodeguero'] or current_user.email == o.requested_by):
        abort(403)
    enriched = []
    for it in o.items:
        p = Product.query.filter_by(sku=it.sku).first() if it.sku else None
        foto = None
        if p:
            loc = next((l for l in p.locations if l.tipo in ['piso','trastienda']), None)
            if loc and loc.photos: foto = url_for('uploaded_file', filename=loc.photos[0].filename)
        enriched.append((it, foto))
    return render_template('comanda_detalle.html', order=o, items=enriched)

@app.route('/admin/comandas')
@login_required
@role_required('admin','bodeguero')
def admin_comandas():
    orders = Order.query.order_by(Order.created_at.desc()).all()
    return render_template('admin_comandas.html', orders=orders)

@app.route('/admin/comandas/<int:order_id>/entregar', methods=['POST'])
@login_required
@role_required('admin','bodeguero')
def admin_comanda_entregar(order_id):
    o = Order.query.get_or_404(order_id)
    if o.status == 'entregado':
        flash('Esta comanda ya fue entregada', 'info')
        return redirect(url_for('admin_comandas'))
    for it in o.items:
        if it.sku:
            p = Product.query.filter_by(sku=it.sku).first()
            if p:
                for tipo in ['bodega','trastienda','piso']:
                    loc = next((l for l in p.locations if l.tipo==tipo and l.cantidad>0), None)
                    if loc:
                        take = min(loc.cantidad, it.cantidad)
                        loc.cantidad -= take
                        it.cantidad -= take
                        if it.cantidad == 0: break
                db.session.commit()
    o.status = 'entregado'
    db.session.commit()
    flash('Comanda marcada como ENTREGADA y stock descontado.', 'success')
    return redirect(url_for('admin_comandas'))























# ----------------- Admin: Import CSV/XLS/XLSX/JSON -----------------
@app.route('/admin/importar', methods=['GET','POST'])
@login_required
@role_required('admin','bodeguero')
def admin_importar():
    created, updated, errors = 0, 0, []
    if request.method == 'POST':
        f = request.files.get('archivo')
        if not f or not f.filename:
            flash('Sube un archivo CSV, XLS/XLSX o JSON', 'danger')
            return redirect(request.url)

        ext = f.filename.rsplit('.',1)[-1].lower()

        # ---------------- Leer el archivo ----------------
        try:
            if ext == 'csv':
                df = pd.read_csv(f)
            elif ext == 'xls':
                df = pd.read_excel(f, engine='xlrd')
            elif ext == 'xlsx':
                df = pd.read_excel(f, engine='openpyxl')
            elif ext == 'json':
                try:
                    data = json.load(f)
                except Exception:
                    f.stream.seek(0)
                    data = json.loads(f.read().decode('utf-8', 'ignore'))
                if isinstance(data, dict):
                    data = [data]
                df = pd.json_normalize(data, sep='_', max_level=1)
            else:
                flash('Formato no soportado. Usa CSV, XLS/XLSX o JSON.', 'danger')
                return redirect(request.url)
        except Exception as e:
            flash(f'Error leyendo archivo: {e}', 'danger')
            return redirect(request.url)

        # --- Normalizar columnas y mapear alias a columnas reales ---
        df.columns = [str(c).strip() for c in df.columns]
        df.rename(columns={
            'imagen': 'image_url',
            'image': 'image_url',
            'foto': 'image_url',
            'img': 'image_url',
            'thumbnail': 'image_url',
            'main_image': 'image_url',
            'categorias': 'categoria',
            'category': 'categoria',
            'categoria_nombre': 'categoria',
            'category_name': 'categoria',
            'categoriaName': 'categoria',
            'subcategoria': 'subcategoria',
            'subcategory': 'subcategoria',
            'sub_category': 'subcategoria',
            'subCategoria': 'subcategoria',
            'subCategory': 'subcategoria',
        }, inplace=True)

        # ---------------- Procesar filas ----------------
        for i, row in df.iterrows():
            try:
                row_dict_raw = {str(k).strip(): (None if pd.isna(v) else v) for k, v in row.to_dict().items()}
                if 'titulo' in row_dict_raw and not row_dict_raw.get('nombre'):
                    row_dict_raw['nombre'] = row_dict_raw.get('titulo')

                data = _normalize_product_payload(row_dict_raw)
                sku = (str(data.get('sku') or '')).strip()
                nombre = (str(data.get('nombre') or '')).strip()
                if not sku or not nombre:
                    errors.append(f'Fila {i+1}: faltan sku/nombre')
                    continue

                p = Product.query.filter_by(sku=sku).first()
                if not p:
                    p = Product(**data)
                    db.session.add(p)
                    created += 1
                else:
                    for k, v in data.items():
                        setattr(p, k, v)
                    updated += 1
                db.session.commit()

                if any(c in df.columns for c in ['tipo','pasillo','rack','cantidad']):
                    tipo = (str(row.get('tipo') or 'piso').strip().lower())
                    pasillo = (None if pd.isna(row.get('pasillo')) else str(row.get('pasillo')).strip() or None)
                    rack = (None if pd.isna(row.get('rack')) else str(row.get('rack')).strip() or None)
                    try:
                        cantidad = int(row.get('cantidad')) if not pd.isna(row.get('cantidad')) else 0
                    except Exception:
                        cantidad = 0
                    db.session.add(ProductLocation(product=p, tipo=tipo, pasillo=pasillo, rack=rack, cantidad=cantidad))
                    db.session.commit()

            except TypeError as e:
                errors.append(f'Fila {i+1}: {e}')
                db.session.rollback()
            except Exception as e:
                errors.append(f'Fila {i+1}: {e}')
                db.session.rollback()

        flash(f'Importación OK. Creados: {created}, Actualizados: {updated}. Errores: {len(errors)}', 'success')
        if errors:
            flash('\n'.join(errors[:5]) + ('\n...' if len(errors)>5 else ''), 'warning')

        return redirect(url_for('inventario'))

    return render_template('admin_importar.html')




# ----------------- API stock -----------------
@app.route('/api/stock/<int:product_id>')
def api_stock(product_id):
    p = Product.query.get_or_404(product_id)
    stock = sum(loc.cantidad for loc in p.locations)
    return jsonify({"product_id": p.id, "stock": stock})

# ----------------- Admin core -----------------
@app.route('/admin')
@login_required
@role_required('admin','bodeguero')
def admin_dashboard():
    productos = Product.query.count()
    pedidos_pend = Order.query.filter_by(status='pendiente').count()
    return render_template('admin_dashboard.html', productos=productos, pedidos_pend=pedidos_pend)

@app.route('/admin/planograma', methods=['GET','POST'])
@login_required
@role_required('admin','bodeguero')
def admin_planograma():
    p = Planograma.query.first()
    if not p:
        p = Planograma(titulo="Planograma general", contenido="Escribe aquí tu planograma...")
        db.session.add(p); db.session.commit()
    if request.method == 'POST':
        p.titulo = request.form.get('titulo', p.titulo)
        p.contenido = request.form.get('contenido', p.contenido)
        db.session.commit()
        flash('Planograma actualizado', 'success')
    return render_template('admin_planograma.html', planograma=p)

@app.route('/admin/educacion/nuevo', methods=['GET','POST'])
@login_required
@role_required('admin','bodeguero')
def admin_educacion_nuevo():
    if request.method == 'POST':
        titulo = request.form.get('titulo','').strip()
        descripcion = request.form.get('descripcion','').strip()
        if not titulo:
            flash('Título es obligatorio', 'danger'); return redirect(request.url)
        curso = Curso(titulo=titulo, descripcion=descripcion); db.session.add(curso); db.session.commit()
        files = request.files.getlist('media')
        for f in files:
            fn = save_file(f)
            if fn:
                ext = (fn.rsplit('.',1)[-1] or '').lower()
                media_type = 'video' if ext in ['mp4','mov','webm'] else 'image' if ext in ['jpg','jpeg','png','gif','webp'] else 'file'
                db.session.add(CursoMedia(curso=curso, filename=fn, media_type=media_type))
        db.session.commit()
        flash('Curso creado', 'success')
        return redirect(url_for('educacion_list'))
    return render_template('admin_educacion_nuevo.html')

@app.route('/admin/usuarios', methods=['GET','POST'])
@login_required
@role_required('admin')
def admin_usuarios():
    if request.method == 'POST':
        email = request.form.get('email','').strip().lower()
        name = request.form.get('name','').strip()
        role = request.form.get('role','usuario')
        password = request.form.get('password','123456')
        if not email:
            flash('Email requerido', 'danger'); return redirect(request.url)
        if User.query.filter_by(email=email).first():
            flash('Ya existe un usuario con ese email', 'danger'); return redirect(request.url)
        u = User(email=email, name=name, role=role); u.set_password(password)
        db.session.add(u); db.session.commit()
        flash('Usuario creado', 'success'); return redirect(url_for('admin_usuarios'))
    users = User.query.all()
    return render_template('admin_usuarios.html', users=users)

# Educación (público)
@app.route('/educacion')
def educacion_list():
    cursos = Curso.query.order_by(Curso.id.desc()).all()
    return render_template('educacion_list.html', cursos=cursos)

@app.route('/educacion/<int:curso_id>')
def educacion_detalle(curso_id):
    c = Curso.query.get_or_404(curso_id)
    return render_template('educacion_detalle.html', curso=c)


# === PICKLIST & ROUTING HELPERS (AUTO-ADDED) ===
from collections import defaultdict
import math

ALLOWED_PICK_EXTS = {'.csv', '.json', '.xlsx', '.xls', '.txt', '.png', '.jpg', '.jpeg', '.pdf'}

def natural_key(s):
    import re
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(s or ""))]

# Wrapper estable para guardar archivos (usa la versión principal Wasabi/local)
def save_file(fs):
    return _save_file_impl(fs)

def _try_json(s):
    try:
        return json.loads(s)
    except Exception:
        return None

def load_aisle_map():
    """Carga el planograma (mapa de pasillos) desde la tabla Planograma.contenido (JSON).
    Estructura sugerida:
    {
      "pasillos_order": ["1", "2", "3", "lácteos", "salchiconeria", "refrigeradores"],
      "sku_to_loc": {"ABC123": {"pasillo":"2", "rack":"A3"}},
      "categorias": {"lacteos": "bunker lácteos", "salchichoneria": "salchiconeria"},
      "keywords": {"yogurt": "lácteos", "jamon": "salchiconeria"}
    }
    """
    p = Planograma.query.first()
    if not p or not p.contenido: 
        return {}
    data = _try_json(p.contenido)
    return data if isinstance(data, dict) else {}

def find_location_for_product(sku=None, nombre=None, categoria=None):
    """Busca en sistema por SKU; si no hay ubicación, intenta por planograma JSON."""
    # 1) Sistema (tabla Product/Location)
    product = None
    if sku:
        product = Product.query.filter_by(sku=sku).first()
    if not product and nombre:
        product = Product.query.filter(Product.nombre.ilike(f"%{nombre}%")).first()
    if product and product.locations:
        # Elegir ubicación priorizando piso > bodega > trastienda
        priority = {'piso': 0, 'bodega': 1, 'trastienda': 2}
        loc = sorted(product.locations, key=lambda l: priority.get(l.tipo or '', 9))[0]
        return {"source": "sistema", "pasillo": loc.pasillo, "rack": loc.rack, "tipo": loc.tipo, "sku": product.sku, "nombre": product.nombre}
    # 2) Planograma JSON (fallback)
    amap = load_aisle_map()
    if amap:
        if sku and isinstance(amap.get("sku_to_loc"), dict) and sku in amap.get("sku_to_loc"):
            d = dict(amap["sku_to_loc"][sku]); d.update({"source":"planograma_sku"}); return d
        # Por categoría o por keywords del nombre
        if categoria and isinstance(amap.get("categorias"), dict):
            pas = amap["categorias"].get(str(categoria).lower())
            if pas: return {"source":"planograma_categoria", "pasillo": pas, "rack": None}
        if nombre and isinstance(amap.get("keywords"), dict):
            for kw, pas in amap["keywords"].items():
                if kw.lower() in nombre.lower():
                    return {"source":"planograma_keyword", "pasillo": pas, "rack": None}
    return {"source":"desconocido", "pasillo": None, "rack": None}

def generate_route(items, aisle_order=None):
    """Ordena items por pasillo/rack para caminar menos.
    items: list[{'sku','nombre','cantidad','pasillo','rack','order'}]
    aisle_order: lista opcional de orden deseado, si no, orden natural
    """
    # Normalizar pasillo None -> 'zzz'
    def aisle_sort_key(it):
        pas = it.get('pasillo') or 'zzz'
        key = (aisle_order.index(pas) if aisle_order and pas in aisle_order else math.inf, natural_key(pas), natural_key(it.get('rack')))
        return key
    return sorted(items, key=aisle_sort_key)

def parse_pick_file_to_items(filepath):
    """Convierte CSV/JSON/XLSX/TXT en lista de items con campos: sku, nombre, cantidad, order."""
    ext = os.path.splitext(filepath)[1].lower()
    items = []
    try:
        if ext in ('.csv',):
            df = pd.read_csv(filepath)
        elif ext in ('.xlsx', '.xls'):
            df = pd.read_excel(filepath)
        elif ext == '.json':
            data = json.load(open(filepath, 'r', encoding='utf-8'))
            if isinstance(data, dict) and 'items' in data: data = data['items']
            df = pd.DataFrame(data)
        elif ext == '.txt':
            rows = []
            with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
                for line in f:
                    line=line.strip()
                    if not line: continue
                    # SKU, cantidad, nombre (opcional)
                    parts = [p.strip() for p in line.split(',')]
                    sku = parts[0] if parts else ''
                    cant = int(parts[1]) if len(parts)>1 and parts[1].isdigit() else 1
                    nombre = parts[2] if len(parts)>2 else None
                    rows.append({'sku': sku, 'cantidad': cant, 'nombre': nombre})
            df = pd.DataFrame(rows)
        else:
            return []
        # Normalizar columnas
        colmap = {c.lower(): c for c in df.columns}
        def pick(*opts):
            for o in opts:
                if o in colmap: return colmap[o]
            return None
        sku_col = pick('sku','codigo','código','code','id')
        name_col = pick('nombre','descripcion','descripción','name','producto')
        qty_col = pick('cantidad','qty','cantidad_pedida','cant')
        order_col = pick('orden','order','pedido','id_pedido')
        if not sku_col and not name_col:
            # intentar si hay columna 'items' con dicts
            return df.to_dict('records')
        for _, row in df.iterrows():
            items.append({
                'sku': str(row.get(sku_col) or '').strip(),
                'nombre': str(row.get(name_col) or '').strip() or None,
                'cantidad': int(row.get(qty_col) or 1),
                'order': str(row.get(order_col)).strip() if order_col else None
            })
        return items
    except Exception as e:
        print("parse_pick_file_to_items error:", e)
        return []

# === END HELPERS ===



# === PICKLIST & ROUTING ROUTES (AUTO-ADDED) ===
@app.route('/picklist', methods=['GET','POST'])
@login_required
def picklist_upload():
    amap = load_aisle_map()
    if request.method == 'POST':
        fs = request.files.get('archivo')
        if not fs or not fs.filename:
            flash('Sube un archivo de pick list (csv, xlsx, json, txt o imagen/pdf)', 'danger')
            return redirect(request.url)
        ext = os.path.splitext(fs.filename)[1].lower()
        if ext not in ALLOWED_PICK_EXTS:
            flash('Formato no soportado', 'danger'); return redirect(request.url)
        filename = save_file(fs)
        path = os.path.join(UPLOAD_FOLDER, filename)
        # Si es tabla legible, parsear; si es imagen/pdf, saltar a captura manual
        if ext in ('.csv','.json','.xlsx','.xls','.txt'):
            items = parse_pick_file_to_items(path)
            if not items:
                flash('No se pudo leer el archivo, intenta otro formato.', 'danger')
                return redirect(request.url)
            return redirect(url_for('picklist_preview', fname=filename))
        else:
            flash('Archivo guardado. Para imágenes/PDF usa la captura manual abajo.', 'info')
            return redirect(url_for('picklist_preview', fname=filename))
    return render_template('picklist_upload.html', aisle_map=amap)

@app.route('/picklist/preview')
@login_required
def picklist_preview():
    fname = request.args.get('fname')
    path = os.path.join(UPLOAD_FOLDER, fname) if fname else None
    items = []
    if path and os.path.exists(path) and os.path.splitext(path)[1].lower() in ('.csv','.json','.xlsx','.xls','.txt'):
        items = parse_pick_file_to_items(path)
    return render_template('picklist_preview.html', filename=fname, items=items)

@app.route('/picklist/procesar', methods=['POST'])
@login_required
def picklist_procesar():
    # Accept items from form (JSON)
    items_raw = request.form.get('items_json','[]')
    try:
        items = json.loads(items_raw)
    except Exception:
        items = []
    # Enriquecer cada item con ubicación
    amap = load_aisle_map()
    aisle_order = amap.get('pasillos_order') if isinstance(amap.get('pasillos_order'), list) else None
    enriched = []
    for it in items:
        loc = find_location_for_product(it.get('sku'), it.get('nombre'), it.get('categoria'))
        enriched.append({
            **it,
            'pasillo': loc.get('pasillo'),
            'rack': loc.get('rack'),
            'source': loc.get('source')
        })
    ruta = generate_route(enriched, aisle_order=aisle_order)
    # Guardar como una comanda (Order) si el usuario lo desea
    create_order = request.form.get('crear_comanda') == '1'
    new_order_id = None
    if create_order:
        order = Order(requested_by=getattr(current_user,'username', 'usuario'), status='pendiente')
        db.session.add(order); db.session.commit()
        for it in ruta:
            oi = OrderItem(order=order, sku=it.get('sku'), nombre=it.get('nombre') or it.get('sku'), cantidad=int(it.get('cantidad') or 1))
            db.session.add(oi)
        db.session.commit()
        new_order_id = order.id
    return render_template('ruta_resultado.html', ruta=ruta, order_id=new_order_id, aisle_order=aisle_order)

@app.route('/carro/combinar', methods=['POST'])
@login_required
def carro_combinar():
    """Combina múltiples pedidos en un solo carro."""
    ids_raw = request.form.get('order_ids','')
    order_ids = [int(x) for x in re.findall(r"\d+", ids_raw)]
    if not order_ids:
        flash('Proporciona IDs de pedidos válidos', 'danger'); return redirect(url_for('inventario'))
    items = []
    for oid in order_ids:
        order = Order.query.get(oid)
        if not order: continue
        for it in order.items:
            loc = find_location_for_product(it.sku, it.nombre, None)
            items.append({'order': oid, 'sku': it.sku, 'nombre': it.nombre, 'cantidad': it.cantidad, 'pasillo': loc.get('pasillo'), 'rack': loc.get('rack')})
    amap = load_aisle_map()
    aisle_order = amap.get('pasillos_order') if isinstance(amap.get('pasillos_order'), list) else None
    ruta = generate_route(items, aisle_order=aisle_order)
    return render_template('ruta_resultado.html', ruta=ruta, order_id=None, aisle_order=aisle_order, merge_info=order_ids)
# === END NEW ROUTES ===


if __name__ == '__main__':
    # host=0.0.0.0 para que funcione en servidores remotos
    app.run(debug=True, host='0.0.0.0', port=5000)

# Alias de compatibilidad
@app.route('/inventario/categoria/<path:categoria>', endpoint='inventario_por_categoria')
@login_required
def _alias_inventario_por_categoria(categoria):
    return inventario_subcategorias(categoria)
