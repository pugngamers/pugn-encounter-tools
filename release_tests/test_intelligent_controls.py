import importlib.util
import pathlib
import sys
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch
from types import SimpleNamespace

ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"app"))
spec=importlib.util.spec_from_file_location("hunt_gui",ROOT/"app/modules/gui/intelligent_hunt.py")
gui=importlib.util.module_from_spec(spec)
spec.loader.exec_module(gui)

class Controls(unittest.TestCase):
    def test_direct_defaults_and_persisted_opt_out(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(gui.direct_preference(d,"manual"))
            self.assertTrue(gui.direct_preference(d,"route"))
            gui.save_direct_preference(d,"manual",False)
            self.assertFalse(gui.direct_preference(d,"manual"))
            self.assertTrue(gui.direct_preference(d,"route"))
            gui.save_direct_preference(d,"route",False)
            gui.save_direct_preference(d,"manual",True)
            self.assertTrue(gui.direct_preference(d,"manual"))
            self.assertFalse(gui.direct_preference(d,"route"))
            (pathlib.Path(d)/"direct-rng-preferences.json").write_text("broken",encoding="utf-8")
            self.assertFalse(gui.direct_preference(d,"manual"))
    def test_direct_default_preserves_filters_and_automatic_guard(self):
        p=dict(mode="wild",shiny_only="1",auto_catch=False,replay="",repeat="1")
        for mode in ("Easy","Advanced"):
            cfg=gui.effective_hunt_settings(p,mode)
            self.assertTrue(gui.manual_direct_active(True,cfg,checker_available=True))
            self.assertFalse(gui.manual_direct_active(False,cfg,checker_available=True))
        for change in ({"shiny_only":"0"},{"repeat":"2"},{"replay":"10"},{"mode":"fishing"},{"repeat":"invalid"}):
            cfg={**p,**change};original=cfg.copy()
            self.assertFalse(gui.manual_direct_active(True,cfg,checker_available=True))
            self.assertEqual(cfg,original)
        for opt in ({"checker_available":False},{"automatic":True},{"queued":True}):
            self.assertFalse(gui.manual_direct_active(True,p,**{"checker_available":True,**opt}))
        self.assertTrue(gui.manual_direct_active(True,{**p,"mode":"starter"},checker_available=True))
    def test_verified_result_action_copy(self):
        for shiny in ("0","1"):
            report={"shiny":shiny}
            for mode in ("starter","wild"):
                title,button,instruction=gui.verified_action_copy(report,mode,False,"Pikachu")
                self.assertIn("Pikachu",title)
                self.assertEqual("shiny" in title,shiny=="1")
                self.assertTrue(button.startswith("Load"))
                self.assertIn("save",instruction)
                self.assertIn("choose your starter" if mode=="starter" else "catch",instruction)
            _,button,instruction=gui.verified_action_copy(report,"wild",True,"Pikachu")
            self.assertEqual(button,"Load & start auto-catch")
            self.assertIn("automatically",instruction)

    def test_verified_result_action_widget(self):
        root=tk.Tk()
        try:
            root.geometry("760x480")
            from responsive_ui import apply_design
            apply_design(root,theme="gengar")
            hits=[]
            panel=gui.VerifiedResultAction(root,lambda:hits.append(True))
            panel.grid(row=0,column=0,sticky="ew")
            panel.hide()
            root.update()
            self.assertFalse(panel.winfo_manager())
            panel.button.invoke()
            self.assertEqual(hits,[])
            panel.present(*gui.verified_action_copy({"shiny":"1"},"starter",False,"Charmander"))
            root.update()
            self.assertTrue(panel.winfo_ismapped())
            self.assertEqual(panel.button.cget("text"),"Load shiny starter")
            self.assertEqual(panel.button.grid_info()["sticky"],"ew")
            panel.button.invoke()
            self.assertEqual(hits,[True])
            panel.busy();panel.button.invoke()
            self.assertEqual(hits,[True])
            panel.present(*gui.verified_action_copy({"shiny":"1"},"wild",True,"Oddish"))
            self.assertEqual(panel.button.cget("text"),"Load & start auto-catch")
            panel.hide();panel.button.invoke()
            self.assertEqual(hits,[True])
        finally:root.destroy()

    def test_installed_direct_rng_policy(self):
        opts=dict(shiny_only='1',auto_catch=False,automatic=False,queued=False,replay='',checker_available=True)
        for mode in ('starter','wild'):
            gui.validate_direct_request(mode,**opts)
            for key,value in (('shiny_only','0'),('automatic',True),('queued',True),('checker_available',False),('count',2)):
                with self.subTest(mode=mode,key=key),self.assertRaises(ValueError):
                    gui.validate_direct_request(mode,**{**opts,key:value})
        gui.validate_direct_request('wild',**{**opts,'auto_catch':True})
        with self.assertRaises(ValueError):gui.validate_direct_request('starter',**{**opts,'auto_catch':True})
        with self.assertRaises(ValueError):gui.validate_direct_request('wild',**{**opts,'auto_catch':True,'count':2})
        with self.assertRaises(ValueError):gui.validate_direct_request('wild',**{**opts,'auto_catch':True,'checker_available':False})
        with self.assertRaises(ValueError):gui.validate_direct_request('wild',**{**opts,'replay':'25'})
        with self.assertRaises(ValueError):gui.validate_direct_request('fishing',**opts)
        source=(ROOT/'app/modules/gui/intelligent_hunt.py').read_text(encoding='utf-8')
        self.assertNotIn('Direct wild is limited to the isolated preview',source)
        self.assertIn('validate_direct_request(mode,shiny_only=cfg[',source)

    def test_route_direct_rng_policy(self):
        from intelligent_hunt import direct_route_eligible,route_run_order,command
        p=dict(mode="wild",shiny_only="1",auto_catch=True,repeat="1",replay="",species="Pidgey")
        q={**p,"shiny_only":"0"}
        jobs=[{"id":"a","state":"pending","preset":p},{"id":"b","state":"pending","preset":q}]
        self.assertEqual(route_run_order(jobs,{"Pidgey"}),["a","b"])
        self.assertEqual(route_run_order(jobs,{"Pidgey"},direct=True),["a"])
        for bad in (q,{**p,"repeat":"2"},{**p,"replay":"10"},{**p,"species":"Any"},{**p,"auto_catch":False}):
            self.assertFalse(direct_route_eligible(bad))
        profile=object();emulator=object()
        session=dict(direct=True,order=["a"],profile=profile,emulator=emulator,map=(1,2),presets={"a":p.copy()})
        self.assertTrue(gui.route_direct_authorized(session,"a",p,profile,emulator,(1,2)))
        self.assertFalse(gui.route_direct_authorized(session,"a",q,profile,emulator,(1,2)))
        self.assertFalse(gui.route_direct_authorized(session,"a",p,profile,emulator,(2,1)))
        self.assertFalse(gui.route_direct_authorized(session,"b",p,profile,emulator,(1,2)))
        opts=dict(shiny_only="1",auto_catch=True,automatic=True,queued=True,replay="",checker_available=True,count=1,route_authorized=True)
        gui.validate_direct_request("wild",**opts)
        for change in ({"queued":False},{"automatic":False},{"route_authorized":False},{"shiny_only":"0"},{"count":2},{"checker_available":False}):
            with self.assertRaises(ValueError):gui.validate_direct_request("wild",**{**opts,**change})
        self.assertIn("--wild-direct",command("engine","rom","state","out","wild",direct=True))
        self.assertNotIn("--wild-direct",command("engine","rom","state","out","wild"))
        excluded=command("engine","rom","state","out","wild",direct=True,excluded_pids=(4294967295,0,123,123))
        self.assertEqual(excluded[excluded.index("--wild-exclude-pids")+1],"0,123,4294967295")
        with self.assertRaises(ValueError):command("engine","rom","state","out","wild",excluded_pids=(123,))
        with self.assertRaises(ValueError):command("engine","rom","state","out","wild",direct=True,excluded_pids=(-1,))
        from intelligent_hunt import search_exhausted
        failure="WILD_TARGET_SUMMARY status=SKIPPED reason=calibration_gate"
        args=command("engine","rom","state","out","wild",direct=True)
        retry=gui.calibration_retry_args(args,failure,2,False,"alternate")
        self.assertIsNotNone(retry)
        self.assertEqual(retry[retry.index("--wild-axis")+1],"1")
        self.assertEqual(retry[retry.index("--target-output-dir")+1],"alternate")
        self.assertEqual(args[args.index("--wild-axis")+1],"0")
        self.assertIsNone(gui.calibration_retry_args(args,failure,2,True,"alternate"))
        self.assertIsNone(gui.calibration_retry_args(args,failure,1,False,"alternate"))
        self.assertFalse(search_exhausted(failure,2,direct=True))
        self.assertTrue(search_exhausted("WILD_TARGET_SUMMARY status=NO_DIRECT_MATCH attempts=10",0,direct=True))
        self.assertFalse(search_exhausted("WILD_TARGET_SUMMARY status=NO_DIRECT_MATCH attempts=10",0))

    def test_mode_specific_limit_migration(self):
        for name in gui.SEARCH_LIMIT_PRESETS:
            for previous,current in (("wild","starter"),("starter","wild")):
                old=gui.search_limit_preset(name,previous)
                self.assertEqual(gui.migrate_search_limits({"mode":current,**old},previous),
                                 gui.search_limit_preset(name,current))
        stale={"mode":"starter","horizon":"8388608","attempts":"524288","replay":""}
        self.assertEqual(gui.migrate_search_limits(stale)["horizon"],"2147483648")
        self.assertEqual(gui.migrate_search_limits({**stale,"horizon":"536870912"})["horizon"],"2147483648")
        self.assertEqual(gui.migrate_search_limits({**stale,"horizon":"666999374"}),{})
        self.assertEqual(gui.migrate_search_limits({**stale,"attempts":"123"}),{})
        self.assertEqual(gui.migrate_search_limits({**stale,"replay":"25"}),{})
        for quality,name in (("Balanced","Deep"),("Strict","Maximum")):
            self.assertEqual(gui.recommended_starter_limits({**stale,"shiny_only":"1"},quality),
                             gui.search_limit_preset(name,"starter"))
        self.assertEqual(gui.recommended_starter_limits({**stale,"shiny_only":"0"},"Strict"),{})
        self.assertEqual(gui.recommended_starter_limits({**stale,"shiny_only":"1","mode":"wild"},"Strict"),{})
        self.assertEqual(gui.recommended_starter_limits({**stale,"shiny_only":"1","horizon":"4294000000"},"Balanced"),{})
    def test_shared_scroll(self):
        from responsive_ui import attach_scroll
        root=tk.Tk()
        try:
            root.withdraw()
            global_wheel=root.bind_all("<MouseWheel>")
            win=tk.Toplevel(root)
            canvas=tk.Canvas(win,width=280,height=180)
            canvas.pack()
            body=ttk.Frame(canvas)
            canvas.create_window(0,0,window=body,anchor="nw")
            combo=ttk.Combobox(body,values=("A","B"),state="readonly")
            combo.set("A")
            combo.pack()
            child=ttk.Button(body,text="Scroll here")
            child.pack()
            lst=tk.Listbox(body,height=3)
            lst.pack()
            for i in range(50):lst.insert("end",str(i))
            for i in range(40):ttk.Label(body,text=str(i)).pack()
            footer=ttk.Button(win,text="Footer")
            footer.pack()
            attach_scroll(canvas,body)
            attach_scroll(canvas,body)
            root.update()
            win.grab_set();win.focus_set()
            root.update()
            def wheel(delivery,pointer,delta=-120):
                delivery.event_generate("<MouseWheel>",delta=delta,sendevent=True,
                    rootx=pointer.winfo_rootx()+5,rooty=pointer.winfo_rooty()+5)
                root.update()
            before=canvas.canvasy(0)
            wheel(combo,combo)
            self.assertEqual(combo.get(),"A")
            self.assertAlmostEqual(canvas.canvasy(0)-before,64,delta=2)
            canvas.yview_moveto(0);root.update()
            # Wheel delivered to the underlying root with the pointer over
            # a dialog button must still scroll the grabbed modal.
            root._pugn_root_wheel(SimpleNamespace(widget=root,x_root=child.winfo_rootx()+5,
                y_root=child.winfo_rooty()+5,delta=-120,num=None,send_event=True))
            root.update()
            self.assertAlmostEqual(canvas.canvasy(0)-before,64,delta=2)
            canvas.yview_moveto(0);root.update()
            # Focus-delivered Windows wheel and precision-trackpad fragments.
            for i in range(4):wheel(win,footer,-30)
            self.assertAlmostEqual(canvas.canvasy(0)-before,64,delta=2)
            canvas.yview_moveto(0);root.update()
            wheel(footer,child)
            self.assertAlmostEqual(canvas.canvasy(0)-before,64,delta=2)
            canvas.yview_moveto(0);root.update()
            old=lst.yview()
            # Verify the pointer router directly as well as actual Tk wheel
            # delivery; synthetic X11 focus events can rewrite root coordinates.
            win._wheel_dispatch(SimpleNamespace(widget=win,x_root=lst.winfo_rootx()+8,
                y_root=lst.winfo_rooty()+8,delta=-120,num=None,send_event=True))
            root.update()
            self.assertGreater(lst.yview()[0],old[0])
            self.assertAlmostEqual(canvas.canvasy(0),before,delta=2)
            self.assertIsNone(getattr(lst,"_scroll_owner",None))
            child.event_generate("<Button-5>",sendevent=True,rootx=child.winfo_rootx()+5,rooty=child.winfo_rooty()+5)
            root.update()
            self.assertAlmostEqual(canvas.canvasy(0)-before,64,delta=2)
            win.destroy()
            root.update()
            # No global wheel binding or routing to a destroyed window.
            self.assertEqual(root.bind_all("<MouseWheel>"),global_wheel)
            self.assertEqual(root._pugn_modal_wheel,{})
        finally:root.destroy()
    def test_wheel_pointer_windows_and_margin_routing(self):
        from responsive_ui import attach_scroll,_wheel_pointer
        root=tk.Tk()
        try:
            root.geometry("260x180+10+10")
            entry=ttk.Combobox(root,values=("A","B"),state="readonly")
            entry.set("A");entry.pack()
            original_tags=entry.bindtags()
            win=tk.Toplevel(root);win.geometry("360x230+300+20")
            viewport=ttk.Frame(win,padding=(16,0));viewport.pack(fill="both",expand=True)
            canvas=tk.Canvas(viewport,width=250,height=180)
            canvas.pack(side="left",fill="both",expand=True)
            bar=ttk.Scrollbar(viewport,orient="vertical",command=canvas.yview)
            bar.pack(side="right",fill="y")
            canvas.configure(yscrollcommand=bar.set)
            body=ttk.Frame(canvas);canvas.create_window(0,0,window=body,anchor="nw")
            combo=ttk.Combobox(body,values=("A","B"),state="readonly")
            combo.set("A");combo.pack()
            for i in range(60):ttk.Label(body,text=str(i)).pack()
            attach_scroll(canvas,body);root.update()
            win.grab_set();root.update()
            x=viewport.winfo_rootx()+4;y=viewport.winfo_rooty()+20
            event=SimpleNamespace(widget=combo,x_root=combo.winfo_rootx()+5,
                y_root=combo.winfo_rooty()+5,delta=-120,num=None)
            with patch.object(win,"winfo_pointerxy",return_value=(x,y)):
                self.assertEqual(_wheel_pointer(win,event,True),(x,y))
                self.assertEqual(_wheel_pointer(win,event,False),(event.x_root,event.y_root))
            event.x_root=x;event.y_root=y;event.send_event=True
            before=canvas.canvasy(0)
            self.assertEqual(win._wheel_dispatch(event),"break")
            self.assertAlmostEqual(canvas.canvasy(0)-before,64,delta=2)
            self.assertEqual(combo.get(),"A")
            canvas.yview_moveto(0);root.update()
            # Main-window class bindings cannot steal focus-delivered wheel input.
            self.assertEqual(entry.bindtags()[0],root._pugn_root_wheel_tag)
            event.widget=entry
            self.assertEqual(root._pugn_root_wheel(event),"break")
            self.assertAlmostEqual(canvas.canvasy(0)-before,64,delta=2)
            self.assertEqual(entry.get(),"A")
            # Blank canvas beyond the embedded frame also scrolls.
            canvas.yview_moveto(0);root.update()
            event.x_root=canvas.winfo_rootx()+canvas.winfo_width()-4
            event.y_root=canvas.winfo_rooty()+20
            self.assertEqual(win._wheel_dispatch(event),"break")
            self.assertAlmostEqual(canvas.canvasy(0)-before,64,delta=2)
            win.destroy();root.update()
            self.assertEqual(entry.bindtags(),original_tags)
        finally:root.destroy()
    def test_tcl_only_combobox_grab(self):
        from responsive_ui import _grab_modal,_grab_path,attach_scroll
        root=tk.Tk()
        try:
            top=tk.Toplevel(root);canvas=tk.Canvas(top,width=220,height=100);canvas.pack()
            body=ttk.Frame(canvas);canvas.create_window(0,0,window=body,anchor="nw")
            combo=ttk.Combobox(body,values=("Wild","Starter"),state="readonly");combo.pack()
            for i in range(30):ttk.Label(body,text=str(i)).pack()
            attach_scroll(canvas,body);root.update();top.grab_set()
            popup=str(root.tk.call("ttk::combobox::PopdownWindow",str(combo)))
            root.tk.call("wm","deiconify",popup);root.update()
            root.tk.call("grab","set",popup)
            self.assertEqual(_grab_path(top),popup)
            self.assertEqual(_grab_modal(top),popup)
            root.tk.call("grab","release",popup)
            root.tk.call("wm","withdraw",popup);top.grab_set();root.update()
            self.assertEqual(_grab_modal(top),str(top))
            before=canvas.canvasy(0)
            event=SimpleNamespace(widget=combo,x_root=combo.winfo_rootx()+3,y_root=combo.winfo_rooty()+3,delta=-120,num=None,send_event=True)
            self.assertEqual(top._wheel_dispatch(event),"break")
            self.assertGreater(canvas.canvasy(0),before)
        finally:root.destroy()
    def test_native_windows_hunt_wheel(self):
        import sys,time
        if sys.platform!="win32":self.skipTest("Win32 native message test")
        import ctypes as c
        from ctypes import wintypes as w
        from responsive_ui import attach_hunt_wheel
        root=tk.Tk()
        u=c.WinDLL("user32",use_last_error=True)
        u.GetCursorPos.argtypes=[c.POINTER(w.POINT)];u.GetCursorPos.restype=w.BOOL
        u.SetCursorPos.argtypes=[c.c_int,c.c_int];u.SetCursorPos.restype=w.BOOL
        u.GetAncestor.argtypes=[w.HWND,w.UINT];u.GetAncestor.restype=w.HWND
        u.WindowFromPoint.argtypes=[w.POINT];u.WindowFromPoint.restype=w.HWND
        u.GetForegroundWindow.argtypes=[];u.GetForegroundWindow.restype=w.HWND
        u.PostMessageW.argtypes=[w.HWND,w.UINT,w.WPARAM,w.LPARAM];u.PostMessageW.restype=w.BOOL
        old=w.POINT();saved=u.GetCursorPos(c.byref(old))
        try:
            win=tk.Toplevel(root);win.geometry("480x300+80+80")
            canvas=tk.Canvas(win,width=440,height=250)
            canvas.pack(side="left",fill="both",expand=True)
            bar=ttk.Scrollbar(win,orient="vertical",command=canvas.yview)
            bar.pack(side="right",fill="y")
            canvas.configure(yscrollcommand=bar.set)
            body=ttk.Frame(canvas);item=canvas.create_window(0,0,window=body,anchor="nw")
            canvas.bind("<Configure>",lambda e:canvas.itemconfigure(item,width=e.width))
            combo=ttk.Combobox(body,values=("A","B"),state="readonly")
            combo.set("A");combo.pack()
            for i in range(70):ttk.Label(body,text="Setting "+str(i)).pack()
            root.update();win.grab_set();win.focus_force();root.update()
            state=attach_hunt_wheel(canvas,body)
            self.assertIsNotNone(state,"Win32 thread hook failed to install")
            root.update()
            def pump(predicate):
                deadline=time.monotonic()+2
                while not predicate() and time.monotonic()<deadline:
                    root.update();time.sleep(.01)
                return predicate()
            hwnd=u.GetAncestor(win.winfo_id(),2)
            x=canvas.winfo_rootx()+15;y=canvas.winfo_rooty()+100
            if not u.SetCursorPos(x,y) or u.GetForegroundWindow()!=hwnd:
                self.skipTest("Runner lacks an active interactive Windows desktop")
            hit=u.WindowFromPoint(w.POINT(x,y))
            if not hit or u.GetAncestor(hit,2)!=hwnd:
                self.skipTest("Runner cannot hit-test the test dialog")
            combo.focus_set();root.update()
            before=canvas.canvasy(0)
            def post(delta):
                # Send a real queued Win32 wheel message to the focused
                # combobox while the pointer rests in the settings margin.
                wp=(delta&65535)<<16
                lp=(x&65535)|((y&65535)<<16)
                self.assertTrue(u.PostMessageW(combo.winfo_id(),0x020A,wp,lp))
            post(-120)
            self.assertTrue(pump(lambda:state.delivered>=1),"Native wheel not routed")
            self.assertAlmostEqual(canvas.canvasy(0)-before,64,delta=2)
            self.assertEqual(combo.get(),"A")
            post(120)
            self.assertTrue(pump(lambda:state.delivered>=2))
            self.assertAlmostEqual(canvas.canvasy(0),before,delta=2)
            win.destroy();root.update()
            self.assertIsNone(state.handle)
        finally:
            if saved:u.SetCursorPos(old.x,old.y)
            root.destroy()
    def test_incremental_hunt_log(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)/"hunt.log"
            p.write_bytes(b"first\npart")
            cursor=gui.HuntLogCursor()
            self.assertEqual(cursor.read(p),["first"])
            self.assertEqual(cursor.read(p),[])
            with p.open("ab") as f:f.write(b"ial\r\nnext\n")
            self.assertEqual(cursor.read(p),["partial","next"])
            p.write_bytes(b"reset\n")
            self.assertEqual(cursor.read(p),["reset"])
            p.write_bytes(b"x\n"*40000+b"latest\n")
            self.assertEqual(cursor.read(p)[-1],"latest")
    def test_dashboard_metrics(self):
        line="WILD_SEARCH_PROGRESS idle_delay=3000 eligible_delays=2 filtered_delays=2999 native_attempts=4 queued=1 idle_mode=headless seconds=1.5 next_window_rng_gap=800"
        m=gui.search_metrics(line,12000,8192)
        self.assertEqual(m["rate"],2000)
        self.assertEqual(m["percent"],25)
        self.assertEqual(m["eta"],4.5)
        self.assertEqual(m["next_gap"],800)
        self.assertEqual(m["attempts"],4)
        self.assertIsNone(gui.search_metrics("partial",12000,8192))
    def test_installed_cloud_hunt_gate(self):
        import tempfile
        from cloud_save import save_settings,load_settings,IMPORT_PENDING
        with tempfile.TemporaryDirectory() as d, patch.dict("os.environ",{"PUGN_ISOLATED_PREVIEW":""}):
            path=pathlib.Path(d)
            for upload,download in ((False,False),(True,False),(False,True),(True,True)):
                save_settings(path,{"auto_upload":upload,"auto_download":download,"restore_once":False})
                before=load_settings(path)
                self.assertIsNone(gui.cloud_hunt_block_reason(path))
                self.assertEqual(load_settings(path),before)
            save_settings(path,{"auto_upload":True,"auto_download":True,"restore_once":True})
            self.assertIn("restore",gui.cloud_hunt_block_reason(path))
            save_settings(path,{"auto_upload":True,"auto_download":True,"restore_once":False})
            (path/IMPORT_PENDING).touch()
            self.assertIn("restore",gui.cloud_hunt_block_reason(path))
            (path/IMPORT_PENDING).unlink()
            (path/".celio-pending.json").touch()
            self.assertIn("trade",gui.cloud_hunt_block_reason(path))
            (path/".celio-pending.json").unlink()
            with patch.dict("os.environ",{"PUGN_ISOLATED_PREVIEW":"1"}):
                self.assertIn("Isolated previews",gui.cloud_hunt_block_reason(path))
            self.assertIsNone(gui.cloud_hunt_block_reason(path))
    def test_rom_routing(self):
        with patch.object(gui.Path,"read_bytes",return_value=bytes(16*1024*1024)):
            for checksum,wanted in ((gui.FIRERED,("wild","starter")),(gui.FIRERED_V10,("starter",)),(gui.LEAFGREEN,("wild","starter")),(123,())):
                with patch("intelligent_hunt.crc32",return_value=checksum):
                    self.assertEqual(gui.supported_hunt_modes("test.gba"),wanted)
        with patch.object(gui.Path,"read_bytes",return_value=b"small"):
            self.assertEqual(gui.supported_hunt_modes("test.gba"),())
        with patch.object(gui.Path,"read_bytes",side_effect=OSError):
            self.assertEqual(gui.supported_hunt_modes("test.gba"),())
    def test_species_suggestions_and_abilities(self):
        names=("Any","Pikachu","Pidgey","Pidgeotto","Raichu")
        self.assertEqual(gui.species_suggestions(names,"pi"),("Pikachu","Pidgey","Pidgeotto"))
        self.assertEqual(gui.species_suggestions(names,"CHU"),("Pikachu","Raichu"))
        self.assertEqual(gui.species_suggestions(names,"notreal"),())
        pikachu=SimpleNamespace(index=25,name="Pikachu",abilities=[SimpleNamespace(name="Static")])
        pidgey=SimpleNamespace(index=16,name="Pidgey",abilities=[SimpleNamespace(name="Keen Eye")])
        by_name={"pikachu":pikachu,"pidgey":pidgey}
        by_index={25:pikachu,16:pidgey}
        self.assertIs(gui.resolve_species("pIkAcHu",by_name,by_index),pikachu)
        self.assertIs(gui.resolve_species("25",by_name,by_index),pikachu)
        self.assertIsNone(gui.resolve_species("Any",by_name,by_index))
        self.assertEqual(gui.species_abilities(pikachu),("Any","Static"))
        self.assertEqual(gui.species_abilities(pidgey),("Any","Keen Eye"))
        self.assertEqual(gui.species_abilities(None),("Any",))
        with self.assertRaises(ValueError):gui.resolve_species("Pik",by_name,by_index)
    def test_inline_competitive_queue(self):
        import tempfile
        from intelligent_hunt import HuntQueue
        root=tk.Tk()
        try:
            with tempfile.TemporaryDirectory() as temp:
                profile=SimpleNamespace(path=pathlib.Path(temp))
                context=SimpleNamespace(profile=profile,bot_mode="Manual",gui=SimpleNamespace())
                module=SimpleNamespace(context=context)
                q=HuntQueue(profile.path)
                cfg={"mode":"wild","auto_catch":True,"repeat":"1","nature":"Timid"}
                q.add_many([{**cfg,"species":"Abra"},{**cfg,"species":"Pidgey"}])
                with patch.dict(sys.modules,{"modules.context":module}),patch.object(gui,"route_display_key",return_value=(1,"overworld",(1,1))),patch.object(gui,"route_context",return_value=("Route 1",{"Pidgey"},(1,1),{})) as route:

                    panel=gui.CompetitiveQueuePanel(root,root)
                    panel.pack();root.update()
                    self.assertIn("1 ready",panel.info.get())
                    self.assertIn("1 skipped",panel.info.get())
                    self.assertIn("Skip",panel.list.get(0))
                    self.assertIn("Ready",panel.list.get(1))
                    with patch.object(panel.queue,"read",wraps=panel.queue.read) as read:
                        for _ in range(10):panel.refresh()
                        self.assertEqual(read.call_count,0)
                    self.assertEqual(route.call_count,1)
                    panel.list.selection_set(0)
                    panel.show_detail()
                    self.assertIn("retained for another route",panel.detail.get())
                    panel.remove();panel.refresh()
                    self.assertEqual(len(q.read()),1)
                    self.assertIn("Pidgey",panel.list.get(0))
                    panel.destroy()
        finally:root.destroy()
    def test_route_filter_and_launch_gate(self):
        a=SimpleNamespace(index=16,name="Pidgey")
        b=SimpleNamespace(index=19,name="Rattata")
        c=SimpleNamespace(index=25,name="Pikachu")
        d=SimpleNamespace(index=129,name="Magikarp")
        by_index={s.index:s for s in (a,b,c,d)}
        slot=lambda s,rate:SimpleNamespace(species=s,encounter_rate=rate)
        table=SimpleNamespace(land_encounter_rate=20,
            land_encounters=[slot(a,20),slot(a,10),slot(b,70),slot(c,0)],
            surf_encounters=[slot(d,100)],old_rod_encounters=[slot(d,100)])
        ids=gui.land_species_ids(table)
        self.assertEqual(ids,frozenset((16,19)))
        self.assertEqual(gui.route_species_names(by_index,ids),("Any","Pidgey","Rattata"))
        self.assertEqual(gui.route_species_names(by_index,ids,local_only=False),("Any","Magikarp","Pidgey","Pikachu","Rattata"))
        self.assertEqual(gui.route_species_names(by_index,None),gui.route_species_names(by_index,ids,local_only=False))
        self.assertEqual(gui.route_species_names(by_index,ids,mode="starter"),("Any",))
        starters={**by_index,**{i:SimpleNamespace(index=i,name=n) for i,n in ((1,"Bulbasaur"),(4,"Charmander"),(7,"Squirtle"))}}
        self.assertEqual(gui.route_species_names(starters,ids,mode="starter"),("Any","Bulbasaur","Charmander","Squirtle"))
        self.assertEqual(gui.land_species_ids(None),frozenset())
        self.assertEqual(gui.route_species_names(by_index,frozenset()),("Any",))
        gui.validate_route_target(a,"Route 1",ids)
        gui.validate_route_target(None,"Route 1",ids)
        gui.validate_route_target(c,"Unknown",None)
        with self.assertRaisesRegex(ValueError,"Pikachu.*Route 1"):gui.validate_route_target(c,"Route 1",ids)
        with self.assertRaisesRegex(ValueError,"no ordinary land"):gui.validate_route_target(None,"Town",frozenset())
    def test_species_widget(self):
        root=tk.Tk()
        try:
            value=tk.StringVar(root,value="pi")
            picker=gui.SpeciesAutocomplete(root,value,("Any","Pikachu","Pidgey","Pidgeotto"),"#eeeeee","#222222")
            picker.pack(fill="x")
            root.update()
            picker.show()
            self.assertEqual(picker.matches,("Pikachu","Pidgey","Pidgeotto"))
            picker.down()
            picker.accept()
            self.assertEqual(value.get(),"Pidgey")
            self.assertFalse(picker.visible())
            value.set("pika")
            picker.show()
            picker.tab()
            self.assertEqual(value.get(),"Pikachu")
            self.assertFalse(picker.visible())
            picker.show(True)
            picker.set_names(("Any","Pidgey"))
            self.assertFalse(picker.visible())
            self.assertEqual(picker.matches,())
            self.assertEqual(value.get(),"Pikachu") # retain an explicitly saved target
            picker.show(True)
            self.assertEqual(picker.matches,("Any","Pidgey"))
        finally:root.destroy()
    def test_nature(self):
        self.assertEqual(gui.cycle_nature("Any",1),"Hardy")
        self.assertEqual(gui.cycle_nature("Any",-1),"Quirky")
        self.assertEqual(gui.cycle_nature("Quirky",1),"Any")
        self.assertEqual(gui.nature_effect("Jolly"),"+Speed / -Sp. Attack")
        self.assertEqual(gui.nature_effect("Adamant"),"+Attack / -Sp. Attack")
        self.assertEqual(gui.nature_effect("Modest"),"+Sp. Attack / -Attack")
        for name in gui.NATURE_CHOICES:
            self.assertEqual(gui.cycle_nature(gui.cycle_nature(name,1),-1),name)
    def test_bounds(self):
        for lo in range(32):
            for hi in range(lo,32):
                for value in (-1,0,15,31,32):
                    for handle in (0,1):
                        a,b=gui.set_bound(lo,hi,handle,value)
                        self.assertTrue(0<=a<=b<=31)
                        self.assertEqual(b if handle==0 else a,hi if handle==0 else lo)
        self.assertEqual(gui.choose_handle(15,15,14,1),0)
        self.assertEqual(gui.choose_handle(15,15,16,0),1)
    def test_real_widget(self):
        root=tk.Tk()
        try:
            ttk.Style(root).configure("Intelligent.TLabel")
            changes=[]
            r=gui.IVRange(root,0,31,lambda:changes.append((r.lo,r.hi)),"#eeeeee","#222222")
            r.pack(fill="x")
            root.update()
            item_ids=set(r.canvas.find_all())
            self.assertEqual(len(item_ids),4)
            r.set_active(25)
            self.assertEqual((r.lo,r.hi),(25,31))
            before=len(changes)
            for _ in range(50):r.set_active(25)
            self.assertEqual(len(changes),before)
            self.assertEqual(set(r.canvas.find_all()),item_ids)
            r.swap()
            r.adjust(-15)
            self.assertEqual((r.lo,r.hi),(25,25))
            r.swap()
            r.adjust(-5)
            self.assertEqual((r.lo,r.hi),(20,25))
            r.canvas.event_generate("<Button-1>",x=int(r.x(25)),y=14)
            r.canvas.event_generate("<B1-Motion>",x=int(r.x(31)),y=14)
            r.canvas.event_generate("<ButtonRelease-1>",x=int(r.x(31)),y=14)
            root.update()
            self.assertEqual((r.lo,r.hi),(20,31))
            r.set_range(0,31)
            self.assertEqual((r.low_text.get(),r.high_text.get()),("0","31"))
            self.assertGreater(len(changes),3)
            self.assertEqual(set(r.canvas.find_all()),item_ids)
        finally:root.destroy()
    def test_design_tokens(self):
        from responsive_ui import apply_design,design_palette,listbox_design
        root=tk.Tk()
        try:
            for dark in (False,True):
                p=apply_design(root,dark)
                self.assertEqual(design_palette(root),p)
                style=ttk.Style(root)
                self.assertEqual(style.lookup("TFrame","background"),p["bg"])
                self.assertEqual(style.lookup("Primary.TButton","background"),p["accent"])
                self.assertEqual(style.lookup("Primary.TButton","foreground",("disabled",)),p["disabled"])
                lst=tk.Listbox(root);listbox_design(lst)
                self.assertEqual(lst.cget("background"),p["field"])
                self.assertEqual(lst.cget("selectforeground"),p["accent_text"])
                lst.destroy()
        finally:root.destroy()
    def test_pokemon_theme_preferences(self):
        from responsive_ui import PALETTES,THEME_CHOICES,apply_design,load_theme,save_theme,design_palette
        import tempfile
        root=tk.Tk()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                p=pathlib.Path(tmp)/"theme.json"
                self.assertEqual(load_theme(p),"system")
                for key,_ in THEME_CHOICES:
                    save_theme(key,p)
                    self.assertEqual(load_theme(p),key)
                    if key!="system":
                        apply_design(root,theme=key)
                        self.assertEqual(design_palette(root),PALETTES[key])
                        self.assertEqual(ttk.Style(root).lookup("Primary.TButton","background"),PALETTES[key]["accent"])
                with self.assertRaises(ValueError):save_theme("invalid",p)
                p.write_text("invalid json",encoding="utf-8")
                self.assertEqual(load_theme(p),"system")
        finally:root.destroy()
    def test_hunt_sections_keep_values(self):
        root=tk.Tk()
        try:
            c=tk.Canvas(root,width=300,height=200);c.pack()
            form=ttk.Frame(c);c.create_window(0,0,window=form,anchor="nw")
            vals=[tk.StringVar(root,value=str(i)) for i in (2,13,19)]
            widgets=[ttk.Entry(form,textvariable=v) for v in vals]
            for w,row in zip(widgets,(2,13,19)):w.grid(row=row,column=0)
            page=tk.StringVar(root,value="Hunt")
            sections=gui.HuntSections(form,c,page)
            for key,index in (("Hunt",0),("Advanced",1),("Team",2),("Hunt",0)):
                page.set(key);sections.show();root.update()
                self.assertEqual([bool(w.winfo_manager()) for w in widgets],[i==index for i in range(3)])
            self.assertEqual([v.get() for v in vals],["2","13","19"])
        finally:root.destroy()

    def test_easy_advanced_and_shiny_state(self):
        from responsive_ui import ui_mode_variable,apply_design
        root=tk.Tk()
        try:
            apply_design(root,theme="gengar")
            self.assertEqual(ui_mode_variable(root).get(),"Easy")
            ui_mode_variable(root).set("Advanced")
            self.assertEqual(ui_mode_variable(root).get(),"Advanced")
            c=tk.Canvas(root);c.pack()
            form=ttk.Frame(c);c.create_window(0,0,window=form,anchor="nw")
            v=tk.StringVar(root,value="1")
            shiny=gui.ShinyRequirement(form,v);shiny.grid(row=3,column=0)
            nature=tk.StringVar(root,value="Adamant")
            entry=ttk.Entry(form,textvariable=nature);entry.grid(row=5,column=0)
            limit_presets=ttk.Label(form,text="Search presets");limit_presets.grid(row=18,column=0)
            direct=tk.BooleanVar(root,value=True)
            direct_control=ttk.Checkbutton(form,text="Direct RNG",variable=direct);direct_control.grid(row=20,column=0)
            section=tk.StringVar(root,value="Hunt")
            mode=tk.StringVar(root,value="Easy")
            sections=gui.HuntSections(form,c,section,mode)
            sections.show();root.update()
            self.assertTrue(shiny.winfo_manager())
            self.assertTrue(direct_control.winfo_manager())
            direct_control.invoke();self.assertFalse(direct.get())
            self.assertFalse(entry.winfo_manager())
            self.assertFalse(limit_presets.winfo_manager())
            self.assertEqual(shiny.state_text.get(),"SHINY ON")
            shiny.off.invoke();self.assertEqual(v.get(),"0")
            self.assertEqual(shiny.state_text.get(),"SHINY OFF")
            mode.set("Advanced");sections.show();root.update()
            self.assertTrue(entry.winfo_manager())
            self.assertTrue(direct_control.winfo_manager())
            self.assertFalse(direct.get())
            self.assertFalse(limit_presets.winfo_manager())
            section.set("Advanced");sections.show();root.update()
            self.assertTrue(limit_presets.winfo_manager())
            section.set("Hunt");sections.show();root.update()
            self.assertEqual(nature.get(),"Adamant")
            self.assertEqual(v.get(),"0")
            shiny.on.invoke();self.assertEqual(v.get(),"1")
            self.assertEqual(shiny.state_label.cget("style"),"ShinyOn.TLabel")
            shiny.destroy()
            v.set("0")
        finally:root.destroy()

    def test_easy_effective_settings_and_limit_presets(self):
        from intelligent_hunt import command,NATURES,MAX_WILD_ATTEMPTS,MAX_WILD_HORIZON
        raw={"mode":"wild","species":"Pikachu","shiny_only":"0","auto_catch":True,"repeat":"2",
             "nature":"Timid","minimum":"25,25,25,25,25,25","maximum":"31,31,31,31,31,31",
             "min_total":"150","gender":"Male","ability":"Static","axis":"1","workers":"8",
             "balanced":False,"replay":"100","horizon":"1048576","attempts":"65536"}
        original=raw.copy()
        easy=gui.effective_hunt_settings(raw,"Easy")
        self.assertEqual(raw,original)
        for key in ("mode","species","shiny_only","auto_catch","repeat"):
            self.assertEqual(easy[key],raw[key])
        self.assertEqual(easy["nature"],"Any")
        self.assertEqual(easy["minimum"],"0,0,0,0,0,0")
        self.assertEqual(easy["ability"],"Any")
        self.assertEqual(easy["gender"],"Any")
        self.assertEqual(easy["replay"],"")
        self.assertTrue(easy["balanced"])
        self.assertEqual(gui.effective_hunt_settings(raw,"Advanced"),raw)
        self.assertEqual(gui.effective_hunt_settings(raw,"Easy",True),raw)
        self.assertEqual(gui.search_limit_preset("Maximum","wild")["attempts"],str(MAX_WILD_ATTEMPTS))
        self.assertEqual(gui.search_limit_preset("Maximum","wild")["horizon"],str(MAX_WILD_HORIZON))
        self.assertEqual(gui.search_limit_preset("Deep","starter")["horizon"],"2147483648")
        self.assertEqual(gui.search_limit_preset("Maximum","starter")["horizon"],"4294000000")
        self.assertEqual(gui.search_limit_preset("Quick","starter")["horizon"],"65536")
        for mode in ("wild","starter"):
            for name in gui.SEARCH_LIMIT_PRESETS:
                limits=gui.search_limit_preset(name,mode)
                command("engine","rom","state","out",mode,**limits)
        root=tk.Tk()
        try:
            from responsive_ui import ui_mode_variable
            ui_mode_variable(root).set("Advanced")
        finally:root.destroy()
        root=tk.Tk()
        try:self.assertEqual(ui_mode_variable(root).get(),"Easy")
        finally:root.destroy()

if __name__=="__main__":unittest.main()
