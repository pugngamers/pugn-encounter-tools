"""Shared touch-friendly layout primitives. No emulator imports or background hooks."""
import tkinter as tk
from tkinter import ttk


def work_area(window):
    """Usable area of the window's monitor, in the process's coordinate system."""
    try:
        import ctypes as c
        from ctypes import wintypes as w
        class MonitorInfo(c.Structure):
            _fields_=[('cbSize',w.DWORD),('rcMonitor',w.RECT),('rcWork',w.RECT),('dwFlags',w.DWORD)]
        u=c.windll.user32
        u.MonitorFromWindow.argtypes=[w.HWND,w.DWORD]; u.MonitorFromWindow.restype=w.HANDLE
        u.GetMonitorInfoW.argtypes=[w.HANDLE,c.POINTER(MonitorInfo)]; u.GetMonitorInfoW.restype=w.BOOL
        m=MonitorInfo(); m.cbSize=c.sizeof(m)
        if u.GetMonitorInfoW(u.MonitorFromWindow(window.winfo_id(),2),c.byref(m)):
            r=m.rcWork; return r.left,r.top,r.right-r.left,r.bottom-r.top
    except (AttributeError,OSError,tk.TclError): pass
    return 0,0,window.winfo_screenwidth(),window.winfo_screenheight()


def fit_window(area, preferred, margin=32):
    x,y,aw,ah=area
    w=max(1,min(int(preferred[0]),aw-margin)); h=max(1,min(int(preferred[1]),ah-margin-28))
    return w,h,x+(aw-w)//2,y+(ah-h)//2


def place_window(window, preferred, parent=None):
    window.update_idletasks()
    w,h,x,y=fit_window(work_area(parent or window),preferred)
    # Tk negative offsets count from right/bottom, not absolute positions.
    # On Windows use native placement after mapping for monitors left of primary.
    window.geometry(f'{w}x{h}+{max(0,x)}+{max(0,y)}')
    if x<0 or y<0:
        try:
            import ctypes as c
            from ctypes import wintypes as t
            u=c.windll.user32; u.GetAncestor.argtypes=[t.HWND,t.UINT]; u.GetAncestor.restype=t.HWND
            u.SetWindowPos.argtypes=[t.HWND,t.HWND,c.c_int,c.c_int,c.c_int,c.c_int,t.UINT]
            window.update_idletasks(); hwnd=u.GetAncestor(window.winfo_id(),2)
            u.SetWindowPos(hwnd,None,x,y,0,0,0x0015)
        except (AttributeError,OSError,tk.TclError): pass
    return w,h


def touch_styles(window):
    style=ttk.Style(window)
    style.configure('Touch.TButton',padding=(12,10),font=('Segoe UI',11))
    style.configure('Primary.TButton',padding=(12,10),font=('Segoe UI',11,'bold'))
    style.configure('Touch.TCheckbutton',padding=(6,9),font=('Segoe UI',11))
    style.configure('Touch.TRadiobutton',padding=(6,9),font=('Segoe UI',11))
    style.configure('Touch.Vertical.TScrollbar',width=22,arrowsize=18)
    style.configure('Title.TLabel',font=('Segoe UI',16,'bold'))
    style.configure('Section.TLabel',font=('Segoe UI',11,'bold'))


def attach_scroll(canvas, body):
    """Route wheel events locally; never replace global or popup bindings."""
    canvas.configure(yscrollincrement=1)
    if not getattr(canvas, "_scroll_ready", False):
        canvas._scroll_ready=True
        canvas._wheel_remainder=0.0
        def region(_=None):
            if canvas.winfo_exists():
                canvas.configure(scrollregion=canvas.bbox("all") or (0,0,0,0))
        body.bind("<Configure>",region,add="+")
        canvas.bind("<Configure>",region,add="+")
        canvas.after_idle(region)
        def wheel(event):
            # Windows sends 120 per notch; precision devices can send fractions.
            # Aqua sends smaller native deltas; X11 emits button 4/5.
            button=getattr(event,"num",None)
            if button in (4,5):
                pixels=-48 if button==4 else 48
            else:
                delta=getattr(event,"delta",0)
                if not delta:return "break"
                scale=12 if canvas.tk.call("tk","windowingsystem")=="aqua" else 48/120
                amount=canvas._wheel_remainder-delta*scale
                pixels=int(amount)
                canvas._wheel_remainder=amount-pixels
            if pixels:canvas.yview_scroll(pixels,"units")
            return "break"
        def page(event):
            canvas.yview_scroll(-1 if event.keysym=="Prior" else 1,"pages")
            return "break"
        def reveal(event):
            w=event.widget
            if not w.winfo_ismapped():return
            top=w.winfo_rooty()-canvas.winfo_rooty()
            height=w.winfo_height()
            visible=canvas.winfo_height()
            if height>visible:return
            if top<0:canvas.yview_scroll(top-8,"units")
            elif top+height>visible:canvas.yview_scroll(top+height-visible+8,"units")
        canvas._scroll_handlers=(wheel,page,reveal)
    wheel,page,reveal=canvas._scroll_handlers
    def visit(w):
        # Nested scrolling controls retain their own native navigation.
        if isinstance(w,(tk.Listbox,tk.Text,ttk.Treeview,tk.Scrollbar,ttk.Scrollbar)):
            return
        if w is not canvas and getattr(w,"_scroll_ready",False):
            return
        if getattr(w,"_scroll_owner",None) is not canvas:
            w._scroll_owner=canvas
            for sequence in ("<MouseWheel>","<Button-4>","<Button-5>"):
                w.bind(sequence,wheel,add="+")
            for sequence in ("<Prior>","<Next>"):
                if not w.bind(sequence) and not isinstance(w,(tk.Entry,ttk.Entry,ttk.Combobox,tk.Spinbox,ttk.Spinbox,tk.Scale,ttk.Scale)):
                    w.bind(sequence,page,add="+")
            if w is not canvas:w.bind("<FocusIn>",reveal,add="+")
        for child in w.winfo_children():visit(child)
    visit(canvas)


