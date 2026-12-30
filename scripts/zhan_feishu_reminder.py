#!/usr/bin/env python3
"""《绽》飞书单向提醒，仅本人手动运行。仅用本机个人空间刚导出的文件。
文件无签名，最长有效五分钟，审批提醒还受原申请截止时间限制。
仍须本人确认来源、事项仍待处理、允许外发和目标群。

用安全保管注入 FEISHU_APP_ID、FEISHU_APP_SECRET 和 FEISHU_CHAT_ID。
没有待办也可先查这三个变量是否已注入、编号格式和目标群标签。只查当前进程，
不查历史、不联网、不验证凭据。可选 --report 在私有目录新建供工作台查看的 JSON。
  python3 -IB zhan_feishu_reminder.py --check-config
  python3 -IB zhan_feishu_reminder.py --check-config --report /个人目录/feishu-check.json
先一次性 mkdir -m 700 "$HOME/.zhan-feishu"，始终复用此目录，勿清空或更换。
只读核对本机占位和接口确认记录，无需飞书配置，文件过期后也可查询。
  python3 -IB zhan_feishu_reminder.py --status --reminder FILE --state "$HOME/.zhan-feishu"
离线检查（不联网、不写入，群标签为目标群 ID 的 UTF-8 SHA-256 前 12 位小写 hex）：
  python3 -IB zhan_feishu_reminder.py --reminder FILE --state "$HOME/.zhan-feishu"
从可信群配置独立核对标签后，确需发一次才在以上命令末尾追加：
  --send-once --expect-chat-tag 核对过的12位群标签
同一事件只占用一次。遇中断、超时或未获确认，请人工查飞书，勿换目录重试。
平台确认仅指接口接受消息，不代表已读、审批或处理。无入站及后台任务。
"""
import argparse
import hashlib
import http.client
import json
import os
import re
import ssl
import stat
import sys
import time
from contextlib import closing
from pathlib import Path


KINDS = {"approval": "审批", "compression": "话题压缩", "interruption": "中断回件"}
AUTH = "/open-apis/auth/v3/tenant_access_token/internal"
SEND = "/open-apis/im/v1/messages?receive_id_type=chat_id"


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse 默认会回显传错的参数，可能含凭据。
        self.exit(2, "参数错误，请用 --help 查看用法。\n")


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def read_reminder(path, *, status=False):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o022 or info.st_size > 2048):
            raise ValueError
        raw = stream.read(2049)
    if len(raw) != info.st_size:
        raise ValueError
    item = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    if (type(item) is not dict or set(item) != {"schema", "id", "issuedAt", "expiresAt", "kind"}
            or item["schema"] != "zhan.feishu-reminder/v1"
            or type(item["id"]) is not str or not re.fullmatch("[0-9a-f]{64}", item["id"])
            or type(item["kind"]) is not str or item["kind"] not in KINDS
            or type(item["issuedAt"]) is not int or type(item["expiresAt"]) is not int
            or not 0 < item["issuedAt"] < item["expiresAt"] <= item["issuedAt"] + 300
            or item["kind"] != "approval" and item["expiresAt"] != item["issuedAt"] + 300):
        raise ValueError
    if not status:
        check_time(item)
    elif item["issuedAt"] > time.time():
        raise ValueError
    return item


def check_time(item):
    if not item["issuedAt"] <= time.time() < item["expiresAt"]:
        raise ValueError


def post(item, path, payload, token=None):
    # 只直连固定主机。http.client 不读代理、不跟随重定向、不自动重试。
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    body = json.dumps(payload, ensure_ascii=False).encode()
    check_time(item)
    with closing(http.client.HTTPSConnection("open.feishu.cn", timeout=10, context=context)) as conn:
        conn.connect()
        check_time(item)  # TLS 握手期间也可能过期。
        conn.request("POST", path, body, headers)
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError
        raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
        if type(data) is not dict or type(data.get("code")) is not int or data["code"] != 0:
            raise ValueError
        return data


