# coding: utf-8
import json
import os
import socket
import subprocess
import sys
import time
from functools import wraps, partial
from typing import Optional, Dict, Callable, List

import fcntl

os.chdir("/www/server/panel")
sys.path.insert(0, "class/")
sys.path.insert(0, "class_v2/")

SETUP_PATH = "/www/server"
DATA_PATH = os.path.join(SETUP_PATH, "panel/data")
PLUGINS_PATH = os.path.join(SETUP_PATH, "panel/plugin")

DAEMON_SERVICE = os.path.join(DATA_PATH, "daemon_service.pl")
DAEMON_SERVICE_LOCK = os.path.join(DATA_PATH, "daemon_service_lock.pl")
DAEMON_RESTART_RECORD = os.path.join(DATA_PATH, "daemon_restart_record.pl")
MANUAL_FLAG = os.path.join(SETUP_PATH, "panel/data/mod_push_data", "manual_flag.pl")
MANUAL_FLAG_TS_KEY = "_updated_at"


def read_file(filename: str):
    fp = None
    try:
        fp = open(filename, "rb")
        f_body_bytes: bytes = fp.read()
        f_body = f_body_bytes.decode("utf-8", errors='ignore')
        fp.close()
        return f_body
    except Exception:
        return False
    finally:
        if fp and not fp.closed:
            fp.close()


def run_command(cmd, timeout=5) -> str:
    try:
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout,
            check=False
        )
        output = result.stdout.strip()
        return output if output else ""
    except subprocess.TimeoutExpired as t:
        write_logs(f"Command execution timed out: {cmd}, error: {t}")
        return ""
    except Exception as e:
        write_logs(f"Command execution failed: {cmd}, error: {e}")
        return ""


def service_shop_name(services_name: str) -> str:
    # 对应商店名字
    shop_name = {
        "postfix": "mail_sys",
        "pgsql": "pgsql_manager",
        "pure-ftpd": "pureftpd",

        "php-fpm-52": "php-5.2",
        "php-fpm-53": "php-5.3",
        "php-fpm-54": "php-5.4",
        "php-fpm-55": "php-5.5",
        "php-fpm-56": "php-5.6",
        "php-fpm-70": "php-7.0",
        "php-fpm-71": "php-7.1",
        "php-fpm-72": "php-7.2",
        "php-fpm-73": "php-7.3",
        "php-fpm-74": "php-7.4",
        "php-fpm-80": "php-8.0",
        "php-fpm-81": "php-8.1",
        "php-fpm-82": "php-8.2",
        "php-fpm-83": "php-8.3",
        "php-fpm-84": "php-8.4",
        "php-fpm-85": "php-8.5",
        "php-fpm-86": "php-8.6",
    }
    return shop_name.get(services_name, services_name)


def pretty_title(services_name: str) -> str:
    title = {
        "apache": "Apache",
        "nginx": "Nginx",
        "openlitespeed": "OpenLiteSpeed",
        "redis": "Redis",
        "mysql": "MySQL/MariaDB",
        "mongodb": "MongoDB",
        "pgsql": "PostgreSQL",
        "pure-ftpd": "Pure-FTPd",
        "memcached": "Memcached",
        "ssh": "SSH",
        "postfix": "Postfix",
        "pdns": "PowerDNS",

        # PHP-FPM
        "php-fpm-52": "PHP 5.2 FPM",
        "php-fpm-53": "PHP 5.3 FPM",
        "php-fpm-54": "PHP 5.4 FPM",
        "php-fpm-55": "PHP 5.5 FPM",
        "php-fpm-56": "PHP 5.6 FPM",
        "php-fpm-70": "PHP 7.0 FPM",
        "php-fpm-71": "PHP 7.1 FPM",
        "php-fpm-72": "PHP 7.2 FPM",
        "php-fpm-73": "PHP 7.3 FPM",
        "php-fpm-74": "PHP 7.4 FPM",
        "php-fpm-80": "PHP 8.0 FPM",
        "php-fpm-81": "PHP 8.1 FPM",
        "php-fpm-82": "PHP 8.2 FPM",
        "php-fpm-83": "PHP 8.3 FPM",
        "php-fpm-84": "PHP 8.4 FPM",
        "php-fpm-85": "PHP 8.5 FPM",
        "php-fpm-86": "PHP 8.6 FPM",

        # plugins
        "btwaf": "aaPanel WAF",
        "fail2ban": "Fail2Ban",
    }
    return title.get(services_name, services_name)


# =======================================================
def ssh_ver() -> str:
    version_info = run_command(["ssh", "-V"])
    if version_info and "OpenSSH" in version_info:
        return version_info.split(",")[0]
    return ""


def postfix_ver() -> str:
    # mail_version = x.x.x
    output = run_command(["/usr/sbin/postconf", "mail_version"])
    if output and "=" in output:
        return output.split("=")[-1].strip()
    return ""


def pgsql_pid() -> str:
    pid_str = run_command(["pgrep", "-o", "postgres"])
    if pid_str and pid_str.isdigit():
        return pid_str
    return ""


