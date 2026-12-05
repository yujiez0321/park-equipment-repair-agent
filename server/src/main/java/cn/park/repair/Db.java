package cn.park.repair;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.support.GeneratedKeyHolder;
import org.springframework.stereotype.Component;

@Component
class Db {
    private final JdbcTemplate jdbc;

    Db(JdbcTemplate jdbc) { this.jdbc = jdbc; }

    List<Map<String, Object>> all(String sql, Object... args) {
        return jdbc.query(sql, (rs, index) -> {
            var result = new LinkedHashMap<String, Object>();
            var columns = rs.getMetaData();
            for (int col = 1; col <= columns.getColumnCount(); col++) {
                Object value = rs.getObject(col);
                result.put(columns.getColumnLabel(col), value instanceof Timestamp time ? time.toInstant() : value);
            }
            return result;
        }, args);
    }

    Map<String, Object> one(String sql, Object... args) {
        var rows = all(sql, args);
        return rows.isEmpty() ? null : rows.get(0);
    }

    int update(String sql, Object... args) { return jdbc.update(sql, args); }

    long insert(String sql, Object... args) {
        var keys = new GeneratedKeyHolder();
        jdbc.update(connection -> {
            var statement = connection.prepareStatement(sql, new String[]{"id"});
            for (int i = 0; i < args.length; i++) statement.setObject(i + 1, args[i]);
            return statement;
        }, keys);
        return Objects.requireNonNull(keys.getKey()).longValue();
    }

    static long number(Map<String, Object> row, String key) { return ((Number) row.get(key)).longValue(); }

    static Timestamp time() { return Timestamp.from(Instant.now()); }
}
