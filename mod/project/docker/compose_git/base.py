# coding: utf-8
# -------------------------------------------------------------------
# aaPanel
# -------------------------------------------------------------------
# Copyright (c) 2015-2099 aaPanel(www.aapanel.com) All rights reserved.
# -------------------------------------------------------------------
# ------------------------------
# docker compose - 从 git 部署（基础层：路径 / 建表 / 数据访问 / 项目锁）
# ------------------------------
import json
import os
import shutil
import sys
import time

if "/www/server/panel/class" not in sys.path:
    sys.path.insert(0, "/www/server/panel/class")

import public
from btdockerModelV2 import dk_public as dp

# 工作区：与 /www/dk_project 下 app、runtime 保持一致，业务数据不混入面板目录
WORKSPACE_ROOT = "/www/dk_project/compose_git"
# 提交列表/详情查询用的裸仓库缓存
CACHE_ROOT = "/www/dk_project/compose_git_cache"
# 部署日志与任务元数据
TASK_ROOT = "{}/data/docker_compose_git".format(public.get_panel_path())

COMPOSE_FILE_NAMES = (
    "compose.yaml",
    "compose.yml",
    "docker-compose.yaml",
    "docker-compose.yml",
)

DEFAULT_IGNORE_PATHS = ["/.env"]

BINDING_TABLE = "dk_compose_git"
DEPLOY_TABLE = "dk_compose_git_deploy"

# 部署任务超时（分钟）与并发策略
DEFAULT_DEPLOY_TIMEOUT = 15
DEPLOY_TIMEOUT_MIN = 1
DEPLOY_TIMEOUT_MAX = 120
DEFAULT_CONCURRENCY_POLICY = "reject"
CONCURRENCY_POLICIES = ("reject", "queue_latest")

BINDING_SQL = """CREATE TABLE IF NOT EXISTS `dk_compose_git` (
  `id` INTEGER PRIMARY KEY AUTOINCREMENT,
  `project_id` INTEGER UNIQUE,
  `project_key` TEXT,
  `repo` TEXT,
  `branch` TEXT,
  `auth_type` TEXT,
  `key_path` TEXT,
  `username` TEXT,
  `token_cipher` TEXT,
  `compose_path` TEXT,
  `compose_source` TEXT DEFAULT 'git',
  `panel_compose_content` TEXT DEFAULT '',
  `panel_env_content` TEXT DEFAULT '',
  `env_source` TEXT DEFAULT 'git',
  `ignore_paths` TEXT DEFAULT '["/.env"]',
  `env_path` TEXT DEFAULT '',
  `auto_deploy` INTEGER DEFAULT 0,
  `hook_access_key` TEXT,
  `number_copies` INTEGER DEFAULT 5,
  `active_deploy_id` INTEGER DEFAULT 0,
  `deploy_timeout` INTEGER DEFAULT 15,
  `concurrency_policy` TEXT DEFAULT 'reject',
  `created_at` TEXT,
  `updated_at` TEXT
)"""


BINDING_MIGRATIONS = (
    ("deploy_timeout",
     "ALTER TABLE `dk_compose_git` ADD COLUMN `deploy_timeout` INTEGER DEFAULT 15"),
    ("concurrency_policy",
     "ALTER TABLE `dk_compose_git` ADD COLUMN `concurrency_policy` TEXT DEFAULT 'reject'"),
    ("env_path",
     "ALTER TABLE `dk_compose_git` ADD COLUMN `env_path` TEXT DEFAULT ''"),
)

DEPLOY_SQL = """CREATE TABLE IF NOT EXISTS `dk_compose_git_deploy` (
  `id` INTEGER PRIMARY KEY AUTOINCREMENT,
  `project_id` INTEGER,
  `trigger_type` TEXT,
  `operation_type` TEXT,
  `branch` TEXT,
  `commit_hash` TEXT,
  `commit_hash_short` TEXT,
  `commit_msg` TEXT,
  `author_name` TEXT,
  `committed_time` TEXT,
  `status` INTEGER DEFAULT 2,
  `stage` TEXT,
  `log_path` TEXT,
  `started_at` REAL DEFAULT 0,
  `queued_at` REAL DEFAULT 0,
  `worker_pid` INTEGER DEFAULT 0,
  `ended_at` REAL DEFAULT 0,
  `execut_time` REAL DEFAULT 0,
  `error_message` TEXT DEFAULT '',
  `rollback_from_id` INTEGER DEFAULT 0,
  `active` INTEGER DEFAULT 0
)"""