def pgsql_ver() -> str:
    # psql (PostgreSQL) 18.0
    output = run_command([f"{SETUP_PATH}/pgsql/bin/psql", "--version"])
    if output:
        from re import search
        match = search(r"(\d+\.\d+(\.\d+)?)", output)
        if match:
            return match.group(1)

    org_file = f"{SETUP_PATH}/pgsql/data/PG_VERSION"
    if os.path.exists(org_file):
        try:
            with open(org_file, "r") as f:
                version = f.read().strip()
            return version
        except:
            return ""
    return ""


def pdns_pid() -> str:
    pid_str = run_command(["pgrep", "-x", "pdns_server"])
    if pid_str and pid_str.isdigit():
        return pid_str
    return ""


def pdns_ver() -> str:
    # PowerDNS Authoritative Server x.x.x
    output = run_command(["pdns_server", "--version"])
    if not output:
        return ""
    from re import search
    match = search(r"(\d+\.\d+\.\d+)", output)
    if match:
        return match.group(1)

    if "PowerDNS" in output:
        return output.split()[-1]
    return ""


def waf_pid() -> str:
    pid_str = run_command(["pgrep", "-x", "BT-WAF"])
    if pid_str and pid_str.isdigit():
        return pid_str
    return ""


def pluign_ver(plugin_name: str) -> str:
    info = f"{PLUGINS_PATH}/{plugin_name}/info.json"
    if not os.path.exists(info):
        return ""
    try:
        with open(info, "r") as f:
            json_data = json.load(f)
        ret = json_data.get("versions", "")
        return ret
    except:
        pass
    return ""


