(function () {
  try {
    var saved = localStorage.getItem("facegate.theme");
    if (saved === "dark" || saved === "light") {
      document.documentElement.dataset.theme = saved;
    }
  } catch (err) {}
})();