def send(item, app_id, secret, chat):
    auth = post(item, AUTH, {"app_id": app_id, "app_secret": secret})
    token = auth.get("tenant_access_token")
    if type(token) is not str or not re.fullmatch(r"[!-~]{1,4096}", token):
        raise ValueError
    text = f"《绽》有一项{KINDS[item['kind']]}需要你核对。请在本机的「待我定」查看，飞书回复不会触发处理。"
    # 平台短期去重仅作补充。重新导出的时间戳不参与事件键。
    result = post(item, SEND, {
        "uuid": hashlib.sha256(("zhan.feishu.v1/" + item["id"]).encode()).hexdigest()[:48],
        "receive_id": chat, "msg_type": "text",
        "content": json.dumps({"text": text}, ensure_ascii=False),
    }, token)
    data = result.get("data")
    if (type(data) is not dict or data.get("chat_id") != chat
            or type(data.get("message_id")) is not str
            or not re.fullmatch(r"om_[a-zA-Z0-9_-]{8,128}", data["message_id"])):
        raise ValueError


def report(status, message, code=2, **fields):
    print(json.dumps(dict(status=status, message=message, **fields), ensure_ascii=False))
    return code


def configuration():
    return tuple(os.environ.get("FEISHU_" + key, "") for key in ("APP_ID", "APP_SECRET", "CHAT_ID"))


def target_tag(chat):
    return hashlib.sha256(chat.encode()).hexdigest()[:12]


def configuration_states(app, secret, chat):
    def state(value, pattern):
        if not value.strip():
            return "missing"
        return "present" if re.fullmatch(pattern, value) else "invalid"
    return dict(appState=state(app, r"cli_[a-zA-Z0-9_-]{1,128}"),
                secretState="present" if secret.strip() else "missing",
                chatState=state(chat, r"oc_[a-zA-Z0-9_-]{1,128}"))


def config_check(output):
    """A one-off projection. It never opens a reminder, journal or connection."""
    app, secret, chat = configuration()
    states = configuration_states(app, secret, chat)
    doc = dict(schema="zhan.feishu-config-check/v1", checkedAt=int(time.time()), connected=False, sent=False,
               chatTag=target_tag(chat) if states["chatState"] == "present" else None, **states)
    text = json.dumps(doc, separators=(",", ":"))
    if output is not None:
        if not output.is_absolute() or output.suffix != ".json" or output.parent.resolve(strict=True) != output.parent:
            raise ValueError
        directory = os.open(output.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(directory)
            if (info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700 or
                    not os.path.samestat(info, output.parent.lstat())):
                raise ValueError
            fd = os.open(output.name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=directory)
            with os.fdopen(fd, "w", encoding="ascii") as stream:
                stream.write(text + "\n")
        finally:
            os.close(directory)
    print(text)
    return 0


def local_status(directory, name, kind):
    """Only interpret the helper's complete private two-line journal.
    Never use this projection to authorize a send or to clear a reservation."""
    def unknown():
        return report("unknown", "本机记录未核对，请人工确认，勿重发。未联网或发送。", 0)
    try:
        before = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return report("unknown", "未查到本机占位，发送结果未核对。未联网或发送。", 0)
    if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.geteuid()
            or stat.S_IMODE(before.st_mode) != 0o600 or before.st_nlink != 1
            or not 0 < before.st_size <= 256):
        return unknown()
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            if not os.path.samestat(before, os.fstat(fd)):
                return unknown()
            raw = stream.read(257)
        after = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except OSError:
        return unknown()
    if (not os.path.samestat(before, after) or before.st_ctime_ns != after.st_ctime_ns
            or len(raw) != before.st_size):
        return unknown()
    match = re.fullmatch(rb"reserved ([1-9][0-9]{0,11}) [a-f0-9]{12} ([a-z]+)\n"
                         rb"(?:confirmed ([1-9][0-9]{0,11})\n)?", raw)
    if not match or match[2] != kind.encode("ascii"):
        return unknown()
    reserved, now = int(match[1]), time.time()
    if reserved > now:
        return unknown()
    if match[3] is None:
        return report("reserved", "本机已占位，尚未核对到接口确认。请人工核对飞书，勿重发。", 0)
    if not reserved <= int(match[3]) <= now:
        return unknown()
    return report("confirmed", "本机记录显示飞书接口已确认接收，不代表已读、审批或处理。", 0)