SERVICES_MAP = {
    # ========================= core base =============================
    "panel": (
        "BT-Panel", f"{SETUP_PATH}/panel/logs/panel.pid", f"{SETUP_PATH}/panel/init.sh",
        f"{SETUP_PATH}/nginx/version.pl",
    ),
    "apache": (
        "httpd", f"{SETUP_PATH}/apache/logs/httpd.pid", "/etc/init.d/httpd",
        f"{SETUP_PATH}/apache/version.pl",
    ),
    "nginx": (
        "nginx", f"{SETUP_PATH}/nginx/logs/nginx.pid", "/etc/init.d/nginx",
        f"{SETUP_PATH}/nginx/version.pl",
    ),
    "openlitespeed": (
        "litespeed", "/tmp/lshttpd/lshttpd.pid", "/usr/local/lsws/bin/lswsctrl",
        "/usr/local/lsws/VERSION",
    ),
    "redis": (
        "redis-server", f"{SETUP_PATH}/redis/redis.pid", "/etc/init.d/redis",
        f"{SETUP_PATH}/redis/version.pl",
    ),
    "mysql": (
        "mysqld", "/tmp/mysql.sock", "/etc/init.d/mysqld",
        f"{SETUP_PATH}/mysql/version.pl",
    ),
    "mongodb": (
        "mongod", f"{SETUP_PATH}/mongodb/log/configsvr.pid", "/etc/init.d/mongodb",
        f"{SETUP_PATH}/mongodb/version.pl",
    ),
    "pgsql": (
        "postgres", pgsql_pid, "/etc/init.d/pgsql",
        pgsql_ver,
    ),
    "pure-ftpd": (
        "pure-ftpd", "/var/run/pure-ftpd.pid", "/etc/init.d/pure-ftpd",
        f"{SETUP_PATH}/pure-ftpd/version.pl",
    ),
    "memcached": (
        "memcached", "/var/run/memcached.pid", "/etc/init.d/memcached",
        "/usr/local/memcached/version_check.pl",
    ),
    "ssh": (
        "sshd", "/var/run/sshd.pid", "/etc/init.d/ssh",
        ssh_ver,
    ),
    "postfix": (
        "master", "/var/spool/postfix/pid/master.pid", "/etc/init.d/postfix",
        postfix_ver,
    ),
    "pdns": (
        # "pdns_server", pdns_pid, "/usr/sbin/pdns_server",
        "pdns_server", pdns_pid, "/www/server/panel/class_v2/ssl_dnsV2/aadns.pl",
        pdns_ver,
    ),

    # ======================== PHP-FPM ============================
    "php-fpm-52": ("php-fpm", f"{SETUP_PATH}/php/52/var/run/php-fpm.pid", "/etc/init.d/php-fpm-52",
                   f"{SETUP_PATH}/php/52/version.pl"),
    "php-fpm-53": ("php-fpm", f"{SETUP_PATH}/php/53/var/run/php-fpm.pid", "/etc/init.d/php-fpm-53",
                   f"{SETUP_PATH}/php/53/version.pl"),
    "php-fpm-54": ("php-fpm", f"{SETUP_PATH}/php/54/var/run/php-fpm.pid", "/etc/init.d/php-fpm-54",
                   f"{SETUP_PATH}/php/54/version.pl"),
    "php-fpm-55": ("php-fpm", f"{SETUP_PATH}/php/55/var/run/php-fpm.pid", "/etc/init.d/php-fpm-55",
                   f"{SETUP_PATH}/php/55/version.pl"),
    "php-fpm-56": ("php-fpm", f"{SETUP_PATH}/php/56/var/run/php-fpm.pid", "/etc/init.d/php-fpm-56",
                   f"{SETUP_PATH}/php/56/version.pl"),
    "php-fpm-70": ("php-fpm", f"{SETUP_PATH}/php/70/var/run/php-fpm.pid", "/etc/init.d/php-fpm-70",
                   f"{SETUP_PATH}/php/70/version.pl"),
    "php-fpm-71": ("php-fpm", f"{SETUP_PATH}/php/71/var/run/php-fpm.pid", "/etc/init.d/php-fpm-71",
                   f"{SETUP_PATH}/php/71/version.pl"),
    "php-fpm-72": ("php-fpm", f"{SETUP_PATH}/php/72/var/run/php-fpm.pid", "/etc/init.d/php-fpm-72",
                   f"{SETUP_PATH}/php/72/version.pl"),
    "php-fpm-73": ("php-fpm", f"{SETUP_PATH}/php/73/var/run/php-fpm.pid", "/etc/init.d/php-fpm-73",
                   f"{SETUP_PATH}/php/73/version.pl"),
    "php-fpm-74": ("php-fpm", f"{SETUP_PATH}/php/74/var/run/php-fpm.pid", "/etc/init.d/php-fpm-74",
                   f"{SETUP_PATH}/php/74/version.pl"),
    "php-fpm-80": ("php-fpm", f"{SETUP_PATH}/php/80/var/run/php-fpm.pid", "/etc/init.d/php-fpm-80",
                   f"{SETUP_PATH}/php/80/version.pl"),
    "php-fpm-81": ("php-fpm", f"{SETUP_PATH}/php/81/var/run/php-fpm.pid", "/etc/init.d/php-fpm-81",
                   f"{SETUP_PATH}/php/81/version.pl"),
    "php-fpm-82": ("php-fpm", f"{SETUP_PATH}/php/82/var/run/php-fpm.pid", "/etc/init.d/php-fpm-82",
                   f"{SETUP_PATH}/php/82/version.pl"),
    "php-fpm-83": ("php-fpm", f"{SETUP_PATH}/php/83/var/run/php-fpm.pid", "/etc/init.d/php-fpm-83",
                   f"{SETUP_PATH}/php/83/version.pl"),
    "php-fpm-84": ("php-fpm", f"{SETUP_PATH}/php/84/var/run/php-fpm.pid", "/etc/init.d/php-fpm-84",
                   f"{SETUP_PATH}/php/84/version_check.pl"),
    "php-fpm-85": ("php-fpm", f"{SETUP_PATH}/php/85/var/run/php-fpm.pid", "/etc/init.d/php-fpm-85",
                   f"{SETUP_PATH}/php/85/version_check.pl"),
    "php-fpm-86": ("php-fpm", f"{SETUP_PATH}/php/86/var/run/php-fpm.pid", "/etc/init.d/php-fpm-86",
                   f"{SETUP_PATH}/php/86/version_check.pl"),

    # ======================== plugins ============================
    # nginx : btwaf
    # apache: btwaf_httpd
    "btwaf": (
        # "BT-WAF", f"{PLUGINS_PATH}/btwaf/BT-WAF.pid", f"/etc/init.d/btwaf",
        "BT-WAF", waf_pid, "/etc/init.d/btwaf",
        partial(pluign_ver, "btwaf"),
    ),
    "fail2ban": (
        "fail2ban-server", f"{PLUGINS_PATH}/fail2ban/fail2ban.pid", "/etc/init.d/fail2ban",
        partial(pluign_ver, "fail2ban"),
    ),
}


# 同名进程可能属于不同实例, 仅比较 comm 会把 PHP-FPM 83 误判为 84 仍在运行.
PROCESS_EXECUTABLE_MAP = {
    "apache": (f"{SETUP_PATH}/apache/bin/httpd",),
    "nginx": (f"{SETUP_PATH}/nginx/sbin/nginx",),
    "openlitespeed": ("/usr/local/lsws/bin/openlitespeed",),
    "redis": (f"{SETUP_PATH}/redis/src/redis-server",),
    "pure-ftpd": (f"{SETUP_PATH}/pure-ftpd/sbin/pure-ftpd",),
    "pgsql": (f"{SETUP_PATH}/pgsql/bin/postgres",),
}


# 日志
def write_logs(msg: str, logger_name: str = "Service Daemon"):
    try:
        from public import M
        t = time.strftime('%Y-%m-%d %X', time.localtime())
        M("logs").add("uid,username,type,log,addtime", (1, "system", logger_name, msg, t))
    except:
        pass


# ---- 一次性静默本地 MySQL/MariaDB 探测日志 (自退休; 见 RestartServices.main 调用) ----
MYSQL_CNF_FILE = "/etc/my.cnf"
QUIET_MYSQL_LOG_MARKER = os.path.join(DATA_PATH, "mysql_log_error_verbosity.pl")
QUIET_MYSQL_LOCK = os.path.join(DATA_PATH, "mysql_log_error_verbosity.lock")


