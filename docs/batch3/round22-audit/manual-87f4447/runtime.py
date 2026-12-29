"""Single standard offline file hash; keep generated material separate from any project."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib,sys,subprocess
kit=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(kit/"backend"))
from stage_e import execution
print("Rust",hashlib.sha256(execution.RUNTIME_BIN.read_bytes()).hexdigest())
print("States",subprocess.check_output(["ps","-e","-o","state="],text=True).split().count('Z'),"zombies")
with TemporaryDirectory(dir=Path(__file__).parent) as temp:
    ws=Path(temp)/"candidate"
    ws.mkdir()
    (ws/".material").write_bytes("演练".encode())
    spec=dict(capabilityId="fn.sha256",input=dict(path=".material"),outputs=["result.txt"],saveOutput="result.txt")
    state=Path(temp)/"runtime"
    inv="i-00000000000000000000000000000086"
    result=execution.invoke(inv,spec,ws,state)
    print("Response",result)
    print("Receipt exists",execution.read_receipt(inv,state) is not None,"output exists",(ws/"result.txt").exists())
