"""Presentation and layout for the wireless trading page.

No radio operations, save mutation or trade authorization.
"""
import re
from tkinter import ttk

def trade_page_width(width):
    width=max(1,int(width))
    return min(width,max(940,round(width*.90)),1500)

def trade_columns(width):
    return 2 if width>=1000 else 1

def matching_rows(rows,query="",scope="All"):
    q=query.strip().casefold()
    return [r for r in rows if
            (scope=="All" or scope=="Party" and r[1].startswith("Party ") or
             scope=="PC" and r[1].startswith("Box ") or scope=="Shiny" and r[5]=="Yes")
            and (not q or q in " ".join(map(str,r[1:])).casefold())]

def trade_readiness(*, scanning=False,flashing=False,active=False,review=False,
                    pending=False,port="",keys=False,selection=False):
    """A UI hint only; the existing launch checks remain authoritative."""
    if active:return False,"Trade in progress. Follow the instructions on your Switch."
    if flashing:return False,"Adapter setup is running. Keep the USB adapter connected."
    if pending:return False,"Reopen your profile to finish the queued exchange."
    if review:return False,"Review both devices before starting another trade."
    if scanning:return False,"Checking your USB adapter…"
    if not re.fullmatch(r"COM[1-9][0-9]{0,3}",port.strip().upper()):
        return False,"Open Adapter setup and select your USB COM port."
    if not keys:return False,"Open Adapter setup and select your local keys file."
    if not selection:return False,"Select a Pokémon from your collection."
    return True,"On your Switch, choose Direct Corner → Become Leader, then press Trade."

def trade_effect(mode,name):
    name=name or "Your Pokémon"
    if mode=="True Trade":
        return f"{name} leaves this profile only after the verified exchange is approved and applied."
    return f"{name} stays in this profile. The received Pokémon is added to your PC."

class TradeWorkspace(ttk.Frame):
    def __init__(self,parent):
        super().__init__(parent)
        self.collection=ttk.Frame(self,padding=(4,2))
        self.summary=ttk.Labelframe(self,text="3. Trade overview",padding=(12,10))
        self._columns=None
        self._wraps=[]
        self._wrap=None
        # Drive wrapping from the viewport, never from the summary itself.
        self._viewport_width=None
        self.resize(1)

    def resize(self,width):
        width=max(1,int(width))
        if width==self._viewport_width:return
        self._viewport_width=width
        columns=trade_columns(width)
        self.wrap(max(180,round(width*.38)-55) if columns==2 else max(180,width-44))
        if columns==self._columns:return
        self.collection.grid_forget()
        self.summary.grid_forget()
        for i in (0,1):self.columnconfigure(i,weight=0,minsize=0,uniform="")
        self.columnconfigure(0,weight=1)
        if columns==2:
            self.columnconfigure(0,weight=3,uniform="trade")
            self.columnconfigure(1,weight=2,uniform="trade")
            self.collection.grid(row=0,column=0,sticky="new",padx=(0,12))
            self.summary.grid(row=0,column=1,sticky="new")
        else:
            self.collection.grid(row=0,column=0,sticky="new")
            self.summary.grid(row=1,column=0,sticky="new",pady=(12,0))
        self._columns=columns

    def wrap(self,width):
        if self._wrap==width:return
        self._wrap=width
        for w in self._wraps:w.configure(wraplength=width)

    def label(self,text="",style="TLabel",variable=None):
        opts={"textvariable":variable} if variable is not None else {"text":text}
        w=ttk.Label(self.summary,style=style,justify="left",wraplength=self._wrap or 300,**opts)
        w.pack(fill="x",anchor="w",pady=(2,8))
        self._wraps.append(w)
        return w
