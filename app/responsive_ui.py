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


def _wheel_router(top):
    """One local pre-class wheel route per toplevel, including focus-delivered events."""
    if hasattr(top,"_wheel_route"):return top._wheel_route
    tag="PugNWheel:"+str(top)
    canvases=[]
    def visible(w):
        try:return bool(w.winfo_exists() and w.winfo_ismapped())
        except tk.TclError:return False
    def route(event):
        try:
            # Windows may address wheel messages to the focused control or the
            # toplevel, not the widget beneath the touchpad pointer.
            x,y=event.x_root,event.y_root
            def contains(w):
                return visible(w) and w.winfo_rootx()<=x<w.winfo_rootx()+w.winfo_width() and w.winfo_rooty()<=y<w.winfo_rooty()+w.winfo_height()
            target=top.winfo_containing(x,y)
            # Embedded canvas windows can be reported as the canvas itself by
            # Tk, particularly with a modal grab. Walk the visible child
            # geometry for native scrolling controls before routing the page.
            # Usually Tk already returns the actual child. Only walk the
            # embedded geometry when the target could conceal a native list.
            if contains(top) and not isinstance(target,(tk.Listbox,tk.Text,ttk.Treeview)):
                def nested(w):
                    if not contains(w):return None
                    if isinstance(w,(tk.Listbox,tk.Text,ttk.Treeview)):return w
                    for child in reversed(w.winfo_children()):
                        if child.winfo_toplevel()==top:
                            hit=nested(child)
                            if hit is not None:return hit
                    return None
                for canvas in canvases:
                    if contains(canvas):
                        hit=nested(canvas)
                        if hit is not None:target=hit;break
            if target is None or target.winfo_toplevel()!=top:
                target=event.widget if isinstance(event.widget,tk.Misc) and event.widget.winfo_toplevel()==top else None
            if target is None:return None
            current=target
            native=None
            while current is not None and current!=top:
                if isinstance(current,(tk.Listbox,tk.Text,ttk.Treeview)):
                    native=current;break
                owner=getattr(current,"_scroll_owner",None)
                if owner is not None and visible(owner):break
                current=getattr(current,"master",None)
            if native is not None:
                # Do not scroll the outer form while browsing species or text.
                # Use the pointer target even when Windows focused another widget.
                if getattr(event,"num",None) in (4,5):
                    units=-3 if event.num==4 else 3
                else:
                    delta=getattr(event,"delta",0)
                    if not delta:return "break"
                    scale=1 if top.tk.call("tk","windowingsystem")=="aqua" else 3/120
                    amount=getattr(native,"_wheel_remainder",0.0)-delta*scale
                    units=int(amount);native._wheel_remainder=amount-units
                if units:native.yview_scroll(units,"units")
                return "break"
            owner=getattr(current,"_scroll_owner",None) if current is not None else None
            if owner is None or not visible(owner):
                # Header/footer or the modal itself: route only when there is
                # exactly one visible scroll area. Hidden notebook pages never scroll.
                choices=[c for c in canvases if visible(c)]
                if len(choices)!=1:return None
                owner=choices[0]
            return owner._scroll_handlers[0](event)
        except tk.TclError:
            return None
    for sequence in ("<MouseWheel>","<Button-4>","<Button-5>"):
        top.bind_class(tag,sequence,route)
        top.bind(sequence,route,add="+")
    def register(canvas):
        if canvas not in canvases:canvases.append(canvas)
        def visit(w):
            if w.winfo_toplevel()!=top:return
            tags=w.bindtags()
            if tag not in tags:w.bindtags((tag,)+tags)
            for child in w.winfo_children():visit(child)
        visit(top)
    def cleanup(event):
        if event.widget!=top:return
        for sequence in ("<MouseWheel>","<Button-4>","<Button-5>"):
            top.unbind_class(tag,sequence)
        canvases.clear()
    top.bind("<Destroy>",cleanup,add="+")
    top._wheel_dispatch=route
    top._wheel_route=register
    return register


def attach_scroll(canvas, body):
    """Route wheel events over the entire dialog without application-wide hooks."""
    canvas.configure(yscrollincrement=1)
    if not getattr(canvas, "_scroll_ready", False):
        canvas._scroll_ready=True
        canvas._wheel_remainder=0.0
        pending=[False]
        last_region=[None]
        def region():
            pending[0]=False
            if canvas.winfo_exists():
                bounds=canvas.bbox("all") or (0,0,0,0)
                if bounds!=last_region[0]:
                    last_region[0]=bounds
                    canvas.configure(scrollregion=bounds)
        def schedule_region(_=None):
            if not pending[0]:
                pending[0]=True
                canvas.after_idle(region)
        body.bind("<Configure>",schedule_region,add="+")
        canvas.bind("<Configure>",schedule_region,add="+")
        schedule_region()
        def wheel(event):
            button=getattr(event,"num",None)
            if button in (4,5):
                pixels=-64 if button==4 else 64
            else:
                delta=getattr(event,"delta",0)
                if not delta:return "break"
                scale=12 if canvas.tk.call("tk","windowingsystem")=="aqua" else 64/120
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
        if isinstance(w,(tk.Listbox,tk.Text,ttk.Treeview,tk.Scrollbar,ttk.Scrollbar)):
            return
        if w is not canvas and getattr(w,"_scroll_ready",False):return
        if getattr(w,"_scroll_owner",None) is not canvas:
            w._scroll_owner=canvas
            for sequence in ("<Prior>","<Next>"):
                if not w.bind(sequence) and not isinstance(w,(tk.Entry,ttk.Entry,ttk.Combobox,tk.Spinbox,ttk.Spinbox,tk.Scale,ttk.Scale)):
                    w.bind(sequence,page,add="+")
            if w is not canvas:w.bind("<FocusIn>",reveal,add="+")
        for child in w.winfo_children():visit(child)
    visit(canvas)
    _wheel_router(canvas.winfo_toplevel())(canvas)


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
