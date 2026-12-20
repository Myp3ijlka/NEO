"""Tk viewer; speed only changes how many engine ticks run per callback."""
import json,time
import tkinter as tk
from tkinter import ttk,messagebox
from storage import Repository,Lock,read
from experiment import advance
NAMES=('Нео','Андерсон')
BG='#16202c'
class App:
    def __init__(self,root,repo,limit):
        self.root=root;self.repo=repo;self.limit=limit
        self.world=None;self.spec=None;self.play=False;self.frames=[];self.left=0
        self.replay=False;self.changing=False
        root.title('НЕО 9.0 | лаборатория (hotfix 1)')
        root.minsize(910,560)
        bar=ttk.Frame(root,padding=6);bar.pack(fill='x')
        for title,fn in [('Новая / продолжить',self.new),('▶ / ⏸',self.toggle),
                         ('Один такт',self.single),('История',self.history)]:
            ttk.Button(bar,text=title,command=fn).pack(side='left',padx=3)
        self.speed=tk.StringVar(value='1')
        ttk.Combobox(bar,textvariable=self.speed,values=('1','2','5','10','50','макс'),width=6,state='readonly').pack(side='left')
        ttk.Label(bar,text='  жизней:').pack(side='left')
        self.series=tk.StringVar(value='100')
        ttk.Entry(bar,width=5,textvariable=self.series).pack(side='left')
        ttk.Button(bar,text='Автосерия',command=self.start_series).pack(side='left')
        middle=ttk.Panedwindow(root,orient='horizontal');middle.pack(fill='both',expand=True)
        self.canvas=tk.Canvas(middle,bg=BG,width=450,height=450,highlightthickness=0)
        middle.add(self.canvas,weight=1)
        panel=ttk.Frame(middle);middle.add(panel,weight=1)
        self.label=ttk.Label(panel,text='Открой жизнь или историю.',wraplength=430);self.label.pack(fill='x',padx=6,pady=4)
        self.text=tk.Text(panel,width=57,wrap='word',font=('TkFixedFont',10))
        sc=ttk.Scrollbar(panel,orient='vertical',command=self.text.yview);self.text.configure(yscrollcommand=sc.set)
        sc.pack(side='right',fill='y');self.text.pack(fill='both',expand=True)
        self.slider=tk.Scale(root,from_=0,to=0,orient='horizontal',label='Такт истории',command=self.scrub)
        self.slider.pack(fill='x')
        self.slider.bind('<ButtonPress-1>',lambda _e:setattr(self,'play',False))
        self.slider.bind('<KeyPress>',lambda _e:setattr(self,'play',False))
        self.canvas.bind('<Configure>',lambda _e:self.render(self.slider.get()))
        root.protocol('WM_DELETE_WINDOW',self.close);root.after(35,self.loop)
    def close(self):
        self.play=False
        try:
            if self.world:self.repo.mark(self.world,self.spec)
        except (OSError,ValueError,RuntimeError) as e:
            messagebox.showerror('Нео',f'Не удалось сохранить контрольную точку. Окно оставлено открытым. Повтори закрытие после освобождения файла.\n{e}')
            return
        self.root.destroy()
    def new(self):
        self.play=False;self.replay=False
        if not self.world:self.world,self.spec=self.repo.start(limit=self.limit)
        self.frames=self.world.frames;self.select_latest()
    def start_series(self):
        try:
            n=int(self.series.get())
            if not 1<=n<=10000:raise ValueError
        except ValueError:
            messagebox.showerror('Автосерия','Введи число жизней от 1 до 10 000.');return
        self.new();self.left=n;self.play=True
    def toggle(self):
        if (self.world is not None or self.replay or self.left):self.play=not self.play
    def single(self):
        self.play=False
        if self.replay:self.slider.set(min(len(self.frames)-1,self.slider.get()+1))
        elif self.world:self.batch(1)
    def select_latest(self):
        self.changing=True
        self.slider.configure(to=max(0,len(self.frames)-1));self.slider.set(max(0,len(self.frames)-1))
        self.changing=False;self.render(self.slider.get())
    def batch(self,count,budget=None):
        if not self.world:return
        start=time.monotonic()
        if self.world.tick and self.world.tick%25==0 and self.spec['tick']<self.world.tick:
            self.repo.mark(self.world,self.spec)
        for _ in range(count):
            if budget is not None and time.monotonic()-start>=budget:break
            if self.world.done:break
            advance(self.world)
            if self.world.tick%25==0:self.repo.mark(self.world,self.spec)
        self.frames=self.world.frames
        if self.world.done:
            name=self.repo.commit(self.world,self.spec).name;self.world=None
            self.left=max(0,self.left-1)
            if self.left:
                self.world,self.spec=self.repo.start(limit=self.limit)
                self.frames=self.world.frames
            else:self.play=False;self.root.title('НЕО 9.0 | '+name)
        self.select_latest()
    def loop(self):
        try:
            if self.play and self.replay:
                last=len(self.frames)-1
                n=10 if self.speed.get()=='макс' else int(self.speed.get())
                self.slider.set(min(last,self.slider.get()+n))
                if self.slider.get()>=last:self.play=False
            elif self.play and self.left and self.world is None:
                self.world,self.spec=self.repo.start(limit=self.limit)
                self.frames=self.world.frames
                self.select_latest()
            elif self.play and self.world:
                # Small batches keep pause responsive even for fast settings.
                setting=self.speed.get()
                self.batch({'1':1,'2':2,'5':3,'10':5,'50':10,'макс':16}[setting],budget=.12)
        except (OSError,ValueError,RuntimeError) as e:
            self.play=False;messagebox.showerror('Нео',str(e))
        self.root.after(195 if self.speed.get()=='1' else 12,self.loop)
    def history(self):
        self.play=False
        popup=tk.Toplevel(self.root);popup.title('Архив жизней')
        box=tk.Listbox(popup,width=50,height=18);box.pack(fill='both',expand=True,padx=10,pady=10)
        files=list(reversed(self.repo.files()))
        if self.repo.path.name=='output_v90':files+=list(reversed(sorted((self.repo.path.parent/'output_v81'/'history').glob('life_*.json.gz'))))
        for f in files:box.insert('end',f'{f.parent.parent.name} | {f.name}')
        def select(_=None):
            if not box.curselection():return
            d=read(files[box.curselection()[0]]);self.frames=d['frames'];self.replay=True
            self.slider.configure(to=len(self.frames)-1);self.slider.set(0);self.render(0);popup.destroy()
        box.bind('<Double-Button-1>',select);ttk.Button(popup,text='Открыть',command=select).pack(pady=5)
    def scrub(self,n):
        if not self.changing:self.render(int(float(n)))
    def render(self,idx):
        if not self.frames:return
        f=self.frames[min(idx,len(self.frames)-1)]
        c=self.canvas;c.delete('all')
        sz=max(24,min(c.winfo_width(),c.winfo_height())//10-2)
        for y in range(10):
            for x in range(10):c.create_rectangle(x*sz+4,y*sz+4,(x+1)*sz+4,(y+1)*sz+4,outline='#324358')
        for (x,y),kind,n,cycle in f['stock']:
            color='#3a7160' if kind=='source' else ('#9b7940' if n>=3 else '#595268')
            c.create_rectangle(x*sz+7,y*sz+7,(x+1)*sz+1,(y+1)*sz+1,fill=color,outline='')
            c.create_text(x*sz+sz/2+4,y*sz+sz/2+1,text=str(n)+(f' ·{cycle}' if cycle else ''),fill='white')
        labels=[]
        for i,a in enumerate(f['agents']):
            x,y=a['pos'];o=x*sz+8+i*12;h=(y+1)*sz-7
            c.create_oval(o,h-10,o+10,h,fill=('#72d4ff','#ff997b')[i] if a['alive'] else '#999999',outline='')
            labels.append(f"{NAMES[i]}: сытость {a['sat']/100:.2f}, рюкзак {a['bag']}"+(' (погиб)' if not a['alive'] else ''))
        self.label.configure(text=f"Такт {f['t']} | "+' / '.join(labels))
        self.text.delete('1.0','end')
        for ev in f['events']:
            tr=ev['transition']
            self.text.insert('end',f"{NAMES[ev['agent']]}: {ev['origin']} → {ev['target']}  {ev['action']}  {'✓' if ev['ok'] else 'не удалось'}\n")
            self.text.insert('end',f"До: {tr['here']}; после: сытость {tr['sat_after']/100:.2f}; ошибка прогноза {tr['sat_error']/100:+.2f}\n")
            for opt in ev['decision'].get('candidates',[]):
                self.text.insert('end',f"  {opt['action']:8} {opt['score']:6.2f} | {' '.join(opt['routes'][0])}\n")
                part=opt['parts'][0]
                bite=part.get('first_bite')
                if bite:self.text.insert('end',f"    до первой еды: {bite['travel_and_other_ticks']} т., расход {bite['cost_before_bite']:.2f}, остаток {bite['sat_before_bite']:.2f}\n")
                self.text.insert('end',f"    расчёт: {part.get('alive_steps',0)} т., запас до еды {part.get('route_margin',0):.2f}, риск {part.get('learned_risk',0):+.2f}, информация {part.get('information',0):.2f}\n")
            before=tr.get('observed_before',[])
            self.text.insert('end',f"Что видел до хода: {before}\n\n")
def main(path,limit,source=None):
    repo=Repository(path)
    with Lock(repo.path):
        if source is not None:repo.initialize_from_v80(source)
        root=tk.Tk();App(root,repo,limit);root.mainloop()
