package cn.park.repair;

import java.math.BigDecimal;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/materials")
class Materials {
    record Material(String code, String name, String unit, String location, BigDecimal minimumQuantity) { }
    record Movement(UUID requestId, String direction, BigDecimal quantity, String note) { }

    private static final String MATERIAL_FIELDS = """
        SELECT id,code,name,unit,location,quantity,minimum_quantity AS "minimumQuantity" FROM material
        """;
    private static final String MOVEMENT_FIELDS = """
        SELECT m.id,m.direction,m.quantity,m.balance,m.note,m.created_at AS "createdAt",
               u.display_name AS "actorName"
          FROM material_movement m JOIN app_user u ON u.id=m.actor_id
        """;
    private static final int HISTORY_SIZE = 30;
    private final Db db;

    Materials(Db db) { this.db = db; }

    @GetMapping
    List<Map<String, Object>> list(@AuthenticationPrincipal Actor actor, @RequestParam(defaultValue="") String keyword) {
        actor.require("SUPERVISOR", "TECH");
        if (keyword.length() > 100) throw ApiError.bad("搜索条件过长");
        String query = keyword.strip();
        return db.all(MATERIAL_FIELDS + """
            WHERE ?='' OR LOCATE(LOWER(?),LOWER(code))>0 OR LOCATE(LOWER(?),LOWER(name))>0
                OR LOCATE(LOWER(?),LOWER(location))>0
            ORDER BY code
            """, query, query, query, query);
    }

    @PostMapping
    @ResponseStatus(HttpStatus.CREATED)
    @Transactional
    Map<String, Object> create(@AuthenticationPrincipal Actor actor, @RequestBody Material material) {
        actor.require("SUPERVISOR");
        long id = db.insert("INSERT INTO material(code,name,unit,location,minimum_quantity) VALUES(?,?,?,?,?)",
            code(material), name(material), unit(material), location(material), minimum(material));
        return db.one(MATERIAL_FIELDS + " WHERE id=?", id);
    }

    @PutMapping("/{id}")
    @Transactional
    Map<String, Object> edit(@AuthenticationPrincipal Actor actor, @PathVariable long id, @RequestBody Material material) {
        actor.require("SUPERVISOR");
        var previous = lock(id);
        String unit = unit(material);
        if (!unit.equals(previous.get("unit")) &&
            db.one("SELECT id FROM material_movement WHERE material_id=? LIMIT 1", id) != null) {
            throw ApiError.conflict("已有出入库记录，计量单位不可更改");
        }
        db.update("UPDATE material SET code=?,name=?,unit=?,location=?,minimum_quantity=? WHERE id=?",
            code(material), name(material), unit, location(material), minimum(material), id);
        return db.one(MATERIAL_FIELDS + " WHERE id=?", id);
    }

    @GetMapping("/{id}/movements")
    List<Map<String, Object>> history(@AuthenticationPrincipal Actor actor, @PathVariable long id,
                                    @RequestParam(required=false) Long before) {
        actor.require("SUPERVISOR");
        if (db.one("SELECT id FROM material WHERE id=?", id) == null) throw ApiError.missing();
        if (before == null) {
            return db.all(MOVEMENT_FIELDS + " WHERE m.material_id=? ORDER BY m.id DESC LIMIT ?", id, HISTORY_SIZE);
        }
        return db.all(MOVEMENT_FIELDS + " WHERE m.material_id=? AND m.id<? ORDER BY m.id DESC LIMIT ?",
            id, before, HISTORY_SIZE);
    }

    @PostMapping("/{id}/movements")
    @ResponseStatus(HttpStatus.CREATED)
    @Transactional
    Map<String, Object> move(@AuthenticationPrincipal Actor actor, @PathVariable long id, @RequestBody Movement movement) {
        actor.require("SUPERVISOR");
        if (movement.requestId() == null) throw ApiError.bad("缺少出入库登记编号");
        String direction = movement.direction();
        if (!"IN".equals(direction) && !"OUT".equals(direction)) throw ApiError.bad("请选择入库或出库");
        int quantity = integer(movement.quantity(), 1, "出入库数量");
        String note = movement.note() == null ? "" : movement.note().strip();
        if (note.codePointCount(0, note.length()) > 300) throw ApiError.bad("备注最多 300 字");
        String requestId = movement.requestId().toString();

        var material = lock(id);
        var existing = db.one(MOVEMENT_FIELDS + " WHERE m.material_id=? AND m.actor_id=? AND m.request_id=?",
            id, actor.id(), requestId);
        if (existing != null) {
            if (!direction.equals(existing.get("direction")) || quantity != Db.number(existing, "quantity")
                || !note.equals(existing.get("note"))) throw ApiError.conflict("该登记编号已用于另一笔出入库");
            return existing;
        }

        long balance = Db.number(material, "quantity") + ("IN".equals(direction) ? (long) quantity : -quantity);
        if (balance < 0) throw ApiError.conflict("库存不足，无法出库");
        if (balance > Integer.MAX_VALUE) throw ApiError.conflict("入库后库存超出上限");
        db.update("UPDATE material SET quantity=? WHERE id=?", balance, id);
        long movementId = db.insert("""
            INSERT INTO material_movement(material_id,actor_id,request_id,direction,quantity,balance,note,created_at)
            VALUES(?,?,?,?,?,?,?,?)
            """, id, actor.id(), requestId, direction, quantity, balance, note, Db.time());
        return db.one(MOVEMENT_FIELDS + " WHERE m.id=?", movementId);
    }

    private Map<String, Object> lock(long id) {
        var material = db.one("SELECT quantity,unit FROM material WHERE id=? FOR UPDATE", id);
        if (material == null) throw ApiError.missing();
        return material;
    }

    private String code(Material material) {
        return ApiErrors.field(material.code(), "物料编号", 40).toUpperCase(Locale.ROOT);
    }

    private String name(Material material) { return ApiErrors.field(material.name(), "物料名称", 100); }
    private String unit(Material material) { return ApiErrors.field(material.unit(), "计量单位", 20); }
    private String location(Material material) { return ApiErrors.field(material.location(), "存放位置", 100); }
    private int minimum(Material material) { return integer(material.minimumQuantity(), 0, "预警库存"); }

    private int integer(BigDecimal value, int minimum, String label) {
        if (value != null) {
            try {
                int quantity = value.intValueExact();
                if (quantity >= minimum) return quantity;
            } catch (ArithmeticException ignored) { }
        }
        throw ApiError.bad(label + "应为 " + minimum + " 至 " + Integer.MAX_VALUE + " 的整数");
    }
}
