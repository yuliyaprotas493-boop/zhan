"""Reap this test command's orphaned descendants on Linux. Never touch other sessions."""
import ctypes,os,sys,subprocess,time
if ctypes.CDLL(None,use_errno=True).prctl(36,1,0,0,0):raise OSError(ctypes.get_errno())
p = subprocess.Popen(sys.argv[1:])
while True:
    try:
        pid,status=os.waitpid(-1,0)
    except ChildProcessError:break
    if pid==p.pid:
        p.returncode=os.waitstatus_to_exitcode(status)
sys.exit(p.returncode)
