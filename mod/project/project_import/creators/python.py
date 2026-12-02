# coding: utf-8

import json
import os

from .base import BaseCreator
from ..core.exceptions import ProjectImportError
from ..core.security import check_run_user_access


class PythonCreator(BaseCreator):
    def create(self):
        import public
        from projectModelV2.pythonModel import main as PythonModel

        config = self.config
        run_user = str(config.get("run_user", "www") or "www").strip()
        requirement = str(config.get("requirement_path", ""))
        if requirement and not os.path.isabs(requirement):
            requirement = os.path.join(self.project_path, requirement)
        run_file = str(config.get("run_file", ""))
        if run_file and not os.path.isabs(run_file):
            run_file = os.path.join(self.project_path, run_file)

        run_user_ok, run_user_reason = check_run_user_access(run_user, self.project_path)
        if not run_user_ok:
            if run_user_reason == "invalid_user":
                raise ProjectImportError("Run user does not exist: {}".format(run_user), "PYTHON_RUN_USER_INVALID")
            raise ProjectImportError(
                "Run user cannot access the project directory: {}".format(run_user),
                "PYTHON_RUN_USER_NO_ACCESS",
            )
        log_dir = getattr(PythonModel, "_project_logs", "")
        if log_dir and os.path.isdir(log_dir):
            log_ok, _ = check_run_user_access(run_user, log_dir, need_write=True)
            if not log_ok:
                raise ProjectImportError(
                    "Run user cannot write to the Python log directory: {}".format(log_dir),
                    "PYTHON_RUN_USER_NO_LOG_ACCESS",
                )

        python_bin = str(config.get("python_bin", config.get("runtime_path", "")) or "").strip()
        start_command = str(config.get("start_command", "python app.py") or "python app.py").strip()
        # command 模式：面板启动脚本直接执行 project_cmd，裸 `python` 依赖 PATH，
        # 但 python_manager 环境的 bin 目录通常只有 python3.12（无裸 python），
        # 导致 nohup python app.py 找不到解释器。这里把裸解释器替换为明确的 python_bin。
        if python_bin and start_command:
            parts = start_command.split(None, 1)
            if os.path.basename(parts[0]) in ("python", "python3", "python3.12"):
                start_command = python_bin + (" " + parts[1] if len(parts) > 1 else "")

        args = public.to_dict_obj({
            "pjname": str(config.get("project_name", "imported_python")),
            "port": str(config.get("port") or 8000),
            "stype": str(config.get("run_method", "command")),
            "path": self.project_path,
            "user": run_user,
            "python_bin": python_bin,
            "requirement_path": requirement,
            "env_list": json.dumps(config.get("env_list", [])),
            "env_file": str(config.get("env_file", "")),
            "framework": str(config.get("framework", "python")),
            "project_cmd": start_command,
            "xsgi": str(config.get("xsgi", "wsgi")),
            "rfile": run_file,
            "call_app": str(config.get("call_app", "")),
            "auto_run": True,
            "initialize": str(config.get("initialize", "")),
            "logpath": str(config.get("log_path", "")),
        })
        model = PythonModel()
        result = model.CreateProject(args)
        payload = self.ensure_success(result)
        domains = self.domains()
        if domains:
            domain_result = model.AddProjectDomain(public.to_dict_obj({
                "name": args.pjname,
                "domains": [item if ":" in item else item + ":80" for item in domains],
            }))
            self.ensure_success(domain_result, "Failed to bind Python project domain")
        project_id = public.M("sites").where("name=?", (args.pjname,)).getField("id") or 0
        # python 项目的依赖安装 + 启动由后台脚本（py_project_env.py）异步完成，
        # 这里取准备状态，供 health 判断是「仍在准备」还是「真正启动失败」
        prep_status = ""
        raw_conf = public.M("sites").where("name=?", (args.pjname,)).getField("project_config")
        if raw_conf:
            try:
                project_conf = json.loads(raw_conf) if isinstance(raw_conf, str) else raw_conf
                prep_status = model.prep_status(project_conf)
            except Exception:
                prep_status = ""
        return {
            "site_id": int(project_id),
            "project_name": args.pjname,
            "domain": domains[0] if domains else "",
            "project_type": "python",
            "path": self.project_path,
            "port": int(args.port or 0),
            "prep_status": prep_status,
            "raw": payload if isinstance(payload, dict) else {},
        }

