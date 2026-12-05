package cn.park.repair;

import org.springframework.stereotype.Controller;
import org.springframework.web.bind.annotation.GetMapping;

@Controller
class AdminPages {
    @GetMapping({"/", "/admin"})
    String redirect() { return "redirect:/admin/"; }

    @GetMapping("/admin/")
    String index() { return "forward:/admin/index.html"; }
}
