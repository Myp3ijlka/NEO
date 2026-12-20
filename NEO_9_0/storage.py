"""Atomic versioned persistence; recover unfinished deterministic runs by replay."""
import copy,csv,errno,gzip,json,os,tempfile,time
from pathlib import Path
from memory import fresh
VERSION='9.0'
def read(p):
    p=Path(p)
    op=gzip.open if p.suffix=='.gz' else open
    with op(p,'rt',encoding='utf-8') as f:return json.load(f)
# Windows can temporarily refuse replacement when another process has the
# destination open without DELETE sharing (scanner, sync client, viewer).
# Never delete the valid destination as a fallback.
RETRY_DELAYS=(.05,.10,.20,.40,.80,1.,1.,1.,1.,1.)
def retry_io(fn,*args,**kwargs):
    for delay in (*RETRY_DELAYS,None):
        try:return fn(*args,**kwargs)
        except OSError as exc:
            transient=isinstance(exc,PermissionError) or getattr(exc,'winerror',None) in (5,32,33) or exc.errno==errno.EBUSY
            if not transient or delay is None:raise
            time.sleep(delay)
def remove(p):
    retry_io(Path(p).unlink,missing_ok=True)
def atomic_write(p,writer):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix=p.name+'.',suffix='.tmp',dir=p.parent)
    tmp=Path(name)
    try:
        with os.fdopen(fd,'wb') as raw:
            writer(raw)
            raw.flush();os.fsync(raw.fileno())
        retry_io(os.replace,tmp,p)
    finally:
        # A failed cleanup must not mask the real storage failure.
        try:tmp.unlink(missing_ok=True)
        except OSError:pass