def _write_mycnf_atomic(content: str, cnf_file: str = None) -> bool:
    """原子写 my.cnf: 同目录临时文件 + fsync + os.replace, 防写一半中断致文件残缺"""
    target = cnf_file or MYSQL_CNF_FILE
    tmp = "{}.tmp_{}".format(target, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8") as fp:
            fp.write(content)
            fp.flush()
            os.fsync(fp.fileno())
        os.chmod(tmp, 0o644)
        try:
            st = os.stat(target)
            os.chown(tmp, st.st_uid, st.st_gid)
        except Exception:
            pass
        os.replace(tmp, target)
        return True
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        return False


def quiet_mysql_error_log_once() -> bool:
    """一次性静默本机 MySQL/MariaDB 的 Aborted connection 探测日志.
    仅当用户未在 my.cnf 显式配置该变量时才 SET + 落 {key}=1; 用户已配置则尊重其取值, 不做任何强制修改.
    处理完成后落标识返回 True; 失败返回 False, 由 main 下个周期自动重试.
    只对本地库生效; 不碰 /etc/my.cnf.bak; 有标识时纯文件存在判断, 零成本."""
    if os.path.exists(QUIET_MYSQL_LOG_MARKER):
        return True
    try:
        with open(QUIET_MYSQL_LOCK, "w") as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            if os.path.exists(QUIET_MYSQL_LOG_MARKER):
                return True  # 锁内复查: 其它进程已处理
            import re
            import public
            mysql_obj = public.get_mysql_obj_by_sid(0)
            rows = mysql_obj.query("SHOW VARIABLES LIKE 'log_error_verbosity'")  # MySQL>=5.7
            if isinstance(rows, list) and rows:
                cnf_key, cnf_val = 'log_error_verbosity', '1'
            else:
                rows = mysql_obj.query("SHOW VARIABLES LIKE 'log_warnings'")     # MariaDB / 旧版MySQL
                if isinstance(rows, list) and rows:
                    cnf_key, cnf_val = 'log_warnings', '1'
                else:
                    return False  # mysqld 未就绪(query 回异常对象)或两变量都不在 -> 下周期再试
            mycnf = public.readFile(MYSQL_CNF_FILE)
            if mycnf and re.search(r'(?m)^\s*' + cnf_key + r'\s*=', mycnf):
                # 用户已在 my.cnf 显式配置该变量: 尊重用户取值, 不 SET/不覆写, 直接落标识自退休
                pass
            else:
                # 用户未配置: SET 压掉当前实例的 Aborted 探测日志, 再原子写入 {key} = 1 持久化
                if not isinstance(mysql_obj.execute("SET GLOBAL {} = {}".format(cnf_key, cnf_val)), int):
                    return False      # SET 未真正成功(execute 失败回异常对象) -> 不落标识, 下周期重试
                if mycnf:
                    line = '{} = {}'.format(cnf_key, cnf_val)
                    if '[mysqld]\n' in mycnf:
                        mycnf = mycnf.replace('[mysqld]\n', '[mysqld]\n' + line + '\n', 1)
                    else:
                        mycnf = mycnf.rstrip('\n') + '\n\n[mysqld]\n' + line + '\n'
                    if not _write_mycnf_atomic(mycnf):
                        return False  # 原子写失败 -> 不落标识, 下周期重试
                write_logs("Lowered MySQL/MariaDB error-log verbosity once ({} = {})".format(cnf_key, cnf_val))
            public.writeFile(QUIET_MYSQL_LOG_MARKER, '1')  # 处理完成(降噪或用户已配置)才落标识
            return True
    except Exception:
        # write_logs("quiet_mysql_error_log_once failed: {}".format(e))
        return False


# 手动干预
def manual_flag(server_name: str = None, open_: str = None) -> Optional[dict]:
    if not server_name:  # only read
        return DaemonManager.manual_safe_read()
    # 人为干预
    if open_ in ["start", "restart"]:  # 激活服务检查
        return DaemonManager.active_daemon(server_name)
    elif open_ == "stop":  # 跳过服务检查
        return DaemonManager.skip_daemon(server_name)
    return DaemonManager.manual_safe_read()


# 管理服务助手
class ServicesHelper:
    def __init__(self, nick_name: str = None):
        self.nick_name = nick_name
        self._serviced = None
        self._pid_source = None
        self._bash = None
        self._ver_source = None
        self._pid_cache = None
        self._ver_cache = None
        self._install_cache = None
        self._info_inited = False

    def __check_pid_process(self, pid: int) -> bool:
        try:
            # 是否活跃
            with open(f"/proc/{pid}/stat", "r") as f:
                if f.read().split()[2] == "Z":
                    return False  # 僵尸进程
            # 进程是否名字匹配
            with open(f"/proc/{pid}/comm", "r") as f:
                proc_name = f.read().strip()

            # 特殊处理 mysql
            if self.nick_name != "mysql":
                if proc_name != self._serviced and proc_name != self.nick_name:
                    return False
            else:
                if proc_name not in ["mysqld", "mariadbd"]:
                    return False

            expected = self._expected_process_executables()
            if not expected:
                return True
            exe = os.readlink(f"/proc/{pid}/exe")
            return any(
                exe == path or exe == f"{path} (deleted)"
                for path in expected
            )
        except (FileNotFoundError, IndexError):
            return False
        except Exception:
            return False

    def _expected_process_executables(self) -> tuple[str, ...]:
        if self.nick_name and self.nick_name.startswith("php-fpm-"):
            version = self.nick_name.rsplit("-", 1)[-1]
            if version.isdigit():
                return (f"{SETUP_PATH}/php/{version}/sbin/php-fpm",)
        return PROCESS_EXECUTABLE_MAP.get(self.nick_name, ())

    def _fallback_process_running(self) -> bool:
        """sock 探测失败时，用进程存在性避免瞬时超时被误判为宕机。"""
        if self.nick_name not in ("mysql", "mariadb"):
            return False
        try:
            from public import is_mysql_process_exists
            return bool(is_mysql_process_exists())
        except Exception:
            return False

    def _init_info(self) -> None:
        if self._info_inited:
            return
        if not self.nick_name or not isinstance(self.nick_name, str):
            self._info_inited = True
            return

        map_info = SERVICES_MAP.get(self.nick_name)
        if map_info:
            self._serviced, self._pid_source, self._bash, self._ver_source = map_info

        self._info_inited = True

    @property
    def pid(self):
        """返回pid文件路径或pid值"""
        if self._pid_cache is None:
            self._init_info()
            if isinstance(self._pid_source, Callable):
                try:
                    pid_val = self._pid_source()
                    self._pid_cache = int(pid_val) if pid_val and pid_val.isdigit() else pid_val
                except Exception:
                    self._pid_cache = self._pid_source
            else:
                self._pid_cache = self._pid_source
        return self._pid_cache

    @property
    def version(self) -> str:
        """返回服务版本号"""
        if self._ver_cache is None:
            self._init_info()
            if isinstance(self._ver_source, Callable):
                try:
                    self._ver_cache = self._ver_source()
                except:
                    self._ver_cache = ""
            elif isinstance(self._ver_source, str) and os.path.exists(self._ver_source):
                try:
                    with open(self._ver_source, "r") as f:
                        self._ver_cache = f.read().strip()
                except:
                    self._ver_cache = ""
            else:
                self._ver_cache = ""

        return str(self._ver_cache).strip()

    @property
    def is_install(self) -> bool:
        """判断是否安装"""
        if self._install_cache is not None:
            return self._install_cache

        self._init_info()
        self._install_cache = False
        # waf特殊处理
        if self.nick_name == "btwaf":
            if os.path.exists(f"{PLUGINS_PATH}/btwaf"):
                self._install_cache = True
            return self._install_cache
        # postfix特殊处理
        if self.nick_name == "postfix":
            if os.path.exists(f"{PLUGINS_PATH}/mail_sys"):
                self._install_cache = True
            return self._install_cache

        if any([
            self._serviced and os.path.exists(f"/etc/init.d/{self._serviced}"),
            self.nick_name and os.path.exists(f"/etc/init.d/{self.nick_name}"),
            self._bash and os.path.exists(self._bash),
        ]):
            self._install_cache = True

        return self._install_cache

    @property
    def shop_name(self) -> str:
        return service_shop_name(self.nick_name)

    @property
    def pretty_title(self) -> str:
        return pretty_title(self.nick_name)

    @property
    def is_running(self) -> bool:
        """
        判断进程是否存活
        pid: 进程pid文件 str 或 int
        serviced: 进程服务名称
        nick_name: 进程别名
        """
        if not self.is_install:
            return False

        if not self.pid:
            return False

        if isinstance(self.pid, int):
            return self.__check_pid_process(self.pid)

        if isinstance(self.pid, str):
            if not os.path.exists(self.pid):
                return self._fallback_process_running()
            if self.pid.endswith(".pid"):
                try:
                    with open(self.pid, "r") as f:
                        temp_pid = int(f.read().strip())
                    return self.__check_pid_process(temp_pid)
                except (ValueError, FileNotFoundError):
                    return False
                except Exception:
                    return False
            elif self.pid.endswith(".sock"):
                try:
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                        s.settimeout(0.1)
                        s.connect(self.pid)
                        return True
                except OSError:
                    return self._fallback_process_running()
                except Exception:
                    return False
        # not str and not int
        return False

    def script(self, act: str, logger_name: str = "Service Daemon") -> None:
        if not self.is_install or act not in ["start", "stop", "restart", "status"]:
            return
        try:
            # "try to {act} [{self.nick_name}]..."
            self._init_info()
            bash_path = self._bash if self._bash else f"/etc/init.d/{self._serviced}"

            # if isinstance(self.pid, str) and (
            #         self.pid.endswith(".sock") or self.pid.endswith(".pid")
            # ):
            #     try:
            #         os.remove(self.pid)
            #     except:
            #         pass

            if self.nick_name == "panel":
                if not os.path.exists(f"{SETUP_PATH}/panel/init.sh"):
                    from public import get_url
                    os.system(f"curl -k {get_url()}/install/update_panel_en.sh|bash &")
                cmd = ["bash", bash_path, act]

            elif self.nick_name == "pdns":
                cmd = ["systemctl", act, "pdns"]
            else:
                cmd = [bash_path, act]

            subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True
            )
            write_logs(f"Service [ {self.nick_name} ] {act}", logger_name)
        except Exception as e:
            print(str(e))
            write_logs(f"Failed to {act} {self.nick_name}, error: {e}", logger_name)


