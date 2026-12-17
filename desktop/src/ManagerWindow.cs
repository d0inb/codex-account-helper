using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace AccountManager {
    internal sealed partial class ManagerWindow : Form {
        [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hwnd);
        readonly EventWaitHandle activation;
        readonly NotifyIcon tray;
        readonly ContextMenuStrip trayMenu;
        readonly Panel cover;
        readonly Label status;
        readonly FlowLayoutPanel tools;
        readonly string windowFile = Path.Combine(Program.State,"window.json");
        RegisteredWaitHandle listener;
        WebView2 view;
        LocalService service;
        bool starting, exiting, closing, ready, verifying, shownTip, lastMax;
        Rectangle lastBounds;
        int generation;

        internal ManagerWindow(EventWaitHandle wake) {
            activation = wake;
            Text = Program.Title;
            BackColor = Color.FromArgb(248,250,255);
            AutoScaleMode = AutoScaleMode.None;
            StartPosition = FormStartPosition.Manual;
            Font = new Font("Microsoft YaHei UI", 10F);
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            RestorePosition();
            cover = new Panel { Dock=DockStyle.Fill, BackColor=BackColor };
            var layout = new TableLayoutPanel { Dock=DockStyle.Fill, ColumnCount=1, RowCount=4, Padding=new Padding(28) };
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 49));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 51));
            var title = new Label { Text=Program.Title, ForeColor=Color.FromArgb(19,54,126), Anchor=AnchorStyles.Bottom,
                AutoSize=true, Font=new Font(Font.FontFamily, 19, FontStyle.Bold), Margin=new Padding(0,0,0,13) };
            status = new Label { Anchor=AnchorStyles.None, AutoSize=true, TextAlign=ContentAlignment.MiddleCenter,
                ForeColor=Color.FromArgb(61,85,125), MaximumSize=new Size(700,0), Text="正在连接本机服务…" };
            tools = new FlowLayoutPanel { Anchor=AnchorStyles.None, AutoSize=true, Visible=false, Margin=new Padding(0,16,0,0) };
            tools.Controls.Add(ActionButton("重新连接", async delegate { await StartAsync(); }));
            tools.Controls.Add(ActionButton("打开备用网页版", delegate {
                try { LocalService.StartScript("Launch",false); }
                catch(Exception e) { Program.Log("Web fallback",e); status.Text="请从工具目录运行「一键启动.bat」。"; }
            }));
            tools.Controls.Add(ActionButton("退出", async delegate { await QuitAsync(); }));
            layout.Controls.Add(title,0,0); layout.Controls.Add(status,0,1); layout.Controls.Add(tools,0,2);
            cover.Controls.Add(layout); Controls.Add(cover);
            trayMenu = new ContextMenuStrip();
            trayMenu.Items.Add("打开账号管家",null,delegate { RestoreWindow(); });
            trayMenu.Items.Add(new ToolStripSeparator());
            trayMenu.Items.Add("退出账号管家",null,async delegate { await QuitAsync(); });
            tray = new NotifyIcon { Text=Program.Title, Icon=Icon, ContextMenuStrip=trayMenu, Visible=true };
            tray.MouseClick += delegate(object sender, MouseEventArgs e) { if(e.Button==MouseButtons.Left) RestoreWindow(); };
            tray.BalloonTipClicked += delegate { RestoreWindow(); };
        }
        Button ActionButton(string caption, EventHandler action) {
            var button=new Button { Text=caption,AutoSize=true,Padding=new Padding(10,4,10,4),BackColor=Color.White,FlatStyle=FlatStyle.Flat };
            button.FlatAppearance.BorderColor=Color.LightSteelBlue;
            button.Click+=action; return button;
        }

        void RestorePosition() {
            Rectangle screen = Screen.PrimaryScreen.WorkingArea;
            float scale;
            using (Graphics drawing = CreateGraphics()) scale = drawing.DpiX / 96.0f;
            int w=Math.Min((int)(1480*scale),Math.Max(840,screen.Width-60));
            int h=Math.Min((int)(1100*scale),Math.Max(560,screen.Height-56));
            var bounds = new Rectangle(screen.Left+(screen.Width-w)/2,screen.Top+(screen.Height-h)/2,w,h);
            if(File.Exists(windowFile)) {
                try {
                    var obj=new JavaScriptSerializer().Deserialize<Dictionary<string,int>>(File.ReadAllText(windowFile));
                    var saved=new Rectangle(obj["x"],obj["y"],obj["width"],obj["height"]);
                    if (saved.Width>=420 && saved.Height>=300) {
                        screen = Screen.FromRectangle(saved).WorkingArea;
                        bounds = saved;
                        lastMax = obj["maximized"]==1;
                    }
                } catch(Exception error) { Program.Log("Read window size",error); }
            }
            MinimumSize = new Size(Math.Min(640,screen.Width),Math.Min(440,screen.Height));
            bounds.Width = Math.Min(screen.Width,Math.Max(MinimumSize.Width,bounds.Width));
            bounds.Height = Math.Min(screen.Height,Math.Max(MinimumSize.Height,bounds.Height));
            bounds.X = Math.Max(screen.Left, Math.Min(bounds.X,screen.Right-bounds.Width));
            bounds.Y = Math.Max(screen.Top, Math.Min(bounds.Y,screen.Bottom-bounds.Height));
            lastBounds = Bounds = bounds;
            if(lastMax) WindowState = FormWindowState.Maximized;
        }
        void RememberPosition() {
            if (WindowState==FormWindowState.Normal) lastBounds=Bounds;
            else if (RestoreBounds.Width>0 && RestoreBounds.Height>0) lastBounds=RestoreBounds;
            if (WindowState!=FormWindowState.Minimized) lastMax=WindowState==FormWindowState.Maximized;
            if (lastBounds.Width<=0 || lastBounds.Height<=0) return;
            try {
                var data = new { x=lastBounds.X,y=lastBounds.Y,width=lastBounds.Width,height=lastBounds.Height,maximized=lastMax?1:0 };
                File.WriteAllText(windowFile,new JavaScriptSerializer().Serialize(data));
            } catch (Exception error) { Program.Log("Save window size",error); }
        }
        protected override async void OnShown(EventArgs e) {
            base.OnShown(e);
            listener = ThreadPool.RegisterWaitForSingleObject(activation, delegate(object obj, bool timedOut) {
                try { if (!IsDisposed && IsHandleCreated) BeginInvoke(new Action(RestoreWindow)); }
                catch(InvalidOperationException) { /* The main form is exiting. */ }
            },null,Timeout.Infinite,false);
            await StartAsync();
        }
        protected override void OnResize(EventArgs args) {
            base.OnResize(args);
            if (WindowState==FormWindowState.Minimized && Visible && tray!=null && !closing) {
                BeginInvoke(new Action(delegate {
                    if (!closing && !exiting && Visible && WindowState==FormWindowState.Minimized) HideToTray();
                }));
            }
            if (WindowState!=FormWindowState.Minimized && Visible) {
                lastMax = WindowState == FormWindowState.Maximized;
                if (!lastMax) lastBounds = Bounds;
            }
        }
        void HideToTray() {
            RememberPosition();
            Hide();
            if (!shownTip) {
                shownTip=true;
                tray.ShowBalloonTip(2500,Program.Title,"已收进托盘。单击托盘图标可恢复，右键托盘图标可退出。",ToolTipIcon.Info);
            }
        }
        protected override void OnFormClosing(FormClosingEventArgs e) {
            if (!closing && e.CloseReason==CloseReason.UserClosing) {
                e.Cancel=true;
                if (!exiting) HideToTray();
            } else {
                closing=true;
                RememberPosition();
            }
            base.OnFormClosing(e);
        }
        protected override void Dispose(bool disposing) {
            if(disposing && !IsDisposed) {
                closing=true; generation++;
                if(listener!=null) listener.Unregister(null);
                if(tray!=null) { tray.Visible=false; tray.Dispose(); }
                if(trayMenu!=null) trayMenu.Dispose();
                if(view!=null) { view.Dispose(); view=null; }
            }
            base.Dispose(disposing);
        }
        void RestoreWindow() {
            if (exiting || closing) return;
            if (!Visible) Show();
            if(WindowState==FormWindowState.Minimized)
                WindowState=lastMax?FormWindowState.Maximized:FormWindowState.Normal;
            Activate();
            SetForegroundWindow(Handle);
            if (ready && view!=null) view.Focus();
            if (!starting && !verifying) ReconnectIfNeeded();
        }
        async void ReconnectIfNeeded() {
            verifying=true;
            try {
                if (!ready || service==null) { await StartAsync(); return; }
                LocalService current=service;
                bool live=await Task.Run(() => current.Live());
                if(live || closing || exiting || starting) return;
                LocalService repaired = await Task.Run(() => LocalService.Connect());
                if(closing || exiting) return;
                if(repaired.Origin!=current.Origin) { await StartAsync(); return; }
                service=repaired;
                if(view!=null && view.CoreWebView2!=null)
                    await view.CoreWebView2.ExecuteScriptAsync("document.getElementById('refresh').click()");
            } catch(Exception e) {
                Program.Log("Reconnect",e);
                if(!closing && !exiting) {
                    // Leave the current document intact so unsaved notes are still available.
                    tray.ShowBalloonTip(3000,Program.Title,"本机服务连接失败，草稿仍在窗口中。请检查服务后再打开。",ToolTipIcon.Warning);
                }
            } finally {
                verifying=false;
                if (quitAfterStart && !closing) BeginInvoke(new Action(async delegate { await QuitAsync(); }));
            }
        }
        void ShowProblem(string message, Exception error) {
            if (closing || exiting || IsDisposed) return;
            if(error!=null) Program.Log("Window setup",error);
            ready=false;
            status.Text=message;
            tools.Visible=true; cover.Visible=true; cover.BringToFront();
        }


        bool quitAfterStart;
        async Task StartAsync() {
            if (starting || closing || exiting) return;
            starting=true; ready=false;
            int attempt=++generation;
            try {
                tools.Visible=false; cover.Visible=true; cover.BringToFront();
                status.Text="正在连接本机服务…";
                if(view!=null) { view.Dispose(); view=null; }
                service=await Task.Run(() => LocalService.Connect());
                if(closing || quitAfterStart) return;
                status.Text="正在打开账号管家…";
                string cache = Path.Combine(Program.State, "WebView2");
                var env = await CoreWebView2Environment.CreateAsync(null,cache,
                    new CoreWebView2EnvironmentOptions { AllowSingleSignOnUsingOSPrimaryAccount=false, AreBrowserExtensionsEnabled=false });
                if(closing || quitAfterStart) return;
                var profile = env.CreateCoreWebView2ControllerOptions();
                profile.IsInPrivateModeEnabled=true;
                view = new WebView2 { Dock=DockStyle.Fill, DefaultBackgroundColor=Color.White, AllowExternalDrop=false };
                Controls.Add(view); cover.BringToFront();
                await view.EnsureCoreWebView2Async(env,profile);
                if(closing || quitAfterStart) return;
                var web=view.CoreWebView2;
                ConfigureWebView(web,env,attempt);
                web.Navigate(new Uri(service.Origin,"#desktop").AbsoluteUri);
            } catch (WebView2RuntimeNotFoundException e) {
                ShowProblem("电脑上没有可用的 Microsoft Edge WebView2 运行时。可先使用备用网页版。",e);
            } catch (Exception e) {
                ShowProblem(service==null ? "无法连接本机服务，请检查 Python 环境和本机端口，再点重新连接。"
                    : "管理窗口未能加载。请重试，或先使用备用网页版。", e);
            } finally {
                starting=false;
                if (quitAfterStart && !closing && !verifying)
                    BeginInvoke(new Action(async delegate { await QuitAsync(); }));
            }
        }

        void ConfigureWebView(CoreWebView2 web,CoreWebView2Environment env,int attempt) {
            var settings=web.Settings;
            settings.AreDevToolsEnabled=false;
            settings.AreHostObjectsAllowed=false;
            settings.AreBrowserAcceleratorKeysEnabled=false;
            settings.IsStatusBarEnabled=false;
            settings.IsBuiltInErrorPageEnabled=false;
            settings.IsPasswordAutosaveEnabled=false;
            settings.IsGeneralAutofillEnabled=false;
            settings.IsWebMessageEnabled=true;
            settings.IsSwipeNavigationEnabled=false;
            web.NavigationStarting += delegate(object sender,CoreWebView2NavigationStartingEventArgs args) {
                Uri uri;
                args.Cancel=!Uri.TryCreate(args.Uri,UriKind.Absolute,out uri) || !service.IsLocal(uri) || uri.AbsolutePath!="/";
            };
            web.FrameNavigationStarting += delegate(object sender,CoreWebView2NavigationStartingEventArgs args) { args.Cancel=true; };
            web.NewWindowRequested += delegate(object sender,CoreWebView2NewWindowRequestedEventArgs args) { args.Handled=true; };
            web.DownloadStarting += delegate(object sender,CoreWebView2DownloadStartingEventArgs args) { args.Cancel=true; };
            web.PermissionRequested += delegate(object sender,CoreWebView2PermissionRequestedEventArgs args) {
                args.State=CoreWebView2PermissionState.Deny;
            };
            web.AddWebResourceRequestedFilter("*",CoreWebView2WebResourceContext.All);
            web.WebResourceRequested += delegate(object sender,CoreWebView2WebResourceRequestedEventArgs args) {
                Uri uri;
                var req=args.Request;
                if(!Uri.TryCreate(req.Uri,UriKind.Absolute,out uri) || !service.IsLocal(uri)) {
                    args.Response=env.CreateWebResourceResponse(null,403,"Local only","Content-Type: text/plain");
                    return;
                }
                // The management credential never appears in the page URL, the process command
                // line, or WebView2 storage. Restrict its use to this app's own local API.
                if(uri.AbsolutePath.StartsWith("/api/",StringComparison.Ordinal) &&
                    req.Headers.Contains("Authorization") && req.Headers.GetHeader("Authorization")=="Bearer desktop")
                    req.Headers.SetHeader("Authorization",service.Authorization);
            };
            web.WebMessageReceived += delegate(object sender,CoreWebView2WebMessageReceivedEventArgs args) {
                Uri uri;
                if(attempt!=generation || !Uri.TryCreate(args.Source,UriKind.Absolute,out uri) ||
                    !service.IsLocal(uri) || uri.AbsolutePath!="/") return;
                if(args.WebMessageAsJson=="\"exit\"") BeginInvoke(new Action(async delegate { await QuitAsync(); }));
            };
            web.NavigationCompleted += delegate(object sender,CoreWebView2NavigationCompletedEventArgs args) {
                if (closing || attempt!=generation) return;
                if(!args.IsSuccess || args.HttpStatusCode!=200) {
                    ShowProblem("管理页面连接中断。请重新连接，或使用备用网页版。",null);
                    return;
                }
                ready=true;
                cover.Visible=false;
                if(Visible) view.Focus();
            };
            web.ProcessFailed += delegate(object sender,CoreWebView2ProcessFailedEventArgs args) {
                if (closing || attempt!=generation) return;
                if(args.ProcessFailedKind==CoreWebView2ProcessFailedKind.BrowserProcessExited ||
                    args.ProcessFailedKind==CoreWebView2ProcessFailedKind.RenderProcessExited)
                    ShowProblem("管理窗口意外关闭。已保存的账号仍在本机，请重新连接。",null);
            };
        }

        async Task QuitAsync() {
            if(exiting || closing) return;
            if(starting || verifying) { quitAfterStart=true; return; }
            quitAfterStart=false;
            exiting=true;
            try {
                bool draft=false;
                if(ready && view!=null && view.CoreWebView2!=null) {
                    try {
                        var check = view.CoreWebView2.ExecuteScriptAsync("typeof hasPendingWork==='function' && hasPendingWork()");
                        draft = await Task.WhenAny(check, Task.Delay(1500)) != check || await check == "true";
                    } catch(Exception e) { Program.Log("Check pending work",e); draft=true; }
                }
                if (draft) {
                    if(!Visible) Show();
                    if(WindowState==FormWindowState.Minimized) WindowState=FormWindowState.Normal;
                    Activate();
                    if(MessageBox.Show(this,"仍有未保存的备注、状态或尚未使用的输入。退出后这些内容会丢失，确定退出吗？",
                        Program.Title,MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes) return;
                }
                RememberPosition();
                if(service!=null) {
                    cover.Visible=true; cover.BringToFront(); tools.Visible=false;
                    status.Text="正在退出账号管家…";
                    bool stopped = await Task.Run(() => service.Stop());
                    if (!stopped) MessageBox.Show("窗口将退出，但本机服务未能正常停止。请使用工具目录中的「停止服务.bat」检查。", Program.Title, MessageBoxButtons.OK, MessageBoxIcon.Information);
                }
                closing=true;
                tray.Visible=false;
                Close();
            } finally { exiting=false; }
        }
    }
}
