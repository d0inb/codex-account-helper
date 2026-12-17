using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

namespace AccountManager {
    // The backend owns the account store and the external browser profiles. The shell
    // only loads the manager UI and supplies authorization for its own loopback API.
    internal sealed class LocalService {
        public readonly Uri Origin;
        readonly string token;
        LocalService(int port, string credential) {
            Origin = new Uri("http://127.0.0.1:" + port + "/");
            token = credential;
        }
        public string Authorization { get { return "Bearer " + token; } }
        public bool IsLocal(Uri uri) {
            return uri != null && uri.IsAbsoluteUri && uri.Scheme == "http" &&
                uri.Host == "127.0.0.1" && uri.Port == Origin.Port && uri.UserInfo.Length == 0;
        }

        static Dictionary<string,object> ReadSettings(string name) {
            var text = File.ReadAllText(Path.Combine(Program.Root,name), Encoding.UTF8);
            return new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(text);
        }
        static LocalService ReadCurrent() {
            int port = Convert.ToInt32(ReadSettings("settings.json")["port"]);
            string key = (string)ReadSettings(".local-state.json")["admin_token"];
            if (port < 1024 || port > 65535 || String.IsNullOrEmpty(key) || key.Length < 24)
                throw new InvalidDataException("Local settings are incomplete.");
            return new LocalService(port,key);
        }
        HttpWebRequest Request(string path) {
            var request = (HttpWebRequest)WebRequest.Create(new Uri(Origin, path));
            request.Proxy = null;
            request.AllowAutoRedirect = false;
            request.Timeout = request.ReadWriteTimeout = 1600;
            request.KeepAlive = false;
            return request;
        }
        public bool Live() {
            try {
                var request = Request("health");
                using (var response = (HttpWebResponse)request.GetResponse())
                using (var reader = new StreamReader(response.GetResponseStream())) {
                    if (response.StatusCode != HttpStatusCode.OK || response.ContentLength < 1 || response.ContentLength > 1024) return false;
                    var health = new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(reader.ReadToEnd());
                    return Convert.ToString(health["app"]) == "CodexAccountHelper";
                }
            } catch (Exception) { return false; }
        }
        public static void StartScript(string mode, bool wait) {
            var script = Path.Combine(Program.Root,"launch.ps1");
            if (!File.Exists(script) || !File.Exists(Path.Combine(Program.Root,"helper.py"))) throw new FileNotFoundException();
            string shell = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), @"WindowsPowerShell\v1.0\powershell.exe");
            var ps = new ProcessStartInfo(shell, "-NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File \"" + script + "\" -Mode " + mode) {
                UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Program.Root, WindowStyle = ProcessWindowStyle.Hidden
            };
            using (var process = Process.Start(ps)) {
                if (wait && (!process.WaitForExit(32000) || process.ExitCode != 0))
                    throw new InvalidOperationException("The local service launcher failed.");
            }
        }
        public static LocalService Connect() {
            if (File.Exists(Path.Combine(Program.Root,".local-state.json")) && File.Exists(Path.Combine(Program.Root,"settings.json"))) {
                var existing = ReadCurrent();
                if (existing.Live()) return existing;
            }
            StartScript("Ensure",true);
            var started = ReadCurrent();
            if (!started.Live()) throw new InvalidOperationException("Local service did not respond.");
            return started;
        }
        public bool Stop() {
            if (!Live()) return true;
            try {
                var request = Request("api/shutdown");
                request.Method = "POST";
                request.ContentType = "application/json";
                request.Headers["Authorization"] = Authorization;
                request.ContentLength = 2;
                using (var stream = request.GetRequestStream()) { stream.WriteByte(123); stream.WriteByte(125); }
                using (var response = (HttpWebResponse)request.GetResponse()) {
                    if (response.StatusCode != HttpStatusCode.OK) return false;
                }
                for (int i=0; i<12; i++) {
                    Thread.Sleep(100);
                    if (!Live()) return true;
                }
                return false;
            } catch (Exception ex) { Program.Log("Stop",ex); return false; }
        }
    }
}