class Sheet:
    """Resizable modal with scrollable content and always-visible action footer."""
    def __init__(self,parent,title,heading,subtitle='',preferred=(640,650)):
        self.box=tk.Toplevel(parent); self.box.withdraw(); self.box.title(title)
        self.box.transient(parent); touch_styles(self.box)
        self.box.columnconfigure(0,weight=1); self.box.rowconfigure(1,weight=1)
        header=ttk.Frame(self.box,padding=(16,10)); header.grid(row=0,column=0,sticky='ew')
        self.heading=ttk.Label(header,text=heading,style='Title.TLabel'); self.heading.pack(anchor='w')
        self.subtitle=ttk.Label(header,text=subtitle,justify='left'); self.subtitle.pack(anchor='w',fill='x')
        region=ttk.Frame(self.box); region.grid(row=1,column=0,sticky='nsew'); region.columnconfigure(0,weight=1); region.rowconfigure(0,weight=1)
        bg=ttk.Style(self.box).lookup('TFrame','background') or self.box.cget('background')
        self.canvas=tk.Canvas(region,highlightthickness=0,background=bg,width=1,height=1)
        self.canvas.grid(row=0,column=0,sticky='nsew')
        bar=ttk.Scrollbar(region,orient='vertical',command=self.canvas.yview,style='Touch.Vertical.TScrollbar'); bar.grid(row=0,column=1,sticky='ns')
        self.canvas.configure(yscrollcommand=bar.set)
        self.body=ttk.Frame(self.canvas,padding=(16,8)); self.item=self.canvas.create_window((0,0),window=self.body,anchor='nw')
        self.body.bind('<Configure>',lambda _: self.canvas.configure(scrollregion=self.canvas.bbox('all')))
        self.canvas.bind('<Configure>',self.resize)
        self.wraps=[]
        self.footer=ttk.Frame(self.box,padding=(12,8)); self.footer.grid(row=2,column=0,sticky='ew'); self.footer.columnconfigure(0,weight=1)
        self.actions=ttk.Frame(self.footer); self._buttons=[]
        self._footer_ready=False
        attach_scroll(self.canvas,self.body)
        self.box.bind('<Escape>',lambda _:self.box.destroy())
        self.preferred=preferred; self.parent=parent
    def resize(self,e):
        self.canvas.itemconfigure(self.item,width=max(1,e.width))
        self.subtitle.configure(wraplength=max(60,e.width-12))
        self.heading.configure(wraplength=max(60,e.width-12))
        for widget in self.wraps: widget.configure(wraplength=max(60,e.width-36))
        for widget in self.footer.winfo_children():
            if isinstance(widget,ttk.Label): widget.configure(wraplength=max(60,e.width-12))
    def label(self,text,section=False,**pack):
        w=ttk.Label(self.body,text=text,justify='left',style='Section.TLabel' if section else 'TLabel',wraplength=400)
        w.pack(anchor='w',fill='x',**pack); self.wraps.append(w); return w
    def button(self,text,command,primary=False):
        w=ttk.Button(self.actions,text=text,command=command,style='Primary.TButton' if primary else 'Touch.TButton')
        self._buttons.append(w); w.pack(fill='x',pady=2); return w
    def show(self):
        attach_scroll(self.canvas,self.body)
        if not self._footer_ready:
            self.actions.pack(fill='x'); self._footer_ready=True
        self.box.update_idletasks()
        _,_,aw,ah=work_area(self.parent)
        # Two or three buttons side by side on short landscape displays, only if they fit.
        if ah<580 and sum(w.winfo_reqwidth()+4 for w in self._buttons)<min(aw-70,self.preferred[0]-24):
            for w in self._buttons: w.pack_forget(); w.pack(side='left',fill='x',expand=True,padx=2)
        place_window(self.box,self.preferred,self.parent); self.box.deiconify(); self.box.grab_set(); self.box.focus_set()
    def wait(self):
        self.show(); self.box.wait_window()
