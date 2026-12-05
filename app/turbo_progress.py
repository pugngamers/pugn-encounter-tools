"""Low-overhead, responsive hunt monitor. Updates once per supervisor sample."""
from __future__ import annotations
import time
from turbo_common import read_json


def elapsed(seconds):
    h,r=divmod(max(0,int(seconds)),3600); m,s=divmod(r,60)
    return f'{h:02d}:{m:02d}:{s:02d}'


def phase_detail(status):
    if status.startswith('Rare'): return 'A target was found. The winner is handling the encounter; other workers are stopping.'
    if status.startswith('Verifying'): return 'Checking the saved Pokémon and existing collection before making any replacement.'
    if status.startswith('Reopening'): return 'Returning to your main game. Your verified result will appear there.'
    if status.startswith('Stopping'): return 'Waiting for workers to exit safely. Please do not force-close the application.'
    if status.startswith('Optimizing'): return 'Testing worker counts. Every encounter during calibration counts toward the hunt.'
    if status.startswith('Starting'): return 'Preparing the saved game and background workers.'
    if status.startswith('Worker'): return 'Some workers failed. Remaining workers may continue; diagnostic logs are retained.'
    return 'Running without game windows. A desired shiny or perfect-IV encounter ends this hunt.'


class Progress:
    def __init__(self, folder):
        import tkinter as tk
        from tkinter import ttk
        from responsive_ui import place_window,touch_styles
        self.folder=folder; self.stopped=False; self.finishing=False
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError,OSError): pass
        self.root=tk.Tk(); self.root.title('PokéBot Turbo • Hunt in progress'); touch_styles(self.root)
        self.root.resizable(True,True); self.root.protocol('WM_DELETE_WINDOW',self.stop)
        frame=ttk.Frame(self.root,padding=14); frame.pack(fill='both',expand=True)
        config=read_json(folder/'config.json') or {}
        targets=config.get('targets'); target_text=('All shiny species' if targets is None else ', '.join(targets) if targets else 'Perfect IVs only')
        if len(target_text)>120: target_text=f'{len(targets)} selected species'
        self.title=ttk.Label(frame,text=config.get('mode','Background hunt'),style='Title.TLabel'); self.title.pack(anchor='w')
        self.target=ttk.Label(frame,text=target_text+' • Always keep 6×31 IVs',justify='left',wraplength=350); self.target.pack(anchor='w',fill='x',pady=(0,8))
        self.state=tk.StringVar(value='Starting background hunt…'); self.detail=tk.StringVar(value=phase_detail(self.state.get()))
        self.state_label=ttk.Label(frame,textvariable=self.state,style='Section.TLabel',wraplength=350); self.state_label.pack(anchor='w',fill='x')
        self.detail_label=ttk.Label(frame,textvariable=self.detail,justify='left',wraplength=350); self.detail_label.pack(anchor='w',fill='x',pady=(0,8))
        self.time=tk.StringVar(value='00:00:00'); self.total=tk.StringVar(value='0'); self.unique=tk.StringVar(value='0 unique PIDs')
        metrics=ttk.Frame(frame); metrics.pack(fill='x'); metrics.columnconfigure((0,1),weight=1)
        for i,(label,var) in enumerate((('Elapsed time',self.time),('Encounters',self.total))):
            ttk.Label(metrics,text=label).grid(row=0,column=i,sticky='w',padx=3)
            ttk.Label(metrics,textvariable=var,font=('Segoe UI',22,'bold')).grid(row=1,column=i,sticky='w',padx=3)
        ttk.Label(frame,textvariable=self.unique).pack(anchor='w',pady=(3,4))
        self.efficiency=tk.StringVar(value="Measuring encounter efficiency…")
        ttk.Label(frame,textvariable=self.efficiency,justify='left',wraplength=350).pack(anchor='w',fill='x',pady=(0,8))
        self.button=ttk.Button(frame,text='Stop hunt safely',style='Touch.TButton',command=self.stop); self.button.pack(side='bottom',fill='x')
        frame.bind('<Configure>',lambda e:[w.configure(wraplength=max(80,e.width-30)) for w in (self.target,self.state_label,self.detail_label)])
        self.root.update_idletasks(); place_window(self.root,(max(410,self.root.winfo_reqwidth()),max(340,self.root.winfo_reqheight()+20)))
        self.pump()
    def stop(self):
        if not self.stopped and not self.finishing:
            (self.folder/'stop').touch(); self.stopped=True
            self.button.state(['disabled']); self.state.set('Stopping safely…'); self.detail.set(phase_detail(self.state.get()))
    def update(self,seconds,total,unique,status,*,rate=None,eligible=None,duplicates=None,workers=None,diagnostics=None):
        self.time.set(elapsed(seconds)); self.total.set(f'{total:,}'); self.unique.set(f'{unique:,} unique PIDs')
        if rate is not None:
            ratio=100*duplicates/max(1,total)
            detail=f"{rate:,} eligible PIDs/min • {eligible:,} eligible total\n{ratio:.1f}% duplicate attempts • {workers} workers"
            if diagnostics:
                values=[v["fps"] for v in diagnostics.get("workers",{}).values() if isinstance(v.get("fps"),(int,float))]
                if values:detail+=f"\n{sum(values):,.0f} aggregate FPS • {min(values):,.0f} slowest"
                temp=diagnostics.get("temperature_c")
                if temp is not None:detail+=f" • CPU {temp:.0f}°C"
                if diagnostics.get("thermal_cap") is not None:detail+=" • thermal cap active"
            self.efficiency.set(detail)
        if status.startswith(('Rare','Verifying','Reopening')):
            self.finishing=True; self.button.state(['disabled'])
        if self.stopped and not self.finishing: status='Stopping safely…'
        self.state.set(status); self.detail.set(phase_detail(status))
    def pump(self): self.root.update_idletasks(); self.root.update()
    def hide(self): self.root.withdraw(); self.pump()
    def show(self): self.root.deiconify(); self.pump()
    def close(self): self.root.destroy()
