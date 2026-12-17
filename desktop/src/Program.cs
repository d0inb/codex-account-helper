using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("Codex 账号管家")]
[assembly: AssemblyProduct("Codex 账号管家")]
[assembly: AssemblyDescription("本机账号管理控制台")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

namespace AccountManager {
    internal static class Program {
        public const string Title = "Codex 账号管家";
        public static readonly string Root = Directory.GetParent(Application.StartupPath).FullName;
        public static readonly string State = Path.Combine(Root, "desktop-data");
        [DllImport("user32.dll")]
        private static extern bool AllowSetForegroundWindow(int processId);
        [DllImport("shell32.dll", CharSet=CharSet.Unicode)]
        private static extern int SetCurrentProcessExplicitAppUserModelID(string appID);

        static string InstanceName() {
            using (var hash = SHA256.Create()) {
                byte[] bytes = hash.ComputeHash(Encoding.UTF8.GetBytes(Root.ToUpperInvariant()));
                return @"Local\CodexAccountHelper-" + BitConverter.ToString(bytes, 0, 12).Replace("-", "");
            }
        }
        static void WakeExisting(EventWaitHandle wake) {
            using (var current = Process.GetCurrentProcess()) {
                foreach (var candidate in Process.GetProcessesByName(current.ProcessName)) {
                    using (candidate) {
                        try {
                            if (candidate.Id != current.Id && candidate.SessionId == current.SessionId &&
                                String.Equals(candidate.MainModule.FileName, Application.ExecutablePath, StringComparison.OrdinalIgnoreCase)) {
                                AllowSetForegroundWindow(candidate.Id);
                            }
                        } catch (Exception) { /* An instance may have just completed shutdown. */ }
                    }
                }
            }
            wake.Set();
        }

        [STAThread]
        static int Main() {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            SetCurrentProcessExplicitAppUserModelID("Local.CodexAccountHelper.Desktop");
            string name = InstanceName();
            try {
                using (var wake = new EventWaitHandle(false, EventResetMode.AutoReset, name + "-Show"))
                using (var mutex = new Mutex(false, name + "-Single")) {
                    bool first;
                    try { first = mutex.WaitOne(0); }
                    catch (AbandonedMutexException) { first = true; }
                    if (!first) { WakeExisting(wake); return 0; }
                    try {
                        Directory.CreateDirectory(State);
                        using (var main = new ManagerWindow(wake)) Application.Run(main);
                    } finally { mutex.ReleaseMutex(); }
                }
                return 0;
            } catch (Exception error) {
                Log("Desktop startup", error);
                MessageBox.Show("无法启动桌面窗口。请检查程序目录中的文件是否齐全，或双击工具目录内的「一键启动.bat」使用网页版。", Title, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return 1;
            }
        }

        // Never log credentials, request/response bodies, account labels, or URLs.
        public static void Log(string stage, Exception error) {
            try {
                string dir = Directory.CreateDirectory(Path.Combine(Root, "logs")).FullName;
                string reason = error == null ? "" : " " + error.GetType().Name + " " + error.HResult.ToString("X8");
                File.AppendAllText(Path.Combine(dir, "desktop.log"), DateTime.Now.ToString("s")+" "+stage+reason+Environment.NewLine);
            } catch (IOException) {} catch (UnauthorizedAccessException) {}
        }
    }
}
