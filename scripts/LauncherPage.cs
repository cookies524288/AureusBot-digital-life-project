using System.Net;
using System.Text;

internal static class LauncherPage
{
    private const int SegmentCount = 12;
    private const string Styles = @"
:root{color-scheme:light dark;--paper:#fdf6e3;--ink:#586e75;--gold:#b58900;--pale:#f5df9f;
  --empty:#ded6bd;--edge:#586e75;--face:#fdf6e3;--mark:#495457;--alert:#9c4428;--cycle:1.8s}
@media(prefers-color-scheme:dark){:root{--paper:#2e3436;--ink:#eeeeec;--gold:#f0bf4f;
  --pale:#97732c;--empty:#4d5250;--edge:#eee5ca;--face:#ffe5a9;--alert:#ffb598}}
*{box-sizing:border-box}body{margin:0;min-height:100vh;min-height:100dvh;display:grid;place-items:center;
  padding:24px 0;background:var(--paper);color:var(--ink);font:16px/1.55 'Segoe UI','Microsoft YaHei',sans-serif}
main{text-align:center;width:min(92vw,560px);overflow-wrap:anywhere}.scene{display:block;width:192px;
  max-width:100%;height:auto;margin:0 auto 16px;fill:var(--gold)}
h1{font-size:clamp(26px,4vw,36px);line-height:1.25;margin:0 0 12px}p{margin:0;white-space:pre-wrap}
.hint{margin-top:18px;font-size:14px}.segments{display:inline-grid;grid-template-columns:repeat(12,10px);
  gap:4px;padding:5px;border:2px solid var(--edge);margin:24px 0 0;vertical-align:top}
.segments i{height:10px;background:var(--gold)}.spark{fill:var(--gold)}
.loading .mascot{animation:float var(--cycle) steps(4,end) infinite}
.loading .spark{animation:twinkle var(--cycle) steps(2,end) infinite;animation-delay:var(--delay)}
.loading .segments i{animation:signal var(--cycle) steps(1,end) infinite;animation-delay:calc(var(--index)*150ms - var(--cycle))}
@keyframes float{0%,100%{transform:translateY(0)}50%{transform:translateY(-8px)}}
@keyframes twinkle{0%,100%{opacity:1}50%{opacity:.35}}
@keyframes signal{0%,40%{background:var(--gold)}41%,100%{background:var(--empty)}}
.failed .scene,.crashloop .scene{fill:var(--alert)}.failed .hint{font-weight:600}
.actions{display:flex;gap:10px;justify-content:center;flex-wrap:wrap;margin-top:20px}
.actions a{display:inline-block;padding:8px 16px;border:2px solid var(--edge);color:inherit;
  text-decoration:none;background:var(--paper);cursor:pointer}
.actions a:hover{background:var(--pale)}
@media(prefers-reduced-motion:reduce){.loading .mascot,.loading .spark,.loading .segments i{animation:none}}";

    private const string Mascot = @"
<defs><path id='spark' d='M2 0h2v2h2v2H4v2H2V4H0V2h2z'/></defs>
<g class='spark' style='--delay:0s'><use href='#spark' x='5' y='15'/></g>
<g class='spark' style='--delay:-.45s'><use href='#spark' x='51' y='9'/></g>
<g class='spark' style='--delay:-.9s'><use href='#spark' x='54' y='44'/></g>
<g class='spark' style='--delay:-1.35s'><use href='#spark' x='6' y='48'/></g>
<g class='mascot'>
 <path fill='var(--edge)' d='M23 15h18v2h5v3h3v9h2v4h3v6h-2v2h-5v-2h-2v4h-4v3h3v3h2v5H18v-5h2v-3h3v-3h-4v-4h-2v2h-5v-2h-2v-6h3v-4h2v-9h3v-3h5z'/>
 <path fill='var(--gold)' d='M23 18h18v2h4v3h2v7h2v4h2v4h-3v-4h-3v-3h-4v-2H23v2h-4v3h-3v4h-3v-4h2v-4h2v-7h2v-3h4z'/>
 <path fill='var(--pale)' d='M23 20h12v2H24v2h-4v-2h3z'/>
 <path fill='var(--face)' d='M23 32h18v2h3v5h-3v3h-4v4h4v3h2v3H21v-3h2v-3h4v-4h-4v-3h-3v-5h3z'/>
 <path fill='var(--mark)' d='M22 35h5v2h-5zm15 0h5v2h-5zm-7 1h4v2h-1v1h-2v-1h-1zm-3 3h4v2h-4zm6 0h4v2h-4z'/>
</g>";

    private const string BrokenRing = @"
<path d='M26 12h12v3h7v4h5v6h3v6h-7v-4h-3v-5h-7v-3H28v3h-7v4h-3v7h-7v-9h4v-6h6v-3h5z
 M14 38h7v4h6v3h9v-3h7v-5h3v-3h7v6h-4v7h-7v4h-6v2H24v-4h-7v-5h-3z'/>
<path fill='var(--edge)' d='M9 36h3v3H9zm44-10h4v4h-4z'/>";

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
        var progress = new StringBuilder();
        if (mode == "loading" || mode == "ready")
        {
            progress.Append("<div class='segments' aria-hidden='true'>");
            for (int index = 0; index < SegmentCount; index++)
                progress.Append("<i style='--index:").Append(index).Append("'></i>");
            progress.Append("</div>");
        }
        string heading = WebUtility.HtmlEncode(title);
        return "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
            + "<meta name='viewport' content='width=device-width,initial-scale=1'><title>" + heading + "</title>"
            + "<link rel='icon' href='" + iconUrl + "'>"
            + (refresh == null ? "" : "<meta http-equiv='refresh' content='" + WebUtility.HtmlEncode(refresh) + "'>")
            + "<style>" + Styles + "</style></head><body><main class='" + mode + "'>"
            + "<svg class='scene' aria-hidden='true' viewBox='0 0 64 64' shape-rendering='crispEdges'>"
            + (broken ? BrokenRing : Mascot) + "</svg><h1>" + heading + "</h1><p>" + WebUtility.HtmlEncode(text) + "</p>"
            + progress
            + (actions == null ? "" : "<div class='actions'>" + actions + "</div>")
            + (hint == null ? "" : "<p class='hint'>" + WebUtility.HtmlEncode(hint) + "</p>")
            + "</main></body></html>";
    }
}
