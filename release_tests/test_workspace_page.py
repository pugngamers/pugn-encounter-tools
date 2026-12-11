import os
import sys
import unittest
from pathlib import Path
import tkinter as tk
from tkinter import ttk

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from responsive_ui import InlinePage,Sheet,workspace_page,show_workspace_page
from hunt_workspace import HuntWorkspace,hunt_page_width,hunt_columns,describe_hunt
from trade_workspace import TradeWorkspace,trade_page_width,trade_columns,matching_rows,trade_readiness,trade_effect
from handheld_ui import dashboard_columns,queue_button_columns

class WorkspacePageTests(unittest.TestCase):
    def setUp(self):
        self.root=tk.Tk()
        self.root.geometry("1100x720")
        self.root._pugn_workspace_enabled=True
        self.menu=tk.Menu(self.root)
        self.menu.add_command(label="Game")
        self.root.config(menu=self.menu)
        self.main=ttk.Button(self.root,text="Game")
        self.main.pack()
        self.root.update()
    def tearDown(self):
        self.root.destroy()

    def test_page_stays_in_root_and_restores_menu(self):
        for _ in range(2):
            win=workspace_page(self.root,"Hunt")
            self.assertIsInstance(win,InlinePage)
            self.assertIs(win.winfo_toplevel(),self.root)
            ttk.Entry(win).pack()
            show_workspace_page(win,self.root,(680,650))
            self.root.update()
            self.assertIs(self.root.grab_current(),win)
            self.assertEqual(str(self.root.cget("menu")),"")
            self.assertLessEqual(win.winfo_width(),940)
            called=[]
            win.protocol("WM_DELETE_WINDOW",lambda:called.append(True))
            win.request_close()
            self.assertEqual(called,[True])
            self.assertTrue(win.winfo_exists())
            win.destroy()
            self.root.update()
            self.assertIsNone(self.root.grab_current())
            self.assertIsNone(self.root._pugn_inline_page)
            self.assertEqual(str(self.root.cget("menu")),str(self.menu))
            self.assertTrue(self.main.winfo_exists())

    def test_hunt_workspace_reflows_without_resetting_controls(self):
        win=workspace_page(self.root,"Hunt")
        win.page_width_policy=hunt_page_width
        pane=HuntWorkspace(win)
        pane.pack(fill="both",expand=True)
        target=tk.StringVar(win,value="Charmander")
        entry=ttk.Entry(pane.form,textvariable=target)
        entry.grid(row=0,column=0)
        pane.label(target)
        show_workspace_page(win,self.root,(1200,800))
        self.root.update()
        for width,columns in ((1300,2),(680,1),(1250,2)):
            pane.resize(width)
            self.root.update()
            self.assertEqual(pane._layout,columns)
            self.assertEqual(int(pane.summary.grid_info()["column"]),1 if columns==2 else 0)
            self.assertEqual(int(pane.summary.grid_info()["row"]),0 if columns==2 else 1)
            self.assertEqual(entry.get(),"Charmander")
        win.destroy()
    def test_trade_workspace_reflows_and_preserves_selection(self):
        win=workspace_page(self.root,"Trade")
        win.page_width_policy=trade_page_width
        pane=TradeWorkspace(win)
        pane.pack(fill="both",expand=True)
        tree=ttk.Treeview(pane.collection,columns=("species",),show="headings")
        tree.pack(fill="x")
        tree.insert("","end",iid="0",values=("Pikachu",))
        tree.selection_set("0")
        mode=tk.StringVar(win,value="True Trade")
        ttk.Radiobutton(pane.summary,text="True Trade",variable=mode,value="True Trade").pack()
        pane.label(variable=mode)
        show_workspace_page(win,self.root,(1200,800))
        self.root.update()
        for width,columns in ((1300,2),(680,1),(1250,2)):
            pane.resize(width);self.root.update()
            self.assertEqual(pane._columns,columns)
            self.assertEqual(int(pane.summary.grid_info()["column"]),1 if columns==2 else 0)
            self.assertEqual(tree.selection(),("0",))
            self.assertEqual(mode.get(),"True Trade")
        win.destroy()
    def test_summary_width_is_viewport_owned_not_child_geometry(self):
        # Reproduce a constrained inline workspace with many long labels.
        # A child Configure event must not request another wrap/layout pass.
        for cls in (HuntWorkspace,TradeWorkspace):
            win=workspace_page(self.root,"Resize regression")
            win.page_width_policy=hunt_page_width
            canvas=tk.Canvas(win,highlightthickness=0,width=1,height=1)
            canvas.pack(fill="both",expand=True)
            pane=cls(canvas)
            item=canvas.create_window(0,0,window=pane,anchor="nw")
            changes=[]
            def fit(e):
                if e.width!=pane._viewport_width:
                    canvas.itemconfigure(item,width=e.width)
                    pane.resize(e.width)
                    changes.append(e.width)
            canvas.bind("<Configure>",fit)
            for i in range(12):
                value=tk.StringVar(win,value=("Long status message for handheld layout ")*5)
                if cls is HuntWorkspace:pane.label(value)
                else:pane.label(variable=value)
                # Keep the variables alive for the duration of the test.
                if not hasattr(pane,"_test_vars"):pane._test_vars=[]
                pane._test_vars.append(value)
            show_workspace_page(win,self.root,(1200,800))
            self.root.update()
            for width in (760,1280,960,1400,800):
                self.root.geometry(f"{width}x720")
                self.root.update()
                expected=pane._wrap
                count=len(changes)
                for child_width in (100,350,180,351,900):
                    pane.summary.event_generate("<Configure>",width=child_width,height=100)
                self.root.update_idletasks()
                self.assertEqual(pane._wrap,expected)
                self.assertEqual(len(changes),count)
                labels=pane._labels if cls is HuntWorkspace else pane._wraps
                self.assertTrue(all(int(w.cget("wraplength"))==expected for w in labels))
            win.destroy()
            self.root.update()
    def test_dashboard_action_density_with_real_tk_buttons(self):
        row=ttk.Frame(self.root);row.pack()
        buttons=[ttk.Button(row,text=t) for t in ("Hunt","Stop","Other hunts","Trading")]
        for b in buttons:b.pack(side="left")
        self.root.update_idletasks()
        required=4*max(b.winfo_reqwidth()+6 for b in buttons)
        self.assertEqual(dashboard_columns(required-1,required),2)
        self.assertEqual(dashboard_columns(required,required),4)
        self.assertEqual(queue_button_columns(required-1,required),2)
        self.assertEqual(queue_button_columns(required,required),4)
    def test_handheld_form_drag_is_scoped(self):
        from responsive_ui import attach_scroll
        self.root._pugn_handheld=True
        canvas=tk.Canvas(self.root,width=350,height=160)
        canvas.pack()
        body=ttk.Frame(canvas)
        canvas.create_window(0,0,window=body,anchor="nw")
        label=ttk.Label(body,text="Drag here",padding=10)
        label.pack()
        hit=[]
        button=ttk.Button(body,text="Tap",command=lambda:hit.append(True))
        button.pack()
        slider=tk.Canvas(body,width=200,height=44)
        slider.pack()
        for i in range(30):ttk.Label(body,text=str(i)).pack()
        attach_scroll(canvas,body)
        self.root.update()
        self.assertTrue(getattr(label,"_pugn_pan",False))
        self.assertFalse(getattr(slider,"_pugn_pan",False))
        self.assertFalse(getattr(button,"_pugn_pan",False))
        self.assertFalse(getattr(self.main,"_pugn_pan",False))
        y=label.winfo_rooty()+10;x=label.winfo_rootx()+10
        label.event_generate("<ButtonPress-1>",x=10,y=10,rootx=x,rooty=y)
        label.event_generate("<B1-Motion>",x=10,y=-70,rootx=x,rooty=y-80)
        label.event_generate("<ButtonRelease-1>",x=10,y=-70,rootx=x,rooty=y-80)
        self.root.update()
        self.assertGreater(canvas.yview()[0],0)
        button.invoke()
        self.assertEqual(hit,[True])
    def test_handheld_list_drag_preserves_selection(self):
        from touch_ui import attach_list_pan
        self.root._pugn_handheld=True
        listing=tk.Listbox(self.root,height=5,exportselection=False)
        listing.pack()
        for i in range(30):listing.insert("end",str(i))
        listing.selection_set(0)
        attach_list_pan(listing)
        self.root.update()
        x=listing.winfo_rootx()+8;y=listing.winfo_rooty()+35
        listing.event_generate("<ButtonPress-1>",x=8,y=35,rootx=x,rooty=y)
        listing.event_generate("<B1-Motion>",x=8,y=-85,rootx=x,rooty=y-120)
        listing.event_generate("<ButtonRelease-1>",x=8,y=-85,rootx=x,rooty=y-120)
        self.root.update()
        self.assertEqual(listing.curselection(),(0,))
        self.assertGreater(listing.yview()[0],0)
    def test_sheet_inline_and_fallback(self):
        sheet=Sheet(self.root,"Trading","Trade Pokemon",inline=True)
        sheet.label("Choose one")
        sheet.button("Close",sheet.box.destroy)
        sheet.show()
        self.root.update()
        self.assertIsInstance(sheet.box,InlinePage)
        self.assertIs(sheet.box.winfo_toplevel(),self.root)
        sheet.box.destroy()
        self.root._pugn_workspace_enabled=False
        win=workspace_page(self.root,"Fallback")
        self.assertIsInstance(win,tk.Toplevel)
        win.destroy()

