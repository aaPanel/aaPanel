# coding: utf-8
# -------------------------------------------------------------------
# aaPanel
# -------------------------------------------------------------------
# Copyright (c) 2015-2099 aaPanel(www.aapanel.com) All rights reserved.
# -------------------------------------------------------------------
# ------------------------------
# docker compose - 从 git 部署（Webhook：复用 webhook 插件，只做“收到推送即重建”）
# ------------------------------
import os
import sys

if "/www/server/panel/class" not in sys.path:
    sys.path.insert(0, "/www/server/panel/class")

import public
from mod.project.docker.compose_git.base import ComposeGitBase

HOOK_SCRIPT_DIR = "/www/server/panel/plugin/webhook/script"
HOOK_MAIN_FILE = "/www/server/panel/plugin/webhook/webhook_main.py"


class ComposeGitWebhook(ComposeGitBase):

    # ------------------------------------------------------------ 插件
    @staticmethod
    def plugin_available():
        return os.path.exists(HOOK_MAIN_FILE)

    @staticmethod
    def _manager():
        if not os.path.exists(HOOK_MAIN_FILE):
            raise ValueError("Please install the webhook plugin first")
        # plugin 目录没有 __init__.py，靠命名空间包导入；若面板根目录不在
        # sys.path 里会直接 ImportError，这里显式补一次。
        panel_path = public.get_panel_path()
        if panel_path not in sys.path:
            sys.path.insert(0, panel_path)
        from plugin.webhook.webhook_main import webhook_main
        return webhook_main()

    def hook_title(self, project_key):
        return "compose_git_{}".format(project_key)

    def hook_script_body(self, project_key):
        python_bin = "/www/server/panel/pyenv/bin/python"
        if not os.path.exists(python_bin):
            python_bin = "python3"
        script = "{}/script/docker_compose_git_hook.py".format(public.get_panel_path())
        # 插件以 `bash <script> <param>` 方式执行，param 即 project_key；
        # 未带参数时回退到脚本内固化的 key，避免手工测试时失败。
        return (
            "#!/bin/bash\n"
            "KEY=\"$1\"\n"
            "[ -z \"$KEY\" ] && KEY=\"{}\"\n"
            "{} {} \"$KEY\"\n"
        ).format(project_key, python_bin, script)

    def find_hook(self, project_key):
        try:
            manager = self._manager()
            title = self.hook_title(project_key)
            for hook in manager.GetList(None) or []:
                if hook.get("title") == title:
                    return hook
        except Exception as exc:
            self.hook_error = "{}: {}".format(exc, str(public.get_error_info())[-400:])
            public.print_log("compose git find_hook failed: {}".format(self.hook_error))
        return None

    def ensure_hook(self, project_key):
        """
            确保插件里存在本项目的 hook，并把脚本内容刷新为最新路径。
            返回 access_key；插件未安装时返回 ""。
            失败原因记录在 self.hook_error，供调用方给出可读提示。
        """
        self.hook_error = ""
        if not self.plugin_available():
            self.hook_error = "Please install the webhook plugin first"
            return ""
        try:
            manager = self._manager()
            title = self.hook_title(project_key)
            hook = self.find_hook(project_key)
            if not hook:
                manager.AddHook(public.to_dict_obj({
                    "title": title,
                    "shell": self.hook_script_body(project_key),
                }))
                hook = self.find_hook(project_key)
            if not hook:
                self.hook_error = (
                    "The webhook plugin did not return an access key for this project")
                return ""
            access_key = str(hook.get("access_key") or "")
            if access_key:
                script_path = os.path.join(HOOK_SCRIPT_DIR, access_key)
                public.writeFile(script_path, self.hook_script_body(project_key))
                os.chmod(script_path, 0o755)
            return access_key
        except Exception as exc:
            self.hook_error = "{}: {}".format(exc, str(public.get_error_info())[-400:])
            public.print_log("compose git ensure_hook failed: {}".format(self.hook_error))
            return ""

    def remove_hook(self, project_key):
        if not self.plugin_available():
            return True
        try:
            manager = self._manager()
            hook = self.find_hook(project_key)
            if hook:
                manager.DelHook(public.to_dict_obj({
                    "access_key": hook.get("access_key")}))
            return True
        except Exception:
            public.print_log("compose git remove_hook failed: {}".format(
                public.get_error_info()))
            return False

    def clear_hook_log(self, access_key):
        if not access_key or not self.plugin_available():
            return True
        try:
            self._manager().ClearLog(public.to_dict_obj({"access_key": access_key}))
            return True
        except Exception:
            return False

    # ------------------------------------------------------------ URL / 日志
    @staticmethod
    def panel_address():
        try:
            return public.getPanelAddr()
        except Exception:
            port = public.readFile("data/port.pl")
            port = str(port or "").strip() or "8888"
            protocol = "https" if os.path.exists(
                "{}/data/ssl.pl".format(public.get_panel_path())) else "http"
            return "{}://127.0.0.1:{}".format(protocol, port)

    def webhook_url(self, project_key, access_key):
        if not access_key:
            return ""
        return "{}/hook?access_key={}&param={}".format(
            self.panel_address(), access_key, project_key)

    def hook_log(self, access_key, limit=256 * 1024):
        if not access_key:
            return ""
        path = os.path.join(HOOK_SCRIPT_DIR, "{}.log".format(access_key))
        if not os.path.isfile(path):
            return ""
        content = public.readFile(path) or ""
        if len(content) > limit:
            return content[-limit:]
        return content

    # ------------------------------------------------------------ 回调处理
    def resolve_by_project_key(self, project_key):
        """插件回调只信任 param 里的 project_key，须能对上绑定且已开启自动部署。"""
        project_key = str(project_key or "").strip()
        if not project_key:
            return None
        binding = self.get_binding_by_project_key(project_key)
        if not binding:
            return None
        if int(binding.get("auto_deploy", 0) or 0) != 1:
            return None
        return binding
