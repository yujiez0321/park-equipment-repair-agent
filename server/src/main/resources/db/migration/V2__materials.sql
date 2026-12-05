CREATE TABLE material (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  code VARCHAR(40) NOT NULL UNIQUE,
  name VARCHAR(100) NOT NULL,
  unit VARCHAR(20) NOT NULL,
  location VARCHAR(100) NOT NULL,
  quantity INT NOT NULL DEFAULT 0 CHECK (quantity >= 0),
  minimum_quantity INT NOT NULL DEFAULT 0 CHECK (minimum_quantity >= 0)
);
CREATE TABLE material_movement (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  material_id BIGINT NOT NULL,
  actor_id BIGINT NOT NULL,
  request_id CHAR(36) NOT NULL,
  direction VARCHAR(3) NOT NULL CHECK (direction IN ('IN','OUT')),
  quantity INT NOT NULL CHECK (quantity > 0),
  balance INT NOT NULL CHECK (balance >= 0),
  note VARCHAR(300) NOT NULL,
  created_at TIMESTAMP(6) NOT NULL,
  UNIQUE(material_id,actor_id,request_id),
  FOREIGN KEY (material_id) REFERENCES material(id),
  FOREIGN KEY (actor_id) REFERENCES app_user(id)
);
CREATE INDEX ix_material_movement ON material_movement(material_id,id);
