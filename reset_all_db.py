# reset_all_db.py
from app import app, db

if __name__ == "__main__":
    with app.app_context():
        print("Eliminando todas las tablas...")
        db.drop_all()
        print("Creando tablas desde cero...")
        db.create_all()
        print("Base de datos reiniciada ✅")
