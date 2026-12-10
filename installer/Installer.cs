using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

static class Bootstrap {
    public const string Version = "__VERSION__";
    public const string Python = @".runtime\python\cpython-3.12.15-windows-x86_64-none\python.exe";
    static readonly byte[] Magic=Encoding.ASCII.GetBytes("PBSETUP1");
    public static string Quote(string s) {
        var b=new StringBuilder("\""); int n=0;
        foreach(char c in s) {if(c=='\\'){n++;continue;}if(c=='"'){b.Append('\\',n*2+1);b.Append(c);n=0;continue;}b.Append('\\',n);n=0;b.Append(c);}
        b.Append('\\',n*2);b.Append('"');return b.ToString();
    }
    public static void Extract(string destination, Action<string,int> log) {
        if(Directory.Exists(destination) && Directory.EnumerateFileSystemEntries(destination).Any())throw new Exception("解包目标必须为空目录。");
        Directory.CreateDirectory(destination);
        string archivePath=destination+".payload.zip";
        if(File.Exists(archivePath))throw new Exception("临时安装文件已存在，请选择其他目录。");
        try {
            using(var input=new FileStream(Assembly.GetExecutingAssembly().Location,FileMode.Open,FileAccess.Read,FileShare.Read)) {
                if(input.Length<48)throw new Exception("安装包不完整。");
                input.Seek(-48,SeekOrigin.End);var footer=new byte[48];if(input.Read(footer,0,48)!=48)throw new Exception("安装包尾部损坏。");
                if(!footer.Take(8).SequenceEqual(Magic))throw new Exception("未找到离线引擎。");
                long size=BitConverter.ToInt64(footer,8);if(size<=0||size>input.Length-48)throw new Exception("安装包长度无效。");
                input.Seek(input.Length-48-size,SeekOrigin.Begin);
                using(var hash=SHA256.Create())using(var output=new FileStream(archivePath,FileMode.CreateNew,FileAccess.Write)) {
                    byte[] buffer=new byte[1024*1024];long left=size;
                    while(left>0){int n=input.Read(buffer,0,(int)Math.Min(buffer.Length,left));if(n==0)throw new EndOfStreamException();output.Write(buffer,0,n);hash.TransformBlock(buffer,0,n,buffer,0);left-=n;}
                    hash.TransformFinalBlock(new byte[0],0,0);if(!hash.Hash.SequenceEqual(footer.Skip(16).Take(32)))throw new Exception("安装包校验失败，请重新获取安装包。");
                }
            }
            using(var zip=ZipFile.OpenRead(archivePath)) {
                string root=Path.GetFullPath(destination).TrimEnd(Path.DirectorySeparatorChar)+Path.DirectorySeparatorChar;
                long total=zip.Entries.Sum(e=>e.Length);long done=0;
                if(new DriveInfo(Path.GetPathRoot(root)).AvailableFreeSpace<total+64L*1024*1024)throw new Exception("临时目录磁盘空间不足。");
                foreach(var entry in zip.Entries) {
                    string path=Path.GetFullPath(Path.Combine(root,entry.FullName.Replace('/',Path.DirectorySeparatorChar)));
                    if(entry.FullName.Contains(":")||!path.StartsWith(root,StringComparison.OrdinalIgnoreCase)||((entry.ExternalAttributes>>16)&0xF000)==0xA000)throw new Exception("安装包包含不安全路径。");
                    if(entry.Name.Length==0){Directory.CreateDirectory(path);continue;}
                    Directory.CreateDirectory(Path.GetDirectoryName(path));entry.ExtractToFile(path,false);done+=entry.Length;
                    log("正在解包离线引擎… "+(done/1024/1024)+" / "+(total/1024/1024)+" MB",5+(int)(done*50/Math.Max(total,1)));
                }
            }
        } finally {if(File.Exists(archivePath))File.Delete(archivePath);}
    }
    public static void RunPython(string payload,string[] args,Action<string> log) {
        var start=new ProcessStartInfo(Path.Combine(payload,Python));
        start.Arguments=Quote(Path.Combine(payload,"installer","cli.py"))+" "+string.Join(" ",args.Select(Quote));
        start.WorkingDirectory=payload;start.UseShellExecute=false;start.CreateNoWindow=true;
        start.RedirectStandardOutput=true;start.RedirectStandardError=true;
        start.StandardOutputEncoding=Encoding.UTF8;start.StandardErrorEncoding=Encoding.UTF8;
        start.EnvironmentVariables["PYTHONUTF8"]="1";start.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"]="1";start.EnvironmentVariables["PYTHONPATH"]="";
        using(var process=new Process()) {
            process.StartInfo=start;var errors=new StringBuilder();
            process.OutputDataReceived+=(s,e)=>{if(e.Data!=null)log(e.Data);};
            process.ErrorDataReceived+=(s,e)=>{if(e.Data!=null){lock(errors)errors.AppendLine(e.Data);log(e.Data);}};
            process.Start();process.BeginOutputReadLine();process.BeginErrorReadLine();process.WaitForExit();
            if(process.ExitCode!=0)throw new Exception(errors.Length>0?errors.ToString():"安装未完成，请查看日志。旧设置和已提交的版本不会被清理。");
        }
    }
    [STAThread] public static int Main(string[] args) {
        if(args.Length==2 && args[0]=="--self-test") {
            try{string path=Path.GetFullPath(args[1]);Extract(path,(s,p)=>{});RunPython(path,new[]{"--discover","--output",path+".discovery.json"},s=>{});return 0;}
            catch(Exception e){File.WriteAllText(args[1]+".error.txt",e.ToString(),Encoding.UTF8);return 1;}
        }
        Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);Application.Run(new InstallForm());return 0;
    }
}

