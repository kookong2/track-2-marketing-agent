using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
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
        private readonly Version version = Version.Parse(Assembly.GetExecutingAssembly().GetName().Version.ToString(3));
        private readonly JavaScriptSerializer json = new JavaScriptSerializer();
        private readonly WebView2 view = new WebView2 { Dock = DockStyle.Fill };
        private readonly Label startup = new Label
        {
            Dock = DockStyle.Fill,
            Text = "대시보드를 여는 중입니다…",
            TextAlign = ContentAlignment.MiddleCenter,
        };
        private Process server;
        private bool updating;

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
                    if (navigation.IsSuccess)
                    {
                        startup.Hide();
                        core.PostWebMessageAsJson(json.Serialize(new { type = "app-version", version = version.ToString() }));
                    }
                    else startup.Text = "대시보드를 불러오지 못했습니다. 앱을 닫고 다시 열어 주세요.";
                };
                core.WebMessageReceived += async (_, message) =>
                {
                    if (message.Source == address.AbsoluteUri && message.WebMessageAsJson == "\"check-version-update\"")
                        await CheckForUpdate(core);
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

        private async Task CheckForUpdate(CoreWebView2 core)
        {
            if (updating || IsDisposed) return;
            updating = true;
            string file = null;
            var installerStarted = false;
            try
            {
                ReportUpdate(core, true, "업데이트 확인 중…");
                var release = await ReleaseUpdate.CheckAsync(version);
                if (IsDisposed) return;
                if (release == null)
                {
                    ReportUpdate(core, false, $"v{version}에서 설치할 새 버전이 없습니다.");
                    return;
                }

                ReportUpdate(core, true, $"v{release.Version} 다운로드 중…");
                file = Path.Combine(Path.GetTempPath(), $"Track2MarketingAgent-{release.Version}-{Guid.NewGuid():N}.msi");
                await release.DownloadAsync(file);
                if (IsDisposed) return;
                var choice = MessageBox.Show(this, $"v{release.Version} 설치 파일을 확인했습니다.\n\n설치를 시작하면 앱이 닫힙니다. 지금 설치하시겠습니까?",
                                             "버전 업데이트", MessageBoxButtons.YesNo, MessageBoxIcon.Information, MessageBoxDefaultButton.Button2);
                if (choice != DialogResult.Yes)
                {
                    ReportUpdate(core, false, "설치를 취소했습니다.");
                    return;
                }

                var setup = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "msiexec.exe"), $"/i \"{file}\" /norestart")
                {
                    UseShellExecute = false,
                };
                using (var installer = Process.Start(setup))
                {
                    if (installer == null) throw new InvalidOperationException("Windows Installer did not start.");
                    installerStarted = true;
                }
                Close();
            }
            catch (InvalidDataException)
            {
                ReportUpdate(core, false, "업데이트 파일을 확인할 수 없습니다. 잠시 뒤 다시 시도해 주세요.");
            }
            catch (Exception)
            {
                ReportUpdate(core, false, "업데이트를 진행하지 못했습니다. 인터넷 연결을 확인하고 다시 시도해 주세요.");
            }
            finally
            {
                updating = false;
                if (!installerStarted && file != null)
                {
                    try { File.Delete(file); }
                    catch (IOException) { }
                    catch (UnauthorizedAccessException) { }
                }
            }
        }

        private void ReportUpdate(CoreWebView2 core, bool busy, string message)
        {
            if (!IsDisposed)
                core.PostWebMessageAsJson(json.Serialize(new { type = "update-status", busy, message }));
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
