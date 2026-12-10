using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using System.Reflection;

static class UpdateMain {
    public static string Quote(string s) {
        var b=new StringBuilder("\"");int n=0;
        foreach(char c in s){if(c=='\\'){n++;continue;}if(c=='"'){b.Append('\\',n*2+1);b.Append(c);n=0;continue;}b.Append('\\',n);n=0;b.Append(c);}
        b.Append('\\',n*2);b.Append('"');return b.ToString();
    }
    [STAThread] public static int Main(string[] args) {
        try {
            var values=new Dictionary<string,string>();
            for(int i=0;i<args.Length;i+=2)values.Add(args[i],args[i+1]);
            string root=Directory.GetParent(Directory.GetParent(Path.GetFullPath(values["--engine"])).FullName).FullName;
            try {
                string probe=Path.Combine(root,"update-work","permission-"+Guid.NewGuid().ToString("N")+".tmp");
                Directory.CreateDirectory(Path.GetDirectoryName(probe));File.WriteAllText(probe,"");File.Delete(probe);
            } catch(UnauthorizedAccessException) {
                if(values.ContainsKey("--elevated"))throw new Exception("引擎安装目录仍不可写，请检查目录权限。旧版未改动。");
                var start=new ProcessStartInfo(Assembly.GetExecutingAssembly().Location);
                start.Arguments=string.Join(" ",args.Select(Quote))+" --elevated 1";start.UseShellExecute=true;start.Verb="runas";
                using(var elevated=Process.Start(start)){elevated.WaitForExit();return elevated.ExitCode;}
            }
            Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new UpdateForm(values["--engine"],values["--profile"],values["--zotero"]));return 0;
        } catch(Exception e){MessageBox.Show("无法打开统一更新。请从 Zotero 的 PaperBridge 菜单启动，并允许 Windows 在受保护目录升级时请求的权限。\n"+e.Message,"PaperBridge 更新");return 1;}
    }
}

