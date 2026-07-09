-- ============================================================
-- setup_mysql.sql - MySQL 数据库初始化脚本
-- ============================================================
-- 用途: 创建示例业务数据库，供 Qt 应用读取并由 Qwen 模型分析
-- 使用方法:
--   mysql -u root -p < setup_mysql.sql
-- ============================================================

-- 创建数据库
CREATE DATABASE IF NOT EXISTS business_db
    DEFAULT CHARACTER SET utf8mb4
    DEFAULT COLLATE utf8mb4_unicode_ci;

USE business_db;

-- ---------- 用户表 ----------
DROP TABLE IF EXISTS users;
CREATE TABLE users (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    username    VARCHAR(64) NOT NULL UNIQUE,
    real_name   VARCHAR(64),
    phone       VARCHAR(20),
    email       VARCHAR(128),
    register_date DATETIME DEFAULT CURRENT_TIMESTAMP,
    status      TINYINT DEFAULT 1 COMMENT '1=active 0=disabled'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------- 产品表 ----------
DROP TABLE IF EXISTS products;
CREATE TABLE products (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    product_code VARCHAR(32) NOT NULL UNIQUE,
    product_name VARCHAR(128) NOT NULL,
    category    VARCHAR(64),
    unit_price  DECIMAL(10,2) NOT NULL,
    stock_qty   INT DEFAULT 0,
    created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------- 销售订单表 ----------
DROP TABLE IF EXISTS sales_orders;
CREATE TABLE sales_orders (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    order_no    VARCHAR(32) NOT NULL UNIQUE,
    user_id     INT NOT NULL,
    product_id  INT NOT NULL,
    quantity    INT NOT NULL,
    unit_price  DECIMAL(10,2) NOT NULL,
    total_amount DECIMAL(12,2) GENERATED ALWAYS AS (quantity * unit_price) STORED,
    order_date  DATETIME DEFAULT CURRENT_TIMESTAMP,
    status      VARCHAR(16) DEFAULT 'completed' COMMENT 'pending/completed/cancelled',
    FOREIGN KEY (user_id) REFERENCES users(id),
    FOREIGN KEY (product_id) REFERENCES products(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ---------- 插入示例数据 ----------
INSERT INTO users (username, real_name, phone, email) VALUES
('zhang_san', '张三', '13800001111', 'zhangsan@example.com'),
('li_si',     '李四', '13800002222', 'lisi@example.com'),
('wang_wu',   '王五', '13800003333', 'wangwu@example.com'),
('zhao_liu',  '赵六', '13800004444', 'zhaoliu@example.com'),
('sun_qi',    '孙七', '13800005555', 'sunqi@example.com');

INSERT INTO products (product_code, product_name, category, unit_price, stock_qty) VALUES
('P001', '龙芯开发板 2K3000', '硬件设备', 1599.00, 120),
('P002', 'LoongArch 操作系统', '软件许可', 299.00, 500),
('P003', '技术支持服务-年度', '服务', 2999.00, 999),
('P004', '嵌入式开发工具链', '软件工具', 899.00, 80),
('P005', 'AI 推理加速模块', '硬件设备', 2599.00, 45);

INSERT INTO sales_orders (order_no, user_id, product_id, quantity, unit_price, order_date, status) VALUES
('SO202501001', 1, 1, 5,  1599.00, '2025-01-15 10:30:00', 'completed'),
('SO202501002', 2, 3, 1,  2999.00, '2025-01-20 14:00:00', 'completed'),
('SO202501003', 1, 2, 10, 299.00,  '2025-02-03 09:15:00', 'completed'),
('SO202502004', 3, 5, 2,  2599.00, '2025-02-14 16:45:00', 'completed'),
('SO202502005', 4, 4, 3,  899.00,  '2025-02-28 11:20:00', 'completed'),
('SO202503006', 2, 1, 8,  1599.00, '2025-03-05 13:30:00', 'completed'),
('SO202503007', 5, 3, 2,  2999.00, '2025-03-12 15:00:00', 'completed'),
('SO202503008', 3, 2, 5,  299.00,  '2025-03-20 10:00:00', 'cancelled'),
('SO202504009', 1, 5, 1,  2599.00, '2025-04-01 14:30:00', 'completed'),
('SO202504010', 4, 4, 6,  899.00,  '2025-04-10 09:45:00', 'completed'),
('SO202505011', 5, 1, 3,  1599.00, '2025-05-05 11:15:00', 'completed'),
('SO202505012', 2, 5, 4,  2599.00, '2025-05-18 16:00:00', 'pending');

-- ---------- 创建专用用户 (供 Qt 应用使用) ----------
CREATE USER IF NOT EXISTS 'qt_app'@'localhost' IDENTIFIED BY 'QtApp@2025';
GRANT SELECT, EXECUTE ON business_db.* TO 'qt_app'@'localhost';
FLUSH PRIVILEGES;

-- ---------- 验证 ----------
SELECT '=== 数据库初始化完成 ===' AS message;
SELECT CONCAT('用户数: ', COUNT(*)) AS info FROM users;
SELECT CONCAT('产品数: ', COUNT(*)) AS info FROM products;
SELECT CONCAT('订单数: ', COUNT(*)) AS info FROM sales_orders;
SELECT CONCAT('总销售额: ¥', FORMAT(SUM(total_amount), 2)) AS info
FROM sales_orders WHERE status = 'completed';
