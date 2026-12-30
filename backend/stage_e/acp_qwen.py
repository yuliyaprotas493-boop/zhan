"""Pinned official Qwen Code over ACP v1. No account, tools, extensions or network."""
from hashlib import file_digest
import json
from pathlib import Path
import tarfile

from .acp_local_provider import MODEL, engine, require, validate_question

AGENT={"name":"qwen-code","title":"Qwen Code","version":"0.34.0"}
ROUTE="$runtime|openai|"+MODEL+"(openai)"
ARCHIVE=Path("/qwen-code.tgz")
PIN="fc933bb3ccbcdc6fcb1a50fe7ba4eca37d75f2e39a13e0af0f0b6828e39f7d78"
SIZE=57023317
SYSTEM="仅根据用户原话给出一条简短中文答复，不使用工具，不读取文件，不添加解释。"
_EXCLUDE=("edit","get_goal","notebook_edit","read_file","run_shell_command","update_goal",
          "ask_user_question","enter_plan_mode","exit_plan_mode","skill","task_stop","tool_call","tool_search")


def launch(server):
    # Read the signed release only inside the ephemeral /tmp of the isolated
    # client. Never run a package manager, lifecycle script or existing profile.
    with ARCHIVE.open("rb") as f:
        require(file_digest(f,"sha256").hexdigest()==PIN)
        f.seek(0)
        with tarfile.open(fileobj=f,mode="r:gz") as package:
            rows=package.getmembers()
            require(len(rows)==2912 and sum(r.size for r in rows)==176481623 and
                    all(r.name.startswith("package/") and ".." not in Path(r.name).parts
                        and (r.isfile() or r.isdir()) for r in rows))
            package.extractall("/tmp",members=rows,filter="data")
    env=dict(OPENAI_API_KEY=server.nonce,OPENAI_BASE_URL=f"http://127.0.0.1:{server.server_port}/v1",
             OPENAI_MODEL=MODEL,NO_COLOR="1")
    return ["/bin/node","/tmp/package/cli-entry.js","--acp","--bare","--auth-type","openai",
            "--model",MODEL,"--approval-mode","default","--max-session-turns","1","--system-prompt",SYSTEM,
            "--max-tool-calls","0","--core-tools","none","--exclude-tools",*_EXCLUDE,"--no-telemetry"],env


def bound(options):
    actual={item["id"]:item["currentValue"] for item in options}
    return len(options)==3 and actual==dict(mode="default",model=ROUTE,workflow_mode="off")


def messages(raw,question):
    """Preserve both agent reminders as user-role content and the exact final question."""
    data=json.loads(raw.decode(),object_pairs_hook=engine._unique)
    # The client asks for a higher ceiling. Only the local provider's own
    # cap (64) reaches the engine. A single advertised tool rejects the call.
    require(type(data) is dict and set(data)=={"model","max_tokens","messages","stream","stream_options"}
            and data["model"]==MODEL and type(data["max_tokens"]) is int and data["max_tokens"]==32768
            and data["stream"] is True and data["stream_options"]=={"include_usage":True}
            and data["stream_options"]["include_usage"] is True and type(data["messages"]) is list)
    system,user=data["messages"]
    require(system==dict(role="system",content=SYSTEM) and type(user) is dict and
            set(user)=={"role","content"} and user["role"]=="user" and type(user["content"]) is list)
    first,policy,last=user["content"]
    require(last==dict(type="text",text=validate_question(question)))
    context=[]
    for part,marker in ((first,"Today's date is "),(policy,"Effective permissions ")):
        require(type(part) is dict and set(part)=={"type","text"} and part["type"]=="text")
        value=part["text"]
        require(type(value) is str and len(value.encode())<=2048 and engine._role(value)==value and
                value.startswith("<system-reminder>\n"+marker) and value.endswith("</system-reminder>") and
                value.count("<system-reminder>")==value.count("</system-reminder>")==1)
        context.append(value)
    require("Qwen Code version: "+AGENT["version"] in context[0])
    return SYSTEM,tuple(context)
