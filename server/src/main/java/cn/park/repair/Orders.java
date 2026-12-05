package cn.park.repair;

import java.sql.Timestamp;
import java.time.*;
import java.util.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/orders")
class OrderApi {
    record Create(Long equipmentId, String description, List<Long> attachmentIds, String requestId) { }
    record Action(String action, Long version, Long technicianId, String result, String reason, List<Long> attachmentIds) { }

    private final Orders orders;
    OrderApi(Orders orders) { this.orders = orders; }

    @PostMapping
    @ResponseStatus(HttpStatus.CREATED)
    Map<String,Object> create(@AuthenticationPrincipal Actor actor, @RequestBody Create input) {
        return orders.create(actor, input);
    }

    @GetMapping
    Map<String,Object> list(@AuthenticationPrincipal Actor actor, @RequestParam(defaultValue="1") int page,
        @RequestParam(defaultValue="20") int size, @RequestParam(defaultValue="") String status,
        @RequestParam(required=false) Long equipmentId) {
        return orders.list(actor, page, size, status, equipmentId);
    }

    @GetMapping("/{id}")
    Map<String,Object> detail(@AuthenticationPrincipal Actor actor, @PathVariable long id) { return orders.detail(actor,id); }

    @PostMapping("/{id}/actions")
    Map<String,Object> action(@AuthenticationPrincipal Actor actor, @PathVariable long id, @RequestBody Action input) {
        return orders.change(actor,id,input);
    }

    @GetMapping("/statistics")
    Map<String,Object> statistics(@AuthenticationPrincipal Actor actor, @RequestParam LocalDate start, @RequestParam LocalDate end) {
        return orders.statistics(actor,start,end);
    }
}

@Service
class Orders {
    private static final String ORDER_FIELDS = """
        SELECT o.id,o.order_no AS "orderNo",o.equipment_id AS "equipmentId",
          o.reporter_id AS "reporterId",o.assignee_id AS "assigneeId",
          o.description,o.status,o.version,o.created_at AS "createdAt",o.closed_at AS "closedAt",
          e.code AS "equipmentCode",e.name AS "equipmentName",e.building,e.floor,e.category,
          r.display_name AS "reporterName",t.display_name AS "assigneeName"
        FROM work_order o JOIN equipment e ON e.id=o.equipment_id JOIN app_user r ON r.id=o.reporter_id
        LEFT JOIN app_user t ON t.id=o.assignee_id
        """;
    private static final Set<String> STATES = Set.of("NEW","ASSIGNED","REPAIRING","REVIEW","CLOSED");

    private final Db db;
    private final Attachments files;
    private final ZoneId zone;

    Orders(Db db, Attachments files, @Value("${app.zone}") String zone) {
        this.db = db;
        this.files = files;
        this.zone = ZoneId.of(zone);
    }

    @Transactional
    Map<String,Object> create(Actor actor, OrderApi.Create input) {
        actor.require("REPORTER");
        String description = ApiErrors.field(input.description(),"故障描述",500);
        String key;
        try {
            key = UUID.fromString(input.requestId()).toString();
            if (!key.equalsIgnoreCase(input.requestId())) throw new IllegalArgumentException();
        } catch (IllegalArgumentException | NullPointerException error) {
            throw ApiError.bad("requestId 必须是 UUID");
        }
        if (input.equipmentId() == null || input.equipmentId() <= 0) throw ApiError.bad("请选择设备");
        var ids = files.ids(input.attachmentIds());
        String hash = Auth.digest(input.equipmentId() + "\n" + ids + "\n" + description);
        if (db.one("SELECT id FROM app_user WHERE id=? AND enabled=TRUE FOR UPDATE", actor.id()) == null) {
            throw ApiError.denied();
        }
        var previous = db.one("SELECT * FROM order_request WHERE actor_id=? AND request_id=?",actor.id(),key);
        if (previous != null) {
            if (!hash.equals(previous.get("payload_hash"))) throw ApiError.conflict("此提交编号已用于另一份表单");
            return detail(actor, Db.number(previous,"order_id"));
        }
        var device = db.one("SELECT id FROM equipment WHERE id=? AND enabled=TRUE FOR UPDATE",input.equipmentId());
        if (device == null) throw ApiError.bad("设备不存在或已停用");
        String orderNo = "WO-" + UUID.randomUUID().toString().replace("-","").toUpperCase(Locale.ROOT);
        var time = Db.time();
        long id = db.insert("""
            INSERT INTO work_order(order_no,equipment_id,reporter_id,description,status,version,created_at)
            VALUES(?,?,?,?,'NEW',0,?)
            """,orderNo,input.equipmentId(),actor.id(),description,time);
        long event = event(id,0,"CREATE",actor.id(),null,"NEW",null,null,description,time);
        files.bind(actor,ids,event);
        db.update("INSERT INTO order_request(actor_id,request_id,payload_hash,order_id) VALUES(?,?,?,?)",
            actor.id(),key,hash,id);
        return detail(actor,id);
    }