sealed class ProfileChoice {
    public string Name,Path;
    public override string ToString(){return Name+"  —  "+Path;}
}

sealed class InstallForm:Form {
    TextBox exe=new TextBox(),root=new TextBox(),logBox=new TextBox();ComboBox profiles=new ComboBox();
    Button install=new Button(),browseExe=new Button(),browseRoot=new Button(),browseProfile=new Button();
    ProgressBar progress=new ProgressBar();Label status=new Label();bool busy=true,complete=false,preparationFailed=false;string temporary,payload,completedExe,completedProfile,automaticRoot="";
    public InstallForm() {
        Text="PaperBridge "+Bootstrap.Version+" · 一键安装 / 升级";ClientSize=new Size(830,570);MinimumSize=new Size(846,609);
        Font=new Font("Microsoft YaHei UI",9F);StartPosition=FormStartPosition.CenterScreen;
        var heading=new Label{Text="安装到 Zotero，保留已有设置",AutoSize=true,Font=new Font(Font.FontFamily,15F,FontStyle.Bold),Location=new Point(24,20)};Controls.Add(heading);
        var description=new Label{Text="仅部署 Zotero 插件与后台引擎，含 Python、模型和字体；无需单独安装桌面翻译软件。",AutoSize=true,Location=new Point(26,60)};Controls.Add(description);
        AddRow("Zotero 程序",exe,browseExe,103);AddRow("用户配置",profiles,browseProfile,146);AddRow("引擎安装目录",root,browseRoot,189);
        profiles.DropDownStyle=ComboBoxStyle.DropDownList;
        exe.TextChanged+=(s,e)=>{
            string next="";
            try{if(Path.IsPathRooted(exe.Text)&&String.Equals(Path.GetFileName(exe.Text),"zotero.exe",StringComparison.OrdinalIgnoreCase))next=Path.Combine(Path.GetDirectoryName(exe.Text),"PaperBridge");}catch(ArgumentException){}
            if(String.IsNullOrWhiteSpace(root.Text)||String.Equals(root.Text,automaticRoot,StringComparison.OrdinalIgnoreCase))root.Text=next;
            automaticRoot=next;
        };
        var note=new Label{Text="安装前请关闭 Zotero。仅更新插件和引擎路径；接口设置、加密密钥、文献及翻译缓存保留。",Location=new Point(26,235),Size=new Size(780,40)};Controls.Add(note);
        var legal=new LinkLabel{Text="个人自用实验版，尚不成熟 · AGPL-3.0 / 无担保 · 许可与源码",Location=new Point(26,264),Size=new Size(778,18)};
        legal.LinkClicked+=(s,e)=>PaperBridgeLegal.Show(this,payload);Controls.Add(legal);legal.BringToFront();
        progress.SetBounds(26,283,778,20);progress.Anchor=AnchorStyles.Top|AnchorStyles.Left|AnchorStyles.Right;Controls.Add(progress);
        status.SetBounds(26,312,778,25);status.Text="正在校验并准备离线安装包…";Controls.Add(status);
        logBox.SetBounds(26,343,778,157);logBox.Multiline=true;logBox.ReadOnly=true;logBox.ScrollBars=ScrollBars.Vertical;logBox.Anchor=AnchorStyles.Top|AnchorStyles.Bottom|AnchorStyles.Left|AnchorStyles.Right;Controls.Add(logBox);
        install.SetBounds(620,517,184,36);install.Anchor=AnchorStyles.Bottom|AnchorStyles.Right;install.Text="安装 / 升级";install.Enabled=false;Controls.Add(install);
        browseExe.Click+=(s,e)=>{using(var d=new OpenFileDialog{Filter="Zotero 程序|zotero.exe"})if(d.ShowDialog(this)==DialogResult.OK)exe.Text=d.FileName;};
        browseRoot.Click+=(s,e)=>{using(var d=new FolderBrowserDialog{Description="选择独立的 PaperBridge 引擎目录",SelectedPath=root.Text})if(d.ShowDialog(this)==DialogResult.OK)root.Text=d.SelectedPath;};
        browseProfile.Click+=(s,e)=>{using(var d=new FolderBrowserDialog{Description="选择包含 prefs.js 的 Zotero 用户配置目录"})if(d.ShowDialog(this)==DialogResult.OK){var p=new ProfileChoice{Name="手动选择",Path=d.SelectedPath};profiles.Items.Add(p);profiles.SelectedItem=p;}};
        install.Click+=(s,e)=>{
            if(preparationFailed){Close();return;}
            if(complete){
                try{Process.Start(new ProcessStartInfo(completedExe){Arguments="-no-remote -profile "+Bootstrap.Quote(completedProfile),UseShellExecute=true});Close();}
                catch(Exception error){MessageBox.Show(this,"插件已安装，但 Zotero 启动失败："+error.Message,"PaperBridge");}
                return;
            }
            StartInstall();
        };
        FormClosing+=(s,e)=>{if(busy){e.Cancel=true;MessageBox.Show(this,"正在准备或安装，请等待当前步骤完成。","PaperBridge");}};
        FormClosed+=(s,e)=>{try{if(temporary!=null && temporary.StartsWith(Path.Combine(Path.GetTempPath(),"PaperBridge-Setup-"),StringComparison.OrdinalIgnoreCase))Directory.Delete(temporary,true);}catch{}};
        Load+=(s,e)=>{Ready(false);ThreadPool.QueueUserWorkItem(_=>Prepare());};
    }
    void AddRow(string label,Control field,Button browse,int y) {
        Controls.Add(new Label{Text=label,Location=new Point(26,y+5),Size=new Size(115,27)});
        field.SetBounds(145,y,570,29);field.Anchor=AnchorStyles.Top|AnchorStyles.Left|AnchorStyles.Right;Controls.Add(field);
        browse.SetBounds(725,y,79,29);browse.Text="浏览…";browse.Anchor=AnchorStyles.Top|AnchorStyles.Right;Controls.Add(browse);
    }
    void Ui(Action action){if(IsDisposed)return;if(InvokeRequired)BeginInvoke(action);else action();}
    void Log(string text){Ui(()=>{logBox.AppendText(text+Environment.NewLine);status.Text=text;});}
    void Ready(bool value){Ui(()=>{busy=!value;install.Enabled=value;browseExe.Enabled=value;browseRoot.Enabled=value;browseProfile.Enabled=value;profiles.Enabled=value;exe.Enabled=value;root.Enabled=value;});}
    void Prepare() {
        try {
            temporary=Path.Combine(Path.GetTempPath(),"PaperBridge-Setup-"+Guid.NewGuid().ToString("N"));Directory.CreateDirectory(temporary);payload=Path.Combine(temporary,"engine");
            int last=-1;Bootstrap.Extract(payload,(s,p)=>{if(p==last)return;last=p;Ui(()=>{progress.Value=p;status.Text=s;});});
            Log("离线引擎完整性校验完成，正在定位 Zotero…");string discovery=Path.Combine(temporary,"discovery.json");
            Bootstrap.RunPython(payload,new[]{"--discover","--output",discovery},Log);
            var data=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(File.ReadAllText(discovery,Encoding.UTF8));
            Ui(()=>{
                var paths=((System.Collections.IEnumerable)data["zotero"]).Cast<object>().ToArray();if(paths.Length>0)exe.Text=(string)paths[0];
                foreach(Dictionary<string,object> p in (System.Collections.IEnumerable)data["profiles"])profiles.Items.Add(new ProfileChoice{Name=(string)p["name"],Path=(string)p["path"]});
                if(profiles.Items.Count>0)profiles.SelectedIndex=0;progress.Value=60;
            });
            Log("已就绪。请确认配置目录，关闭 Zotero 后点击安装 / 升级。");Ready(true);
        } catch(Exception error){Log(error.Message);Ready(false);Ui(()=>{busy=false;preparationFailed=true;install.Text="关闭";install.Enabled=true;});}
    }
    void StartInstall() {
        var profile=profiles.SelectedItem as ProfileChoice;
        if(profile==null){MessageBox.Show(this,"未找到 Zotero 用户配置。请先启动并关闭 Zotero 一次，或浏览选择配置目录。","PaperBridge");return;}
        if(String.IsNullOrWhiteSpace(root.Text)){MessageBox.Show(this,"请先选择 Zotero 程序或引擎安装目录。","PaperBridge");return;}
        string program=exe.Text,folder=root.Text,target=profile.Path;
        Ready(false);progress.Style=ProgressBarStyle.Marquee;
        ThreadPool.QueueUserWorkItem(_=>{
            try{
                string report=Path.Combine(temporary,"result.json");
                Bootstrap.RunPython(payload,new[]{"--root",folder,"--profile",target,"--zotero",program,"--output",report},Log);
                var result=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(File.ReadAllText(report,Encoding.UTF8));
                Log("安装成功。引擎："+(string)result["engine_root"]);Ready(true);
                Ui(()=>{complete=true;completedExe=program;completedProfile=(string)result["profile"];
                    exe.Enabled=false;profiles.Enabled=false;root.Enabled=false;browseExe.Enabled=false;browseProfile.Enabled=false;browseRoot.Enabled=false;
                    progress.Style=ProgressBarStyle.Continuous;progress.Value=100;install.Text="完成并启动 Zotero";});
            }catch(Exception error){Log(error.Message);Ready(true);Ui(()=>{progress.Style=ProgressBarStyle.Continuous;progress.Value=60;MessageBox.Show(this,"安装未完成。请查看日志；需要关闭 Zotero 时，关闭后可直接重试。","PaperBridge");});}
        });
    }
}
