import sys,json
from stage_e.continuity.verify import run_measured
for i in range(36):
    r=run_measured([sys.executable,'-I','-B','-c','print(1)'])
    print(json.dumps({k:r[k] for k in ['wall_ms','exit_code','peak_tree_rss_bytes','peak_tree_processes','children_maxrss_bytes','cpu_ms']}))
