import os
import queue
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from . import config
from .llm import Translator, Cancelled
from .pdf import extract, run
from .server import Bridge
from .model_options import MODEL_PRESETS, THINKING_CHOICES, thinking_hint, thinking_parameters

class App:
    def __init__(self,root):
        from .desktop_ui import configure_styles,ScrollPage,card,BG,BLUE
        self.root,self.events=root,queue.Queue()
        self.conf,self.cancel,self.busy,self.last_output=config.load(),threading.Event(),False,None
        self.bridge=None;self.task_type='';self.log_visible=False;self.advanced_visible=False
        root.title('PaperBridge · 文献翻译')
        root.geometry(f'1040x{min(800,root.winfo_screenheight()-100)}');root.minsize(860,640);root.configure(bg=BG)
        configure_styles(root)
        self.vars={k:tk.StringVar(value=str(v)) for k,v in self.conf.items()}
        self.path=tk.StringVar();self.file_name=tk.StringVar(value='选择一篇英文文献')
        self.selected_paths=[]
        self.document_jobs={};self.document_pool=None;self.document_conf=None;self.document_errors=0;self.document_warnings=0
        self.file_summary=tk.StringVar(value='支持文本型 PDF · 参考文献原样保留')
        self.settings_summary=tk.StringVar()
        self.status=tk.StringVar(value='选择 PDF，确认输出选项后开始翻译。')
        self.phase=tk.StringVar(value='就绪');self.percent=tk.StringVar(value='0%')
        self.bridge_state=tk.StringVar(value='服务未启动')
        self.lock_buttons=[]
        outer=ttk.Frame(root,padding=(24,18));outer.pack(fill='both',expand=True)
        outer.columnconfigure(0,weight=1);outer.rowconfigure(1,weight=1)
        header=ttk.Frame(outer);header.grid(row=0,column=0,sticky='ew',pady=(0,16))
        header.columnconfigure(1,weight=1)
        ttk.Label(header,text='PaperBridge',style='Brand.TLabel').grid(row=0,column=1,sticky='w')
        ttk.Label(header,text='文献翻译 · 1.0.24',style='Muted.TLabel').grid(row=0,column=2)
        self.notebook=ttk.Notebook(outer);self.notebook.grid(row=1,column=0,sticky='nsew')
        self.pages={}
        for key,label in [('translate','文献翻译'),('settings','接口设置'),('zotero','Zotero')]:
            page=ScrollPage(self.notebook);self.pages[key]=page;self.notebook.add(page,text=label)
            page.body.columnconfigure(0,weight=1)
        body=self.pages['translate'].body
        source=card(body);source.grid(row=0,column=0,sticky='ew',pady=(0,12))
        source.columnconfigure(1,weight=0)
        self.file_name_label=ttk.Label(source,textvariable=self.file_name,style='CardTitle.TLabel',wraplength=990)
        self.file_name_label.grid(row=0,column=0,columnspan=2,sticky='w')
        ttk.Label(source,textvariable=self.file_summary,style='CardMuted.TLabel').grid(row=1,column=0,columnspan=2,sticky='w',pady=(5,8))
        self.path_entry=ttk.Entry(source,textvariable=self.path)
        file_actions=ttk.Frame(source,style='Card.TFrame');file_actions.grid(row=2,column=0,columnspan=2,sticky='w')
        self.choose_button=ttk.Button(file_actions,text='选择 PDF',command=self.choose);self.choose_button.pack(side='left')
        self.inspect_button=ttk.Button(file_actions,text='分析文献',command=self.inspect);self.inspect_button.pack(side='left',padx=(8,0))
        self.lock_buttons.extend([self.choose_button,self.inspect_button])
        self.choices={
            'mode':{'双语对照':'bilingual','仅中文':'chinese','同时保存':'both'},
            'formulas':{'保留原貌':'keep','翻译公式说明':'translate','省略公式':'omit'},
            'code':{'保留原貌':'keep','翻译代码注释':'translate','省略代码':'omit'}}
        self.choice_vars={key:tk.StringVar(value=next(label for label,value in mapping.items() if value==self.conf[key])) for key,mapping in self.choices.items()}
        options=ttk.Frame(body);options.grid(row=1,column=0,sticky='ew',pady=(0,12))
        options.columnconfigure(0,weight=1,uniform='options');options.columnconfigure(1,weight=1,uniform='options')
        output=card(options,'输出选项');output.grid(row=0,column=0,columnspan=2,sticky='nsew')
        self.output_card=output;self.advanced_widgets=[]
        output.columnconfigure(0,weight=0)
        output.columnconfigure(1,weight=1)
        modes=ttk.Frame(output,style='Card.TFrame');modes.grid(row=1,column=0,columnspan=2,sticky='w')
        for label in self.choices['mode']:
            ttk.Radiobutton(modes,text=label,value=label,variable=self.choice_vars['mode']).pack(side='left',padx=(0,16))
        self.mode_hint=tk.StringVar()
        ttk.Label(output,textvariable=self.mode_hint,style='CardMuted.TLabel').grid(row=2,column=0,columnspan=2,sticky='w',pady=(3,10))
        self.choice_vars['mode'].trace_add('write',self.update_mode_hint);self.update_mode_hint()
        ttk.Label(output,text='保留原图 · 翻译图注 · 正文连续排版',style='CardMuted.TLabel').grid(row=3,column=0,columnspan=2,sticky='w')
        for row,(label,key) in enumerate([('公式','formulas'),('代码','code')],4):
            label_widget=ttk.Label(output,text=label,style='Card.TLabel');label_widget.grid(row=row,column=0,sticky='w',padx=(0,12),pady=5)
            choice=ttk.Combobox(output,textvariable=self.choice_vars[key],values=list(self.choices[key]),state='readonly',width=23);choice.grid(row=row,column=1,sticky='w')
            self.advanced_widgets.extend([label_widget,choice]);label_widget.grid_remove();choice.grid_remove()
        self.advanced_button=ttk.Button(output,text='更多选项 ▾',command=self.toggle_advanced)
        self.advanced_button.grid(row=6,column=0,columnspan=2,sticky='w',pady=(10,0))
        refs=card(options,'参考文献');refs.grid(row=0,column=1,sticky='nsew',padx=(6,0))
        ttk.Label(refs,text='参考文献保留英文，不提交翻译。',style='CardMuted.TLabel').grid(row=1,column=0,sticky='w',pady=(0,10))
        self.reference_mode=tk.StringVar(value='manual' if int(self.conf['reference_page']) else 'auto')
        ref_modes=ttk.Frame(refs,style='Card.TFrame');ref_modes.grid(row=2,column=0,sticky='w')
        for label,value in [('自动识别','auto'),('指定页码','manual')]:
            ttk.Radiobutton(ref_modes,text=label,value=value,variable=self.reference_mode,command=self.toggle_references).pack(side='left',padx=(0,20))
        ranges=ttk.Frame(refs,style='Card.TFrame');ranges.grid(row=3,column=0,sticky='w',pady=(12,0))
        self.reference_entries=[]
        for column,(label,key) in enumerate([('起始页','reference_page'),('结束页','reference_end_page')]):
            ttk.Label(ranges,text=label,style='CardMuted.TLabel').grid(row=0,column=column,sticky='w',pady=(0,5))
            entry=ttk.Entry(ranges,textvariable=self.vars[key],width=8);entry.grid(row=1,column=column,padx=(0,12),sticky='w')
            self.reference_entries.append(entry)
        ttk.Label(refs,text='结束页填 0 表示自动判断结束位置。',style='CardMuted.TLabel').grid(row=4,column=0,sticky='w',pady=(12,0))
        self.toggle_references()
        self.reference_card=refs;refs.grid_remove()
        directory=card(body);directory.grid(row=2,column=0,sticky='ew',pady=(0,12))
        directory.columnconfigure(0,weight=0)
        directory.columnconfigure(1,weight=1)
        ttk.Label(directory,text='输出目录',style='Card.TLabel').grid(row=0,column=0,padx=(0,12))
        ttk.Entry(directory,textvariable=self.vars['output_dir']).grid(row=0,column=1,sticky='ew')
        folder=ttk.Button(directory,text='更改',command=self.choose_output);folder.grid(row=0,column=2,padx=(10,0));self.lock_buttons.append(folder)
        ttk.Button(directory,text='打开目录',command=self.open_directory).grid(row=0,column=3,padx=(8,0))
        self.build_settings(card)
        self.build_zotero(card)
        task=card(outer);task.grid(row=2,column=0,sticky='ew',pady=(12,0));task.columnconfigure(1,weight=1)
        task.columnconfigure(0,weight=0)
        ttk.Label(task,text='任务进度',style='CardTitle.TLabel').grid(row=0,column=0,sticky='w')
        ttk.Label(task,textvariable=self.phase,style='Badge.TLabel').grid(row=0,column=1,sticky='w',padx=12)
        ttk.Label(task,textvariable=self.percent,style='CardMuted.TLabel').grid(row=0,column=2,sticky='e')
        self.status_label=ttk.Label(task,textvariable=self.status,style='CardMuted.TLabel',wraplength=780)
        self.status_label.grid(row=1,column=0,columnspan=3,sticky='w',pady=(8,9))
        self.progress=ttk.Progressbar(task,mode='determinate');self.progress.grid(row=2,column=0,columnspan=3,sticky='ew')
        actions=ttk.Frame(task,style='Card.TFrame');actions.grid(row=3,column=0,columnspan=3,sticky='ew',pady=(12,0));actions.columnconfigure(0,weight=1)
        self.details_button=ttk.Button(actions,text='显示任务日志',command=self.toggle_log);self.details_button.grid(row=0,column=0,sticky='w')
        self.result_button=ttk.Button(actions,text='打开译文',command=self.open_output,state='disabled');self.result_button.grid(row=0,column=1,padx=(0,8))
        from .review_ui import open_review
        ttk.Button(actions,text='查看与修复问题…',command=lambda:open_review(self)).grid(row=0,column=4,padx=8)
        self.cancel_button=ttk.Button(actions,text='取消任务',command=self.cancel_task,state='disabled');self.cancel_button.grid(row=0,column=2,padx=(0,8))
        self.start_button=ttk.Button(actions,text='开始翻译',style='Primary.TButton',command=self.start);self.start_button.grid(row=0,column=3)
        self.log_frame=ttk.Frame(outer);self.log_frame.grid(row=3,column=0,sticky='ew',pady=(10,0));self.log_frame.columnconfigure(0,weight=1)
        self.log=tk.Text(self.log_frame,height=5,bg='white',fg='#475569',font=('Microsoft YaHei UI',9),relief='flat',padx=12,pady=8,state='disabled',wrap='word')
        self.log.grid(row=0,column=0,sticky='ew');scroll=ttk.Scrollbar(self.log_frame,command=self.log.yview);scroll.grid(row=0,column=1,sticky='ns');self.log.configure(yscrollcommand=scroll.set)
        self.log_frame.grid_remove()
        self.path.trace_add('write',self.file_changed)
        for key in ('model','base_url','api_key'):self.vars[key].trace_add('write',self.update_settings_summary)
        self.update_settings_summary()
        self.write('原图保留，图注翻译为中文；正文跨栏、跨页连续排版。')
        root.bind('<Control-o>',lambda e:self.choose() if not self.busy else None)
        root.bind('<Control-Return>',lambda e:self.start() if not self.busy else None)
        root.bind('<Escape>',lambda e:self.cancel_task() if self.busy else None)
        root.bind('<Configure>',self.resize_status,add='+')
        root.after(100,self.poll);root.protocol('WM_DELETE_WINDOW',self.close)

    def build_settings(self,card):
        body=self.pages['settings'].body
        ttk.Label(body,text='连接你的翻译模型',style='Section.TLabel').grid(row=0,column=0,sticky='w',pady=(0,4))
        ttk.Label(body,text='支持 OpenAI 兼容接口，密钥仅在本机加密保存。',style='Muted.TLabel').grid(row=1,column=0,sticky='w',pady=(0,14))
        connection=card(body,'模型与密钥');connection.grid(row=2,column=0,sticky='ew',pady=(0,12));connection.columnconfigure(1,weight=1)
        connection.columnconfigure(0,weight=0)
        for row,(label,key) in enumerate([('服务地址','base_url'),('模型名称','model'),('API 密钥','api_key')],1):
            ttk.Label(connection,text=label,style='Card.TLabel').grid(row=row,column=0,sticky='w',padx=(0,20),pady=7)
            entry=(ttk.Combobox(connection,textvariable=self.vars[key],values=MODEL_PRESETS)
                   if key=='model' else ttk.Entry(connection,textvariable=self.vars[key],show='●' if key=='api_key' else ''))
            entry.grid(row=row,column=1,sticky='ew')
            if key=='api_key':
                self.key_entry=entry;self.key_visible=False
                self.key_button=ttk.Button(connection,text='显示',command=self.toggle_key);self.key_button.grid(row=row,column=2,padx=(8,0))
        ttk.Label(connection,text='思考模式',style='Card.TLabel').grid(row=4,column=0,sticky='w',pady=7)
        self.thinking_choice=tk.StringVar(value=next(label for label,value in THINKING_CHOICES.items()
            if value==self.conf.get('thinking_mode','auto')))
        thinking_buttons=ttk.Frame(connection,style='Card.TFrame');thinking_buttons.grid(row=4,column=1,sticky='w')
        self.thinking_buttons=[]
        for label in THINKING_CHOICES:
            button=ttk.Radiobutton(thinking_buttons,text=label,value=label,variable=self.thinking_choice)
            button.pack(side='left',padx=(0,12));self.thinking_buttons.append(button)
        self.thinking_status=tk.StringVar()
        ttk.Label(connection,textvariable=self.thinking_status,style='CardMuted.TLabel',wraplength=650).grid(row=5,column=1,sticky='w',pady=(4,0))
        def update_thinking(*_):
            self.thinking_status.set(thinking_hint(self.vars['base_url'].get(),self.vars['model'].get(),THINKING_CHOICES[self.thinking_choice.get()]))
        for variable in (self.vars['base_url'],self.vars['model'],self.thinking_choice):variable.trace_add('write',update_thinking)
        update_thinking()
        self.engine_choice=tk.StringVar(value=self.conf.get('engine','babeldoc'))
        ttk.Label(connection,text='排版内核',style='Card.TLabel').grid(row=6,column=0,sticky='w',pady=7)
        engines=ttk.Frame(connection,style='Card.TFrame');engines.grid(row=6,column=1,sticky='w')
        self.engine_buttons=[]
        for label,value in [('专业精排（BabelDOC，推荐）','babeldoc'),('旧版兼容','legacy')]:
            button=ttk.Radiobutton(engines,text=label,value=value,variable=self.engine_choice)
            button.pack(side='left',padx=(0,12));self.engine_buttons.append(button)
        ttk.Label(connection,text='专业内核保留公式与图表；参考文献原样恢复。',style='CardMuted.TLabel').grid(row=7,column=1,sticky='w')
        advanced=card(body,'性能参数');advanced.grid(row=3,column=0,sticky='ew',pady=(0,12))
        advanced.columnconfigure(0,weight=0);advanced.columnconfigure(1,weight=0);advanced.columnconfigure(2,weight=1)
        specs=[('并发请求','concurrency',1,16,'同时处理的请求数。建议先从 4 路开始。'),
               ('请求总超时 / 秒','timeout',5,600,'包含重试；超时后记录失败，不会一直等待。'),
               ('每段字符上限','max_chars',200,12000,'长段落按此上限拆分请求。')]
        legacy_widgets=[]
        for row,(label,key,low,high,hint) in enumerate(specs,1):
            ttk.Label(advanced,text=label,style='Card.TLabel').grid(row=row,column=0,sticky='w',padx=(0,18),pady=8)
            ttk.Spinbox(advanced,textvariable=self.vars[key],from_=low,to=high,width=9).grid(row=row,column=1,sticky='w')
            ttk.Label(advanced,text=hint,style='CardMuted.TLabel',wraplength=450).grid(row=row,column=2,sticky='w',padx=(20,0))
            if key=='max_chars':legacy_widgets.extend(advanced.grid_slaves(row=row))
        ttk.Label(advanced,text='每秒请求上限',style='Card.TLabel').grid(row=6,column=0,sticky='w',pady=8)
        ttk.Spinbox(advanced,textvariable=self.vars['qps'],from_=1,to=20,width=9).grid(row=6,column=1,sticky='w')
        ttk.Label(advanced,text='专业内核限速。建议 4；并发可设 8。',style='CardMuted.TLabel').grid(row=6,column=2,sticky='w',padx=(20,0))
        self.auto_glossary=tk.BooleanVar(value=bool(self.conf.get('auto_glossary',False)))
        ttk.Checkbutton(advanced,text='自动提取专业术语（提高一致性，增加请求与耗时）',variable=self.auto_glossary).grid(row=7,column=0,columnspan=3,sticky='w',pady=8)
        ttk.Label(advanced,text='同时翻译文件数',style='Card.TLabel').grid(row=8,column=0,sticky='w',pady=8)
        ttk.Spinbox(advanced,textvariable=self.vars['file_concurrency'],from_=1,to=4,width=9).grid(row=8,column=1,sticky='w')
        ttk.Label(advanced,text='默认2篇；请求并发和QPS在文件间分配。',style='CardMuted.TLabel').grid(row=8,column=2,sticky='w',padx=(20,0))
        self.allow_incomplete=tk.BooleanVar(value=bool(self.conf.get('allow_incomplete',True)))
        ttk.Checkbutton(advanced,text='发现漏译或遮挡仍导出，并标记问题页',variable=self.allow_incomplete).grid(row=9,column=0,columnspan=3,sticky='w',pady=8)
        self.batch_requests=tk.BooleanVar(value=bool(self.conf.get('batch_requests',True)))
        ttk.Checkbutton(advanced,text='合并短段请求（减少网络往返，译文仍逐段排版）',variable=self.batch_requests).grid(row=4,column=0,columnspan=3,sticky='w',pady=8)
        self.structure_protection=tk.BooleanVar(value=bool(self.conf.get('structure_protection',True)))
        ttk.Checkbutton(advanced,text='公式与表格结构保护（保留原始绘制，推荐开启）',variable=self.structure_protection).grid(row=5,column=0,columnspan=3,sticky='w',pady=8)
        legacy_widgets.extend(advanced.grid_slaves(row=4)+advanced.grid_slaves(row=5))
        def show_engine_options(*_):
            professional=self.engine_choice.get()=='babeldoc'
            for widget in legacy_widgets:
                if professional:widget.grid_remove()
                else:widget.grid()
            for row in (6,7):
                for widget in advanced.grid_slaves(row=row):
                    if not professional:widget.grid_remove()
            if professional:
                for widget in professional_widgets:widget.grid()
            for widget in self.advanced_widgets:
                if professional:widget.grid_remove()
                elif self.advanced_visible:widget.grid()
                if isinstance(widget,ttk.Combobox):widget.configure(state='readonly')
        professional_widgets=advanced.grid_slaves(row=6)+advanced.grid_slaves(row=7)
        self.engine_choice.trace_add('write',show_engine_options);show_engine_options()
        buttons=ttk.Frame(body);buttons.grid(row=4,column=0,sticky='w')
        save=ttk.Button(buttons,text='保存设置',style='Primary.TButton',command=self.save);save.pack(side='left')
        test=ttk.Button(buttons,text='测试连接',command=self.test_connection);test.pack(side='left',padx=8)
        prepare=ttk.Button(buttons,text='准备专业引擎',command=self.prepare_engine);prepare.pack(side='left',padx=8)
        self.lock_buttons.extend([save,test,prepare])

    def build_zotero(self,card):
        body=self.pages['zotero'].body
        ttk.Label(body,text='从 Zotero 右键翻译文献',style='Section.TLabel').grid(row=0,column=0,sticky='w',pady=(0,4))
        ttk.Label(body,text='Zotero 与桌面端分别保存配置；插件后台引擎按需启动。',style='Muted.TLabel').grid(row=1,column=0,sticky='w',pady=(0,14))
        steps=card(body,'使用步骤');steps.grid(row=2,column=0,sticky='ew')
        for row,text in enumerate(['1   安装 PaperBridge 1.0.6 插件。','2   在 Zotero 的“翻译设置（独立）”中保存接口配置。','3   右键文献或 PDF → PaperBridge 翻译 → 选择输出形式。','4   译文自动回写为附件，后台引擎随即退出。'],1):
            ttk.Label(steps,text=text,style='Card.TLabel').grid(row=row,column=0,sticky='w',pady=7)
        ttk.Button(steps,text='打开插件安装包目录',command=lambda:self.open_directory(config.ROOT/'dist')).grid(row=5,column=0,sticky='w',pady=(12,0))
        # Keep the previous bridge method available for existing integrations.
        self.bridge_button=ttk.Button(body,text='启动旧版桥接服务',command=self.start_bridge)
        self.lock_buttons.append(self.bridge_button)

    def update_mode_hint(self,*args):
        self.mode_hint.set({'双语对照':'左侧英文，右侧中文；长内容可续页。','仅中文':'保留图片，正文自动续排。','同时保存':'一次翻译，保存双语对照和中文两份 PDF。'}[self.choice_vars['mode'].get()])

    def update_settings_summary(self,*args):
        configured=all(self.vars[key].get().strip() for key in ('base_url','model','api_key'))
        model=self.vars['model'].get().strip()
        self.settings_summary.set(('当前模型：'+(model[:56]+'…' if len(model)>56 else model)) if configured else '尚未配置完整接口 · 请先填写服务地址、模型和密钥')

    def file_changed(self,*args):
        if self.selected_paths and self.path.get()!=self.selected_paths[0]:self.selected_paths=[]
        path=self.path.get().strip();self.file_name.set(Path(path).name if path else '选择一篇英文文献')
        if len(self.selected_paths)>1:self.file_name.set(f'已选择 {len(self.selected_paths)} 篇文献 · '+Path(path).name)
        self.file_summary.set('点击“分析文献”查看页数与参考范围。' if path else '支持文本型 PDF · 参考文献原样保留')
        self.last_output=None;self.result_button.configure(state='disabled')

    def toggle_key(self):
        self.key_visible=not self.key_visible;self.key_entry.configure(show='' if self.key_visible else '●')
        self.key_button.configure(text='隐藏' if self.key_visible else '显示')

    def toggle_references(self):
        for entry in self.reference_entries:entry.configure(state='normal' if self.reference_mode.get()=='manual' else 'disabled')

    def toggle_log(self):
        self.log_visible=not self.log_visible
        if self.log_visible:self.log_frame.grid()
        else:self.log_frame.grid_remove()
        self.details_button.configure(text='收起任务日志' if self.log_visible else '显示任务日志')

    def toggle_advanced(self):
        self.advanced_visible=not self.advanced_visible
        self.output_card.grid_configure(columnspan=1 if self.advanced_visible else 2,padx=(0,6) if self.advanced_visible else 0)
        for widget in [self.reference_card,*self.advanced_widgets]:
            if self.advanced_visible and (widget is self.reference_card or self.engine_choice.get()=='legacy'):widget.grid()
            else:widget.grid_remove()
        self.advanced_button.configure(text='收起选项 ▴' if self.advanced_visible else '更多选项 ▾')

    def resize_status(self,event):
        if event.widget is self.root:
            width=max(300,event.width-110)
            self.status_label.configure(wraplength=width)
            self.file_name_label.configure(wraplength=width)

    def open_directory(self,path=None):
        path=Path(path or self.vars['output_dir'].get())
        if path.is_dir():os.startfile(str(path))
        else:messagebox.showinfo('目录不存在','输出目录会在首次翻译时创建。')

    def validate_file(self):
        path=Path(self.path.get().strip())
        if not path.is_file() or path.suffix.lower()!='.pdf':
            self.notebook.select(self.pages['translate']);self.path_entry.focus_set()
            messagebox.showinfo('选择文献','请先选择一个可读取的 PDF 文件。');return None
        return str(path)

    def cancel_task(self):
        if self.busy:
            for job in self.document_jobs.values():job['cancel'].set()
            self.cancel.set();self.phase.set('正在取消');self.status.set('正在停止任务，已成功的译文缓存会保留。')
            self.cancel_button.configure(state='disabled')


    def write(self,text):
        self.log.configure(state='normal');self.log.insert('end',text+'\n');self.log.see('end');self.log.configure(state='disabled')

    def choose(self):
        paths=filedialog.askopenfilenames(filetypes=[('PDF 文献','*.pdf')])
        if paths:self.selected_paths=list(dict.fromkeys(paths));self.path.set(self.selected_paths[0])

    def choose_output(self):
        path=filedialog.askdirectory()
        if path:self.vars['output_dir'].set(path)

    def values(self):
        conf={k:v.get() for k,v in self.vars.items()}
        conf['thinking_mode']=THINKING_CHOICES[self.thinking_choice.get()]
        conf['engine']=self.engine_choice.get();conf['auto_glossary']=self.auto_glossary.get()
        conf['batch_requests']=self.batch_requests.get()
        conf['structure_protection']=self.structure_protection.get()
        conf['allow_incomplete']=self.allow_incomplete.get()
        conf['file_concurrency']=int(conf['file_concurrency'])
        if not 1<=conf['file_concurrency']<=4:raise ValueError('同时翻译文件数应为1至4。')
        thinking_parameters(conf['base_url'],conf['model'],conf['thinking_mode'])
        conf['layout']='original'
        conf.update(images='keep',caption_glossary=False,flow_paragraphs=True)
        for key,mapping in self.choices.items():conf[key]=mapping[self.choice_vars[key].get()]
        if self.reference_mode.get()=='auto':conf['reference_page']=conf['reference_end_page']='0'
        for key in ('max_chars','timeout','reference_page','reference_end_page','concurrency','qps'):conf[key]=int(conf[key])
        if not 1<=conf['qps']<=20:raise ValueError('每秒请求上限应为 1 至 20。')
        if self.reference_mode.get()=='manual' and conf['reference_page']<=0:raise ValueError('指定参考文献范围时，起始页必须大于 0。')
        if not 1 <= conf['concurrency'] <= 16:raise ValueError('并发请求数应为 1 至 16。')
        if not 5 <= conf['timeout'] <= 600:raise ValueError('请求总超时应为 5 至 600 秒。')
        if not 200 <= conf['max_chars'] <= 12000:raise ValueError('每段字符数应为 200 至 12000。')
        if conf['reference_page']<0 or conf['reference_end_page']<0:raise ValueError('参考页码不能为负数。')
        if conf['reference_end_page'] and conf['reference_end_page']<conf['reference_page']:raise ValueError('参考结束页不能早于起始页。')
        return conf

    def save(self):
        try:
            conf=self.values();config.save(conf);self.conf=conf;self.write('设置已保存；密钥已加密。')
            if not self.busy:self.status.set('设置已保存，可以开始翻译或测试连接。')
            return conf
        except Exception as exc:messagebox.showerror('设置错误',str(exc));return None

    def background(self,fn,phase='处理中',message='正在处理，请稍候…'):
        if self.busy:return
        self.busy=True;self.task_type=phase;self.cancel.clear();self.start_button.configure(state='disabled')
        self.phase.set(phase);self.status.set(message);self.progress['value']=0
        self.cancel_button.configure(state='normal');self.path_entry.configure(state='readonly')
        for button in self.lock_buttons:button.configure(state='disabled')
        self.key_visible=False;self.key_entry.configure(show='●');self.key_button.configure(text='显示')
        if phase=='翻译中':self.progress.configure(mode='determinate');self.percent.set('0%')
        else:self.progress.configure(mode='indeterminate');self.progress.start(12);self.percent.set('处理中')
        def work():
            try:self.events.put(('result',fn()))
            except Cancelled:self.events.put(('cancelled','任务已取消。已成功的译文可在下次任务中复用。'))
            except Exception as exc:self.events.put(('error',str(exc)))
            finally:self.events.put(('idle',None))
        threading.Thread(target=work,daemon=True).start()

    def inspect(self):
        if self.busy:return
        path=self.validate_file()
        if not path:return
        try:conf=self.values()
        except Exception as exc:messagebox.showerror('设置错误',str(exc));return
        def task():
            rows,report=extract(path,conf)
            return {'analysis':report}
        self.background(task,'分析文献','正在读取页数、图表和参考文献范围…')

    def test_connection(self):
        if self.busy:return
        conf=self.save()
        if conf:self.background(lambda:'连接成功：'+Translator(conf,self.cancel).translate('Tactile sensing improves robotic manipulation.'),'测试连接','正在向已配置的模型发送测试请求…')

    def prepare_engine(self):
        if self.busy:return
        from .professional import prepare
        def task():
            prepare(lambda d,t,m:self.events.put(('progress',(d,t,m))),self.cancel)
            return '专业排版引擎已准备完成。'
        self.background(task,'准备引擎','正在校验专业排版模型与中文字体…')

    def start(self):
        if self.busy and self.task_type!='翻译中':return
        path=self.validate_file()
        if not path:return
        conf=self.document_conf or self.save()
        if not conf:return
        paths=self.selected_paths or [path]
        if any(not Path(p).is_file() or Path(p).suffix.lower()!='.pdf' for p in paths):
            messagebox.showerror('文件错误','所选PDF中有文件不可读取。');return
        from .document_jobs import file_limit,file_settings
        if not self.document_pool:
            self.document_limit=file_limit(conf);self.document_conf=dict(conf);self.document_errors=0;self.document_warnings=0
            self.document_pool=ThreadPoolExecutor(max_workers=self.document_limit)
            self.last_output=None;self.result_button.configure(state='disabled')
        self.busy=True;self.task_type='翻译中';self.phase.set('翻译中')
        self.start_button.configure(state='normal',text='追加翻译');self.cancel_button.configure(state='normal')
        for button in self.lock_buttons:
            if button is not self.choose_button:button.configure(state='disabled')
        settings=file_settings(self.document_conf,self.document_limit)
        for source in paths:
            source=str(Path(source).resolve())
            if any(j['path']==source for j in self.document_jobs.values()):
                self.write('已在队列中：'+source);continue
            job_id=uuid.uuid4().hex;cancel=threading.Event()
            self.document_jobs[job_id]={'path':source,'cancel':cancel,'percent':0}
            self.document_pool.submit(self.document_task,job_id,source,settings,cancel)
            self.write('已加入翻译队列：'+source)
        self.status.set(f'队列中 {len(self.document_jobs)} 篇，可继续选择另一篇并点击“追加翻译”。')

    def document_task(self,job_id,source,conf,cancel):
        from .document_jobs import run_isolated
        try:
            report=run_isolated(source,conf,progress=lambda d,t,m:self.events.put(('document_progress',(job_id,d,t,m))),cancel=cancel)
            self.events.put(('document_result',(job_id,report)))
        except Cancelled:self.events.put(('document_error',(job_id,'已取消')))
        except Exception as exc:self.events.put(('document_error',(job_id,str(exc))))
        finally:self.events.put(('document_idle',job_id))

    def poll(self):
        try:
            while True:
                kind,value=self.events.get_nowait()
                if kind=='document_result':
                    job_id,value=value
                    if job_id not in self.document_jobs:continue
                    self.document_jobs[job_id]['percent']=100
                    self.document_warnings+=sum(w.get('kind')=='translation' for w in value.get('warnings',[]))
                    value['warnings']=[{**w,'source':value.get('source','')} for w in value.get('warnings',[])]
                    kind='result'
                elif kind=='document_progress':
                    job_id,d,t,m=value
                    if job_id not in self.document_jobs:continue
                    self.document_jobs[job_id]['percent']=d/max(t,1)*100
                    ratio=sum(j['percent'] for j in self.document_jobs.values())/len(self.document_jobs)
                    value=(ratio,100,Path(self.document_jobs[job_id]['path']).name+'：'+m);kind='progress'
                elif kind=='document_error':
                    job_id,message=value;job=self.document_jobs.get(job_id)
                    if job:self.write(Path(job['path']).name+'：'+message);self.document_errors+=1
                    continue
                elif kind=='document_idle':
                    self.document_jobs.pop(value,None)
                    if self.document_jobs:
                        self.phase.set('翻译中');self.status.set(f'还有 {len(self.document_jobs)} 篇正在处理或排队，可继续追加。')
                    else:
                        if self.document_pool:self.document_pool.shutdown(wait=False)
                        self.document_pool=None;self.document_conf=None
                        self.phase.set('已完成（有失败或取消）' if self.document_errors else '已完成（需检查）' if self.document_warnings else '已完成')
                        self.status.set('队列已结束，详见任务日志。' if self.document_errors else f'队列已完成；{self.document_warnings} 条完整性提示，详见报告。' if self.document_warnings else '队列已完成。')
                        self.events.put(('idle',None))
                    continue
                if kind=='progress':
                    d,t,m=value;ratio=d/max(t,1)*100;self.progress['value']=ratio
                    self.percent.set(f'{int(ratio)}%');self.status.set(m)
                    if '原位排版' in m:self.phase.set('排版中')
                elif kind=='result':
                    if isinstance(value,dict) and 'analysis' in value:
                        report=value['analysis'];start=report['reference_start_page']
                        summary=f"{report['source_pages']} 页 · {report['regions']['image']} 个图表区域 · "+(f'参考文献从第 {start} 页开始' if start else '参考文献范围需手动确认')
                        self.file_summary.set(summary);self.write('分析完成：'+summary)
                        self.status.set('分析完成，可确认输出规则并开始翻译。');self.phase.set('分析完成')
                    elif isinstance(value,dict):
                        self.last_output=value['output'];self.progress['value']=100
                        self.percent.set('100%');self.phase.set('已完成');self.result_button.configure(state='normal')
                        outputs=value.get('outputs',{'default':self.last_output})
                        for path in outputs.values():self.write('完成：'+path)
                        warnings=value.get('warnings',[])
                        image_errors=[w for w in warnings if w['kind']=='image']
                        prefix='已保存双语和中文两份 PDF' if len(outputs)>1 else '翻译完成'
                        if 'documents' in value:prefix=f"已完成 {len(value['documents'])} 篇 · 失败 {len(value['failed_documents'])} 篇"
                        self.status.set(prefix+f' · {len(warnings)} 条排版或图表提示（详见日志）' if warnings else prefix)
                        for warning in warnings:self.write((Path(warning['source']).name+' · ' if warning.get('source') else '')+f"第 {warning['page']} 页：{warning['message']}")
                    else:self.write(value);self.status.set('接口连接成功，可以开始翻译。');self.phase.set('连接成功')
                elif kind=='cancelled':self.status.set(value);self.phase.set('已取消');self.write(value)
                elif kind=='error':
                    self.status.set(value);self.phase.set('任务失败');self.write(value)
                    if not self.log_visible:self.toggle_log()
                    messagebox.showerror('任务提示',value)
                elif kind=='idle':
                    self.busy=False;self.progress.stop();self.progress.configure(mode='determinate')
                    if self.task_type!='翻译中':self.percent.set('—');self.progress['value']=0
                    self.start_button.configure(state='normal',text='开始翻译');self.cancel_button.configure(state='disabled');self.path_entry.configure(state='normal')
                    for button in self.lock_buttons:button.configure(state='normal')
                    if self.bridge:self.bridge_button.configure(state='disabled')
        except queue.Empty:pass
        self.root.after(100,self.poll)

    def start_bridge(self):
        if self.bridge:self.write('Zotero 服务已在运行。');return
        if not self.save():return
        try:
            self.bridge=Bridge(lambda:dict(self.conf));self.bridge.start()
            self.bridge_state.set('服务运行中');self.bridge_button.configure(text='服务已启动',state='disabled')
            self.write('Zotero 服务已启动：127.0.0.1:19876。请保持桌面程序运行。')
        except OSError as exc:
            self.bridge=None
            self.write('无法启动服务（端口可能被占用）：'+str(exc))

    def copy_token(self):
        self.root.clipboard_clear();self.root.clipboard_append(config.token());self.write('桥接令牌已复制。在 Zotero 插件的设置菜单中粘贴。')

    def open_output(self):
        path=self.last_output
        if not path:return
        if Path(path).exists():os.startfile(path)

    def close(self):
        for cancel in getattr(self,'repair_cancels',[]):cancel.set()
        self.cancel.set()
        for job in self.document_jobs.values():job['cancel'].set()
        if self.document_pool:self.document_pool.shutdown(wait=False)
        if self.bridge:self.bridge.close()
        self.root.destroy()

def main():
    root=tk.Tk()
    App(root)
    root.mainloop()
