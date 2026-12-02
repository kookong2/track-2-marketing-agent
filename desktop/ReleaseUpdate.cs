using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace Track2MarketingAgent
{
    internal sealed class ReleaseUpdate
    {
        private const string Repository = "kookong2/track-2-marketing-agent";
        private const int MaxInstallerSize = 256 * 1024 * 1024;
        private static readonly HttpClient Client = CreateClient();

        public Version Version { get; }
        private Uri DownloadUri { get; }
        private int Size { get; }
        private string Sha256 { get; }

        private ReleaseUpdate(Version version, string download, int size, string sha256)
        {
            Version = version;
            DownloadUri = new Uri(download);
            Size = size;
            Sha256 = sha256;
        }

        private static HttpClient CreateClient()
        {
            var client = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false });
            client.DefaultRequestHeaders.UserAgent.ParseAdd("Track2MarketingAgent/1.0");
            return client;
        }

        internal static async Task<ReleaseUpdate> CheckAsync(Version current)
        {
            using (var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15)))
            using (var response = await Client.GetAsync($"https://api.github.com/repos/{Repository}/releases?per_page=20",
                                                       timeout.Token))
            {
                response.EnsureSuccessStatusCode();
                return Select(await response.Content.ReadAsStringAsync(), current);
            }
        }

        internal static ReleaseUpdate Select(string json, Version current)
        {
            var items = new JavaScriptSerializer().DeserializeObject(json) as object[]
                ?? throw new InvalidDataException("GitHub did not return a release list.");
            ReleaseUpdate best = null;
            foreach (var item in items.OfType<Dictionary<string, object>>())
            {
                var tag = Read<string>(item, "tag_name");
                if (!Equals(Read<object>(item, "draft"), false) || tag == null || !tag.StartsWith("v", StringComparison.Ordinal)
                    || !Version.TryParse(tag.Substring(1), out var version) || version.Build < 0 || version.Revision >= 0
                    || tag != "v" + version || version <= current || (best != null && version <= best.Version))
                {
                    continue;
                }

                var name = $"Track2MarketingAgent-{version}-win-x64.msi";
                var expectedUrl = $"https://github.com/{Repository}/releases/download/{tag}/{name}";
                var assets = Read<object[]>(item, "assets") ?? Array.Empty<object>();
                foreach (var asset in assets.OfType<Dictionary<string, object>>())
                {
                    var size = Read<int>(asset, "size");
                    var digest = Read<string>(asset, "digest");
                    if (Read<string>(asset, "name") != name || Read<string>(asset, "state") != "uploaded"
                        || Read<string>(asset, "browser_download_url") != expectedUrl || size <= 0 || size > MaxInstallerSize
                        || digest == null || !Regex.IsMatch(digest, @"\Asha256:[0-9a-fA-F]{64}\z"))
                    {
                        continue;
                    }

                    best = new ReleaseUpdate(version, expectedUrl, size, digest.Substring("sha256:".Length));
                    break;
                }
            }
            return best;
        }

        private static T Read<T>(Dictionary<string, object> data, string key) =>
            data.TryGetValue(key, out var value) && value is T typed ? typed : default(T);

        internal async Task DownloadAsync(string path)
        {
            using (var timeout = new CancellationTokenSource(TimeSpan.FromMinutes(3)))
            using (var redirect = await Client.GetAsync(DownloadUri, HttpCompletionOption.ResponseHeadersRead, timeout.Token))
            {
                var uri = redirect.Headers.Location;
                if (redirect.StatusCode != HttpStatusCode.Redirect || uri == null || !uri.IsAbsoluteUri
                    || uri.Scheme != Uri.UriSchemeHttps || !uri.IsDefaultPort || uri.UserInfo.Length != 0
                    || uri.Host != "release-assets.githubusercontent.com")
                {
                    throw new InvalidDataException("GitHub returned an unexpected installer location.");
                }

                using (var response = await Client.GetAsync(uri, HttpCompletionOption.ResponseHeadersRead, timeout.Token))
                {
                    response.EnsureSuccessStatusCode();
                    using (var download = await response.Content.ReadAsStreamAsync())
                    using (var file = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None, 81920, true))
                    {
                        var buffer = new byte[81920];
                        var received = 0;
                        int count;
                        while ((count = await download.ReadAsync(buffer, 0, buffer.Length, timeout.Token)) != 0)
                        {
                            received += count;
                            if (received > Size) throw new InvalidDataException("The installer exceeds its published size.");
                            await file.WriteAsync(buffer, 0, count, timeout.Token);
                        }
                    }
                }
            }

            if (!MatchesInstaller(path, Size, Sha256))
                throw new InvalidDataException("The installer does not match its published checksum.");
        }

        internal static bool MatchesInstaller(string path, int size, string sha256)
        {
            using (var file = File.OpenRead(path))
            using (var hash = SHA256.Create())
            {
                if (file.Length != size) return false;
                var actual = BitConverter.ToString(hash.ComputeHash(file)).Replace("-", "");
                return string.Equals(actual, sha256, StringComparison.OrdinalIgnoreCase);
            }
        }
    }
}
