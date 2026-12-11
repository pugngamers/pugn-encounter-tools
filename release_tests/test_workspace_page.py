import os
import sys
import unittest
from pathlib import Path
import tkinter as tk
from tkinter import ttk

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from responsive_ui import InlinePage,Sheet,workspace_page,show_workspace_page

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

if __name__=="__main__":unittest.main()
