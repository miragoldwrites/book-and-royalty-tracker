/* Shows a small banner when a newer version is out. In the downloadable desktop app it can update
   itself (Update now); source copies are told how to update. Self-contained: no other script needed. */
(async function () {
  let u;
  try { u = await (await fetch("/api/update-check")).json(); } catch { return; }
  if (!u || !u.update) return;
  const key = "dismissed-update-" + u.latest;
  try { if (localStorage.getItem(key)) return; } catch {}
  const isWin = /Win/i.test(navigator.platform || navigator.userAgent);
  const link = (href, text) => `<a href="${href}" target="_blank" rel="noopener">${text}</a>`;
  let how;
  if (u.packaged && u.can_install) {
    how = `<button id="updNow" style="margin-top:8px;background:#0e639c;color:#fff;border:0;border-radius:4px;padding:6px 14px;cursor:pointer;font:inherit">Update now</button>
      <span id="updMsg" style="margin-left:8px;color:#858585">The app downloads it, closes, and reopens with the new version. Your books, keys and settings are kept.</span>`;
  } else if (u.packaged) {
    how = `${link(u.download_url, "Download the new version")} for ${isWin ? "Windows and run the installer" : "Mac and drag it into Applications, replacing the old one"}. Your books, keys and settings are kept.`;
  } else if (u.git) {
    how = `Restart the app to get it: press <b>Ctrl+C</b> in the ${isWin ? "Command Prompt" : "Terminal"} window, run <code>${isWin ? "start.bat" : "bash start.sh"}</code>, then refresh this page.`;
  } else {
    how = `${link(u.zip_url, "Download the new ZIP")}, unzip it and replace your app folder. Your books, keys and settings are kept, because they live in a separate data folder.`;
  }
  const bar = document.createElement("div");
  bar.setAttribute("role", "status");
  bar.style.cssText = "position:fixed;left:50%;bottom:16px;transform:translateX(-50%);z-index:99999;max-width:640px;width:calc(100% - 32px);" +
    "background:#252526;color:#d4d4d4;border:1px solid #3794ff;border-radius:8px;padding:12px 40px 12px 14px;" +
    "font:13px/1.45 -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;box-shadow:0 8px 30px rgba(0,0,0,.45)";
  bar.innerHTML = `<b style="color:#fff">A new version is available</b> <span style="color:#858585">(${u.current} → ${u.latest})</span>
    ${link(u.repo_url + "/releases", "What's new")}<br>${how}
    <button id="updX" aria-label="Dismiss" style="position:absolute;top:8px;right:10px;background:none;border:0;color:#858585;font-size:18px;cursor:pointer">×</button>`;
  bar.querySelectorAll("a").forEach((a) => (a.style.color = "#3794ff"));
  bar.querySelectorAll("code").forEach((c) => (c.style.cssText = "background:#1e1e1e;padding:1px 5px;border-radius:4px"));
  bar.querySelector("#updX").onclick = () => { try { localStorage.setItem(key, "1"); } catch {} bar.remove(); };
  document.body.appendChild(bar);

  const btn = bar.querySelector("#updNow");
  if (!btn) return;
  const msg = bar.querySelector("#updMsg");
  btn.onclick = async () => {
    btn.disabled = true; btn.style.opacity = ".6"; bar.querySelector("#updX").hidden = true;
    try { await fetch("/api/update-install", { method: "POST" }); } catch {}
    const poll = setInterval(async () => {
      let s;
      try { s = await (await fetch("/api/update-status")).json(); } catch { msg.textContent = "Restarting with the new version…"; clearInterval(poll); return; }
      msg.textContent = s.message || s.status;
      msg.style.color = s.status === "error" ? "#f48771" : "#d4d4d4";
      if (s.status === "error") {
        clearInterval(poll); btn.disabled = false; btn.style.opacity = "1"; btn.textContent = "Try again";
        msg.innerHTML += " " + link(u.download_url, "Releases page");
        bar.querySelector("#updX").hidden = false;
      }
    }, 700);
  };
})();
