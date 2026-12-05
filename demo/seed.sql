-- 仅用于隔离的演示库，Flyway 建表后导入。五个账号共享本地演示口令 Demo2026!。
INSERT IGNORE INTO app_user(username,password_hash,display_name,role,enabled) VALUES
('supervisor','$2b$12$vX.3WimAK6fNVRBMSp4pHOq1aYM1IjWczMnmyjF8F6jM61lPkAi22','园区主管','SUPERVISOR',TRUE),
('reporter1','$2b$12$vX.3WimAK6fNVRBMSp4pHOq1aYM1IjWczMnmyjF8F6jM61lPkAi22','报修人甲','REPORTER',TRUE),
('reporter2','$2b$12$vX.3WimAK6fNVRBMSp4pHOq1aYM1IjWczMnmyjF8F6jM61lPkAi22','报修人乙','REPORTER',TRUE),
('tech1','$2b$12$vX.3WimAK6fNVRBMSp4pHOq1aYM1IjWczMnmyjF8F6jM61lPkAi22','维修员甲','TECH',TRUE),
('tech2','$2b$12$vX.3WimAK6fNVRBMSp4pHOq1aYM1IjWczMnmyjF8F6jM61lPkAi22','维修员乙','TECH',TRUE);
INSERT IGNORE INTO equipment(code,name,category,building,floor,enabled) VALUES
('EQ-001','大厅照明','照明','综合楼','1',TRUE),
('EQ-002','地下室排风机','通风','综合楼','B1',TRUE),
('EQ-003','旧会议室空调','空调','教学楼','3',FALSE);
