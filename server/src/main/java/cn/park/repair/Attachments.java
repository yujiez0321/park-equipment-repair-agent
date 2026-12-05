package cn.park.repair;

import java.io.IOException;
import java.nio.file.*;
import java.sql.Timestamp;
import java.time.*;
import java.util.*;
import javax.imageio.ImageIO;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.FileSystemResource;
import org.springframework.http.*;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;

@RestController
@RequestMapping("/api/attachments")
class AttachmentApi {
    private final Attachments files;
    AttachmentApi(Attachments files) { this.files = files; }

    @PostMapping
    @ResponseStatus(HttpStatus.CREATED)
    Map<String,Long> upload(@AuthenticationPrincipal Actor actor,@RequestParam MultipartFile file) throws IOException {
        return Map.of("id",files.upload(actor,file));
    }

    @GetMapping("/{id}/content")
    ResponseEntity<FileSystemResource> content(@AuthenticationPrincipal Actor actor,@PathVariable long id) {
        var file = files.content(actor,id);
        return ResponseEntity.ok().contentType(MediaType.parseMediaType(file.mime()))
            .contentLength(file.size()).cacheControl(CacheControl.noStore()).body(new FileSystemResource(file.path()));
    }
}

@Service
class Attachments {
    record FileInfo(Path path,String mime,long size) { }

    private final Db db;
    private final Path directory;
    private final TransactionTemplate tx;

    Attachments(Db db,TransactionTemplate tx,@Value("${app.upload-dir}") String directory) throws IOException {
        this.db = db;
        this.tx = tx;
        this.directory = Files.createDirectories(Path.of(directory).toAbsolutePath().normalize());
    }

    long upload(Actor actor,MultipartFile file) throws IOException {
        actor.require("REPORTER","TECH");
        if (file.isEmpty() || file.getSize() > 5L*1024*1024) throw ApiError.bad("请上传不超过 5 MB 的图片");
        String key = UUID.randomUUID().toString();
        var path = directory.resolve(key);
        boolean saved = false;
        try {
            try (var source = file.getInputStream()) { Files.copy(source,path); }
            String mime = detect(path);
            long id = db.insert("INSERT INTO attachment(owner_id,storage_key,mime,byte_size,created_at) VALUES(?,?,?,?,?)",
                actor.id(),key,mime,file.getSize(),Db.time());
            saved = true;
            return id;
        } finally {
            if (!saved) Files.deleteIfExists(path);
        }
    }

    private String detect(Path path) throws IOException {
        try (var input = ImageIO.createImageInputStream(path.toFile())) {
            var readers = ImageIO.getImageReaders(input);
            if (!readers.hasNext()) throw ApiError.bad("仅支持可解析的 JPG 和 PNG 图片");
            var reader = readers.next();
            try {
                var format = reader.getFormatName().toLowerCase(Locale.ROOT);
                if (!Set.of("png","jpeg","jpg").contains(format)) throw ApiError.bad("仅支持 JPG 和 PNG 图片");
                reader.setInput(input,true,true);
                int width = reader.getWidth(0);
                int height = reader.getHeight(0);
                if ((long)width*height > 24000000L) throw ApiError.bad("图片像素过高，请压缩后重新上传");
                if (reader.read(0) == null) throw ApiError.bad("图片无法读取");
                return format.equals("png") ? "image/png" : "image/jpeg";
            } finally { reader.dispose(); }
        } catch (IOException | IllegalArgumentException error) {
            throw ApiError.bad("图片损坏或格式无效");
        }
    }

    List<Long> ids(List<Long> ids) {
        if (ids == null) return List.of();
        if (ids.size() > 3 || ids.stream().anyMatch(id -> id == null || id <= 0)
            || new HashSet<>(ids).size() != ids.size()) throw ApiError.bad("每次最多上传 3 张不同的图片");
        return ids.stream().sorted().toList();
    }

    void bind(Actor actor,List<Long> ids,long event) {
        for (long id : ids) {
            var file = db.one("SELECT * FROM attachment WHERE id=? FOR UPDATE",id);
            if (file == null || Db.number(file,"owner_id") != actor.id() || file.get("event_id") != null
                || !Files.isRegularFile(directory.resolve((String)file.get("storage_key")))) {
                throw ApiError.bad("图片已失效、已绑定或不属于当前账号，请重新上传");
            }
            db.update("UPDATE attachment SET event_id=? WHERE id=?",event,id);
        }
    }

    FileInfo content(Actor actor,long id) {
        var file = db.one("""
            SELECT a.*,o.reporter_id,o.assignee_id FROM attachment a
              LEFT JOIN order_event e ON e.id=a.event_id LEFT JOIN work_order o ON o.id=e.order_id
            WHERE a.id=?
            """,id);
        if (file == null) throw ApiError.missing();
        if (file.get("event_id") == null) {
            if (Db.number(file,"owner_id") != actor.id()) throw ApiError.denied();
        } else {
            Orders.checkVisible(actor,file.get("reporter_id"),file.get("assignee_id"));
        }
        var path = directory.resolve((String)file.get("storage_key"));
        if (!Files.isRegularFile(path)) throw ApiError.missing();
        return new FileInfo(path,(String)file.get("mime"),Db.number(file,"byte_size"));
    }

    @Scheduled(fixedDelay=3600000, initialDelay=60000)
    void prune() {
        var cutoff = Timestamp.from(Instant.now().minus(Duration.ofDays(2)));
        for (var row : db.all("SELECT id FROM attachment WHERE event_id IS NULL AND created_at<? LIMIT 200",cutoff)) {
            long id = Db.number(row,"id");
            String key = tx.execute(transaction -> {
                var file = db.one("SELECT storage_key FROM attachment WHERE id=? AND event_id IS NULL AND created_at<? FOR UPDATE",id,cutoff);
                if (file == null) return null;
                try { Files.deleteIfExists(directory.resolve((String) file.get("storage_key"))); }
                catch (IOException error) { return null; }
                db.update("DELETE FROM attachment WHERE id=?",id);
                return (String) file.get("storage_key");
            });
            if (key == null) continue;
        }
    }
}
