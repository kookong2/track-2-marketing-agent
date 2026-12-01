using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Track2MarketingAgent
{
    internal static class Program
    {
        [STAThread]
        private static void Main()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new Dashboard());
        }
    }

    internal sealed class Dashboard : Form
    {
        private readonly WebView2 view = new WebView2 { Dock = DockStyle.Fill };
        private readonly Label startup = new Label
        {
            Dock = DockStyle.Fill,
            Text = "대시보드를 여는 중입니다…",
            TextAlign = ContentAlignment.MiddleCenter,
        };
        private Process server;

        public Dashboard()
        {
            Text = "트랙 2 마케팅 에이전트";
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            StartPosition = FormStartPosition.CenterScreen;
            MinimumSize = new Size(520, 420);
            var workArea = Screen.PrimaryScreen.WorkingArea;
            Size = new Size(Math.Min(1440, workArea.Width - 48), Math.Min(950, workArea.Height - 48));
            Controls.Add(view);
            Controls.Add(startup);
            startup.BringToFront();
        }

        protected override async void OnShown(EventArgs e)
        {
            base.OnShown(e);
            try
            {
                var data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                        "Track2MarketingAgent");
                var environment = await CoreWebView2Environment.CreateAsync(userDataFolder: Path.Combine(data, "WebView2"));
                if (IsDisposed) return;
                await view.EnsureCoreWebView2Async(environment);
                if (IsDisposed) return;

                var core = view.CoreWebView2;
                core.Settings.AreDevToolsEnabled = false;
                core.Settings.AreDefaultContextMenusEnabled = false;
                core.Settings.IsStatusBarEnabled = false;
                core.NewWindowRequested += OpenYouTubeLink;

                var address = await StartLocalServer(Path.Combine(data, "recommendations.sqlite3"));
                if (IsDisposed) return;
                core.NavigationStarting += (_, navigation) =>
                {
                    navigation.Cancel = !Uri.TryCreate(navigation.Uri, UriKind.Absolute, out var target)
                        || target.Scheme != address.Scheme || target.Host != address.Host || target.Port != address.Port;
                };
                core.NavigationCompleted += (_, navigation) =>
                {
                    if (navigation.IsSuccess) startup.Hide();
                    else startup.Text = "대시보드를 불러오지 못했습니다. 앱을 닫고 다시 열어 주세요.";
                };
                view.Source = address;
            }
            catch (WebView2RuntimeNotFoundException)
            {
                if (IsDisposed) return;
                startup.Text = "Microsoft Edge WebView2 런타임을 설치한 뒤 앱을 다시 열어 주세요.\r\n"
                    + "https://developer.microsoft.com/microsoft-edge/webview2/";
            }
            catch (Exception)
            {
                if (IsDisposed) return;
                StopLocalServer();
                startup.Text = "대시보드를 시작하지 못했습니다. 앱을 닫고 다시 열어 주세요.";
            }
        }

        private async Task<Uri> StartLocalServer(string history)
        {
            var folder = AppDomain.CurrentDomain.BaseDirectory;
            var python = Path.Combine(folder, "runtime", "python", "python.exe");
            var script = Path.Combine(folder, "outputs", "track-2-agent", "preview_server.py");
            var arguments = $"-B \"{script}\" --port 0 --shutdown-on-stdin-close --recommendation-history \"{history}\"";
            var launch = new ProcessStartInfo(python, arguments)
            {
                WorkingDirectory = folder,
                CreateNoWindow = true,
                UseShellExecute = false,
                RedirectStandardInput = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
            };
            launch.EnvironmentVariables["TRACK2_NODE_EXE"] = Path.Combine(folder, "runtime", "node", "node.exe");
            server = Process.Start(launch);
            server.BeginErrorReadLine();

            var line = server.StandardOutput.ReadLineAsync();
            if (await Task.WhenAny(line, Task.Delay(TimeSpan.FromSeconds(15))) != line
                || !Uri.TryCreate(await line, UriKind.Absolute, out var address)
                || address.Scheme != Uri.UriSchemeHttp || address.Host != "127.0.0.1"
                || address.AbsolutePath != "/index.html")
            {
                throw new InvalidOperationException("The dashboard server did not return a loopback URL.");
            }
            return address;
        }

        private static void OpenYouTubeLink(object sender, CoreWebView2NewWindowRequestedEventArgs request)
        {
            request.Handled = true;
            if (!request.IsUserInitiated || !Uri.TryCreate(request.Uri, UriKind.Absolute, out var address)
                || address.Scheme != Uri.UriSchemeHttps || !address.IsDefaultPort || address.UserInfo.Length != 0
                || (address.Host != "www.youtube.com" && address.Host != "youtube.com" && address.Host != "youtu.be"))
            {
                return;
            }
            try
            {
                Process.Start(new ProcessStartInfo(address.AbsoluteUri) { UseShellExecute = true })?.Dispose();
            }
            catch (System.ComponentModel.Win32Exception)
            {
                MessageBox.Show("YouTube 링크를 열 수 없습니다. 기본 브라우저 설정을 확인해 주세요.");
            }
        }

        protected override void OnFormClosed(FormClosedEventArgs e)
        {
            StopLocalServer();
            base.OnFormClosed(e);
        }

        private void StopLocalServer()
        {
            if (server == null) return;
            try { server.StandardInput.Close(); }
            catch (IOException) { }
            finally
            {
                server.Dispose();
                server = null;
            }
        }
    }
}