# 守护服务管理
class DaemonManager:
    _ensured = False

    @classmethod
    def __ensure(cls):
        if cls._ensured:
            return
        if not os.path.exists(DAEMON_SERVICE_LOCK):
            with open(DAEMON_SERVICE_LOCK, "w") as _:
                pass
        if not os.path.exists(DAEMON_RESTART_RECORD):
            with open(DAEMON_RESTART_RECORD, "w") as fm:
                fm.write(json.dumps({}))
        os.makedirs(os.path.dirname(MANUAL_FLAG), exist_ok=True)
        if not os.path.exists(MANUAL_FLAG):
            with open(MANUAL_FLAG, "w") as fm:
                fm.write(json.dumps({}))
        if not os.path.exists(DAEMON_SERVICE):
            with open(DAEMON_SERVICE, "w") as fm:
                fm.write(json.dumps([]))
        cls._ensured = True

    @staticmethod
    def read_lock(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            DaemonManager.__ensure()
            with open(DAEMON_SERVICE_LOCK, "r") as lock_file:
                fcntl.flock(lock_file, fcntl.LOCK_SH)
                try:
                    return func(*args, **kwargs)
                finally:
                    fcntl.flock(lock_file, fcntl.LOCK_UN)

        return wrapper

    @staticmethod
    def write_lock(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            DaemonManager.__ensure()
            with open(DAEMON_SERVICE_LOCK, "r+") as lock_file:
                fcntl.flock(lock_file, fcntl.LOCK_EX)
                try:
                    return func(*args, **kwargs)
                finally:
                    fcntl.flock(lock_file, fcntl.LOCK_UN)

        return wrapper

    @staticmethod
    @write_lock
    def operate_daemon(service_name: str, flag: int = 0) -> list:
        """
        flag: 0 add, 1 del
        """
        with open(DAEMON_SERVICE, "r+") as f:
            try:
                service = json.load(f)
            except json.JSONDecodeError:
                service = []
            if not isinstance(service, list):
                service = []
            if flag == 0:
                service.append(service_name)
            elif flag == 1:
                service = [x for x in service if x != service_name]
            service = list(set(service))
            f.seek(0)
            # noinspection PyTypeChecker
            json.dump(service, f)
            f.truncate()
            return service

    @staticmethod
    @write_lock
    def operate_manual_flag(service_name: str, flag: int = 0) -> dict:
        """
        flag: 0 normal, 1 manual closed
        """
        with open(MANUAL_FLAG, "r+") as f:
            try:
                service = json.load(f)
            except json.JSONDecodeError:
                service = {}
            if not isinstance(service, dict):
                service = {}
            service[service_name] = flag
            updated_at = service.get(MANUAL_FLAG_TS_KEY)
            if not isinstance(updated_at, dict):
                updated_at = {}
            updated_at[service_name] = time.time()
            service[MANUAL_FLAG_TS_KEY] = updated_at
            f.seek(0)
            # noinspection PyTypeChecker
            json.dump(service, f)
            f.truncate()
            return service

    @staticmethod
    def remove_daemon(service_name: str) -> list:
        """移除守护进程服务"""
        return DaemonManager.operate_daemon(service_name, 1)

    @staticmethod
    def add_daemon(service_name: str) -> list:
        """添加守护进程服务"""
        return DaemonManager.operate_daemon(service_name, 0)

    @staticmethod
    def skip_daemon(service_name: str) -> dict:
        """跳过服务检查"""
        return DaemonManager.operate_manual_flag(service_name, 1)

    @staticmethod
    def active_daemon(service_name: str) -> dict:
        """激活服务检查"""
        return DaemonManager.operate_manual_flag(service_name, 0)

    @staticmethod
    @read_lock
    def safe_read():
        """服务守护进程服务列表"""
        try:
            res = read_file(DAEMON_SERVICE)
            data = json.loads(res) if res else []
            return data if isinstance(data, list) else []
        except:
            return []

    @staticmethod
    @read_lock
    def manual_safe_read():
        """手动干预服务字典, 0: 需要干预, 1: 被手动关闭的"""
        try:
            manual = read_file(MANUAL_FLAG)
            data = json.loads(manual) if manual else {}
            return data if isinstance(data, dict) else {}
        except:
            return {}

    @staticmethod
    def update_restart_record(service_name: str, max_count: int) -> bool:
        try:
            with open(DAEMON_RESTART_RECORD, "r+") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                try:
                    record = json.load(f)
                except json.JSONDecodeError:
                    record = {}
                if not isinstance(record, dict):
                    record = {}

                try:
                    count = int(record.get(service_name, 0))
                except (TypeError, ValueError):
                    count = 0
                if count >= max_count:
                    return True

                record[service_name] = count + 1
                f.seek(0)
                json.dump(record, f)
                f.truncate()
                return False
        except Exception:
            return True

    @staticmethod
    def reset_restart_record(service_name: str) -> None:
        try:
            with open(DAEMON_RESTART_RECORD, "r+") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                try:
                    record = json.load(f)
                except json.JSONDecodeError:
                    record = {}
                if not isinstance(record, dict) or service_name not in record:
                    return
                record.pop(service_name, None)
                f.seek(0)
                json.dump(record, f)
                f.truncate()
        except OSError as exc:
            write_logs(f"Failed to reset restart record for {service_name}: {exc}")

    @staticmethod
    def safe_read_restart_record() -> Dict[str, int]:
        try:
            with open(DAEMON_RESTART_RECORD, "r") as f:
                fcntl.flock(f, fcntl.LOCK_SH)
                record = json.load(f)
        except Exception:
            record = {}
        return record if isinstance(record, dict) else {}


# 服务守护
class RestartServices:
    COUNT = 30
    MANUAL_STOP_GRACE = 960  # mysqld init default timeout 900s + 60s margin
    MANUAL_START_GRACE = 120  # avoid racing an explicit start/restart in progress
    MYSQL_INIT_SCRIPT = "/etc/init.d/mysqld"
    MYSQL_STOP_TIMEOUT_DEFAULT = 900
    MYSQL_STOP_GRACE_MARGIN = 60

    def __keep_flag_right(self, manual_info: dict) -> None:
        try:
            with open(MANUAL_FLAG, "r+") as f:
                try:
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                    f.seek(0)
                    # noinspection PyTypeChecker
                    json.dump(manual_info, f)
                    f.truncate()
                except (OSError, TypeError, ValueError) as exc:
                    write_logs(f"Failed to update manual flag: {exc}")
                finally:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except OSError as exc:
            write_logs(f"Failed to open manual flag: {exc}")

    @classmethod
    def _manual_stop_in_progress(cls, manual_info: dict, service_name: str) -> bool:
        if not isinstance(manual_info, dict):
            return False
        updated_at = manual_info.get(MANUAL_FLAG_TS_KEY)
        if not isinstance(updated_at, dict):
            updated_at = {}
        try:
            stop_at = float(updated_at.get(service_name, 0))
        except (TypeError, ValueError):
            stop_at = 0
        if stop_at <= 0:
            try:
                stop_at = os.path.getmtime(MANUAL_FLAG)
            except OSError:
                return False
        return time.time() - stop_at < cls._manual_stop_grace(service_name)

    @classmethod
    def _manual_stop_grace(cls, service_name: str) -> int:
        if service_name not in ("mysql", "mariadb"):
            return cls.MANUAL_STOP_GRACE
        return max(
            cls.MANUAL_STOP_GRACE,
            cls._mysql_startup_timeout() + cls.MYSQL_STOP_GRACE_MARGIN,
        )

    @classmethod
    def _mysql_startup_timeout(cls) -> int:
        timeout = cls.MYSQL_STOP_TIMEOUT_DEFAULT
        try:
            with open(cls.MYSQL_INIT_SCRIPT, "r", encoding="utf-8", errors="ignore") as fp:
                for line in fp:
                    key, sep, value = line.strip().partition("=")
                    if sep and key.strip() == "service_startup_timeout":
                        timeout = int(value.strip().strip("\"'"))
                        break
        except (OSError, ValueError):
            timeout = cls.MYSQL_STOP_TIMEOUT_DEFAULT
        return timeout

    @classmethod
    def _start_grace(cls, service_name: str) -> int:
        if service_name not in ("mysql", "mariadb"):
            return cls.MANUAL_START_GRACE
        return max(
            cls.MANUAL_START_GRACE,
            cls._mysql_startup_timeout() + cls.MYSQL_STOP_GRACE_MARGIN,
        )

    @classmethod
    def _manual_start_in_progress(cls, manual_info: dict, service_name: str) -> bool:
        if not isinstance(manual_info, dict):
            return False
        try:
            if int(manual_info.get(service_name, 0)) != 0:
                return False
        except (TypeError, ValueError):
            return False
        updated_at = manual_info.get(MANUAL_FLAG_TS_KEY)
        if not isinstance(updated_at, dict):
            return False
        try:
            start_at = float(updated_at.get(service_name, 0))
        except (TypeError, ValueError):
            return False
        return start_at > 0 and time.time() - start_at < cls._start_grace(service_name)

    def _record_start_in_progress(self, manual_info: dict, service_name: str) -> None:
        updated_at = manual_info.get(MANUAL_FLAG_TS_KEY)
        if not isinstance(updated_at, dict):
            updated_at = {}
        updated_at[service_name] = time.time()
        manual_info[MANUAL_FLAG_TS_KEY] = updated_at
        self.__keep_flag_right(manual_info)

    @classmethod
    def _clear_start_in_progress(cls, manual_info: dict, service_name: str) -> bool:
        if not isinstance(manual_info, dict):
            return False
        if cls._manual_stop_requested(manual_info, service_name):
            return False
        updated_at = manual_info.get(MANUAL_FLAG_TS_KEY)
        if not isinstance(updated_at, dict):
            return False
        try:
            start_at = float(updated_at.get(service_name, 0))
        except (TypeError, ValueError):
            return False
        if start_at <= 0:
            return False
        updated_at[service_name] = 0
        manual_info[MANUAL_FLAG_TS_KEY] = updated_at
        return True

    @staticmethod
    def _manual_stop_requested(manual_info: dict, service_name: str) -> bool:
        if not isinstance(manual_info, dict):
            return False
        try:
            return int(manual_info.get(service_name, 0)) == 1
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _service_check_list(raw_services: object) -> List[str]:
        if not isinstance(raw_services, list):
            return []
        return [x for x in raw_services if isinstance(x, str) and x]

    def _overhead(self, nick_name) -> bool:
        return DaemonManager.update_restart_record(
            nick_name, self.COUNT
        )

    @DaemonManager.read_lock
    def main(self):
        # 一次性静默本机 MySQL/MariaDB 探测日志: 有标识即过; 失败下个周期自动重试
        try:
            quiet_mysql_error_log_once()
        except Exception:
            pass
        manaul = read_file(MANUAL_FLAG)
        services = read_file(DAEMON_SERVICE)
        try:
            manual_info = json.loads(manaul) if manaul else {}
            if not isinstance(manual_info, dict):
                manual_info = {}
            check_list = self._service_check_list(json.loads(services) if services else [])
            check_list = ["panel"] + check_list  # panel 强制守护
        except Exception:
            manual_info = {}
            check_list = ["panel"]

        record = DaemonManager.safe_read_restart_record()
        for service in list(set(check_list)):
            obj = ServicesHelper(service)
            if not obj.is_install:
                continue

            running_state = obj.is_running
            if running_state and record.get(obj.nick_name, 0):
                DaemonManager.reset_restart_record(obj.nick_name)
                record.pop(obj.nick_name, None)
            if running_state and self._clear_start_in_progress(manual_info, obj.nick_name):
                self.__keep_flag_right(manual_info)
            if not running_state:
                if self._manual_stop_requested(manual_info, obj.nick_name):
                    # Manual stop is authoritative until an explicit start/restart.
                    continue
                if self._manual_start_in_progress(manual_info, obj.nick_name):
                    continue
                # if obj.nick_name != "panel":
                #     write_logs(f"Service [ {obj.nick_name} ] is Not Running, Try to start it...")

                if not self._overhead(obj.nick_name):
                    obj.script("restart")
                    self._record_start_in_progress(manual_info, obj.nick_name)
            elif self._manual_stop_requested(manual_info, obj.nick_name):
                if self._manual_stop_in_progress(manual_info, obj.nick_name):
                    continue
                manual_info[obj.nick_name] = 0
                self.__keep_flag_right(manual_info)


def first_time_installed(data: dict) -> None:
    """
    首次安装服务启动守护进程服务
    """
    # todo 虽然支持, 但是守护目前不干预, 前端没开放
    exculde = [
        "pgsql", "fail2ban", "btwaf", "ssh", "pdns", "php-fpm", "memcached"
    ]
    if not data:
        return
    try:
        for service in SERVICES_MAP.keys():  # support service
            if service in exculde:
                continue
            if "php-fpm" in service:
                continue
            pl_name = f"{DATA_PATH}/first_installed_flag_{service}.pl"
            if data.get(service):  # panel installed
                setup = data[service].get("setup", False)
                if setup is False and os.path.exists(pl_name):
                    os.remove(pl_name)
                elif setup is True and not os.path.exists(pl_name):
                    DaemonManager.add_daemon(service)
                    with open(pl_name, "w") as f:
                        f.write("1")
                else:
                    pass
    except:
        pass


if __name__ == "__main__":
    if len(sys.argv) == 2:
        service_name = sys.argv[1]
        if service_name in SERVICES_MAP:
            helper = ServicesHelper(service_name)
            print(f"Attempting to restart service: {service_name}")
            helper.script("restart")
            print(f"'{service_name}' restart.")
            write_logs(f"Service [ {service_name} ] restart ...")
        else:
            print(f"Error: Service '{service_name}' not found.")
            print("Available services are:")
            for key in SERVICES_MAP.keys():
                print(f"  - {key}")
    elif len(sys.argv) == 1:
        pass
    else:
        print("Usage: python restart_services.py [service_name]")
