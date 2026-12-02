# coding: utf-8

import re


def parse_go_buildinfo(exe_path):
    """解析 Go 二进制 buildinfo，返回 (status, go_version)。"""
    try:
        with open(exe_path, "rb") as handle:
            head = handle.read(65536)
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - 1048576))
            tail = handle.read()
    except OSError:
        return "unavailable", ""
    data = head + tail
    if b"\xff Go buildinf:" not in data:
        return "not_go", ""
    match = re.search(rb"go1\.\d+(?:\.\d+)?", data)
    return "go", (match.group(0).decode("utf-8", "ignore") if match else "")
