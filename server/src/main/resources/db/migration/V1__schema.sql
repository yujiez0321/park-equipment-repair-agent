CREATE TABLE app_user (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(40) NOT NULL UNIQUE,
  password_hash VARCHAR(100) NOT NULL,
  display_name VARCHAR(60) NOT NULL,
  role VARCHAR(16) NOT NULL,
  enabled BOOLEAN NOT NULL
);
CREATE TABLE equipment (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  code VARCHAR(40) NOT NULL UNIQUE,
  name VARCHAR(100) NOT NULL,
  category VARCHAR(60) NOT NULL,
  building VARCHAR(80) NOT NULL,
  floor VARCHAR(20) NOT NULL,
  enabled BOOLEAN NOT NULL
);
CREATE TABLE work_order (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  order_no VARCHAR(40) NOT NULL UNIQUE,
  equipment_id BIGINT NOT NULL,
  reporter_id BIGINT NOT NULL,
  assignee_id BIGINT,
  description VARCHAR(1000) NOT NULL,
  status VARCHAR(16) NOT NULL,
  version BIGINT NOT NULL,
  created_at TIMESTAMP(6) NOT NULL,
  closed_at TIMESTAMP(6) NULL DEFAULT NULL,
  FOREIGN KEY (equipment_id) REFERENCES equipment(id),
  FOREIGN KEY (reporter_id) REFERENCES app_user(id),
  FOREIGN KEY (assignee_id) REFERENCES app_user(id)
);
CREATE INDEX ix_order_reporter ON work_order(reporter_id,status,created_at);
CREATE INDEX ix_order_assignee ON work_order(assignee_id,status,created_at);
CREATE INDEX ix_order_status ON work_order(status,created_at);
CREATE INDEX ix_order_equipment ON work_order(equipment_id,created_at);
CREATE TABLE order_event (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  order_id BIGINT NOT NULL,
  seq BIGINT NOT NULL,
  action VARCHAR(16) NOT NULL,
  actor_id BIGINT NOT NULL,
  from_status VARCHAR(16),
  to_status VARCHAR(16) NOT NULL,
  old_assignee_id BIGINT,
  new_assignee_id BIGINT,
  note VARCHAR(1000),
  created_at TIMESTAMP(6) NOT NULL,
  UNIQUE(order_id,seq),
  FOREIGN KEY (order_id) REFERENCES work_order(id),
  FOREIGN KEY (actor_id) REFERENCES app_user(id),
  FOREIGN KEY (old_assignee_id) REFERENCES app_user(id),
  FOREIGN KEY (new_assignee_id) REFERENCES app_user(id)
);
CREATE TABLE attachment (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  owner_id BIGINT NOT NULL,
  storage_key VARCHAR(60) NOT NULL UNIQUE,
  mime VARCHAR(30) NOT NULL,
  byte_size BIGINT NOT NULL,
  created_at TIMESTAMP(6) NOT NULL,
  event_id BIGINT,
  FOREIGN KEY (event_id) REFERENCES order_event(id),
  FOREIGN KEY (owner_id) REFERENCES app_user(id)
);
CREATE INDEX ix_attach_event ON attachment(event_id);
CREATE INDEX ix_attach_expiry ON attachment(created_at,event_id);
CREATE TABLE app_session (
  token_hash CHAR(64) PRIMARY KEY,
  user_id BIGINT NOT NULL,
  client_type VARCHAR(8) NOT NULL,
  expires_at TIMESTAMP(6) NOT NULL,
  FOREIGN KEY (user_id) REFERENCES app_user(id)
);
CREATE TABLE order_request (
  actor_id BIGINT NOT NULL,
  request_id CHAR(36) NOT NULL,
  payload_hash CHAR(64) NOT NULL,
  order_id BIGINT NOT NULL,
  PRIMARY KEY(actor_id,request_id),
  FOREIGN KEY (actor_id) REFERENCES app_user(id),
  FOREIGN KEY (order_id) REFERENCES work_order(id)
);
