package cn.park.repair;

import java.util.Map;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.*;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MaxUploadSizeExceededException;

class ApiError extends RuntimeException {
    final int status;
    final String code;

    ApiError(int status, String code, String message) {
        super(message);
        this.status = status;
        this.code = code;
    }

    static ApiError bad(String message) { return new ApiError(400, "INVALID_INPUT", message); }
    static ApiError denied() { return new ApiError(403, "FORBIDDEN", "没有权限访问该资源"); }
    static ApiError missing() { return new ApiError(404, "NOT_FOUND", "记录不存在"); }
    static ApiError conflict(String message) { return new ApiError(409, "CONFLICT", message); }
}

@RestControllerAdvice
class ApiErrors {
    @ExceptionHandler(ApiError.class)
    ResponseEntity<?> handle(ApiError error) {
        return ResponseEntity.status(error.status).body(Map.of("code", error.code, "message", error.getMessage()));
    }

    @ExceptionHandler(DuplicateKeyException.class)
    ResponseEntity<?> duplicate() { return handle(ApiError.conflict("编号或账号已存在")); }

    @ExceptionHandler(MaxUploadSizeExceededException.class)
    ResponseEntity<?> size() { return handle(ApiError.bad("图片不得超过 5 MB")); }

    @ExceptionHandler({HttpMessageNotReadableException.class,
        org.springframework.web.bind.ServletRequestBindingException.class,
        org.springframework.web.method.annotation.MethodArgumentTypeMismatchException.class,
        org.springframework.web.multipart.support.MissingServletRequestPartException.class})
    ResponseEntity<?> input() { return handle(ApiError.bad("请求字段缺失或格式不正确")); }

    static String field(String value, String label, int max) {
        var text = value == null ? "" : value.strip();
        int length = text.codePointCount(0, text.length());
        if (length == 0 || length > max) throw ApiError.bad(label + "应为 1 至 " + max + " 字");
        return text;
    }
}
