$ErrorActionPreference = 'Stop'
$runtimeRoot = Split-Path $PSScriptRoot
$runtimeTools = Get-Content -LiteralPath (Join-Path $runtimeRoot 'tools.json') -Raw | ConvertFrom-Json
$env:PATH = (Split-Path $runtimeTools.git) + ';' + (Split-Path $runtimeTools.node) + ';' + $env:PATH
$supervisor = @'
import ctypes,json,os,sys,time
from pathlib import Path
root=Path(sys.argv[1]); tools=json.loads((root/'tools.json').read_text())
sys.path.insert(0,str(Path(tools['controller_entry']).parent))
from runtime_env.state import Registry,lock,write_json
from runtime_env.resources import start_cluster
from runtime_env.services import process_birth,alive
from runtime_env.logs import redact
record=root/'launchers/postgres-scheduled-host.json'
owns_lock=False
try:
    with lock(root/'postgres-host.lock'):
        owns_lock=True
        start_cluster(Registry(root))
        pid=int((root/'postgres/postmaster.pid').read_text().splitlines()[0])
        identity={'pid':pid,'birth':process_birth(pid)}
        session=ctypes.c_ulong()
        if not ctypes.windll.kernel32.ProcessIdToSessionId(pid,ctypes.byref(session)):
            raise RuntimeError('Could not verify PostgreSQL session')
        if session.value!=0:
            raise RuntimeError('PostgreSQL still belongs to an interactive session')
        state={'state':'running','host_pid':os.getpid(),'postgres_pid':pid,'postgres_birth':identity['birth'],'session_id':session.value,'started_at':time.time()}
        write_json(record,state)
        while alive(identity):
            if int((root/'postgres/postmaster.pid').read_text().splitlines()[0])!=pid:
                raise RuntimeError('PostgreSQL process identity changed')
            time.sleep(2)
        raise RuntimeError('Owned PostgreSQL process exited')
except Exception as error:
    if owns_lock:
        write_json(record,{'state':'failed','host_pid':os.getpid(),'error_type':type(error).__name__,'at':time.time()})
    print(redact(str(error)),file=sys.stderr)
    sys.exit(1)
'@
& $runtimeTools.controller_python -c $supervisor $runtimeRoot 2> (Join-Path $PSScriptRoot 'postgres-scheduled-error.log')
exit $LASTEXITCODE
