"""Tk widgets and styles for the desktop workspace."""
import tkinter as tk
from tkinter import ttk

BG='#f4f6fa'
INK='#172b43'
MUTED='#64748b'
BLUE='#2563eb'

def configure_styles(root):
    style=ttk.Style(root);style.theme_use('clam')
    style.configure('.',font=('Microsoft YaHei UI',10),background=BG,foreground=INK)
    style.configure('TFrame',background=BG)
    style.configure('Card.TFrame',background='white')
    style.configure('TLabel',background=BG)
    style.configure('Card.TLabel',background='white')
    style.configure('Muted.TLabel',foreground=MUTED)
    style.configure('CardMuted.TLabel',background='white',foreground=MUTED,font=('Microsoft YaHei UI',9))
    style.configure('Brand.TLabel',font=('Microsoft YaHei UI',17,'bold'))
    style.configure('CardTitle.TLabel',background='white',font=('Microsoft YaHei UI',11,'bold'))
    style.configure('Section.TLabel',font=('Microsoft YaHei UI',13,'bold'))
    style.configure('Badge.TLabel',background='#eaf0ff',foreground=BLUE,padding=(9,4),font=('Microsoft YaHei UI',9))
    style.configure('TButton',background='white',bordercolor='#d8e0ec',lightcolor='white',darkcolor='white',padding=(13,8),borderwidth=1)
    style.map('TButton',background=[('disabled','#f1f4f8'),('active','#eef3fd')],foreground=[('disabled','#a0aabe')])
    style.configure('Primary.TButton',background=BLUE,foreground='white',bordercolor=BLUE)
    style.map('Primary.TButton',background=[('disabled','#cad5e9'),('pressed','#1d4ed8'),('active','#3475f3')],foreground=[('disabled','#f8fafc'),('!disabled','white')])
    style.configure('TEntry',fieldbackground='white',bordercolor='#d8e0ec',lightcolor='#d8e0ec',darkcolor='#d8e0ec',padding=7)
    style.map('TEntry',bordercolor=[('focus',BLUE)])
    style.configure('TCombobox',fieldbackground='white',background='#f8fafc',bordercolor='#d8e0ec',padding=6,arrowsize=13)
    style.map('TCombobox',fieldbackground=[('readonly','white')],foreground=[('readonly',INK)])
    style.configure('TSpinbox',fieldbackground='white',bordercolor='#d8e0ec',padding=6)
    style.configure('TRadiobutton',background='white',padding=(0,3))
    style.map('TRadiobutton',background=[('active','white')])
    style.configure('TNotebook',background=BG,borderwidth=0,bordercolor=BG,lightcolor=BG,darkcolor=BG,tabmargins=(0,0,0,12))
    style.configure('TNotebook.Tab',background=BG,foreground=MUTED,padding=(20,10),borderwidth=0)
    style.map('TNotebook.Tab',background=[('selected','white')],foreground=[('selected',BLUE)],padding=[('selected',(20,10)),('!selected',(20,10))])
    style.configure('Horizontal.TProgressbar',troughcolor='#edf1f7',background=BLUE,bordercolor='#edf1f7',lightcolor='#edf1f7',darkcolor='#edf1f7',borderwidth=0,thickness=6)
    return style

class ScrollPage(ttk.Frame):
    def __init__(self,parent):
        super().__init__(parent)
        self.columnconfigure(0,weight=1);self.rowconfigure(0,weight=1)
        self.canvas=tk.Canvas(self,bg=BG,highlightthickness=0,borderwidth=0)
        self.canvas.grid(row=0,column=0,sticky='nsew')
        self.bar=ttk.Scrollbar(self,orient='vertical',command=self.canvas.yview)
        self.bar.grid(row=0,column=1,sticky='ns')
        self.body=ttk.Frame(self.canvas,padding=(0,0,2,8))
        self.window=self.canvas.create_window(0,0,window=self.body,anchor='nw')
        self.canvas.configure(yscrollcommand=self._scrollbar)
        self.body.bind('<Configure>',lambda e:self.canvas.configure(scrollregion=self.canvas.bbox('all')))
        self.canvas.bind('<Configure>',lambda e:self.canvas.itemconfigure(self.window,width=e.width))
        self.bind_all('<MouseWheel>',self._wheel,add='+')

    def _scrollbar(self,first,last):
        self.bar.set(first,last)
        if float(first)<=0 and float(last)>=1:self.bar.grid_remove()
        else:self.bar.grid()

    def _wheel(self,event):
        widget=event.widget
        if isinstance(widget,(ttk.Combobox,ttk.Spinbox)):return
        while widget:
            if widget is self.body:
                if self.canvas.bbox('all')[3]>self.canvas.winfo_height():self.canvas.yview_scroll(-int(event.delta/120),'units')
                return
            widget=getattr(widget,'master',None)

def card(parent,title=None):
    frame=ttk.Frame(parent,style='Card.TFrame',padding=16)
    frame.columnconfigure(0,weight=1)
    if title:ttk.Label(frame,text=title,style='CardTitle.TLabel').grid(row=0,column=0,sticky='w',pady=(0,10))
    return frame
