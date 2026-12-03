// Approved trip units only. Choose by available width before the SDK's initial scan.
(() => {
  "use strict";
  if (document.documentElement.dataset.tripAdfitReady) return;
  document.documentElement.dataset.tripAdfitReady = "1";
  const live = location.hostname === "trip.trendkit.app";
  const slots = [...document.querySelectorAll(".adfit")];
  const configured = [];
  for (const slot of slots) {
    const ins = slot.querySelector(".kakao_ad_area");
    if (!ins) continue;
    const available = Math.floor(slot.getBoundingClientRect().width);
    if (available < 320) {
      slot.dataset.adState = "too-narrow";
      ins.remove(); // Do not send a clipped/unsupported-size request.
      continue;
    }
    const mobile = available < 728;
    if (mobile) ins.dataset.adUnit = ins.dataset.mUnit;
    ins.dataset.adWidth = mobile ? "320" : "728";
    ins.dataset.adHeight = mobile ? "100" : "90";
    ins.style.cssText = `display:none;width:${ins.dataset.adWidth}px;height:${ins.dataset.adHeight}px;flex:none`;
    slot.style.minHeight = `${ins.dataset.adHeight}px`;
    slot.dataset.adState = live ? "ready" : "preview";
    configured.push({ slot, width: Number(ins.dataset.adWidth) });
  }
  const rail = document.getElementById("adRail");
  if (rail) {
    if (getComputedStyle(rail).display !== "none" && rail.getBoundingClientRect().width >= 160) {
      const ins = document.createElement("ins");
      ins.className = "kakao_ad_area";
      ins.style.cssText = "display:none;width:160px;height:600px";
      Object.assign(ins.dataset, { adUnit: "DAN-iylrRnJVgnPgObT8", adWidth: "160", adHeight: "600" });
      rail.appendChild(ins);
    } else rail.remove();
  }
  // A browser resize must not clip an already loaded banner or repeatedly refresh ads.
  if (typeof ResizeObserver !== "undefined") {
    const observer = new ResizeObserver(() => {
      for (const { slot, width } of configured) {
        slot.style.visibility = Math.floor(slot.getBoundingClientRect().width) < width ? "hidden" : "visible";
      }
    });
    configured.forEach(({ slot }) => observer.observe(slot));
  }
  // Preview/QA hosts never generate real ad impressions. No timers or forced refresh.
  if (!live || !document.querySelector(".kakao_ad_area") || document.querySelector("script[data-trip-adfit]")) return;
  const script = document.createElement("script");
  script.src = "https://t1.kakaocdn.net/kas/static/ba.min.js";
  script.async = true; script.charset = "utf-8"; script.dataset.tripAdfit = "1";
  document.body.appendChild(script);
})();