class HuntOverviewTests(unittest.TestCase):
    def test_widths(self):
        for w in (540,800,940,1366,1920,3440):
            self.assertLessEqual(hunt_page_width(w),w)
            self.assertLessEqual(hunt_page_width(w),1500)
        self.assertEqual(hunt_columns(800),1)
        self.assertEqual(hunt_columns(hunt_page_width(1366)),2)
    def info(self,**kwargs):
        args=dict(mode="wild",target="Pidgey",route="Route 1",available={16},chosen=16,
                  valid=True,shiny=True,auto=False,count="1",scope=True,ui_mode="Easy")
        args.update(kwargs)
        return describe_hunt(**args)
    def test_no_route_and_unavailable_target(self):
        self.assertIn("No land encounters",self.info(available=set())["warning"])
        self.assertIn("not on this route",self.info(chosen=25)["warning"])
        self.assertIn("could not be read",self.info(available=None)["warning"])
        self.assertIn("valid Pokemon",self.info(valid=False)["warning"])
    def test_starter_shiny_and_capture_modes(self):
        starter=self.info(mode="starter",target="Charmander")
        self.assertIn("Yes confirmation",starter["warning"])
        self.assertEqual(starter["count"],"1")
        self.assertEqual(self.info(shiny=False)["shiny"],"Any shiny status")
        self.assertIn("multiple captures",self.info(count="2")["warning"])
        self.assertIn("Auto load",self.info(auto=True)["capture"])
        self.assertEqual(self.info()["search"],"Quick defaults")
        self.assertIn("Experimental Direct RNG",self.info(direct=True,ui_mode="Advanced")["plan"])
