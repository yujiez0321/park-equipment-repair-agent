package cn.park.repair;

import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.servlet.*;
import jakarta.servlet.http.*;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.sql.Timestamp;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.ApplicationRunner;
import org.springframework.context.annotation.*;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.authentication.UsernamePasswordAuthenticationFilter;
import org.springframework.stereotype.Service;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.filter.OncePerRequestFilter;

record Actor(long id, String role, String displayName) {
    void require(String... allowed) {
        if (!List.of(allowed).contains(role)) throw ApiError.denied();
    }
}

@Service
class Auth {
    private final Db db;
    private final BCryptPasswordEncoder passwords = new BCryptPasswordEncoder();
    private final SecureRandom random = new SecureRandom();

    private final boolean demo;

    Auth(Db db, @Value("${app.demo}") boolean demo) {
        this.db = db;
        this.demo = demo;
    }

    static String digest(String text) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                .digest(text.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException error) {
            throw new IllegalStateException(error);
        }
    }

    String hashPassword(String password) {
        if (password == null || password.length() < 8 || password.getBytes(StandardCharsets.UTF_8).length > 72) {
            throw ApiError.bad("密码至少 8 个字符，UTF-8 编码不超过 72 字节");
        }
        return passwords.encode(password);
    }

    Map<String, Object> login(String username, String password, String client, String demoRole) {
        if (!List.of("WEB", "MINI").contains(client == null ? "" : client)) throw ApiError.bad("登录入口无效");
        String account = username == null ? "" : username.strip().toLowerCase(Locale.ROOT);
        boolean demoLogin = demo && "1".equals(account) && "1".equals(password);
        if (demoLogin) {
            account = switch (client) {
                case "WEB" -> "supervisor";
                case "MINI" -> switch (demoRole == null ? "TECH" : demoRole) {
                    case "TECH" -> "tech1";
                    case "REPORTER" -> "reporter1";
                    default -> throw ApiError.bad("请选择报修人或维修员");
                };
                default -> throw ApiError.bad("登录入口无效");
            };
        }

        var user = db.one("SELECT * FROM app_user WHERE username=? AND enabled=TRUE", account);
        if (user == null || (!demoLogin && (password == null || password.getBytes(StandardCharsets.UTF_8).length > 72
            || !passwords.matches(password, (String)user.get("password_hash"))))) {
            throw new ApiError(401, "BAD_LOGIN", "账号或密码错误，或账号已停用");
        }
        var role = (String) user.get("role");
        if ("SUPERVISOR".equals(role) != "WEB".equals(client)) {
            throw new ApiError(403, "WRONG_ENTRY", "请从对应角色的入口登录");
        }
        byte[] bytes = new byte[32];
        random.nextBytes(bytes);
        String token = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
        Instant expires = Instant.now().plus(12, ChronoUnit.HOURS);
        db.update("INSERT INTO app_session(token_hash,user_id,client_type,expires_at) VALUES(?,?,?,?)",
            digest(token), user.get("id"), client, Timestamp.from(expires));
        return Map.of("token", token, "role", role, "displayName", user.get("display_name"), "expiresAt", expires,
            "account", account);
    }

    Actor actor(String header) {
        if (header == null || !header.matches("Bearer [A-Za-z0-9_-]{43}")) return null;
        var user = db.one("""
            SELECT u.id,u.role,u.display_name FROM app_session s JOIN app_user u ON u.id=s.user_id
            WHERE s.token_hash=? AND s.expires_at>? AND u.enabled=TRUE
            """, digest(header.substring(7)), Db.time());
        return user == null ? null : new Actor(Db.number(user, "id"), (String)user.get("role"), (String)user.get("display_name"));
    }

    void logout(String header) { db.update("DELETE FROM app_session WHERE token_hash=?", digest(header.substring(7))); }

    void seedUser(String name, String password, String display, String role) {
        if (db.one("SELECT id FROM app_user WHERE username=?", name) == null) {
            db.update("INSERT INTO app_user(username,password_hash,display_name,role,enabled) VALUES(?,?,?,?,TRUE)",
                name, hashPassword(password), display, role);
        }
    }

    @Scheduled(fixedDelay = 3600000)
    void pruneSessions() { db.update("DELETE FROM app_session WHERE expires_at<?", Db.time()); }
}