# 部署表补列
DEPLOY_MIGRATIONS = (
    ("queued_at",
     "ALTER TABLE `dk_compose_git_deploy` ADD COLUMN `queued_at` REAL DEFAULT 0"),
    ("worker_pid",
     "ALTER TABLE `dk_compose_git_deploy` ADD COLUMN `worker_pid` INTEGER DEFAULT 0"),
)

# 更新绑定表时需要允许写入的字段（防止外部参数写到意外列）
BINDING_WRITABLE = (
    "project_key", "repo", "branch", "auth_type", "key_path", "username",
    "token_cipher", "compose_path", "compose_source", "panel_compose_content",
    "panel_env_content", "env_source", "env_path", "ignore_paths", "auto_deploy",
    "hook_access_key", "number_copies", "active_deploy_id",
    "deploy_timeout", "concurrency_policy",
)


def now_str():
    return time.strftime("%Y-%m-%d %H:%M:%S")


class ComposeGitBase(object):

    def __init__(self):
        self.workspace_root = WORKSPACE_ROOT
        self.cache_root = CACHE_ROOT
        self.task_root = TASK_ROOT
        self._tables_ready = False
        # 由 ComposeGitWebhook.ensure_hook 写入，供上层拼可读错误信息
        self.hook_error = ""

    # ---------------------------------------------------------------- 路径
    def project_key(self, project_name):
        """与现有 compose 创建流程保持一致的项目名：md5(xsssec(name))。"""
        return public.md5(public.xsssec(str(project_name)))

    def workspace_dir(self, project_key):
        return os.path.join(self.workspace_root, project_key)

    def repo_dir(self, project_key):
        return os.path.join(self.workspace_dir(project_key), "repository")

    def cache_dir(self, project_key, branch):
        """
            裸仓库缓存目录：{CACHE_ROOT}/<project_key>/<md5(branch)>.git

            用 md5 而不是 branch.replace("/", "__")：后者会让 `feature/x` 与
            `feature__x` 落到同一个目录，两个分支互相覆盖 ref 与对象。
            分支名与仓库地址写在 mirror 内的 .aapanel_origin 标记里，
            用于识别「地址已变但缓存没换」，排查时也不必从目录名反推。
        """
        branch_key = public.md5(str(branch or ""))
        return os.path.join(self.cache_root, project_key, "{}.git".format(branch_key))

    def mirror_meta_path(self, mirror):
        """mirror 的来源标记：仓库地址与分支，用于识别「地址已变但缓存没换」。"""
        return os.path.join(mirror, ".aapanel_origin")

    @staticmethod
    def normalize_repo(repo):
        """仓库地址比较口径：去空白、去尾部斜杠。大小写与 .git 后缀保持原样。"""
        return str(repo or "").strip().rstrip("/")

    def log_dir(self):
        return os.path.join(self.task_root, "logs")

    def tree_cache_dir(self):
        """仓库目录列表的缓存目录（文件内容不缓存）。"""
        return os.path.join(self.task_root, "tree_cache")

    def tree_cache_project_dir(self, cache_key):
        """按缓存键分目录，项目删除/换仓库时可以整目录回收。"""
        safe = "".join(
            ch if (ch.isalnum() or ch in "._-") else "_"
            for ch in str(cache_key or "")) or "default"
        return os.path.join(self.tree_cache_dir(), safe)

    def reset_project_cache(self, project_key):
        """
            清掉某个项目的仓库缓存与目录缓存。
            修改仓库地址、解绑 Git 时调用：不清的话后续会继续读旧仓库内容。
            只清缓存，不动工作区（工作区里是已部署的代码）。
        """
        if not project_key:
            return
        self.remove_tree(os.path.join(self.cache_root, project_key))
        self.remove_tree(self.tree_cache_project_dir(project_key))
        job_dir = os.path.join(self.task_root, "cache_jobs")
        try:
            if os.path.isdir(job_dir):
                for name in os.listdir(job_dir):
                    if not name.endswith(".json"):
                        continue
                    job_file = os.path.join(job_dir, name)
                    content = public.readFile(job_file) or ""
                    if '"project_key": "{}"'.format(project_key) not in content:
                        continue
                    os.remove(job_file)
                    # 占位标记必须一起删：留着会让后续刷新在超时前一直认为
                    # 「已有缓存任务在跑」，白白等 15 分钟
                    marker = "{}.running".format(job_file[:-5])
                    if os.path.isfile(marker):
                        os.remove(marker)
        except Exception:
            pass

    # ------------------------------------------------------------ 缓存回收
    CACHE_RETENTION_DAYS = 7

    def cleanup_stale_cache(self, retention_days=None):
        """
            回收过期缓存。只在后台任务里调用，不走 web 请求路径：
            - tree_cache 根目录下的旧版平铺 JSON（新版本按项目分目录，已无人读取）
            - 超过保留期的按项目 tree_cache 目录
            - 旧版按分支名命名的 mirror 目录（新版本用 md5(branch)）
            - 超过保留期、且已无对应占位的 job 文件
        """
        days = self.CACHE_RETENTION_DAYS if retention_days is None else int(retention_days)
        expire = time.time() - max(1, days) * 86400
        tree_root = self.tree_cache_dir()
        try:
            if os.path.isdir(tree_root):
                for name in os.listdir(tree_root):
                    path = os.path.join(tree_root, name)
                    # 旧版平铺文件：新版本不会再写，直接按过期时间回收
                    if os.path.isfile(path) and name.endswith(".json"):
                        if os.path.getmtime(path) < expire:
                            os.remove(path)
                    elif os.path.isdir(path):
                        newest = self._newest_mtime(path)
                        if newest and newest < expire:
                            self.remove_tree(path)
        except Exception:
            pass

        try:
            if os.path.isdir(self.cache_root):
                for project_key in os.listdir(self.cache_root):
                    project_dir = os.path.join(self.cache_root, project_key)
                    if not os.path.isdir(project_dir):
                        continue
                    for name in os.listdir(project_dir):
                        path = os.path.join(project_dir, name)
                        if not name.endswith(".git") or not os.path.isdir(path):
                            continue
                        # 新版本固定为 <32 位 md5>.git；其它名字是旧版遗留，已无读路径
                        stem = name[:-4]
                        legacy = (len(stem) != 32 or
                                  any(ch not in "0123456789abcdef" for ch in stem))
                        if legacy or self._newest_mtime(path) < expire:
                            self.remove_tree(path)
        except Exception:
            pass

        job_dir = os.path.join(self.task_root, "cache_jobs")
        try:
            if os.path.isdir(job_dir):
                for name in os.listdir(job_dir):
                    if not name.endswith(".json"):
                        continue
                    job_file = os.path.join(job_dir, name)
                    if os.path.getmtime(job_file) >= expire:
                        continue
                    marker = "{}.running".format(job_file[:-5])
                    # 有占位说明可能还有进程在跑，留给下一次回收
                    if os.path.isfile(marker):
                        continue
                    os.remove(job_file)
        except Exception:
            pass

    @staticmethod
    def _newest_mtime(path):
        """目录内最新一次修改时间；空目录返回 0（视为最旧，可回收）。"""
        newest = 0.0
        try:
            for root, _dirs, files in os.walk(path):
                for name in files:
                    try:
                        newest = max(newest, os.path.getmtime(os.path.join(root, name)))
                    except OSError:
                        continue
        except OSError:
            return 0.0
        return newest

    def log_path(self, project_key, deploy_id):
        os.makedirs(self.log_dir(), mode=0o755, exist_ok=True)
        return os.path.join(
            self.log_dir(),
            "{}_{}_{}.log".format(project_key, deploy_id, public.GetRandomString(8).lower()),
        )

    def lock_path(self, name):
        """项目锁/缓存锁目录：优先 /tmp，缺失时退回任务目录（不影响 Linux 行为）。"""
        base = "/tmp"
        if not os.path.isdir(base):
            base = self.task_root
            os.makedirs(base, mode=0o755, exist_ok=True)
        return os.path.join(base, name)

    def ensure_workspace(self, project_key):
        path = self.workspace_dir(project_key)
        if not os.path.exists(path):
            os.makedirs(path, mode=0o755, exist_ok=True)
        return path

    # ------------------------------------------------------------ 建表
    def ensure_tables(self):
        """
            惰性建表：与 containerModel.check_remark_table 的做法一致，
            不改 config/databases.json，避免影响其它模块的表初始化。
            同一实例只检查一次，避免每次取数据都多两次查询。
        """
        if self._tables_ready:
            return True
        try:
            if not dp.sql("sqlite_master").where(
                    "type=? AND name=?", ("table", BINDING_TABLE)).count():
                dp.sql(BINDING_TABLE).execute(BINDING_SQL, ())
            if not dp.sql("sqlite_master").where(
                    "type=? AND name=?", ("table", DEPLOY_TABLE)).count():
                dp.sql(DEPLOY_TABLE).execute(DEPLOY_SQL, ())
            self._migrate_binding_table()
            self._tables_ready = True
            return True
        except Exception:
            public.print_log("compose git ensure_tables failed: {}".format(public.get_error_info()))
            return False

    def _migrate_binding_table(self):
        """
            老库补列。CREATE TABLE IF NOT EXISTS 对已存在的表是空操作，
            升级面板后旧表不会自动带上新字段，必须逐列检查再 ALTER。
        """
        self._migrate_table(BINDING_TABLE, BINDING_MIGRATIONS)
        self._migrate_table(DEPLOY_TABLE, DEPLOY_MIGRATIONS)

    def _migrate_table(self, table, migrations):
        try:
            columns = dp.sql(table).query(
                "PRAGMA table_info(`{}`)".format(table), ())
        except Exception:
            return
        if not isinstance(columns, list):
            return
        existing = set()
        for column in columns:
            if isinstance(column, (list, tuple)) and len(column) > 1:
                existing.add(str(column[1]))
            elif isinstance(column, dict):
                existing.add(str(column.get("name") or ""))
        for name, statement in migrations:
            if name in existing:
                continue
            try:
                dp.sql(table).execute(statement, ())
            except Exception:
                public.print_log("compose git migration [{}] failed: {}".format(
                    name, public.get_error_info()))

    # ------------------------------------------------------------ 绑定 CRUD
    def get_binding(self, project_id):
        self.ensure_tables()
        try:
            row = dp.sql(BINDING_TABLE).where(
                "project_id=?", (int(project_id),)).find()
        except Exception:
            return None
        return row if isinstance(row, dict) else None

    def get_binding_by_project_key(self, project_key):
        self.ensure_tables()
        try:
            row = dp.sql(BINDING_TABLE).where(
                "project_key=?", (str(project_key or ""),)).find()
        except Exception:
            return None
        return row if isinstance(row, dict) else None

    def get_binding_by_hook(self, access_key):
        self.ensure_tables()
        try:
            row = dp.sql(BINDING_TABLE).where(
                "hook_access_key=?", (str(access_key or ""),)).find()
        except Exception:
            return None
        return row if isinstance(row, dict) else None

    def upsert_binding(self, project_id, data):
        self.ensure_tables()
        payload = {}
        for key in BINDING_WRITABLE:
            if key in data and data[key] is not None:
                payload[key] = data[key]
        payload["updated_at"] = now_str()
        row = self.get_binding(project_id)
        if row:
            dp.sql(BINDING_TABLE).where(
                "project_id=?", (int(project_id),)).update(payload)
            return int(row.get("id") or 0)
        payload["project_id"] = int(project_id)
        payload.setdefault("created_at", now_str())
        return dp.sql(BINDING_TABLE).insert(payload)

    def delete_binding(self, project_id):
        self.ensure_tables()
        try:
            dp.sql(BINDING_TABLE).where(
                "project_id=?", (int(project_id),)).delete()
        except Exception:
            public.print_log("compose git delete_binding failed: {}".format(
                public.get_error_info()))

    def purge_binding(self, binding, remove_workspace=True):
        """
            彻底清掉一条绑定：插件 hook、部署记录、绑定行、工作区与裸仓库缓存。
            删除项目 / 清理项目 / 回收孤儿绑定都走这里，保证只有一份清理逻辑。
            任何一步失败只记日志，不中断调用方。
        """
        if not binding:
            return False
        try:
            project_id = int(binding.get("project_id") or 0)
        except (TypeError, ValueError):
            project_id = 0
        project_key = str(binding.get("project_key") or "")
        # hook 先删：否则绑定删掉后旧 URL 仍能触发部署
        try:
            from mod.project.docker.compose_git.webhook_manage import ComposeGitWebhook
            ComposeGitWebhook().remove_hook(project_key)
        except Exception:
            public.print_log("compose git remove hook failed: {}".format(
                public.get_error_info()))
        if project_id:
            self.delete_deploy_records(project_id)
            self.delete_binding(project_id)
        if remove_workspace and project_key:
            self.remove_tree(self.workspace_dir(project_key))
            # 仓库缓存与目录缓存也一并清掉：否则解绑后同名项目重建会读到旧仓库
            self.reset_project_cache(project_key)
        return True

    def delete_deploy_records(self, project_id):
        self.ensure_tables()
        try:
            dp.sql(DEPLOY_TABLE).where(
                "project_id=?", (int(project_id),)).delete()
        except Exception:
            pass

    # ------------------------------------------------------------ 记录 CRUD
    def add_deploy(self, project_id, trigger, operation_type, branch,
                   commit_hash="", rollback_from_id=0, status=2, stage="queued",
                   log_path="", commit_info=None):
        self.ensure_tables()
        commit_info = dict(commit_info or {})
        return dp.sql(DEPLOY_TABLE).insert({
            "project_id": int(project_id),
            "trigger_type": trigger,
            "operation_type": operation_type,
            "branch": str(branch or ""),
            "commit_hash": commit_info.get("commit_hash", commit_hash or ""),
            "commit_hash_short": commit_info.get("commit_hash_short", ""),
            "commit_msg": commit_info.get("message", ""),
            "author_name": commit_info.get("author_name", ""),
            "committed_time": commit_info.get("committed_time", ""),
            "status": int(status),
            "stage": stage,
            "log_path": log_path,
            # 入队时间：用于识别「worker 没起来」而永久停在 queued 的记录
            "queued_at": time.time() if int(status) == 2 and stage == "queued" else 0,
            "rollback_from_id": int(rollback_from_id or 0),
            "active": 0,
        })

    def get_deploy(self, deploy_id):
        self.ensure_tables()
        try:
            row = dp.sql(DEPLOY_TABLE).where(
                "id=?", (int(deploy_id),)).find()
        except Exception:
            return None
        return row if isinstance(row, dict) else None

    def update_deploy(self, deploy_id, **fields):
        self.ensure_tables()
        if not fields:
            return 0
        return dp.sql(DEPLOY_TABLE).where(
            "id=?", (int(deploy_id),)).update(fields)

    def list_deploys(self, project_id, limit=20, offset=0):
        self.ensure_tables()
        try:
            rows = dp.sql(DEPLOY_TABLE).where(
                "project_id=?", (int(project_id),)).order(
                "id DESC").limit(int(limit), int(offset)).select()
        except Exception:
            return []
        return [row for row in (rows or []) if isinstance(row, dict)]

    def count_deploys(self, project_id):
        self.ensure_tables()
        try:
            return int(dp.sql(DEPLOY_TABLE).where(
                "project_id=?", (int(project_id),)).count() or 0)
        except Exception:
            return 0

    def next_queued_deploy(self, project_id):
        self.ensure_tables()
        try:
            rows = dp.sql(DEPLOY_TABLE).where(
                "project_id=? AND status=?", (int(project_id), 2)).order(
                "id ASC").limit(1).select()
        except Exception:
            return None
        rows = [row for row in (rows or []) if isinstance(row, dict)]
        return rows[0] if rows else None

    # ------------------------------------------------------------ 僵尸 queued 回收
    # worker 没起来（脚本报错、进程被杀、面板重启）时记录会永久停在 queued，
    # 前端一直转圈。这里用「懒扫描」：任何读队列/读状态的入口先扫一遍。
    QUEUED_GRACE_SECONDS = 120

    def queued_stall_seconds(self, binding=None):
        """
            没有 worker pid 时的保守宽限期：Job Timeout 之后再留 60 秒余量。

            有 pid 的记录不看这个值——进程是否存活本身就是最可靠的判据，
            用 120 秒的短宽限期即可（见 stale_queued_deploys）。
        """
        try:
            job_timeout = self.deploy_timeout_seconds(binding or {})
        except Exception:
            job_timeout = 15 * 60
        return max(int(self.QUEUED_GRACE_SECONDS), int(job_timeout) + 60)

    @staticmethod
    def worker_process_alive(pid):
        """
            worker 进程是否还活着。

            先看 /proc/<pid>/cmdline 里是否确实是本功能的 worker 脚本，
            避免「管道关闭后 pid 被系统复用」导致误判成还在跑。
            /proc 不可用（非 Linux / 容器限制）时退回 os.kill(pid, 0)。
        """
        try:
            pid = int(pid)
        except (TypeError, ValueError):
            return False
        if pid <= 0:
            return False
        proc_cmdline = "/proc/{}/cmdline".format(pid)
        try:
            if os.path.exists(proc_cmdline):
                with open(proc_cmdline, "rb") as handle:
                    raw = handle.read() or b""
                return b"docker_compose_git_task" in raw
        except Exception:
            pass
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
        except Exception:
            return True

    def stale_queued_deploys(self, project_id, binding=None, limit=50):
        """
            超时仍停在 queued、且 worker 已经不在的记录。

            判据分两种：
              - 记录里有 worker_pid：进程还在就绝不动（它可能正排队等锁），
                进程没了且超过 120 秒宽限期 -> 回收。这是最可靠的判据。
              - 记录里没有 worker_pid（老数据 / 拉起失败）：只能靠时间，
                用 Job Timeout + 60 秒的保守宽限期，避免误杀正常排队的任务。
            两条都不满足就不动它，宁可慢回收也不能打断正在进行的部署。
        """
        self.ensure_tables()
        legacy_deadline = time.time() - self.queued_stall_seconds(binding)
        pid_deadline = time.time() - int(self.QUEUED_GRACE_SECONDS)
        expired = []
        for row in self.queued_deploys(project_id)[:limit]:
            deploy_id = int(row.get("id") or 0)
            if not deploy_id:
                continue
            queued_at = float(row.get("queued_at") or 0)
            if not queued_at:
                # 连入队时间都没有：没有依据，不动
                continue
            pid = int(row.get("worker_pid") or 0)
            if pid:
                if queued_at > pid_deadline:
                    continue
                if self.worker_process_alive(pid):
                    continue
                expired.append(row)
                continue
            if queued_at > legacy_deadline:
                continue
            expired.append(row)
        return expired

    def reclaim_stale_queued(self, project_id, binding=None):
        """
            把卡死的 queued 记录标记为失败，返回被回收的 id 列表。
            这样前端能拿到明确的失败结果，而不是无限等待。
        """
        reclaimed = []
        for row in self.stale_queued_deploys(project_id, binding):
            deploy_id = int(row.get("id") or 0)
            if not deploy_id:
                continue
            try:
                self.update_deploy(
                    deploy_id, status=0, stage="queued",
                    ended_at=time.time(), execut_time=0,
                    error_message="The deployment worker did not start; "
                                  "the task was reclaimed. Please deploy again")
            except Exception:
                continue
            log_file = str(row.get("log_path") or "")
            if log_file:
                self._append_log_line(
                    log_file,
                    "[ERROR] the deployment worker is gone and the record "
                    "stayed queued; it was reclaimed. Please deploy again")
            reclaimed.append(deploy_id)
        return reclaimed

    def running_deploy(self, project_id):
        self.ensure_tables()
        try:
            rows = dp.sql(DEPLOY_TABLE).where(
                "project_id=? AND status=2 AND stage<>?",
                (int(project_id), "queued")).order("id ASC").limit(1).select()
        except Exception:
            return None
        rows = [row for row in (rows or []) if isinstance(row, dict)]
        return rows[0] if rows else None

    def queued_deploys(self, project_id, exclude_id=0):
        """该项目所有仍在排队、尚未开始的记录（按 id 升序）。"""
        self.ensure_tables()
        try:
            rows = dp.sql(DEPLOY_TABLE).where(
                "project_id=? AND status=2 AND stage=?",
                (int(project_id), "queued")).order("id ASC").limit(200).select()
        except Exception:
            return []
        items = [row for row in (rows or []) if isinstance(row, dict)]
        if exclude_id:
            items = [row for row in items if int(row.get("id") or 0) != int(exclude_id)]
        return items

    def supersede_queued_deploys(self, project_id, keep_id=0):
        """
            queue_latest 策略：把排队中但还没开始的记录标成「已跳过」。
            它们还没跑，直接置为失败并写清原因，前端历史里能看出被谁取代。
        """
        skipped = []
        for row in self.queued_deploys(project_id, exclude_id=keep_id):
            deploy_id = int(row.get("id") or 0)
            if not deploy_id:
                continue
            try:
                self.update_deploy(
                    deploy_id, status=0, stage="queued",
                    ended_at=time.time(), execut_time=0,
                    error_message="Skipped: superseded by a newer deployment "
                                  "(concurrency policy: queue_latest)")
            except Exception:
                continue
            log_file = str(row.get("log_path") or "")
            if log_file:
                self._append_log_line(
                    log_file,
                    "[SKIP] superseded by a newer deployment (queue_latest)")
            skipped.append(deploy_id)
        return skipped

    @staticmethod
    def _append_log_line(log_file, text):
        """基础层写日志；部署类里的 append_log 是同一实现。"""
        if not log_file:
            return
        if not str(text).endswith("\n"):
            text = "{}\n".format(text)
        try:
            public.writeFile(log_file, text, "a+")
        except Exception:
            pass

    def activate_deploy(self, project_id, deploy_id):
        self.ensure_tables()
        dp.sql(DEPLOY_TABLE).execute(
            "UPDATE {} SET active=0 WHERE project_id=?".format(DEPLOY_TABLE),
            (int(project_id),),
        )
        dp.sql(DEPLOY_TABLE).where(
            "id=?", (int(deploy_id),)).update({"active": 1})
        self.upsert_binding(project_id, {"active_deploy_id": int(deploy_id)})

    def prune_deploys(self, project_id, keep=5):
        """
            按保留数量清理历史记录（不删当前 active 记录），同时删除日志文件。
        """
        self.ensure_tables()
        try:
            keep = int(keep or 5)
        except Exception:
            keep = 5
        if keep < 1:
            keep = 1
        rows = self.list_deploys(project_id, limit=1000, offset=0)
        kept = 0
        for row in rows:
            if int(row.get("active", 0) or 0) == 1:
                kept += 1
                continue
            if kept < keep:
                kept += 1
                continue
            log_file = str(row.get("log_path") or "")
            if log_file and os.path.isfile(log_file):
                try:
                    os.remove(log_file)
                except OSError:
                    pass
            try:
                dp.sql(DEPLOY_TABLE).where("id=?", (int(row["id"]),)).delete()
            except Exception:
                pass

    # ------------------------------------------------------------ 工具
    @staticmethod
    def deploy_timeout_seconds(binding):
        """部署超时（秒）。老记录/非法值回落到默认 15 分钟。"""
        raw = (binding or {}).get("deploy_timeout")
        try:
            minutes = int(raw)
        except (TypeError, ValueError):
            minutes = DEFAULT_DEPLOY_TIMEOUT
        if minutes < DEPLOY_TIMEOUT_MIN or minutes > DEPLOY_TIMEOUT_MAX:
            minutes = DEFAULT_DEPLOY_TIMEOUT
        return minutes * 60

    @staticmethod
    def concurrency_policy_of(binding):
        value = str((binding or {}).get("concurrency_policy") or "").strip().lower()
        return value if value in CONCURRENCY_POLICIES else DEFAULT_CONCURRENCY_POLICY

    def binding_ignore_paths(self, binding):
        raw = str((binding or {}).get("ignore_paths") or "").strip()
        if not raw:
            return list(DEFAULT_IGNORE_PATHS)
        try:
            parsed = json.loads(raw)
        except Exception:
            return list(DEFAULT_IGNORE_PATHS)
        if not isinstance(parsed, list):
            return list(DEFAULT_IGNORE_PATHS)
        return [str(item).strip() for item in parsed if str(item).strip()]

    @staticmethod
    def safe_relative_path(relative, base_dir):
        """把仓库内相对路径解析为 base_dir 下的绝对路径，越界直接抛错。"""
        relative = str(relative or "").strip().replace("\\", "/").lstrip("/")
        if not relative or ".." in relative.split("/"):
            raise ValueError("The compose file path must be a relative path inside the repository")
        base_real = os.path.realpath(base_dir)
        target = os.path.realpath(os.path.join(base_real, relative))
        if target != base_real and not target.startswith(base_real + os.sep):
            raise ValueError("The compose file path must be a relative path inside the repository")
        return target

    @staticmethod
    def remove_tree(path):
        if path and os.path.exists(path):
            shutil.rmtree(path, ignore_errors=True)
