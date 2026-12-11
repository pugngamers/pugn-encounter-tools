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
    area=work_area(parent or window)
    from handheld_ui import handheld,dialog_size
    if parent is not None and handheld(window):preferred=dialog_size(area,preferred)
    w,h,x,y=fit_window(area,preferred)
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


# PugN design tokens: one lightweight ttk theme, OS-matched light/dark palette.
PALETTES={
    "light":dict(bg="#F2F5F9",surface="#FFFFFF",field="#FFFFFF",text="#172538",
        muted="#53677F",border="#C4D0DE",hover="#E3EAF4",accent="#245AC7",
        accent_hover="#1949AD",accent_text="#FFFFFF",success="#176A49",
        warning="#8B510B",danger="#A3293D",disabled="#6C788B",track="#A6B5C7"),
    "dark":dict(bg="#151E2B",surface="#202D3D",field="#101925",text="#EDF3FA",
        muted="#A6B8CB",border="#3C4E64",hover="#30435A",accent="#3972D6",
        accent_hover="#285CB6",accent_text="#FFFFFF",success="#73D7A3",
        warning="#FFD08B",danger="#FFA2AB",disabled="#8998AC",track="#65768A"),
}

# Pokémon-inspired color palettes only: no sprites, artwork or new dependencies.
PALETTES.update({
    "pikachu":{**PALETTES["light"],"bg":"#FFF7D9","surface":"#FFFCED","field":"#FFFFFF",
        "text":"#362B19","muted":"#6E542A","border":"#D9BC74","hover":"#F6E7AE",
        "accent":"#8A5600","accent_hover":"#694000","track":"#C6AB69","danger":"#A62F36"},
    "charizard":{**PALETTES["dark"],"bg":"#251C1B","surface":"#372823","field":"#1C1716",
        "text":"#FFF1E2","muted":"#D6B6A2","border":"#694B3C","hover":"#51382C",
        "accent":"#B54716","accent_hover":"#96370F","track":"#98775F"},
    "blastoise":{**PALETTES["dark"],"bg":"#142537","surface":"#203C52","field":"#101F30",
        "text":"#ECF7FF","muted":"#A9C7DA","border":"#44677E","hover":"#30536B",
        "accent":"#216A9A","accent_hover":"#19577F","track":"#64869A"},
    "gengar":{**PALETTES["dark"],"bg":"#231C36","surface":"#34284B","field":"#191426",
        "text":"#F5EDFF","muted":"#C4B2DD","border":"#615078","hover":"#483761",
        "accent":"#7950BE","accent_hover":"#6540A4","track":"#927DAA"},
    "bulbasaur":{**PALETTES["light"],"bg":"#EAF5E8","surface":"#F6FCF3","field":"#FFFFFF",
        "text":"#203C32","muted":"#47685D","border":"#A8C5B3","hover":"#D8ECDC",
        "accent":"#226D55","accent_hover":"#195440","track":"#91B6A0"},
})
THEME_CHOICES=(("system","System appearance"),("light","Classic light"),("dark","Classic dark"),
               ("pikachu","Pikachu — electric gold"),("charizard","Charizard — ember"),
               ("blastoise","Blastoise — ocean"),("gengar","Gengar — midnight violet"),
               ("bulbasaur","Bulbasaur — forest"))

