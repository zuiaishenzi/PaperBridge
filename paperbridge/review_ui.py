"""Non-blocking desktop paragraph review dialog."""
import queue
import threading
from pathlib import Path
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
from .local_repair import load_review


def open_review(app):
    path=filedialog.askopenfilename(title='选择译文问题报告',initialdir=str(Path(app.last_output).parent) if app.last_output else None,filetypes=[('问题报告','*.report.json')])
    if not path:return
    try:report=load_review(path)
    except ValueError:
        source=filedialog.askopenfilename(title='请选择该报告对应的原文 PDF',filetypes=[('原文 PDF','*.pdf')])
        if not source:return
        try:report=load_review(path,source)
        except Exception as exc:messagebox.showerror('问题报告',str(exc));return
    except Exception as exc:messagebox.showerror('问题报告',str(exc));return
    win=tk.Toplevel(app.root);win.title('PaperBridge · 查看与修复问题段落');win.geometry('920x700')
    ttk.Label(win,text='选择问题后可单独补译；重新排版不调用接口。修复结果另存为新文件。',padding=12).pack(fill='x')
    listing=tk.Listbox(win,selectmode='extended',exportselection=False,height=7);listing.pack(fill='x',padx=12)
    panes=ttk.Panedwindow(win,orient='horizontal');panes.pack(fill='both',expand=True,padx=12,pady=10)
    fields=[]
    for title in ('原文 / 完整问题段落','当前译文'):
        frame=ttk.Frame(panes);panes.add(frame,weight=1);ttk.Label(frame,text=title).pack(anchor='w')
        box=tk.Text(frame,wrap='word',font=('Microsoft YaHei',11));box.pack(fill='both',expand=True);fields.append(box)
    status=tk.StringVar();ttk.Label(win,textvariable=status,padding=12,wraplength=880).pack(fill='x')
    actions=ttk.Frame(win,padding=12);actions.pack(fill='x');events=queue.Queue();cancel=threading.Event();buttons=[];busy=[False]
    if not hasattr(app,'repair_cancels'):app.repair_cancels=[]
    app.repair_cancels.append(cancel)
    current=[report,path]
    def refresh():
        listing.delete(0,'end')
        for issue in current[0]['issues']:listing.insert('end',f"第 {issue.get('page','?')} 页 · {issue.get('message','需检查')}")
        status.set(f"{len(current[0]['issues'])} 个问题；旧报告若没有完整译文索引，将限制修复以保护现有译文。")
        if listing.size():listing.selection_set(0);show()
    def show(*_):
        selection=listing.curselection()
        if not selection:return
        issue=current[0]['issues'][selection[0]]
        for field,key in zip(fields,('source_text','current_text')):
            field.configure(state='normal');field.delete('1.0','end');field.insert('1.0',issue.get(key,''));field.configure(state='disabled')
    listing.bind('<<ListboxSelect>>',show)
    def submit(action):
        selected=[current[0]['issues'][i]['id'] for i in listing.curselection()]
        if not selected or busy[0]:return
        conf=dict(app.conf);conf['allow_incomplete']=True;conf['_repair_request']={'report_path':current[1],'action':action,'issue_ids':selected}
        busy[0]=True;cancel.clear()
        for button in buttons:button.configure(state='disabled')
        def task():
            try:
                from .document_jobs import run_isolated
                result=run_isolated(current[0]['source'],conf,progress=lambda d,t,m:events.put(('status',m)),cancel=cancel)
                events.put(('done',result))
            except Exception as exc:events.put(('error',str(exc)))
        threading.Thread(target=task,daemon=True).start()
    for label,action in [('补译所选段落','translate'),('仅重新排版','layout'),('自动修复所选问题','auto')]:
        button=ttk.Button(actions,text=label,command=lambda a=action:submit(a));button.pack(side='left',padx=4);buttons.append(button)
    ttk.Button(actions,text='取消修复',command=cancel.set).pack(side='left',padx=4)
    def poll():
        if not win.winfo_exists():return
        try:
            while True:
                kind,value=events.get_nowait()
                if kind=='status':status.set(value)
                else:
                    busy[0]=False
                    for button in buttons:button.configure(state='normal')
                    if kind=='error':status.set(value)
                    else:
                        current[:]=[value,str(Path(value['output']).with_suffix('.report.json'))];app.last_output=value['output'];refresh();status.set('修复结果已另存：'+value['output'])
        except queue.Empty:pass
        win.after(100,poll)
    def close():
        cancel.set()
        if cancel in app.repair_cancels:app.repair_cancels.remove(cancel)
        win.destroy()
    win.protocol('WM_DELETE_WINDOW',close);refresh();poll()
