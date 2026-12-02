# coding: utf-8

import os

from .base import BaseCreator
from ..core.exceptions import ProjectImportError
from ..core.security import check_run_user_access


class GoCreator(BaseCreator):
    def create(self):
        import public
        from projectModelV2.goModel import main as GoModel

        config = self.config
        domains = self.domains()
        run_user = str(config.get("run_user", "www") or "www").strip()

        project_exe = str(config.get("project_exe", "")).strip()
        if project_exe and not os.path.isabs(project_exe):
            project_exe = os.path.join(self.project_path, project_exe)
        project_cmd = str(config.get("project_cmd", config.get("start_command", ""))).strip() or project_exe
        if not project_exe:
            raise ProjectImportError(
                "Executable file is required",
                "GO_EXECUTABLE_REQUIRED",
            )
        # 兜底补 +x 避免 nohup ./xxx 因无执行权限失败
        if os.path.isfile(project_exe):
            try:
                os.chmod(project_exe, os.stat(project_exe).st_mode | 0o111)
            except OSError:
                pass

        run_user_ok, run_user_reason = check_run_user_access(run_user, self.project_path)
        if not run_user_ok:
            if run_user_reason == "invalid_user":
                raise ProjectImportError("Run user does not exist: {}".format(run_user), "GO_RUN_USER_INVALID")
            raise ProjectImportError(
                "Run user cannot access the project directory: {}".format(run_user),
                "GO_RUN_USER_NO_ACCESS",
            )
        log_dir = getattr(GoModel, "_go_logs_path", "")
        if log_dir and os.path.isdir(log_dir):
            log_ok, _ = check_run_user_access(run_user, log_dir, need_write=True)
            if not log_ok:
                raise ProjectImportError(
                    "Run user cannot write to the Go log directory: {}".format(log_dir),
                    "GO_RUN_USER_NO_LOG_ACCESS",
                )

        args = public.to_dict_obj({
            "project_name": str(config.get("project_name", "imported_go")),
            "project_exe": project_exe,
            "project_cmd": project_cmd,
            "project_ps": str(config.get("project_note", "Imported project")),
            "port": int(config.get("port", 8080) or 8080),
            "run_user": run_user,
            "is_power_on": int(config.get("is_power_on", 1)),
            "release_firewall": 1,
            "bind_extranet": 1 if domains else 0,
            "domains": [item if ":" in item else item + ":80" for item in domains],
            "env_file": str(config.get("env_file", "")),
            "env_list": config.get("env_list", []),
        })

        model = GoModel()
        result = model.create_project(args)
        payload = self.ensure_success(result)
        project_id = public.M("sites").where("name=?", (args.project_name,)).getField("id") or 0
        return {
            "site_id": int(project_id),
            "project_name": args.project_name,
            "domain": domains[0] if domains else "",
            "project_type": "go",
            "path": self.project_path,
            "port": int(args.port),
            "raw": payload if isinstance(payload, dict) else {},
        }