@Configuration
class SecuritySetup {
    @Bean
    SecurityFilterChain http(HttpSecurity http, Auth auth, ObjectMapper json) throws Exception {
        var bearer = new OncePerRequestFilter() {
            @Override
            protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response,
                FilterChain chain) throws ServletException, IOException {
                if (request.getRequestURI().startsWith("/api/")) {
                    var actor = auth.actor(request.getHeader("Authorization"));
                    if (actor != null) org.springframework.security.core.context.SecurityContextHolder.getContext()
                        .setAuthentication(new UsernamePasswordAuthenticationToken(actor, null, List.of()));
                }
                chain.doFilter(request, response);
            }
        };
        return http.csrf(csrf -> csrf.disable())
            .sessionManagement(s -> s.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
            .exceptionHandling(e -> e.authenticationEntryPoint((request, response, error) -> {
                response.setStatus(401);
                response.setContentType("application/json;charset=UTF-8");
                json.writeValue(response.getOutputStream(), Map.of("code", "UNAUTHORIZED", "message", "请重新登录"));
            }))
            .authorizeHttpRequests(a -> a.requestMatchers(org.springframework.http.HttpMethod.POST, "/api/sessions").permitAll()
                .requestMatchers("/api/**").authenticated().anyRequest().permitAll())
            .addFilterBefore(bearer, UsernamePasswordAuthenticationFilter.class).build();
    }

    @Bean
    ApplicationRunner bootstrap(Auth auth, Db db, @Value("${app.demo}") boolean demo,
        @Value("${app.bootstrap-password}") String password) {
        return args -> {
            if (!demo) {
                if (!password.isBlank()) auth.seedUser("supervisor", password, "主管", "SUPERVISOR");
                return;
            }
            auth.seedUser("supervisor", "Demo2026!", "园区主管", "SUPERVISOR");
            auth.seedUser("reporter1", "Demo2026!", "报修人甲", "REPORTER");
            auth.seedUser("reporter2", "Demo2026!", "报修人乙", "REPORTER");
            auth.seedUser("tech1", "Demo2026!", "维修员甲", "TECH");
            auth.seedUser("tech2", "Demo2026!", "维修员乙", "TECH");
            String[][] devices = {
                {"EQ-001", "大厅照明", "照明", "综合楼", "1"},
                {"EQ-002", "地下室排风机", "通风", "综合楼", "B1"},
                {"EQ-003", "旧会议室空调", "空调", "教学楼", "3"}
            };
            for (var device : devices) {
                if (db.one("SELECT id FROM equipment WHERE code=?", device[0]) == null) {
                    db.update("INSERT INTO equipment(code,name,category,building,floor,enabled) VALUES(?,?,?,?,?,?)",
                        device[0], device[1], device[2], device[3], device[4], !device[0].equals("EQ-003"));
                }
            }
        };
    }
}

@RestController
@RequestMapping("/api")
class Sessions {
    record Login(String username, String password, String clientType, String demoRole) { }

    private final Auth auth;
    Sessions(Auth auth) { this.auth = auth; }

    @PostMapping("/sessions")
    Map<String, Object> login(@RequestBody Login request, HttpServletResponse response) {
        response.setHeader("Cache-Control", "no-store");
        return auth.login(request.username(), request.password(), request.clientType(), request.demoRole());
    }

    @DeleteMapping("/sessions/current")
    @ResponseStatus(org.springframework.http.HttpStatus.NO_CONTENT)
    void logout(@RequestHeader("Authorization") String header) { auth.logout(header); }

    @GetMapping("/me")
    Actor me(@AuthenticationPrincipal Actor actor) { return actor; }
}