    Map<String,Object> list(Actor actor, int page, int size, String status, Long equipment) {
        if (page < 1 || size < 1 || size > 100) throw ApiError.bad("分页参数无效");
        if (!status.isEmpty() && !STATES.contains(status)) throw ApiError.bad("工单状态无效");
        if (equipment != null) actor.require("SUPERVISOR");
        var filter = new StringBuilder(" WHERE 1=1");
        var params = new ArrayList<Object>();
        switch (actor.role()) {
            case "REPORTER" -> { filter.append(" AND o.reporter_id=?"); params.add(actor.id()); }
            case "TECH" -> { filter.append(" AND o.assignee_id=?"); params.add(actor.id()); }
            default -> actor.require("SUPERVISOR");
        }
        if (!status.isEmpty()) { filter.append(" AND o.status=?"); params.add(status); }
        if (equipment != null) { filter.append(" AND o.equipment_id=?"); params.add(equipment); }
        long total = Db.number(db.one("SELECT COUNT(*) AS n FROM work_order o" + filter, params.toArray()),"n");
        params.add(size);
        params.add((long)(page-1)*size);
        return Map.of("page",page,"size",size,"total",total,
            "items",db.all(ORDER_FIELDS + filter + " ORDER BY o.created_at DESC,o.id DESC LIMIT ? OFFSET ?",params.toArray()));
    }

    @Transactional(readOnly=true, isolation=org.springframework.transaction.annotation.Isolation.REPEATABLE_READ)
    Map<String,Object> detail(Actor actor,long id) {
        var order = db.one(ORDER_FIELDS + " WHERE o.id=?", id);
        if (order == null) throw ApiError.missing();
        checkVisible(actor,order.get("reporterId"),order.get("assigneeId"));
        var events = db.all("""
            SELECT x.id,x.seq,x.action,x.from_status AS "fromStatus",x.to_status AS "toStatus",x.note,
              u.display_name AS "actorName",x.created_at AS "createdAt",
              p.display_name AS "oldAssigneeName",t.display_name AS "newAssigneeName"
            FROM order_event x JOIN app_user u ON u.id=x.actor_id
            LEFT JOIN app_user p ON p.id=x.old_assignee_id LEFT JOIN app_user t ON t.id=x.new_assignee_id
            WHERE x.order_id=? ORDER BY x.seq
            """,id);
        var attachments = new HashMap<Long,List<Long>>();
        for (var row : db.all("""
            SELECT a.id,a.event_id FROM attachment a JOIN order_event e ON e.id=a.event_id
            WHERE e.order_id=? ORDER BY a.id
            """,id)) {
            attachments.computeIfAbsent(Db.number(row,"event_id"),ignored -> new ArrayList<>()).add(Db.number(row,"id"));
        }
        for (var row : events) row.put("attachmentIds", attachments.getOrDefault(Db.number(row,"id"),List.of()));
        order.put("events",events);
        order.put("allowedActions",allowed(actor.role(),(String)order.get("status")));
        return order;
    }

    static void checkVisible(Actor actor, Object reporter, Object tech) {
        boolean visible = switch (actor.role()) {
            case "SUPERVISOR" -> true;
            case "REPORTER" -> sameId(reporter, actor.id());
            case "TECH" -> sameId(tech, actor.id());
            default -> false;
        };
        if (!visible) throw ApiError.denied();
    }

    private static boolean sameId(Object value, long id) {
        return value instanceof Number number && number.longValue() == id;
    }

    private List<String> allowed(String role,String status) {
        return switch (role) {
            case "SUPERVISOR" -> switch(status) {
                case "NEW" -> List.of("ASSIGN");
                case "ASSIGNED" -> List.of("REASSIGN");
                default -> List.of();
            };
            case "TECH" -> switch(status) {
                case "ASSIGNED" -> List.of("ACCEPT");
                case "REPAIRING" -> List.of("SUBMIT");
                default -> List.of();
            };
            case "REPORTER" -> status.equals("REVIEW") ? List.of("RETURN","CLOSE") : List.of();
            default -> List.of();
        };
    }

