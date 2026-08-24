# scripts — Inicialización de Base de Datos

Scripts SQL para la inicialización automática de PostgreSQL al levantar el stack.

## Archivos

| Archivo | Descripción |
|---------|-------------|
| `init-db.sql` | Esquema + datos de prueba (se ejecuta automáticamente al iniciar el contenedor postgres) |

## Tablas

| Tabla | PK | Descripción |
|-------|----|-------------|
| `orders` | `id` (UUID) | Órdenes de prueba (5 registros) |
| `inventory` | `product_id` (VARCHAR) | Inventario de productos (5 registros) |

## Datos de prueba

**Orders**: LAPTOP-X1, MECHANICAL-KEYBOARD-X1, GAMING-MONITOR-X1, WIRELESS-MOUSE-X1, USB-C-HUB-X1

**Inventory**: stock random entre 10-50 unidades por producto
