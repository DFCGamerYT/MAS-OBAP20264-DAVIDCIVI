-- DEFINIMOS UNA TABLA DE PEDIDOS PARA EL SERVICE A
CREATE TABLE IF NOT EXISTS orders (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    product     VARCHAR(255) NOT NULL,
    quantity    INTEGER NOT NULL DEFAULT 1,
    status      VARCHAR(50) NOT NULL DEFAULT 'pending',
    customer_id VARCHAR(100),
    created_at  TIMESTAMP DEFAULT NOW(),
    updated_at  TIMESTAMP DEFAULT NOW()
);

-- DEFINIMOS UNA TABLA DE INVENTARIO PARA EL SERVICE B
CREATE TABLE IF NOT EXISTS inventory (
    product_id   VARCHAR(100) PRIMARY KEY,
    available    INTEGER NOT NULL DEFAULT 0,
    warehouse    VARCHAR(100) DEFAULT 'main',
    last_updated TIMESTAMP DEFAULT NOW(),
    reserved     INTEGER NOT NULL DEFAULT 0
);

-- VAMOS A CREAR INDICES PARA BUSQUEDAS FRECUENTES
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
CREATE INDEX IF NOT EXISTS idx_orders_product ON orders(product);

-- VAMOS A CREAR UN TRIGGER CON EL FIN DE ACTUALIZAR UPDATED_AT EN ORDERS
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';
CREATE TRIGGER orders_updated_at
    BEFORE UPDATE ON orders
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

-- VAMOS A GENERAR DATA SINTETICA PARA LAS PRUEBAS
INSERT INTO orders (id, product, quantity, status, customer_id) VALUES
    ('a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11', 'LAPTOP-X1',      1, 'delivered',  'cust-001'),
    ('b0eebc99-9c0b-4ef8-bb6d-6bb9bd380a22', 'MOUSE-PRO',      3, 'processing', 'cust-002'),
    ('c0eebc99-9c0b-4ef8-bb6d-6bb9bd380a33', 'KEYBOARD-MECH',  1, 'pending',    'cust-003'),
    ('d0eebc99-9c0b-4ef8-bb6d-6bb9bd380a44', 'MONITOR-4K',     2, 'delivered',  'cust-004'),
    ('e0eebc99-9c0b-4ef8-bb6d-6bb9bd380a55', 'HEADSET-GAMING', 1, 'cancelled',  'cust-005')
ON CONFLICT DO NOTHING;

INSERT INTO inventory (product_id, available, warehouse, reserved) VALUES
    ('LAPTOP-X1',      25, 'warehouse-A', 2),
    ('MOUSE-PRO',     150, 'warehouse-A', 5),
    ('KEYBOARD-MECH',  75, 'warehouse-B', 0),
    ('MONITOR-4K',     30, 'warehouse-A', 3),
    ('HEADSET-GAMING', 60, 'warehouse-B', 1)
ON CONFLICT DO NOTHING;