    @Transactional
    Map<String,Object> change(Actor actor,long id,OrderApi.Action input) {
        String action = input.action();
        if (input.version() == null || input.version() < 0 || action == null) throw ApiError.bad("缺少有效操作或版本");
        switch (action) {
            case "ASSIGN","REASSIGN" -> actor.require("SUPERVISOR");
            case "ACCEPT","SUBMIT" -> actor.require("TECH");
            case "RETURN","CLOSE" -> actor.require("REPORTER");
            default -> throw ApiError.bad("工单操作无效");
        }
        var order = db.one("SELECT * FROM work_order WHERE id=? FOR UPDATE", id);
        if (order == null) throw ApiError.missing();
        checkVisible(actor,order.get("reporter_id"),order.get("assignee_id"));
        var oldStatus = (String)order.get("status");
        if (Db.number(order,"version") != input.version() || !allowed(actor.role(),oldStatus).contains(action)) {
            throw ApiError.conflict("工单已变化，请刷新");
        }
        Object oldTech = order.get("assignee_id");
        Object tech = oldTech;
        String note = null;
        List<Long> ids = files.ids(input.attachmentIds());
        if (!action.equals("SUBMIT") && !ids.isEmpty()) throw ApiError.bad("此操作不能附加图片");
        String state;
        switch (action) {
            case "ASSIGN","REASSIGN" -> {
                tech = input.technicianId();
                if (input.technicianId() == null || sameId(oldTech,input.technicianId())) throw ApiError.bad("请选择另一名维修员");
                if (db.one("SELECT id FROM app_user WHERE id=? AND role='TECH' AND enabled=TRUE FOR UPDATE",tech) == null) {
                    throw ApiError.bad("维修员不存在或已停用");
                }
                if (action.equals("REASSIGN")) note = ApiErrors.field(input.reason(),"改派原因",500);
                state = "ASSIGNED";
            }
            case "ACCEPT" -> state = "REPAIRING";
            case "SUBMIT" -> {
                note = ApiErrors.field(input.result(),"维修结果",500);
                state = "REVIEW";
            }
            case "RETURN" -> {
                note = ApiErrors.field(input.reason(),"退回原因",500);
                state = "REPAIRING";
            }
            case "CLOSE" -> state = "CLOSED";
            default -> throw new IllegalStateException();
        }
        var time = Db.time();
        int changed = db.update("""
            UPDATE work_order SET status=?,assignee_id=?,version=version+1,closed_at=?
            WHERE id=? AND status=? AND version=?
            """,state,tech,state.equals("CLOSED") ? time : null,id,oldStatus,input.version());
        if (changed != 1) throw ApiError.conflict("工单已变化，请刷新");
        long event = event(id,input.version()+1,action,actor.id(),oldStatus,state,oldTech,tech,note,time);
        files.bind(actor,ids,event);
        return detail(actor,id);
    }

    private long event(long order,long seq,String action,long actor,String from,String to,Object oldTech,Object tech,
        String note,Timestamp time) {
        return db.insert("""
            INSERT INTO order_event(order_id,seq,action,actor_id,from_status,to_status,old_assignee_id,new_assignee_id,note,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?)
            """,order,seq,action,actor,from,to,oldTech,tech,note,time);
    }

    Map<String,Object> statistics(Actor actor,LocalDate start,LocalDate end) {
        actor.require("SUPERVISOR");
        if (end.isBefore(start) || start.getYear() < 1970 || end.getYear() > 9998) throw ApiError.bad("日期区间无效");
        var result = db.one("""
            SELECT COUNT(*) AS "closedCount", AVG(TIMESTAMPDIFF(SECOND,created_at,closed_at)) AS "averageSeconds"
            FROM work_order WHERE status='CLOSED' AND closed_at>=? AND closed_at<?
            """,Timestamp.from(start.atStartOfDay(zone).toInstant()),Timestamp.from(end.plusDays(1).atStartOfDay(zone).toInstant()));
        result.put("overdueCount",Db.number(db.one("""
            SELECT COUNT(*) AS n FROM work_order WHERE status<>'CLOSED' AND created_at<?
            """,Timestamp.from(Instant.now().minus(Duration.ofHours(24)))),"n"));
        return result;
    }
}
