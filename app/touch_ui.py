"""Scoped touch-compatible gestures using Tk's primary-pointer events.

Windows promotes single-finger taps/drags to mouse events. No global input
hooks, synthetic keystrokes or bindings on the emulator video canvas.
"""
import tkinter as tk
from tkinter import ttk

def attach_pan(widget,scroll,*,native=False):
    if getattr(widget,"_pugn_pan",False):return
    widget._pugn_pan=True
    tag="PugNPan:"+str(widget)
    widget.bindtags((tag,)+widget.bindtags())
    state={}
    threshold=max(8,round(widget.winfo_fpixels("1i")*.09))
    def press(event):
        state.clear()
        if native and isinstance(widget,ttk.Treeview) and widget.identify_region(event.x,event.y) not in ("cell","tree"):return
        state.update(x=event.x_root,y=event.y_root,last=event.y_root,drag=False,remainder=0)
        if native:
            state["selection"]=widget.selection() if isinstance(widget,ttk.Treeview) else widget.curselection()
    def motion(event):
        if not state:return
        dy=event.y_root-state["y"]
        if not state["drag"]:
            if abs(dy)<threshold or abs(dy)<abs(event.x_root-state["x"]):return
            state["drag"]=True
            if native:
                if isinstance(widget,ttk.Treeview):
                    widget.selection_set([i for i in state["selection"] if widget.exists(i)])
                else:
                    widget.selection_clear(0,"end")
                    for i in state["selection"]:widget.selection_set(i)
        delta=state["last"]-event.y_root
        state["last"]=event.y_root
        if native:
            if isinstance(widget,ttk.Treeview):
                row=widget.identify_row(event.y)
                bounds=widget.bbox(row) if row else ()
                unit=max(16,bounds[3] if bounds else 36)
            else:
                bounds=widget.bbox(widget.nearest(event.y))
                unit=max(16,bounds[3] if bounds else 24)
            amount=state["remainder"]+delta
            steps=int(amount/unit)
            state["remainder"]=amount-steps*unit
        else:steps=delta
        if steps:scroll.yview_scroll(steps,"units")
        return "break"
    def release(event):
        dragged=state.get("drag",False)
        state.clear()
        if dragged:return "break"
    for seq,fn in (("<ButtonPress-1>",press),("<B1-Motion>",motion),("<ButtonRelease-1>",release)):
        widget.bind_class(tag,seq,fn)
    def cleanup(event):
        if event.widget is widget:
            state.clear()
            for seq in ("<ButtonPress-1>","<B1-Motion>","<ButtonRelease-1>"):widget.unbind_class(tag,seq)
    widget.bind("<Destroy>",cleanup,add="+")

def attach_form_pan(canvas):
    """Only blank form areas; never steal sliders, text editing or buttons."""
    from handheld_ui import handheld
    if not handheld(canvas):return
    def visit(w):
        if w is not canvas and getattr(w,"_scroll_ready",False):return
        if isinstance(w,(tk.Entry,ttk.Entry,ttk.Combobox,tk.Spinbox,ttk.Spinbox,tk.Text)) and not getattr(w,"_pugn_keyboard_tracking",False):
            w._pugn_keyboard_tracking=True
            def remember(event):event.widget._root()._pugn_last_text=event.widget
            w.bind("<FocusIn>",remember,add="+")
        if w is canvas or isinstance(w,(ttk.Frame,ttk.Labelframe,ttk.Label,tk.Frame,tk.Label)):
            if not w.bind("<Button-1>") and not w.bind("<B1-Motion>"):
                attach_pan(w,canvas)
        for child in w.winfo_children():visit(child)
    visit(canvas)

def attach_list_pan(widget):
    from handheld_ui import handheld
    if handheld(widget):attach_pan(widget,widget,native=True)

def open_keyboard(parent,target=None):
    """Explicit Windows accessibility keyboard action; never launch on typing."""
    import os,subprocess
    from pathlib import Path
    from tkinter import messagebox
    if target is None:
        candidate=getattr(parent._root(),"_pugn_last_text",None)
        if candidate is not None and candidate.winfo_exists() and candidate.winfo_viewable():
            target=candidate
    if target is not None and target.winfo_exists() and target.winfo_viewable():target.focus_set()
    try:
        if os.name!="nt":raise OSError("Windows keyboard is not available here.")
        exe=Path(os.environ.get("SystemRoot",r"C:\\Windows"))/"System32"/"osk.exe"
        subprocess.Popen([str(exe)],creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    except OSError:
        messagebox.showinfo("On-screen keyboard","Open the Windows touch keyboard from the taskbar or use Win+Ctrl+O.",parent=parent)

def keyboard_button(parent,target=None):
    from handheld_ui import handheld
    if not handheld(parent):return None
    return ttk.Button(parent,text="Keyboard",style="Touch.TButton",takefocus=False,command=lambda:open_keyboard(parent,target))
