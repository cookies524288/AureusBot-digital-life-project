using System.Net;

internal static class LauncherPage
{
    private const string Styles = @"
:root{color-scheme:light dark;--paper:#fdf6e3;--ink:#354e55;--muted:#54696f;--gold:#866400;
  --edge:#c4bca3;--surface:#fef8ea;--alert:#a33320;--track:#e5ddc3}
@media(prefers-color-scheme:dark){:root{--paper:#20292d;--ink:#f0ede2;--muted:#b6c4c6;
  --gold:#e4bd62;--edge:#657174;--surface:#293438;--alert:#ffb598;--track:#475253}}
*{box-sizing:border-box}body{margin:0;min-height:100vh;min-height:100dvh;display:grid;place-items:center;
  padding:32px 20px;background:var(--paper);color:var(--ink);font:16px/1.65 'Segoe UI','Microsoft YaHei',sans-serif}
main{width:min(100%,480px);overflow-wrap:anywhere}.scene{display:block;width:52px;height:52px;margin:0 0 32px;
  fill:none;stroke:var(--gold);stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
h1{font-size:clamp(26px,4vw,32px);font-weight:600;letter-spacing:-.02em;line-height:1.3;margin:0 0 12px}
p{margin:0;white-space:pre-wrap;color:var(--muted)}.hint{margin-top:24px;font-size:14px}
.loader{height:2px;margin-top:28px;background:var(--track);overflow:hidden;border-radius:2px}
.loader::after{content:'';display:block;width:40%;height:100%;background:var(--gold);transform:translateX(-100%);
  animation:progress 1.4s cubic-bezier(.22,.72,.24,1) infinite}
@keyframes progress{to{transform:translateX(350%)}}
.failed .scene,.crashloop .scene{stroke:var(--alert)}.failed h1,.crashloop h1{color:var(--alert)}
.actions{display:flex;gap:12px;flex-wrap:wrap;margin-top:24px}
.actions a{display:inline-flex;align-items:center;min-height:44px;padding:8px 18px;border:1px solid var(--edge);
  border-radius:8px;color:var(--ink);text-decoration:none;background:var(--surface);cursor:pointer}
.actions a:hover{border-color:var(--gold)}.actions a:focus-visible{outline:2px solid var(--gold);outline-offset:3px}
@media(prefers-reduced-motion:reduce){.loader::after{animation:none;transform:none;width:100%;opacity:.6}}";

    private const string Mark = "<circle cx='26' cy='26' r='21'/><path d='M16 35l10-20 10 20m-16-7h12'/>";
    private const string AlertMark = "<circle cx='26' cy='26' r='21'/><path d='M26 15v14m0 7h.01'/>";

    internal static string Build(string title, string text, string refresh, string mode, string iconUrl)
    {
        bool failed = mode == "failed";
        string hint = failed ? "可以关闭这个标签页，然后重新打开 Aureus.exe。"
            : mode == "loading" ? "首次启动可能需要十几秒。" : null;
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
        string progress = mode == "loading" || mode == "ready"
            ? "<div class='loader' aria-hidden='true'></div>" : "";
        string heading = WebUtility.HtmlEncode(title);
        return "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
            + "<meta name='viewport' content='width=device-width,initial-scale=1'><title>" + heading + "</title>"
            + "<link rel='icon' href='" + iconUrl + "'>"
            + (refresh == null ? "" : "<meta http-equiv='refresh' content='" + WebUtility.HtmlEncode(refresh) + "'>")
            + "<style>" + Styles + "</style></head><body><main class='" + mode + "'>"
            + "<svg class='scene' aria-hidden='true' viewBox='0 0 52 52'>"
            + (broken ? AlertMark : Mark) + "</svg><h1>" + heading + "</h1><p>" + WebUtility.HtmlEncode(text) + "</p>"
            + progress
            + (actions == null ? "" : "<div class='actions'>" + actions + "</div>")
            + (hint == null ? "" : "<p class='hint'>" + WebUtility.HtmlEncode(hint) + "</p>")
            + "</main></body></html>";
    }
}