class TradeOverviewTests(unittest.TestCase):
    def test_collection_filters_preserve_offer_indices(self):
        rows=[(0,"Party 1","Pikachu","Bold",120,"Yes"),(1,"Box 1 / 2","Rattata","Hardy",90,"No"),
              (2,"Box 3 / 4","Caterpie","Gentle",100,"Yes")]
        self.assertEqual(matching_rows(rows,scope="Party"),[rows[0]])
        self.assertEqual(matching_rows(rows,scope="PC"),rows[1:])
        self.assertEqual(matching_rows(rows,scope="Shiny"),[rows[0],rows[2]])
        self.assertEqual(matching_rows(rows," cater ",scope="PC"),[rows[2]])
        self.assertEqual(matching_rows(rows,"Pikachu",scope="PC"),[])
    def test_readiness_and_review_guards(self):
        args=dict(port="COM5",keys=True,selection=True)
        self.assertTrue(trade_readiness(**args)[0])
        for key in ("active","scanning","flashing","review","pending"):
            self.assertFalse(trade_readiness(**args,**{key:True})[0],key)
        for key,value in (("port","invalid"),("keys",False),("selection",False)):
            self.assertFalse(trade_readiness(**{**args,key:value})[0])
        self.assertIn("only after",trade_effect("True Trade","Pikachu"))
        self.assertIn("stays",trade_effect("Copy Trade","Pikachu"))
    def test_trade_width(self):
        for w in (540,800,940,1366,1920,3440):
            self.assertLessEqual(trade_page_width(w),w)
            self.assertLessEqual(trade_page_width(w),1500)
        self.assertEqual(trade_columns(800),1)
        self.assertEqual(trade_columns(trade_page_width(1366)),2)
if __name__=="__main__":unittest.main()
