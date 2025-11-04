# Funciones añadidas: Pick List, Rutas y Carro combinado

## ✅ Qué incluye
- Subir o tomar foto del Pick List (`/picklist`).
- Parseo automático de CSV/XLSX/JSON/TXT. Para imagen/PDF, captura manual en tabla editable.
- Enriquecimiento por ubicación:
  - Si el SKU existe en el sistema → se usa `ProductLocation` (prioridad: piso > bodega > trastienda).
  - Si no existe → se usa el **Planograma** (JSON) almacenado en `Admin → Planograma`.
- Generación de **ruta optimizada** por orden de pasillos y racks.
- Creación opcional de **Comanda** con los ítems cargados.
- **Combinar varios pedidos** en un mismo carro y generar una ruta única.

## 📍 Planograma (JSON)
Guarda el JSON en `Admin → Planograma`. Estructura recomendada:
{
  "pasillos_order": ["1","2","3","lácteos","salchiconeria","refrigeradores"],
  "sku_to_loc": {"ABC123": {"pasillo":"2","rack":"A3"}},
  "categorias": {"lacteos": "bunker lácteos"},
  "keywords": {"yogurt": "lácteos"}
}

## 🚚 Rutas
La ruta ordena por `pasillo` siguiendo `pasillos_order` si existe; si no, usa orden natural (1,2,3... y luego secciones).

## 📦 Formatos soportados
- CSV, XLSX/XLS, JSON y TXT (líneas `SKU, cantidad, nombre`).
- Imagen/PDF: guarda el archivo y ofrece captura manual (puedes integrar OCR más adelante).

## 🔌 Puntos a integrar (opcional)
- OCR: añadir `pytesseract` y Tesseract en servidor, luego convertir imagen/PDF a texto y llamar a `parse_pick_file_to_items`.
- Mapas por nombre/categoría más finos ajustando `keywords` y `categorias` en el JSON.