def theme_path():
    import os
    from pathlib import Path
    base=Path(os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config")
    return base/"PokeBot Turbo"/"ui-theme.json"

def load_theme(path=None):
    import json
    from pathlib import Path
    try:
        value=json.loads(Path(path or theme_path()).read_text(encoding="utf-8")).get("theme")
        return value if value=="system" or value in PALETTES else "system"
    except (OSError,ValueError,TypeError,AttributeError):return "system"

def save_theme(value,path=None):
    import json,os,tempfile
    from pathlib import Path
    if value!="system" and value not in PALETTES:raise ValueError("Unknown appearance.")
    p=Path(path or theme_path());p.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix=".theme-",suffix=".tmp",dir=p.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:json.dump({"theme":value},f)
        os.replace(name,p)
    finally:
        try:os.unlink(name)
        except FileNotFoundError:pass

UI_MODES=("Easy","Advanced")

def ui_mode_variable(window):
    root=window._root()
    if not hasattr(root,"_pugn_ui_mode"):
        root._pugn_ui_mode=tk.StringVar(root,value="Easy")
    return root._pugn_ui_mode

def get_ui_mode(window):
    return ui_mode_variable(window).get()

class UIModeControl(ttk.Frame):
    """Shared session-only UI preference; every new launch starts in Easy."""
    def __init__(self,parent):
        super().__init__(parent)
        self.variable=ui_mode_variable(self)
        ttk.Label(self,text="UI mode",style="Eyebrow.TLabel").pack(side="left",padx=(0,6))
        for value in UI_MODES:
            ttk.Radiobutton(self,text=value,value=value,variable=self.variable,
                            style="Toolbutton",command=self.commit).pack(side="left",padx=2)
    def commit(self):
        self._root().event_generate("<<PugNUIModeChanged>>")

def system_dark():
    try:
        import darkdetect
        return bool(darkdetect.isDark())
    except Exception:return False

def design_palette(window):
    root=window._root()
    if hasattr(root,"_pugn_palette"):return root._pugn_palette
    bg=ttk.Style(window).lookup("TFrame","background") or "#f0f0f0"
    try:dark=sum(window.winfo_rgb(bg))/3<32768
    except tk.TclError:dark=False
    return PALETTES["dark" if dark else "light"]

def apply_design(window,dark=False,theme=None):
    """Apply on startup or explicit theme selection; no animation or polling."""
    key=theme if theme in PALETTES else ("dark" if dark else "light")
    p=PALETTES[key]
    window._root()._pugn_palette=p
    style=ttk.Style(window)
    style.theme_use("clam")
    window.configure(background=p["bg"])
    for pattern,color in (("*Menu.background","surface"),("*Menu.foreground","text"),
                          ("*Menu.activeBackground","accent"),("*Menu.activeForeground","accent_text"),
                          ("*Menu.disabledForeground","disabled"),("*Toplevel.background","bg"),
                          ("*Listbox.background","field"),("*Listbox.foreground","text"),
                          ("*Listbox.selectBackground","accent"),("*Listbox.selectForeground","accent_text")):
        window.option_add(pattern,p[color])
    style.configure(".",background=p["bg"],foreground=p["text"],font=("Segoe UI",10),
                    bordercolor=p["border"],lightcolor=p["border"],darkcolor=p["border"],
                    troughcolor=p["field"],focuscolor=p["accent"])
    style.configure("TFrame",background=p["bg"])
    style.configure("TLabel",background=p["bg"],foreground=p["text"])
    style.configure("Card.TFrame",background=p["surface"])
    style.configure("Card.TLabel",background=p["surface"],foreground=p["text"])
    style.configure("Muted.TLabel",foreground=p["muted"],font=("Segoe UI",9))
    style.configure("Eyebrow.TLabel",foreground=p["muted"],font=("Segoe UI",9,"bold"))
    style.configure("Title.TLabel",foreground=p["text"],font=("Segoe UI",17,"bold"))
    style.configure("Section.TLabel",foreground=p["text"],font=("Segoe UI",11,"bold"))
    style.configure("TLabelframe",background=p["bg"],bordercolor=p["border"],padding=8,relief="solid")
    style.configure("TLabelframe.Label",background=p["bg"],foreground=p["text"],font=("Segoe UI",10,"bold"))
    style.configure("TButton",background=p["surface"],foreground=p["text"],padding=(10,6),relief="flat")
    style.map("TButton",background=[("disabled",p["bg"]),("pressed",p["border"]),("active",p["hover"])],
              foreground=[("disabled",p["disabled"])],bordercolor=[("focus",p["accent"])])
    for name in ("Primary.TButton","Accent.TButton"):
        style.configure(name,background=p["accent"],foreground=p["accent_text"],bordercolor=p["accent"],padding=(12,7),font=("Segoe UI",10,"bold"))
        style.map(name,background=[("disabled",p["hover"]),("pressed",p["accent_hover"]),("active",p["accent_hover"])],
                  foreground=[("disabled",p["disabled"]),("!disabled",p["accent_text"])])
    style.configure("Danger.TButton",foreground=p["danger"])
    style.configure("Toolbutton",padding=(10,7),background=p["surface"],foreground=p["text"],relief="flat")
    style.map("Toolbutton",background=[("selected",p["accent"]),("active",p["hover"])],
              foreground=[("selected",p["accent_text"])])
    for name in ("TEntry","TCombobox","TSpinbox"):
        style.configure(name,fieldbackground=p["field"],foreground=p["text"],insertcolor=p["text"],padding=5,arrowcolor=p["text"])
        style.map(name,fieldbackground=[("disabled",p["bg"]),("readonly",p["field"])],
                  foreground=[("disabled",p["disabled"])],bordercolor=[("invalid",p["danger"]),("focus",p["accent"])])
    window.option_add("*TCombobox*Listbox.background",p["field"])
    window.option_add("*TCombobox*Listbox.foreground",p["text"])
    style.configure("Treeview",background=p["field"],fieldbackground=p["field"],foreground=p["text"],rowheight=30)
    style.map("Treeview",background=[("selected",p["accent"])],foreground=[("selected",p["accent_text"])])
    style.configure("Treeview.Heading",background=p["surface"],foreground=p["muted"],font=("Segoe UI",9,"bold"),padding=6)
    style.configure("Horizontal.TProgressbar",background=p["accent"],troughcolor=p["field"],bordercolor=p["border"],lightcolor=p["accent"],darkcolor=p["accent"])
    style.configure("TScrollbar",background=p["border"],troughcolor=p["bg"],arrowcolor=p["text"])
    style.configure("TNotebook",background=p["bg"],borderwidth=0)
    style.configure("TNotebook.Tab",background=p["surface"],foreground=p["text"],padding=(12,7))
    style.map("TNotebook.Tab",background=[("selected",p["accent"])],foreground=[("selected",p["accent_text"])])
    for name in ("TCheckbutton","TRadiobutton"):
        style.configure(name,background=p["bg"],foreground=p["text"],indicatorcolor=p["field"])
        style.map(name,indicatorcolor=[("selected",p["accent"])],foreground=[("disabled",p["disabled"])])
    return p

def listbox_design(widget):
    p=design_palette(widget)
    widget._pugn_themed_listbox=True
    widget.configure(background=p["field"],foreground=p["text"],selectbackground=p["accent"],
                     selectforeground=p["accent_text"],highlightbackground=p["border"],
                     highlightcolor=p["accent"],highlightthickness=1,relief="flat",borderwidth=0,
                     font=("Segoe UI",11 if getattr(widget._root(),"_pugn_handheld",False) else 10),activestyle="none")
    return p

def refresh_theme_widgets(window):
    """Only update theme-owned classic widgets, not the emulator viewport."""
    p=design_palette(window)
    def visit(w):
        if isinstance(w,tk.Menu):
            w.configure(background=p["surface"],foreground=p["text"],activebackground=p["accent"],
                        activeforeground=p["accent_text"],disabledforeground=p["disabled"])
        elif isinstance(w,tk.Listbox) and getattr(w,"_pugn_themed_listbox",False):
            listbox_design(w)
        for child in w.winfo_children():visit(child)
    visit(window)

def choose_theme(window,value):
    root=window._root()
    if getattr(root,"_pugn_no_theme",False):return
    save_theme(value)
    root._pugn_theme=value
    apply_design(root,dark=system_dark(),theme=value)
    touch_styles(root)
    refresh_theme_widgets(root)
    root.event_generate("<<PugNThemeChanged>>")

def appearance_menu(parent):
    from tkinter import messagebox
    root=parent._root()
    menu=tk.Menu(parent,tearoff=False)
    selected=tk.StringVar(menu,value=getattr(root,"_pugn_theme","system"))
    menu._pugn_selection=selected
    def update():
        selected.set(getattr(root,"_pugn_theme","system"))
    menu.configure(postcommand=update)
    def select(value):
        try:choose_theme(root,value)
        except (OSError,ValueError,tk.TclError) as e:
            update();messagebox.showerror("Appearance",str(e),parent=root)
    for value,label in THEME_CHOICES:
        menu.add_radiobutton(label=label,value=value,variable=selected,command=lambda v=value:select(v))
    menu.add_separator()
    menu.add_cascade(label="Device layout (next launch)",menu=layout_menu(menu))
    return menu

def layout_menu(parent):
    from handheld_ui import LAYOUTS,load_layout,save_layout
    from tkinter import messagebox
    menu=tk.Menu(parent,tearoff=False)
    root=parent._root()
    value=tk.StringVar(menu,value=load_layout())
    menu._layout_value=value
    def select():
        try:
            save_layout(value.get())
            messagebox.showinfo("Device layout","Layout saved. It will apply the next time PokeBot starts.",parent=root)
        except (OSError,ValueError) as exc:
            value.set(load_layout());messagebox.showerror("Device layout",str(exc),parent=root)
    for option in LAYOUTS:
        menu.add_radiobutton(label=option,value=option,variable=value,command=select)
    return menu

def touch_styles(window):
    style=ttk.Style(window)
    style.configure('Touch.TButton',padding=(12,7),font=('Segoe UI',10))
    style.configure('Primary.TButton',padding=(12,8),font=('Segoe UI',10,'bold'))
    style.configure('Touch.TCheckbutton',padding=(6,5),font=('Segoe UI',10))
    style.configure('Touch.TRadiobutton',padding=(6,5),font=('Segoe UI',10))
    style.configure('Touch.Vertical.TScrollbar',width=22,arrowsize=18)
    style.configure('Title.TLabel',font=('Segoe UI',16,'bold'))
    style.configure('Section.TLabel',font=('Segoe UI',11,'bold'))
    from handheld_ui import handheld
    if handheld(window):
        style.configure('.',font=('Segoe UI',11))
        for name in ('TButton','Touch.TButton','Toolbutton','TMenubutton'):
            style.configure(name,padding=(12,9),font=('Segoe UI',11))
        for name in ('Primary.TButton','Accent.TButton'):
            style.configure(name,padding=(12,10),font=('Segoe UI',11,'bold'))
        for name in ('TCheckbutton','TRadiobutton','Touch.TCheckbutton','Touch.TRadiobutton'):
            style.configure(name,padding=(6,7),font=('Segoe UI',11))
        for name in ('TEntry','TCombobox','TSpinbox'):
            style.configure(name,padding=8,font=('Segoe UI',11),arrowsize=20)
        style.configure('TNotebook.Tab',padding=(13,10))
        style.configure('TScrollbar',width=24,arrowsize=20)
        style.configure('Touch.Vertical.TScrollbar',width=26,arrowsize=20)
        dpi=window.winfo_fpixels("1i")
        style.configure('Treeview',rowheight=max(40,round(dpi*.38)))
        style.configure('TCombobox',arrowsize=max(24,round(dpi*.23)))
        style.configure('TSpinbox',arrowsize=max(24,round(dpi*.23)))
        style.configure('Horizontal.TScale',sliderlength=max(28,round(dpi*.28)))
        style.configure('Vertical.TScale',sliderlength=max(28,round(dpi*.28)))
        window.option_add("*TCombobox*Listbox.font",("Segoe UI",13))
        style.configure('Title.TLabel',font=('Segoe UI',18,'bold'))
        style.configure('Muted.TLabel',font=('Segoe UI',10))


def _wheel_pointer(top,event,windows):
    """Windows may supply coordinates from the focused HWND, not the cursor."""
    x,y=getattr(event,"x_root",None),getattr(event,"y_root",None)
    if (windows and not getattr(event,"send_event",False)) or not isinstance(x,int) or not isinstance(y,int):
        return top.winfo_pointerxy()
    return x,y


def _grab_path(widget):
    """Read Tcl's grab owner without resolving native ttk popdown widgets."""
    return str(widget.tk.call("grab","current",widget._w) or "")

def _grab_modal(widget):
    path=_grab_path(widget)
    if not path:return ""
    return str(widget.tk.call("winfo","toplevel",path))

def _wheel_router(top):
    """One local pre-class wheel route per toplevel, including focus-delivered events."""
    if hasattr(top,"_wheel_route"):return top._wheel_route
    tag="PugNWheel:"+str(top)
    canvases=[]
    native_widgets=[]
    platform=top.tk.call("tk","windowingsystem")
    aqua=platform=="aqua"
    windows=platform=="win32"
    root=top._root()
    # Root-only fallback: Windows can send wheel events to the main focus
    # window while a modal is grabbed. No bind_all or OS-wide input hooks.
    if not hasattr(root,"_pugn_modal_wheel"):
        root._pugn_modal_wheel={}
        def root_wheel(event):
            try:
                modal=_grab_modal(root)
                if not modal:return None
                dispatch=root._pugn_modal_wheel.get(modal)
                if dispatch is not None and modal!=str(root):return dispatch(event)
            except tk.TclError:pass
            return None
        root._pugn_root_wheel=root_wheel
        root._pugn_root_wheel_tag="PugNModalWheel:"+str(root)
        for seq in ("<MouseWheel>","<Button-4>","<Button-5>"):
            root.bind_class(root._pugn_root_wheel_tag,seq,root_wheel)
            root.bind(seq,root_wheel,add="+")
    def tag_main_widgets(w):
        # A focused Entry/Combobox/Canvas in the main window can consume a
        # Windows wheel message before it reaches the root toplevel binding.
        # Run the modal route before that class, but never on other dialogs.
        if w.winfo_toplevel()!=root:return
        tags=w.bindtags()
        main_tag=root._pugn_root_wheel_tag
        if main_tag not in tags:w.bindtags((main_tag,)+tags)
        for child in w.winfo_children():tag_main_widgets(child)
    def untag_main_widgets(w):
        if w.winfo_toplevel()!=root:return
        main_tag=root._pugn_root_wheel_tag
        tags=w.bindtags()
        if main_tag in tags:w.bindtags(tuple(t for t in tags if t!=main_tag))
        for child in w.winfo_children():untag_main_widgets(child)
    def visible(w):
        try:return bool(w.winfo_exists() and w.winfo_viewable())
        except tk.TclError:return False
    def route(event):
        try:
            # Windows may address wheel messages to the focused control or the
            # toplevel, not the widget beneath the touchpad pointer.
            if not visible(top):return None
            modal=_grab_modal(top)
            if modal and modal!=str(top):return None
            x,y=_wheel_pointer(top,event,windows)
            def contains(w):
                return visible(w) and w.winfo_rootx()<=x<w.winfo_rootx()+w.winfo_width() and w.winfo_rooty()<=y<w.winfo_rooty()+w.winfo_height()
            # Some focus-delivered events report coordinates relative to an
            # unrelated window. Prefer actual cursor position when outside.
            if not contains(top):
                x,y=top.winfo_pointerxy()
            inside=contains(top)
            if not inside:return None
            target=top.winfo_containing(x,y)
            # Modal grabs sometimes report the embedded canvas instead of
            # the actual list. Inspect only registered native scroll widgets,
            # not the hundreds of unrelated controls in the entire dialog.
            if not isinstance(target,(tk.Listbox,tk.Text,ttk.Treeview)):
                for widget,canvas in native_widgets:
                    if contains(canvas) and contains(widget):
                        target=widget;break
            if target is None or target.winfo_toplevel()!=top:
                # The pointer is in the dialog, but grab/native hit-testing
                # may report its owner. Never substitute the focused widget:
                # it could be a list or combo far from the actual pointer.
                choices=[c for c in canvases if contains(c)]
                target=choices[0] if len(choices)==1 else top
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
                    scale=1 if aqua else 3/120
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
        if canvas not in canvases:
            canvases.append(canvas)
            def forget(event):
                if event.widget is canvas:
                    if canvas in canvases:canvases.remove(canvas)
                    native_widgets[:]=[(w,c) for w,c in native_widgets if c is not canvas]
            canvas.bind("<Destroy>",forget,add="+")
        def visit(w):
            if w.winfo_toplevel()!=top:return
            if isinstance(w,(tk.Listbox,tk.Text,ttk.Treeview)):
                parent=w.master
                while parent is not None and parent!=canvas:
                    parent=getattr(parent,"master",None)
                if parent==canvas and (w,canvas) not in native_widgets:
                    native_widgets.append((w,canvas))
            tags=w.bindtags()
            if tag not in tags:w.bindtags((tag,)+tags)
            for child in w.winfo_children():visit(child)
        visit(top)
        if top is not root:tag_main_widgets(root)
    def cleanup(event):
        if event.widget!=top:return
        for sequence in ("<MouseWheel>","<Button-4>","<Button-5>"):
            top.unbind_class(tag,sequence)
        canvases.clear()
        native_widgets.clear()
        root._pugn_modal_wheel.pop(str(top),None)
        if not root._pugn_modal_wheel:
            try:untag_main_widgets(root)
            except tk.TclError:pass
    top.bind("<Destroy>",cleanup,add="+")
    root._pugn_modal_wheel[str(top)]=route
    top._wheel_dispatch=route
    top._wheel_route=register
    return register


def attach_scroll(canvas, body):
    """Route wheel events over the entire dialog without application-wide hooks."""
    canvas.configure(yscrollincrement=1)
    if not getattr(canvas, "_scroll_ready", False):
        canvas._scroll_ready=True
        canvas._wheel_remainder=0.0
        wheel_scale=12 if canvas.tk.call("tk","windowingsystem")=="aqua" else 64/120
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
                amount=canvas._wheel_remainder-delta*wheel_scale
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
    from touch_ui import attach_form_pan
    attach_form_pan(canvas)
    _wheel_router(canvas.winfo_toplevel())(canvas)


# Keep a callback alive in the unlikely event native unhooking fails.
_failed_wheel_hooks=[]

def attach_hunt_wheel(canvas, body):
    """Use the form's Tk router plus a scoped Win32 GUI-thread wheel fallback.

    Windows may send WM_MOUSEWHEEL to a focused child or its native wrapper
    instead of generating a Tk wheel event for the control under the mouse.
    Intercept queued wheel messages only while the hunt modal owns the grab
    and the pointer is inside that modal. No system-wide mouse hook.
    """
    attach_scroll(canvas,body)
    top=canvas.winfo_toplevel()
    if top.tk.call("tk","windowingsystem")!="win32":return None
    existing=getattr(top,"_hunt_native_wheel",None)
    if existing is not None:return existing
    import ctypes as c
    from ctypes import wintypes as w
    from collections import deque
    from types import SimpleNamespace

    u=c.WinDLL("user32",use_last_error=True)
    k=c.WinDLL("kernel32",use_last_error=True)
    callback_type=c.WINFUNCTYPE(c.c_ssize_t,c.c_int,w.WPARAM,w.LPARAM)
    u.SetWindowsHookExW.argtypes=[c.c_int,callback_type,w.HINSTANCE,w.DWORD]
    u.SetWindowsHookExW.restype=w.HANDLE
    u.CallNextHookEx.argtypes=[w.HANDLE,c.c_int,w.WPARAM,w.LPARAM]
    u.CallNextHookEx.restype=c.c_ssize_t
    u.UnhookWindowsHookEx.argtypes=[w.HANDLE];u.UnhookWindowsHookEx.restype=w.BOOL
    u.GetAncestor.argtypes=[w.HWND,w.UINT];u.GetAncestor.restype=w.HWND
    u.WindowFromPoint.argtypes=[w.POINT];u.WindowFromPoint.restype=w.HWND
    u.GetCursorPos.argtypes=[c.POINTER(w.POINT)];u.GetCursorPos.restype=w.BOOL
    u.GetForegroundWindow.argtypes=[];u.GetForegroundWindow.restype=w.HWND
    k.GetCurrentThreadId.argtypes=[];k.GetCurrentThreadId.restype=w.DWORD
    top.update_idletasks()
    hwnd=u.GetAncestor(top.winfo_id(),2)
    if not hwnd:return None
    pending=deque()
    state=SimpleNamespace(handle=None,active=False,after_id=None,received=0,delivered=0)
    def hook(code,wp,lp):
        try:
            # PM_REMOVE only: observing a message via PM_NOREMOVE must not
            # enqueue it twice. Leave other input and other windows untouched.
            if code==0 and int(wp)&1 and state.active and lp:
                msg=c.cast(lp,c.POINTER(w.MSG)).contents
                if msg.message==0x020A:  # WM_MOUSEWHEEL
                    point=w.POINT()
                    if u.GetCursorPos(c.byref(point)) and u.GetForegroundWindow()==hwnd:
                        hit=u.WindowFromPoint(point)
                        if hit and u.GetAncestor(hit,2)==hwnd:
                            delta=c.c_short((int(msg.wParam)>>16)&65535).value
                            if delta:
                                pending.append((point.x,point.y,delta))
                                state.received+=1
                                # Consume the original message so native and
                                # Tk handlers cannot scroll twice.
                                msg.message=0  # WM_NULL
        except Exception:
            # Never propagate a Python exception into a Windows callback.
            pass
        return u.CallNextHookEx(state.handle,code,wp,lp)
    cb=callback_type(hook)
    handle=u.SetWindowsHookExW(3,cb,None,k.GetCurrentThreadId()) # WH_GETMESSAGE, this thread only
    if not handle:return None
    state.handle=handle
    state.callback=cb
    top._hunt_native_wheel=state
    def tick():
        state.after_id=None
        try:
            # A combobox temporarily grabs its Tcl-only popdown. Pause
            # forwarding while it is open, then resume on the next tick.
            state.active=bool(top.winfo_viewable() and _grab_modal(top)==str(top))
            if state.active:
                while pending:
                    x,y,delta=pending.popleft()
                    event=SimpleNamespace(widget=top,x_root=x,y_root=y,delta=delta,num=None,send_event=True)
                    if top._wheel_dispatch(event)=="break":state.delivered+=1
            else:pending.clear()
        except (tk.TclError,KeyError):
            state.active=False;pending.clear()
        finally:
            # Transient popup/focus errors must never kill the polling loop.
            if state.handle:
                try:
                    if top.winfo_exists():state.after_id=top.after(16,tick)
                except tk.TclError:pass
    def cleanup(event):
        if event.widget is not top:return
        state.active=False;pending.clear()
        if state.after_id is not None:
            try:top.after_cancel(state.after_id)
            except tk.TclError:pass
            state.after_id=None
        if state.handle:
            if not u.UnhookWindowsHookEx(state.handle):
                _failed_wheel_hooks.append(state)
            else:state.handle=None
    top.bind("<Destroy>",cleanup,add="+")
    tick()
    return state


class InlinePage(tk.Frame):
    """An in-app modal page, preserving existing wait and close handlers."""
    def __init__(self,parent):
        self.root=parent._root()
        if getattr(self.root,"_pugn_inline_page",None) is not None:
            raise RuntimeError("Close the current page before opening another.")
        bg=ttk.Style(self.root).lookup("TFrame","background") or self.root.cget("background")
        self.backdrop=tk.Frame(self.root,background=bg)
        super().__init__(self.backdrop,background=bg)
        self._close_handler=self.destroy
        self._prior_focus=None
        self._prior_menu=None
        self._shown=False

    def protocol(self,name,callback):
        if name=="WM_DELETE_WINDOW":self._close_handler=callback

    def request_close(self):
        self._close_handler()

    def show(self):
        root=self.root
        if self._shown:return
        if _grab_path(root) or getattr(root,"_pugn_inline_page",None) is not None:
            raise RuntimeError("Close the current dialog first.")
        try:self._prior_focus=root.focus_get()
        except (KeyError,tk.TclError):self._prior_focus=None
        self._prior_menu=root.cget("menu")
        self._shown=True
        root._pugn_inline_page=self
        root.config(menu="")
        self.backdrop.place(x=0,y=0,relwidth=1,relheight=1)
        self.backdrop.lift()
        def fit(event=None):
            width=max(1,self.backdrop.winfo_width())
            policy=getattr(self,"page_width_policy",None)
            size=policy(width) if callable(policy) else min(width,940)
            self.place(relx=.5,rely=0,anchor="n",width=max(1,min(width,size)),relheight=1)
        self.backdrop.bind("<Configure>",fit)
        fit()
        try:
            root.update_idletasks()
            self.grab_set()
            self.focus_set()
        except tk.TclError:
            self.destroy()
            raise

    def destroy(self):
        if not self.winfo_exists():return
        root=self.root
        if self._shown:
            if _grab_path(root)==str(self):self.grab_release()
            if getattr(root,"_pugn_inline_page",None) is self:
                root._pugn_inline_page=None
                root.config(menu=self._prior_menu or "")
        super().destroy()
        if self.backdrop.winfo_exists():self.backdrop.destroy()
        if self._prior_focus is not None and self._prior_focus.winfo_exists():
            self._prior_focus.focus_set()

def workspace_page(parent,title,*,inline=True):
    root=parent._root()
    if inline and getattr(root,"_pugn_workspace_enabled",False) and not _grab_path(root):
        return InlinePage(parent)
    win=tk.Toplevel(parent)
    win.withdraw();win.title(title);win.transient(parent)
    return win

def show_workspace_page(win,parent,preferred,minimum=None):
    if isinstance(win,InlinePage):
        win.show()
    else:
        width,height=place_window(win,preferred,parent)
        if minimum:win.minsize(min(minimum[0],width),min(minimum[1],height))
        win.deiconify();win.update_idletasks();win.grab_set();win.focus_set()

class Sheet:
    """Resizable modal with scrollable content and always-visible action footer."""
    def __init__(self,parent,title,heading,subtitle='',preferred=(640,650),inline=False):
        self.box=workspace_page(parent,title,inline=inline); touch_styles(self.box)
        self.box.columnconfigure(0,weight=1); self.box.rowconfigure(1,weight=1)
        header=ttk.Frame(self.box,padding=(16,10)); header.grid(row=0,column=0,sticky='ew')
        self.heading=ttk.Label(header,text=heading,style='Title.TLabel'); self.heading.pack(anchor='w')
        self.subtitle=ttk.Label(header,text=subtitle,justify='left',style='Muted.TLabel'); self.subtitle.pack(anchor='w',fill='x')
        from touch_ui import keyboard_button
        keyboard=keyboard_button(header)
        if keyboard is not None:keyboard.pack(anchor='e',pady=(2,0))
        region=ttk.Frame(self.box); region.grid(row=1,column=0,sticky='nsew'); region.columnconfigure(0,weight=1); region.rowconfigure(0,weight=1)
        bg=ttk.Style(self.box).lookup('TFrame','background') or self.box.cget('background')
        self.canvas=tk.Canvas(region,highlightthickness=0,background=bg,width=1,height=1)
        self.canvas.grid(row=0,column=0,sticky='nsew')
        bar=ttk.Scrollbar(region,orient='vertical',command=self.canvas.yview,style='Touch.Vertical.TScrollbar'); bar.grid(row=0,column=1,sticky='ns')
        self.canvas.configure(yscrollcommand=bar.set)
        self.body=ttk.Frame(self.canvas,padding=(16,8)); self.item=self.canvas.create_window((0,0),window=self.body,anchor='nw')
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
        from handheld_ui import handheld,dialog_size
        preferred=dialog_size(work_area(self.parent),self.preferred) if handheld(self.box) else self.preferred
        if (ah<580 or handheld(self.box)) and sum(w.winfo_reqwidth()+4 for w in self._buttons)<min(aw-70,preferred[0]-24):
            for w in self._buttons: w.pack_forget(); w.pack(side='left',fill='x',expand=True,padx=2)
        show_workspace_page(self.box,self.parent,self.preferred)
    def wait(self):
        self.show(); self.box.wait_window()
