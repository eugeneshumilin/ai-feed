// Фильтр ленты по авторам: кнопки в левой колонке, строка фильтра над лентой.
// Выбор хранится в адресе страницы (#authors=...) и в браузере, чтобы пережить переходы между страницами.
(function () {
  var KEY = "ai-feed-filter";
  var buttons = Array.prototype.slice.call(document.querySelectorAll(".src-btn"));
  var cards = Array.prototype.slice.call(document.querySelectorAll(".card[data-src]"));
  var days = Array.prototype.slice.call(document.querySelectorAll("section.day"));
  var bar = document.querySelector(".filter-bar");
  var barText = document.querySelector(".fb-text");
  var empty = document.querySelector(".filter-empty");
  var sumActive = document.querySelector(".sum-active");
  if (!buttons.length) return;

  var names = {};
  buttons.forEach(function (b) {
    names[b.dataset.src] = b.querySelector(".src-name").textContent.trim();
  });

  // ----- хранение выбора -----
  function fromHash() {
    var m = location.hash.match(/authors=([^&]*)/);
    return m ? decodeURIComponent(m[1]).split(",").filter(Boolean) : null;
  }
  function fromStorage() {
    try { return JSON.parse(localStorage.getItem(KEY) || "[]"); } catch (e) { return []; }
  }
  function save(list) {
    try { localStorage.setItem(KEY, JSON.stringify(list)); } catch (e) { /* приватный режим и т.п. */ }
    var hash = list.length ? "#authors=" + encodeURIComponent(list.join(",")) : "";
    history.replaceState(null, "", location.pathname + location.search + hash);
  }

  var selected = new Set((fromHash() || fromStorage()).filter(function (k) { return k in names; }));

  // ----- счётчики постов на этой странице -----
  var counts = {};
  cards.forEach(function (c) { counts[c.dataset.src] = (counts[c.dataset.src] || 0) + 1; });
  buttons.forEach(function (b) {
    var n = counts[b.dataset.src] || 0;
    b.querySelector(".src-count").textContent = n ? n : "";
    b.classList.toggle("no-posts", !n);
  });

  // ----- применение фильтра -----
  function apply() {
    var on = selected.size > 0;
    var shown = 0;
    buttons.forEach(function (b) {
      var active = selected.has(b.dataset.src);
      b.classList.toggle("active", active);
      b.setAttribute("aria-pressed", active ? "true" : "false");
    });
    cards.forEach(function (c) {
      var visible = !on || selected.has(c.dataset.src);
      c.hidden = !visible;
      if (visible) shown++;
    });
    days.forEach(function (d) {
      d.hidden = !d.querySelector(".card:not([hidden])");
    });

    if (bar) {
      bar.hidden = !on;
      if (on) {
        var list = Array.from(selected).map(function (k) { return names[k]; });
        var label = list.length <= 3 ? list.join(", ") : list.slice(0, 3).join(", ") + " и ещё " + (list.length - 3);
        barText.textContent = label + " · постов: " + shown;
      }
    }
    if (empty) empty.hidden = !(on && shown === 0);
    if (sumActive) sumActive.textContent = on ? " · выбрано " + selected.size : "";
    save(Array.from(selected));
  }

  buttons.forEach(function (b) {
    b.addEventListener("click", function () {
      var k = b.dataset.src;
      if (selected.has(k)) selected.delete(k); else selected.add(k);
      apply();
    });
  });

  document.querySelectorAll(".src-group-toggle").forEach(function (g) {
    g.addEventListener("click", function () {
      var keys = Array.prototype.map.call(
        g.closest(".src-group").querySelectorAll(".src-btn"),
        function (b) { return b.dataset.src; }
      );
      var all = keys.every(function (k) { return selected.has(k); });
      keys.forEach(function (k) { if (all) selected.delete(k); else selected.add(k); });
      apply();
    });
  });

  document.querySelectorAll(".fb-reset").forEach(function (r) {
    r.addEventListener("click", function () { selected.clear(); apply(); });
  });

  apply();
})();