def save(p,obj):
    p=Path(p)
    def write(raw):
        data=json.dumps(obj,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
        if p.suffix=='.gz':
            with gzip.GzipFile(fileobj=raw,mode='wb',mtime=0) as f:f.write(data)
        else:raw.write(data)
    atomic_write(p,write)
def write_exports(path,after):
    save(path/'memory.json',after)
    series=after.get('series',[])
    if series:
        import io
        def writer(raw):
            buf=io.StringIO(newline='')
            cw=csv.DictWriter(buf,fieldnames=list(series[-1]));cw.writeheader();cw.writerows(series)
            raw.write(buf.getvalue().encode('utf-8'))
        atomic_write(path/'statistics.csv',writer)
class Repository:
    def __init__(self,path):
        self.path=Path(path);self.path.mkdir(parents=True,exist_ok=True)
        self.history=self.path/'history'
        self.pending=self.path/'in_progress.json'
        self.memfile=self.path/'memory.json'
        self.baseline=self.path/'baseline.json'
    def files(self):return sorted(self.history.glob('life_*.json.gz'))
    def state(self):
        files=self.files()
        if files:
            serial=int(files[-1].name.split('.')[0].split('_')[1])
            if self.memfile.exists():
                try:
                    m=read(self.memfile)
                    if m.get('version')==VERSION and m.get('number')==serial:return m
                except (ValueError,OSError):pass
            archived=read(files[-1])
            if archived.get('version')!=VERSION:
                raise ValueError('Use output_v90; do not mix histories from older versions.')
            return archived['after']
        if self.baseline.exists():
            base=read(self.baseline)
            if base.get('version')!=VERSION:raise ValueError('Invalid 9.0 baseline.')
            return base
        # Never import 7.x, even if a user points to an old folder.
        if self.memfile.exists() and read(self.memfile).get('version')!=VERSION:
            raise ValueError('Use output_v90 and the explicit 8.0 import.')
        return {'version':VERSION,'number':0,'agents':[fresh(),fresh()],'series':[]}
    def initialize_from_v80(self,source):
        """One-time read-only migration of the last committed 8.0 lives."""
        if self.baseline.exists() or self.files() or self.pending.exists() or self.memfile.exists():return False
        source=Path(source)
        if not source.exists():return False
        if source.resolve()==self.path.resolve():raise ValueError('Source and destination must differ.')
        if (source/'session.lock').exists():
            raise ValueError('Close source NEO before import. Do not remove its lock while running.')
        history=sorted((source/'history').glob('life_*.json.gz'))
        latest=int(history[-1].name.split('.')[0].split('_')[1]) if history else None
        saved=source/'memory.json';state=read(saved) if saved.exists() else None
        if history and (state is None or state.get('number')!=latest):
            archived=read(history[-1])
            if archived.get('version') not in ('8.0','8.1'):raise ValueError('Expected NEO 8.0 or 8.1 archive.')
            state=archived['after']
        if state is None:raise ValueError('No committed source memory found.')
        number=state.get('number')
        if state.get('version') not in ('8.0','8.1') or type(number) is not int or number<0 or len(state.get('agents',[]))!=2:
            raise ValueError('Invalid source memory.')
        if any(m.get('lives')!=number or not all(k in m for k in ('production','transitions','incidents','survival','inbox','social')) for m in state['agents']):
            raise ValueError('Source memory is incomplete; import stopped.')
        from memory import Memory
        base=dict(version=VERSION,number=number,agents=[Memory(m).data for m in state['agents']],series=[],
                  lineage={'source_version':state['version'],'source_lives':number,'source':'committed memory only'})
        save(self.baseline,base)
        print(f'NEO 9.0: imported committed memory after {number} lives; new history is separate.',flush=True)
        return True
    def start(self,seed=None,limit=500,mode='planner',curious=True,social=True):
        from world import World
        state=self.state()
        if self.pending.exists():
            spec=read(self.pending)
            if spec['number']<=state['number']:
                # The archive is the transaction's authoritative completion
                # marker. Repair any export interrupted after its creation.
                write_exports(self.path,state)
                remove(self.pending)
            elif spec['number']==state['number']+1:
                if spec.get('version')!=VERSION:raise ValueError('Checkpoint belongs to another version.')
                w=World(spec['seed'],spec['before'],**spec['options'])
                for _ in range(spec['tick']):
                    if not w.step():raise ValueError('Checkpoint extends beyond a terminal tick.')
                return w,spec
            else:raise ValueError('Checkpoint does not match saved lineage.')
        number=state['number']+1
        spec=dict(version=VERSION,number=number,seed=seed if seed is not None else 8000000+number,
                  options=dict(limit=limit,mode=mode,curious=curious,social=social),before=state['agents'],tick=0)
        save(self.pending,spec)
        return World(spec['seed'],spec['before'],**spec['options']),spec
    def mark(self,w,spec):
        updated=dict(spec,tick=w.tick)
        save(self.pending,updated)
        spec['tick']=w.tick
    def commit(self,w,spec):
        if not w.done:raise ValueError('Life is still running; checkpoint rather than commit.')
        number=spec['number'];f=self.history/f'life_{number:06d}.json.gz'
        current=self.state()
        summary=w.summary();summary['controller_version']=VERSION
        if current['number']==number and f.exists():
            # A previous commit may have written the immutable history, but
            # failed replacing memory/statistics. Finish exactly that commit.
            archived=read(f)
            if archived.get('version')!=VERSION or archived.get('number')!=number or archived.get('summary',{}).get('seed')!=w.seed or archived.get('summary',{}).get('ticks')!=w.tick:
                raise ValueError('Existing archive does not match the current life.')
            after=archived['after']
        else:
            if current['number']+1!=number:raise ValueError('Another process has already saved this life.')
            row=dict(number=number,seed=w.seed,ticks=w.tick,neo=summary['survival'][0],
                     anderson=summary['survival'][1],end=summary['termination'],
                     warehouses_producing=len(summary['produced']),
                     warehouses_stocked=len({tuple(p) for d in summary['deposits'] for p,_ in d}))
            series=current.get('series',[])+[row]
            agents=[copy.deepcopy(m.data) for m in w.memory]
            for a in agents:a['lives']+=1
            after=dict(version=VERSION,number=number,agents=agents,series=series,
                       lineage=current.get('lineage',{'source_version':None,'source_lives':0}))
            save(f,dict(version=VERSION,number=number,summary=summary,frames=w.frames,after=after))
        write_exports(self.path,after)
        remove(self.pending)
        return f
class Lock:
    """Atomic lock; stale PID detected for interrupted runs on Windows/Linux."""
    def __init__(self,dir):self.p=Path(dir)/'session.lock'
    def __enter__(self):
        if self.p.exists():
            try:pid=int(self.p.read_text())
            except ValueError:raise RuntimeError('Empty session lock; retry or remove only if no run is active.')
            try:
                if os.name=='nt':
                    import ctypes
                    dll=ctypes.WinDLL('kernel32',use_last_error=True)
                    dll.OpenProcess.restype=ctypes.c_void_p
                    dll.CloseHandle.argtypes=[ctypes.c_void_p]
                    h=dll.OpenProcess(0x1000,0,pid)
                    if h:dll.CloseHandle(h);raise RuntimeError('Another session is active.')
                    if ctypes.get_last_error()!=87:raise RuntimeError('Cannot verify session lock.')
                else:
                    os.kill(pid,0);raise RuntimeError('Another session is active.')
            except ProcessLookupError:pass
            self.p.unlink(missing_ok=True)
        fd=os.open(self.p,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
        with os.fdopen(fd,'w') as f:f.write(str(os.getpid()))
        return self
    def __exit__(self,*args):self.p.unlink(missing_ok=True)
