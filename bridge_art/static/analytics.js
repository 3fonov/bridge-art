"use strict";

// Тот же счётчик, что в trifonov.studio/hugo.toml → params.yandexMetrikaID.
(() => {
  const counterId = 99692803;
  // Как и в основном проекте, локальные просмотры не попадают в статистику.
  if (
    ["localhost", "127.0.0.1", "[::1]", "testserver", ""].includes(
      location.hostname,
    )
  )
    return;
  const src = "https://mc.yandex.ru/metrika/tag.js";
  window.ym =
    window.ym ||
    function () {
      (window.ym.a = window.ym.a || []).push(arguments);
    };
  window.ym.l = Date.now();
  window.bridgeArtGoal = (name) => {
    try {
      window.ym(counterId, "reachGoal", name);
    } catch {
      // Analytics must never interrupt a calculation or download.
    }
  };
  const boosty = document.getElementById("boosty-link");
  boosty?.addEventListener("click", () => window.bridgeArtGoal("ba-boosty"));
  boosty?.addEventListener("auxclick", (event) => {
    if (event.button === 1) window.bridgeArtGoal("ba-boosty");
  });
  if (![...document.scripts].some((script) => script.src === src)) {
    const script = document.createElement("script");
    script.async = true;
    script.src = src;
    document.head.append(script);
  }
  window.ym(counterId, "init", {
    clickmap: true,
    accurateTrackBounce: true,
    trackLinks: true,
    webvisor: false,
  });
})();
