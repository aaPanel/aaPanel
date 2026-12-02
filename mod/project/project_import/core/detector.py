# coding: utf-8

import json
import os
import re

from mod.project.go_binary import parse_go_buildinfo

from .exceptions import ProjectImportError
from .security import safe_realpath


SKIP_DIRS = {".git", ".svn", ".hg", "node_modules", "vendor", "__pycache__", ".venv", "venv"}
MAX_SCAN_FILES = 25000
MAX_SCAN_DEPTH = 12

# 所有来源都会暂存到 work_dir/source，这些通用名不能作为项目名
GENERIC_STAGING_NAMES = {"source", "staged", "project", "root"}


class ProjectDetector:
    def __init__(self, root, name_hint=""):
        self.root = safe_realpath(root)
        self.name_hint = str(name_hint or "").strip()
        self.files = []
        self.relative = set()
        self.total_size = 0

    def scan(self, progress=None, cancelled=None):
        self._collect(progress, cancelled)
        result = self._detect()
        result["sql_files"] = self._find_sql_files()
        result["stats"] = {
            "file_count": len(self.files),
            "total_size": self.total_size,
        }
        return result

    def _collect(self, progress, cancelled):
        base_depth = self.root.rstrip(os.sep).count(os.sep)
        for current, dirs, files in os.walk(self.root, followlinks=False):
            if cancelled:
                cancelled()
            depth = current.rstrip(os.sep).count(os.sep) - base_depth
            dirs[:] = [
                name for name in dirs
                if name not in SKIP_DIRS and depth < MAX_SCAN_DEPTH
                and not os.path.islink(os.path.join(current, name))
            ]
            for name in files:
                path = os.path.join(current, name)
                if os.path.islink(path):
                    continue
                relative = os.path.relpath(path, self.root).replace("\\", "/")
                try:
                    size = os.path.getsize(path)
                except OSError:
                    continue
                self.files.append((relative, path, size))
                self.relative.add(relative.lower())
                self.total_size += size
                if len(self.files) >= MAX_SCAN_FILES:
                    raise ProjectImportError("Project contains too many files to analyze", "SCAN_FILE_LIMIT")
                if progress and len(self.files) % 100 == 0:
                    progress(min(0.95, len(self.files) / MAX_SCAN_FILES), "Scanning project files")
        if progress:
            progress(1, "Project scan completed")

    def _has_name(self, name):
        name = name.lower()
        return name in self.relative or any(item.endswith("/" + name) for item in self.relative)

    def _has_extension(self, extension):
        return any(item.endswith(extension) for item in self.relative)

    def _detect(self):
        # 项目类型判定
        strong_php = self._has_name("wp-config.php") or self._has_name("artisan")
        has_php = strong_php or self._has_name("composer.json") or self._has_extension(".php")
        has_node = self._has_name("package.json")
        strong_python = self._has_name("manage.py") or self._has_name("pyproject.toml")
        has_python = strong_python or self._has_name("requirements.txt") or self._has_name("pipfile")
        strong_go = self._has_name("go.mod")
        has_go = strong_go or self._has_name("go.sum")
        has_static = self._has_name("index.html")

        candidates = []
        if has_php:
            candidates.append("php")
        if has_node:
            candidates.append("node")
        if has_python:
            candidates.append("python")
        if has_go:
            candidates.append("go")
        if has_static:
            candidates.append("static")

        if strong_php:
            detected = "php"
        elif strong_python:
            detected = "python"
        elif strong_go:
            detected = "go"
        elif has_node:
            detected = "node"
        elif has_php:
            detected = "php"
        elif has_python:
            detected = "python"
        elif has_static:
            detected = "static"
        else:
            detected = "static"

        warnings = []
        runtime_candidates = [item for item in candidates if item != "static"]
        if len(set(runtime_candidates)) > 1:
            warnings.append("Multiple project types were detected. Please confirm the project type manually.")
        if not candidates:
            warnings.append("No clear runtime marker was found. Static website was selected as the default.")

        return {
            "detected_project_type": detected,
            "project_type_candidates": list(dict.fromkeys(candidates)),
            "suggested_config": self._suggest(detected),
            "warnings": warnings,
        }

    def _suggest(self, detected):
        root_name = os.path.basename(self.root.rstrip(os.sep)) or ""
        name = self.name_hint
        if root_name and root_name.lower() not in GENERIC_STAGING_NAMES:
            # 优先使用真实目录名（保留压缩包单目录解包的场景），
            # 仅当根目录是 source 等通用暂存目录名时回退到来源提供的名称
            name = root_name
        result = {"project_name": self._safe_name(name)}
        if detected == "node":
            package_path = self._find_file("package.json")
            package = self._read_json(package_path)
            scripts = package.get("scripts", {}) if isinstance(package, dict) else {}
            script = "start" if "start" in scripts else next(iter(scripts), "start")
            result.update({
                "package_manager": self._detect_package_manager(),
                "project_script": script,
                "start_command": "{} run {}".format(self._detect_package_manager(), script),
                "port": 3000,
            })
        elif detected == "python":
            requirement = self._find_file("requirements.txt") or self._find_file("pyproject.toml")
            env_port = self._read_env_port()
            server = self._suggest_python_server()
            result.update({
                "requirement_path": os.path.relpath(requirement, self.root).replace("\\", "/") if requirement else "",
                "run_method": "command",
                "start_command": self._suggest_python_command(env_port),
                "port": env_port or 8000,
                "run_file": server["run_file"],
                "call_app": server["call_app"],
                "xsgi": server["xsgi"],
                "framework": server["framework"],
            })
        elif detected == "go":
            project_exe = self._find_go_executable()
            if project_exe:
                # 已编译出可执行二进制：直接用二进制路径 + 相对执行命令
                start_command = "./{}".format(os.path.basename(project_exe))
            elif self._has_name("main.go"):
                # 仅源码：project_exe 指向真实存在的入口文件，命令用 go run
                project_exe = "main.go"
                start_command = "go run main.go"
            else:
                project_exe = ""
                start_command = ""
            result.update({
                # 项目常把监听端口写在 .env（如 PORT=3005），优先采用真实值
                "port": self._read_env_port() or 8080,
                "project_exe": project_exe,
                "start_command": start_command,
            })
        elif detected == "php":
            result.update({"php_version": "83"})
        return result

    @staticmethod
    def _safe_name(name):
        value = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in name)
        return value.strip("_")[:64] or "imported_project"

    def _find_file(self, name):
        name = name.lower()
        candidates = [(rel.count("/"), path) for rel, path, _ in self.files if rel.lower().endswith(name)]
        return min(candidates)[1] if candidates else ""

    @staticmethod
    def _read_json(path):
        if not path:
            return {}
        try:
            with open(path, "r", encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, ValueError, UnicodeError):
            return {}

    def _detect_package_manager(self):
        if self._has_name("pnpm-lock.yaml"):
            return "pnpm"
        if self._has_name("yarn.lock"):
            return "yarn"
        return "npm"

    def _suggest_python_command(self, env_port=0):
        if self._has_name("manage.py"):
            return "python manage.py runserver 0.0.0.0:{}".format(env_port or 8000)
        for candidate in ("app.py", "main.py", "server.py"):
            if self._has_name(candidate):
                return "python {}".format(candidate)
        return "python app.py"

    def _suggest_python_server(self):
        """推断 uwsgi/gunicorn 模式需要的入口文件 / 应用名 / 协议 / 框架。

        仅用于前端回显，后端仍以用户最终提交为准。
        框架优先从依赖文件判断（Django 的 wsgi.py 里看不到 Flask/FastAPI 的特征），
        再按框架选入口：Django 优先 wsgi.py；其余优先 app.py / main.py / server.py。
        """
        framework = self._detect_python_framework()

        if framework == "django":
            names = ("wsgi.py", "asgi.py", "app.py", "main.py", "server.py")
        else:
            names = ("app.py", "main.py", "server.py", "wsgi.py", "asgi.py")

        entry_rel = ""
        for name in names:
            candidates = sorted(
                (rel.count("/"), rel, path)
                for rel, path, _ in self.files
                if rel.lower().endswith("/" + name) or rel.lower() == name
            )
            if candidates:
                entry_rel = candidates[0][1]
                break

        call_app = "application" if framework == "django" else "app"
        xsgi = "wsgi"
        if framework in ("fastapi", "sanic"):
            xsgi = "asgi"

        content = self._read_text(os.path.join(self.root, entry_rel)) if entry_rel else ""
        if content:
            # 入口文件里声明的应用实例优先（xx = Flask(...) / FastAPI(...) / Sanic(...)）
            m = re.search(r"(?P<app>\w+)\s*=\s*(?:fastapi\.FastAPI|FastAPI)\s*\(", content)
            if m:
                framework, xsgi, call_app = "fastapi", "asgi", m.group("app")
            else:
                m = re.search(r"(?P<app>\w+)\s*=\s*(?:flask\.Flask|Flask)\s*\(", content)
                if m:
                    framework, xsgi, call_app = "flask", "wsgi", m.group("app")
                else:
                    m = re.search(r"(?P<app>\w+)\s*=\s*(?:sanic\.Sanic|Sanic)\s*\(", content)
                    if m:
                        framework, xsgi, call_app = "sanic", "asgi", m.group("app")
            # Django 以入口文件里的 get_wsgi_application / get_asgi_application 为准
            if re.search(r"get_asgi_application\s*\(", content):
                framework, xsgi, call_app = "django", "asgi", "application"
            elif re.search(r"get_wsgi_application\s*\(", content):
                framework, xsgi, call_app = "django", "wsgi", "application"

        return {
            "run_file": entry_rel,
            "call_app": call_app,
            "xsgi": xsgi,
            "framework": framework,
        }

    def _detect_python_framework(self):
        """按依赖文件 / manage.py 判断 Python 框架，判断不出返回 python。"""
        if self._has_name("manage.py"):
            return "django"
        requirement = self._find_file("requirements.txt") or self._find_file("pyproject.toml") or self._find_file("pipfile")
        text = self._read_text(requirement).lower() if requirement else ""
        if not text:
            return "python"
        for key, framework in (
            ("django", "django"),
            ("flask", "flask"),
            ("fastapi", "fastapi"),
            ("sanic", "sanic"),
            ("tornado", "tornado"),
            ("aiohttp", "aiohttp"),
        ):
            if re.search(r"\b" + key + r"\b", text):
                return framework
        return "python"

    def _read_text(self, path, limit=65536):
        if not path or not os.path.isfile(path):
            return ""
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as handle:
                return handle.read(limit)
        except OSError:
            return ""

    def _read_env_port(self):
        """从项目根目录的 .env 读取 PORT / SERVER_PORT，返回 int；读不到返回 0。

        项目通常把真实监听端口写在 .env（如 PORT=3005），默认值 8080/8000 只作兜底。
        支持 `KEY=value` / `export KEY=value` 与单双引号包裹，忽略注释行。
        """
        env_path = ""
        env_abs = ""
        for relative, absolute, _ in self.files:
            if relative.lower() == ".env" or relative.lower().endswith("/.env"):
                # 取最浅的那份（项目根的 .env 优先于子目录）
                if not env_path or relative.count("/") < env_path.count("/"):
                    env_path = relative
                    env_abs = absolute
        if not env_path:
            return 0
        try:
            with open(env_abs, "r", encoding="utf-8", errors="ignore") as handle:
                lines = handle.read().splitlines()
        except OSError:
            return 0
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if key.startswith("export "):
                key = key[len("export "):].strip()
            if key not in ("PORT", "SERVER_PORT"):
                continue
            value = value.strip().strip("'\"")
            try:
                port = int(value)
            except ValueError:
                continue
            if 1 <= port <= 65535:
                return port
        return 0

    def _find_go_executable(self):
        """查找带 Go buildinfo 的 ELF 可执行文件，返回相对路径；找不到返回空。

        go 项目压缩包可能同时带源码 main.go 和已交叉编译的 Linux 二进制（无扩展名），
        这里优先识别二进制，因为面板部署可直接运行、无需在服务器上装 go 工具链。
        """
        for relative, absolute, size in self.files:
            lower = relative.lower()
            if lower.endswith((
                ".go", ".mod", ".sum", ".sql", ".sql.gz", ".md", ".txt",
                ".json", ".env", ".yml", ".yaml", ".sh", ".py", ".gitignore",
            )) or re.search(r"\.so(?:\.\d+)*$", lower):
                continue
            if size < 1024:
                continue
            try:
                with open(absolute, "rb") as handle:
                    if handle.read(4) != b"\x7fELF":
                        continue
            except OSError:
                continue
            status, _ = parse_go_buildinfo(absolute)
            if status == "go":
                return relative
        return ""

    def _find_sql_files(self):
        result = []
        for relative, absolute, size in self.files:
            lower = relative.lower()
            if lower.endswith(".sql") or lower.endswith(".sql.gz"):
                result.append({
                    "id": "sql_{}".format(len(result) + 1),
                    "name": relative,
                    "path": absolute,
                    "size": size,
                })
            if len(result) >= 50:
                break
        return result

