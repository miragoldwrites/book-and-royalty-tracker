/* Shows a small banner when a newer version is on GitHub. Self-contained: no other script needed. */
(async function () {
  let u;
  try { u = await (await fetch("/api/update-check")).json(); } catch { return; }
  if (!u || !u.update) return;
  const key = "dismissed-update-" + u.latest;
  try { if (localStorage.getItem(key)) return; } catch {}
  const isWin = /Win/i.test(navigator.platform || navigator.userAgent);
  const how = u.git
    ? `Restart the app to get it: press <b>Ctrl+C</b> in the ${isWin ? "Command Prompt" : "Terminal"} window, run <code>${isWin ? "start.bat" : "bash start.sh"}</code>, then refresh this page.`
    : `<a href="${u.zip_url}" target="_blank" rel="noopener">Download the new ZIP</a>, unzip it and replace your app folder. Your books, keys and settings are kept, because they live in a separate data folder.`;
  const bar = document.createElement("div");
  bar.setAttribute("role", "status");
  bar.style.cssText = "position:fixed;left:50%;bottom:16px;transform:translateX(-50%);z-index:99999;max-width:640px;width:calc(100% - 32px);" +
    "background:#252526;color:#d4d4d4;border:1px solid #3794ff;border-radius:8px;padding:12px 40px 12px 14px;" +
    "font:13px/1.45 -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;box-shadow:0 8px 30px rgba(0,0,0,.45)";
  bar.innerHTML = `<b style="color:#fff">A new version is available</b> <span style="color:#858585">(${u.current} → ${u.latest})</span><br>${how}
    <a href="${u.repo_url}" target="_blank" rel="noopener" style="color:#3794ff">What's new</a>
    <button aria-label="Dismiss" style="position:absolute;top:8px;right:10px;background:none;border:0;color:#858585;font-size:18px;cursor:pointer">×</button>`;
  bar.querySelectorAll("a").forEach((a) => (a.style.color = "#3794ff"));
  bar.querySelectorAll("code").forEach((c) => (c.style.cssText = "background:#1e1e1e;padding:1px 5px;border-radius:4px"));
  bar.querySelector("button").onclick = () => { try { localStorage.setItem(key, "1"); } catch {} bar.remove(); };
  document.body.appendChild(bar);
})();