sealed class UpdateForm:Form {
    const string BasePython=@".runtime\python\cpython-3.12.15-windows-x86_64-none\python.exe";
    readonly string engine,profile,zotero,root,work;
    TextBox repository=new TextBox(),log=new TextBox();Label status=new Label();
    Button check=new Button(),install=new Button(),cancel=new Button();bool busy=false,completed=false;volatile bool cancelled=false,committing=false;string tag;
    JavaScriptSerializer json=new JavaScriptSerializer();
    public UpdateForm(string current,string target,string program) {
        engine=Path.GetFullPath(current);profile=Path.GetFullPath(target);zotero=Path.GetFullPath(program);
        root=Directory.GetParent(Directory.GetParent(engine).FullName).FullName;
        work=Path.Combine(root,"update-work",Guid.NewGuid().ToString("N"));Directory.CreateDirectory(work);
        Text="PaperBridge · 插件与引擎更新";ClientSize=new Size(720,470);MinimumSize=new Size(736,509);
        StartPosition=FormStartPosition.CenterScreen;Font=new Font("Microsoft YaHei UI",9F);
        Controls.Add(new Label{Text="插件与翻译引擎统一升级",Location=new Point(24,20),AutoSize=true,Font=new Font(Font.FontFamily,15F,FontStyle.Bold)});
        Controls.Add(new Label{Text="从 GitHub 正式发布获取更新；只下载变化组件，保留设置、密钥和缓存。",Location=new Point(24,58),Size=new Size(670,35)});
        Controls.Add(new Label{Text="GitHub 公开仓库",Location=new Point(24,101),AutoSize=true});
        repository.SetBounds(155,96,535,30);repository.AccessibleDescription="GitHub owner/repository 或完整仓库链接";Controls.Add(repository);
        string saved=Path.Combine(profile,"paperbridge","update-source.json"),publisher=Path.Combine(engine,"zotero","publisher.json");
        string source=File.Exists(saved)?saved:publisher;
        if(File.Exists(source))repository.Text=(string)Read(source)["repository"];
        status.SetBounds(24,143,670,45);status.Text="填写 owner/repo 或完整 GitHub 仓库链接，然后检查更新。";Controls.Add(status);
        var legal=new LinkLabel{Text="个人自用实验版 · AGPL-3.0 / 无担保 · 许可与源码",Location=new Point(24,176),Size=new Size(670,18)};
        legal.LinkClicked+=(s,e)=>PaperBridgeLegal.Show(this,engine);Controls.Add(legal);legal.BringToFront();
        log.SetBounds(24,196,670,195);log.Multiline=true;log.ReadOnly=true;log.ScrollBars=ScrollBars.Vertical;log.Anchor=AnchorStyles.Top|AnchorStyles.Bottom|AnchorStyles.Left|AnchorStyles.Right;Controls.Add(log);
        check.Text="检查更新";check.SetBounds(410,414,125,33);check.Anchor=AnchorStyles.Bottom|AnchorStyles.Right;Controls.Add(check);
        install.Text="下载并升级";install.SetBounds(549,414,145,33);install.Anchor=AnchorStyles.Bottom|AnchorStyles.Right;install.Enabled=false;Controls.Add(install);
        cancel.Text="取消";cancel.SetBounds(24,414,95,33);cancel.Anchor=AnchorStyles.Bottom|AnchorStyles.Left;cancel.Enabled=false;Controls.Add(cancel);
        cancel.Click+=(s,e)=>{if(committing)return;cancelled=true;cancel.Enabled=false;Log("正在安全取消更新，旧版保持可用…");};
        repository.TextChanged+=(s,e)=>{tag=null;install.Enabled=false;};
        check.Click+=(s,e)=>Begin(false);install.Click+=(s,e)=>{if(completed){Close();return;}Begin(true);};
        FormClosing+=(s,e)=>{if(busy){e.Cancel=true;MessageBox.Show(this,"请等待当前步骤完成；尚未完成验证时会保留旧版。","PaperBridge");}};
        FormClosed+=(s,e)=>{try{if(Path.GetFullPath(work).StartsWith(Path.Combine(root,"update-work")+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))Directory.Delete(work,true);}catch{}};
    }
    Dictionary<string,object> Read(string path){return json.Deserialize<Dictionary<string,object>>(File.ReadAllText(path,Encoding.UTF8));}
    void Ui(Action a){if(IsDisposed)return;if(InvokeRequired)BeginInvoke(a);else a();}
    void Log(string text){Ui(()=>{log.AppendText(text+Environment.NewLine);status.Text=text;});}
    void Run(string folder,string script,string[] arguments) {
        var start=new ProcessStartInfo(Path.Combine(folder,BasePython));start.Arguments=UpdateMain.Quote(Path.Combine(folder,script))+" "+string.Join(" ",arguments.Select(UpdateMain.Quote));
        start.WorkingDirectory=folder;start.UseShellExecute=false;start.CreateNoWindow=true;start.RedirectStandardOutput=true;start.RedirectStandardError=true;
        start.StandardOutputEncoding=Encoding.UTF8;start.StandardErrorEncoding=Encoding.UTF8;
        start.EnvironmentVariables["PYTHONUTF8"]="1";start.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"]="1";start.EnvironmentVariables["PYTHONPATH"]="";
        using(var process=new Process()) {
            process.StartInfo=start;var errors=new StringBuilder();
            process.OutputDataReceived+=(s,e)=>{if(e.Data!=null){lock(errors)errors.AppendLine(e.Data);Log(e.Data);}};
            process.ErrorDataReceived+=(s,e)=>{if(e.Data!=null){lock(errors)errors.AppendLine(e.Data);Log(e.Data);}};
            process.Start();process.BeginOutputReadLine();process.BeginErrorReadLine();
            while(!process.WaitForExit(250)){if(cancelled){process.Kill();process.WaitForExit();throw new OperationCanceledException("已取消更新；保留旧版。");}}
            process.WaitForExit();
            if(process.ExitCode!=0)throw new Exception(errors.Length>0?errors.ToString():"更新进程失败；保留旧版。");
        }
    }
    bool ZoteroOpen(){var all=Process.GetProcessesByName("zotero");bool running=all.Length>0;foreach(var p in all)p.Dispose();return running;}
    void Begin(bool upgrade) {
        if(busy)return;string repo=repository.Text.Trim(),selected=tag;
        if(repo.Length==0){MessageBox.Show(this,"还没有配置 GitHub 发布仓库。仓库创建并发布后，在此填写地址即可。","PaperBridge");return;}
        busy=true;cancelled=false;cancel.Enabled=true;check.Enabled=false;install.Enabled=false;repository.Enabled=false;
        ThreadPool.QueueUserWorkItem(_=>{
            try {
                string report=Path.Combine(work,upgrade?"prepared.json":"check.json");
                var arguments=new List<string>{"--engine",engine,"--profile",profile,"--repository",repo,"--output",report};
                if(upgrade){arguments.AddRange(new[]{"--prepare","--tag",selected,"--work",work});Log("正在准备增量更新；此阶段仍保留旧版…");}
                else Log("正在检查 GitHub 正式发布…");
                Run(engine,@"installer\update_cli.py",arguments.ToArray());var result=Read(report);
                if(!upgrade) {
                    bool available=(bool)result["available"];string latest=(string)result["version"];
                    Ui(()=>{tag=available?(string)result["tag"]:null;});
                    Log(available?"发现 "+latest+"，预计下载 "+(Convert.ToDouble(result["download_bytes"])/1024/1024).ToString("F2")+" MB（本地文件损坏时会补下载）。":"当前插件与引擎已是最新版本。");
                    if(available)Log((string)result["notes"]);
                } else {
                    // The old Python process has exited. Commit runs from the
                    // new temporary payload, so Windows can delete old DLLs.
                    Log("更新文件校验成功。请关闭全部 Zotero 窗口；关闭后自动验证并升级。");
                    while(ZoteroOpen()){if(cancelled)throw new OperationCanceledException("已取消更新；保留旧版。");Thread.Sleep(500);}
                    committing=true;if(cancelled)throw new OperationCanceledException("已取消更新；保留旧版。");
                    Ui(()=>cancel.Enabled=false);
                    string payload=(string)result["payload"];
                    Run(payload,@"installer\cli.py",new[]{"--root",root,"--profile",profile,"--zotero",zotero,"--output",Path.Combine(work,"installed.json")});
                    Log("升级成功。插件与引擎已同步更新，可以重新打开 Zotero。");
                    Ui(()=>{completed=true;install.Text="完成";});
                }
            }catch(Exception e){Log(e.Message);Ui(()=>MessageBox.Show(this,"更新未完成，原设置和已安装版本保留。\n"+e.Message,"PaperBridge 更新"));}
            finally{committing=false;Ui(()=>{busy=false;cancel.Enabled=false;check.Enabled=!completed;repository.Enabled=!completed;install.Enabled=completed||tag!=null;});}
        });
    }
}

