# coding: utf-8
# -------------------------------------------------------------------
# aaPanel
# -------------------------------------------------------------------
# Copyright (c) 2015-2099 aaPanel(www.aapanel.com) All rights reserved.
# -------------------------------------------------------------------
# ------------------------------
# docker compose - 从 git 部署（部署流水线 / 启停 / 日志 / 回滚）
# ------------------------------
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid

if "/www/server/panel/class" not in sys.path:
    sys.path.insert(0, "/www/server/panel/class")

import public
from btdockerModelV2 import dk_public as dp
from mod.project.docker.compose_git.git_ops import ComposeGitOps
from mod.project.docker.compose_git.webhook_manage import ComposeGitWebhook


class ComposeGitDeploy(ComposeGitOps, ComposeGitWebhook):

    # 日志类命令的输出字节上限 与 read_log 的默认尾部上限一致
    LOG_OUTPUT_LIMIT = 512 * 1024

    # ------------------------------------------------------------ 命令
    def compose_bin(self):
        from btdockerModelV2.setupModel import main as setup
        ok, path = setup().check_docker_compose_service()
        return path if ok and path else "/usr/bin/docker-compose"

    def run_compose(self, args, cwd=None, timeout=1800, max_output=None):
        """
            执行 docker-compose 命令。返回 (returncode, stdout+stderr 文本)。
            不使用 shell=True，避免路径/项目名注入。

            max_output 不为 None 时限制收集的输出字节数：日志类命令（如 logs）
            的 --tail 只限制行数，单行超长或容器刷屏时仍可能读入巨量数据，
            这里超过上限即终止整个进程组，只返回已收集的部分。
        """
        command = [self.compose_bin()] + [str(item) for item in args]
        if timeout is not None and int(timeout) <= 0:
            raise ValueError(
                "Deployment job timeout exceeded before running: {}".format(
                    " ".join(command[-4:])))
        if max_output is None:
            return self._run_compose_collect(command, cwd, timeout)
        return self._run_compose_bounded(command, cwd, timeout, int(max_output))

    def _run_compose_collect(self, command, cwd, timeout):
        try:
            process = subprocess.run(
                command, cwd=cwd,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, timeout=timeout,
            )
            return process.returncode, process.stdout or ""
        except subprocess.TimeoutExpired:
            raise ValueError(
                "docker-compose command timed out after {} seconds: {}".format(
                    timeout, " ".join(command[-6:])))

    def _run_compose_bounded(self, command, cwd, timeout, limit):
        """
            有界执行：累计输出达到 limit 字节就 killpg 整个进程组。
            用独立进程组是为了连带杀掉 docker-compose 拉起的所有子进程，
            否则只 kill 主进程时，真正的日志生产者在管道上继续写。
        """
        limit = max(4096, limit)
        try:
            process = subprocess.Popen(
                command, cwd=cwd,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        except OSError as exc:
            raise ValueError("Failed to run docker-compose: {}".format(exc))
        chunks = []
        used = 0
        truncated = False
        timer = None
        timed_out = threading.Event()
        try:
            if timeout:
                def _on_timeout():
                    timed_out.set()
                    self._kill_process_group(process)
                timer = threading.Timer(float(timeout), _on_timeout)
                timer.daemon = True
                timer.start()
            while True:
                # read1 有数据就返回，不会等满 8192 字节，避免日志缓慢输出时
                # 主进程一直阻塞在 read 上（超时兜底由上面的 Timer 负责）
                reader = getattr(process.stdout, "read1", process.stdout.read)
                chunk = reader(8192)
                if not chunk:
                    break
                remaining = limit - used
                if len(chunk) > remaining:
                    chunks.append(chunk[:remaining])
                    used += max(0, remaining)
                    truncated = True
                    self._kill_process_group(process)
                    break
                chunks.append(chunk)
                used += len(chunk)
            try:
                process.wait(timeout=30)
            except Exception:
                # 输出已读完但进程组还未退出（可能被我们 kill 过），
                # 不在这里无限等待，下面按 truncated/超时分支处理
                self._kill_process_group(process)
        finally:
            if timer is not None:
                timer.cancel()
            try:
                if process.stdout and not process.stdout.closed:
                    process.stdout.close()
            except Exception:
                pass
            if truncated or timed_out.is_set():
                # 进程组已被终止，确保不留僵尸
                try:
                    process.wait(timeout=5)
                except Exception:
                    pass
        text = b"".join(chunks).decode("utf-8", "replace")
        if timed_out.is_set():
            raise ValueError(
                "docker-compose command timed out after {} seconds: {}".format(
                    timeout, " ".join(command[-6:])))
        if truncated:
            # 返回码已无意义 ，调用方按「输出被截断」处理
            return 0, "{}\n[output truncated after {} bytes]".format(text, limit)
        return process.returncode, text

    @staticmethod
    def _kill_process_group(process):
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except Exception:
            try:
                process.kill()
            except Exception:
                pass

    @staticmethod
    def tail_bytes(path, limit=512 * 1024):
        """
            只读文件尾部 limit 字节，返回 (文本, 文件大小, 是否截断)。
            部署日志会持续增长到几百 MB，整文件 readFile 后切片会让峰值内存
            等于文件大小，必须 stat + seek 直接读尾部。
        """
        limit = max(1024, int(limit))
        try:
            size = os.path.getsize(path)
        except OSError:
            return "", 0, False
        try:
            with open(path, "rb") as handle:
                if size > limit:
                    handle.seek(size - limit)
                    raw = handle.read(limit)
                else:
                    raw = handle.read()
        except OSError:
            return "", size, False
        text = raw.decode("utf-8", "replace")
        if size > limit:
            # 按字节截断后开头可能是半行，丢掉这半行；整份内容没有换行时
            # （例如单行超长的日志）保留原文，否则用户会看到空日志
            cut = text.find("\n")
            if cut != -1:
                text = text[cut + 1:]
        return text, size, size > limit

    # ------------------------------------------------------------ 日志
    @staticmethod
    def append_log(log_file, text):
        if not log_file:
            return
        if not str(text).endswith("\n"):
            text = "{}\n".format(text)
        try:
            public.writeFile(log_file, text, "a+")
        except Exception:
            pass

    def read_log(self, log_file, limit=512 * 1024):
        """只读日志尾部，返回 (文本, 文件大小, 是否截断)。"""
        if not log_file or not os.path.isfile(log_file):
            return "", 0, False
        return self.tail_bytes(log_file, limit)

    # ------------------------------------------------------------ 项目 / 绑定
    def project(self, project_id):
        self.ensure_tables()
        row = dp.sql("stacks").where("id=?", (int(project_id),)).find()
        return row if isinstance(row, dict) else None

    def require_binding(self, project_id):
        binding = self.get_binding(project_id)
        if not binding:
            raise ValueError("This Compose project is not linked to a Git repository")
        project = self.project(project_id)
        if not project:
            raise ValueError("The Compose project does not exist")
        return project, binding

    # ------------------------------------------------------------ 冻结配置
    def freeze_sources(self, project_key, repo_path, binding):
        """
            依据绑定的 compose_source / env_source 决定本次部署实际使用的
            compose 文件与环境文件路径：
            - git   : 使用本次检出的文件
            - panel : 面板托管内容落到仓库根目录的独立文件，Git 更新不覆盖；
                      放在根目录是为了让 compose 里的 build 上下文（如 build: .）
                      能正确解析到本次检出的源码。
        """
        repo_compose_relative = str(binding.get("compose_path") or "").strip()

        if binding.get("compose_source") in ("panel", "upload"):
            content = str(binding.get("panel_compose_content") or "")
            if not content.strip():
                raise ValueError("Panel-managed compose content is empty")
            compose_file = os.path.join(repo_path, "docker-compose.aapanel.yaml")
            public.writeFile(compose_file, content)
            env_path = os.path.join(repo_path, ".env")
            env_source = binding.get("env_source") or "git"
            env_relative = str(binding.get("env_path") or "").strip()
            if env_source in ("panel", "upload"):
                public.writeFile(env_path, str(binding.get("panel_env_content") or ""))
            elif env_source == "none":
                if os.path.isfile(env_path):
                    os.remove(env_path)
            elif env_relative:
                self._copy_env_from_path(env_path, repo_path, env_relative)
            else:
                self._write_env_from_git(env_path, repo_path, repo_compose_relative)
            return compose_file, repo_path

        if repo_compose_relative:
            compose_file = self.safe_relative_path(repo_compose_relative, repo_path)
        else:
            detected = self.detect_compose_file(repo_path)
            if not detected:
                raise ValueError(
                    "No compose file was found in the repository root. "
                    "Set the compose file path in the deployment configuration")
            compose_file = os.path.join(repo_path, detected)
        if not os.path.isfile(compose_file):
            raise ValueError(
                "The configured compose file does not exist: {}".format(
                    repo_compose_relative))

        # 环境文件固定与 compose 同目录的 .env（compose 默认行为）
        env_path = os.path.join(os.path.dirname(compose_file), ".env")
        env_source = binding.get("env_source") or "git"
        env_relative = str(binding.get("env_path") or "").strip()
        if env_source in ("panel", "upload"):
            if not os.path.isdir(os.path.dirname(env_path)):
                os.makedirs(os.path.dirname(env_path), mode=0o755, exist_ok=True)
            public.writeFile(env_path, str(binding.get("panel_env_content") or ""))
        elif env_source == "none":
            if os.path.isfile(env_path):
                os.remove(env_path)
        elif env_relative:
            # git / git_file 且指定了文件：复制成 compose 同目录的 .env
            self._copy_env_from_path(env_path, repo_path, env_relative)
        # 其余情况（env_source=git 且未指定 env_path）：保持检出内容原样
        return compose_file, os.path.dirname(compose_file)

    def _copy_env_from_path(self, env_path, repo_path, env_relative):
        """把仓库内指定路径的文件复制成交付目录的 .env。"""
        if not env_relative:
            raise ValueError("The env file path is required")
        source_env = self.safe_relative_path(env_relative, repo_path)
        if not os.path.isfile(source_env):
            raise ValueError(
                "The configured env file does not exist: {}".format(env_relative))
        if not os.path.isdir(os.path.dirname(env_path)):
            os.makedirs(os.path.dirname(env_path), mode=0o755, exist_ok=True)
        shutil.copy2(source_env, env_path)

    def _write_env_from_git(self, env_path, repo_path, compose_relative):
        relative = compose_relative or self.detect_compose_file(repo_path)
        if not relative:
            # 无 compose 文件时无从取 .env，保持目标目录原状
            return
        source_dir = os.path.dirname(
            self.safe_relative_path(relative, repo_path))
        source_env = os.path.join(source_dir, ".env")
        if os.path.isfile(source_env):
            shutil.copy2(source_env, env_path)
        elif os.path.isfile(env_path):
            os.remove(env_path)

    # ------------------------------------------------------------ 校验
    def check_compose(self, compose_file):
        """docker-compose config 校验；返回 (ok, 错误文本)。"""
        returncode, output = self.run_compose(
            ["-f", compose_file, "config"], timeout=120)
        if returncode != 0:
            return False, output.strip()
        return True, ""

    # ------------------------------------------------------------ 工作区切换
    def swap_workspace(self, project_key, new_repo_dir):
        """
            把新检出替换为正式工作区：旧的先改名，成功后删除；失败回滚。
            返回 (切换前的备份目录, 切换后的工作区路径)；失败时抛错且不留半成品。
        """
        self.ensure_workspace(project_key)
        target = self.repo_dir(project_key)
        backup = ""
        if os.path.exists(target):
            backup = "{}.bak_{}".format(target, uuid.uuid4().hex[:8])
            os.rename(target, backup)
        try:
            os.rename(new_repo_dir, target)
        except Exception:
            if backup and os.path.exists(backup):
                os.rename(backup, target)
            raise
        return backup, target

    @staticmethod
    def cleanup_backup(backup):
        if backup and os.path.exists(backup):
            shutil.rmtree(backup, ignore_errors=True)

    def restore_workspace(self, project_key, backup):
        target = self.repo_dir(project_key)
        if os.path.exists(target):
            shutil.rmtree(target, ignore_errors=True)
        if backup and os.path.exists(backup):
            os.rename(backup, target)

    # ------------------------------------------------------------ 核验容器
    def compose_services(self, compose_file, cwd=None):
        """读取 compose 声明的服务名集合；读不到时返回空集合（不阻断部署）。"""
        if not compose_file or not os.path.isfile(compose_file):
            return set()
        returncode, output = self.run_compose(
            ["-f", compose_file, "config", "--services"], cwd=cwd, timeout=120)
        if returncode != 0:
            return set()
        return {line.strip() for line in str(output or "").splitlines() if line.strip()}

    # ------------------------------------------------------------ 端口预检
    def run_docker(self, args, timeout=60):
        """执行 docker 命令（非 compose），返回 (returncode, stdout+stderr)。"""
        command = ["docker"] + [str(item) for item in args]
        try:
            process = subprocess.run(
                command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, timeout=timeout)
            return process.returncode, process.stdout or ""
        except Exception:
            return 1, ""

    def compose_host_ports(self, compose_file, cwd=None):
        """
            解析 compose 声明的 host 端口（`config` 会先解析 ${VAR} 再输出），
            返回 [{"service","host_ip","host_port","container_port"}]。
        """
        if not compose_file or not os.path.isfile(compose_file):
            return []
        returncode, output = self.run_compose(
            ["-f", compose_file, "config", "--format", "json"], cwd=cwd, timeout=120)
        if returncode != 0:
            return []
        data = self.json_loads(str(output or ""), None)
        if not isinstance(data, dict):
            return []
        ports = []
        for service, spec in (data.get("services") or {}).items():
            if not isinstance(spec, dict):
                continue
            for item in (spec.get("ports") or []):
                if isinstance(item, dict):
                    published = str(item.get("published") or "").strip()
                    if not published:
                        continue
                    ports.append({
                        "service": str(service),
                        "host_ip": str(item.get("host_ip") or "0.0.0.0"),
                        "host_port": published,
                        "container_port": str(item.get("target") or ""),
                    })
                elif isinstance(item, str) and ":" in item:
                    # 短语法："8080:80"（host:container）或 "127.0.0.1:8080:80"
                    segments = item.split(":")
                    if len(segments) == 2:
                        host_ip, host_port, container_port = "0.0.0.0", segments[0], segments[1]
                    elif len(segments) >= 3:
                        host_ip, host_port, container_port = (
                            segments[0] or "0.0.0.0", segments[1], segments[-1])
                    else:
                        continue
                    # 短语法里 "/tcp" 可能跟在末端
                    container_port = container_port.split("/")[0]
                    if host_port.isdigit():
                        ports.append({
                            "service": str(service),
                            "host_ip": host_ip,
                            "host_port": host_port,
                            "container_port": container_port,
                        })
        return ports

    def published_ports_of_other_projects(self, project_key):
        """
            列出其它项目的容器已占用的 host 端口：{port: "容器名(项目名)"}。
            本项目自己的容器不算冲突——`up` 会复用它们。
        """
        returncode, output = self.run_docker([
            "ps", "--format",
            '{{.Names}}\t{{.Ports}}\t{{.Label "com.docker.compose.project"}}',
        ])
        if returncode != 0:
            return {}
        occupied = {}
        for line in str(output or "").splitlines():
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            name, ports_text, owner = parts[0], parts[1], parts[2].strip()
            if owner and owner == str(project_key):
                continue
            for segment in ports_text.split(","):
                segment = segment.strip()
                if "->" not in segment:
                    continue
                left = segment.split("->")[0]
                if ":" not in left:
                    continue
                host_port = left.rsplit(":", 1)[-1].strip()
                if host_port.isdigit():
                    occupied[host_port] = "{}({})".format(name, owner or "-")
        return occupied

    def check_port_conflicts(self, project_key, compose_file, cwd=None):
        """
            构建前先查端口占用。命中就带容器名报错，避免 `up` 进入
            「启动失败 → restart:unless-stopped 立刻重试」的无限循环把 dockerd 打满。
            返回冲突列表（空表示无冲突）。
        """
        desired = self.compose_host_ports(compose_file, cwd=cwd)
        if not desired:
            return []
        occupied = self.published_ports_of_other_projects(project_key)
        conflicts = []
        for item in desired:
            holder = occupied.get(item["host_port"])
            if holder:
                conflicts.append({
                    "host_port": item["host_port"],
                    "service": item["service"],
                    "container": holder,
                })
        return conflicts

    def wait_containers(self, project_key, compose_file="", cwd=None,
                        timeout=180, interval=3):
        """
            核对容器状态：
              1. compose 里声明的每个服务都要有容器（防止 `up -d` 已返回、
                 依赖容器还在后台创建时被误判为成功）；
              2. 全部 running，且声明了健康检查的容器不为 unhealthy。
            `created` / `restarting` / `starting` 是「还在起来」的中间态，不算失败，继续等。
            带 `depends_on: condition: service_healthy` 的项目要等依赖健康后才启动，
            依赖的健康检查可能包含 start_period，因此默认给 180s。
            返回 (ok, 说明)。
        """
        expected = self.compose_services(compose_file, cwd=cwd)
        deadline = time.time() + max(10, int(timeout))
        last_error = ""
        while True:
            returncode, output = self.run_compose(
                ["-p", project_key, "ps", "-a", "--format", "json"], timeout=60)
            items = self._parse_ps(output)
            if returncode != 0 and not items:
                last_error = output.strip()[-600:]
            elif not items:
                last_error = "No containers were created for this Compose project"
            else:
                states = [str(item.get("State", "")).lower() for item in items]
                healths = [str(item.get("Health", "")).lower() for item in items]
                snapshot = self._container_snapshot(items)
                missing = sorted(expected - {
                    str(item.get("Service") or "") for item in items})
                if missing:
                    snapshot = "{} (not created yet: {})".format(
                        snapshot, ", ".join(missing))
                unhealthy = [
                    "{}({})".format(item.get("Service") or item.get("Name", ""), "unhealthy")
                    for item, health in zip(items, healths) if health == "unhealthy"]
                if unhealthy:
                    return False, "Containers reported an unhealthy status: {}".format(
                        ", ".join(unhealthy))
                # created / restarting / starting / 空 都视为「还在起来」
                pending = ("created", "restarting", "starting", "")
                if not missing and all(state == "running" for state in states):
                    if "starting" in healths and time.time() < deadline:
                        last_error = snapshot
                        time.sleep(interval)
                        continue
                    return True, ""
                last_error = snapshot
                if not missing and all(state in pending for state in states) \
                        and time.time() < deadline:
                    time.sleep(interval)
                    continue
            if time.time() >= deadline:
                return False, last_error or "Containers did not reach the running state"
            time.sleep(interval)

    @staticmethod
    def _container_snapshot(items):
        """把 ps 结果压成一行便于排错的说明：service=state[ health]"""
        parts = []
        for item in items:
            state = str(item.get("State", "") or "unknown").lower()
            health = str(item.get("Health", "") or "").strip().lower()
            name = item.get("Service") or item.get("Name") or "unknown"
            parts.append("{}({}{})".format(
                name, state, ", " + health if health else ""))
        return "Container states: {}".format(", ".join(parts))

    @staticmethod
    def _parse_ps(output):
        text = str(output or "").strip()
        if not text:
            return []
        if text.startswith("["):
            data = ComposeGitOps.json_loads(text, [])
            return data if isinstance(data, list) else []
        # 老版本 docker-compose 输出为逐行 JSON 对象
        items = []
        for line in text.splitlines():
            line = line.strip().rstrip(",")
            if not line:
                continue
            try:
                items.append(json.loads(line))
            except Exception:
                continue
        return items

    # ------------------------------------------------------------ 部署主流程
    def execute_deploy(self, project_id, deploy_id):
        """
            执行单条部署记录（由 worker 调用）。返回 dict 结果。
            失败时不更新 active 版本，旧容器继续运行。
        """
        project, binding = self.require_binding(project_id)
        project_key = str(binding.get("project_key") or "")
        record = self.get_deploy(deploy_id)
        if not record:
            raise ValueError("The deployment record does not exist")
        if int(record.get("status", 0) or 0) != 2:
            raise ValueError("The deployment record is not queued")

        branch = str(record.get("branch") or binding.get("branch") or "")
        commit_hash = str(record.get("commit_hash") or "").strip() if record.get(
            "operation_type") in ("git_commit", "rollback") else ""

        # 先抢项目锁：抢不到说明同项目已有 worker 在跑，本条保持排队状态，
        # 不能把记录标成失败（否则排队任务会丢失）。
        import fcntl
        lock_file = self.lock_path("aapanel_compose_git_{}.lock".format(int(project_id)))
        lock_handle = open(lock_file, "a+")
        try:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (IOError, OSError):
            lock_handle.close()
            raise ValueError(
                "A Docker Compose Git deployment for this project is already running")
        try:
            return self._execute_deploy_locked(
                project, binding, project_key, record, deploy_id,
                branch, commit_hash)
        finally:
            try:
                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
            finally:
                lock_handle.close()

    @staticmethod
    def _remaining_timeout(deadline, cap=None):
        """
            返回「距离 deadline 还剩多少秒」作为单条命令的超时上限。
            已超时返回 0，由调用方判断直接失败（不硬撑到命令自身超时）。
        """
        remaining = int(deadline - time.time())
        if cap is not None:
            remaining = min(remaining, int(cap))
        if remaining <= 0:
            return 0
        return remaining

    @staticmethod
    def _check_deadline(deadline, stage, job_timeout):
        """阶段边界检查：Job Timeout 已用完就在进入下一阶段前失败。"""
        if time.time() >= deadline:
            raise ValueError(
                "Deployment timed out after {} seconds (stage: {})".format(
                    job_timeout, stage))

    def _execute_deploy_locked(self, project, binding, project_key, record,
                               deploy_id, branch, commit_hash):
        project_id = int(record.get("project_id") or 0)
        started_at = time.time()
        log_file = str(record.get("log_path") or "") or self.log_path(
            project_key, deploy_id)
        self.update_deploy(
            deploy_id, started_at=started_at, log_path=log_file, stage="prepare")

        config = self.build_config({}, binding)
        config["branch"] = branch or config.get("branch", "")
        workspace = self.ensure_workspace(project_key)
        # 项目级「Job Timeout」git 操作本身有自己的上限，
        # 这里约束的是最耗时的构建/启动与健康核验：两步都用「剩余时间」作上限
        job_timeout = self.deploy_timeout_seconds(binding)
        job_deadline = started_at + job_timeout
        temp_root = ""
        backup = ""
        commit_info = {}
        stage = "prepare"
        lines = [
            "=============Compose Git Deployment START==============",
            "project: {}".format(project.get("name", "")),
            "project_key: {}".format(project_key),
            "trigger: {}".format(record.get("trigger_type", "")),
            "operation: {}".format(record.get("operation_type", "")),
            "branch: {}".format(branch),
            "timeout: {}s".format(job_timeout),
        ]
        self.append_log(log_file, "\n".join(lines))
        try:
            # 1. 克隆
            stage = "clone"
            self.update_deploy(deploy_id, stage=stage)
            self.append_log(log_file, "[INFO] Cloning branch: {}".format(branch))
            temp_root = os.path.join(workspace, "tmp_{}".format(uuid.uuid4().hex[:10]))
            os.makedirs(temp_root, mode=0o755, exist_ok=True)
            repo_path = self.clone_branch(config, branch, temp_root)
            full_commit, commit_info = self.resolve_and_checkout(
                repo_path, config, branch, commit_hash)
            self.update_deploy(
                deploy_id,
                commit_hash=commit_info.get("commit_hash", full_commit),
                commit_hash_short=commit_info.get("commit_hash_short", ""),
                commit_msg=commit_info.get("message", ""),
                author_name=commit_info.get("author_name", ""),
                committed_time=commit_info.get("committed_time", ""),
            )
            self.append_log(log_file, "[INFO] Checked out commit: {}".format(full_commit))

            # 2. 校验配置
            stage = "config"
            self.update_deploy(deploy_id, stage=stage)
            compose_file, work_dir = self.freeze_sources(
                project_key, repo_path, binding)
            ok, error = self.check_compose(compose_file)
            if not ok:
                raise ValueError(
                    "Compose configuration validation failed: {}".format(
                        self.redact(error, config)[-2000:]))
            self.append_log(log_file, "[INFO] Compose configuration validated")

            # 3. 切换工作区（容器数据卷不在此目录，不涉及数据丢失）
            stage = "switch"
            self.update_deploy(deploy_id, stage=stage)
            backup, work_repo = self.swap_workspace(project_key, repo_path)
            # 切换后重新解析实际文件路径（工作区已变为新路径，面板托管内容需重新落盘）
            compose_file, work_dir = self.freeze_sources(
                project_key, work_repo, binding)

            # 4. 构建 + 启动（源码构建：有 build 的服务构建，其余拉现成镜像）
            stage = "build"
            self.update_deploy(deploy_id, stage=stage)
            self._check_deadline(job_deadline, stage, job_timeout)
            # 端口预检
            conflicts = self.check_port_conflicts(
                project_key, compose_file, cwd=work_dir)
            if conflicts:
                detail = ", ".join(
                    "port {} ({}) is held by {}".format(
                        item["host_port"], item["service"], item["container"])
                    for item in conflicts)
                self.append_log(log_file, "[ERROR] Port conflict detected: {}".format(detail))
                raise ValueError("Port conflict detected: {}".format(detail))
            self.append_log(log_file, "[INFO] Building and starting services")
            returncode, output = self.run_compose(
                ["-p", project_key, "-f", compose_file,
                 "up", "-d", "--build", "--remove-orphans"],
                cwd=work_dir, timeout=self._remaining_timeout(job_deadline))
            self.append_log(log_file, self.redact(output, config))
            if returncode != 0:
                raise ValueError(
                    "docker-compose up failed: {}".format(
                        self.redact(output, config)[-2000:] or "exit {}".format(returncode)))

            # 5. 核验
            stage = "verify"
            self.update_deploy(deploy_id, stage=stage)
            self._check_deadline(job_deadline, stage, job_timeout)
            # nextjs 这类带 `depends_on: condition: service_healthy` 的项目，
            # 依赖容器 start_period 之后才开始启动，60s 往往不够，这里放宽到 180s；
            # 同时不能超过 Job Timeout 的剩余时间。
            ok, message = self.wait_containers(
                project_key, compose_file=compose_file, cwd=work_dir,
                timeout=self._remaining_timeout(job_deadline, cap=180))
            if not ok:
                raise ValueError("Deployment verification failed: {}".format(message))

            # 6. 成功
            self.cleanup_backup(backup)
            self._sync_project_path(project_id, compose_file)
            # 用这次检出的完整仓库预热浏览镜像：部署本来就有全部 blob，
            # 不预热的话之后每打开一个文件都要向远端补拉一次
            if self.prime_mirror_from_repo(
                    project_key, config, branch, self.repo_dir(project_key)):
                self.append_log(log_file, "[INFO] Browser cache primed from workspace")
            spent = round(time.time() - started_at, 2)
            self.append_log(log_file, "status: success")
            self.append_log(
                log_file, "=============Compose Git Deployment END================")
            self.update_deploy(
                deploy_id, status=1, stage="success", ended_at=time.time(),
                execut_time=spent, error_message="")
            self.activate_deploy(project_id, deploy_id)
            self.prune_deploys(
                project_id, binding.get("number_copies") or 5)
            dp.write_log("Compose project [{}] deployed from Git [{}] successfully!".format(
                project.get("name", ""), commit_info.get("commit_hash_short", "")))
            public.set_module_logs("docker", "compose_git_deploy", 1)
            return {
                "deploy_id": int(deploy_id),
                "project_id": int(project_id),
                "branch": branch,
                "commit_hash": commit_info.get("commit_hash", full_commit),
                "commit_hash_short": commit_info.get("commit_hash_short", ""),
                "operation_type": record.get("operation_type", ""),
                "status": 1,
                "execut_time": spent,
            }
        except Exception as exc:
            error_message = self.redact(str(exc), config)
            # 回滚工作区，保持上一次成功部署的代码
            if backup:
                try:
                    self.restore_workspace(project_key, backup)
                except Exception:
                    public.print_log(
                        "compose git restore workspace failed: {}".format(
                            public.get_error_info()))
            # 收敛重启循环：`restart: unless-stopped` 起不来会一直重试
            try:
                stopped = self.stop_looping_containers(project_key)
                if stopped:
                    self.append_log(
                        log_file,
                        "[WARN] stopped {} container(s) stuck in Restarting state".format(
                            stopped))
            except Exception:
                pass
            self.append_log(log_file, "[ERROR] stage={} {}".format(stage, error_message))
            self.append_log(
                log_file, "=============Compose Git Deployment END================")
            try:
                self.update_deploy(
                    deploy_id, status=0, stage=stage, ended_at=time.time(),
                    execut_time=round(time.time() - started_at, 2),
                    error_message=error_message[-4000:])
            except Exception:
                pass
            dp.write_log("Compose project [{}] Git deployment failed at [{}]!".format(
                project.get("name", ""), stage))
            raise ValueError(error_message)
        finally:
            if temp_root and os.path.exists(temp_root):
                shutil.rmtree(temp_root, ignore_errors=True)

    def stop_looping_containers(self, project_key):
        """
            部署失败后收尾：把本项目处于 Restarting 的容器停掉。
            `restart: unless-stopped` 的容器启动失败会无限重试，每次重试
            dockerd 都要重做网络编排，长时间跑会把 CPU 打满——必须收敛。
            返回被停止的容器数量。
        """
        try:
            returncode, output = self.run_compose(
                ["-p", project_key, "ps", "-a", "--format", "json"], timeout=60)
            if returncode != 0:
                return 0
            items = self._parse_ps(output)
            looping = [item for item in items
                       if str(item.get("State") or "").lower() == "restarting"]
            if not looping:
                return 0
            self.run_compose(["-p", project_key, "stop"], timeout=300)
            return len(looping)
        except Exception:
            public.print_log("compose git stop looping containers failed: {}".format(
                public.get_error_info()))
            return 0

    def _sync_project_path(self, project_id, compose_file):
        """把 stacks.path 指向当前生效的 compose 文件，供现有列表/启停复用。"""
        try:
            dp.sql("stacks").where("id=?", (int(project_id),)).update(
                {"path": compose_file})
        except Exception:
            public.print_log(
                "compose git sync project path failed: {}".format(
                    public.get_error_info()))

    # ------------------------------------------------------------ 队列
    def resolve_hook_binding(self, project_key):
        """webhook 回调：仅信任 project_key，须命中绑定且已开启自动部署。"""
        return self.resolve_by_project_key(project_key)

    def enqueue(self, project_id, trigger, operation_type, branch,
                commit_hash="", rollback_from_id=0):
        """
            写入排队记录并拉起 worker（HTTP 立即返回）。
        """
        project, binding = self.require_binding(project_id)
        project_key = str(binding.get("project_key") or "")
        # 先回收卡死的 queued 记录
        try:
            self.reclaim_stale_queued(project_id, binding)
        except Exception:
            public.print_log("compose git reclaim stale queued failed: {}".format(
                public.get_error_info()))
        #   reject       —— 有任务在跑就拒绝（默认，与原行为一致）
        #   queue_latest —— 允许入队，但同项目只构建最新一次：已在排队且尚未
        #                   开始的旧记录直接标记为跳过，避免连推多次时重复构建
        if self.concurrency_policy_of(binding) == "queue_latest":
            self.supersede_queued_deploys(project_id)
        elif self.running_deploy(project_id):
            raise ValueError(
                "A deployment task for this Compose project is already running")
        os.makedirs(self.log_dir(), mode=0o755, exist_ok=True)
        temp_log = os.path.join(
            self.log_dir(), "{}_{}_pending.log".format(
                project_key, public.GetRandomString(8).lower()))
        deploy_id = self.add_deploy(
            project_id=project_id,
            trigger=trigger,
            operation_type=operation_type,
            branch=branch,
            commit_hash=commit_hash,
            rollback_from_id=rollback_from_id,
            status=2,
            stage="queued",
            log_path=temp_log,
        )
        self.start_worker(project_id, deploy_id)
        return {
            "deploy_id": deploy_id,
            "project_id": int(project_id),
            "stage": "queued",
            "status": 2,
            "log_path": temp_log,
        }

    def start_worker(self, project_id, deploy_id):
        """
            拉起后台 worker，并把进程号记回记录里。

            只 nohup + & 是无法知道失败原因的：脚本路径错、权限不足、
            解释器缺失都会让进程立刻退出，而记录仍停在 queued。
            这里拿到 pid 后记进记录，后续扫描就能区分「还在跑」和「已经死了」。
        """
        python_bin = "/www/server/panel/pyenv/bin/python"
        if not os.path.exists(python_bin):
            python_bin = "python3"
        script = "{}/script/docker_compose_git_task.py".format(public.get_panel_path())
        command = (
            "nohup {} {} --project-id {} --deploy-id {} > /dev/null 2>&1 & "
            "echo $!".format(
                python_bin, script, int(project_id), int(deploy_id)))
        try:
            output, _ = public.ExecShell(command)
        except Exception:
            output = ""
        pid = 0
        for token in str(output or "").split():
            if token.isdigit():
                pid = int(token)
                break
        if pid:
            try:
                self.update_deploy(deploy_id, worker_pid=pid)
            except Exception:
                public.print_log("compose git record worker pid failed: {}".format(
                    public.get_error_info()))
        return pid

    def execute_pending(self, project_id):
        """
            worker 主循环：按项目串行消费排队记录，直到没有排队任务。
            遇到「已有部署在跑」时直接退出，交给持锁的 worker 继续消费。
        """
        results = []
        for _ in range(50):
            record = self.next_queued_deploy(project_id)
            if not record:
                break
            deploy_id = int(record.get("id"))
            try:
                results.append(self.execute_deploy(project_id, deploy_id))
            except Exception as exc:
                message = str(exc)
                results.append({
                    "deploy_id": deploy_id, "status": 0, "error": message})
                if "already running" in message:
                    break
        return results

    # ------------------------------------------------------------ 启停 / 日志
    def set_status(self, project_id, action):
        project, binding = self.require_binding(project_id)
        project_key = str(binding.get("project_key") or "")
        compose_file = str(project.get("path") or "")
        if not compose_file or not os.path.isfile(compose_file):
            compose_file = os.path.join(
                self.repo_dir(project_key),
                str(binding.get("compose_path") or "").strip() or
                (self.detect_compose_file(self.repo_dir(project_key)) or "docker-compose.yaml"))
        if action not in ("start", "stop", "restart", "down"):
            raise ValueError("Unsupported Compose project action")
        args = ["-p", project_key, "-f", compose_file]
        if action == "down":
            args.extend(["down", "--remove-orphans"])
        else:
            args.append(action)
        returncode, output = self.run_compose(
            args, cwd=os.path.dirname(compose_file), timeout=600)
        if returncode != 0:
            raise ValueError(
                "docker-compose {} failed: {}".format(
                    action, str(output).strip()[-1000:]))
        dp.write_log("Compose project [{}] {} succeeded".format(
            project.get("name", ""), action))
        return {"status": 1, "action": action}

    def _compose_name_for_path(self, path):
        """
            按 compose 文件路径反查真实 project name。

            容器里的 label 是创建时的 project（如 md5 值），而 `-f file` 会让
            compose 按目录名重新推导，两者经常不一致——只带 `-f` 会查不到容器。
            这里照抄 composeMod.set_path 的做法：`ls -a --format json` 后按
            ConfigFiles 比对。ConfigFiles 可能是逗号拼接的多文件，需逐段比较。
        """
        try:
            returncode, output = self.run_compose(
                ["ls", "-a", "--format", "json"], timeout=60)
        except Exception:
            return ""
        if returncode != 0:
            return ""
        items = self.json_loads(str(output).strip(), [])
        if not isinstance(items, list):
            return ""
        target = str(path or "").strip()
        for item in items:
            if not isinstance(item, dict):
                continue
            config_files = str(item.get("ConfigFiles") or "")
            parts = [seg.strip() for seg in config_files.split(",") if seg.strip()]
            if target and target in parts:
                return str(item.get("Name") or "")
        return ""

    def _ps_target(self, project_id):
        """
            解析 ps/logs 的目标：
              1. 已关联 Git 的项目 -> `-p <project_key>` 精确命中容器；
              2. 本地项目 -> 先按 compose 文件反查真实 project name，命中就带 `-p`；
                 反查不到才退回 `-f`（与 compose 自身的推导行为一致）。
            返回 (args 前缀, cwd)。
        """
        project = self.project(project_id)
        if not project:
            raise ValueError("The Compose project does not exist")
        binding = self.get_binding(project_id)
        if binding:
            return ["-p", str(binding.get("project_key") or "")], None
        path = str(project.get("path") or "").strip()
        if not path:
            raise ValueError("The Compose file does not exist")
        compose_name = self._compose_name_for_path(path)
        if compose_name:
            return ["-p", compose_name], os.path.dirname(path)
        if not os.path.isfile(path):
            raise ValueError("The Compose file does not exist")
        return ["-f", path], os.path.dirname(path)

    def project_ps(self, project_id):
        prefix, cwd = self._ps_target(project_id)
        returncode, output = self.run_compose(
            prefix + ["ps", "-a", "--format", "json"], cwd=cwd, timeout=60)
        if returncode != 0:
            raise ValueError("Failed to read container status")
        return self._parse_ps(output)

    def project_logs(self, project_id, tail=200):
        prefix, cwd = self._ps_target(project_id)
        try:
            tail = int(tail)
        except Exception:
            tail = 200
        tail = max(10, min(2000, tail))
        # 限制收集字节数：--tail 只管行数，容器刷屏单行仍可能极大
        returncode, output = self.run_compose(
            prefix + ["logs", "--tail", str(tail)], cwd=cwd, timeout=120,
            max_output=self.LOG_OUTPUT_LIMIT)
        if returncode != 0:
            raise ValueError("Failed to read container logs")
        return output

    # ------------------------------------------------------------ 回滚
    def rollback_to(self, project_id, deploy_id):
        record = self.get_deploy(deploy_id)
        if not record:
            raise ValueError("The deployment record does not exist")
        if int(record.get("project_id", 0) or 0) != int(project_id):
            raise ValueError("The deployment record does not belong to this project")
        commit_hash = str(record.get("commit_hash") or "").strip()
        branch = str(record.get("branch") or "").strip()
        if not commit_hash or not branch:
            raise ValueError("No commit record found for rollback")
        return self.enqueue(
            project_id, "rollback", "rollback", branch,
            commit_hash=commit_hash, rollback_from_id=int(record.get("id")),
        )

    # ------------------------------------------------------------ 记录输出
    def record_view(self, record):
        if not record:
            return None
        started = float(record.get("started_at") or 0)
        return {
            "id": int(record.get("id") or 0),
            "project_id": int(record.get("project_id") or 0),
            "trigger": record.get("trigger_type", ""),
            "operation_type": record.get("operation_type", ""),
            "branch": record.get("branch", ""),
            "commit_hash": record.get("commit_hash", ""),
            "commit_hash_short": record.get("commit_hash_short", ""),
            "msg": record.get("commit_msg", ""),
            "author_name": record.get("author_name", ""),
            "committed_time": record.get("committed_time", ""),
            "status": int(record.get("status", 0) or 0),
            "stage": record.get("stage", ""),
            "active": int(record.get("active", 0) or 0),
            "rollback_from_id": int(record.get("rollback_from_id", 0) or 0),
            "error_message": record.get("error_message", ""),
            "execut_time": record.get("execut_time", 0),
            "deployment_time": time.strftime(
                "%Y-%m-%d %H:%M:%S", time.localtime(started)) if started else "",
            "log_path": record.get("log_path", ""),
        }
