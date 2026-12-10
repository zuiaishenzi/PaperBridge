using System;
using System.Drawing;
using System.IO;
using System.Text;
using System.Windows.Forms;

static class PaperBridgeLegal {
 public static void Show(Form owner,string root) {
  string text="PaperBridge — 个人自用实验版，尚不成熟\r\nCopyright (C) 2026 PaperBridge contributors.\r\n"+
   "依 GNU AGPL v3 使用、修改与再分发；按现状提供，无担保。\r\n"+
   "重要内容须核对原文并保留备份。第三方组件保留各自版权和许可证。\r\n\r\n"+
   "源码：https://github.com/zuiaishenzi/PaperBridge\r\n对应源码与第三方来源：同版本 Release 的源码附件和源码索引。\r\n";
  foreach(string name in new[]{"LICENSE","THIRD_PARTY_NOTICES.md"}) {
   string path=root==null?null:Path.Combine(root,name);
   if(path!=null && File.Exists(path))text+="\r\n===== "+name+" =====\r\n"+File.ReadAllText(path,Encoding.UTF8);
  }
  using(var form=new Form{Text="PaperBridge · 许可与源码",Size=new Size(800,620),StartPosition=FormStartPosition.CenterParent}) {
   var box=new TextBox{Multiline=true,ReadOnly=true,ScrollBars=ScrollBars.Both,Dock=DockStyle.Fill,WordWrap=true,
    Font=new Font("Microsoft YaHei UI",9F),Text=text};form.Controls.Add(box);form.ShowDialog(owner);
  }
 }
}
