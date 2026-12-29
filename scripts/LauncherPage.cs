using System.IO;
using System.Net;

internal static class LauncherPage
{
    private const string Styles = @"
:root{color-scheme:light;--paper:#fbf6e8;--ink:#47585e;--muted:#5b6b70;--gold:#866400;
  --edge:#c9bfa6;--surface:#fefbf3;--alert:#bd2d2a;--track:#dfd7c3}
*{box-sizing:border-box}body{margin:0;min-height:100vh;min-height:100dvh;display:grid;place-items:center;
  padding:32px 20px;background:var(--paper);color:var(--ink);font:16px/1.65 'Segoe UI','Microsoft YaHei',sans-serif}
main{width:min(100%,480px);overflow-wrap:anywhere}.scene{display:block;width:52px;height:52px;margin:0 0 32px;
  fill:none;stroke:var(--gold);stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
h1{font-size:clamp(26px,4vw,32px);font-weight:600;letter-spacing:-.02em;line-height:1.3;margin:0 0 12px}
p{margin:0;white-space:pre-wrap;color:var(--muted)}.hint{margin-top:24px;font-size:14px}
.failed .scene,.crashloop .scene{stroke:var(--alert)}.failed h1,.crashloop h1{color:var(--alert)}
.actions{display:flex;gap:12px;flex-wrap:wrap;margin-top:24px}
.actions a{display:inline-flex;align-items:center;min-height:44px;padding:8px 18px;border:1px solid var(--edge);
  border-radius:8px;color:var(--ink);text-decoration:none;background:var(--surface);cursor:pointer}
.actions a:hover{border-color:var(--gold)}.actions a:focus-visible{outline:2px solid var(--gold);outline-offset:3px}";

    private const string Mark = "<circle cx='26' cy='26' r='21'/><path d='M16 35l10-20 10 20m-16-7h12'/>";
    private const string AlertMark = "<circle cx='26' cy='26' r='21'/><path d='M26 15v14m0 7h.01'/>";

    private const string PollStatus = @"<script>
// D173：从浏览器实际绘制首帧起计时，失败、停止等状态无需等待。
const minimumVisibleMs = 1200;
const pollIntervalMs = 300;
const startupAt = Date.now();
requestAnimationFrame(() => requestAnimationFrame(firstFrame => {
  async function poll() {
    try {
      const response = await fetch('?state', {cache:'no-store'});
      const [state, target] = (await response.text()).split('\n');
      if (!response.ok || (state !== 'loading' && state !== 'ready')) {
        location.reload();
        return;
      }
      if (state === 'ready' && performance.now() - firstFrame >= minimumVisibleMs) {
        const destination = new URL(target);
        destination.searchParams.set('aureus-startup-at', startupAt);
        // Retain a cross-origin navigation boundary between console sessions (D435).
        location.assign(destination);
        return;
      }
      setTimeout(poll, pollIntervalMs);
    } catch {
      location.reload();
    }
  }
  poll();
}));
</script>";

    internal static string Build(string title, string text, string refresh, string mode, string iconUrl)
    {
        if (mode == "loading" || mode == "ready")
        {
            using (var stream = typeof(LauncherPage).Assembly.GetManifestResourceStream("Aureus.Startup.html"))
            using (var reader = new StreamReader(stream))
            {
                string redirect = "<noscript><meta http-equiv='refresh' content='"
                    + WebUtility.HtmlEncode(refresh) + "'></noscript>";
                return "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
                    + "<script>const theme = location.search === '?dark' ? 'dark' : 'light';"
                    + "document.documentElement.dataset.theme = theme;"
                    + "document.documentElement.style.colorScheme = theme;</script>"
                    + "<meta name='viewport' content='width=device-width,initial-scale=1'><title>Aureus</title>"
                    + "<link rel='icon' href='" + iconUrl + "'>" + redirect + "</head><body>"
                    + reader.ReadToEnd() + PollStatus + "</body></html>";
            }
        }
        string hint = mode == "failed" ? "可以关闭这个标签页，然后重新打开 Aureus.exe。" : null;
        return Render(title, text, refresh, mode, iconUrl, null, hint);
    }

    /// <summary>带“立即重启/停止/重试”链接的状态页；链接由启动器本地控制通道处理。</summary>
    internal static string BuildWithActions(
        string title,
        string text,
        string refresh,
        string mode,
        string iconUrl,
        string actions,
        string hint
    )
    {
        return Render(title, text, refresh, mode, iconUrl, actions, hint);
    }

    private static string Render(
        string title,
        string text,
        string refresh,
        string mode,
        string iconUrl,
        string actions,
        string hint
    )
    {
        bool broken = mode == "failed" || mode == "crashloop";
        string heading = WebUtility.HtmlEncode(title);
        return "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
            + "<meta name='viewport' content='width=device-width,initial-scale=1'><title>" + heading + "</title>"
            + "<link rel='icon' href='" + iconUrl + "'>"
            + (refresh == null ? "" : "<meta http-equiv='refresh' content='" + WebUtility.HtmlEncode(refresh) + "'>")
            + "<style>" + Styles + "</style></head><body><main class='" + mode + "'>"
            + "<svg class='scene' aria-hidden='true' viewBox='0 0 52 52'>"
            + (broken ? AlertMark : Mark) + "</svg><h1>" + heading + "</h1><p>" + WebUtility.HtmlEncode(text) + "</p>"
            + (actions == null ? "" : "<div class='actions'>" + actions + "</div>")
            + (hint == null ? "" : "<p class='hint'>" + WebUtility.HtmlEncode(hint) + "</p>")
            + "</main></body></html>";
    }
}
