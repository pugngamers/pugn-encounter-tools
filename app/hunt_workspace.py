"""Responsive presentation only; no emulator or save operations."""
import tkinter as tk
from tkinter import ttk

def hunt_page_width(width):
    width=max(1,int(width))
    return min(width,max(940,round(width*.90)),1500)

def hunt_columns(width):
    return 2 if width>=1040 else 1

def describe_hunt(mode,target,route,available,chosen,valid,shiny,auto,count,scope,ui_mode,direct=False):
    starter=mode=="starter"
    target=target.strip() or "Any"
    if target.casefold() in ("any","0"):target="Any Pokemon"
    if not valid:
        warning="Choose a valid Pokemon from the suggestions."
    elif starter:
        warning="Stand at the starter Yes confirmation. Choose the matching starter or Any."
    elif available is None:
        warning="Land encounters could not be read. Check your position before starting."
    elif not available:
        warning="No land encounters here. Move to grass or a cave with wild encounters."
    elif chosen is not None and chosen not in available:
        warning="This Pokemon is not on this route. Move to its habitat before starting."
    else:
        warning="Stand in clear grass or a suitable cave before starting."
    try:n=int(count)
    except (TypeError,ValueError):n=0
    if not starter and (not 1<=n<=10 or (n>1 and not auto)):
        warning+=" Choose 1–10 captures; multiple captures require auto-catch."
    capture="Manual selection / capture" if starter or not auto else "Auto load, catch and save"
    plan=("Search an isolated game copy. Load the verified result when ready."
          if starter or not auto else "Search an isolated game copy, then load, catch and save the verified wild target after approval.")
    if direct:plan="Experimental Direct RNG: modifies RNG in an isolated copy; independent verification required."
    return {"target":target,"encounter":"Starter Pokemon" if starter else "Wild encounter",
            "location":"Starter selection" if starter else route,"shiny":"Shiny only" if shiny else "Any shiny status",
            "capture":capture,"count":"1" if starter else str(count),
            "scope":"Starter choices" if starter else ("Current route" if scope else "All species (planning)"),
            "search":"Quick defaults" if ui_mode=="Easy" else "Advanced settings","warning":warning,"plan":plan}

class HuntWorkspace(ttk.Frame):
    """Same form widgets, two columns on wide screens and stacked on narrow ones."""
    def __init__(self,parent):
        super().__init__(parent,padding=(12,8))
        self.form=ttk.Frame(self,padding=(8,4))
        self.summary=ttk.Labelframe(self,text="Hunt overview",padding=(14,12))
        self.summary.columnconfigure(0,weight=1)
        self._layout=None
        self._labels=[]
        self._wrap=None
        # Only the outer canvas width drives wrapping. A summary Configure
        # event reflects the geometry requested by its own labels; feeding
        # that measurement back into wraplength can oscillate during Tk idle.
        self._viewport_width=None
        self.resize(1)

    def resize(self,width):
        width=max(1,int(width))
        if width==self._viewport_width:return
        self._viewport_width=width
        columns=hunt_columns(width)
        if columns!=self._layout:
            self.form.grid_forget();self.summary.grid_forget()
            for i in (0,1):self.columnconfigure(i,weight=0,minsize=0,uniform="")
            self.columnconfigure(0,weight=1)
            if columns==2:
                self.columnconfigure(0,weight=3,uniform="hunt")
                self.columnconfigure(1,weight=2,uniform="hunt")
                self.form.grid(row=0,column=0,sticky="new",padx=(0,10))
                self.summary.grid(row=0,column=1,sticky="new",padx=(10,0))
            else:
                self.form.grid(row=0,column=0,sticky="new")
                self.summary.grid(row=1,column=0,sticky="new",pady=(14,0))
            self._layout=columns
        wrap=max(180,round(width*.38)-75) if columns==2 else max(180,width-90)
        self._set_wrap(wrap)

    def _set_wrap(self,wrap):
        if wrap==self._wrap:return
        self._wrap=wrap
        for label in self._labels:label.configure(wraplength=wrap)

    def label(self,textvariable,style="TLabel",pady=(0,9)):
        label=ttk.Label(self.summary,textvariable=textvariable,style=style,justify="left",wraplength=self._wrap or 180)
        label.grid(column=0,sticky="ew",pady=pady)
        self._labels.append(label)
        return label