def run(args, directory):
    info = os.fstat(directory)
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError
    item = read_reminder(args.reminder, status=args.status)
    name = item["id"] + ".log"
    if args.status:
        return local_status(directory, name, item["kind"])
    # 移除或切换当前配置不改变上次已占位的事实。
    try:
        os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        return report("reserved", "此项已有发送记录，未重发。请人工核对。")
    app_id, secret, chat = configuration()
    ready = all(value == "present" for value in configuration_states(app_id, secret, chat).values())
    if not ready:
        return report("unbound", "飞书配置未齐或编号格式无效，未发送。", 2 if args.send_once else 0)
    tag = target_tag(chat)
    if not args.send_once:
        return report("offline", "配置齐全，未联网核验，未发送。", 0, chatTag=tag, kind=item["kind"])
    if args.expect_chat_tag != tag:
        return report("mismatch", "请先独立核对目标群标签，未发送。")

    # 独占新建并先落盘，空文件或残行也永久占位。不得依赖最后一行判断能否重试。
    try:
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
    except FileExistsError:
        return report("reserved", "此项已有发送记录，未重发。请人工核对。")
    try:
        with os.fdopen(fd, "a", encoding="ascii") as journal:
            journal.write(f"reserved {int(time.time())} {tag} {item['kind']}\n")
            journal.flush()
            os.fsync(fd)
            os.fsync(directory)
            send(item, app_id, secret, chat)
            journal.write(f"confirmed {int(time.time())}\n")
            journal.flush()
            os.fsync(fd)
    except (Exception, KeyboardInterrupt):
        return report("unknown", "未取得完整确认，已禁止重发。请人工核对飞书。", 3)
    return report("confirmed", "飞书接口已确认接收提醒，处理结果仍以本机为准。", 0, chatTag=tag)


def main(argv=None):
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                    allow_abbrev=False)
    parser.add_argument("--check-config", action="store_true", help="仅核对本次注入的配置，不联网，不发送")
    parser.add_argument("--report", type=Path, help="供 --check-config 新建自查 JSON，须绝对路径")
    parser.add_argument("--reminder", metavar="FILE")
    parser.add_argument("--state", metavar="OWNER_DIR", type=Path)
    parser.add_argument("--status", action="store_true", help="仅查本机记录，不读飞书配置、联网或补发")
    parser.add_argument("--send-once", action="store_true")
    parser.add_argument("--expect-chat-tag")
    args = parser.parse_args(argv)
    if args.check_config:
        if (args.status or args.send_once or args.expect_chat_tag is not None or
                args.reminder is not None or args.state is not None):
            return report("invalid", "自查不能附带提醒、记录或发送参数。")
        try:
            return config_check(args.report)
        except FileExistsError:
            return report("invalid", "自查文件已存在，请换用新文件名。没有覆盖原件。")
        except (ValueError, OSError, RuntimeError):
            return report("invalid", "请核对本人私有目录权限和新建 JSON 文件的绝对路径。")
    if args.report is not None or args.reminder is None or args.state is None:
        return report("invalid", "请指定提醒文件与本人私有目录。--report 仅供自查使用。")
    if args.status and (args.send_once or args.expect_chat_tag is not None):
        return report("invalid", "只读查询不能附带发送参数。")
    try:
        directory = os.open(args.state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            return run(args, directory)
        finally:
            os.close(directory)
    except (Exception, KeyboardInterrupt):
        return report("invalid", "请检查本人私有目录、提醒文件和有效期，操作未完成。")


if __name__ == "__main__":
    sys.exit(main())
