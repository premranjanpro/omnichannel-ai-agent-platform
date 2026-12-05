(function () {
  var script = document.currentScript;
  if (!script) return;
  var agentSlug = script.getAttribute('data-agent') || 'demo-agent';
  var chatOrigin = script.getAttribute('data-origin') || window.location.origin;

  var btn = document.createElement('button');
  btn.textContent = 'Chat with AI';
  btn.style.cssText =
    'position:fixed;right:20px;bottom:20px;z-index:99999;padding:12px 18px;border-radius:999px;border:none;background:#4f46e5;color:#fff;font-weight:600;cursor:pointer;box-shadow:0 8px 24px rgba(0,0,0,0.18);';

  var frameWrap = document.createElement('div');
  frameWrap.style.cssText =
    'position:fixed;right:20px;bottom:76px;z-index:99999;width:380px;height:540px;max-width:92vw;border-radius:14px;overflow:hidden;box-shadow:0 16px 40px rgba(0,0,0,0.22);display:none;background:#fff;border:1px solid #e5e7eb;';

  var iframe = document.createElement('iframe');
  iframe.src = chatOrigin.replace(/\/$/, '') + '/chat/' + encodeURIComponent(agentSlug);
  iframe.style.cssText = 'width:100%;height:100%;border:none;';
  frameWrap.appendChild(iframe);

  btn.addEventListener('click', function () {
    frameWrap.style.display = frameWrap.style.display === 'none' ? 'block' : 'none';
  });

  document.body.appendChild(frameWrap);
  document.body.appendChild(btn);
})();
