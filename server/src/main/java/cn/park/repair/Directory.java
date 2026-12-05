package cn.park.repair;

import java.util.*;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api")
class Directory {
    record Device(String code, String name, String category, String building, String floor, Boolean enabled) { }
    record Account(String username, String displayName, String role, String password, Boolean enabled) { }

    private final Db db;
    private final Auth auth;

    Directory(Db db, Auth auth) {
        this.db = db;
        this.auth = auth;
    }

    @GetMapping("/equipment")
    List<Map<String, Object>> devices(@AuthenticationPrincipal Actor actor, @RequestParam(defaultValue="") String keyword) {
        actor.require("REPORTER", "SUPERVISOR");
        if (keyword.length() > 100) throw ApiError.bad("搜索条件过长");
        return db.all("""
            SELECT * FROM equipment WHERE (? OR enabled=TRUE)
              AND (LOCATE(LOWER(?),LOWER(code))>0 OR LOCATE(LOWER(?),LOWER(name))>0 OR ?='')
            ORDER BY code
            """, actor.role().equals("SUPERVISOR"), keyword.strip(), keyword.strip(), keyword.strip());
    }

    @PostMapping("/equipment")
    @ResponseStatus(HttpStatus.CREATED)
    Map<String,Object> createDevice(@AuthenticationPrincipal Actor actor, @RequestBody Device value) {
        actor.require("SUPERVISOR");
        long id = db.insert("INSERT INTO equipment(code,name,category,building,floor,enabled) VALUES(?,?,?,?,?,?)",
            ApiErrors.field(value.code(),"设备编号",40).toUpperCase(Locale.ROOT), ApiErrors.field(value.name(),"设备名称",100),
            ApiErrors.field(value.category(),"类别",60), ApiErrors.field(value.building(),"楼栋",80),
            ApiErrors.field(value.floor(),"楼层",20), value.enabled() == null || value.enabled());
        return db.one("SELECT * FROM equipment WHERE id=?", id);
    }

    @PatchMapping("/equipment/{id}")
    @Transactional
    Map<String,Object> editDevice(@AuthenticationPrincipal Actor actor, @PathVariable long id, @RequestBody Device value) {
        actor.require("SUPERVISOR");
        var old = db.one("SELECT * FROM equipment WHERE id=? FOR UPDATE",id);
        if (old == null) throw ApiError.missing();
        db.update("UPDATE equipment SET code=?,name=?,category=?,building=?,floor=?,enabled=? WHERE id=?",
            value.code() == null ? old.get("code") : ApiErrors.field(value.code(),"设备编号",40).toUpperCase(Locale.ROOT),
            value.name() == null ? old.get("name") : ApiErrors.field(value.name(),"设备名称",100),
            value.category() == null ? old.get("category") : ApiErrors.field(value.category(),"类别",60),
            value.building() == null ? old.get("building") : ApiErrors.field(value.building(),"楼栋",80),
            value.floor() == null ? old.get("floor") : ApiErrors.field(value.floor(),"楼层",20),
            value.enabled() == null ? old.get("enabled") : value.enabled(), id);
        return db.one("SELECT * FROM equipment WHERE id=?", id);
    }

    private static final String ACCOUNT_FIELDS = "SELECT id,username,display_name AS \"displayName\",role,enabled FROM app_user";

    @GetMapping("/accounts")
    List<Map<String,Object>> accounts(@AuthenticationPrincipal Actor actor) {
        actor.require("SUPERVISOR");
        return db.all(ACCOUNT_FIELDS + " WHERE role IN ('TECH','REPORTER') ORDER BY role,username");
    }

    @GetMapping("/technicians")
    List<Map<String,Object>> technicians(@AuthenticationPrincipal Actor actor) {
        actor.require("SUPERVISOR");
        return db.all("SELECT id,display_name AS \"displayName\" FROM app_user WHERE role='TECH' AND enabled=TRUE ORDER BY display_name,id");
    }

    @PostMapping("/accounts")
    @ResponseStatus(HttpStatus.CREATED)
    Map<String,Object> createAccount(@AuthenticationPrincipal Actor actor, @RequestBody Account value) {
        actor.require("SUPERVISOR");
        if (!Arrays.asList("REPORTER","TECH").contains(value.role())) throw ApiError.bad("请选择报修人或维修员");
        long id = db.insert("INSERT INTO app_user(username,password_hash,display_name,role,enabled) VALUES(?,?,?,?,?)",
            username(value.username()), auth.hashPassword(value.password()), ApiErrors.field(value.displayName(),"显示名称",60),
            value.role(), value.enabled() == null || value.enabled());
        return db.one(ACCOUNT_FIELDS + " WHERE id=?", id);
    }

    @PatchMapping("/accounts/{id}")
    @Transactional
    Map<String,Object> editAccount(@AuthenticationPrincipal Actor actor, @PathVariable long id, @RequestBody Account value) {
        actor.require("SUPERVISOR");
        var old = db.one("SELECT * FROM app_user WHERE id=? AND role IN ('TECH','REPORTER') FOR UPDATE", id);
        if (old == null) throw ApiError.missing();
        if (value.role() != null && !value.role().equals(old.get("role"))) throw ApiError.bad("已创建账号的角色不可修改");
        if (Boolean.FALSE.equals(value.enabled())) {
            String column = "TECH".equals(old.get("role")) ? "assignee_id" : "reporter_id";
            if (db.one("SELECT id FROM work_order WHERE " + column + "=? AND status<>'CLOSED' LIMIT 1", id) != null) {
                throw ApiError.conflict("该账号仍有关联的未关闭工单，请先处理");
            }
        }
        db.update("UPDATE app_user SET username=?,display_name=?,password_hash=?,enabled=? WHERE id=?",
            value.username() == null ? old.get("username") : username(value.username()),
            value.displayName() == null ? old.get("display_name") : ApiErrors.field(value.displayName(),"显示名称",60),
            value.password() == null || value.password().isEmpty() ? old.get("password_hash") : auth.hashPassword(value.password()),
            value.enabled() == null ? old.get("enabled") : value.enabled(), id);
        if (Boolean.FALSE.equals(value.enabled()) || (value.password() != null && !value.password().isEmpty())) {
            db.update("DELETE FROM app_session WHERE user_id=?", id);
        }
        return db.one(ACCOUNT_FIELDS + " WHERE id=?", id);
    }

    private String username(String value) {
        String result = ApiErrors.field(value,"登录账号",40).toLowerCase(Locale.ROOT);
        if (!result.matches("[a-z0-9_.-]{3,40}")) throw ApiError.bad("账号需为 3 至 40 位字母、数字、点、下划线或短横线");
        return result;
    }
}
