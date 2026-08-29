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
-- 25 orders con productos variados para testing
INSERT INTO orders (id, product, quantity, status, customer_id) VALUES
    ('a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11', 'LAPTOP-X1',      1, 'delivered',  'cust-001'),
    ('b0eebc99-9c0b-4ef8-bb6d-6bb9bd380a22', 'MOUSE-PRO',      3, 'processing', 'cust-002'),
    ('c0eebc99-9c0b-4ef8-bb6d-6bb9bd380a33', 'KEYBOARD-MECH',  1, 'pending',    'cust-003'),
    ('d0eebc99-9c0b-4ef8-bb6d-6bb9bd380a44', 'MONITOR-4K',     2, 'delivered',  'cust-004'),
    ('e0eebc99-9c0b-4ef8-bb6d-6bb9bd380a55', 'HEADSET-GAMING', 1, 'cancelled',  'cust-005'),
    ('f0eebc99-9c0b-4ef8-bb6d-6bb9bd380a66', 'WEBCAM-HD',      1, 'delivered',  'cust-006'),
    ('10eebc99-9c0b-4ef8-bb6d-6bb9bd380a77', 'USB-CABLE',      5, 'processing', 'cust-007'),
    ('20eebc99-9c0b-4ef8-bb6d-6bb9bd380a88', 'POWER-BANK',     2, 'pending',    'cust-008'),
    ('30eebc99-9c0b-4ef8-bb6d-6bb9bd380a99', 'TABLET-10',      1, 'delivered',  'cust-009'),
    ('40eebc99-9c0b-4ef8-bb6d-6bb9bd380b00', 'PHONE-CASE',     3, 'processing', 'cust-010'),
    ('50eebc99-9c0b-4ef8-bb6d-6bb9bd380b11', 'SCREEN-PROT',    2, 'pending',    'cust-011'),
    ('60eebc99-9c0b-4ef8-bb6d-6bb9bd380b22', 'CHARGER-65W',    1, 'delivered',  'cust-012'),
    ('70eebc99-9c0b-4ef8-bb6d-6bb9bd380b33', 'MEMORY-16GB',    4, 'processing', 'cust-013'),
    ('80eebc99-9c0b-4ef8-bb6d-6bb9bd380b44', 'SSD-500GB',      2, 'pending',    'cust-014'),
    ('90eebc99-9c0b-4ef8-bb6d-6bb9bd380b55', 'HDMI-CABLE',     6, 'delivered',  'cust-015'),
    ('a0eebc99-9c0b-4ef8-bb6d-6bb9bd380b66', 'MOUSE-PAD',      1, 'processing', 'cust-016'),
    ('b0eebc99-9c0b-4ef8-bb6d-6bb9bd380b77', 'KEYBOARD-SLIM',  1, 'pending',    'cust-017'),
    ('c0eebc99-9c0b-4ef8-bb6d-6bb9bd380b88', 'SPEAKER-BT',     2, 'delivered',  'cust-018'),
    ('d0eebc99-9c0b-4ef8-bb6d-6bb9bd380b99', 'EARBUDS-PRO',    1, 'processing', 'cust-019'),
    ('e0eebc99-9c0b-4ef8-bb6d-6bb9bd380c00', 'DRIVE-1TB',      1, 'pending',    'cust-020'),
    ('f0eebc99-9c0b-4ef8-bb6d-6bb9bd380c11', 'RAM-32GB',       2, 'delivered',  'cust-021'),
    ('10eebc99-9c0b-4ef8-bb6d-6bb9bd380c22', 'GPU-RTX4060',    1, 'processing', 'cust-022'),
    ('20eebc99-9c0b-4ef8-bb6d-6bb9bd380c33', 'CPU-RYZEN7',     1, 'pending',    'cust-023'),
    ('30eebc99-9c0b-4ef8-bb6d-6bb9bd380c44', 'MOTHERBOARD',    1, 'delivered',  'cust-024'),
    ('40eebc99-9c0b-4ef8-bb6d-6bb9bd380c55', 'PSU-750W',       1, 'processing', 'cust-025')
ON CONFLICT DO NOTHING;

-- 25 productos en inventario
INSERT INTO inventory (product_id, available, warehouse, reserved) VALUES
    ('LAPTOP-X1',      25, 'warehouse-A', 2),
    ('MOUSE-PRO',     150, 'warehouse-A', 5),
    ('KEYBOARD-MECH',  75, 'warehouse-B', 0),
    ('MONITOR-4K',     30, 'warehouse-A', 3),
    ('HEADSET-GAMING', 60, 'warehouse-B', 1),
    ('WEBCAM-HD',      40, 'warehouse-A', 0),
    ('USB-CABLE',     200, 'warehouse-B', 10),
    ('POWER-BANK',     80, 'warehouse-A', 4),
    ('TABLET-10',      15, 'warehouse-B', 2),
    ('PHONE-CASE',    120, 'warehouse-A', 8),
    ('SCREEN-PROT',    90, 'warehouse-B', 3),
    ('CHARGER-65W',    60, 'warehouse-A', 1),
    ('MEMORY-16GB',    45, 'warehouse-B', 2),
    ('SSD-500GB',      35, 'warehouse-A', 0),
    ('HDMI-CABLE',    180, 'warehouse-B', 12),
    ('MOUSE-PAD',     100, 'warehouse-A', 5),
    ('KEYBOARD-SLIM',  55, 'warehouse-B', 2),
    ('SPEAKER-BT',     25, 'warehouse-A', 1),
    ('EARBUDS-PRO',    70, 'warehouse-B', 3),
    ('DRIVE-1TB',      20, 'warehouse-A', 0),
    ('RAM-32GB',       30, 'warehouse-B', 1),
    ('GPU-RTX4060',    10, 'warehouse-A', 0),
    ('CPU-RYZEN7',     12, 'warehouse-B', 0),
    ('MOTHERBOARD',    18, 'warehouse-A', 2),
    ('PSU-750W',       22, 'warehouse-B', 1)
ON CONFLICT DO NOTHING;